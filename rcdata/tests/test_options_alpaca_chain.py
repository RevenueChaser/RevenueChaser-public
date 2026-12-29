"""``alpaca/option_chain`` (#1947, F34): the nightly chain of every ``my_universe`` name from Alpaca's indicative feed,
with our own IV, delta and gamma. Alpaca is answered at the HTTP boundary (``http_mock``) in the documented shapes,
**not recorded from the real source** (a cloud thread has no key); ``my_universe`` is a patched ``read.my_universe``."""
from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata import caps
from revenuechaser.module_oipd.opd_math import black76_price
from revenuechaser.rcdata import read
from revenuechaser.rcdata.build import DATASETS, base
from revenuechaser.rcdata.build.options import alpaca_chain as ac

# Monday 26 Oct 2026; New York is UTC-4 until 1 Nov 2026, so 16:35 New York is 20:35Z.
SESSION = date(2026, 10, 26)
EVENING = datetime(2026, 10, 26, 22, 0, tzinfo=timezone.utc)        # 18:00 New York: the window is open
AFTERNOON = datetime(2026, 10, 26, 19, 0, tzinfo=timezone.utc)      # 15:00 New York: before it
EXPIRY = "2026-11-20"


def at(monkeypatch, when: datetime) -> None:
    monkeypatch.setattr(calendar, "_now", lambda: when)


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY_ID", "test-key-id")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "test-secret")
    monkeypatch.setenv("RC_ALPACA_BASE", "https://data.alpaca.test")
    monkeypatch.setenv(ac.TRADING_BASE_ENV, "https://paper.alpaca.test")
    monkeypatch.setattr(read, "my_universe", lambda kinds=(): [
        {"ticker": "AAA", "kind": "stock"}, {"ticker": "SPY", "kind": "etf"}, {"ticker": "ZZZ", "kind": "stock"}])
    at(monkeypatch, EVENING)


def occ(root: str, right: str, strike: float) -> str:
    return f"{root}261120{right}{round(strike * 1000):08d}"


def contract(root: str, right: str, strike: float, oi="120") -> dict:
    return {"symbol": occ(root, right, strike), "underlying_symbol": root, "root_symbol": root,
            "expiration_date": EXPIRY, "type": "call" if right == "C" else "put", "strike_price": str(strike),
            "open_interest": oi, "open_interest_date": "2026-10-23", "close_price": "5.1",
            "close_price_date": "2026-10-23", "status": "active"}


CONTRACTS = {"AAA": [contract("AAA", "C", 100), contract("AAA", "P", 100), contract("AAA", "C", 110, oi="")],
             "SPY": [contract("SPY", "C", 600)]}


def snap(bid, ask, quote_t, bar_t="2026-10-26T04:00:00Z", volume=300) -> dict:
    return {"latestQuote": {"bp": bid, "ap": ask, "bs": 12, "as": 10, "t": quote_t},
            "latestTrade": {"p": ask, "s": 1, "t": "2026-10-26T19:55:00Z"},
            "dailyBar": {"t": bar_t, "o": bid, "h": ask, "l": bid, "c": ask, "v": volume, "n": 7, "vw": bid},
            "greeks": {"delta": 0.9}, "impliedVolatility": 9.9}


SNAPS = {
    "AAA": [
        {occ("AAA", "C", 100): snap(5.0, 5.2, "2026-10-26T19:59:58.123456789Z"),
         occ("AAA", "P", 100): snap(3.8, 4.0, "2026-10-26T19:59:59Z")},
        {occ("AAA", "C", 110): snap(1.0, 1.2, "2026-10-26T19:20:00Z", bar_t="2026-10-22T04:00:00Z"),
         # in the snapshot, not in the contract list: a stale ghost (M31's NVDA 2024 contracts)
         occ("AAA", "C", 999): snap(0.01, 0.05, "2024-06-10T19:59:00Z")}],
    "SPY": [{occ("SPY", "C", 600): snap(8.0, 8.4, "2026-10-26T20:14:00Z")}],
}


def contracts_answer(request):
    q = {k: v[0] for k, v in parse_qs(urlparse(str(request.url)).query).items()}
    rows = [c for s in q["underlying_symbols"].split(",") for c in CONTRACTS.get(s, [])]
    page = int(q.get("page_token") or 0)
    body = {"option_contracts": rows[page * 2:(page + 1) * 2],
            "next_page_token": str(page + 1) if (page + 1) * 2 < len(rows) else None}
    return 200, json.dumps(body).encode(), {"content-type": "application/json"}


def bars_answer(request):
    q = {k: v[0] for k, v in parse_qs(urlparse(str(request.url)).query).items()}
    close = {"AAA": 101.0, "SPY": 605.0}
    body = {"bars": {s: [{"t": "2026-10-26T04:00:00Z", "o": c, "h": c, "l": c, "c": c, "v": 1, "n": 1, "vw": c}]
                     for s, c in close.items() if s in q["symbols"].split(",")}, "next_page_token": None}
    return 200, json.dumps(body).encode(), {"content-type": "application/json"}


def snapshots_answer(request):
    url = urlparse(str(request.url))
    name = url.path.rsplit("/", 1)[1]
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    pages = SNAPS.get(name, [])
    page = int(q.get("page_token") or 0)
    body = {"snapshots": pages[page] if page < len(pages) else {},
            "next_page_token": str(page + 1) if page + 1 < len(pages) else None}
    return 200, json.dumps(body).encode(), {"content-type": "application/json"}


@pytest.fixture
def alpaca(http_mock):
    http_mock.add("/v2/options/contracts", contracts_answer)
    http_mock.add("/v2/stocks/bars", bars_answer)
    http_mock.add("/v1beta1/options/snapshots/", snapshots_answer)
    return http_mock


def run(session: date = SESSION):
    ctx = base.RunContext(run_id="r1", dataset=ac.NAME, sleep=lambda s: None)
    out = ac.DATASET.to_parquet_all(ctx, ac.DATASET.fetch(ctx, session))
    return ctx, out


def rows(session: date = SESSION) -> dict[str, dict]:
    con = base.scratch_con()
    try:
        folder = ac.parquet_path(session, "x").parent
        cur = con.execute(f"SELECT * FROM read_parquet({base.sql_path(folder / '*.parquet')})")
        cols = [d[0] for d in cur.description]
        return {r["contract"]: r for r in (dict(zip(cols, row)) for row in cur.fetchall())}
    finally:
        con.close()


# ── pure rules ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_our_black76_finds_the_vol_its_price_was_made_with():
    at_ = datetime(2026, 10, 26, 16, 0, tzinfo=calendar.NY)
    t = (datetime(2026, 11, 20, 16, 0, tzinfo=calendar.NY) - at_).total_seconds() / (365 * 86400)
    f = 100 * 2.718281828459045 ** (ac.R * t)
    for right in "CP":
        price = black76_price(f, 105, t, ac.R, 0.3, right)
        g, why = ac.ours(100.0, 105.0, date(2026, 11, 20), right, price, at_)
        assert why is None and g["iv"] == pytest.approx(0.3, abs=1e-5)
        assert g["gamma"] > 0
    call, _ = ac.ours(100.0, 105.0, date(2026, 11, 20), "C", black76_price(f, 105, t, ac.R, 0.3, "C"), at_)
    put, _ = ac.ours(100.0, 105.0, date(2026, 11, 20), "P", black76_price(f, 105, t, ac.R, 0.3, "P"), at_)
    assert 0 < call["delta"] < 1 and put["delta"] == pytest.approx(call["delta"] - 1, abs=1e-4)


def test_alpacas_nanosecond_times_keep_their_zone():
    t = ac.parse_time("2026-10-26T19:59:58.123456789Z")
    assert t == datetime(2026, 10, 26, 19, 59, 58, 123456, tzinfo=timezone.utc)
    assert ac.parse_time("2026-10-26T19:59:59Z").tzinfo is not None and ac.parse_time(None) is None


def test_no_greeks_without_a_spot_a_mid_or_time_left():
    at_ = datetime(2026, 11, 20, 16, 30, tzinfo=calendar.NY)
    assert ac.ours(100.0, 100.0, date(2026, 11, 20), "C", 1.0, at_) == (None, "expired at the quote time")
    assert ac.ours(None, 100.0, date(2026, 11, 20), "C", 1.0, at_)[1] == "no spot"
    assert ac.ours(100.0, 100.0, date(2026, 11, 20), "C", None, at_)[1] == "no bid and ask"
    assert ac.mid(1.0, 1.2) == pytest.approx(1.1) and ac.mid(0, 1.2) is None and ac.mid(1.3, 1.2) is None


def test_the_window_runs_from_after_the_etf_close_to_the_next_morning(monkeypatch):
    start, end = ac.window(SESSION)
    assert start == datetime(2026, 10, 26, 16, 35, tzinfo=calendar.NY)
    assert end == datetime(2026, 10, 27, 9, 15, tzinfo=calendar.NY)
    assert ac.session_now(datetime(2026, 10, 26, 16, 40, tzinfo=calendar.NY)) == SESSION
    assert ac.session_now(datetime(2026, 10, 27, 8, 0, tzinfo=calendar.NY)) == SESSION
    assert ac.session_now(datetime(2026, 10, 31, 12, 0, tzinfo=calendar.NY)) == date(2026, 10, 30), "a Saturday"
    at(monkeypatch, AFTERNOON)
    assert not ac.window_open(SESSION)


def test_the_chain_is_paced_only_by_the_runs_shared_alpaca_pacer(alpaca, monkeypatch):
    # avo 10 Dec 2026 01:19: the chain's own 95-a-minute brake is gone; Alpaca's 200 a minute is the one pace
    made, real = [], base.Pacer
    monkeypatch.setattr(base, "Pacer", lambda *a, **k: made.append(a) or real(*a, **k))
    paced, get = [], base.http_get
    monkeypatch.setattr(base, "http_get", lambda *a, **k: paced.append(k.get("pacer")) or get(*a, **k))
    run()
    assert made == [caps.WINDOWS["alpaca"]]
    # #2039 review: the pacer goes into http_get, so its retries of a 429/5xx wait their turn too
    assert paced and all(p is not None for p in paced)


def test_registered_with_its_per_expiry_sums_served_and_started_by_hand():
    ds = DATASETS[ac.NAME]
    assert ds is ac.DATASET and ds.tables == ("option_expiry_liquidity", "option_quote") and ds.starts_by_hand
    assert ds.providers == ("alpaca",)


# ── the read ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_nothing_is_asked_outside_the_window(alpaca, monkeypatch):
    at(monkeypatch, AFTERNOON)
    ctx, out = run()
    assert alpaca.calls() == [] and out == []
    assert "outside the reading window" in ctx.pending[ac.NAME]["stopped"]


def test_no_key_fails_before_any_request(alpaca, monkeypatch):
    monkeypatch.delenv("ALPACA_API_SECRET_KEY")
    with pytest.raises(base.SourceError, match="ALPACA_API_SECRET_KEY"):
        run()
    assert alpaca.calls() == []


def test_a_night_reads_the_list_the_spot_and_every_page_of_each_chain(alpaca):
    ctx, out = run()
    lst = alpaca.calls("/v2/options/contracts")
    assert len(lst) == 2, "one batch of three names, two pages"
    q = {k: v[0] for k, v in parse_qs(urlparse(str(lst[0].url)).query).items()}
    assert q["underlying_symbols"] == "AAA,SPY,ZZZ" and q["status"] == "active"
    assert q["expiration_date_lte"] > "2030" and str(lst[0].url).startswith("https://paper.alpaca.test/")
    assert lst[0].headers["APCA-API-KEY-ID"] == "test-key-id" and "test-secret" not in str(lst[0].url)
    snaps = alpaca.calls("/v1beta1/options/snapshots/")
    assert sorted(urlparse(str(r.url)).path.rsplit("/", 1)[1] for r in snaps) == ["AAA", "AAA", "SPY"], \
        "every page of AAA, one of SPY, nothing for ZZZ (no contract listed)"
    sq = {k: v[0] for k, v in parse_qs(urlparse(str(snaps[0].url)).query).items()}
    assert sq["feed"] == "indicative" and sq["limit"] == "1000"
    root = ac.session_root(SESSION)
    assert (root / "contracts" / "b0000.json.gz").exists() and ac.snapshot_path(SESSION, "AAA").exists()
    assert len(ac.read_pages(ac.snapshot_path(SESSION, "AAA"))) == 2, "the raw pages are kept as they came"
    assert ac.done_path(SESSION).exists() and len(out) == 3, "two names and the session's per-expiry sums"
    assert ctx.calls["alpaca"][0] == 2 + 1 + 3


def test_the_rows_keep_the_rules_of_m31_and_a2(alpaca):
    ctx, _ = run()
    got = rows()
    assert occ("AAA", "C", 999) not in got, "a contract the list does not hold is dropped"
    assert ctx.pending[ac.NAME]["dropped"] == {"AAA": 1}
    c = got[occ("AAA", "C", 100)]
    assert c["day_volume"] == 300 and c["bar_date"] == SESSION
    assert c["open_interest"] == 120 and c["oi_date"] == date(2026, 10, 23), "OI keeps its own date"
    assert c["spot"] == 101.0 and c["mid"] == pytest.approx(5.1)
    assert c["greeks_by"] == "ours" and 0 < c["delta"] < 1 and c["iv"] != 9.9, "ours, not Alpaca's"
    assert c["quote_stale"] is False and c["quote_age_s"] == pytest.approx(1.877, abs=0.01)
    old_bar = got[occ("AAA", "C", 110)]
    assert old_bar["day_volume"] == 0 and old_bar["day_close"] is None and old_bar["bar_date"] == date(2026, 10, 22)
    assert old_bar["quote_stale"] is True, "40 minutes before the close"
    assert old_bar["open_interest"] is None
    spy = got[occ("SPY", "C", 600)]
    assert spy["quote_age_s"] == pytest.approx(60.0) and spy["quote_stale"] is False, "an ETF closes at 16:15"


def test_a_quote_of_another_day_gets_no_greeks(alpaca, monkeypatch):
    monkeypatch.setitem(SNAPS, "SPY", [{occ("SPY", "C", 600): snap(8.0, 8.4, "2026-10-23T20:14:00Z")}])
    run()
    r = rows()[occ("SPY", "C", 600)]
    assert r["iv"] is None and r["greeks_note"] == "quote not of the session" and r["quote_stale"] is True


def test_a_stopped_night_goes_on_where_it_stopped(alpaca):
    run()
    ac.snapshot_path(SESSION, "SPY").unlink()
    ac.done_path(SESSION).unlink()
    before = len(alpaca.requests)
    ctx, out = run()
    again = alpaca.requests[before:]
    assert [urlparse(str(r.url)).path for r in again] == ["/v1beta1/options/snapshots/SPY"]
    assert len(out) == 2, "only the name read again is typed again (and the sums it joins)"
    assert ac.done_path(SESSION).exists()


def test_the_check_note_is_the_nights_report(alpaca):
    ctx, _ = run()
    res = ac.DATASET.check(ctx, None)
    assert res["result"] == "changed" and res["coverage"] == pytest.approx(round(2 / 3, 4))
    assert "names 3, with a chain 2, contracts 4" in res["note"] and "(done)" in res["note"]
    assert "calls 6" in res["note"] and "quoted 100.0 %" in res["note"]
    assert res["next_check_due"] == (SESSION + timedelta(days=1)).isoformat()


def test_a_fetch_only_run_stopped_by_its_budget_stays_due_the_same_session(alpaca, monkeypatch):
    # #2033: the hourly fetch pass runs with --no-duckdb, so check() is not called; the night must stay due
    monkeypatch.setattr(ac, "RUN_BUDGET_S", 0)
    row = base.run_request({"dataset": ac.NAME, "params": {"no_duckdb": True}}, sleep=lambda s: None)
    assert not ac.done_path(SESSION).exists()
    assert str(row["next_check_due"])[:10] == SESSION.isoformat(), "the next pass goes on where this one stopped"
    monkeypatch.setattr(ac, "RUN_BUDGET_S", 3600)
    row = base.run_request({"dataset": ac.NAME, "params": {"no_duckdb": True}}, sleep=lambda s: None)
    assert ac.done_path(SESSION).exists()
    assert str(row["next_check_due"])[:10] > SESSION.isoformat(), "a done night waits for the next session"


# ── #1954: a name Alpaca does not list, and a night of the whole universe ────────────────────────────────────────

def refusing(answer, unknown: str, path_key: str):
    """``answer`` behind Alpaca's measured 422 for a batch that holds ``unknown`` (8 Dec 2026: ``{"code": 42210000,
    "message": "invalid underlying symbols: CRMT"}``): the whole batch is refused while the name is in it."""
    def wrapped(request):
        q = {k: v[0] for k, v in parse_qs(urlparse(str(request.url)).query).items()}
        if unknown in q[path_key].split(","):
            body = {"code": 42210000, "message": f"invalid underlying symbols: {unknown}"}
            return 422, json.dumps(body).encode(), {"content-type": "application/json"}
        return answer(request)
    return wrapped


def test_a_name_alpaca_does_not_list_is_left_out_and_the_batch_asked_again(http_mock, monkeypatch):
    monkeypatch.setattr(read, "my_universe", lambda kinds=(): [
        {"ticker": "AAA", "kind": "stock"}, {"ticker": "CRMT", "kind": "stock"}, {"ticker": "SPY", "kind": "etf"}])
    http_mock.add("/v2/options/contracts", refusing(contracts_answer, "CRMT", "underlying_symbols"))
    http_mock.add("/v2/stocks/bars", bars_answer)
    http_mock.add("/v1beta1/options/snapshots/", snapshots_answer)
    ctx, out = run()
    lst = http_mock.calls("/v2/options/contracts")
    first = parse_qs(urlparse(str(lst[0].url)).query)["underlying_symbols"][0]
    again = parse_qs(urlparse(str(lst[1].url)).query)["underlying_symbols"][0]
    assert first == "AAA,CRMT,SPY" and again == "AAA,SPY", "asked again without the refused name"
    assert ac.read_refused(SESSION) == ["CRMT"] and ac.done_path(SESSION).exists() and len(out) == 3
    assert "not listed by Alpaca, left out: 1 (CRMT)" in ac.DATASET.check(ctx, None)["note"]


def test_a_refusal_that_names_no_name_of_the_batch_still_fails(http_mock):
    def refuse(request):
        return 422, json.dumps({"code": 42210000, "message": "invalid expiration_date_lte"}).encode(), \
            {"content-type": "application/json"}
    http_mock.add("/v2/options/contracts", refuse)
    with pytest.raises(base.SourceError, match="HTTP 422: invalid expiration_date_lte"):
        run()                          # Alpaca's own reason is in the error, so the check row says what it was
    assert len(http_mock.calls("/v2/options/contracts")) == 1, "asked once, never in a loop"


def test_a_run_ends_well_inside_the_hourly_storage_fetch():
    # 8 Dec 2026: a 4-hour budget was killed by RC-Store-Fetch's own 120-minute limit before anything was typed. The
    # pass also fetches every other due source, so a run leaves it most of the limit; the night fits one pass.
    from revenuechaser.core import automations
    limit = next(e for e in automations.REGISTRY if e.name == "RC-Store-Fetch").settings.limit_minutes * 60
    assert ac.RUN_BUDGET_S <= limit / 2, "a chain run leaves the pass at least half its limit"
    calls = 6_137                     # the whole night of 7 Dec 2026 (8,195 names, 5,202 with a chain)
    passes = math.ceil(calls / caps.WINDOWS["alpaca"][0] * 60 / ac.RUN_BUDGET_S)
    assert passes == 1
    start, end = ac.window(SESSION)
    assert passes * 3600 < (end - start).total_seconds() / 4, "the night ends in a few hourly passes"
    assert base.long_read(ac.DATASET), "a long read: a run by hand with --no-duckdb holds only its own fetch lock"


def test_a_stage_only_run_carries_the_nights_report_on_its_row(alpaca):
    ctx = base.RunContext(run_id="r1", dataset=ac.NAME, sleep=lambda s: None)
    ctx.skip_build, ctx.as_of = True, SESSION      # the hourly pass and --no-duckdb: no check() runs after it
    ac.DATASET.to_parquet_all(ctx, ac.DATASET.fetch(ctx, SESSION))
    assert any("names 3, with a chain 2, contracts 4" in n and "(done)" in n for n in ctx.notes)
    assert ac.DATASET.check(ctx, None)["note"] is None, "a run that does build says it once, not twice"


# ── Alpaca's own greeks, kept beside ours (avo, 8 Dec 2026 15:44) ─────────────────────────────────────────────────

def test_alpacas_own_iv_and_greeks_are_kept_beside_ours(alpaca, monkeypatch):
    s = snap(5.0, 5.2, "2026-10-26T19:59:58Z")
    s["greeks"] = {"delta": 0.61, "gamma": 0.03, "theta": -0.12, "vega": 0.2, "rho": 0.05}
    s["impliedVolatility"] = 0.42
    monkeypatch.setitem(SNAPS, "AAA", [{occ("AAA", "C", 100): s}])
    run()
    r = rows()[occ("AAA", "C", 100)]
    assert (r["alpaca_iv"], r["alpaca_delta"], r["alpaca_gamma"], r["alpaca_theta"], r["alpaca_vega"],
            r["alpaca_rho"]) == (0.42, 0.61, 0.03, -0.12, 0.2, 0.05)
    assert r["greeks_by"] == "ours" and r["delta"] != 0.61, "ours stay ours"


def test_a_file_typed_before_the_new_columns_is_typed_again(alpaca):
    run()
    final = ac.parquet_path(SESSION, "AAA")
    old = final.with_suffix(".old")
    con = base.scratch_con()
    try:                                       # the file as the first night wrote it: no alpaca_* columns
        con.execute(f"COPY (SELECT * EXCLUDE (alpaca_iv, alpaca_delta, alpaca_gamma, alpaca_theta, alpaca_vega, "
                    f"alpaca_rho) FROM read_parquet({base.sql_path(final)})) TO {base.sql_path(old)} (FORMAT parquet)")
    finally:
        con.close()
    old.replace(final)
    assert not ac.typed_whole(final)
    asked = len(alpaca.requests)
    ctx = base.RunContext(run_id="r2", dataset=ac.NAME, sleep=lambda s: None)
    out = ac.DATASET.to_parquet_all(ctx, ac.DATASET.fetch(ctx, SESSION))
    assert final in out and ac.typed_whole(final)
    assert rows()[occ("AAA", "C", 100)]["alpaca_delta"] == 0.9, "from the raw pages, which kept them"
    assert len(alpaca.requests) == asked, "the night is done: nothing is asked again"


def test_a_night_also_writes_the_per_expiry_sums_the_radar_gate_reads(alpaca):
    from revenuechaser.rcdata.build.options import tables
    run()
    part = tables.partition_path(ac.SOURCE, "option_expiry_liquidity", SESSION)
    con = base.scratch_con()
    try:
        cur = con.execute(f"SELECT * FROM read_parquet({base.sql_path(part)}) ORDER BY ticker")
        cols = [d[0] for d in cur.description]
        got = {r["ticker"]: r for r in (dict(zip(cols, row)) for row in cur.fetchall())}
    finally:
        con.close()
    aaa = got["AAA"]
    assert aaa["expiry"] == date(2026, 11, 20) and aaa["call_open_interest"] == 120
    assert aaa["call_volume"] == 300, "the 110 call last traded on 22 Oct: no volume of the session"
    assert aaa["atm_strike"] == 100.0 and aaa["atm_call_mid"] is not None and aaa["atm_put_mid"] is not None
    assert set(got) == {"AAA", "SPY"}


# ── half days (#2867) ──

HALF_DAY, FULL_DAY = date(2026, 12, 24), date(2026, 12, 23)


def test_a_half_day_closes_at_1300_and_an_etfs_options_at_1315():
    for session, etf, want in ((HALF_DAY, False, "13:00"), (HALF_DAY, True, "13:15"), (FULL_DAY, False, "16:00"),
                               (FULL_DAY, True, "16:15"), (date(2024, 12, 24), False, "16:00")):  # no table for 2024
        assert f"{ac.close_of(session, etf):%Y-%m-%d %H:%M}" == f"{session} {want}"


def test_a_contract_that_expires_on_a_half_day_runs_to_1300():
    at_ = datetime(2026, 12, 24, 13, 0, tzinfo=calendar.NY)
    assert ac.ours(100.0, 100.0, HALF_DAY, "C", 0.5, at_) == (None, "expired at the quote time")
    # one hour left on either day: the same price is the same volatility
    half, _ = ac.ours(100.0, 100.0, HALF_DAY, "C", 0.2, datetime(2026, 12, 24, 12, 0, tzinfo=calendar.NY))
    full, _ = ac.ours(100.0, 100.0, FULL_DAY, "C", 0.2, datetime(2026, 12, 23, 15, 0, tzinfo=calendar.NY))
    assert half["iv"] == pytest.approx(full["iv"])


def test_a_half_days_rows_age_from_1300():
    """A quote of 13:00:30 is of the close on 24 December and three hours old on the 23rd."""
    listed = {"X": {"expiration_date": "2027-01-15", "type": "call", "strike_price": "100"}}
    for session, close, etf, want in ((HALF_DAY, "13:00", False, False), (HALF_DAY, "13:15", True, False),
                                      (FULL_DAY, "16:00", False, True), (FULL_DAY, "16:15", True, True)):
        snap = {"X": {"latestQuote": {"bp": 2.0, "ap": 2.2, "t": f"{session}T18:00:30Z"}}}
        (row,), dropped = ac.rows_of(session, "AAA", [snap], listed, 100.0, etf, {})
        assert (row["quote_stale"], dropped) == (want, 0), session
        assert ac.quote_cutoff_of(session, "AAA", {"AAA"} if etf else set()) == f"{session}T{close}:00-05:00"
