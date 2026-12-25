"""RC-public #2910: a shown column of a board that goes empty is named from that day."""
from __future__ import annotations

import gzip
import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from revenuechaser.app import column_fill, dashboard, jobs, runners, runview
from revenuechaser.core.calendar import AMS
from revenuechaser.core.reporting_common import payload_path
from revenuechaser.core.v2_envelope import envelope_path
from revenuechaser.module_earnings_radar.tests import radar_rows
from revenuechaser.rcdata import ops

RADAR = "module_earnings_radar"
SCREENS = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "screener"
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
    (0, True), (0.0, True), (False, True), ("0.0%", True), ("— +4%", True), ("flip N/A", True), ([None, 2.0], True)])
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


def test_every_listed_column_names_a_counted_board_and_an_issue():
    for (board, column), issue in column_fill.EMPTY_ON_PURPOSE.items():
        assert board in column_fill.READERS and column and issue > 0


def test_a_board_without_a_page_is_not_counted(monkeypatch, tmp_path):
    monkeypatch.setattr(runners, "LIFECYCLE_LATEST", tmp_path / "none.html")
    assert column_fill.after_job(["module_lifecycle", "module_welcome"]) == {}
