"""``financials.rule_records``: the quarters R3 and R7 score, from SEC statements (#2350, #1934). Offline.

The invented company files as a real one does: a 10-Q per quarter with the quarter and the year to date, a 10-K with the
fiscal year only (tagged ``FY``), balances tagged with the filing's own period, and in every filing the year-ago figures and
the balance of the last fiscal year end again.

``fixtures/sec_year_end_facts.json``: the facts five real companies had filed on a day between their 10-K and the next 10-Q,
cut to the concepts read here and to periods from August 2025 (SEC companyfacts, read 23 Dec 2026).
"""
import json
import re
from datetime import date
from pathlib import Path

import pytest

from revenuechaser.core import fundamentals_layer
from revenuechaser.core.config import RULE_WEIGHTS
from revenuechaser.core.providers import sec_edgar
from revenuechaser.module_earnings_radar import financials, pipeline, store_reads
from revenuechaser.module_earnings_radar.models import RuleResult
from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline, nrc_from_card
from revenuechaser.module_earnings_radar.report import export_html
from revenuechaser.module_earnings_radar.rules import rule3_financial, rule7_accounting
from revenuechaser.rcdata.build.fundamentals import companyfacts
from revenuechaser.rcdata.tests import fund_fixture as fx
from revenuechaser.rcdata.tests.conftest import http_mock, market_roots  # noqa: F401  (fixtures)

ENDS = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}
STARTS = {1: "01-01", 2: "04-01", 3: "07-01", 4: "10-01"}
FILED = {1: "05-01", 2: "08-01", 3: "11-01"}        # a 10-K is filed on 15 February of the next year
FLOWS = {"Revenues": 1000.0, "CostOfRevenue": 600.0, "OperatingIncomeLoss": 100.0, "NetIncomeLoss": 80.0,
         "NetCashProvidedByUsedInOperatingActivities": 90.0,
         "SellingGeneralAndAdministrativeExpense": 300.0}      # its costs add up, so 600 is the whole cost of sales (#2989)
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
                for y in (year, year - 1) if year > first else (year,):
                    period = {**filing, "end": f"{y}-{ENDS[q]}"}
                    out[name].append({**period, "start": f"{y}-01-01", "val": value * q})
                    if q in (2, 3):
                        out[name].append({**period, "start": f"{y}-{STARTS[q]}", "val": value})
            for name, value in BALANCES.items():
                out[name].append({**filing, "val": value + 10 * (year - first) + q})
                if year > first:
                    out[name].append({**filing, "end": f"{year - 1}-12-31", "val": value + 10 * (year - 1 - first) + 4})
    return {"entityName": "Invented Co", "facts": {"us-gaap": {n: {"units": {"USD": r}} for n, r in out.items()}}}


def _rows(quarterly: list[dict], annual: list[dict], report_day: date) -> list[dict]:
    return financials.rule_records(quarterly=quarterly, annual=annual, report_day=report_day)[0]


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


def test_served_records_and_the_facts_of_the_day_give_the_same_rows_for_a_report_to_come():
    # live: the layer holds every filing there is; a test: the facts filed before the report day
    facts, day = _company(last=(2026, 3)), date(2026, 11, 20)
    live = _rows(sec_edgar.extract_quarterly(facts), sec_edgar.extract_annual(facts), day)
    assert len(live) == 8 and live == _records(day, facts)


@pytest.mark.parametrize("filed,start,end,fp", [
    ("2026-11-01", "2025-07-01", "2025-09-30", "Q3"),       # the 10-Q of the report day restates the year-ago quarter
    ("2026-11-10", "2026-04-01", "2026-06-30", "Q2"),       # a 10-Q/A after the report
])
def test_served_records_with_a_later_filing_give_no_rows_and_the_facts_of_the_day_do(filed, start, end, fp):
    facts, day = _company(last=(2026, 2)), date(2026, 11, 1)
    facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(
        {"start": start, "end": end, "val": 700.0, "form": "10-Q", "fp": fp, "accn": "later", "filed": filed})
    quarterly = sec_edgar.extract_quarterly(facts)
    assert {r["period"]: r["revenue"] for r in quarterly}[end] == 700.0, "the later figure has replaced the known one"
    assert _rows(quarterly, sec_edgar.extract_annual(facts), day) == []
    rows = _records(day, facts)
    assert rows[0]["fiscal_date"] == "2026-06-30" and {r["revenue"] for r in rows} == {1000.0}


@pytest.mark.parametrize("late", ["revenue", "gross_profit", "cost_of_revenue", "ebit", "net_income",
                                  "net_income_incl_minority", "operating_cash_flow", "total_assets", "receivables",
                                  "inventory"])
def test_one_value_of_a_quarter_filed_on_the_report_day_gives_no_rows(late):
    fields = ("revenue", "gross_profit", "cost_of_revenue", "ebit", "net_income", "net_income_incl_minority",
              "operating_cash_flow", "total_assets", "receivables", "inventory")
    rec = {"period": "2026-06-30", **{f: 100.0 for f in fields}, "filed": {f: "2026-08-01" for f in fields}}
    day = date(2026, 11, 1)
    assert len(_rows([rec], [], day)) == 1
    assert _rows([{**rec, "filed": {**rec["filed"], late: "2026-11-01"}}], [], day) == []


def test_a_year_end_balance_filed_on_the_report_day_gives_no_rows():
    quarterly = [{"period": "2025-12-31", "net_income": 80.0, "filed": {"net_income": "2026-02-15"}}]
    annual = [{"fiscal_year": "2025", "total_assets": 9999.0, "period_ends": {"total_assets": "2025-12-31"},
               "filed": {"total_assets": "2026-05-01"}}]
    assert _rows(quarterly, annual, date(2026, 5, 1)) == []
    assert _rows(quarterly, annual, date(2026, 5, 2))[0]["total_assets"] == 9999.0


# newest quarter, total assets, receivables, inventory in USD, as tagged in the 10-K. Costco has a 52/53-week year.
@pytest.mark.parametrize("ticker,end,assets,receivables,inventory", [
    ("TOL", "2026-10-31", 14_430_813_000.0, None, None),
    ("MSFT", "2026-06-30", 758_376_000_000.0, 80_876_000_000.0, 1_397_000_000.0),
    ("ORCL", "2026-05-31", 261_759_000_000.0, 10_385_000_000.0, None),
    ("NKE", "2026-05-31", 38_410_000_000.0, 5_931_000_000.0, None),
    ("COST", "2026-08-30", 89_045_000_000.0, None, 19_324_000_000.0),
])
def test_real_companies_have_their_balance_between_the_10k_and_the_next_10q(ticker, end, assets, receivables, inventory):
    company = json.loads((Path(__file__).parent / "fixtures" / "sec_year_end_facts.json").read_text())[ticker]
    facts = {"facts": {"us-gaap": {name: {"units": {"USD": rows}} for name, rows in company["facts"].items()}}}
    newest = sec_edgar.extract_quarterly(facts)[-1]
    assert newest["period"] == end and newest.get("total_assets") is None, "the hole the builder fills"
    row = _records(date.fromisoformat(company["report_day"]), facts)[0]
    assert (row["fiscal_date"], row["total_assets"], row["receivables"], row["inventory"]) == (
        end, assets, receivables, inventory)
    assert rule7_accounting.score([row]).available


def _serve(monkeypatch, http_mock, facts: dict) -> None:
    """A real fundamentals.duckdb with the one company INV, built from ``facts``."""
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    fx.spine([{"ticker": "INV", "cik": "1000001", "name": "Invented Co", "exchange": "NYSE", "tier": "A",
               "gsector": "45", "ggroup": "4510", "gind": "451030", "gsubind": "45103020",
               "sector": "Information Technology", "industry": "Software & Services"}])
    fx.sec_routes(http_mock, {"1000001": {"cik": 1000001, **facts}})
    fx.run(companyfacts.NAME, mode="backfill", to="2026-03-02")


def test_the_layers_own_answer_goes_in_by_name(monkeypatch, http_mock):  # noqa: F811
    facts, day = _company(first=2023, last=(2025, 4)), date(2026, 3, 3)      # its newest statement is the 10-K of 2025
    _serve(monkeypatch, http_mock, facts)
    annual, quarterly, _meta = fundamentals_layer.records_many(["INV"])["INV"]
    rows, why = financials.rule_records(quarterly=quarterly, annual=annual, report_day=day)
    assert why == ""
    assert rows == _records(day, facts)
    assert rows[0]["fiscal_date"] == "2025-12-31" and rows[0]["total_assets"] == 5024.0


def test_a_preliminary_quarter_is_no_quarter_and_a_preliminary_value_is_missing():
    filed = {"filed": {"revenue": "2026-11-01"}}
    quarterly = [
        {"period": "2026-09-30", "revenue": 1000.0, "gross_profit": 400.0, "preliminary": ["gross_profit"], **filed},
        {"period": "2026-12-31", "revenue": 1100.0, "net_income": 90.0, "preliminary": ["net_income", "revenue"],
         "filed": {"revenue": "2027-02-10"}},      # not the SEC's, so its date counts for nothing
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


def test_the_profit_of_a_row_is_the_whole_groups_as_its_cash_flow_and_assets_are():
    """#2894: R7 sets it against figures that hold the minority owners' part; the shareholders' part stands in only
    where the company files no group figure for the quarter."""
    facts = _company()
    gaap = facts["facts"]["us-gaap"]
    gaap["ProfitLoss"] = {"units": {"USD": [{**f, "val": f["val"] * 2} for f in gaap["NetIncomeLoss"]["units"]["USD"]
                                            if f["end"] >= "2026-01-01"]}}
    rows = _records(date(2026, 11, 20), facts)
    assert [r["net_income"] for r in rows[:4]] == [160.0, 160.0, 160.0, 80.0]
    assert rule7_accounting.score(rows).raw_metrics["accruals"] == round((160.0 - 90.0) / 5023.0, 4)


def test_no_filings_is_no_rows():
    assert _rows([], [], date(2026, 11, 20)) == []


def test_the_rules_score_a_flat_company_from_these_rows():
    facts = _company()
    for concept in facts["facts"]["us-gaap"].values():
        for fact in concept["units"]["USD"]:
            fact["val"] *= 1e6                 # below 25 million of yearly revenue R3 reads no operating margin
    rows = _records(date(2026, 11, 20), facts)
    r3 = rule3_financial.score("X", "C2_hardware", rows)
    assert r3.available and r3.raw_metrics["usable_quarters"] == 8
    assert "op. margin stable vs YoY" in r3.reasons


# ── why there are no rows ──

QUARTER = {"period": "2026-09-30", "revenue": 1000.0, "filed": {"revenue": "2026-11-01"}}


@pytest.mark.parametrize("quarterly,day,why", [
    ([QUARTER], None, "no data: no report day"),
    ([QUARTER], date(2026, 11, 1), "no data: report already filed"),
    ([], date(2026, 11, 20), "no data: no quarterly SEC statements"),
    ([QUARTER], date(2027, 11, 20), "no data: newest SEC quarter older than 200 days"),
])
def test_no_rows_come_with_their_reason(quarterly, day, why):
    assert financials.rule_records(quarterly=quarterly, annual=[], report_day=day) == ([], why)


# ── on the board ──

def _cards(days: dict) -> tuple[dict, EarningsPipeline]:
    """The cards of one run over ``{ticker: report day}``."""
    p = EarningsPipeline(list(days), cal_meta={t: {"earnings_date": d, "full_name": t, "expected_move_perc": 0.05}
                                               for t, d in days.items()})
    p._screener_cache, p._dgs10_cache = {}, {}
    return {c.ticker: c for c in p.run(use_preselect=False)}, p


def test_a_run_scores_r3_and_r7_from_the_statements_filed_before_the_report(monkeypatch, http_mock):  # noqa: F811
    _serve(monkeypatch, http_mock, _company(first=2023, last=(2025, 4)))
    cards, p = _cards({"INV": "2026-03-03", "NONE": "2026-03-03"})
    audit = cards["INV"].rule_audit
    assert audit["rule3_financial"]["available"] and audit["rule3_financial"]["metrics"]["usable_quarters"] == 8
    assert audit["rule7_accounting"]["metrics"]["accruals"] == round((80.0 - 90.0) / 5024.0, 4)
    for rule in ("rule3_financial", "rule7_accounting"):
        got = cards["NONE"].rule_audit[rule]
        assert (got["available"], got["score"], got["reasons"]) == (False, None, [financials.NO_QUARTERS])
    assert p.input_sources["financials"] == {"stored": 1, financials.NO_QUARTERS: 1}


@pytest.mark.parametrize("report_day,why", [("2026-02-15", financials.FILED_SINCE), ("", financials.NO_REPORT_DAY)])
def test_a_filed_report_and_an_unknown_day_give_no_score_and_say_so(monkeypatch, http_mock, report_day, why):  # noqa: F811
    # 15 Feb 2026 is the day the 10-K was filed; without a day the card's other rules fall back to today, these two do not
    _serve(monkeypatch, http_mock, _company(first=2023, last=(2025, 4)))
    cards, _p = _cards({"INV": report_day})
    for rule in ("rule3_financial", "rule7_accounting"):
        assert cards["INV"].rule_audit[rule]["reasons"] == [why]


def test_the_drawer_lists_the_reason_and_the_web_leaves_the_rule_out(rawstore_tmp_db):
    cards, _p = _cards({"AAA": "2026-03-03"})            # no statements file in the store
    html = export_html(list(cards.values()), [], {}).read_text(encoding="utf-8")
    data = json.loads(re.search(r"const DECISION_DATA = (\{.*?\});</script>", html, re.S).group(1))
    shown = {r["r"]: r for r in data["AAA"]["rules"]}
    for rule in ("R3", "R7"):
        assert shown[rule]["no_data"] is True and shown[rule]["score"] is None
        assert shown[rule]["reasons"] == [financials.UNREADABLE]
    assert "if (!r.no_data) byName[r.r] = r;" in html


def test_the_statements_are_read_in_chunks_and_a_failed_chunk_costs_only_its_own_names(monkeypatch):
    calls = []

    def records_many(tickers):
        calls.append(list(tickers))
        if "T0" in tickers:
            raise RuntimeError("no store")
        return {t: ([], [QUARTER], {}) for t in tickers}
    monkeypatch.setattr(fundamentals_layer, "reads_layer", lambda: True)
    monkeypatch.setattr(fundamentals_layer, "records_many", records_many)
    monkeypatch.setattr(store_reads, "STATEMENT_CHUNK", 2)
    got = store_reads.rule_financials(dict.fromkeys(["T0", "T1", "T2"], date(2026, 11, 20)))
    assert calls == [["T0", "T1"], ["T2"]]
    assert got["T0"] == got["T1"] == ([], financials.UNREADABLE)
    assert got["T2"][0][0]["revenue"] == 1000.0 and got["T2"][1] == ""


def test_one_company_with_broken_records_costs_only_itself_and_its_card_stands(monkeypatch):
    monkeypatch.setattr(fundamentals_layer, "reads_layer", lambda: True)
    monkeypatch.setattr(fundamentals_layer, "records_many", lambda tickers: {
        "BAD": ([], [{**QUARTER, "period": "not a day"}], {}), "GOOD": ([], [QUARTER], {})})
    cards, p = _cards({"BAD": "2026-11-20", "GOOD": "2026-11-20"})
    assert cards["BAD"].rule_audit["rule7_accounting"]["reasons"] == [financials.UNREADABLE]
    assert p.input_sources["financials"] == {financials.UNREADABLE: 1, "stored": 1}
    assert p.input_sources["scoring"]["failed"] == 0


def test_r3_and_r7_scores_move_nothing_on_the_card_while_their_weight_is_0(monkeypatch):
    """Both rules negative against a positive R8 that votes: with a vote they would turn the direction, coverage and NRC."""
    monkeypatch.setitem(RULE_WEIGHTS, "rule8_sentiment", 0.10)
    rows = [{"fiscal_date": end, "revenue": 1e9, "gross_margin": 0.3, "operating_margin": margin, "operating_income": margin * 1e9,
             "net_income": 3e8, "cash_from_operations": 0.0, "total_assets": 1e9, "receivables": None, "inventory": None}
            for end, margin in (("2026-09-30", 0.0), ("2026-06-30", 0.2), ("2026-03-31", 0.2), ("2025-12-31", 0.2),
                                ("2025-09-30", 0.2))]
    monkeypatch.setattr(pipeline, "_score_sentiment", lambda *a: RuleResult(score=20.0, available=True, coverage=1.0))
    read = {}
    for name, answer in (("with", (rows, "")), ("without", ([], financials.NO_QUARTERS))):
        monkeypatch.setattr(store_reads, "rule_financials", lambda days, answer=answer: dict.fromkeys(days, answer))
        cards, _p = _cards({"AAA": "2026-11-20"})
        read[name] = cards["AAA"]
    audit = read["with"].rule_audit
    assert audit["rule3_financial"]["score"] < 0 and audit["rule7_accounting"]["score"] < 0
    for field in ("direction_score", "confidence_score", "volatility_edge_score", "final_action", "bias_label", "conviction",
                  "trade_read", "attention_score", "key_thesis"):
        assert getattr(read["with"], field) == getattr(read["without"], field), field
    assert read["with"].direction_score == 20.0
    assert nrc_from_card(read["with"]) == nrc_from_card(read["without"])
