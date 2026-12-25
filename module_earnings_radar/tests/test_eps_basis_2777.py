"""The Beat/miss cells and the drawer say where Alpha Vantage's EPS numbers change (#2777). Invented numbers, no company's."""
from __future__ import annotations

import json
import re
from datetime import date
from types import SimpleNamespace

import pytest

from revenuechaser.module_earnings_radar import pipeline, report, shown, store_reads, v2_split
from revenuechaser.rcdata import read

AV, UW, YAHOO = "alphavantage/earnings", "uw/earnings", "yfinance/earnings"
#: Eight reports, newest first: two after the break, six before it.
DAYS = [("2026-09-30", "2026-10-29"), ("2026-06-30", "2026-07-30"), ("2026-03-31", "2026-04-30"), ("2025-12-31", "2026-01-29"),
        ("2025-09-30", "2025-10-30"), ("2025-06-30", "2025-07-31"), ("2025-03-31", "2025-05-01"), ("2024-12-31", "2025-01-30")]


def _rows(*sources, n=8, surprise=5.0) -> list[dict]:
    sources = sources or (AV,) * n
    return [{"cik": "1", "ticker": "ZQ", "period_end": date.fromisoformat(end), "report_date": date.fromisoformat(day), "eps_reported": 1.05,
             "eps_estimate": 1.0, "surprise_pct": surprise, "source": source} for (end, day), source in zip(DAYS, sources)]


def _cell(monkeypatch, rows) -> str:
    monkeypatch.setattr(read, "earnings_reported", lambda cik=None: list(reversed(rows)))
    monkeypatch.setattr(read, "fundamental_companies", lambda tickers: [{"ticker": "ZQ", "cik": "1"}])
    return report._beat_miss_cell(SimpleNamespace(beat_history=store_reads.beat_history("ZQ")))


def _chips(html: str) -> list[dict]:
    return v2_split._beats(v2_split.tree(f"<td>{html}</td>").one("td"))["chips"]


@pytest.mark.parametrize(("source", "day", "basis"), [
    (AV, date(2026, 6, 18), "before"), (AV, date(2026, 6, 22), "after"), (AV, "2026-06-21", "before"),
    (UW, date(2026, 6, 18), "before"), (UW, date(2026, 7, 30), "after"),
    (YAHOO, date(2026, 6, 18), "yahoo"), (YAHOO, date(2026, 7, 30), "yahoo"), (AV, None, "before"),
])
def test_the_report_day_and_the_source_say_which_numbers_a_row_holds(source, day, basis):
    assert shown.eps_basis({"source": source, "report_date": day}) == basis


def test_a_line_stands_before_the_first_report_after_the_break_and_the_run_stops_there(monkeypatch):
    html = _cell(monkeypatch, _rows())
    chips = _chips(html)
    assert [bool(c.get("cut")) for c in chips] == [False] * 6 + [True, False]
    assert ["other EPS basis" in c["tip"] for c in chips] == [True] * 6 + [False] * 2
    assert "2 beat" in html and "8 beat" not in html


def test_the_mark_changes_no_colour_and_no_number(monkeypatch):
    chips = _chips(_cell(monkeypatch, _rows()))
    assert sum(bool(c.get("cut")) for c in chips) == 1
    assert [(c["t"], c["tone"]) for c in chips] == [("+5", "pos")] * 8


def test_only_a_strip_on_two_bases_carries_the_mark_and_the_words(monkeypatch):
    strips = {n: _cell(monkeypatch, _rows(n=n)) for n in (1, 2, 3)}
    assert [("bm-cut" in html, "basis" in html) for html in strips.values()] == [(False, False), (False, False), (True, True)]
    assert "1 beat" in strips[1] and "2 beat" in strips[2] and "2 beat" in strips[3]


def test_a_yahoo_quarter_is_named_and_stands_between_two_lines(monkeypatch):
    html = _cell(monkeypatch, _rows(AV, YAHOO, AV))
    chips = _chips(html)
    assert [bool(c.get("cut")) for c in chips] == [False, True, True] and "Yahoo" in chips[1]["tip"]
    assert "1 beat" in html


def _detail(rows) -> list[dict]:
    return pipeline._build_earnings_detail(shown.past_reports(rows, [], date(2026, 12, 24)))


def test_the_drawer_says_how_many_of_the_shown_quarters_are_on_another_basis(monkeypatch):
    monkeypatch.setattr(pipeline, "today_ny", lambda: date(2026, 12, 24))
    quarters = _detail(_rows())
    assert dict(v2_split._figures(quarters)["eps"])["EPS basis"] == "6 of 8 quarters are on another basis than the newest"
    assert dict(v2_split._figures(quarters[-4:])["eps"])["EPS basis"].startswith("2 of 4 ")
    assert "EPS basis" not in dict(v2_split._figures(quarters[-2:])["eps"])
    assert "EPS basis" not in dict(v2_split._figures([])["eps"])


def test_the_stored_tapes_rows_name_no_source_and_go_by_their_day(monkeypatch):
    monkeypatch.setattr(pipeline, "today_ny", lambda: date(2026, 12, 24))
    tape = [{"report_date": day, "ending_fiscal_quarter": end, "actual_eps": 1.05, "street_mean_est": 1.0} for end, day in DAYS]
    assert [q["eps_basis"] for q in pipeline._build_earnings_detail(tape)] == ["before"] * 6 + ["after"] * 2


def test_v1s_drawer_script_says_the_same_words():
    script = re.search(r"(?s)function renderEpsMetrics\(qs\) \{.*?\n\}", report_source()).group(0)
    assert "quarters are on another basis than the newest" in script


def report_source() -> str:
    from pathlib import Path
    return Path(report.__file__).read_text(encoding="utf-8")


def test_the_card_gets_the_basis_and_rule_r2_does_not():
    """The mark is for show: R2's input carries no basis (a change of the rule is avo's)."""
    from revenuechaser.module_earnings_radar import report_inputs
    assert {q["eps_basis"] for q in shown.past_reports(_rows(), [], date(2026, 12, 24))} == {"before", "after"}
    rows = report_inputs.inputs_of(_rows(), date(2026, 12, 24))
    assert len(rows) == 8 and "basis" not in json.dumps(rows)
