"""``financials.rule_records``: the quarters R3 and R7 score, from SEC statements (#2350, #1934). Offline.

The invented company files as a real one does: a 10-Q per quarter with the quarter and the year to date, a 10-K with the
fiscal year only (tagged ``FY``), balances tagged with the filing's own period, and in every filing the balance of the
last fiscal year end again.
"""
from datetime import date

import pytest

from revenuechaser.core import fundamentals_layer
from revenuechaser.core.providers import sec_edgar
from revenuechaser.module_earnings_radar import financials
from revenuechaser.module_earnings_radar.rules import rule3_financial, rule7_accounting
from revenuechaser.rcdata.build.fundamentals import companyfacts
from revenuechaser.rcdata.tests import fund_fixture as fx
from revenuechaser.rcdata.tests.conftest import http_mock, market_roots  # noqa: F401  (fixtures)

ENDS = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}
STARTS = {1: "01-01", 2: "04-01", 3: "07-01", 4: "10-01"}
FILED = {1: "05-01", 2: "08-01", 3: "11-01"}        # a 10-K is filed on 15 February of the next year
FLOWS = {"Revenues": 1000.0, "CostOfRevenue": 600.0, "OperatingIncomeLoss": 100.0, "NetIncomeLoss": 80.0,
         "NetCashProvidedByUsedInOperatingActivities": 90.0}
BALANCES = {"Assets": 5000.0, "AccountsReceivableNetCurrent": 300.0, "InventoryNet": 200.0}


def _company(first=2024, last=(2026, 4)) -> dict:
    """companyfacts of the invented company from Q1 of ``first`` to the quarter ``last``."""
    out = {name: [] for name in (*FLOWS, *BALANCES)}
    for year in range(first, last[0] + 1):
        for q in range(1, 5):
            if (year, q) > last:
                break
            fp, form = ("FY", "10-K") if q == 4 else (f"Q{q}", "10-Q")
            filing = {"end": f"{year}-{ENDS[q]}", "form": form, "fp": fp, "accn": f"{year}-{q}",
                      "filed": f"{year + 1}-02-15" if q == 4 else f"{year}-{FILED[q]}"}
            for name, value in FLOWS.items():
                out[name].append({**filing, "start": f"{year}-01-01", "val": value * q})
                if q in (2, 3):
                    out[name].append({**filing, "start": f"{year}-{STARTS[q]}", "val": value})
            for name, value in BALANCES.items():
                out[name].append({**filing, "val": value + 10 * (year - first) + q})
                if year > first:
                    out[name].append({**filing, "end": f"{year - 1}-12-31", "val": value + 10 * (year - 1 - first) + 4})
    return {"entityName": "Invented Co", "facts": {"us-gaap": {n: {"units": {"USD": r}} for n, r in out.items()}}}


def _rows(quarterly: list[dict], annual: list[dict], report_day: date) -> list[dict]:
    return financials.rule_records(quarterly=quarterly, annual=annual, report_day=report_day)


def _records(report_day: date, facts: dict | None = None) -> list[dict]:
    """The rows for a report on ``report_day``, from the facts the SEC held before that day."""
    known = financials.facts_filed_before(facts or _company(), report_day)
    return _rows(sec_edgar.extract_quarterly(known), sec_edgar.extract_annual(known), report_day)


def test_newest_quarter_first_eight_of_them_with_the_fields_the_rules_read():
    rows = _records(date(2026, 11, 20))
    assert [r["fiscal_date"] for r in rows] == [
        "2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30", "2025-06-30", "2025-03-31", "2024-12-31"]
    assert rows[0] == {
        "fiscal_date": "2026-09-30", "revenue": 1000.0, "gross_margin": 0.4, "operating_margin": 0.1,
        "operating_income": 100.0, "net_income": 80.0, "cash_from_operations": 90.0, "total_assets": 5023.0,
        "receivables": 323.0, "inventory": 223.0, "sga": None, "deferred_revenue": None, "rpo": None,
        "cash_net_income": None}


def test_the_quarter_a_10k_closes_has_its_balance_and_r7_a_score():
    # report on 3 March 2027: the 10-K of 2026 is filed, no 10-Q has repeated its balance yet
    day = date(2027, 3, 3)
    known = financials.facts_filed_before(_company(), day)
    newest = sec_edgar.extract_quarterly(known)[-1]
    assert newest["period"] == "2026-12-31" and newest.get("total_assets") is None, "the hole the builder fills"

    rows = _records(day)
    assert rows[0]["fiscal_date"] == "2026-12-31"
    assert (rows[0]["total_assets"], rows[0]["receivables"], rows[0]["inventory"]) == (5024.0, 324.0, 224.0)
    r7 = rule7_accounting.score(rows)
    assert r7.available and r7.raw_metrics["accruals"] == round((80.0 - 90.0) / 5024.0, 4)


def test_an_annual_balance_of_another_day_is_not_taken():
    quarterly = [{"period": "2026-12-31", "revenue": 1000.0, "filed": {"revenue": "2027-02-15"}}]
    annual = [{"fiscal_year": "2026", "total_assets": 5000.0, "period_ends": {"total_assets": "2026-12-27"}}]
    assert _rows(quarterly, annual, date(2027, 3, 3))[0]["total_assets"] is None


@pytest.mark.parametrize("report_day,newest", [
    (date(2026, 11, 1), "2026-06-30"),      # the 10-Q for September is filed on the report day itself
    (date(2026, 11, 2), "2026-09-30"),
])
def test_only_facts_filed_before_the_report_day_are_known(report_day, newest):
    assert _records(report_day)[0]["fiscal_date"] == newest


def test_the_served_records_and_the_facts_of_that_day_give_the_same_rows():
    # live: the layer holds every filing, also the one of the report day; a test: only the facts filed before it
    facts, day = _company(last=(2026, 3)), date(2026, 11, 1)
    live = _rows(sec_edgar.extract_quarterly(facts), sec_edgar.extract_annual(facts), day)
    assert live == _records(day, facts) and live[0]["fiscal_date"] == "2026-06-30"


def test_the_layers_own_answer_goes_in_by_name(monkeypatch, http_mock):  # noqa: F811
    # a real fundamentals.duckdb, built from the facts; its newest statement is the 10-K of 2025
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    facts, day = _company(first=2023, last=(2025, 4)), date(2026, 3, 3)
    fx.spine([{"ticker": "INV", "cik": "1000001", "name": "Invented Co", "exchange": "NYSE", "tier": "A",
               "gsector": "45", "ggroup": "4510", "gind": "451030", "gsubind": "45103020",
               "sector": "Information Technology", "industry": "Software & Services"}])
    fx.sec_routes(http_mock, {"1000001": {"cik": 1000001, **facts}})
    fx.run(companyfacts.NAME, mode="backfill", to="2026-03-02")
    annual, quarterly, _meta = fundamentals_layer.records_many(["INV"])["INV"]
    rows = financials.rule_records(quarterly=quarterly, annual=annual, report_day=day)
    assert rows == _records(day, facts)
    assert rows[0]["fiscal_date"] == "2025-12-31" and rows[0]["total_assets"] == 5024.0


def test_a_preliminary_quarter_is_no_quarter_and_a_preliminary_value_is_missing():
    filed = {"filed": {"revenue": "2026-11-01"}}
    quarterly = [
        {"period": "2026-09-30", "revenue": 1000.0, "gross_profit": 400.0, "preliminary": ["gross_profit"], **filed},
        {"period": "2026-12-31", "revenue": 1100.0, "net_income": 90.0, "preliminary": ["net_income", "revenue"],
         "filed": {"revenue": "2027-01-20"}},
    ]
    rows = _rows(quarterly, [], date(2027, 2, 1))
    assert [(r["fiscal_date"], r["revenue"], r["gross_margin"]) for r in rows] == [("2026-09-30", 1000.0, None)]


def test_a_balance_without_an_income_statement_is_no_quarter():
    quarterly = [{"period": "2026-09-30", "revenue": 1000.0, "filed": {"revenue": "2026-11-01"}},
                 {"period": "2026-12-31", "total_assets": 5000.0, "filed": {"total_assets": "2027-02-15"}}]
    assert [r["fiscal_date"] for r in _rows(quarterly, [], date(2027, 3, 3))] == ["2026-09-30"]


@pytest.mark.parametrize("age,n", [(financials.MAX_AGE_DAYS, 1), (financials.MAX_AGE_DAYS + 1, 0)])
def test_a_company_whose_newest_quarter_is_too_old_gets_no_rows(age, n):
    day = date(2026, 11, 20)
    end = date.fromordinal(day.toordinal() - age).isoformat()
    rows = _rows([{"period": end, "revenue": 1000.0, "filed": {"revenue": end}}], [], day)
    assert len(rows) == n
    if not rows:
        assert not rule3_financial.score("X", "unmapped", rows).available
        assert not rule7_accounting.score(rows).available


@pytest.mark.parametrize("revenue", [0.0, -5.0])
def test_no_margin_on_a_revenue_that_is_not_positive(revenue):
    rec = {"period": "2026-09-30", "revenue": revenue, "ebit": 10.0, "filed": {"revenue": "2026-11-01"}}
    row = _rows([rec], [], date(2026, 11, 20))[0]
    assert row["operating_margin"] is None and row["operating_income"] == 10.0


def test_a_bank_without_a_revenue_line_keeps_its_net_income_and_r3_says_no_data():
    quarterly = [{"period": f"2026-{ENDS[q]}", "net_income": 80.0, "filed": {"net_income": f"2026-{FILED[q]}"}}
                 for q in (1, 2, 3)]
    rows = _rows(quarterly, [], date(2026, 11, 20))
    assert [r["net_income"] for r in rows] == [80.0] * 3
    assert not rule3_financial.score("X", "C3_fintech_lending", rows).available


def test_no_filings_is_no_rows():
    assert _rows([], [], date(2026, 11, 20)) == []


def test_the_rules_score_a_flat_company_from_these_rows():
    rows = _records(date(2026, 11, 20))
    r3 = rule3_financial.score("X", "C2_hardware", rows)
    assert r3.available and r3.raw_metrics["usable_quarters"] == 8
    assert "op. margin stable vs YoY" in r3.reasons
