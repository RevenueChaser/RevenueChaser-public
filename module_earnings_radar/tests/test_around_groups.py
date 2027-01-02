"""The averages of "Moves around earnings" (C47): who beat, which reports count, how many an average needs, the fund the
company is read against and the priced move. Offline; every price is invented."""
from __future__ import annotations

from datetime import date
from unittest import mock

import pytest

from revenuechaser.module_earnings_radar import around, v2_split
from revenuechaser.module_earnings_radar.tests import around_rows as rows
from revenuechaser.module_earnings_radar.tests import radar_rows


def _answer(card=rows.CARD, **stores):
    with rows.stores(**stores):
        return around.answer(rows.TICKER, card, rows.TODAY)


def test_beat_is_above_the_estimate_equal_is_not_and_without_an_estimate_it_is_neither():
    got = _answer()
    assert [r["beat"] for r in got["reports"]] == [True, False, True, True, False, False, True, None]
    whole = got["windows"]["8"]["own"]
    assert (whole["all"]["n"], whole["beat"]["n"], whole["not"]["n"]) == (8, 4, 3)
    assert got["windows"]["4"]["own"]["all"]["n"] == 4


def test_the_line_marks_where_the_eps_numbers_change_kind():
    assert [r["cut"] for r in _answer()["reports"]] == [False, True, False, False, False, False, False, False]


def test_the_mean_is_the_mean_of_the_lines_and_the_figures():
    got = _answer()
    lines = [r["own"]["line"] for r in got["reports"]]
    assert got["windows"]["8"]["own"]["all"]["line"][25] == pytest.approx(sum(line[25] for line in lines) / 8)
    assert got["windows"]["8"]["own"]["mean"][3] == pytest.approx(sum(m for *_, m in rows.REPORTS) / 8)
    assert got["windows"]["8"]["own"]["rose"][3] == [5, 8]


def test_a_report_on_a_day_the_history_does_not_know_is_shown_and_not_counted():
    got = _answer(history=[{"period_end": date(2025, 3, 31), "report_date": date(2025, 4, 10)},
                           {"period_end": date(2025, 6, 30), "report_date": date(2025, 7, 25)}])       # a session later: the same report
    assert [r["unsure"] for r in got["reports"] if r["unsure"]] == ["2025-04-10"] and len(got["reports"]) == 8
    assert got["windows"]["8"]["own"]["all"]["n"] == 7


def test_an_average_needs_four_reports_and_a_side_two():
    got = _answer(reported=rows.earnings(rows.REPORTS[:3]))["windows"]["8"]["own"]
    assert got["all"] == {"n": 3, "line": None, "partial": None} and got["mean"] == [None] * 7
    assert got["beat"]["line"] is not None and got["not"] == {"n": 1, "line": None, "partial": None}
    assert got["rose"][3] == [2, 3], "the count stands on its own"


def test_an_average_says_from_which_day_fewer_reports_stand_behind_it():
    got = rows.answers()["fresh"]
    line = got["windows"]["8"]["own"]["all"]
    newest = got["reports"][0]["own"]["line"]
    assert line["partial"] == next(i for i, v in enumerate(newest) if v is None) and line["line"][40] is not None
    assert got["coming"] is None and got["implied"]["up"] == pytest.approx((1 + newest[20]) * 1.064 - 1)


def test_against_the_fund_of_the_industry_group_then_the_sectors():
    got = _answer()
    first = got["reports"][0]
    assert got["sector"] == {"fund": rows.FUND, "name": "Capital Goods"}
    assert first["rel"]["moves"][3] == pytest.approx(0.05 - 0.001) and first["rel"]["line"][0] == 0
    both = [*rows.bars(rows.TICKER, rows.jumps(), 0.002), *rows.bars(rows.SECTOR_FUND, {}, 0.001)]
    assert _answer(closes=both)["sector"] == {"fund": rows.SECTOR_FUND, "name": "Industrials"}, "the group's fund has no stored close"
    assert _answer(ggroup="2030", closes=both)["sector"]["fund"] == rows.SECTOR_FUND, "the group has no fund"
    alone = _answer(closes=rows.bars(rows.TICKER, rows.jumps(), 0.002))
    assert alone["sector"] is None and alone["reports"][0]["rel"] is None and alone["windows"]["8"]["rel"]["all"]["n"] == 0


def test_without_the_industry_list_the_companys_own_lines_stand():
    def unreadable():
        raise around.read.JobListUnreadable("no list")
    with rows.stores(), mock.patch.object(around.rotation_reference, "industry_groups", unreadable):
        got = around.answer(rows.TICKER, rows.CARD, rows.TODAY)
    assert got["sector"] is None and got["windows"]["8"]["own"]["all"]["n"] == 8


def test_an_estimate_that_is_no_number_puts_a_report_on_neither_side():
    got = _answer(reported=[{**r, "eps_estimate": float("nan")} for r in rows.earnings()])
    assert {(r["est"], r["beat"]) for r in got["reports"]} == {(None, None)} and got["windows"]["8"]["own"]["not"]["n"] == 0


def test_the_priced_move_opens_at_the_last_close_and_is_as_large_down_as_up():
    got = _answer()
    level = got["coming"]["own"]["line"][20]
    assert got["implied"] == {"pct": pytest.approx(0.064), "up": pytest.approx((1 + level) * 1.064 - 1), "down": pytest.approx((1 + level) * 0.936 - 1)}
    assert _answer({**rows.CARD, "implied": 0})["implied"] is None


def test_the_coming_report_is_in_no_average_and_no_provider_part_is_promised():
    got = _answer()
    assert got["coming"]["day"] not in [r["day"] for r in got["reports"]] and got["windows"]["8"]["own"]["all"]["n"] == 8
    assert got["flow"] is None, "no option day is stored"


def test_what_is_missing_is_said():
    assert _answer(reported=[])["none"] == "No past report is stored for this company."
    assert _answer(closes=[])["none"] == "No price is stored for this company."
    assert _answer(None)["why"] == "This company is not on the Radar's page, so no coming report is drawn."


def test_the_card_is_read_from_the_boards_own_page(tmp_path):
    path = tmp_path / "page.html"
    radar_rows.write_page(path, radar_rows.cards())
    page = v2_split.answer(path)
    assert around.card_of(page, "ZQAA") == {"day": "2026-12-24", "session": "AM", "implied": 6.4, "unconfirmed": False}
    assert around.card_of(page, "ZQNO") is None


def test_the_sample_file_is_the_answer():
    assert rows.SAMPLE.read_text(encoding="utf-8") == rows.text(), "run python -m revenuechaser.module_earnings_radar.tests.around_rows"
