"""The two lists of companies: who stands on several screener boards (``/api/on-boards/v2``, #3544) and option volatility
against its own year (``/api/volatility/v2``, #3545). Offline; every company, run and figure is invented."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from revenuechaser.app import dashboard, on_boards, option_figures, runners, volatility_list
from revenuechaser.app.tests import list_rows as rows
from revenuechaser.app.tests.company_rows import sample_text
from revenuechaser.core import calendar, v2_envelope, view_store
from revenuechaser.rcdata import read


@pytest.fixture(autouse=True)
def served(tmp_path, monkeypatch):
    rows.install(tmp_path / "boards", monkeypatch)
    dashboard._LISTS_MEMO.clear()
    yield
    dashboard._LISTS_MEMO.clear()


def _get(route: str) -> dict:
    r = dashboard.app.test_client().get(f"/api/{route}/v2")
    assert r.status_code == 200
    return r.get_json()


def _by(body: dict) -> dict[str, dict]:
    return {r["t"]: r for r in body["rows"]}


def test_only_picks_count_and_a_company_needs_two_boards():
    got = _by(_get("on-boards"))
    # GRPH has no tier, WNGT tier 0, FRTH only the turnaround pool and Desert, and every company the long-term ranking
    assert set(got) == {"NWND", "FABK", "TLSP", "WDGV", "CNTS", "MRGS", "ADVW", "LTWR", "PRSW"}
    assert {t: r["words"]["n"] for t, r in got.items() if r["cells"]["n"] > 2} == {"NWND": "4 of 5", "FABK": "4 of 5", "TLSP": "3 of 5"}
    assert [got["ADVW"]["cells"][k] for k in ("growth", "lifecycle", "setups")] == ["Balanced", None, "Episodic Pivot"]
    assert got["MRGS"]["cells"]["growth"] == "Strong", "a card the packing keeps whole"


def test_each_board_says_why_in_full_and_short_where_the_cell_is_small():
    nwnd = _by(_get("on-boards"))["NWND"]
    assert nwnd["cells"]["swing"] == nwnd["cells"]["title.swing"] == "Minervini, Weinstein, Qullamaggie, Back over 50-day"
    assert nwnd["words"]["swing"] == "Minervini +3"
    assert nwnd["words"]["fundamentals"] == "Rule of 40, Quality" and "title.fundamentals" not in nwnd["cells"]


def test_two_boards_of_one_kind_are_not_figures_and_price():
    """LTWR: two lists that read prices. PRSW: company figures, and Lifecycle, which reads both and settles nothing."""
    got = _by(_get("on-boards"))
    assert {t for t, r in got.items() if not r["cells"]["both"]} == {"LTWR", "PRSW"}


def test_the_company_cap_is_the_one_shown_and_a_report_has_its_day():
    got = _by(_get("on-boards"))
    assert got["FABK"]["words"]["cap"] == "$48.7B", "both share classes"
    assert [(got[t]["words"]["report"], got[t]["cells"]["until"]) for t in ("CNTS", "ADVW", "MRGS", "PRSW")] == [
        ("23 Dec", "today"), ("24 Dec", "tomorrow"), ("1 Jan", "in 9 days"), ("\u2014", None)]


def test_a_board_far_behind_is_marked_and_one_that_cannot_be_read_is_said_and_not_counted():
    strip = {s["label"]: s for s in _get("on-boards")["strip"]}
    assert strip["Lifecycle"] == {"label": "Lifecycle", "value": "3", "note": "11 Dec, older than the others", "warn": True}
    assert strip["Fundamentals"]["note"] == "22 Dec, company figures" and not strip["Fundamentals"]["warn"]
    v2_envelope.envelope_path(runners.LIFECYCLE_LATEST).unlink()
    v2_envelope.envelope_path(runners.SWING_LATEST).write_bytes(b"half a file")
    body = _get("on-boards")
    strip = {s["label"]: s for s in body["strip"]}
    assert strip["Lifecycle"]["note"] == "has not run yet" and strip["Swing Potential"]["note"].startswith("Could not be read")
    assert _by(body)["FABK"]["words"]["n"] == "3 of 3"


def test_an_answer_is_kept_until_a_board_runs_and_never_when_a_read_failed(monkeypatch):
    made, real = [], on_boards.answer
    monkeypatch.setattr(on_boards, "answer", lambda: made.append(1) or real())
    _get("on-boards"), _get("on-boards")
    assert len(made) == 1
    rows.write("SWING_LATEST", "2026-12-23", {"rows": [], "reclaims": []})
    assert "MRGS" not in _by(_get("on-boards")) and len(made) == 2
    v2_envelope.envelope_path(runners.SWING_LATEST).write_bytes(b"half a file")
    _get("on-boards"), _get("on-boards")
    assert len(made) == 4


def test_no_run_at_all_is_said():
    for file in rows.boards():
        v2_envelope.envelope_path(getattr(runners, file)).unlink()
    body = _get("on-boards")
    assert (body["rows"], body["asof"], body["message"]) == ([], None, "No screener board has a run to read yet.")


def test_every_figure_is_the_ticker_pages_own():
    """The list asks for all names in one read, the ticker page for one: the same numbers, to the last digit that counts."""
    for r in _get("volatility")["rows"]:
        own = option_figures.volatility(r["t"], rows.TODAY)
        assert r["cells"]["iv"] == pytest.approx(own["iv30"]), r["t"]
        for key, mine in (("iv_rank", "rank"), ("iv_rv", "gap")):
            assert (r["cells"][mine] is None) == (own[key] is None), (r["t"], key)
            if own[key] is not None:
                assert r["cells"][mine] == pytest.approx(own[key], abs=1e-3), (r["t"], key)


def test_a_rank_needs_a_year_and_a_range_and_realized_needs_the_same_session():
    got = _by(_get("volatility"))
    assert [t for t, r in got.items() if r["cells"]["rank"] is None] == ["FRTH", "PRSW"]          # a flat year, 60 sessions
    assert [t for t, r in got.items() if r["cells"]["rv"] is None] == ["MRGS"]                    # its bars end a session earlier
    assert got["NWND"]["words"] | {"report": ""} == {"rank": "94", "iv": "62.0%", "rv": got["NWND"]["words"]["rv"],
                                                     "gap": got["NWND"]["words"]["gap"], "cap": "$12.4B", "report": ""}
    assert got["GRPH"]["words"]["gap"].startswith("\u2212")


def test_an_old_volatility_shows_its_day_and_one_past_a_week_is_counted_and_left_out():
    body = _get("volatility")
    got = _by(body)
    assert got["GRPH"]["cells"]["day"] == "18 Dec" and got["NWND"]["cells"]["day"] is None
    assert "WNGT" not in got and {s["label"]: s["value"] for s in body["strip"]}["Left out"] == "1"


def test_the_strip_counts_what_the_picks_keep():
    body = _get("volatility")
    strip = {s["label"]: int(s["value"]) for s in body["strip"]}
    high, low = (o["test"] for o in body["picks"][0]["options"][1:])
    marks = [r["cells"]["mark"] for r in body["rows"] if r["cells"]["mark"] is not None]
    assert strip["IV rank 80 or more"] == sum(m >= high["min"] for m in marks) == 3
    assert strip["IV rank 20 or less"] == sum(m <= low["max"] for m in marks) == 3


def test_a_year_is_one_row_per_source_without_a_fault_of_the_quotes():
    start = rows.TODAY - timedelta(days=option_figures.IV_DAYS)
    got = {(r["ticker"], r["source"]): r for r in read.iv_year(start, 252, 5.0)}
    assert set(got) >= {("NWND", "thetadata"), ("NWND", "ibkr")}
    fabk = got["FABK", "thetadata"]
    assert (fabk["iv"], fabk["high"], fabk["stored"]) == (0.34, pytest.approx(0.58), 259), "2147 is no volatility, and 60 days is another tenor"
    assert got["NWND", "thetadata"]["session_date"] == rows.EVENING


def test_an_empty_store_says_so():
    rows.store_iv([])
    body = _get("volatility")
    assert (body["rows"], body["asof"], body["message"]) == ([], None, "No option volatility is stored yet.")


def test_the_volatility_list_is_made_again_when_a_store_changes_or_the_day_does(monkeypatch):
    made, real = [], volatility_list.answer
    monkeypatch.setattr(volatility_list, "answer", lambda: made.append(1) or real())
    _get("volatility"), _get("volatility")
    assert len(made) == 1
    monkeypatch.setattr(calendar, "today_ny", lambda: date(2026, 12, 24))
    _get("volatility")
    assert len(made) == 2
    rows.store_iv(rows.iv_rows()[:500])
    _get("volatility")
    assert len(made) == 3


@pytest.mark.parametrize("route", ["on-boards", "volatility"])
def test_another_site_starts_neither(route):
    r = dashboard.app.test_client().get(f"/api/{route}/v2", headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403


def test_a_saved_view_keeps_the_picks_and_nothing_else():
    view = {"tab": "high", "page": "none", "list": "core", "query": "wood grove", "sort": {"key": "rank", "direction": "asc"}}
    for screen in ("module_on_boards", "module_volatility"):
        view_store.validate(screen, {"v": 1, "screen": view})
        for bad in ({**view, "tab": "../x"}, {**view, "side": "C"}):
            with pytest.raises(view_store.ViewError):
                view_store.validate(screen, {"v": 1, "screen": bad})


def test_the_web_sample_is_what_the_routes_answer(tmp_path, monkeypatch):
    got = rows.web_sample(tmp_path / "again", monkeypatch)
    assert json.loads(rows.SAMPLE.read_text(encoding="utf-8")) == json.loads(sample_text(got))
