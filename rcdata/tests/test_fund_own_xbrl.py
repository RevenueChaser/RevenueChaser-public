"""#2174: a 20-F the SEC's companyfacts answer lacks is read from the report's own inline XBRL.

Every company here is Toyota's fixture CIK with invented figures. The SEC's answer (``fx.tm_facts``) ends with the year
to March 2025; the 20-F for the year to March 2026 is on disk. A test that says "not read" holds a report that is read
beside it, so it cannot pass where nothing is read at all.
"""
from __future__ import annotations

import json
from datetime import date

import duckdb
import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import companyfacts, filings

from . import fund_fixture as fx

CIK = "1094517"
OLD, NEW = "0001193125-25-150000", "0001193125-26-264811"
FILED = "2026-06-18"
YEAR, BEFORE = ("2025-04-01", "2026-03-31"), ("2024-04-01", "2025-03-31")
RATE = 0.01
DEBT = "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings"


def _flat(currencies=("JPY", "ARS")) -> dict:
    """One rate for every day from 2024, so a converted value is the tagged one times ``RATE``."""
    from revenuechaser.rcdata.build.fundamentals import fx_rates
    first = date(2024, 1, 1).toordinal()
    return fx_rates.index_rates([(c, date.fromordinal(first + n).isoformat(), RATE) for c in currencies
                                 for n in range(1000)])


def _context(cid: str, start: str | None, end: str, member: str = "") -> str:
    period = (f"<xbrli:startDate>{start}</xbrli:startDate><xbrli:endDate>{end}</xbrli:endDate>" if start
              else f"<xbrli:instant>{end}</xbrli:instant>")
    return (f'<xbrli:context id="{cid}"><xbrli:entity><xbrli:identifier>1</xbrli:identifier>{member}</xbrli:entity>'
            f"<xbrli:period>{period}</xbrli:period></xbrli:context>")


def _tag(concept: str, text: str, ctx: str = "y", unit: str = "cur", scale: str = "6", more: str = "",
         fmt: str = "num-dot-decimal") -> str:
    return (f'<ix:nonFraction name="{concept if ":" in concept else "ifrs-full:" + concept}" contextRef="{ctx}" '
            f'unitRef="{unit}" scale="{scale}" format="ixt:{fmt}" {more}>{text}</ix:nonFraction>')


def _report(*tags: str, currency: str = "JPY") -> str:
    segment = ('<xbrli:segment><xbrldi:typedMember dimension="x:PartAxis"><x:id>1</x:id></xbrldi:typedMember>'
               "</xbrli:segment>")
    return ("<html><body><ix:header><ix:resources>"
            + _context("y", *YEAR) + _context("b", *BEFORE) + _context("end", None, YEAR[1])
            + _context("bend", None, BEFORE[1]) + _context("part", *YEAR, member=segment)
            + f'<xbrli:unit id="cur"><xbrli:measure>iso4217:{currency}</xbrli:measure></xbrli:unit>'
            + '<xbrli:unit id="sh"><xbrli:measure>xbrli:shares</xbrli:measure></xbrli:unit>'
            + f'<xbrli:unit id="per"><xbrli:divide><xbrli:unitNumerator><xbrli:measure>iso4217:{currency}'
            + "</xbrli:measure></xbrli:unitNumerator><xbrli:unitDenominator><xbrli:measure>xbrli:shares"
            + "</xbrli:measure></xbrli:unitDenominator></xbrli:divide></xbrli:unit>"
            + "</ix:resources></ix:header>" + "".join(f"<p>{t}</p>" for t in tags) + "</body></html>")


REVENUE = _tag("Revenue", "50,000,000")          # 50 trillion for the new year


def _on_disk(html: str, form: str = "20-F", accn: str = NEW) -> None:
    """The report as ``sec/filings`` leaves it: the document, its sidecar, and the filing list that names it."""
    path = filings._doc_path(CIK, accn)
    base.write_raw_json(companyfacts.common.meta_path(path), {"cik": CIK, "accession": accn, "form": form})
    base.write_raw(path, html.encode())
    lists = filings._subs_dir(CIK) / "2026-06-19.json.gz"
    base.write_raw_json(lists, fx.submissions(CIK, [(accn, form, FILED, YEAR[1], "report.htm", "")]))


def _sec_answer(body: dict, as_of: str = "2026-11-05", accessions: list[str] | None = None):
    raw = companyfacts.cik_dir(CIK) / f"{as_of}.json.gz"
    base.write_raw_json(companyfacts.common.meta_path(raw), {
        "cik": CIK, "as_of": as_of, "fetched_at": 1.0, "run_id": "r",
        "accessions": sorted(companyfacts._accessions(body)) if accessions is None else accessions})
    base.write_raw_json(raw, body)
    return raw


def _typed(body: dict | None = None, **answer) -> dict:
    """``{(field, period_end): row}`` of the annual rows after the company is typed from the SEC's answer."""
    raw = _sec_answer(body or fx.tm_facts(), **answer)
    companyfacts.CompanyFacts._type_company(CIK, raw, [], _flat())
    part = companyfacts.common.parquet_dir(companyfacts.NAME) / f"cik={CIK}" / "part-0.parquet"
    con = duckdb.connect()
    try:
        cur = con.execute(f"SELECT * FROM read_parquet({base.sql_path(part)}) WHERE period_type = 'annual'")
        names = [d[0] for d in cur.description]
        return {(r["field"], r["period_end"].isoformat()): r for r in (dict(zip(names, row)) for row in cur.fetchall())}
    finally:
        con.close()


def _values(rows: dict) -> dict:
    return {k: round(r["value"]) for k, r in rows.items()}


@pytest.fixture(autouse=True)
def roots(market_roots):
    fx.parquet_root()


def test_the_new_year_is_served_from_the_report_with_its_own_accession():
    _on_disk(_report(REVENUE, _tag("Revenue", "48,000,000", "b")))
    rows = _typed()
    new = rows[("revenue", YEAR[1])]
    assert round(new["value"]) == 500_000_000_000                       # 50 trillion yen at the held rate
    assert (new["accn"], new["filed"], new["form"], new["fiscal_year"], new["source"]) == (
        NEW, date(2026, 6, 18), "20-F", 2026, "sec/companyfacts")
    assert round(rows[("revenue", BEFORE[1])]["value"]) == 480_000_000_000
    assert rows[("revenue", BEFORE[1])]["first_accn"] == OLD             # the SEC's own first report of that year


def test_the_secs_own_answer_replaces_the_report_once_it_carries_it():
    _on_disk(_report(REVENUE))
    assert _values(_typed())[("revenue", YEAR[1])] == 500_000_000_000
    body = fx.tm_facts()
    body["facts"]["ifrs-full"]["Revenue"]["units"]["JPY"].append(
        fx._fact(51e12, YEAR[1], NEW, FILED, "20-F", "FY", 2025, YEAR[0]))
    assert _values(_typed(body, as_of="2026-12-05"))[("revenue", YEAR[1])] == 510_000_000_000


def test_a_filing_an_old_raw_names_held_by_its_cover_facts_is_read():
    # A raw read before 14 Dec 2026 lists the 20-F as held although the answer has only a `dei` fact of it (TSM).
    _on_disk(_report(REVENUE))
    assert _values(_typed(accessions=[OLD, NEW]))[("revenue", YEAR[1])] == 500_000_000_000


def test_a_report_the_secs_answer_has_only_a_note_of_is_read_3473():
    # DAVI: the answer has the number of segments of the 20-F for 2025, and nothing else of it. With a balance sheet line
    # of the report the answer holds it. The note the answer has is not served twice, and stays as the SEC gives it.
    _on_disk(_report(REVENUE, _tag("ProfitLoss", "9,000"), _tag("NumberOfOperatingSegments", "3", unit="sh")))

    def with_note(concept: str, value: float, unit: str, start: str | None, form: str = "20-F") -> dict:
        body = fx.tm_facts()
        body["facts"]["ifrs-full"].setdefault(concept, {"units": {}})["units"].setdefault(unit, []).append(
            fx._fact(value, YEAR[1], NEW, FILED, form, "FY", 2025, start))
        return body

    body = with_note("ProfitLoss", 8e9, "JPY", YEAR[0])
    rows = _values(_typed(body))
    assert rows[("revenue", YEAR[1])] == 500_000_000_000 and rows[("net_income", YEAR[1])] == 80_000_000
    for form in ("20-F", "20-F/A", "40-F"):
        assert ("revenue", YEAR[1]) in _typed(with_note("NumberOfOperatingSegments", 3, "shares", YEAR[0], form)), form
    for line in ("Assets", "EquityAndLiabilities"):
        rows = _typed(with_note(line, 9e13, "JPY", None))
        assert ("revenue", YEAR[1]) not in rows, line
    # Once: a note that is the report's own balance is there one time.
    body = with_note("NumberOfOperatingSegments", 3, "shares", YEAR[0])
    companyfacts.own_xbrl.merge(body, CIK, companyfacts._with_statements(body))
    assert len(body["facts"]["ifrs-full"]["NumberOfOperatingSegments"]["units"]["shares"]) == 1


def test_a_report_that_arrives_after_the_typing_makes_the_company_untyped_once():
    _typed()
    assert companyfacts._untyped(CIK) is None
    _on_disk(_report(REVENUE))
    raw = companyfacts._untyped(CIK)
    assert raw is not None
    companyfacts.CompanyFacts._type_company(CIK, raw, [], _flat())
    assert companyfacts._untyped(CIK) is None


def test_a_report_in_a_hyperinflation_currency_is_read_2974():
    _on_disk(_report(REVENUE, currency="ARS"))
    body = fx.tm_facts()
    units = body["facts"]["ifrs-full"]["Revenue"]["units"]
    units["ARS"] = units.pop("JPY")             # the older years are in pesos too
    assert _values(_typed(body))[("revenue", YEAR[1])] == 500_000_000_000


def _with_debt() -> dict:
    body = fx.tm_facts()
    body["facts"]["ifrs-full"][DEBT] = {"units": {"JPY": [
        fx._fact(318_200_000, BEFORE[1], OLD, "2025-06-25", "20-F", "FY", 2025)]}}
    body["facts"]["ifrs-full"]["KeyManagementPersonnelCompensation"] = {"units": {"JPY": [
        fx._fact(92_235_000, BEFORE[1], OLD, "2025-06-25", "20-F", "FY", 2025)]}}
    return body


def test_a_report_that_repeats_a_served_money_figure_at_a_thousandth_is_left_out():
    # GRFS: 316,000 typed for 318.2 million. The same slip in a line no field reads changes nothing (NU), and a year
    # restated by a few percent is the company's own correction.
    _on_disk(_report(REVENUE, _tag(DEBT, "316", "bend", scale="3")))
    assert ("revenue", YEAR[1]) not in _typed(_with_debt())
    _on_disk(_report(REVENUE, _tag(DEBT, "296", "bend"),
                     _tag("KeyManagementPersonnelCompensation", "92,235", "bend", scale="0")))
    assert ("revenue", YEAR[1]) in _typed(_with_debt())


def test_a_financing_note_in_a_wrong_scale_costs_itself_not_the_report():
    # BrilliA (#3245): 1,681 tagged for 1,680,386 in the note that only proves a debt sum, beside right figures. The
    # SEC's note still proves the older total debt (1,000 + 680). The same slip in a debt line costs the report, and so
    # does one beside no figure the SEC holds too: the whole report may be in that scale.
    body, note = _with_debt(), "LiabilitiesArisingFromFinancingActivities"
    for tag, value in (("LongtermBorrowings", 1_000), ("NoncurrentPortionOfNoncurrentBondsIssued", 680), (note, 1_680)):
        body["facts"]["ifrs-full"][tag] = {"units": {"JPY": [
            fx._fact(value * 1e6, BEFORE[1], OLD, "2025-06-25", "20-F", "FY", 2025)]}}
    body["facts"]["ifrs-full"].pop(DEBT)
    slip, same = _tag(note, "1,681", "bend", scale="3"), _tag("Revenue", "48,000,000", "b")
    _on_disk(_report(REVENUE, slip, same))
    values = _values(_typed(body))
    assert values[("revenue", YEAR[1])] == 500_000_000_000 and values[("total_debt", BEFORE[1])] == 16_800_000
    # The note of the newest day goes with it: nothing says in which scale that one is.
    _on_disk(_report(REVENUE, slip, same, _tag(note, "1,700", "end", scale="3")))
    assert ("revenue", YEAR[1]) in _typed(body)
    # A figure that matches proves the scale only where it is not 0 and a field reads it.
    body["facts"]["ifrs-full"]["ShorttermBorrowings"] = {"units": {"JPY": [
        fx._fact(0, BEFORE[1], OLD, "2025-06-25", "20-F", "FY", 2025)]}}
    body["facts"]["ifrs-full"]["KeyManagementPersonnelCompensation"] = _with_debt()["facts"]["ifrs-full"][
        "KeyManagementPersonnelCompensation"]
    for more in ((), (same, _tag("LongtermBorrowings", "1,000", "bend", scale="3")),
                 (_tag("ShorttermBorrowings", "0", "bend"),),
                 (_tag("KeyManagementPersonnelCompensation", "92,235", "bend", scale="3"),)):
        _on_disk(_report(REVENUE, slip, *more))
        assert ("revenue", YEAR[1]) not in _typed(body)


def test_a_report_with_a_served_line_nobody_can_read_is_left_out():
    # Its total debt would be served without the unread part. The same line for a year the SEC holds costs nothing.
    debt = (_tag("NoncurrentPortionOfNoncurrentBorrowings", "1,000", "end"),
            _tag("ShorttermBorrowings", "500", "end", fmt="num-unit-decimal"))
    _on_disk(_report(REVENUE, *debt))
    assert ("revenue", YEAR[1]) not in _typed()
    _on_disk(_report(REVENUE, _tag("Revenue", "48,000,000", "b", fmt="num-unit-decimal")))
    assert ("revenue", YEAR[1]) in _typed()


def test_an_empty_cell_and_a_written_no_do_not_make_a_report_unreadable():
    # 16 of the 210 reports write an empty cell as xs:nil, two write "no borrowings" as a figure. "two" stays unread.
    empty = _tag("ShorttermBorrowings", "", "end", more='xs:nil="true"')
    none = _tag("LongtermBorrowings", "no", "end", fmt="numwordsen")
    _on_disk(_report(REVENUE, empty, none))
    rows = _typed()
    assert ("revenue", YEAR[1]) in rows and rows[("lt_debt_total", YEAR[1])]["value"] == 0
    assert ("short_term_borrowings", YEAR[1]) not in rows
    _on_disk(_report(REVENUE, _tag("LongtermBorrowings", "two", "end", fmt="numwordsen")))
    assert ("revenue", YEAR[1]) not in _typed()


def test_of_two_tags_of_one_figure_the_exact_one_is_served():
    _on_disk(_report(_tag("Revenue", "33.3", scale="9"), _tag("Revenue", "33,312,456", scale="3")))
    assert _values(_typed())[("revenue", YEAR[1])] == 333_124_560


def test_a_written_no_never_beats_the_figure_whatever_the_order():
    no = _tag("Revenue", "No", fmt="numwordsen")
    for tags in ((no, _tag("Revenue", "50,000,000")), (_tag("Revenue", "50,000,000"), no)):
        _on_disk(_report(*tags))
        assert _values(_typed())[("revenue", YEAR[1])] == 500_000_000_000


def test_two_tags_that_disagree_beyond_rounding_are_not_chosen_between():
    # A parent-only revenue tagged like the group's. For a year the SEC holds, only that figure is left out.
    _on_disk(_report(REVENUE, _tag("Revenue", "7,312,456")))
    assert ("revenue", YEAR[1]) not in _typed()
    _on_disk(_report(REVENUE, _tag("Revenue", "7,312,456", "b"), _tag("Revenue", "9,000,000", "b")))
    rows = _values(_typed())
    assert ("revenue", YEAR[1]) in rows and rows[("revenue", BEFORE[1])] == 480_000_000_000


def test_two_round_figures_disagree_by_the_rounding_the_filer_states():
    # Few digits say nothing here: 50 and 48 trillion are two figures when both are given to the million.
    to_million, to_trillion, exact = 'decimals="-6"', 'decimals="-12"', 'decimals="INF"'
    for tags in ((_tag("Revenue", "50,000,000", more=to_million), _tag("Revenue", "48,000,000", more=to_million)),
                 (_tag("Revenue", "48,000,000", more=to_million), _tag("Revenue", "50,000,000", more=to_million)),
                 (_tag("Revenue", "48,000,000", more=exact), _tag("Revenue", "50,000,000", more=exact))):
        _on_disk(_report(*tags))
        assert ("revenue", YEAR[1]) not in _typed()
    _on_disk(_report(_tag("Revenue", "49,600,000", more=to_million),
                     _tag("Revenue", "50", scale="12", more=to_trillion)))
    assert _values(_typed())[("revenue", YEAR[1])] == 496_000_000_000


def test_a_lost_sign_in_a_part_of_a_sum_costs_the_report_not_the_part_alone():
    # Without the minority owners' part the group's profit would be served as the shareholders'.
    minority, minus = "ProfitLossAttributableToNoncontrollingInterests", 'sign="-"'
    owners = "ProfitLossAttributableToOwnersOfParent"
    body = fx.tm_facts()
    body["facts"]["ifrs-full"][minority] = {"units": {"JPY": [
        fx._fact(1e9, BEFORE[1], OLD, "2025-06-25", "20-F", "FY", 2025, BEFORE[0])]}}
    parts = (REVENUE, _tag("ProfitLoss", "10,000"), _tag(minority, "1,200", more=minus),
             _tag(minority, "1,000", "b", more=minus))
    _on_disk(_report(*parts))
    assert ("revenue", YEAR[1]) not in _typed(body)
    _on_disk(_report(*parts, _tag(owners, "8,800")))                 # as Guardforce AI tells it
    assert _values(_typed(body))[("net_income", YEAR[1])] == 88_000_000
    body["facts"]["ifrs-full"][owners] = {"units": {"JPY": [         # the owners' own sign lost as well
        fx._fact(9e9, BEFORE[1], OLD, "2025-06-25", "20-F", "FY", 2025, BEFORE[0])]}}
    _on_disk(_report(*parts, _tag(owners, "8,800", more=minus), _tag(owners, "9,000", "b", more=minus)))
    assert ("revenue", YEAR[1]) not in _typed(body)


def _us_gaap(minority: str) -> dict:
    """A US GAAP filer's answer to March 2025, with the minority owners' part of the profit (``minority``)."""
    def fact(value):
        return {"units": {"USD": [fx._fact(value, BEFORE[1], OLD, "2025-06-25", "20-F", "FY", 2025, BEFORE[0])]}}
    return {"cik": int(CIK), "entityName": "X", "facts": {"us-gaap": {
        "Revenues": fact(48e9), "ProfitLoss": fact(9e9), minority: fact(1e9)}}}


def test_a_us_gaap_minority_part_lost_or_unread_costs_the_report():
    # Without it the group's 10,000 would be served as the shareholders' profit.
    minority = "NetIncomeLossAttributableToNoncontrollingInterest"
    part, minus = f"us-gaap:{minority}", 'sign="-"'
    year = _tag("us-gaap:Revenues", "50,000"), _tag("us-gaap:ProfitLoss", "10,000")
    lost = _tag(part, "1,200", more=minus), _tag(part, "1,000", "b", more=minus)
    unread = _tag(part, "1,200", fmt="num-unit-decimal")
    for broken in (lost, (unread,)):
        _on_disk(_report(*year, *broken, currency="USD"))
        assert ("revenue", YEAR[1]) not in _typed(_us_gaap(minority))
    _on_disk(_report(*year, *lost, _tag("us-gaap:NetIncomeLoss", "8,800"), currency="USD"))
    assert _values(_typed(_us_gaap(minority)))[("net_income", YEAR[1])] == 8_800_000_000


def test_a_company_whose_report_would_harm_older_figures_waits(monkeypatch):
    # Akanda: its net income of 2019 to 2023 would go (#2981). Bioceres waited for #2973 and is read again.
    _on_disk(_report(REVENUE))
    assert ("revenue", YEAR[1]) in _typed()
    for cik, waits in (("1888014", True), ("1769484", False)):
        monkeypatch.setitem(globals(), "CIK", cik)
        _on_disk(_report(REVENUE))
        rows = _typed()
        assert ("revenue", BEFORE[1]) in rows and (("revenue", YEAR[1]) not in rows) is waits


def test_a_figure_with_the_sign_lost_leaves_the_secs_own_and_the_new_year_open():
    _on_disk(_report(REVENUE, _tag("Revenue", "48,000,000", "b", more='sign="-"')))
    rows = _values(_typed())
    assert ("revenue", YEAR[1]) in rows and rows[("revenue", BEFORE[1])] == 480_000_000_000
    minus = 'sign="-"'
    _on_disk(_report(_tag("Revenue", "50,000,000", more=minus), _tag("Revenue", "48,000,000", "b", more=minus),
                     _tag("ProfitLoss", "9,000")))
    rows = _values(_typed())
    assert ("net_income", YEAR[1]) in rows and ("revenue", YEAR[1]) not in rows
    assert rows[("revenue", BEFORE[1])] == 480_000_000_000


def test_another_line_under_the_tag_of_a_flow_that_cannot_be_negative_is_not_read():
    # Alpha Compute's 20-F/A of August 2026: -86 and 1,014 thousand tagged as depreciation, which was 35 and 193.
    concept = "DepreciationAndAmortisationExpense"
    body = fx.tm_facts()
    revenue = body["facts"]["ifrs-full"]["Revenue"]["units"]["JPY"][0]
    body["facts"]["ifrs-full"][concept] = {"units": {"JPY": [{**revenue, "val": 35e9}]}}
    _on_disk(_report(REVENUE, _tag(concept, "1,014,000"), _tag(concept, "86,000", "b", more='sign="-"')))
    rows = _values(_typed(body))
    assert ("depreciation", YEAR[1]) not in rows and rows[("depreciation", BEFORE[1])] == 350_000_000
    assert rows[("revenue", YEAR[1])] == 500_000_000_000


def test_one_years_slip_of_a_sign_costs_that_year_only():
    body, equity = fx.tm_facts(), "EquityAttributableToOwnersOfParent"
    ends = {"2024-03-31": 3e12, BEFORE[1]: -2e12}                    # Polestar: the older year typed with a minus
    body["facts"]["ifrs-full"][equity] = {"units": {"JPY": [
        {"end": end, "val": val, "accn": OLD, "form": "20-F", "fp": "FY", "fy": 2025, "filed": "2025-06-25"}
        for end, val in ends.items()]}}
    minus = 'sign="-"'
    report = _report(REVENUE, _tag(equity, "5,000,000", "end", more=minus),
                     _tag(equity, "2,000,000", "bend", more=minus), _tag(equity, "3,000,000", "older", more=minus))
    _on_disk(report.replace("</ix:resources>", _context("older", None, "2024-03-31") + "</ix:resources>"))
    own = companyfacts.own_xbrl.merge(body, CIK, {OLD})
    held = {f["end"]: f["val"] for f in body["facts"]["ifrs-full"][equity]["units"]["JPY"] if f["accn"] == NEW}
    assert held == {YEAR[1]: -5e12, BEFORE[1]: -2e12} and own["signs"] == [f"{NEW} {equity} 2024-03-31"]


def test_only_a_20f_is_read():
    for form in ("10-K", "40-F"):
        _on_disk(_report(REVENUE), form=form)
        assert ("revenue", YEAR[1]) not in _typed(), form
    _on_disk(_report(REVENUE))
    assert ("revenue", YEAR[1]) in _typed()


def _instance(*facts: str) -> str:
    """The SEC's extracted XBRL file: plain XML, the contexts and units of ``_report`` under their real names."""
    head = _report().split("<ix:resources>")[1].split("</ix:resources>")[0]
    return ('<?xml version="1.0"?><xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:x="urn:x" '
            'xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xmlns:ifrs-full="https://xbrl.ifrs.org/taxonomy/2025-03-27/ifrs-full">' + head + "".join(facts)
            + "</xbrli:xbrl>")


def _fact(concept: str, text: str, ctx: str = "y", unit: str = "cur", more: str = "") -> str:
    return f'<ifrs-full:{concept} contextRef="{ctx}" unitRef="{unit}" decimals="-6" {more}>{text}</ifrs-full:{concept}>'


def test_a_40f_is_read_from_the_file_the_sec_extracts_from_its_exhibits(monkeypatch, http_mock):
    # #2975: RY, TD, BMO: the main document holds the cover only, the statements are in an exhibit under any name.
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    monkeypatch.setattr(companyfacts.fx_rates, "held_rates", _flat)
    fx.spine()
    fx.sec_routes(http_mock, {"789019": fx.msft_facts(), "46619": fx.hei_facts(), CIK: fx.tm_facts()})
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-05")
    _on_disk("<html><body>cover</body></html>", form="40-F")
    base.write_raw_json(filings._exhibit_path(CIK, NEW, "index.json"), {"directory": {"item": [
        {"name": "report.htm"}, {"name": "d1_htm.xml"}, {"name": "FilingSummary.xml"}]}})
    # A list from before 14 Dec 2026 names the filing for its cover facts alone: that does not count as held.
    meta = companyfacts.common.meta_path(companyfacts._raws(CIK)[-1])
    old = base.read_raw_json(meta)
    base.write_raw_json(meta, {**old, "accessions": [*old["accessions"], NEW]})
    # Refused, cut off, an error page: nothing is stored, the run goes on and the next one asks again.
    answers = [(200, b"<html><body>try later</body></html>", {}), (200, b"<xbrl><a>", {}), (400, b"", {})]
    good = _instance(
        _fact("Revenue", "50000000000000"), _fact("Revenue", "7", "part"),
        _fact("ProfitLossAttributableToOwnersOfParent", "-2000000000"),
        _fact("ProfitLossFromOperatingActivities", "", more='xsi:nil="true"'),
        _fact("BasicEarningsLossPerShare", "250.5", unit="per").replace('"-6"', '"1"')).encode()
    http_mock.add("d1_htm.xml", lambda _r: answers.pop() if answers else (200, good, {}))
    for day in ("2026-10-06", "2026-10-07", "2026-10-08"):
        check = fx.run(companyfacts.NAME, day)
        assert f"1 not served (asked again): {CIK}" in check["note"], check["note"]
    check = fx.run(companyfacts.NAME, "2026-10-09")
    assert "1 XBRL files of reports the SEC lacks fetched" in check["note"], check["note"]
    rows = {f: (v, form, accn) for f, v, form, accn in fx.q(
        "SELECT field, value, form, accn FROM fundamental_fact WHERE cik = ? AND period_end = DATE '2026-03-31'", CIK)}
    assert {f: v for f, (v, _, _) in rows.items()} == pytest.approx({
        "revenue": 500_000_000_000, "net_income": -20_000_000, "eps_basic": 2.505})
    assert {r[1:] for r in rows.values()} == {("40-F", NEW)}
    fx.run(companyfacts.NAME, "2026-10-12")
    assert len(http_mock.calls("d1_htm.xml")) == 4                      # served once: the stored file is the marker


COVER = "0001171843-26-003000"


@pytest.mark.parametrize("accn, form", [(NEW, "20-F"), ("0001171843-26-002783", "20-F/A")])
def test_a_20f_without_a_figure_is_read_from_the_file_the_sec_extracts(monkeypatch, http_mock, accn, form):
    # #3436: HMY and SSL file their statements in a second document; AUGO's 20-F has none, its newest 20-F/A has.
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    monkeypatch.setattr(companyfacts.fx_rates, "held_rates", _flat)
    fx.spine()
    fx.sec_routes(http_mock, {"789019": fx.msft_facts(), "46619": fx.hei_facts(), CIK: fx.tm_facts()})
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-05")
    _on_disk("<html><body>cover</body></html>")
    # Beside it: an older amendment with figures, a newer one without XBRL, one with a tagged cover page alone, and one
    # of another year.
    listed = [(NEW, "20-F", FILED, YEAR[1], form == "20-F"),
              ("0001171843-26-002147", "20-F/A", "2026-06-20", YEAR[1], 1),
              ("0001171843-26-002783", "20-F/A", "2026-07-20", YEAR[1], 1),
              ("0001171843-26-002999", "20-F/A", "2026-07-22", YEAR[1], 0),
              (COVER, "20-F/A", "2026-07-24", YEAR[1], 1),
              ("0001171843-26-003111", "20-F/A", "2026-08-20", BEFORE[1], 1)]
    body = fx.submissions(CIK, [(a, f, filed, end, "report.htm", "") for a, f, filed, end, _ in listed])
    body["filings"]["recent"]["isXBRL"] = [int(tagged) for *_, tagged in listed]
    base.write_raw_json(filings._subs_dir(CIK) / "2026-08-21.json.gz", body)
    for one, facts in ((accn, _fact("Revenue", "50000000000000")), (COVER, "")):
        folder = f"{one.replace('-', '')}/"
        http_mock.add(f"{folder}index.json", {"directory": {"item": [{"name": "report.htm"}, {"name": "r_htm.xml"}]}})
        http_mock.add(f"{folder}r_htm.xml", _instance(facts).encode())
    new_year = "SELECT value, form, accn FROM fundamental_fact WHERE cik = ? AND period_end = DATE '2026-03-31'"
    fx.run(companyfacts.NAME, "2026-10-06")                              # typed: no figure in the main document
    assert fx.q(new_year, CIK) == []
    read = 1 if form == "20-F" else 2                                    # the cover page alone first, then the next one
    for day in range(read):
        fx.run(companyfacts.NAME, f"2026-10-0{7 + day}")
    assert fx.q(new_year, CIK) == [(pytest.approx(500_000_000_000), form, accn)]
    fx.run(companyfacts.NAME, "2026-10-09")
    assert len(http_mock.calls("_htm.xml")) == len(http_mock.calls("index.json")) == read


def _sec_runs(monkeypatch, http_mock, **answers) -> None:
    """The dataset over the mock SEC: an answer for every company but the ones ``answers`` say otherwise of."""
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    monkeypatch.setattr(companyfacts.fx_rates, "held_rates", _flat)
    fx.spine()
    fx.sec_routes(http_mock, {"789019": fx.msft_facts(), "46619": fx.hei_facts(), CIK: fx.tm_facts(), **answers})


NEW_YEAR = "SELECT value, form, accn FROM fundamental_fact WHERE cik = ? AND period_end = DATE '2026-03-31'"


def test_a_40f_without_xbrl_takes_its_newest_amendment_that_has_it_3473(monkeypatch, http_mock):
    # CZZL's 40-F has no XBRL, its 40-F/A of 25 November 2026 has. Beside it: an older amendment, a newer one without
    # XBRL and one of another year.
    _sec_runs(monkeypatch, http_mock)
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-05")
    _on_disk("<html><body>cover</body></html>", form="40-F")
    base.write_raw_json(filings._exhibit_path(CIK, NEW, "index.json"), {"directory": {"item": [{"name": "report.htm"}]}})
    amended = "0001171843-26-002783"
    listed = [(NEW, "40-F", FILED, YEAR[1], 0), ("0001171843-26-002147", "40-F/A", "2026-06-20", YEAR[1], 1),
              (amended, "40-F/A", "2026-07-20", YEAR[1], 1), ("0001171843-26-002999", "40-F/A", "2026-07-22", YEAR[1], 0),
              ("0001171843-26-003111", "40-F/A", "2026-08-20", BEFORE[1], 1)]
    body = fx.submissions(CIK, [(a, f, filed, end, "report.htm", "") for a, f, filed, end, _ in listed])
    body["filings"]["recent"]["isXBRL"] = [tagged for *_, tagged in listed]
    base.write_raw_json(filings._subs_dir(CIK) / "2026-08-21.json.gz", body)
    http_mock.add("index.json", {"directory": {"item": [{"name": "r_htm.xml"}]}})
    http_mock.add(f"{amended.replace('-', '')}/r_htm.xml", _instance(_fact("Revenue", "50000000000000")).encode())
    for day in ("2026-10-06", "2026-10-07"):
        fx.run(companyfacts.NAME, day)
        assert fx.q(NEW_YEAR, CIK) == [(pytest.approx(500_000_000_000), "40-F/A", amended)]
    assert len(http_mock.calls("_htm.xml")) == len(http_mock.calls("index.json")) == 1


def test_a_company_the_sec_has_no_answer_of_is_typed_from_its_own_report_3473(monkeypatch, http_mock):
    # MAKO, NICM, SCZM and BMM: companyfacts answers 404, the 40-F for 2025 carries its figures.
    answers = []
    _sec_runs(monkeypatch, http_mock, **{CIK: lambda _r: (200, json.dumps(answers[0]).encode(), {}) if answers
                                         else (404, b"", {})})
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-05")
    assert fx.q("SELECT count(*) FROM fundamental_fact WHERE cik = ?", CIK) == [(0,)]
    _on_disk("<html><body>cover</body></html>", form="40-F")
    base.write_raw_json(filings._subs_dir(CIK) / "2026-06-20.json.gz", fx.submissions(
        CIK, [(NEW, "40-F", FILED, YEAR[1], "report.htm", "")], name="MAKO MINING"))
    base.write_raw_json(filings._exhibit_path(CIK, NEW, "index.json"), {"directory": {"item": [{"name": "d1_htm.xml"}]}})
    http_mock.add("d1_htm.xml", _instance(_fact("Revenue", "50000000000000")).encode())
    asked = len(http_mock.calls(f"CIK{int(CIK):010d}"))
    check = fx.run(companyfacts.NAME, "2026-10-07")
    assert f"read from the report itself: merged without any answer of the SEC 1 ({CIK})" in check["note"], check["note"]
    assert fx.q(NEW_YEAR, CIK) == [(pytest.approx(500_000_000_000), "40-F", NEW)]
    # The rows carry the day the report's file was read, not one the SEC answered on.
    assert fx.q("SELECT DISTINCT f.source_as_of, c.facts_as_of, c.entity_name FROM fundamental_fact f JOIN "
                "fundamental_company c USING (cik) WHERE cik = ?", CIK) == [
                    (date(2026, 10, 7), date(2026, 10, 7), "MAKO MINING")]
    check = fx.run(companyfacts.NAME, "2026-10-08")
    assert "typed now" not in check["note"] and len(http_mock.calls(f"CIK{int(CIK):010d}")) == asked
    fx.run(companyfacts.NAME, "2026-11-05")                              # a month after the 404: once, and 404 again
    assert len(http_mock.calls(f"CIK{int(CIK):010d}")) == asked + 1
    assert fx.q(NEW_YEAR, CIK) == [(pytest.approx(500_000_000_000), "40-F", NEW)]
    body = fx.tm_facts()
    for concept, value, start in (("Revenue", 51e12, YEAR[0]), ("Assets", 9e13, None)):
        body["facts"]["ifrs-full"].setdefault(concept, {"units": {"JPY": []}})["units"]["JPY"].append(
            fx._fact(value, YEAR[1], NEW, FILED, "40-F", "FY", 2025, start))
    answers.append(body)
    fx.run(companyfacts.NAME, "2026-12-07")
    assert fx.q(NEW_YEAR + " AND field = 'revenue'", CIK) == [(pytest.approx(510_000_000_000), "40-F", NEW)]
    assert fx.q("SELECT DISTINCT source_as_of FROM fundamental_fact WHERE cik = ?", CIK) == [(date(2026, 12, 7),)]


def test_a_company_without_an_answer_or_a_figure_gets_no_row_and_is_read_once_3473():
    # A 20-F without XBRL beside no answer. It is looked at again when the code that types changes.
    base.write_raw_json(companyfacts.cik_dir(CIK) / "2026-10-05.absent.json",
                        {"cik": CIK, "as_of": "2026-10-05", "fetched_at": 1.0, "run_id": "r"})
    _on_disk("<html><body>no figure</body></html>")
    folder = companyfacts.common.parquet_dir(companyfacts.NAME) / f"cik={CIK}"
    mark = companyfacts._untyped(CIK)
    assert mark is not None
    companyfacts.CompanyFacts._type_company(CIK, mark, [], _flat())
    assert companyfacts._untyped(CIK) is None and not list(folder.glob("*.parquet"))
    assert companyfacts.own_xbrl.read_sidecar(folder)["skipped"] == {NEW: "no tagged figure"}
    (folder / "extract_version").write_text("1", encoding="utf-8")
    assert companyfacts._untyped(CIK) == mark


def test_a_whole_40f_file_that_is_no_valid_xml_is_named_once_3375(monkeypatch, http_mock):
    # A cut-off file is asked for again (the test above); this one would come the same again.
    _sec_runs(monkeypatch, http_mock)
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-05")
    _on_disk("<html><body>cover</body></html>", form="40-F")
    base.write_raw_json(filings._exhibit_path(CIK, NEW, "index.json"), {"directory": {"item": [{"name": "d1_htm.xml"}]}})
    http_mock.add("d1_htm.xml", _instance(_fact("Revenue", "50000000000000"), "<x:Note>a < b</x:Note>").encode())
    for day in ("2026-10-06", "2026-10-07"):
        fx.run(companyfacts.NAME, day)
        assert [i["key"] for i in ops.open_issues_of_kind(companyfacts.NAME, "xbrl_invalid")] == [f"{CIK}:{NEW}:d1_htm.xml"]
    assert len(http_mock.calls("d1_htm.xml")) == 1 and fx.q(NEW_YEAR, CIK) == []


def test_no_file_is_asked_for_a_40f_the_sec_holds():
    _on_disk("<html><body>cover</body></html>", form="40-F")
    listing = {"directory": {"item": [{"name": "d1_htm.xml"}]}}
    base.write_raw_json(filings._exhibit_path(CIK, NEW, "index.json"), listing)
    asked = []

    class Ctx:                                                           # any request would need more than this
        run_id = "r"

        def __getattr__(self, name):
            asked.append(name)
            raise RuntimeError(name)
    assert companyfacts.own_xbrl.read_instances(Ctx(), CIK, lambda: {NEW}, date(2026, 10, 6)) == 0 and not asked
    with pytest.raises(Exception):
        companyfacts.own_xbrl.read_instances(Ctx(), CIK, set, date(2026, 10, 6))
    assert asked


def test_the_reader_takes_nested_scaled_signed_and_per_share_facts_and_no_part():
    _on_disk(_report(
        _tag("Revenue", _tag("RevenueFromContractsWithCustomers", "50,000,000")),        # one figure, two tags
        _tag("Revenue", "50.0", scale="12"),                                             # the same, rounded
        _tag("Revenue", "7", "part"),                                                    # a part, by a typed member
        _tag("ProfitLossAttributableToOwnersOfParent", "2,000", more='sign="-"'),
        _tag("ProfitLossFromOperatingActivities", "9", more='xsi:nil="true"'),
        _tag("BasicEarningsLossPerShare", "250.5", unit="per", scale="0")))
    rows = _typed()
    new = {field: r["value"] for (field, end), r in rows.items() if end == YEAR[1]}
    assert round(new["revenue"]) == 500_000_000_000
    assert round(new["net_income"]) == -20_000_000
    assert round(new["eps_basic"], 4) == 2.505
    assert "ebit" not in new


def test_an_unreadable_report_leaves_the_secs_own_years_typed():
    _on_disk(_report(REVENUE))
    assert ("revenue", YEAR[1]) in _typed()
    filings._doc_path(CIK, NEW).write_bytes(b"not gzip")
    assert set(_typed()) == {("revenue", BEFORE[1])}


def test_the_sec_is_asked_again_after_thirty_days(monkeypatch, http_mock):
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    monkeypatch.setattr(companyfacts.fx_rates, "held_rates", _flat)
    fx.spine()
    fx.sec_routes(http_mock, {"789019": fx.msft_facts(), "46619": fx.hei_facts(), CIK: fx.tm_facts()})
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-05")
    _on_disk(_report(REVENUE))
    check = fx.run(companyfacts.NAME, "2026-10-06")
    assert "read from the report itself: merged 1 (1094517)" in check["note"], check["note"]
    assert fx.q("SELECT accn FROM fundamental_fact WHERE cik = ? AND period_end = DATE '2026-03-31'", CIK) == [(NEW,)]
    before = len(http_mock.calls(f"CIK{int(CIK):010d}"))
    fx.run(companyfacts.NAME, "2026-11-03")
    assert len(http_mock.calls(f"CIK{int(CIK):010d}")) == before          # 29 days after the last answer
    check = fx.run(companyfacts.NAME, "2026-11-04")
    assert len(http_mock.calls(f"CIK{int(CIK):010d}")) == before + 1
    assert "1 asked again for a report the SEC lacks" in check["note"], check["note"]
