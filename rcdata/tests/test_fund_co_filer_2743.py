"""A report the SEC's facts file lists only under a co-filer (#2743).

NextEra files one 10-Q with its subsidiary Florida Power & Light. The SEC's facts answer of NextEra (CIK 753308) stopped
at the quarter to 31 March 2026, while the answer of the subsidiary (CIK 37634) held the two later reports, with
NextEra's own figures (read on 23 Dec 2026). Here ``P`` is such a parent and ``S`` its subsidiary; numbers are invented.
"""
from __future__ import annotations

import gzip
import sqlite3
from datetime import date

import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata import ops, retried_issues
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import co_filer, companyfacts, filings, sec_index

from . import fund_fixture as fx
from .sec_answers import MISSING_HEADERS, MISSING_OBJECT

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


def _stored(sec, co_filers: dict, indexes: dict, listed=((Q1, "2026-04-23"), (Q2, "2026-07-24"), (Q3, "2026-10-21")),
            others: dict | None = None):
    """The parent's own answer and filing list stored on 5 Nov 2026, as they stood; then the SEC's answers of today.
    ``others``: ``{cik: (own answer, filing list)}`` of further companies."""
    own = _body(P, "NEXTERA ENERGY INC", OWN)
    companies = {P: (own, listed), **(others or {})}
    fx.filing_routes(sec, {c: fx.submissions(c, [(a, "10-Q", d, d, "x.htm", "") for a, d in rows], "NEXTERA")
                           for c, (_, rows) in companies.items()}, {})
    owns = {c: body for c, (body, _) in companies.items()}
    fx.sec_routes(sec, owns)
    fx.run(filings.NAME, mode="backfill", to="2026-11-05")
    fx.run(companyfacts.NAME, mode="backfill", to="2026-11-05")
    sec.routes.clear()
    fx.sec_routes(sec, {**owns, **co_filers}, indexes)


def _revenue(end: str):
    return fx.q("SELECT value, accn FROM fundamental_fact WHERE cik = ? AND field = 'revenue' AND "
                "period_type = 'quarterly' AND period_end = CAST(? AS DATE)", P, end)


def _asked(sec, cik: str) -> int:
    return len(sec.calls(f"CIK{int(cik):010d}.json"))


def _open_issues() -> list[tuple[str, str]]:
    return sorted((r["kind"], r["key"]) for r in ops.rows("build_issues") if r["dataset"] == companyfacts.NAME
                  and r["kind"].startswith("co_filer_") and r["resolved_on"] is None)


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


def test_a_company_left_out_is_not_searched_until_it_comes_off_the_list(sec, monkeypatch):
    """Its report would leave a fourth quarter made of two bases (#2973)."""
    monkeypatch.setattr(co_filer, "LEFT_OUT", {P: "mixed quarters (#2973)"}, raising=False)
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [JULY, OCTOBER])}, JOINT)
    note = fx.run(companyfacts.NAME, "2026-11-10")["note"]
    assert _revenue("2026-09-30") == [] and _asked(sec, S) == 0
    assert f"left out, not searched for under a co-filer: {P} mixed quarters (#2973)" in note, note
    assert _open_issues() == []
    monkeypatch.setattr(co_filer, "LEFT_OUT", {})
    fx.run(companyfacts.NAME, "2026-11-11")
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]


@pytest.mark.parametrize("scale, words", [
    (0.4, "0 of 24 values equal the company's own"),
    # A partnership shares the balance sheet with its general partner, not the income and equity of the owner.
    ({"NetIncomeLoss": 1.02, "StockholdersEquity": 1.02}, "0 of 4 net income and equity values"),
    # A trust that owns 99.6 % of its partnership: near is not the same.
    # (Unrounded figures here; the rounded case is test_a_near_twins_figures_inside_the_rounding_are_refused.)
    ({"NetIncomeLoss": 0.996, "StockholdersEquity": 0.996}, "0 of 4 net income and equity values"),
])
def test_figures_that_are_not_the_parents_are_refused(sec, scale, words):
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER], scale)}, JOINT)
    fx.run(companyfacts.NAME, "2026-11-10")
    assert _revenue("2026-09-30") == []
    folder = companyfacts.cik_dir(P) / "co_filer"
    assert words in base.read_raw_json(folder / f"{Q3}.none.json")["why"]
    assert not list(folder.glob("*.json.gz"))


DAYS = ("2025-12-31", "2025-09-30", "2025-06-30", "2025-03-31", "2024-12-31")


def _sheet(accn: str, filed: str, values: dict[str, int | list[int]], unit: str = "USD") -> dict:
    """A facts answer of one report: ``values`` of ``{concept: its value on the first of DAYS}``, or a list with one
    value for each of the first days."""
    return {"facts": {"us-gaap": {concept: {"units": {unit: [
        fx._fact(val, day, accn, filed, "10-Q", "Q2", 2026)
        for day, val in zip(DAYS, vals if isinstance(vals, list) else [vals])]}} for concept, vals in values.items()}}}


MILLIONS = [(i + 3) * 1_000_000 for i in range(22)]
THOUSANDS = [(i + 3) * 1_000_000 + i * 1_000 for i in range(22)]


@pytest.mark.parametrize("shared, parent, twin", [
    pytest.param(MILLIONS, (20_400_000, 80_400_000), (20_318_400, 80_078_400), id="whole millions"),
    pytest.param(MILLIONS, (20_000_000, 80_000_000), (19_920_000, 79_680_000), id="whole millions, parent on the unit"),
    pytest.param(THOUSANDS, (20_400_700, 80_400_600), (20_400_300, 80_400_300), id="whole thousands"),
    pytest.param(THOUSANDS, (20_400_000, 80_400_000), (20_399_600, 80_399_700),
                 id="whole thousands, parent on the unit"),
])
def test_a_near_twins_figures_inside_the_rounding_are_refused(shared, parent, twin):
    """A trust that owns 99.6 % of its partnership has almost the partnership's figures. Two reports rounded to the
    same unit are compared number by number, and a value that is not itself rounded gets no allowance."""
    lines = {f"Line{i}": v for i, v in enumerate(shared)}
    own = _sheet(Q1, "2026-04-23", {**lines, "NetIncomeLoss": parent[0], "StockholdersEquity": parent[1]})
    found = _sheet(Q3, "2026-10-21", {**lines, "NetIncomeLoss": twin[0], "StockholdersEquity": twin[1]})
    why, counts = co_filer.refusal(own, co_filer.of_accession(found, Q3))
    assert why is not None and "0 of 2 net income and equity values" in why
    assert counts.items() >= {"compared": 24, "equal": 22, "owner_compared": 2, "owner_equal": 0}.items()


def test_a_near_twin_that_reports_in_a_larger_unit_is_refused():
    """The trust reports to the hundred thousand, its partnership in whole millions. The lines they share are equal
    through the rounding allowance; net income and equity get none."""
    lines = {f"Line{i}": (i + 3) * 1_000_000 + (i % 9 + 1) * 100_000 for i in range(22)}
    own = _sheet(Q1, "2026-04-23", {**lines, "NetIncomeLoss": 20_400_000, "StockholdersEquity": 80_400_000})
    twin = {**lines, "NetIncomeLoss": 20_318_400, "StockholdersEquity": 80_078_400}
    found = _sheet(Q3, "2026-10-21", {concept: round(val, -6) for concept, val in twin.items()})
    why, counts = co_filer.refusal(own, co_filer.of_accession(found, Q3))
    assert why is not None and "0 of 2 net income and equity values" in why
    assert counts.items() >= {"compared": 24, "equal": 22, "owner_compared": 2, "owner_equal": 0}.items()


def test_a_near_twin_that_reports_in_a_smaller_unit_is_refused():
    """The trust reports in whole millions, its partnership in whole thousands: a report finer than the company's own
    earlier ones gets no allowance."""
    own = {f"Line{i}": (i + 3) * 1_000_000 for i in range(22)}
    twin = {concept: val - 351_000 - i * 1_000 for i, (concept, val) in enumerate(own.items())}
    own_body = _sheet(Q1, "2026-04-23", {**own, "NetIncomeLoss": 20_000_000, "StockholdersEquity": 80_000_000})
    found = _sheet(Q3, "2026-10-21", {**twin, "NetIncomeLoss": 19_920_000, "StockholdersEquity": 79_680_000})
    why, counts = co_filer.refusal(own_body, co_filer.of_accession(found, Q3))
    assert why == "0 of 24 values equal the company's own"
    assert counts.items() >= {"compared": 24, "equal": 0, "owner_compared": 2, "owner_equal": 0}.items()


@pytest.mark.parametrize("days, equal, why", [
    (5, 3, None), (4, 2, "2 of 4 net income and equity values equal the company's own")])
def test_more_than_half_of_the_owner_values_must_be_equal(days, equal, why):
    """One of the owner values is an equal net income, the others are equity."""
    lines = {**{f"Line{i}": 1_234_567 + i for i in range(20)}, "NetIncomeLoss": 8_765_432}
    equity = [7_654_321 + n for n in range(days - 1)]
    own = _sheet(Q1, "2026-04-23", {**lines, "StockholdersEquity": equity})
    found = _sheet(Q3, "2026-10-21", {**lines, "StockholdersEquity": [
        val if n < equal - 1 else 2 * val for n, val in enumerate(equity)]})
    said, counts = co_filer.refusal(own, co_filer.of_accession(found, Q3))
    assert (counts["owner_compared"], counts["owner_equal"]) == (days, equal)
    assert said == why


@pytest.mark.parametrize("equal, why", [(12, None), (11, "11 of 20 values equal the company's own")])
def test_six_in_ten_of_the_values_must_be_equal(equal, why):
    owner = {"NetIncomeLoss": 7_654_321, "StockholdersEquity": 8_765_432}
    lines = {f"Line{i}": 1_234_567 + i for i in range(18)}
    own = _sheet(Q1, "2026-04-23", {**lines, **owner})
    found = _sheet(Q3, "2026-10-21", {**{concept: val if i < equal - 2 else 2 * val
                                         for i, (concept, val) in enumerate(lines.items())}, **owner})
    said, counts = co_filer.refusal(own, co_filer.of_accession(found, Q3))
    assert counts.items() >= {"compared": 20, "equal": equal, "owner_compared": 2, "owner_equal": 2}.items()
    assert said == why


INCOME, INCOME_COMMON = "NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"
EQUITY, MINORITY = "StockholdersEquity", "MinorityInterest"
SAME = {f"Line{i}": 1_234_567 + i for i in range(20)}        # twenty lines that are no owner value


def _joined(*bodies: dict) -> dict:
    """One facts answer with the facts of ``bodies``, in their order."""
    gaap: dict = {}
    for body in bodies:
        for concept, c in body["facts"]["us-gaap"].items():
            for unit, items in c["units"].items():
                gaap.setdefault(concept, {"units": {}})["units"].setdefault(unit, []).extend(items)
    return {"facts": {"us-gaap": gaap}}


def _compared(own: dict, found: dict) -> tuple[str | None, dict]:
    """``co_filer.refusal`` of two sets of values (``_sheet``), whole answers taken as they are."""
    own = own if "facts" in own else _sheet(Q1, "2026-04-23", own)
    found = found if "facts" in found else _sheet(Q3, "2026-10-21", found)
    return co_filer.refusal(own, co_filer.of_accession(found, Q3))


def test_a_near_twin_with_the_parents_equity_and_minority_interest_is_refused_for_its_net_income():
    """Vornado's partnership in 2012: equity and minority interest are the trust's numbers, net income is not."""
    own = {**SAME, INCOME: 251_522, EQUITY: 6_828_316, MINORITY: 680_131}
    why, counts = _compared(own, {**own, INCOME: 270_667})
    assert (counts["owner_compared"], counts["owner_equal"]) == (3, 2)
    assert why == "0 of 1 net income values equal the company's own"


def test_a_report_with_no_net_income_value_compared_is_refused():
    why, counts = _compared({**SAME, MINORITY: 680_131}, {**SAME, MINORITY: 680_131, INCOME: 131_928})
    assert (counts["owner_compared"], counts["owner_equal"]) == (1, 1)
    assert why == "0 of 0 net income values equal the company's own"


def test_net_income_that_differs_under_the_other_tag_is_refused():
    why, _ = _compared({**SAME, INCOME_COMMON: 251_522, EQUITY: 6_828_316},
                       {**SAME, INCOME: 270_667, EQUITY: 6_828_316})
    assert why == "0 of 1 net income values equal the company's own"


def test_the_other_net_income_tag_does_not_help_a_value_that_differs_under_its_own():
    own = {**SAME, INCOME: 251_522, INCOME_COMMON: 270_667, EQUITY: 6_828_316, MINORITY: 680_131}
    why, _ = _compared(own, {**SAME, INCOME: 270_667, EQUITY: 6_828_316, MINORITY: 680_131})
    assert why == "0 of 1 net income values equal the company's own"


def test_net_income_that_is_equal_under_the_other_tag_is_taken():
    """Entergy tags NetIncomeLoss where its earlier reports tagged the income available to common stockholders."""
    why, counts = _compared({**SAME, INCOME_COMMON: [251_522, 260_000], EQUITY: 6_828_316},
                            {**SAME, INCOME: [251_522, 260_000], EQUITY: 6_828_316})
    assert why is None
    assert (counts["income_compared"], counts["income_equal"]) == (2, 2)
    assert (counts["compared"], counts["owner_compared"]) == (21, 1)                 # counted for net income alone


@pytest.mark.parametrize("tag, income", [(INCOME, (2, 1)), (INCOME_COMMON, (2, 1))])
def test_the_counts_say_how_many_net_income_values_are_equal(tag, income):
    """Under the same tag, and under the other one when the same has none."""
    _, counts = _compared({**SAME, tag: [251_522, 260_000], EQUITY: [6_828_316, 6_900_000]},
                          {**SAME, INCOME: [251_522, 270_667], EQUITY: [6_828_316, 6_900_000]})
    assert (counts["income_compared"], counts["income_equal"]) == income


def test_half_of_the_net_income_values_equal_is_enough():
    """SL Green restated two of four in November 2026."""
    own = {**SAME, INCOME: [251_522, 260_000, 270_000, 280_000], EQUITY: 6_828_316}
    why, counts = _compared(own, {**own, INCOME: [251_522, 260_000, 271_111, 281_111]})
    assert why is None and (counts["owner_compared"], counts["owner_equal"]) == (5, 3)
    assert (counts["income_compared"], counts["income_equal"]) == (4, 2)


def test_net_income_that_differs_in_the_newest_period_is_refused():
    """Half of the net income values are equal, but only the older one."""
    own = {**SAME, INCOME: [10_000_000, 9_000_000], EQUITY: 100_000_000, MINORITY: 5_000_000}
    why, counts = _compared(own, {**own, INCOME: [40_000_000, 9_000_000]})
    assert (counts["owner_compared"], counts["owner_equal"]) == (4, 3)
    assert (counts["income_compared"], counts["income_equal"]) == (2, 1)
    assert why == "none of the 1 net income values of the newest period (2025-12-31) equals the company's own"


def test_the_newest_net_income_is_found_when_it_is_listed_last():
    """The SEC lists the oldest period first."""
    owner = {EQUITY: 100_000_000, MINORITY: 5_000_000}
    own = _sheet(Q1, "2026-04-23", {**SAME, **owner, INCOME: [10_000_000, 9_000_000]})
    found = _sheet(Q3, "2026-10-21", {**SAME, **owner, INCOME: [40_000_000, 9_000_000]})
    for body in (own, found):
        body["facts"]["us-gaap"][INCOME]["units"]["USD"].reverse()
    assert _compared(own, found)[0] == (
        "none of the 1 net income values of the newest period (2025-12-31) equals the company's own")


def test_a_net_income_value_without_an_end_is_not_the_newest():
    def report(accn, filed, income):
        no_end = fx._fact(77_777, None, accn, filed, "10-Q", "Q2", 2026)
        return _joined(_sheet(accn, filed, {**SAME, INCOME: income, EQUITY: 6_828_316}),
                       {"facts": {"us-gaap": {INCOME: {"units": {"USD": [no_end]}}}}})
    why, counts = _compared(report(Q1, "2026-04-23", 251_522), report(Q3, "2026-10-21", 999))
    assert (counts["income_compared"], counts["income_equal"]) == (2, 1)
    assert why == "none of the 1 net income values of the newest period (2025-12-31) equals the company's own"


def test_one_equal_net_income_value_of_the_newest_period_is_enough():
    """AEP in July 2026: one of the two values of its newest compared period is equal."""
    own = {**SAME, INCOME: 251_522, INCOME_COMMON: 250_000, EQUITY: 6_828_316}
    why, counts = _compared(own, {**own, INCOME_COMMON: 260_000})
    assert why is None and (counts["income_compared"], counts["income_equal"]) == (2, 1)


def test_less_than_half_of_the_net_income_values_equal_is_refused():
    own = {**SAME, INCOME: [251_522, 260_000, 270_000, 280_000], EQUITY: [6_828_316, 6_900_000, 7_000_000]}
    why, counts = _compared(own, {**own, INCOME: [251_522, 261_111, 271_111, 281_111]})
    assert (counts["owner_compared"], counts["owner_equal"]) == (7, 4)
    assert why == "1 of 4 net income values equal the company's own"


def test_a_report_with_no_owner_value_compared_is_refused():
    why, counts = _compared(SAME, {**SAME, INCOME: 251_522})
    assert counts["equal"] == counts["compared"] == 20
    assert why == "0 of 0 net income and equity values equal the company's own"


def test_two_reports_in_the_same_unit_get_no_allowance_on_any_line():
    """Both in whole millions but for two of the own values, each within half a million of the found one."""
    lines = {f"Line{i}": (i + 3) * 1_000_000 for i in range(18)}
    owner = {INCOME: 40_000_000, EQUITY: 50_000_000}
    own = {concept: val + (400_000 if i < 2 else 0) for i, (concept, val) in enumerate(lines.items())}
    found = {concept: val + (5_000_000 if i >= 11 else 0) for i, (concept, val) in enumerate(lines.items())}
    why, counts = _compared({**own, **owner}, {**found, **owner})
    assert (counts["compared"], counts["equal"]) == (20, 11)
    assert why == "11 of 20 values equal the company's own"


@pytest.mark.parametrize("newest_first", [True, False])
def test_the_comparison_uses_the_companys_newest_filing_of_a_period(newest_first):
    found = {**SAME, INCOME: 251_522, EQUITY: 6_828_316}
    reports = [_sheet(Q1, "2026-04-23", found),
               _sheet("0000753308-26-000005", "2026-02-13", {concept: 2 * val for concept, val in found.items()})]
    why, counts = _compared(_joined(*(reports if newest_first else reports[::-1])), found)
    assert why is None and counts["equal"] == counts["compared"] == 22


FIRST = {**SAME, INCOME: 251_522, EQUITY: 6_828_316}
RESTATED = {concept: 2 * val for concept, val in FIRST.items()}


def _restated_later(newest_first: bool) -> dict:
    """A company that filed ``FIRST`` before the found report's day (21 Oct 2026) and restated it after."""
    reports = [_sheet("0000753308-26-000099", "2026-11-20", RESTATED), _sheet(Q2, "2026-08-05", FIRST)]
    return _joined(*(reports if newest_first else reports[::-1]))


@pytest.mark.parametrize("newest_first", [True, False])
def test_a_later_restatement_does_not_refuse_the_companys_own_report(newest_first):
    why, counts = _compared(_restated_later(newest_first), FIRST)
    assert why is None and counts["equal"] == counts["compared"] == 22


@pytest.mark.parametrize("newest_first", [True, False])
def test_figures_the_company_only_filed_later_do_not_take_another_ones_report(newest_first):
    why, _ = _compared(_restated_later(newest_first), RESTATED)
    assert why == "0 of 22 values equal the company's own"


@pytest.mark.parametrize("said", ["2027-01-05", ""], ids=["a later day", "no day"])
def test_the_filing_day_the_caller_knows_is_used_and_not_what_the_facts_say(said):
    found = co_filer.of_accession(_sheet(Q3, said, FIRST), Q3)
    why, counts = co_filer.refusal(_restated_later(True), found, date(2026, 10, 21))
    assert why is None and counts["equal"] == counts["compared"] == 22


def test_a_value_filed_on_the_day_of_the_report_counts_as_filed_by_then():
    own = _joined(_sheet(Q2, "2026-08-05", RESTATED), _sheet("0000753308-26-000080", "2026-10-21", FIRST))
    why, counts = _compared(own, FIRST)
    assert why is None and counts["equal"] == counts["compared"] == 22


def test_a_period_the_company_first_filed_after_the_report_is_compared():
    """NW Natural Holdings in 2018: the history before its first own report stands under its predecessor."""
    before, after = dict(list(FIRST.items())[:5]), dict(list(FIRST.items())[5:])
    own = _joined(_sheet(Q1, "2026-04-23", before), _sheet("0000753308-26-000099", "2026-11-20", after))
    why, counts = _compared(own, FIRST)
    assert why is None and counts["equal"] == counts["compared"] == 22


@pytest.mark.parametrize("newest_first", [True, False])
def test_of_the_filings_after_the_report_the_first_is_compared(newest_first):
    reports = [_sheet("0000753308-27-000010", "2027-02-12", RESTATED),
               _sheet("0000753308-26-000099", "2026-11-20", FIRST)]
    why, counts = _compared(_joined(*(reports if newest_first else reports[::-1])), FIRST)
    assert why is None and counts["equal"] == counts["compared"] == 22


@pytest.mark.parametrize("concept", [EQUITY, MINORITY, INCOME_COMMON])
def test_each_owner_concept_counts(concept):
    """One of two net income values is equal, a tie: the equal value of ``concept`` decides."""
    own = {**SAME, INCOME: [251_522, 260_000], concept: 680_131}
    why, counts = _compared(own, {**own, INCOME: [251_522, 270_667]})
    assert why is None and (counts["owner_compared"], counts["owner_equal"]) == (3, 2)


def test_only_dollars_get_the_rounding_allowance():
    """Ten dollar lines are equal through the allowance; nine share counts, as near, are not."""
    dollars = {f"Line{i}": (i + 3) * 1_000_000 + 400_000 for i in range(10)}
    shares = {f"Shares{i}": (i + 3) * 1_000_000 + 400_000 for i in range(9)}
    owner = {INCOME: 40_000_000, EQUITY: 50_000_000}

    def report(accn, filed, digits):
        return _joined(_sheet(accn, filed, {**{c: round(v, digits) for c, v in dollars.items()}, **owner}),
                       _sheet(accn, filed, {c: round(v, digits) for c, v in shares.items()}, "shares"))
    why, counts = _compared(report(Q1, "2026-04-23", 0), report(Q3, "2026-10-21", -6))
    assert (counts["compared"], counts["equal"]) == (21, 12)
    assert why == "12 of 21 values equal the company's own"


def test_the_same_concept_and_day_in_two_units_are_two_values():
    dollars = {**{f"Line{i}": 1_234_567 + i for i in range(10)}, INCOME: 251_522, EQUITY: 6_828_316}
    shares = {f"Line{i}": 333 + i for i in range(10)}

    def report(accn, filed):
        return _joined(_sheet(accn, filed, dollars), _sheet(accn, filed, shares, "shares"))
    why, counts = _compared(report(Q1, "2026-04-23"), report(Q3, "2026-10-21"))
    assert why is None and counts["equal"] == counts["compared"] == 22


@pytest.mark.parametrize("values, unit", [
    ([3_000_000] * 9 + [1_200_000], 1_000_000), ([3_000_000] * 8 + [1_200_000] * 2, 100_000),
    ([1_200_000] * 9 + [1_234_000], 100_000), ([1_234_000] * 9 + [1_234_567], 1_000),
    ([1_234_000] * 8 + [1_234_567] * 2, 0), ([], 0)])
def test_the_unit_of_a_report_is_the_one_nine_in_ten_of_its_values_are_whole_in(values, unit):
    assert co_filer._step(values) == unit


@pytest.mark.parametrize("lines, why", [
    (18, None), (17, "only 19 values can be compared with the company's own")])
def test_twenty_values_are_enough_to_compare(lines, why):
    own = {**dict(list(SAME.items())[:lines]), INCOME: 251_522, EQUITY: 6_828_316}
    assert _compared(own, own)[0] == why


def test_a_report_with_too_little_to_compare_is_refused():
    own = _body(P, "NEXTERA ENERGY INC", OWN)
    short = _body(S, "FPL", [(Q3, "2026-10-21", ["2025-12-31", "2026-09-30"])])
    why, counts = co_filer.refusal(own, co_filer.of_accession(short, Q3))
    assert counts["compared"] == counts["equal"] == 12 < co_filer.MIN_COMPARED
    assert why == "only 12 values can be compared with the company's own"


HUNDRED_THOUSANDS = dict.fromkeys(LINES + SHEET, 100_000)


def _in_whole_millions(scale: dict) -> dict:
    """The facts of the October report, each value rounded to a whole million."""
    found = co_filer.of_accession(_body(S, "PSO", [OCTOBER], scale), Q3)
    for units in found.values():
        for f in units["USD"]:
            f["val"] = round(f["val"], -6)
    return found


def test_values_rounded_to_whole_millions_still_agree():
    """AEP reports in whole millions what it had reported to the hundred thousand; its net income and equity were whole
    millions already."""
    scale = {**HUNDRED_THOUSANDS, "NetIncomeLoss": 1_000_000, "StockholdersEquity": 1_000_000}
    own, found = _body(P, "AMERICAN ELECTRIC POWER", OWN, scale), _in_whole_millions(scale)
    why, counts = co_filer.refusal(own, found)
    assert why is None
    assert counts.items() >= {"compared": 24, "equal": 24, "owner_compared": 4, "owner_equal": 4}.items()
    off = next(f for f in found["Revenues"]["USD"] if f["end"] == "2025-09-30")
    rounded, off["val"] = off["val"], _value("Revenues", "2025-09-30") * 100_000 - 200_000
    assert co_filer.refusal(own, found)[1]["equal"] == 23           # 200,000 off and not a whole million: not rounding
    off["val"] = rounded
    for units in found.values():
        for f in units["USD"]:
            f["val"] += 1_000_000
    assert co_filer.refusal(own, found)[1]["equal"] == 0                             # a million off is not rounding


def test_owner_values_get_no_rounding_allowance():
    own = _body(P, "AMERICAN ELECTRIC POWER", OWN, HUNDRED_THOUSANDS)
    why, counts = co_filer.refusal(own, _in_whole_millions(HUNDRED_THOUSANDS))
    assert why is not None and "0 of 4 net income and equity values" in why
    assert counts.items() >= {"compared": 24, "equal": 20, "owner_compared": 4, "owner_equal": 0}.items()


def test_a_zero_on_both_sides_is_not_counted():
    said = ("NetIncomeLoss", "StockholdersEquity", "Assets")
    zeros = {c: 0.0 for c in LINES + SHEET if c not in said}
    why, _ = co_filer.refusal(_body(P, "NEXTERA", OWN, zeros), co_filer.of_accession(_body(S, "FPL", [OCTOBER], zeros), Q3))
    assert why == "only 6 values can be compared with the company's own"


def test_only_the_reports_of_the_parent_are_taken_from_the_subsidiarys_facts(sec):
    """Williams' list shows two reports its subsidiary filed for itself: the figures refuse them, not the list."""
    alone = ("0000037634-26-000005", "2026-08-14", ["2025-09-30", "2025-12-31", "2026-06-30"])
    indexes = {**JOINT, **_index(("20260814", [(P, "NEXTERA ENERGY INC", alone[0]),
                                               (S, "FLORIDA POWER & LIGHT CO", alone[0])]))}
    facts = _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])
    for concept, c in _body(S, "FLORIDA POWER & LIGHT CO", [alone], 0.4)["facts"]["us-gaap"].items():
        facts["facts"]["us-gaap"][concept]["units"]["USD"] += c["units"]["USD"]
    _stored(sec, {S: facts}, indexes, listed=((Q1, "2026-04-23"), (alone[0], "2026-08-14"), (Q3, "2026-10-21")))
    fx.run(companyfacts.NAME, "2026-11-10")
    assert fx.q("SELECT DISTINCT accn FROM fundamental_fact WHERE cik = ? ORDER BY accn", P) == [(Q1,), (Q3,)]
    mark = base.read_raw_json(companyfacts.cik_dir(P) / "co_filer" / f"{alone[0]}.none.json")
    assert "0 of 24 values" in mark["why"]


def test_a_report_is_compared_with_the_one_taken_before_it(sec):
    """October repeats one period of the company's own answer (12 values, too few) and one that only July holds."""
    late = (Q3, "2026-10-21", ["2025-12-31", "2026-06-30", "2026-09-30"])
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [JULY, late])}, JOINT)
    fx.run(companyfacts.NAME, "2026-11-10")
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]


def test_a_report_without_a_co_filer_asks_nobody_and_waits(sec):
    _stored(sec, {}, _index(("20260724", [(P, "NEXTERA ENERGY INC", Q2)]), ("20261021", [(P, "NEXTERA ENERGY INC", Q3)])))
    before = len(sec.calls("companyfacts"))
    fx.run(companyfacts.NAME, "2026-11-10")
    assert len(sec.calls("companyfacts")) == before
    folder = companyfacts.cik_dir(P)
    assert base.read_raw_json(folder / "co_filer" / f"{Q3}.none.json")["why"] == "no co-filer in the daily index"
    filed = date(2026, 10, 21)
    assert not co_filer.due(folder, Q3, filed, date(2026, 12, 9)) and co_filer.due(folder, Q3, filed, date(2026, 12, 10))
    young = date(2026, 11, 9)                                                        # asked again after a day
    assert not co_filer.due(folder, Q3, young, date(2026, 11, 10)) and co_filer.due(folder, Q3, young, date(2026, 11, 11))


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


def test_the_rest_of_a_report_the_own_answer_now_holds_carries_the_own_reads_day(sec):
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])}, JOINT)
    fx.run(companyfacts.NAME, "2026-11-10")
    q4 = "0000753308-26-000090"
    own = _body(P, "NEXTERA ENERGY INC", [*OWN, OCTOBER, (q4, "2026-11-12", ["2026-03-31"])])
    for concept in set(LINES + SHEET) - {"Assets"}:
        usd = own["facts"]["us-gaap"][concept]["units"]
        usd["USD"] = [f for f in usd["USD"] if f["accn"] != Q3]
    sec.routes.clear()
    fx.sec_routes(sec, {P: own}, _index(("20261112", [(P, "NEXTERA ENERGY INC", q4)])))
    fx.run(companyfacts.NAME, "2026-11-13")
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]        # still from the co-filer's facts
    assert fx.q("SELECT DISTINCT source_as_of FROM fundamental_fact WHERE cik = ? AND accn = ?", P, Q3) == [
        (date(2026, 11, 13),)]


def test_a_report_taken_while_the_own_answer_is_gone_is_typed_in_the_same_run(sec):
    """The daily index names the report, the SEC answers 404 for the parent's facts, the subsidiary's hold it."""
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])},
            _index(("20261109", [(P, "NEXTERA ENERGY INC", Q3), (S, "FLORIDA POWER & LIGHT CO", Q3)])),
            listed=((Q1, "2026-04-23"),))
    sec.routes[:] = [r for r in sec.routes if f"CIK{int(P):010d}" not in r[0]]
    before = _asked(sec, P)
    fx.run(companyfacts.NAME, "2026-11-10")
    assert _asked(sec, P) == before + 1 and list(companyfacts.cik_dir(P).glob("*.absent.json"))
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]


def test_the_own_answer_is_asked_again_while_a_report_taken_from_a_co_filer_is_young(sec):
    report = (Q3, "2026-11-09", OCTOBER[2])
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [report])},
            _index(("20261109", [(P, "NEXTERA ENERGY INC", Q3), (S, "FLORIDA POWER & LIGHT CO", Q3)])),
            listed=((Q1, "2026-04-23"),))
    before = _asked(sec, P)
    fx.run(companyfacts.NAME, "2026-11-10")
    assert _asked(sec, P) == before + 1
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]
    check = fx.run(companyfacts.NAME, "2026-11-11")                                  # still not in the own answer
    assert _asked(sec, P) == before + 2 and _asked(sec, S) == 1
    assert "not in the XBRL API yet" not in check["note"], check["note"]
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]
    sec.routes.clear()
    fx.sec_routes(sec, {P: _body(P, "NEXTERA ENERGY INC", [*OWN, report], {"Revenues": 3.0})})
    fx.run(companyfacts.NAME, "2026-11-12")
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30") * 3, Q3)]    # the own answer's figure
    assert fx.q("SELECT DISTINCT source_as_of FROM fundamental_fact WHERE cik = ? AND accn = ?", P, Q3) == [
        (date(2026, 11, 12),)]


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


def test_a_report_is_compared_as_of_the_day_the_filing_list_names(sec):
    """The company restated the repeated periods on 3 Nov; the found facts carry a day after that by mistake."""
    ends = ["2025-09-30", "2025-12-31"]
    own = _body(P, "NEXTERA ENERGY INC", OWN)
    own = {**own, **_joined(own, _body(P, "NEXTERA ENERGY INC", [("0000753308-26-000088", "2026-11-03", ends)], 2.0))}
    listed = ((Q1, "2026-04-23"), (Q3, "2026-10-21"))
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [(Q3, "2026-11-05", OCTOBER[2])])}, JOINT, listed=listed,
            others={P: (own, listed)})
    fx.run(companyfacts.NAME, "2026-11-10")
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]


def test_the_next_co_filer_is_asked_when_the_first_ones_figures_are_refused(sec):
    first = "17797"
    index = _index(("20261021", [(P, "NEXTERA ENERGY INC", Q3), (first, "OTHER SUBSIDIARY", Q3),
                                 (S, "FLORIDA POWER & LIGHT CO", Q3)]))
    _stored(sec, {first: _body(first, "OTHER SUBSIDIARY", [OCTOBER], 0.4),
                  S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])}, index,
            listed=((Q1, "2026-04-23"), (Q3, "2026-10-21")))
    fx.run(companyfacts.NAME, "2026-11-10")
    folder = companyfacts.cik_dir(P) / "co_filer"
    assert base.read_raw_json(folder / f"{Q3}.json.gz")["co_filer"] == S
    assert not list(folder.glob("*.none.json"))


OTHER, OTHER_SUB, OTHER_REPORT = "900001", "900002", "0000900001-26-000009"


def _two_companies(sec, co_filers: dict):
    """``P`` and, after it, ``OTHER``, whose 10-K is only in the facts of ``OTHER_SUB``."""
    fx.spine(rows=[PARENT, {**PARENT, "ticker": "OTH", "cik": OTHER, "name": "OTHER HOLDINGS INC", "gvkey": "900001"}])
    day = "20261021"
    joint = fx.daily_index([(P, "NEXTERA ENERGY INC", "10-Q", day, Q3), (S, "FLORIDA POWER & LIGHT CO", "10-Q", day, Q3),
                            (OTHER, "OTHER HOLDINGS INC", "10-K", day, OTHER_REPORT),
                            (OTHER_SUB, "OTHER OPERATING CO", "10-K", day, OTHER_REPORT)])
    own = "0000900001-26-000002"
    _stored(sec, {OTHER_SUB: _body(OTHER_SUB, "OTHER OPERATING CO", [(OTHER_REPORT, *OCTOBER[1:])]), **co_filers},
            {day: joint}, listed=((Q1, "2026-04-23"), (Q3, "2026-10-21")),
            others={OTHER: (_body(OTHER, "OTHER HOLDINGS INC", [(own, *OWN[0][1:])]), ((own, "2026-04-23"),
                                                                                    (OTHER_REPORT, "2026-10-21")))})
    return companyfacts.cik_dir(OTHER) / "co_filer" / f"{OTHER_REPORT}.json.gz"


def test_a_co_filers_answer_that_keeps_failing_does_not_stop_the_next_company(sec):
    """#1123: one EDGAR document answering 504 must not end the search for everyone after it, every day."""
    taken = _two_companies(sec, {})
    sec.add(f"companyfacts/CIK{int(S):010d}.json", "gateway timeout", status=504)
    check = fx.run(companyfacts.NAME, "2026-11-10")
    assert "1 report(s) of 1 companies" in check["note"] and "stopped at" not in check["note"], check["note"]
    assert taken.exists()
    assert not (companyfacts.cik_dir(P) / "co_filer").exists()                       # not written off: asked again


def test_a_co_filers_address_that_is_gone_does_not_stop_the_next_company(sec):
    """A 410 is about one address, not a refusal of us."""
    taken = _two_companies(sec, {})
    sec.add(f"companyfacts/CIK{int(S):010d}.json", "gone", status=410)
    check = fx.run(companyfacts.NAME, "2026-11-10")
    assert "1 report(s) of 1 companies" in check["note"] and "stopped at" not in check["note"], check["note"]
    assert taken.exists()
    assert not (companyfacts.cik_dir(P) / "co_filer").exists()                       # not written off: asked again


def test_a_failed_search_is_closed_by_the_run_that_takes_the_report(sec):
    _stored(sec, {}, JOINT)
    there = list(sec.routes)
    sec.add(f"companyfacts/CIK{int(S):010d}.json", "gateway timeout", status=504)
    fx.run(companyfacts.NAME, "2026-11-10")
    assert _open_issues() == [("co_filer_search_failed", f"{P}:{Q2}"), ("co_filer_search_failed", f"{P}:{Q3}")]
    sec.routes[:] = there
    fx.sec_routes(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [JULY, OCTOBER])})
    fx.run(companyfacts.NAME, "2026-11-11")
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]
    assert _open_issues() == []


def test_a_failed_search_is_closed_when_the_own_answer_holds_the_report(sec):
    report = (Q3, "2026-11-09", OCTOBER[2])
    _stored(sec, {}, _index(("20261109", [(P, "NEXTERA ENERGY INC", Q3), (S, "FLORIDA POWER & LIGHT CO", Q3)])),
            listed=((Q1, "2026-04-23"),))
    sec.add(f"companyfacts/CIK{int(S):010d}.json", "gateway timeout", status=504)
    fx.run(companyfacts.NAME, "2026-11-10")
    assert _open_issues() == [("co_filer_search_failed", f"{P}:{Q3}")]
    sec.routes.clear()
    fx.sec_routes(sec, {P: _body(P, "NEXTERA ENERGY INC", [*OWN, report])})
    fx.run(companyfacts.NAME, "2026-11-11")
    assert _open_issues() == []


def test_a_refused_report_stays_open_while_another_report_of_the_company_is_taken(sec):
    later = ("0000753308-26-000090", "2026-11-10", ["2025-09-30", "2025-12-31", "2026-06-30"])
    facts = _body(S, "FLORIDA POWER & LIGHT CO", [later])
    for concept, c in _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER], 0.4)["facts"]["us-gaap"].items():
        facts["facts"]["us-gaap"][concept]["units"]["USD"] += c["units"]["USD"]
    both = [(P, "NEXTERA ENERGY INC", later[0]), (S, "FLORIDA POWER & LIGHT CO", later[0])]
    _stored(sec, {S: facts}, {**JOINT, **_index(("20261110", both))}, listed=((Q1, "2026-04-23"), (Q3, "2026-10-21")))
    fx.run(companyfacts.NAME, "2026-11-09")
    assert _open_issues() == [("co_filer_refused", f"{P}:{Q3}")]
    fx.run(companyfacts.NAME, "2026-11-11")                                          # October waits for RETRY_DAYS
    assert (companyfacts.cik_dir(P) / "co_filer" / f"{later[0]}.json.gz").exists()
    assert _open_issues() == [("co_filer_refused", f"{P}:{Q3}")]


def test_the_issue_of_an_unreadable_file_is_closed_when_the_file_reads_again(sec):
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])}, JOINT,
            listed=((Q1, "2026-04-23"), (Q3, "2026-10-21")))
    raw = companyfacts.cik_dir(P) / "2026-11-05.json.gz"
    good = raw.read_bytes()
    raw.write_bytes(b"cut")
    fx.run(companyfacts.NAME, "2026-11-10")
    assert _open_issues() == [("co_filer_search_failed", P)]
    raw.write_bytes(good)
    fx.run(companyfacts.NAME, "2026-11-11")
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]
    assert _open_issues() == []


def test_a_refused_report_stays_open_on_a_day_its_search_fails(sec):
    """A co-filer that does not answer says nothing about the figures that were refused the day before."""
    index = _index(("20261109", [(P, "NEXTERA ENERGY INC", Q3), (S, "FLORIDA POWER & LIGHT CO", Q3)]))
    _stored(sec, {}, index, listed=((Q1, "2026-04-23"),))
    there, facts = list(sec.routes), f"companyfacts/CIK{int(S):010d}.json"
    report, key = (Q3, "2026-11-09", OCTOBER[2]), f"{P}:{Q3}"
    sec.add(facts, _body(S, "FLORIDA POWER & LIGHT CO", [report], 0.4))
    fx.run(companyfacts.NAME, "2026-11-10")
    assert _open_issues() == [("co_filer_refused", key)]
    sec.routes[:] = there
    sec.add(facts, "gateway timeout", status=504)
    fx.run(companyfacts.NAME, "2026-11-11")
    assert _open_issues() == [("co_filer_refused", key), ("co_filer_search_failed", key)]
    sec.routes[:] = there
    sec.add(facts, _body(S, "FLORIDA POWER & LIGHT CO", [report]))
    fx.run(companyfacts.NAME, "2026-11-12")
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]
    assert _open_issues() == []


def test_the_issue_of_a_report_that_is_no_longer_looked_for_is_closed(sec):
    """Filed on 7 Oct 2025: 399 days old on the first run and searched, 401 on the second and not. On the third it is
    429 days old and its marker 30, so that only its age keeps it from being searched."""
    old = ("0000753308-25-000070", "2025-10-07", ["2025-06-30", "2025-09-30"])
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [old], 0.4)},
            _index(("20251007", [(P, "NEXTERA ENERGY INC", old[0]), (S, "FLORIDA POWER & LIGHT CO", old[0])])),
            listed=((old[0], old[1]), (Q1, "2026-04-23")))
    fx.run(companyfacts.NAME, "2026-11-10")
    assert _open_issues() == [("co_filer_refused", f"{P}:{old[0]}")]
    before = len(sec.calls("companyfacts"))
    for day in ("2026-11-12", "2026-12-10"):
        fx.run(companyfacts.NAME, day)
        assert len(sec.calls("companyfacts")) == before
        assert _open_issues() == []


def test_an_issue_that_cannot_be_recorded_does_not_end_the_run(sec, monkeypatch):
    """July's report is taken, then October's is refused and the ops store does not take the issue."""
    record = ops.record_issue

    def locked(dataset, kind, *args, **kwargs):
        if kind.startswith("co_filer_"):
            raise sqlite3.OperationalError("database is locked")
        return record(dataset, kind, *args, **kwargs)
    _stored(sec, {S: _joined(_body(S, "FLORIDA POWER & LIGHT CO", [JULY]),
                             _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER], 0.4))}, JOINT)
    monkeypatch.setattr(ops, "record_issue", locked)
    check = fx.run(companyfacts.NAME, "2026-11-10")
    assert check["result"] == "changed" and "database is locked" in check["note"], check
    assert _revenue("2026-06-30") == [(_value("Revenues", "2026-06-30"), Q2)] and _revenue("2026-09-30") == []


def test_issues_that_cannot_be_closed_do_not_end_the_run(sec, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError("the ops store does not answer")
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])}, JOINT)
    monkeypatch.setattr(retried_issues, "resolve", broken)
    check = fx.run(companyfacts.NAME, "2026-11-10")
    assert check["result"] == "changed" and "the ops store does not answer" in check["note"], check
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]


def test_the_search_stops_when_the_sec_keeps_failing(sec, monkeypatch):
    monkeypatch.setattr(co_filer, "MAX_FAILED", 1)
    taken = _two_companies(sec, {})
    sec.add(f"companyfacts/CIK{int(S):010d}.json", "gateway timeout", status=504)
    check = fx.run(companyfacts.NAME, "2026-11-10")
    assert "stopped at 753308" in check["note"] and not taken.exists(), check["note"]


def test_the_search_stops_at_the_first_429(sec):
    """A 429 is the SEC slowing us down, not one bad address: the companies after it are not asked for in this run."""
    taken = _two_companies(sec, {})
    sec.add(f"companyfacts/CIK{int(S):010d}.json", "too many requests", status=429)
    check = fx.run(companyfacts.NAME, "2026-11-10")
    assert "stopped at 753308" in check["note"] and not taken.exists(), check["note"]
    assert check["result"] in ("changed", "unchanged") and _asked(sec, OTHER_SUB) == 0, check
    assert _open_issues() == [("co_filer_search_failed", f"{P}:{Q3}")]               # one row, not two
    assert not (companyfacts.cik_dir(P) / "co_filer").exists()                       # not written off: asked again


def test_a_companys_unreadable_marker_stops_neither_the_run_nor_the_next_company(sec):
    taken = _two_companies(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])})
    base.write_raw_json(companyfacts.cik_dir(P) / "co_filer" / f"{Q3}.none.json", {})
    check = fx.run(companyfacts.NAME, "2026-11-10")
    assert check["result"] == "changed" and taken.exists(), check
    folder = companyfacts.cik_dir(P) / "co_filer"                                    # it counts as due: searched again
    assert (folder / f"{Q3}.json.gz").exists() and not (folder / f"{Q3}.none.json").exists()


def test_filing_lists_that_cannot_be_read_do_not_fail_the_run(sec, monkeypatch):
    def broken(companies, as_of):
        raise ValueError("not a Parquet file")
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])}, JOINT)
    monkeypatch.setattr(co_filer, "listed", broken)
    check = fx.run(companyfacts.NAME, "2026-11-10")
    assert check["result"] in ("changed", "unchanged") and "filing lists cannot be read" in check["note"], check


def test_the_issue_of_the_filing_lists_is_closed_when_they_read_again(sec, monkeypatch):
    def broken(companies, as_of):
        raise ValueError("not a Parquet file")
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])}, JOINT,
            listed=((Q1, "2026-04-23"), (Q3, "2026-10-21")))
    with monkeypatch.context() as patch:
        patch.setattr(co_filer, "listed", broken)
        fx.run(companyfacts.NAME, "2026-11-10")
    assert [kind for kind, _ in _open_issues()] == ["co_filer_search_failed"]
    fx.run(companyfacts.NAME, "2026-11-11")
    assert _open_issues() == []


def test_a_day_whose_index_is_not_there_writes_no_report_off(sec):
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])}, JOINT,
            listed=((Q1, "2026-04-23"), (Q3, "2026-10-21")))
    there = list(sec.routes)
    sec.routes[:] = [r for r in there if "20261021" not in r[0]]
    for name in ("master", "company"):
        sec.add(f"{name}.20261021.idx", MISSING_OBJECT, status=403, headers=MISSING_HEADERS)
    fx.run(companyfacts.NAME, "2026-11-10")
    assert not (companyfacts.cik_dir(P) / "co_filer").exists()
    sec.routes[:] = there
    fx.run(companyfacts.NAME, "2026-11-11")
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]


def test_a_report_the_index_lists_under_the_co_filer_only_is_taken(sec):
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])},
            _index(("20261021", [(S, "FLORIDA POWER & LIGHT CO", Q3)])),
            listed=((Q1, "2026-04-23"), (Q3, "2026-10-21")))
    fx.run(companyfacts.NAME, "2026-11-10")
    assert _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]


def test_a_report_the_index_of_its_day_does_not_list_is_written_off_with_an_issue(sec):
    """The stored index does not change, so the report waits like one that was not found, and an issue says so."""
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])},
            _index(("20261021", [(S, "FLORIDA POWER & LIGHT CO", "0000037634-26-000009")])),
            listed=((Q1, "2026-04-23"), (Q3, "2026-10-21")))
    fx.run(companyfacts.NAME, "2026-11-10")
    mark = base.read_raw_json(companyfacts.cik_dir(P) / "co_filer" / f"{Q3}.none.json")
    assert mark["why"] == "not in the daily index of 2026-10-21"
    assert _open_issues() == [("co_filer_search_failed", f"{P}:{Q3}")] and _asked(sec, S) == 0


def test_an_index_without_a_quarterly_or_annual_report_is_an_index(sec):
    """It was read and does not list the report: not the same as a day that has no index."""
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])},
            {"20261021": fx.daily_index([(S, "FLORIDA POWER & LIGHT CO", "8-K", "20261021", "0000037634-26-000009")])},
            listed=((Q1, "2026-04-23"), (Q3, "2026-10-21")))
    fx.run(companyfacts.NAME, "2026-11-10")
    mark = companyfacts.cik_dir(P) / "co_filer" / f"{Q3}.none.json"
    assert mark.exists() and base.read_raw_json(mark)["why"] == "not in the daily index of 2026-10-21"
    assert _open_issues() == [("co_filer_search_failed", f"{P}:{Q3}")] and _asked(sec, S) == 0


@pytest.mark.parametrize("stored", [gzip.compress(JOINT["20260724"].encode())[:40], b""], ids=["cut", "empty"])
def test_a_damaged_index_of_one_day_does_not_stop_the_report_of_another(sec, stored):
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [JULY, OCTOBER])}, JOINT)
    path = sec_index.raw_path(date(2026, 7, 24))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(stored)
    fx.run(companyfacts.NAME, "2026-11-10")
    folder = companyfacts.cik_dir(P) / "co_filer"
    assert (folder / f"{Q3}.json.gz").exists() and not list(folder.glob(f"{Q2}.*"))  # July is not written off
    assert _open_issues() == [("co_filer_search_failed", f"{P}:{Q2}")]


def test_an_index_without_a_single_filing_writes_no_report_off(sec):
    """A day on which a report was filed has filings: a stored index without one is damaged."""
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])}, {"20261021": fx.daily_index([])},
            listed=((Q1, "2026-04-23"), (Q3, "2026-10-21")))
    fx.run(companyfacts.NAME, "2026-11-10")
    assert not (companyfacts.cik_dir(P) / "co_filer").exists()
    assert _open_issues() == [("co_filer_search_failed", f"{P}:{Q3}")]


def test_a_day_whose_index_request_failed_is_asked_once_a_run(sec):
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [JULY, OCTOBER])}, {},
            listed=((Q1, "2026-04-23"), (Q2, "2026-10-21"), (Q3, "2026-10-21")))
    sec.add("master.20261021.idx", "gateway timeout", status=504)
    fx.run(companyfacts.NAME, "2026-11-10")
    assert len(sec.calls("20261021.idx")) == base.HTTP_ATTEMPTS                      # one request with its retries
    assert _open_issues() == [("co_filer_search_failed", f"{P}:{Q2}"), ("co_filer_search_failed", f"{P}:{Q3}")]


def test_an_index_in_another_shape_is_asked_once_a_run(sec):
    """The master index answered, so the day's company index is not asked either (``sec_index.fetch_day``)."""
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [JULY, OCTOBER])}, {"20261021": "<html>maintenance</html>"},
            listed=((Q1, "2026-04-23"), (Q2, "2026-10-21"), (Q3, "2026-10-21")))
    assert sec.calls("20261021.idx") == []
    fx.run(companyfacts.NAME, "2026-11-10")
    assert len(sec.calls("master.20261021.idx")) == 1 and sec.calls("company.20261021.idx") == []
    assert not (companyfacts.cik_dir(P) / "co_filer").exists()                       # neither report written off


def test_a_refused_request_ends_the_search_and_not_the_run(sec):
    _stored(sec, {}, JOINT)
    sec.add(f"companyfacts/CIK{int(S):010d}.json", "refused", status=403)
    check = fx.run(companyfacts.NAME, "2026-11-10")
    assert check["result"] in ("changed", "unchanged") and "stopped at 753308" in check["note"], check
    assert not (companyfacts.cik_dir(P) / "co_filer").exists()                       # nothing written off: asked again
