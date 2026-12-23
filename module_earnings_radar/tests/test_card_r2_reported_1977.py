"""The Radar card's R2 reads ``earnings_reported`` and nothing else (#1977, #2276; UW stopped 7 Dec 2026). Offline.

Before this, the card asked UW's ``/stock/{t}/earnings`` (removed with #1860) and fell back to the calendar history;
with UW off, a new card had no R2. Now the card scores the company's quarters reported by today, the same rows ``report_inputs.inputs_of`` reads.
"""
from __future__ import annotations

import json
from datetime import date

from revenuechaser.module_earnings_radar import pipeline, store_reads
from revenuechaser.module_earnings_radar.tests.test_pipeline_score import _make_pipeline
from revenuechaser.rcdata import read

TODAY = date(2026, 12, 8)


def _row(period_end, report_date, actual, estimate, ticker="AAPL", source="alpha_vantage"):
    return {"cik": "320193", "ticker": ticker, "period_end": period_end, "report_date": report_date,
            "eps_reported": actual, "eps_estimate": estimate, "source": source}


REPORTED = [_row("2025-12-31", "2026-01-29", 2.4, 2.1), _row("2026-03-31", "2026-04-30", 1.6, 1.4),
            _row("2026-06-30", "2026-07-30", 1.5, 1.3), _row("2026-09-30", "2026-10-30", 1.8, 1.6),
            # reported after the card's day: never an input
            _row("2026-12-31", "2027-01-28", 9.0, 1.0)]


def _card(monkeypatch, rows, companies=(), tape=None):
    monkeypatch.setattr(read, "earnings_reported", lambda cik=None: list(rows))
    monkeypatch.setattr(read, "fundamental_companies",
                        lambda tickers: [c for c in companies if c["ticker"] in {t.upper() for t in tickers}])
    monkeypatch.setattr(pipeline, "today_ny", lambda: TODAY)
    scr = {"AAPL": {"close": "150.0", "call_volume": "0", "put_volume": "0", "total_open_interest": "0"}}
    cal = {"AAPL": {"earnings_date": "2027-01-28", "full_name": "Apple", "sector": "Technology",
                    "expected_move_perc": 0.05}}
    pipe = _make_pipeline(scr, cal)
    if tape is not None:
        pipe._earnings_tape = {"AAPL": tape}
    return pipe._score("AAPL")


def test_the_card_scores_r2_from_earnings_reported(monkeypatch):
    card = _card(monkeypatch, REPORTED)
    assert (card.rule_audit or {}).get("rule2_guidance", {}).get("available") is True
    series = json.loads(card.raw_packet_json)["r2_series"]
    assert [s["fiscal_date_ending"] for s in series] == ["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
    assert {s["source"] for s in series} == {"alpha_vantage"}


def test_a_company_found_under_its_newest_ticker_keeps_its_older_quarters(monkeypatch):
    rows = [dict(r, ticker="OLDT") for r in REPORTED[:2]] + REPORTED[2:]
    card = _card(monkeypatch, rows)
    assert len(json.loads(card.raw_packet_json)["r2_series"]) == 4


def test_a_second_share_class_reads_its_companys_quarters(monkeypatch):
    # GOOG and GOOGL are one company with one served series, under one of the two tickers.
    rows = [dict(r, ticker="AAPLB") for r in REPORTED]
    companies = [{"ticker": "AAPL", "cik": "320193"}, {"ticker": "AAPLB", "cik": "320193"}]
    card = _card(monkeypatch, rows, companies)
    assert (card.rule_audit or {})["rule2_guidance"]["available"] is True
    assert len(json.loads(card.raw_packet_json)["r2_series"]) == 4


def test_a_company_without_served_quarters_has_no_r2_and_takes_no_other_source(monkeypatch):
    # The stored tape's history has other estimates; R2 used to score it when ``earnings_reported`` had no rows.
    tape = [{"ticker": "AAPL", "report_date": "2027-01-28"}] + [
        {"ticker": "AAPL", "report_date": r["report_date"], "actual_eps": r["eps_reported"],
         "street_mean_est": r["eps_estimate"]} for r in reversed(REPORTED[:4])]
    card = _card(monkeypatch, [], tape=tape)
    assert (card.rule_audit or {})["rule2_guidance"]["available"] is False
    assert "r2_series" not in json.loads(card.raw_packet_json)


def test_a_failed_series_read_leaves_the_card_standing_without_r2(monkeypatch):
    def broken(*_):
        raise OSError("store file missing")
    rows_read = _card(monkeypatch, REPORTED)
    monkeypatch.setattr(read, "earnings_reported", broken)
    assert store_reads.reported_quarters(["AAPL"]) is None      # told apart from a series that is empty
    pipe = _make_pipeline({"AAPL": {"close": "150.0", "call_volume": "0", "put_volume": "0", "total_open_interest": "0"}},
                          {"AAPL": {"earnings_date": "2027-01-28", "full_name": "Apple", "sector": "Technology",
                                    "expected_move_perc": 0.05}})
    card = pipe._score("AAPL")
    assert card.ticker == rows_read.ticker
    assert (card.rule_audit or {})["rule2_guidance"]["available"] is False


def test_a_failed_company_read_keeps_the_series_own_ticker(monkeypatch):
    def broken(*_):
        raise OSError("company table missing")
    monkeypatch.setattr(read, "earnings_reported", lambda cik=None: list(REPORTED))
    monkeypatch.setattr(read, "fundamental_companies", broken)
    assert set(store_reads.reported_quarters(["AAPL", "AAPLB"])) == {"AAPL"}


def test_r2_is_on_the_card_with_its_new_label_and_no_vote(monkeypatch):
    # #1980 (avo, 8 Dec 2026): R2 keeps being scored and recorded at weight 0, labelled "EPS surprise history" (the
    # board shows English only, core/tests/test_board_text_is_english.py; avo asked for "EPS sürpriz geçmişi").
    audit = (_card(monkeypatch, REPORTED).rule_audit or {})["rule2_guidance"]
    assert audit["label"] == "EPS surprise history"
    assert audit["available"] is True and audit["score"] is not None
    assert audit["weight"] == 0 and audit["contribution"] == 0
