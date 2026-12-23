"""A report the SEC's facts file lists only under a co-filer (#2743).

NextEra files one 10-Q with its subsidiary Florida Power & Light. The SEC's facts answer of NextEra (CIK 753308) stopped
at the quarter to 31 March 2026, while the answer of the subsidiary (CIK 37634) held the two later reports, with
NextEra's own figures (read on 23 Dec 2026). Here ``P`` is such a parent and ``S`` its subsidiary; numbers are invented.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import co_filer, companyfacts, filings

from . import fund_fixture as fx

P, S = "753308", "37634"
PARENT = {"ticker": "NEE", "cik": P, "name": "NEXTERA ENERGY INC", "exchange": "NYSE", "tier": "A", "gvkey": "004517",
          "gsector": "55", "ggroup": "5510", "gind": "551010", "gsubind": "55101010", "sector": "Utilities",
          "industry": "Electric Utilities"}
Q1, Q2, Q3 = "0000753308-26-000030", "0000753308-26-000060", "0000753308-26-000081"
LINES = ("Revenues", "NetIncomeLoss", "OperatingIncomeLoss", "InterestExpense", "IncomeTaxExpenseBenefit", "ProfitLoss")
SHEET = ("Assets", "Liabilities", "StockholdersEquity", "LongTermDebtNoncurrent",
         "CashAndCashEquivalentsAtCarryingValue", "AssetsCurrent")
QUARTERS = {"2025-06-30": "2025-04-01", "2025-09-30": "2025-07-01", "2025-12-31": "2025-10-01", "2026-03-31": "2026-01-01",
            "2026-06-30": "2026-04-01", "2026-09-30": "2026-07-01"}


def _value(concept: str, end: str) -> int:
    return 1_000 * (1 + (LINES + SHEET).index(concept)) + sorted(QUARTERS).index(end)


def _body(cik: str, name: str, reports: list[tuple], scale: dict | float = 1.0) -> dict:
    """A facts answer: ``reports`` of (accession, filed, the quarter ends it shows); ``scale`` multiplies a concept."""
    gaap: dict = {}
    for accn, filed, ends in reports:
        for concept in LINES + SHEET:
            k = scale.get(concept, 1.0) if isinstance(scale, dict) else scale
            for end in ends:
                gaap.setdefault(concept, {"units": {"USD": []}})["units"]["USD"].append(fx._fact(
                    _value(concept, end) * k, end, accn, filed, "10-Q", "Q2", 2026,
                    QUARTERS[end] if concept in LINES else None))
    return {"cik": int(cik), "entityName": name, "facts": {"us-gaap": gaap}}


OWN = [(Q1, "2026-04-23", ["2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31"])]
JULY = (Q2, "2026-07-24", ["2025-06-30", "2025-12-31", "2026-06-30"])
OCTOBER = (Q3, "2026-10-21", ["2025-09-30", "2025-12-31", "2026-09-30"])


def _index(*rows):
    return {day: fx.daily_index([(c, n, "10-Q", day, a) for c, n, a in lines]) for day, lines in rows}


JOINT = _index(("20260724", [(P, "NEXTERA ENERGY INC", Q2), (S, "FLORIDA POWER & LIGHT CO", Q2)]),
               ("20261021", [(P, "NEXTERA ENERGY INC", Q3), (S, "FLORIDA POWER & LIGHT CO", Q3)]))


@pytest.fixture
def sec(monkeypatch, http_mock):
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    fx.spine(rows=[PARENT])
    return http_mock


def _stored(sec, co_filers: dict, indexes: dict, listed=((Q1, "2026-04-23"), (Q2, "2026-07-24"), (Q3, "2026-10-21"))):
    """The parent's own answer and filing list stored on 5 Nov 2026, as they stood; then the SEC's answers of today."""
    own = _body(P, "NEXTERA ENERGY INC", OWN)
    fx.filing_routes(sec, {P: fx.submissions(P, [(a, "10-Q", d, d, "x.htm", "") for a, d in listed], "NEXTERA")}, {})
    fx.sec_routes(sec, {P: own})
    fx.run(filings.NAME, mode="backfill", to="2026-11-05")
    fx.run(companyfacts.NAME, mode="backfill", to="2026-11-05")
    sec.routes.clear()
    fx.sec_routes(sec, {P: own, **co_filers}, indexes)


def _revenue(end: str):
    return fx.q("SELECT value, accn FROM fundamental_fact WHERE cik = ? AND field = 'revenue' AND "
                "period_type = 'quarterly' AND period_end = CAST(? AS DATE)", P, end)


def _asked(sec, cik: str) -> int:
    return len(sec.calls(f"CIK{int(cik):010d}.json"))


def test_the_parents_reports_are_read_from_the_subsidiarys_facts(sec):
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [JULY, OCTOBER])}, JOINT)
    assert _revenue("2026-09-30") == []
    before = _asked(sec, P)
    check = fx.run(companyfacts.NAME, "2026-11-10")
    assert "2 report(s) of 1 companies read from a co-filer's facts" in check["note"], check["note"]
    assert _revenue("2026-06-30") == [(_value("Revenues", "2026-06-30"), Q2)]
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]
    assert _revenue("2026-03-31") == [(_value("Revenues", "2026-03-31"), Q1)]        # what was stored stays
    assert _asked(sec, P) == before and _asked(sec, S) == 1                          # one request for both reports
    kept = base.read_raw_json(companyfacts.cik_dir(P) / "co_filer" / f"{Q3}.json.gz")
    assert (kept["co_filer"], kept["cik"], kept["equal"], kept["compared"]) == (S, P, 24, 24)
    fx.run(companyfacts.NAME, "2026-11-11")
    assert _asked(sec, S) == 1                                                       # found once, not asked again


@pytest.mark.parametrize("scale, words", [
    (0.4, "0 of 24 values equal the company's own"),
    # A partnership shares the balance sheet with its general partner, not the income and equity of the owner.
    ({"NetIncomeLoss": 1.02, "StockholdersEquity": 1.02}, "0 of 4 net income and equity values"),
])
def test_figures_that_are_not_the_parents_are_refused(sec, scale, words):
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER], scale)}, JOINT)
    fx.run(companyfacts.NAME, "2026-11-10")
    assert _revenue("2026-09-30") == []
    folder = companyfacts.cik_dir(P) / "co_filer"
    assert words in base.read_raw_json(folder / f"{Q3}.none.json")["why"]
    assert not list(folder.glob("*.json.gz"))


def test_a_report_with_too_little_to_compare_is_refused():
    own = _body(P, "NEXTERA ENERGY INC", OWN)
    short = _body(S, "FPL", [(Q3, "2026-10-21", ["2025-12-31", "2026-09-30"])])
    why, counts = co_filer.refusal(own, co_filer.of_accession(short, Q3))
    assert counts["compared"] == counts["equal"] == 12 < co_filer.MIN_COMPARED
    assert why == "only 12 values can be compared with the company's own"


def test_values_rounded_to_whole_millions_still_agree():
    own = _body(P, "AMERICAN ELECTRIC POWER", OWN, 1.0004)
    assert co_filer.refusal(own, co_filer.of_accession(_body(S, "PSO", [OCTOBER]), Q3))[0] is None


def test_only_the_reports_of_the_parent_are_taken_from_the_subsidiarys_facts(sec):
    alone = ("0000037634-26-000005", "2026-08-14", ["2025-09-30", "2025-12-31", "2026-06-30"])   # the subsidiary's own filing
    indexes = {**JOINT, **_index(("20260814", [(S, "FLORIDA POWER & LIGHT CO", alone[0])]))}
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER, alone])}, indexes)
    fx.run(companyfacts.NAME, "2026-11-10")
    assert fx.q("SELECT DISTINCT accn FROM fundamental_fact WHERE cik = ? ORDER BY accn", P) == [(Q1,), (Q3,)]


def test_a_report_without_a_co_filer_asks_nobody_and_waits(sec):
    _stored(sec, {}, _index(("20260724", [(P, "NEXTERA ENERGY INC", Q2)]), ("20261021", [(P, "NEXTERA ENERGY INC", Q3)])))
    before = len(sec.calls("companyfacts"))
    fx.run(companyfacts.NAME, "2026-11-10")
    assert len(sec.calls("companyfacts")) == before
    folder = companyfacts.cik_dir(P)
    assert base.read_raw_json(folder / "co_filer" / f"{Q3}.none.json")["why"] == "no co-filer in the daily index"
    filed = date(2026, 10, 21)
    assert not co_filer.due(folder, Q3, filed, date(2026, 12, 9)) and co_filer.due(folder, Q3, filed, date(2026, 12, 10))


def test_the_companys_own_answer_wins_once_it_holds_the_report(sec):
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])}, JOINT)
    fx.run(companyfacts.NAME, "2026-11-10")
    folder = companyfacts.cik_dir(P)
    late = _body(P, "NEXTERA ENERGY INC", [*OWN, OCTOBER], 3.0)
    assert co_filer.merged(folder, late) == late                                     # nothing doubled or replaced
    merged = co_filer.merged(folder, _body(P, "NEXTERA ENERGY INC", OWN))
    assert len(merged["facts"]["us-gaap"]["Assets"]["units"]["USD"]) == 7


def test_a_part_of_the_report_in_the_companys_own_answer_does_not_hide_the_rest(sec):
    """The SEC listed 0000753308-14-000075 in part under NextEra and in part under its subsidiary."""
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])}, JOINT)
    fx.run(companyfacts.NAME, "2026-11-10")
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]
    part = _body(P, "NEXTERA ENERGY INC", [*OWN, OCTOBER], {"Assets": 3.0})
    gaap = part["facts"]["us-gaap"]
    for concept in set(gaap) - {"Assets"}:
        gaap[concept]["units"]["USD"] = [f for f in gaap[concept]["units"]["USD"] if f["accn"] != Q3]
    merged = co_filer.merged(companyfacts.cik_dir(P), part)["facts"]["us-gaap"]
    assert [f["val"] for f in merged["Revenues"]["units"]["USD"] if f["accn"] == Q3 and f["end"] == "2026-09-30"] == [
        _value("Revenues", "2026-09-30")]
    assert merged["Assets"] == gaap["Assets"]                                        # the company's own value, once


def test_each_row_carries_the_stamps_of_the_answer_it_was_read_from(sec):
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [JULY, OCTOBER])}, JOINT)
    fx.run(companyfacts.NAME, "2026-11-10")
    days = dict(fx.q("SELECT accn, max(source_as_of) FROM fundamental_fact WHERE cik = ? GROUP BY accn "
                     "HAVING min(source_as_of) = max(source_as_of)", P))
    assert days == {Q1: date(2026, 11, 5), Q2: date(2026, 11, 10), Q3: date(2026, 11, 10)}


def test_a_company_that_lacks_no_report_costs_no_request(sec):
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [JULY])}, JOINT, listed=((Q1, "2026-04-23"),))
    before = len(sec.calls("companyfacts"))
    fx.run(companyfacts.NAME, "2026-11-10")
    assert len(sec.calls("companyfacts")) == before
    assert not (companyfacts.cik_dir(P) / "co_filer").exists()


@pytest.mark.parametrize("answer", ["not json", "[1, 2]"])
def test_a_co_filers_answer_that_cannot_be_read_does_not_stop_the_next_co_filer(sec, answer):
    """Duke Energy's report has seven co-filers; one unreadable answer must not end the search."""
    first = "17797"
    index = _index(("20261021", [(P, "NEXTERA ENERGY INC", Q3), (first, "OTHER SUBSIDIARY", Q3),
                                 (S, "FLORIDA POWER & LIGHT CO", Q3)]))
    _stored(sec, {first: answer, S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])}, index,
            listed=((Q1, "2026-04-23"), (Q3, "2026-10-21")))
    check = fx.run(companyfacts.NAME, "2026-11-10")
    assert "1 report(s) of 1 companies" in check["note"], check["note"]
    assert _asked(sec, first) == 1
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]


def test_a_refused_request_ends_the_search_and_not_the_run(sec):
    _stored(sec, {}, JOINT)
    sec.add(f"companyfacts/CIK{int(S):010d}.json", "refused", status=403)
    check = fx.run(companyfacts.NAME, "2026-11-10")
    assert check["result"] in ("changed", "unchanged") and "stopped at 753308" in check["note"], check
    assert not (companyfacts.cik_dir(P) / "co_filer").exists()                       # nothing written off: asked again
