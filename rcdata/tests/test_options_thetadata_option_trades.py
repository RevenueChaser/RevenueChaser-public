"""``thetadata/option_trades`` (plan v3.2 step 4b, #2018). Every answer below is invented (F38)."""
from __future__ import annotations

import contextlib
from datetime import date, datetime

import duckdb
import httpx
import pytest

from revenuechaser.core import calendar
from revenuechaser.core.option_prints import is_package, print_side
from revenuechaser.rcdata import read
from revenuechaser.rcdata.build import base, thetadata
from revenuechaser.rcdata.build.options import names, tables
from revenuechaser.rcdata.build.options import thetadata_far_contracts as far
from revenuechaser.rcdata.build.options import thetadata_option_chain as chain
from revenuechaser.rcdata.build.options import thetadata_option_trades as ot
from revenuechaser.rcdata.build.options import thetadata_spx_chain as spx

D = date(2026, 12, 9)          # a Wednesday
NEXT_MORNING = datetime(2026, 12, 10, 7, 0, tzinfo=calendar.NY)
NEXT_EVENING = datetime(2026, 12, 10, 17, 30, tzinfo=calendar.NY)
HEAD = ("symbol,expiration,strike,right,trade_timestamp,quote_timestamp,sequence,ext_condition1,ext_condition2,"
        "ext_condition3,ext_condition4,condition,size,exchange,price,bid_size,bid_exchange,bid,bid_condition,ask_size,"
        "ask_exchange,ask,ask_condition\n")


def _trade(root: str, at: str, seq: int, condition: int, size: int, price: str, bid="1.10", ask="1.20",
           right="CALL", quote="00:00:00.000") -> str:
    return (f'"{root}","2027-01-15",100.000,"{right}",2026-12-09T{at},2026-12-09T{quote},{seq},255,255,255,255,{condition},'
            f"{size},5,{price},1,5,{bid},50,1,5,{ask},50\n")


AAA = HEAD + "".join((
    _trade("AAA", "09:31:00.000", 1, 18, 20, "1.20"),                      # call at the ask: 2,400
    _trade("AAA", "10:00:00.000", 2, 18, 5, "1.10"),                       # call at the bid, a small lot: 550
    _trade("AAA", "10:30:00.000", 3, 18, 2, "1.15"),                       # on the midpoint
    _trade("AAA", "11:00:00.000", 4, 18, 1, "1.15", bid="0.00", ask="0.00"),    # no quote: no side
    _trade("AAA", "11:30:00.000", 5, 130, 40, "1.20"),                     # a multi-leg leg
    _trade("AAA", "12:00:00.000", 6, 138, 3, "1.20", right="PUT"),         # stock-tied, over 130-137
    _trade("AAA", "12:30:00.000", 7, 18, 7, "1.18", right="PUT"),
    _trade("AAA", "13:00:00.000", 8, 18, 9, "1.19"),                       # stays: the cancel takes the later one
    _trade("AAA", "13:10:00.000", 9, 18, 9, "1.19"),
    _trade("AAA", "13:20:00.000", 10, 40, 9, "1.19"),
    _trade("AAA", "13:30:00.000", 11, 18, 9, "1.19"),                      # stays: after the cancel
)) + "\n"


@pytest.fixture(autouse=True)
def env(market_roots, tmp_path, monkeypatch):
    ssd, _ = market_roots
    ssd.mkdir(parents=True, exist_ok=True)
    slots = tmp_path / "slots"
    slots.mkdir()
    monkeypatch.setenv(thetadata.SLOT_ENV, str(slots))
    monkeypatch.setenv(thetadata.BASE_ENV, "http://theta.test/v3")
    monkeypatch.setattr(calendar, "now_ny", lambda: NEXT_MORNING)
    monkeypatch.setattr(calendar, "latest_complete_session", lambda *a, **k: D)
    monkeypatch.setattr(names, "list_names", lambda: ["SPX", "AAA"])
    def events(start, end):
        assert (start, end) == (D, date(2027, 1, 6)), "from the session to 28 days after it"
        return [{"ticker": "BRK-B", "report_date": date(2026, 12, 10), "confirmed": False}]
    monkeypatch.setattr(read, "earnings_events", events)
    monkeypatch.setattr(far, "spine_names", lambda roots: {r: {"BRKB": "BRK-B"}.get(r, r) for r in roots})
    base.write_raw_json(chain.plan_path(D), {"roots": ["AAA", "BRKB", "OLD", "ZZZ"], "etfs": [],
                                             "quote_roots": ["AAA", "BRKB", "OLD"]})
    _report("BRKB", 0)
    _report("AAA", 95)


def _report(root: str, volume: int) -> None:
    """The evening chain's stored end-of-day answer of ``root``."""
    base.write_raw(chain.answer_path(D, "greeks", root), f'symbol,volume\n"{root}",{volume}\n'.encode())


SPX = {r: HEAD + _trade(r, "10:00:00.000", 1, 18, 1, "1.20") for r in ("SPX", "SPXW")}


def _handler(answers: dict[str, str], status: dict[str, int] | None = None, too_large_over_ms: int | None = None):
    asked = []

    def ms(text: str) -> int:
        h, m, s = text.split(":")
        return round((int(h) * 3600 + int(m) * 60 + float(s)) * 1000)

    def handler(request: httpx.Request) -> httpx.Response:
        q = request.url.params
        root, start, end = q["symbol"], ms(q["start_time"]), ms(q["end_time"])
        asked.append((root, start, end))
        assert request.url.path.endswith("option/history/trade_quote") and q["exclusive"] == "true"
        assert q["expiration"] == "*" and q["date"] == "20261209"
        if status and root in status:
            return httpx.Response(status[root], text="")
        if too_large_over_ms is not None and end - start > too_large_over_ms:
            return httpx.Response(570, text="")
        head, *lines = answers.get(root, "").splitlines(keepends=True) or [""]
        inside = [x for x in lines if x.strip() and start <= ms(x.split(",")[4].split("T")[1]) <= end]
        return httpx.Response(200, text=head + "".join(inside) + "\n") if inside else httpx.Response(472, text="")
    return handler, asked


@contextlib.contextmanager
def _ctx(handler):
    ctx = base.RunContext(run_id="run-1", dataset=ot.NAME, sleep=lambda s: None)
    ctx._http = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        yield ctx
    finally:
        ctx.close()


def _run(handler) -> None:
    with _ctx(handler) as ctx:
        ot.DATASET.to_parquet_all(ctx, ot.DATASET.fetch(ctx, D))


def _rows(table: str, where: str = "true", order: str = "ticker") -> list[dict]:
    part = tables.partition_path(ot.SOURCE, table, D)
    cur = duckdb.connect().execute(f"SELECT * FROM read_parquet({base.sql_path(part)}) WHERE {where} ORDER BY {order}")
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def test_the_names_are_spx_the_list_and_the_coming_reporters_not_those_that_reported():
    handler, asked = _handler({"AAA": AAA, **SPX})
    _run(handler)
    assert {r for r, _, _ in asked} == {"SPX", "SPXW", "AAA", "BRKB"}, "OLD has no report ahead: the evening chain only (avo's A1)"
    assert {(s, e) for _, s, e in asked} == {(0, ot.DAY_END_MS)}, "not the default window, which ends at 16:00"
    assert ot.done_path(D).exists() and [r["ticker"] for r in _rows("option_flow_daily")] == ["AAA", "SPX"], "472: no trades"


def test_the_flow_by_side_adds_up_and_a_cancelled_trade_is_out():
    _run(_handler({"AAA": AAA, **SPX})[0])
    r = _rows("option_flow_daily", "ticker = 'AAA'")[0]
    assert (r["call_ask_volume"], r["call_bid_volume"], r["call_mid_volume"], r["call_no_side_volume"],
            r["call_package_volume"]) == (20 + 9 + 9, 5, 2, 1, 40)
    assert (r["put_ask_volume"], r["put_package_volume"]) == (7, 3), "138 is a package too"
    for side in ("call", "put"):
        for unit in ("volume", "premium"):
            parts = sum(r[f"{side}_{p}{unit}"] for p in tables.FLOW_PARTS if p)
            assert parts == pytest.approx(r[f"{side}_{unit}"]), (side, unit)
    assert r["call_trades"] == 7 and r["put_trades"] == 2
    assert r["call_ask_premium"] == pytest.approx(2400 + 2 * 1071) and r["call_bid_premium"] == pytest.approx(550)
    assert r["call_small_premium"] == pytest.approx(550 + 230 + 115 + 2 * 1071), "under 10 contracts"


def test_the_prints_keep_the_latest_and_the_largest_in_utc(monkeypatch):
    monkeypatch.setattr(ot, "KEPT", 2)
    _run(_handler({"AAA": AAA, **SPX})[0])
    last = _rows("option_print", "ticker = 'AAA' AND set_name = 'list'", "executed_at DESC")
    assert [p["executed_at"] for p in last] == ["2026-12-09T18:30:00.000Z", "2026-12-09T18:00:00.000Z"], (
        "New York time is five hours behind UTC; the cancelled 13:10 trade is out")
    big = _rows("option_print", "ticker = 'AAA' AND set_name = 'big'", "premium DESC")
    assert [(p["premium"], p["package"], p["upstream_condition_detail"]) for p in big] == [
        (pytest.approx(4800), True, "130"), (pytest.approx(2400), False, "18")]
    assert big[1]["option_symbol"] == "AAA270115C00100000" and big[1]["side"] == "ask" and big[1]["source"] == "thetadata"


def test_the_side_in_sql_is_print_sides_rule():
    quotes = [("1.15", "1.10", "1.20"), ("1.16", "1.10", "1.20"), ("1.14", "1.10", "1.20"), ("0.05", "0.00", "0.05"),
              ("1.15", "1.20", "1.10"), ("1.10", "1.10", "1.10"), ("0.30", "0.10", "0.50")]
    body = HEAD + "".join(_trade("AAA", "10:00:00.000", i, 18, 1, p, b, a) for i, (p, b, a) in enumerate(quotes))
    path = base.write_raw(ot.answer_path(D, "AAA"), body.encode())
    con = base.scratch_con()
    try:
        ot._load(con, [path])
        got = [r[0] for r in con.execute("SELECT side FROM t ORDER BY seq").fetchall()]
    finally:
        con.close()
    assert got == [print_side({"price": p, "nbbo_bid": b, "nbbo_ask": a}) for p, b, a in quotes]
    assert {"ask", "bid", "mid", None} == set(got)


def test_a_too_large_answer_is_asked_in_halves_and_loses_no_trade():
    handler, asked = _handler({"AAA": AAA, **SPX}, too_large_over_ms=5 * 3_600_000)
    _run(handler)
    windows = sorted((s, e) for r, s, e in asked if r == "AAA" and e - s <= 5 * 3_600_000)
    assert windows[0][0] == 0 and windows[-1][1] == ot.DAY_END_MS
    assert all(b[0] == a[1] + 1 for a, b in zip(windows, windows[1:])), "no gap and no overlap"
    r = _rows("option_flow_daily", "ticker = 'AAA'")[0]
    assert r["call_trades"] == 7 and r["put_trades"] == 2


def test_a_failed_root_keeps_the_session_open_and_the_next_pass_asks_only_that_one():
    with _ctx(_handler({"AAA": AAA, **SPX}, status={"BRKB": 500})[0]) as ctx:
        assert ot.DATASET.fetch(ctx, D) == [] and ctx.next_check_due == D.isoformat()
        assert "BRKB" in ctx.pending[ot.NAME]["stopped"]
    handler, asked = _handler({"AAA": AAA, **SPX})
    _run(handler)
    assert {r for r, _, _ in asked} == {"BRKB"} and ot.typed_path(D).exists()


def test_an_open_session_is_not_the_as_of_of_the_check():
    """#3316: Settings named the session of an unfinished run as the newest one held."""
    before = date(2026, 12, 8)
    base.write_raw_json(ot.done_path(before), {"unanswered": []})
    base.write_raw_json(ot.typed_path(before), {"typed_at": 0})
    with _ctx(_handler({"AAA": AAA, **SPX}, status={"BRKB": 500})[0]) as ctx:
        ctx.as_of = D
        ot.DATASET.fetch(ctx, D)
        row = ot.DATASET.check(ctx, None)
    assert (row["source_as_of"], row["next_check_due"], row["coverage"]) == (before.isoformat(), D.isoformat(), None)
    with _ctx(_handler({"AAA": AAA, **SPX})[0]) as ctx:
        ctx.as_of = D
        ot.DATASET.to_parquet_all(ctx, ot.DATASET.fetch(ctx, D))
        row = ot.DATASET.check(ctx, None)
    assert (row["source_as_of"], row["next_check_due"]) == (D.isoformat(), base.next_due(D)) and row["coverage"] == 1.0


@pytest.mark.parametrize("now, newest", [
    (datetime(2026, 12, 9, 18, 0), date(2026, 12, 8)), (datetime(2026, 12, 10, 5, 59), date(2026, 12, 8)),
    (datetime(2026, 12, 10, 6, 0), D), (datetime(2026, 12, 10, 18, 0), D),
    (datetime(2026, 12, 12, 7, 0), date(2026, 12, 11)), (datetime(2026, 12, 14, 5, 0), date(2026, 12, 11))])
def test_a_session_is_asked_from_six_the_next_morning(monkeypatch, now, newest):
    monkeypatch.setattr(calendar, "now_ny", lambda: now.replace(tzinfo=calendar.NY))
    assert ot.DATASET.default_as_of() == newest and ot.may_ask(newest)
    assert not ot.may_ask(calendar.next_trading_day(newest)), "the same day's quotes may be from after the trade"
    if newest < D:
        _run_nothing(*_handler({"AAA": AAA, **SPX}))


def test_an_answer_with_the_same_days_quotes_is_not_kept():
    at = "10:00:00.000"
    same_day = HEAD + _trade("AAA", at, 1, 18, 1, "1.20", quote=at) + _trade("AAA", "10:00:01.000", 2, 18, 1, "1.20")
    _run(_handler({"AAA": same_day, **SPX})[0])
    assert ot.missing(D) == ["AAA"] and not ot.done_path(D).exists()


def _run_nothing(handler, asked) -> None:
    with _ctx(handler) as ctx:
        assert ot.DATASET.fetch(ctx, D) == []
    assert asked == []


def test_a_root_that_never_answers_is_given_up_on_the_next_evening_and_named(monkeypatch):
    handler, _ = _handler({"AAA": AAA, **SPX}, status={"BRKB": 500})
    _run(handler)
    assert not ot.done_path(D).exists(), "the next morning it is only asked again"
    monkeypatch.setattr(calendar, "now_ny", lambda: NEXT_EVENING)
    _run(handler)
    assert [r for r, _ in base.read_raw_json(ot.done_path(D))["unanswered"]] == ["BRKB"]
    assert ot.typed_path(D).exists()


@pytest.mark.parametrize("code", [429, 500, 571])
def test_a_root_that_never_answers_does_not_hold_the_session_open_but_a_terminal_that_is_down_does(monkeypatch, code):
    _run(_handler({"AAA": AAA, **SPX}, status={"BRKB": code})[0])
    monkeypatch.setattr(calendar, "now_ny", lambda: NEXT_EVENING)
    with _ctx(_handler({}, status=dict.fromkeys(["AAA", "BRKB", "SPX", "SPXW"], code))[0]) as ctx:
        with contextlib.suppress(base.ProviderStop):
            ot.DATASET.fetch(ctx, D)
    assert not ot.done_path(D).exists(), "no root answers: the Terminal is down"
    _run(_handler({"AAA": AAA, **SPX}, status={"BRKB": code})[0])
    assert [r for r, _ in base.read_raw_json(ot.done_path(D))["unanswered"]] == ["BRKB"]


def test_a_missing_slot_folder_never_ends_a_session(monkeypatch, tmp_path):
    _run(_handler({"AAA": AAA, **SPX}, status={"BRKB": 500})[0])
    monkeypatch.setattr(calendar, "now_ny", lambda: NEXT_EVENING)
    monkeypatch.setenv(ot.thetadata.SLOT_ENV, str(tmp_path / "gone"))
    _run(_handler({"AAA": AAA, **SPX})[0])
    assert not ot.done_path(D).exists()


def test_a_name_with_one_root_given_up_gets_no_rows_not_half_of_them(monkeypatch):
    monkeypatch.setattr(calendar, "now_ny", lambda: NEXT_EVENING)
    _run(_handler({"AAA": AAA, **SPX}, status={"SPXW": 500})[0])
    assert [r for r, _ in base.read_raw_json(ot.done_path(D))["unanswered"]] == ["SPXW"]
    assert {r["ticker"] for r in _rows("option_flow_daily") + _rows("option_print")} == {"AAA"}


def test_more_than_a_few_failed_roots_keep_the_session_open(monkeypatch):
    bad = [f"R{i}" for i in range(ot.UNANSWERED_MAX + 1)]
    base.write_raw_json(ot.plan_path(D), {"roots": {r: r for r in ["AAA", *bad]}, "list": []})
    monkeypatch.setattr(calendar, "now_ny", lambda: NEXT_EVENING)
    _run(_handler({"AAA": AAA}, status=dict.fromkeys(bad, 500))[0])
    assert not ot.done_path(D).exists() and sorted(ot.missing(D)) == sorted(bad)


def test_a_stop_on_an_old_session_leaves_the_newest_one_typed():
    old, asked = date(2026, 12, 8), []
    base.write_raw_json(ot.plan_path(old), {"roots": {"AAA": "AAA"}, "list": []})
    answer, _ = _handler({"AAA": AAA, **SPX})

    def handler(request):
        asked.append(request.url.params["date"])
        return httpx.Response(471, text="") if asked[-1] == "20261208" else answer(request)

    with _ctx(handler) as ctx:
        assert ot.DATASET.fetch(ctx, D) == [ot.done_path(D)]
        assert any("stopped: 2026-12-08" in n for n in ctx.notes), "the row of the pass says so"
        ot.DATASET.to_parquet_all(ctx, [ot.done_path(D)])
        with pytest.raises(base.ProviderStop):
            ot.DATASET.fetch(ctx, D)
    assert asked == ["20261209"] * 4 + ["20261208"] * 2, "the newest session first"


@pytest.mark.parametrize("silent", ["AAA", "SPX"])
@pytest.mark.parametrize("header_only", [False, True])
def test_no_trades_for_a_root_that_traded_is_no_answer(silent, header_only):
    answers = {"AAA": AAA, **SPX}
    del answers[silent]
    answer, _ = _handler(answers)

    def handler(request):
        r = answer(request)
        return httpx.Response(200, text=HEAD) if header_only and r.status_code == 472 else r

    _run(handler)
    assert not ot.done_path(D).exists() and ot.missing(D) == [silent], "AAA has volume in the report; SPX always trades"


def test_a_report_the_evening_chain_gave_up_says_nothing_about_the_volume():
    base.write_raw(chain.answer_path(D, "greeks", "BRKB"), b"")
    _run(_handler({"AAA": AAA, **SPX})[0])
    assert not ot.done_path(D).exists() and ot.missing(D) == ["BRKB"]


def test_without_the_evening_chains_list_nothing_is_asked():
    chain.plan_path(D).unlink()
    handler, asked = _handler({"AAA": AAA, **SPX})
    _run_nothing(handler, asked)


def test_the_volume_check_names_a_name_whose_trades_fall_short():
    _run(_handler({"AAA": AAA, **SPX})[0])
    row = {"session_date": D, "ticker": "AAA", "option_symbol": "AAA270115C00100000", "source": "thetadata",
           "fetched_at": 1.0}
    tables.upsert(chain.SOURCE, tables.OPTION_QUOTE, [{**row, "volume": 95}])
    assert "1 of 1 names" in ot.volume_check(D)
    tables.upsert(chain.SOURCE, tables.OPTION_QUOTE, [{**row, "volume": 200, "fetched_at": 2.0}])
    assert "0 of 1 names" in ot.volume_check(D) and "short: AAA" in ot.volume_check(D)
    # a name that answered "no data" though the end-of-day report has volume, and one that is not planned
    tables.upsert(chain.SOURCE, tables.OPTION_QUOTE, [{**row, "ticker": t, "option_symbol": f"{t}270115C00100000",
                                                      "volume": 9} for t in ("BRK-B", "OLD")])
    assert "0 of 2 names" in ot.volume_check(D) and "short: AAA, BRK-B" in ot.volume_check(D)
    index = {"session_date": D, "contract": "x", "volume": 4, "source": "thetadata", "fetched_at": 1.0}
    tables.upsert(spx.SOURCE, spx.THETADATA_SPX_CHAIN, [index])
    assert "SPX 50.0% of it" in ot.volume_check(D)


def test_the_volume_check_says_so_when_spx_has_no_trades_at_all():
    row = {"session_date": D, "source": "thetadata", "fetched_at": 1.0}
    base.write_raw_json(ot.plan_path(D), {"roots": {"AAA": "AAA", "SPX": "SPX"}, "list": []})
    tables.upsert(ot.SOURCE, tables.OPTION_FLOW_DAILY, [{**row, "ticker": "AAA", "call_volume": 5, "put_volume": 0}])
    tables.upsert(chain.SOURCE, tables.OPTION_QUOTE, [{**row, "ticker": "AAA", "option_symbol": "x", "volume": 5}])
    tables.upsert(spx.SOURCE, spx.THETADATA_SPX_CHAIN, [{**row, "contract": "x", "volume": 4}])
    assert "SPX 0.0% of it" in ot.volume_check(D)


@pytest.mark.parametrize("code, package", [("masl", True), ("mfsl", True), ("tesl", True), ("tfsl", True),
                                           ("cbmo", True), ("130", True), ("144", True), ("35", True), ("18", False),
                                           ("125", False), ("95", False), ("145", False)])
def test_a_package_condition_in_uws_letters_and_in_thetadatas_numbers(code, package):
    assert is_package({"upstream_condition_detail": code}) is package


def test_a_file_built_before_options_10_reads_as_no_flow(monkeypatch):
    monkeypatch.setattr(read.serving, "read_live", lambda kind, query: query(duckdb.connect()))
    assert read.option_flow("AAA") == []


@pytest.mark.parametrize("records, kept", [
    ([("10:00", 18), ("10:05", 40), ("11:00", 18), ("11:10", 18), ("11:15", 40)], [3]),
    ([("09:30", 40), ("10:00", 18), ("10:05", 18), ("10:10", 41)], [2]),
    ([("10:00", 18), ("10:00", 40), ("10:00", 18)], [3]),
    ([("10:00", 18), ("10:01", 18), ("10:02", 40), ("10:03", 44)], []),
    ([("10:00", 18), ("10:01", 18)], [1, 2])])
def test_each_cancel_takes_the_latest_trade_no_other_cancel_took(tmp_path, records, kept):
    path = tmp_path / "AAA.csv"
    path.write_text(HEAD + "".join(_trade("AAA", f"{at}:00.000", n, code, 10, "1.20")
                                   for n, (at, code) in enumerate(records, 1)))
    con = duckdb.connect()
    ot._load(con, [path])
    assert [r[0] for r in con.execute("SELECT seq FROM t ORDER BY seq").fetchall()] == kept


def test_a_raw_only_backfill_leaves_the_session_to_be_typed():
    with _ctx(_handler({"AAA": AAA, **SPX})[0]) as ctx:
        with base.raw_only_run(True):
            ot.DATASET.backfill(ctx, D, D)
        assert ot.done_path(D).exists() and not ot.typed_path(D).exists()
        ot.DATASET.backfill(ctx, D, D)
    assert ot.typed_path(D).exists() and len(_rows("option_flow_daily")) == 2


def test_a_session_typed_again_holds_only_the_new_rows(monkeypatch):
    _run(_handler({"AAA": AAA, **SPX})[0])
    assert len(_rows("option_print")) == 22
    monkeypatch.setattr(ot, "KEPT", 1)
    with _ctx(_handler({})[0]) as ctx:
        ot.DATASET.to_parquet_all(ctx, [ot.done_path(D)])
    assert len(_rows("option_print")) == 4, "one last and one largest of AAA and of SPX"


def test_a_root_given_up_and_brought_later_is_typed(monkeypatch):
    monkeypatch.setattr(calendar, "now_ny", lambda: NEXT_EVENING)
    _run(_handler({"AAA": AAA, **SPX}, status={"SPXW": 500})[0])
    base.write_raw(ot.answer_path(D, "SPXW"), SPX["SPXW"].encode())
    with _ctx(_handler({})[0]) as ctx:
        ot.DATASET.to_parquet_all(ctx, [ot.done_path(D)])
    assert [r["ticker"] for r in _rows("option_flow_daily")] == ["AAA", "SPX"]


def test_a_session_whose_list_came_late_is_asked_later():
    for day in (date(2026, 12, 4), date(2026, 12, 8)):
        base.write_raw_json(chain.plan_path(day), {"quote_roots": []})
    assert ot.DATASET._passed_over(D) == [], "nothing before this dataset's first session"
    base.write_raw_json(ot.plan_path(date(2026, 12, 7)), {"roots": {}, "list": []})
    assert ot.DATASET._passed_over(D) == [date(2026, 12, 8)]


def test_the_served_tables_take_thetadatas_session_whole_and_keep_uws_history(monkeypatch):
    _run(_handler({"AAA": AAA, **SPX})[0])
    uw = {"ticker": "AAA", "set_name": "list", "source": "uw", "fetched_at": 1.0}
    before = date(2026, 12, 4)
    tables.upsert(tables.LIST_SOURCE, tables.OPTION_PRINT, [{**uw, "session_date": before, "print_id": "old"},
                                                            {**uw, "session_date": D, "print_id": "same-day"}])
    con = duckdb.connect()
    tables.build_tables(con, ["option_print", "option_flow_daily"])
    got = con.execute("SELECT session_date, source, count(*) FROM option_print GROUP BY ALL ORDER BY 1, 2").fetchall()
    assert got == [(before, "uw", 1), (D, "thetadata", 22)], "9 of AAA and 2 of SPX, as the last and as the largest"
    assert con.execute("SELECT ticker, call_trades FROM option_flow_daily ORDER BY 1").fetchall() == [
        ("AAA", 7), ("SPX", 2)]
    monkeypatch.setattr(read.serving, "read_live", lambda kind, query: query(con))
    assert {r["set_name"] for r in read.option_prints("AAA", D)} == {"list"}, "the largest only when asked for"
    assert len(read.option_prints("AAA", D, set_name="big")) == 9
    assert [r["ticker"] for r in read.option_flow(["aaa", None], start=D, end=D)] == ["AAA"]
    assert read.option_flow([]) == [] and read.option_flow("AAA", end=before) == []
