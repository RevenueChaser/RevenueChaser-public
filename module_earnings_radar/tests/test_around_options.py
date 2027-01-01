"""The option days under "Moves around earnings" (#2963, part 5): which session a figure stands on, and the three things a
session can be: traded, read with nothing counted, not read. Offline; every figure is invented."""
from __future__ import annotations

from unittest import mock

from revenuechaser.module_earnings_radar import around
from revenuechaser.module_earnings_radar.tests import around_rows as rows


def _flow(options, reports=rows.REPORTS, **stores):
    times = [rows.evening(day) for day, *_ in reports]
    with rows.stores(reported=rows.earnings(reports), times=times, options=options, **stores):
        return around.answer(rows.TICKER, rows.CARD, rows.TODAY)["flow"]


def test_a_report_after_the_close_ends_on_its_own_day_which_is_not_stored():
    (report,) = _flow(rows.option_days("2026-07-23"))["reports"]
    places = report["places"]
    assert (report["day"], len(places), places[0]["day"], places[-2]["day"]) == ("2026-07-23", 11, "2026-07-09", "2026-07-22")
    assert places[-1] == {"day": "2026-07-23", "why": "the stored sessions end before the report day", "short": None, "leaps": None}


def test_a_report_before_the_open_ends_on_the_last_stored_session():
    with rows.stores(times=[rows.evening("2026-07-22")], reported=rows.earnings([("2026-07-23", 1.22, 1.25, -0.04)]), options=rows.option_days("2026-07-23")):
        got = around.answer(rows.TICKER, rows.CARD, rows.TODAY)
    assert got["reports"][0]["day0"] == "2026-07-22"
    assert [len(got["flow"]["reports"][0]["places"]), got["flow"]["reports"][0]["places"][-1]["day"]] == [10, "2026-07-22"]


def test_nothing_counted_is_not_the_same_as_not_read():
    places = _flow(rows.option_days("2026-07-23", {6: "no data"}))["reports"][0]["places"]
    assert places[2] == {"day": "2026-07-13", "why": "", "short": None, "leaps": None}
    assert places[6] == {"day": "2026-07-17", "why": "no data", "short": None, "leaps": None}
    assert places[4]["short"] == [200_000.0, 125_000.0] and places[4]["leaps"] == [0.0, 310_000.0]
    assert places[5]["short"] is not None and places[5]["leaps"] is None, "each group says it for itself"


def test_the_files_day_may_lie_a_session_beside_ours_and_no_further():
    assert [r["day"] for r in _flow(rows.option_days("2026-04-24"))["reports"]] == ["2026-04-23"]
    assert [r["day"] for r in _flow(rows.option_days("2026-04-22"))["reports"]] == ["2026-04-23"]
    assert _flow(rows.option_days("2026-04-28")) == {"reports": [], "failed": False}, "stored, and none of it fits: the screen says so"
    assert _flow([]) is None, "nothing stored: no word about it"


def test_two_quarters_reported_on_one_day_are_one_report():
    frames = [("2026-07-23", "2026-07-22"), ("2026-07-23", "2026-07-22")]
    with rows.stores(options=rows.option_days("2026-07-23")):
        assert [r["day"] for r in around._flow(rows.TICKER, frames)["reports"]] == ["2026-07-23"]


def test_a_report_of_which_nothing_was_read_is_left_out():
    held = [*rows.option_days("2026-07-23", dict.fromkeys(range(10), "unknown symbol")), *rows.option_days("2026-01-22")]
    assert [r["day"] for r in _flow(held)["reports"]] == ["2026-01-22"]


def test_a_company_without_options_is_told_from_days_that_could_not_be_read():
    unknown = rows.option_days("2026-07-23", dict.fromkeys(range(10), "unknown symbol"))
    assert _flow(unknown) == {"reports": [], "failed": False, "unlisted": ["2026-07-23"]}, "the others were never asked, and nothing is said of them"
    mixed = rows.option_days("2026-01-22", dict.fromkeys(range(10), "no data"))
    assert _flow([*unknown, *mixed]) == {"reports": [], "failed": False}, "one day with another reason: options were there"
    assert "unlisted" not in _flow([*unknown, *rows.option_days("2026-01-22")])


def test_a_failed_read_takes_only_this_part_with_it_and_is_not_kept():
    with rows.stores(), mock.patch.object(around.read, "report_option_days", side_effect=OSError("locked")):
        got = around.answer(rows.TICKER, rows.CARD, rows.TODAY)
    assert got["flow"] == {"reports": [], "failed": True} and len(got["reports"]) == 8 and not around.whole(got)
    assert around.whole({"flow": None}) and around.whole({"flow": {"reports": [], "failed": False}})
