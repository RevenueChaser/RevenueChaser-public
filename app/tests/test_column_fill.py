"""RC-public #2910: a shown column of a board that goes empty is named from that day."""
from __future__ import annotations

import gzip
import json
import math
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from revenuechaser.app import column_fill, dashboard, jobs, runners, runview
from revenuechaser.core.calendar import AMS
from revenuechaser.core.reporting_common import payload_path
from revenuechaser.core.v2_envelope import envelope_path
from revenuechaser.core.v2_parts import part_path
from revenuechaser.module_earnings_radar.tests import radar_rows
from revenuechaser.rcdata import ops

RADAR = "module_earnings_radar"
LISTED = dict(column_fill.EMPTY_ON_PURPOSE)
WEB = Path(__file__).resolve().parents[2] / "v2" / "web" / "src"
SCREENS = WEB / "screener"
#: What Unusual Whales took with it on 9 Dec 2026.
LOST = {"current_price": "", "gex_put_wall": "", "gex_gamma_magnet": "", "gex_gamma_flip": "", "gex_call_wall": "", "since_er_chart": "",
        "earn_m4_pct": "", "earn_m3_pct": "", "earn_m2_pct": "", "earn_m1_pct": "", "edge_ratio": 0.0, "edge_median_realized": 0.0}


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    """The day of a count, set by a test with ``clock[0] = ...``."""
    clock = [datetime(2026, 12, 8, 12, tzinfo=AMS)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0].astimezone(tz)
    monkeypatch.setattr(column_fill, "datetime", Clock)
    return clock


@pytest.fixture
def run(monkeypatch, tmp_path, _clock):
    """``run(day, names, **changes)``: a job writes the Radar's page of ``names`` companies; returns its row of the run log."""
    monkeypatch.setattr(runners, "EARNINGS_LATEST", tmp_path / "earnings_radar_latest.html")
    monkeypatch.setattr(column_fill, "EMPTY_ON_PURPOSE", {})          # the cards' Edge is filled; on the live board it is listed
    monkeypatch.setattr(jobs, "_RUNNERS", {})
    monkeypatch.setattr(jobs, "_PRODUCES", {})
    monkeypatch.setattr(jobs, "_LANE", {})
    monkeypatch.setattr(jobs, "_ensure_worker", lambda: None)

    def press(day: int, names: int = 12, end=None, **changes) -> dict:
        _clock[0] = datetime(2026, 12, day, 12, tzinfo=AMS)
        full = replace(radar_rows.cards()[0], **changes)

        def runner(uw, **_):
            radar_rows.write_page(runners.EARNINGS_LATEST, [replace(full, ticker=f"ZQ{i:02d}") for i in range(names)])
            if end:
                raise end
            return {"counts": {"cards": names}}
        jobs.register("t_radar", runner, [RADAR], requires_uw=False)
        job_id = jobs.submit("t_radar")
        jobs.execute(job_id)
        assert jobs.get(job_id)["status"] == "done"
        return next(r for r in ops.job_runs() if r["run_id"] == job_id)
    return press


def said() -> list[tuple]:
    answer = dashboard.app.test_client().get("/api/column-fill").get_json()
    assert answer["ok"]
    return [(i["name"], i["label"], i["kind"], i["since"]) for i in answer["empty"]]


GONE = [("Earnings Radar", label, "went", "2026-12-09") for label in ("Edge", "GEX profile", "Price", "Return since print", "Since ER")]


def test_the_columns_a_lost_source_empties_are_named_with_their_day(run):
    before = run(8)
    assert said() == []
    after = run(9, **LOST)
    assert said() == GONE
    assert before["counts"]["cards"] == 12 and before["counts"]["fill"][RADAR]["rows"]["cols"]["price"] == 12
    assert after["counts"]["fill"][RADAR]["rows"]["rows"] == 12 and after["counts"]["fill"][RADAR]["rows"]["cols"]["price"] == 0


def test_a_named_column_keeps_its_day_until_it_has_values_again(run):
    run(8)
    for day in (9, 10, 11, 14, 15):
        run(day, **LOST)
    assert said() == GONE
    run(16)
    assert said() == []


def test_a_page_of_one_name_raises_nothing_and_clears_nothing(run):
    run(8)
    assert run(9, names=1, **LOST)["counts"]["fill"][RADAR]["rows"]["rows"] == 1
    assert said() == []
    run(9, **LOST)
    run(10, names=1)
    assert said() == GONE


def test_a_column_empty_on_the_first_page_is_named_as_that(run):
    run(8, current_price="")
    assert said() == [("Earnings Radar", "Price", "start", "2026-12-08")]


def test_a_job_that_ends_with_a_message_is_counted_too(run):
    row = run(8, end=jobs.JobMessage("kept", counts={"cards": 12}))
    assert row["counts"]["cards"] == 12 and row["counts"]["fill"][RADAR]["rows"]["rows"] == 12


def test_a_listed_column_that_has_values_again_is_named_for_its_entry(run, monkeypatch):
    monkeypatch.setattr(column_fill, "EMPTY_ON_PURPOSE", {(RADAR, "price"): 1})
    run(8, current_price="")
    assert said() == []
    run(9)
    assert said() == [("Earnings Radar", "Price", "listed", None)]


@pytest.mark.parametrize("fault", [ValueError("no board"), OSError("disk")])
def test_a_fault_in_the_count_costs_the_job_nothing(run, monkeypatch, fault):
    def broken(_page):
        raise fault
    monkeypatch.setitem(column_fill.READERS, RADAR, ("Earnings Radar", "EARNINGS_LATEST", broken))
    assert run(8)["counts"] == {"cards": 12}


def test_an_unreadable_ops_store_is_an_answer(monkeypatch):
    def down(_topic):
        raise OSError("no ops store")
    monkeypatch.setattr(ops, "setting_changes", down)
    answer = dashboard.app.test_client().get("/api/column-fill")
    assert (answer.status_code, answer.get_json()) == (200, {"ok": False, "error": "OSError"})


def test_the_runs_tab_leaves_the_counts_per_column_out(run):
    assert runview.view_row(run(8))["counts"] == {"cards": 12}


@pytest.mark.parametrize("value, shown", [
    (None, False), ("", False), ("—", False), (" N/A ", False), ("— — —", False), (float("nan"), False), ([], False), ([None, "—"], False),
    (0, True), (0.0, True), (False, True), ("0.0%", True), ("— +4%", True), ("flip N/A", True), ([None, 2.0], True), ("Unclassified", False)])
def test_what_counts_as_a_value(value, shown):
    assert column_fill.filled(value) is shown


def _page(rows, **cols):
    return {"rows": {"rows": rows, "cols": {k: [k.upper(), n] for k, n in cols.items()}}}


def _since(*pages):
    """The columns named after ``pages``, counted on days 1, 2, 3 ..."""
    state = {}
    for day, page in enumerate(pages, 1):
        state = column_fill.judged(page, state, day)
    return {k.removeprefix("rows."): (v["since"], v["kind"]) for k, v in state.items() if v["now"] == "e" and "since" in v}


def test_a_column_goes_when_almost_no_row_has_it_any_more():
    full = _page(100, a=100, b=5, c=20, d=1)
    assert _since(full, _page(100, a=2, b=1, c=1, d=0)) == {"c": (2, "went"), "d": (1, "start")}     # a: 2 of 100 still, b: never filled
    assert _since(full, _page(100, a=100)) == {}                                                      # the page has the others no more


def test_a_page_between_empty_and_filled_decides_nothing():
    pages = [_page(100, c=n) for n in (20, 1, 5, 5)]
    assert _since(*pages) == {}
    assert _since(*pages, _page(100, c=0)) == {"c": (2, "went")}
    assert _since(*pages, _page(100, c=10), _page(100, c=0)) == {"c": (6, "went")}


def test_a_short_table_must_miss_enough_values():
    assert _since(_page(80, c=16, d=80), _page(20, c=0, d=0)) == {"d": (2, "went")}          # c: four of 20 may be none by chance
    assert _since(_page(80, c=16), _page(20, c=0), _page(30, c=0)) == {"c": (3, "went")}


def test_a_thin_column_of_a_small_table_keeps_its_share():
    for had in (5, 6, 7):                                       # #3512: 5 of 40 was kept as a tenth, so as 4
        assert _since(_page(40, c=had), _page(40, c=0)) == {"c": (2, "went")}, had


def test_a_new_quarters_column_is_not_named_while_its_filings_arrive():
    assert _since(_page(100, sh_x=0, ch_x=0)) == {}
    assert _since(_page(100, sh_x=0), _page(100, sh_x=50), _page(100, sh_x=0)) == {"sh_x": (3, "went")}


def test_the_rule_on_the_radars_pages_of_december():
    """The rows with a value on the pages of 11 Dec, 23 Dec (three) and 24 Dec 2026, as counted on copies of them (#2910)."""
    rows = (51, 82, 82, 82, 80)
    cols = {"price": (0, 0, 0, 0, 80), "gex": (0, 1, 1, 1, 16), "stkVol": (50, 0, 0, 75, 79), "tradeBy": (3, 18, 18, 18, 15),
            "mcap": (0, 0, 0, 0, 0)}
    pages = [_page(n, **{c: v[i] for c, v in cols.items()}) for i, n in enumerate(rows)]
    lost = {"price": (1, "start"), "gex": (1, "start"), "mcap": (1, "start")}
    assert [_since(*pages[:i]) for i in range(1, 6)] == [lost, {**lost, "stkVol": (2, "went")}, {**lost, "stkVol": (2, "went")}, lost,
                                                       {"mcap": (1, "start")}]
    assert _since(*pages, _page(80, gex=1, price=0, tradeBy=0)) == {"gex": (6, "went"), "price": (6, "went"), "tradeBy": (6, "went")}


# ── the other boards, on the samples their v2 screens are tested with ──

def _write(path: Path, data) -> None:
    path.write_bytes(gzip.compress(json.dumps(data).encode()))


@pytest.mark.parametrize("board, sample, constant", [
    ("module_swing_potential", "swing", "SWING_LATEST"), ("module_fundamentals", "fundamentals", "FUNDAMENTALS_LATEST"),
    ("module_lifecycle", "lifecycle", "LIFECYCLE_LATEST")])
def test_every_column_a_screener_draws_is_found_in_its_rows(monkeypatch, tmp_path, board, sample, constant):
    page = tmp_path / "board.html"
    monkeypatch.setattr(runners, constant, page)
    envelope = json.loads((SCREENS / f"{sample}.sample.json").read_text(encoding="utf-8"))
    _write(envelope_path(page), envelope.get("envelope", envelope))
    counts = column_fill.count(board)
    assert counts["rows"]["rows"] >= 4
    assert [c for c, (_, n) in counts["rows"]["cols"].items() if n == 0] == []
    if board == "module_fundamentals":
        assert [c for c, (_, n) in counts["turnaround"]["cols"].items() if n == 0] == []
        assert {label.split()[0] for label, _ in counts["turnaround"]["cols"].values()} == {"Turnaround"}


def test_each_list_of_chart_setups_is_counted_under_its_own_name(monkeypatch, tmp_path):
    page = tmp_path / "board.html"
    monkeypatch.setattr(runners, "CHART_SETUPS_LATEST", page)
    _write(envelope_path(page), json.loads((SCREENS / "chartSetups.sample.json").read_text(encoding="utf-8"))["envelope"])
    counts = column_fill.count("module_chart_setups")
    assert {table: c["rows"] for table, c in counts.items()} == {"episodic_pivot": 3, "squeeze": 2, "ema200_touch": 2}
    assert [c for t in counts.values() for c, (_, n) in t["cols"].items() if n == 0] == []


def test_asymmetric_growths_packed_cards_are_counted(monkeypatch, tmp_path):
    from revenuechaser.module_asymmetric_growth import report
    page = tmp_path / "ag.html"
    monkeypatch.setattr(runners, "ASYMMETRIC_GROWTH_LATEST", page)
    envelope = json.loads((SCREENS / "ag.sample.json").read_text(encoding="utf-8"))["envelope"]
    data = envelope["data"]                  # v2's view holds the payload's rows by column (``v2_split.split``)
    rows = [None if str(i) in data["odd"] else row for i, row in enumerate(zip(*data["columns"]))]
    _write(payload_path(page), {**data, "schema": report.PAYLOAD_SCHEMA, "rows": rows})
    counts = column_fill.count("module_asymmetric_growth")["rows"]
    assert list(counts["cols"]) == [c["key"] for c in envelope["layout"]["panels"][0]["body"]["columns"]]
    assert counts["rows"] >= 9 and [c for c, (_, n) in counts["cols"].items() if n == 0] == []


def test_sec_13fs_cells_are_counted_by_their_place(monkeypatch, tmp_path):
    page = tmp_path / "sec_13f.html"
    monkeypatch.setattr(runners, "SEC_13F_LATEST", page)
    cols = ["sh_2026-06-30", "sh_2026-09-30", "ch_2026-09-30", "value", "holders", "netflow"]
    row = ["T", "Name", "Energy", [["1.2M", 1.2e6, "zero"], ["—", None, "zero"], ["—", None, "zero"], ["$4M", 4e6, "zero"], ["3", 3, "zero"], ["—", None, "zero"]], [], False]
    _write(payload_path(page), {"cols": cols, "rows": [row, row], "fields": {}})
    assert column_fill.count("module_sec_13f") == {"rows": {"rows": 2, "cols": {
        "sh_2026-06-30": ["Shares 2026 Q2", 2], "sh_2026-09-30": ["Shares 2026 Q3", 0], "ch_2026-09-30": ["Change 2026 Q3", 0],
        "value": ["Value ($)", 2], "netflow": ["Net flow", 0]}}}


def _empty(table: dict) -> list[str]:
    return [column for column, (_, n) in table["cols"].items() if n == 0]


@pytest.mark.parametrize("constant, board", [("RELATEDNESS_LATEST", "module_relatedness"), ("VALUE_CHAIN_LATEST", "module_value_chain")])
def test_a_company_boards_rows_and_its_parts_are_counted(monkeypatch, tmp_path, constant, board):
    page = tmp_path / "board.html"
    monkeypatch.setattr(runners, constant, page)
    sample = json.loads((WEB / "relatedness" / "relatedness.sample.json").read_text(encoding="utf-8"))
    parts = sample["parts"]
    if board == "module_value_chain":
        links = [{"dst": "X", "snippet": "sells to X", "share_pct": 12.0}, {"dst": "Y", "snippet": "", "share_pct": None}]
        parts = {"graph-0a": {"tickers": {"ALDR": {"links": links}}}, "vc-head": {"tiles": []}}
    _write(envelope_path(page), {"data": sample["data"]})
    for key, part in parts.items():
        _write(part_path(page, key), {"data": part})
    counts = column_fill.count(board)
    assert counts["rows"]["rows"] == len(sample["data"]["companies"]) and _empty(counts["rows"]) == []
    if board == "module_value_chain":
        assert counts["links"] == {"rows": 2, "cols": {"snippet": ["Link evidence", 1], "share_pct": ["Link share of sales", 1]}}
    else:
        assert counts["peers"]["rows"] >= 10 and _empty(counts["peers"]) == []


def test_co_movements_names_and_groups_are_counted(monkeypatch, tmp_path):
    page = tmp_path / "comovement.html"
    monkeypatch.setattr(runners, "COMOVEMENT_LATEST", page)
    data = json.loads((WEB / "comovement" / "comovement.sample.json").read_text(encoding="utf-8"))["runs"]["residual"]
    _write(envelope_path(page), {"data": data})
    counts = column_fill.count("module_comovement")
    assert (counts["rows"]["rows"], counts["groups"]["rows"]) == (len(data["names"]), len(data["groups"]))
    assert _empty(counts["rows"]) == _empty(counts["groups"]) == []
    at = data["name_keys"].index("sector")
    unknown = len(data["vocab"])
    _write(envelope_path(page), {"data": {**data, "vocab": [*data["vocab"], "Unclassified"],
                                          "names": [[*n[:at], unknown, *n[at + 1:]] for n in data["names"]]}})
    assert _empty(column_fill.count("module_comovement")["rows"]) == ["sector"]


def test_every_column_of_sector_rotations_table_is_counted(monkeypatch):
    from revenuechaser.module_sector_rotation import etf_flow
    from revenuechaser.module_sector_rotation.tests import rotation_rows
    rotation_rows.seed(monkeypatch)
    counts = column_fill.count("module_sector_rotation")
    drawn = (WEB / "rotation" / "data.ts").read_text(encoding="utf-8").split("const COLUMNS", 1)[1].split("\n];", 1)[0]
    shown = dict(re.findall(r"^  \{ key: '(\w+)', label: '([^']+)'", drawn, re.M))
    assert {key: label for key, (label, _) in counts["rows"]["cols"].items()} == {k: v for k, v in shown.items() if k != "ticker"}
    assert counts["rows"]["rows"] == 15 and _empty(counts["rows"]) == _empty(counts["macro"]) == []
    whole, answers = etf_flow.read_fund_flows, [{}]
    monkeypatch.setattr(etf_flow, "read_fund_flows", lambda *a, **k: answers.pop() if answers else whole(*a, **k))
    assert _empty(column_fill.count("module_sector_rotation")["rows"]) == []                     # a read that failed once
    monkeypatch.setattr(etf_flow, "read_fund_flows", lambda *a, **k: {})
    assert _empty(column_fill.count("module_sector_rotation")["rows"]) == ["flow_1w", "flow_4w"]


def _leaps(monkeypatch, *sessions: tuple) -> dict:
    """The count of LEAPS over ``sessions``, newest first: ``(contracts, matched, with an opened share)``."""
    from revenuechaser.rcdata import read
    monkeypatch.setattr(read, "far_contract_sessions", lambda: [
        {"contracts": n, "matched": matched, "with_premium": 0, "with_volume": n, "with_open_interest": n, "with_opened_share": share}
        for n, matched, share in sessions])
    return column_fill.count("module_leaps")


def test_leaps_opened_share_is_counted_on_the_session_whose_open_interest_is_read(monkeypatch):
    counts = _leaps(monkeypatch, (3, 0, 0), (2, 2, 2))
    assert counts["rows"] == {"rows": 3, "cols": {"premium": ["Premium", 0], "volume": ["Volume", 3], "open_interest": ["Open int.", 3]}}
    assert counts["matched"] == {"rows": 2, "cols": {"opened_share": ["Opened share", 2]}}
    assert _leaps(monkeypatch, (3, 1, 1), (2, 2, 2))["matched"]["rows"] == 2                     # the newest is read in part
    assert _empty(_leaps(monkeypatch, (3, 0, 0), (2, 0, 0))["matched"]) == ["opened_share"]      # nothing is matched any more
    assert _leaps(monkeypatch) == {}


def test_the_longest_watch_list_is_counted_on_every_tab(monkeypatch):
    import pandas as pd
    from revenuechaser.module_watchlists import board, store
    names, today = ["AMD", "NVDA", "MU"], date(2026, 12, 22)
    bars = pd.DataFrame([{"ticker": t, "session_date": pd.Timestamp(today - timedelta(days=1300 - i)), "close": (c := 100 + 9 * math.sin(i / (5 + at))),
                          "high": c + 1, "low": c - 1, "volume": 1e6} for at, t in enumerate([*names, board.MARKET_TICKER]) for i in range(1300)])
    monkeypatch.setattr(board.read, "ticker_bars", lambda tickers, **k: bars[bars["ticker"].isin(list(tickers))])
    monkeypatch.setattr(board.read, "latest_market", lambda *a, **k: {t: {"price": 100.0, "market_cap": 1e9} for t in names})
    monkeypatch.setattr(board.calendar, "today_ny", lambda: today)
    monkeypatch.setattr(board.read, "market_series", lambda *a, **k: [])
    monkeypatch.setattr(board.read, "identity", lambda *a, **k: [])
    monkeypatch.setattr(board.read, "option_coverage", lambda tickers: {})
    monkeypatch.setattr(board.option_names, "watch_earnings_names", lambda day: {"SPX"})
    monkeypatch.setattr(board.option_names, "watch_earnings_rows", lambda day: [{"ticker": "SPX", "reasons": ["always"]}])
    monkeypatch.setattr(board, "_financials", lambda parsed, wanted: {p.raw: {"rev": 1e9, "eps": 2.0} for p in parsed})
    store.create_list("Short")
    longest = store.create_list("Long")
    for name in names:
        store.add_symbol(longest, f"NASDAQ:{name}")
    counts = column_fill.count("module_watchlists")
    assert {table: page["rows"] for table, page in counts.items()} == {**dict.fromkeys(("rows", "financials", "performance", "risk", "technicals"), 3), "options": 1}
    assert {table: _empty(page) for table, page in counts.items()} == {
        "rows": [], "financials": ["pe", "beta", "div", "yld"], "performance": [], "risk": [], "technicals": [], "options": ["qto", "ivto"]}
    assert counts["performance"]["cols"]["p1W"][0] == "Performance 1W"


def test_every_listed_column_is_one_its_board_counts(run, monkeypatch):
    counted = {RADAR: run(8)["counts"]["fill"][RADAR]["rows"]["cols"], "module_leaps": _leaps(monkeypatch, (1, 1, 1))["rows"]["cols"]}
    assert LISTED and [(b, c) for b, c in LISTED if c not in counted[b]] == [] and min(LISTED.values()) > 0


def test_a_board_without_a_page_is_not_counted(monkeypatch, tmp_path):
    monkeypatch.setattr(runners, "LIFECYCLE_LATEST", tmp_path / "none.html")
    assert column_fill.after_job(["module_lifecycle", "module_welcome"]) == {}


@pytest.fixture
def due(monkeypatch, tmp_path):
    """Three boards: the list of what was read. ``due.value`` is their column's value, ``due.on[name]`` runs at a read."""
    class Read(list):
        value = 1

    read = Read()
    read.on = {}

    def reader(name):
        def rows(_page):
            read.append(name)
            read.on.get(name, lambda: None)()
            return {"rows": ([{"c": read.value}] * 10, {"c": ("C", lambda row: row["c"])})}
        return rows
    monkeypatch.setattr(column_fill.config, "MARKET_DIR", tmp_path)
    monkeypatch.setattr(column_fill, "_counted", {})
    monkeypatch.setattr(column_fill, "READERS", {"first": ("First", None, reader("first")), "file": ("File", "SWING_LATEST", reader("file")),
                                                 "asked": ("Asked", None, reader("asked"))})
    return read


def test_a_board_is_due_once_after_a_start_and_one_without_a_page_after_each_build(due, tmp_path):
    column_fill.count_due()
    assert due == ["first", "file", "asked"]
    (tmp_path / "prices.20261225T0300.duckdb").touch()             # a build that still runs
    column_fill.count_due()
    assert len(due) == 3
    (tmp_path / "prices.duckdb").touch()
    column_fill.count_due()
    assert due[3:] == ["first", "asked"]
    assert column_fill.after_job(["file", "first", "module_welcome"]) == {"file": {"rows": {"rows": 10, "cols": {"c": 10}}}}
    assert due[5:] == ["file"]                                     # no job waits for a board without a page
    column_fill.count_due()
    assert due[6:] == ["first"]


def test_a_board_that_cannot_be_read_hides_no_other_and_a_name_goes_at_the_next_look(due):
    def broken():
        raise ValueError("broken")
    due.on["first"], due.value = broken, None
    column_fill.count_due()
    assert [i["name"] for i in column_fill.named()] == ["Asked", "File"]
    due.on.clear()
    due.value = 1
    column_fill.count_due()
    assert column_fill.named() == [] and due[3:] == ["first", "file", "asked"]


def test_a_page_a_job_counted_meanwhile_is_not_judged_by_the_older_one(due, monkeypatch):
    judged = []
    monkeypatch.setattr(column_fill, "_judge", lambda counted: judged.append(list(counted)))
    due.on["file"] = lambda: due.on.pop("file") and column_fill.after_job(["file"])       # the job ends while the old page is read
    column_fill.count_due()
    assert judged == [["first"], ["file"], ["asked"]]
    del due[:]
    due.on["first"] = lambda: due.on.pop("first") and column_fill.after_job(["first"])
    column_fill.after_job(["first"])
    column_fill.count_due()
    assert len(judged) == 3 and due == ["first"]                    # read before its job ended: the next look counts it
    column_fill.count_due()
    assert judged[3:] == [["first"]]


def test_home_reads_the_missed_fetch_slots_and_the_dropped_names_3182_3168(monkeypatch):
    from revenuechaser.rcdata import session_names
    from revenuechaser.rcdata.build import due
    slot = {"kind": "market", "slot": "2026-12-28T07:45:00+01:00"}
    monkeypatch.setattr(due, "missed_slots", lambda: [slot])
    ops.sync_issues(session_names.owner("options"), [session_names.ISSUE], [
        (session_names.ISSUE, "iv_daily thetadata 2026-12-17", '{"table": "iv_daily", "names": 4230, "before": 4794}')])
    client = dashboard.app.test_client()
    assert client.get("/api/store-signs").get_json() == {"ok": True, "missed_slots": [slot], "names_dropped": [
        {"kind": "options", "table": "iv_daily", "names": 4230, "before": 4794, "found_on": ops._today()}]}
    monkeypatch.setattr(due, "missed_slots", lambda: 1 / 0)
    assert client.get("/api/store-signs").get_json() == {"ok": False, "error": "ZeroDivisionError"}
