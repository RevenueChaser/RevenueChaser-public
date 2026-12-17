"""#1871 step 1: a call is asked from the report day + 1 on, never on the report day itself.

Alpha Vantage has not published a call on the day it is held (7 Dec 2026 01:45: 30 of 75 answers had no turns), so a
company whose newest report is on the run's day waits for the next day's run. Steps 2-5 were already on main (the
7-day no-turns memory, one memory for all keys, refusals); the 90-day park is superseded by the one-year wait of old
quarters (avo, 12 Dec 2026).
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from revenuechaser.rcdata.build.fundamentals import transcripts

from .test_fund_transcripts_1214 import FISCAL, HISTORY

TICKERS = {"789019": ["MSFT"], "46619": ["HEI"]}


def test_a_company_reporting_on_the_run_day_waits_for_the_next_day():
    assert transcripts.wanted(HISTORY, TICKERS, FISCAL.get, date(2024, 12, 18)) == ([("MSFT", "2025Q1")], [])
    assert transcripts.wanted(HISTORY, TICKERS, FISCAL.get, date(2024, 12, 19)) == (
        [("HEI", "2024Q4"), ("MSFT", "2025Q1")], [])


def test_the_gate_holds_for_a_label_ask_too():
    assert transcripts.wanted(HISTORY, TICKERS, lambda t: None, date(2024, 12, 18)) == ([], ["MSFT"])


def test_alpha_vantages_own_report_day_gates_too():
    fiscal = {**FISCAL, "MSFT": {**FISCAL["MSFT"], "latest_label": "2025Q2", "latest_report_date": date(2024, 12, 18)}}
    assert transcripts.wanted(HISTORY, TICKERS, fiscal.get, date(2024, 12, 18)) == ([], [])


def test_the_run_passes_its_day():
    text = Path(transcripts.__file__).read_text(encoding="utf-8")
    assert text.count("av_earnings.fiscal_of, as_of)") == 2
