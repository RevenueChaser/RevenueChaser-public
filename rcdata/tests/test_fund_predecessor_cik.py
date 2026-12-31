"""A company that got a new SEC CIK keeps its older statements (#749).

A reorganisation or a redomicile gives the new registrant a new CIK, and the SEC serves everything filed before the
change only under the old one: Exxon Mobil's successor file carries no annual year at all, the predecessor's
(CIK 34088) carries twenty (measured 12 Nov 2026, #749). The predecessor is fetched as a company of its own and its
older periods are served under the company's own CIK, with a guard per field and period type so the company's own
numbers are never replaced.

The pairs come from the seed file ``rcdata/build/successor_ciks.csv`` -- edgartools'
``edgar/reference/data/successor_registrants.csv`` at upstream ``479d350``, MIT -- read by ``build/cik_history.py``.
"""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata.build import cik_history
from revenuechaser.rcdata.build.fundamentals import common, companyfacts, facts, tables

from . import fund_fixture as fx

XOM_OLD, XOM_NEW = "34088", "2115436"
XOM = {"ticker": "XOM", "cik": XOM_NEW, "name": "EXXON MOBIL CORP", "exchange": "NYSE", "tier": "A",
       "gvkey": "004503", "gsector": "10", "ggroup": "1010", "gind": "101020", "gsubind": "10102010",
       "sector": "Energy", "industry": "Energy"}


# ── The pairs ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_seed_holds_the_hand_reviewed_pairs_as_predecessor_to_successor():
    pairs = cik_history.seed()
    assert pairs[XOM_OLD] == XOM_NEW
    assert pairs["96021"] == "2134688"            # Sysco Corp -> Sysco Holdings Corp, 16 Dec 2026
    assert len(pairs) == 25 and all(p.isdigit() and s.isdigit() for p, s in pairs.items())
    days = cik_history.moved_on()                 # #3099: a pair without its day loses the reports before the takeover
    assert days.keys() == pairs.keys() and days["96021"] == date(2026, 12, 16)


def test_a_pair_marked_no_is_never_joined_and_moves_the_state(tmp_path, monkeypatch):
    """#2950: SUPN went to the company that bought Supernus, whose figures are its own."""
    assert ("1356576", "1625297") in cik_history.denied() and "1356576" not in cik_history.seed()
    seed = tmp_path / "successor_ciks.csv"
    monkeypatch.setattr(cik_history, "SEED_FILE", seed)
    states = []
    try:
        for row in ("2,1,,", "2,1,no,", "2,1,,2026-12-16"):
            seed.write_text(f"successor_cik,predecessor_cik,join,effective_date\n{row}\n", encoding="utf-8")
            cik_history.seed.cache_clear(), cik_history.denied.cache_clear()
            states.append((cik_history.seed(), cik_history.denied(), cik_history.seed_state()))
    finally:
        cik_history.seed.cache_clear(), cik_history.denied.cache_clear()
    assert [s[:2] for s in states] == [({"1": "2"}, frozenset()), ({}, frozenset({("1", "2")})),
                                       ({"1": "2"}, frozenset())]
    assert len({s[2] for s in states}) == 3, "a pair, a refused pair and a pair's day each restate the tables"


def test_a_company_that_moved_twice_lists_every_cik_upstream_of_it():
    chain = {"1": "2", "2": "3"}
    assert cik_history.successor("1", chain) == "3"
    assert cik_history.predecessors(["3"], chain) == {"3": ["1", "2"]}
    assert cik_history.former_ciks(["3"], chain) == {"1": "3", "2": "3"}


def test_a_loop_in_the_pairs_is_cut_instead_of_followed_for_ever():
    assert cik_history.successor("1", {"1": "2", "2": "1"}) == "2"


def test_a_predecessor_with_two_successors_is_left_out(tmp_path, monkeypatch):
    """An ambiguous pair would move a company's history to the wrong company, so neither reading is taken."""
    seed = tmp_path / "successor_ciks.csv"
    seed.write_text("successor_cik,predecessor_cik\n2,1\n3,1\n5,4\n", encoding="utf-8")
    monkeypatch.setattr(cik_history, "SEED_FILE", seed)
    cik_history.seed.cache_clear()
    try:
        assert cik_history.seed() == {"4": "5"}
    finally:
        cik_history.seed.cache_clear()


def test_the_universes_companies_carry_their_predecessors():
    fx.spine(rows=[XOM, *fx.COMPANIES])
    assert common.predecessor_ciks() == {XOM_NEW: [XOM_OLD]}


# ── The fetch and the served rows ─────────────────────────────────────────────────────────────────────────────

S1, P1, P2 = "0002115436-26-000001", "0000034088-25-000001", "0000034088-24-000001"


def _annual(concept, pairs, cik, name):
    """A companyfacts body: ``pairs`` of (value, period end, accession, filed, fiscal year)."""
    units = [fx._fact(v, end, accn, filed, "10-K", "FY", fy, f"{fy}-01-01") for v, end, accn, filed, fy in pairs]
    return {"cik": int(cik), "entityName": name, "facts": {"us-gaap": {concept: {"units": {"USD": units}}}}}


def _facts_bodies() -> dict[str, dict]:
    """The successor files one year; the predecessor files two older ones, the same year again (a restatement the
    guard must not take), and a field the successor never reported."""
    successor = _annual("Revenues", [(400.0, "2025-12-31", S1, "2026-02-10", 2025)], XOM_NEW, "EXXON MOBIL CORP")
    old = _annual("Revenues", [(300.0, "2024-12-31", P2, "2025-02-12", 2024),
                               (200.0, "2023-12-31", P2, "2025-02-12", 2023),
                               (999.0, "2025-12-31", P1, "2026-01-05", 2025)], XOM_OLD, "EXXON MOBIL CORP")
    old["facts"]["us-gaap"]["NetIncomeLoss"] = {"units": {"USD": [
        fx._fact(50.0, "2024-12-31", P2, "2025-02-12", "10-K", "FY", 2024, "2024-01-01")]}}
    return {XOM_NEW: successor, XOM_OLD: old}


@pytest.fixture
def sec(monkeypatch, http_mock):
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    fx.spine(rows=[XOM])
    fx.sec_routes(http_mock, _facts_bodies())
    return http_mock


def _annual_revenue(cik: str = XOM_NEW) -> list[tuple]:
    return fx.q("SELECT period_end, value, accn FROM fundamental_fact WHERE cik = ? AND field = 'revenue' "
                "AND period_type = 'annual' ORDER BY period_end", cik)


def test_the_predecessors_file_is_read_as_well(sec):
    assert fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")["result"] == "changed"
    asked = sorted(str(c.url).rsplit("/", 1)[1] for c in sec.calls("companyfacts"))
    assert asked == ["CIK0000034088.json", "CIK0002115436.json"]


def test_the_older_years_are_served_under_the_companys_own_cik(sec):
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")
    assert _annual_revenue() == [(date(2023, 12, 31), 200.0, P2), (date(2024, 12, 31), 300.0, P2),
                                 (date(2025, 12, 31), 400.0, S1)]


def test_a_field_the_company_never_filed_itself_comes_whole_from_the_predecessor(sec):
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")
    assert fx.q("SELECT period_end, value FROM fundamental_fact WHERE cik = ? AND field = 'net_income' "
                "AND period_type = 'annual'", XOM_NEW) == [(date(2024, 12, 31), 50.0)]


def test_the_predecessors_rows_stay_under_its_own_cik_too(sec):
    """Nothing is moved: the old CIK's own rows are untouched, so the copy can be dropped by building again."""
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")
    assert [r[0] for r in _annual_revenue(XOM_OLD)] == [date(2023, 12, 31), date(2024, 12, 31), date(2025, 12, 31)]


def test_a_second_build_does_not_double_the_copied_rows(sec):
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-29")
    assert len(_annual_revenue()) == 3


def test_a_pair_added_later_brings_the_years_back_with_no_file_changed(sec, monkeypatch):
    """#2950 (SYY): the ticker moved to a new CIK that the list did not know, so the company was served without
    its years. The pair alone has to bring them back: the predecessor's file is on disk and does not change again."""
    pairs: dict[str, str] = {}
    monkeypatch.setattr(cik_history, "seed", lambda: pairs)
    fx.spine(rows=[{**XOM, "cik": XOM_OLD}])
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")
    assert len(_annual_revenue(XOM_OLD)) == 3
    fx.spine(rows=[XOM])
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")
    assert _annual_revenue() == [(date(2025, 12, 31), 400.0, S1)]

    pairs[XOM_OLD] = XOM_NEW
    check = fx.run(tables.NAME, "2026-10-28")
    assert "built on the live file: 0 Parquet file(s) changed" in (check.get("note") or ""), check
    assert _annual_revenue() == [(date(2023, 12, 31), 200.0, P2), (date(2024, 12, 31), 300.0, P2),
                                 (date(2025, 12, 31), 400.0, S1)]


# ── The guard, on its own ─────────────────────────────────────────────────────────────────────────────────────

def _con(served: list[dict], staged: list[dict], us_gaap: dict[str, bool] | None = None) -> duckdb.DuckDBPyConnection:
    """A connection holding a served ``fundamental_fact`` and the companyfacts staging, both typed. ``us_gaap``: by CIK,
    whether the company's statements are read from us-gaap."""
    from revenuechaser.rcdata.build import base
    blank = {c: None for c, _ in facts.FACT}
    con = duckdb.connect()
    tables.load(con, "fundamental_fact", [{**blank, **r} for r in served])
    base.rows_table(con, companyfacts.STAGING["facts"], facts.FACT, [{**blank, **r} for r in staged])
    company = {c: None for c, _ in facts.COMPANY}
    base.rows_table(con, companyfacts.STAGING["company"], facts.COMPANY,
                    [{**company, "cik": c, "us_gaap": read} for c, read in (us_gaap or {}).items()])
    return con


def _row(cik, field, end, value, period_type="annual"):
    """One served or staged fact. A non-preliminary row carries an accession and a filed date, which the served
    table's CHECK constraint requires; the copy keeps the predecessor's own."""
    return {"cik": cik, "field": field, "period_type": period_type, "period_end": end, "value": value,
            "accn": f"{int(cik):010d}-{end.year % 100}-000001", "filed": date(end.year + 1, 2, 10),
            "derived": False, "preliminary": False, "source": facts.SOURCE}


def test_the_guard_takes_only_periods_before_the_companys_own_earliest(monkeypatch):
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {XOM_NEW: [XOM_OLD]})
    con = _con(served=[_row(XOM_NEW, "revenue", date(2025, 12, 31), 400.0)],
               staged=[_row(XOM_OLD, "revenue", date(2025, 12, 31), 999.0),
                       _row(XOM_OLD, "revenue", date(2024, 12, 31), 300.0)])
    try:
        assert tables._predecessor_facts(con) == 1
        assert con.execute("SELECT period_end, value FROM fundamental_fact WHERE cik = ? ORDER BY period_end",
                           [XOM_NEW]).fetchall() == [(date(2024, 12, 31), 300.0), (date(2025, 12, 31), 400.0)]
    finally:
        con.close()


def test_a_quarter_never_fills_an_annual_gap(monkeypatch):
    """The guard is per field *and* period type: a predecessor quarter is judged against the company's quarters."""
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {XOM_NEW: [XOM_OLD]})
    con = _con(served=[_row(XOM_NEW, "revenue", date(2025, 3, 31), 90.0, "quarterly")],
               staged=[_row(XOM_OLD, "revenue", date(2024, 12, 31), 300.0),
                       _row(XOM_OLD, "revenue", date(2024, 12, 31), 80.0, "quarterly")])
    try:
        assert tables._predecessor_facts(con) == 2
        assert con.execute("SELECT period_type, count(*) FROM fundamental_fact WHERE cik = ? GROUP BY 1 ORDER BY 1",
                           [XOM_NEW]).fetchall() == [("annual", 1), ("quarterly", 2)]
    finally:
        con.close()


def test_a_hole_between_the_successors_own_quarters_is_filled(monkeypatch):
    """#2950 (Expro): the successor's first 10-Q repeats the quarter of a year ago, which put that quarter before the
    two the predecessor had filed since. Only what was filed before the successor filed anything comes over."""
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {XOM_NEW: [XOM_OLD]})
    q = "quarterly"
    own = [{**_row(XOM_NEW, "revenue", d, v, q), "filed": date(2026, 8, 5)}
           for d, v in ((date(2025, 6, 30), 1.0), (date(2026, 6, 30), 5.0))]
    old = [{**_row(XOM_OLD, "revenue", d, v, q), "filed": f} for d, v, f in (
        (date(2025, 6, 28), 9.0, date(2025, 8, 5)),               # the successor's own quarter, two days off
        (date(2025, 12, 31), 3.0, date(2026, 2, 20)), (date(2026, 3, 31), 4.0, date(2026, 5, 5)),
        (date(2026, 9, 30), 7.0, date(2026, 11, 5)))]             # a subsidiary that goes on reporting
    con = _con(served=own, staged=own + old)
    try:
        assert tables._predecessor_facts(con) == 2
        assert [r[0] for r in con.execute("SELECT value FROM fundamental_fact WHERE cik = ? ORDER BY period_end",
                                          [XOM_NEW]).fetchall()] == [1.0, 3.0, 4.0, 5.0]
    finally:
        con.close()


def test_a_cost_the_rule_took_off_is_no_hole_to_fill(monkeypatch):
    """#3186 (Summit Midstream, 2024): the successor's cost line is one part of the cost, so its margin is not served; the
    predecessor's report of the same quarter must not bring it back. A quarter the successor has nothing of is filled."""
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {XOM_NEW: [XOM_OLD]})
    march, june, q = date(2024, 3, 31), date(2024, 6, 30), "quarterly"
    own = [{**_row(XOM_NEW, "revenue", d, 101.0, q), "filed": date(2025, 8, 11)} for d in (date(2023, 9, 30), june)]
    old = [{**_row(XOM_OLD, f, d, v, q), "filed": date(2024, 8, 9)} for d in (march, june)
           for f, v in (("revenue", 119.0), ("cost_of_revenue", 30.0), ("gross_profit", 89.0), ("net_income", 5.0))]
    next(r for r in old if r["period_end"] == june and r["field"] == "gross_profit")["derived"] = True
    con = _con(served=own, staged=own + old)
    try:
        tables._predecessor_facts(con)
        got = con.execute("SELECT period_end, field FROM fundamental_fact WHERE cik = ? AND field <> 'revenue' "
                          "ORDER BY ALL", [XOM_NEW]).fetchall()
        assert got == [(march, "cost_of_revenue"), (march, "gross_profit"), (march, "net_income"), (june, "net_income")]
    finally:
        con.close()


def test_a_cost_that_makes_the_successors_own_gross_profit_fills_a_hole(monkeypatch):
    """#3388 (Bunge, 2022): the successor's first 10-K gives the revenue and the gross profit of each quarter, the cost
    stands in the predecessor's reports alone. A cost that does not make that gross profit still stays out."""
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {XOM_NEW: [XOM_OLD]})
    march, june, q = date(2022, 3, 31), date(2022, 6, 30), "quarterly"
    own = [{**_row(XOM_NEW, f, d, v, q), "filed": date(2024, 2, 22)} for f, d, v in (
        ("revenue", march, 15_880.0), ("gross_profit", march, 1_204.0),
        ("revenue", june, 17_933.0), ("gross_profit", june, 772.0))]
    old = [{**_row(XOM_OLD, "cost_of_revenue", d, v, q), "filed": date(2023, 8, 2)}
           for d, v in ((march, 14_676.0), (june, 9_000.0))]
    con = _con(served=own, staged=own + old)
    try:
        tables._predecessor_facts(con)
        assert con.execute("SELECT period_end, value FROM fundamental_fact WHERE cik = ? AND field = 'cost_of_revenue'",
                           [XOM_NEW]).fetchall() == [(march, 14_676.0)]
    finally:
        con.close()


def test_a_gross_profit_the_predecessor_reported_itself_still_fills_a_hole(monkeypatch):
    """#3186: only a gross profit worked out from the cost is refused; a reported one says nothing of the cost line."""
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {XOM_NEW: [XOM_OLD]})
    june, q = date(2024, 6, 30), "quarterly"
    own = [{**_row(XOM_NEW, "revenue", d, 101.0, q), "filed": date(2025, 8, 11)} for d in (date(2023, 9, 30), june)]
    con = _con(served=own, staged=own + [{**_row(XOM_OLD, "gross_profit", june, 40.0, q), "filed": date(2024, 8, 9)}])
    try:
        assert tables._predecessor_facts(con) == 1
    finally:
        con.close()


def test_a_year_of_the_standard_the_predecessor_left_is_no_second_row_of_a_served_year_3141(monkeypatch):
    """The successor tells 2023 under its own standard; the predecessor's 2023 under the one it left stays out, its
    quarters and the lines the successor does not name too, and so does a year that ended a day or two before it (52/53
    weeks). A year before every one the successor serves comes over with its mark."""
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {XOM_NEW: [XOM_OLD]})
    old, quarter = "annual_old_standard", "quarterly_old_standard"
    con = _con(served=[_row(XOM_NEW, "revenue", date(y, 12, 31), 400.0) for y in (2023, 2025)],
               staged=[*(_row(XOM_OLD, "revenue", date(y, 12, 31), 300.0, old) for y in (2022, 2023, 2024)),
                       _row(XOM_OLD, "net_income", date(2023, 12, 29), 30.0, old),
                       _row(XOM_OLD, "rd_expense", date(2023, 12, 31), 3.0, old),
                       _row(XOM_OLD, "revenue", date(2023, 12, 31), 80.0, quarter)])
    try:
        assert tables._predecessor_facts(con) == 1
        assert con.execute("SELECT period_type, period_end FROM fundamental_fact WHERE cik = ? AND period_type <> 'annual'",
                           [XOM_NEW]).fetchall() == [(old, date(2022, 12, 31))]
    finally:
        con.close()


@pytest.mark.parametrize("read, kinds", [
    ({XOM_OLD: True, XOM_NEW: False}, ["annual_old_standard", "quarterly_old_standard"]),
    ({XOM_OLD: True, XOM_NEW: True}, ["annual", "annual", "quarterly", "quarterly"])])
def test_a_standard_that_changed_with_the_cik_marks_the_predecessors_periods_3141(monkeypatch, read, kinds):
    """US GAAP under the old CIK, IFRS under the new one: 2022 is marked, and 2023, which the new one tells, stays out."""
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {XOM_NEW: [XOM_OLD]})
    own = [_row(XOM_NEW, "total_assets", date(2023, 12, 31), 400.0)]
    con = _con(served=own, us_gaap=read, staged=own + [
        _row(XOM_OLD, "revenue", date(y, 12, 31), 300.0, kind) for y in (2022, 2023) for kind in ("annual", "quarterly")])
    try:
        tables._predecessor_facts(con)
        assert [k for k, in con.execute("SELECT period_type FROM fundamental_fact WHERE cik = ? AND field = 'revenue' "
                                        "ORDER BY 1", [XOM_NEW]).fetchall()] == kinds
    finally:
        con.close()


def test_a_new_cik_without_a_statement_of_its_own_has_changed_no_standard_3141(monkeypatch):
    """A new holding company's first answer has no us-gaap fact yet, so it reads as none: its history keeps its kind."""
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {XOM_NEW: [XOM_OLD]})
    con = _con(served=[], staged=[_row(XOM_OLD, "revenue", date(2025, 12, 31), 300.0)],
               us_gaap={XOM_OLD: True, XOM_NEW: False})
    try:
        assert tables._predecessor_facts(con) == 1
        assert con.execute("SELECT period_type FROM fundamental_fact").fetchall() == [("annual",)]
    finally:
        con.close()


def test_a_company_with_no_pair_is_left_exactly_as_it_was(monkeypatch):
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {})
    con = _con(served=[_row("789019", "revenue", date(2025, 6, 30), 281_000.0)], staged=[])
    try:
        assert tables._predecessor_facts(con) == 0
        assert con.execute("SELECT count(*) FROM fundamental_fact").fetchone()[0] == 1
    finally:
        con.close()


# ── The filing list (#749) ────────────────────────────────────────────────────────────────────────────────────

def _items(rows: list[tuple[str, str, date]]) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    blank = {c: None for c, _ in tables.SCHEMAS["filing_item"]}
    tables.load(con, "filing_item", [{**blank, "cik": c, "accession": a, "form": "10-K", "filing_date": d,
                                      "kind": "item", "source": "sec/filings"} for c, a, d in rows])
    return con


def test_the_predecessors_filings_are_the_companys_own_up_to_the_day_it_took_over(monkeypatch):
    """#3099. A new holding company files for months before it takes over: SYY's first filing under the new number is of
    2 July, the takeover of 16 December, and the old number's reports of August and November were on nobody's list."""
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {XOM_NEW: [XOM_OLD]})
    took_over = date(2026, 7, 1)

    def listed(days: dict) -> list[str]:
        monkeypatch.setattr(common, "moved_on", lambda *a, **k: days)
        con = _items([(XOM_NEW, "own-first", date(2026, 3, 2)), (XOM_NEW, "both", date(2026, 6, 1)),
                      (XOM_OLD, "both", date(2026, 6, 1)), (XOM_OLD, "older", date(2026, 2, 18)),
                      (XOM_OLD, "between", date(2026, 5, 1)), (XOM_OLD, "that-day", took_over),
                      (XOM_OLD, "subsidiary", date(2026, 8, 1))])
        try:
            tables._predecessor_filings(con)
            assert con.execute("SELECT count(*) FROM filing_item WHERE cik = ?", [XOM_OLD]).fetchone()[0] == 5
            return [a for a, in con.execute("SELECT accession FROM filing_item WHERE cik = ? ORDER BY filing_date",
                                            [XOM_NEW]).fetchall()]
        finally:
            con.close()

    assert listed({XOM_OLD: took_over}) == ["older", "own-first", "between", "both", "that-day"]
    assert listed({}) == ["older", "own-first", "both"], "no day known: only what is older than its own first filing"


def test_a_filing_after_the_takeover_or_of_two_old_numbers_is_not_listed_twice_over(monkeypatch):
    """#3135. The new company's first own filing comes after the takeover; two old numbers hold one filing (two items)."""
    other_old = "99999"
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {XOM_NEW: [XOM_OLD, other_old]})
    monkeypatch.setattr(common, "moved_on", lambda *a, **k: {XOM_OLD: date(2026, 7, 1), other_old: date(2026, 7, 1)})
    con = _items([(XOM_NEW, "own-first", date(2026, 9, 1)), (XOM_OLD, "subsidiary", date(2026, 8, 1)),
                  *((old, "shared", date(2026, 5, 1)) for old in (XOM_OLD, other_old) for _item in range(2))])
    try:
        tables._predecessor_filings(con)
        assert con.execute("SELECT accession, count(*) FROM filing_item WHERE cik = ? GROUP BY 1 ORDER BY 1",
                           [XOM_NEW]).fetchall() == [("own-first", 1), ("shared", 2)]
    finally:
        con.close()


def test_the_predecessors_report_days_are_the_companys_own_too():
    """#2950: ``earnings_event`` read the staging, which holds each filing under the CIK that filed it."""
    from revenuechaser.rcdata.build.fundamentals import filings
    con = _items([(XOM_NEW, P1, date(2026, 2, 18))])
    con.execute("UPDATE filing_item SET form = '8-K', item = '2.02', source_as_of = '2026-02-19'")
    tables._ensure_staging(con)
    tables.create(con, "fundamental_company")
    try:
        tables._earnings(con)
        assert con.execute("SELECT cik, report_date, source FROM earnings_event").fetchall() == [
            (XOM_NEW, date(2026, 2, 18), filings.NAME)]
    finally:
        con.close()


def test_a_fiscal_calendar_answer_stored_under_the_old_cik_is_the_new_ones(monkeypatch):
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {XOM_NEW: [XOM_OLD]})
    con = duckdb.connect()
    tables._ensure_staging(con)
    staged = [n for n in tables.STAGED if "fiscal" in n]
    assert len(staged) == 1
    for cik, ticker in ((XOM_OLD, "XOM"), ("1356576", "SUPN")):
        con.execute(f"INSERT INTO {staged[0]} (cik, ticker, source_as_of, fetched_at) VALUES (?, ?, '2026-06-01', 1)",
                    [cik, ticker])
    try:
        tables._fiscal_calendar(con)
        assert con.execute("SELECT ticker, cik FROM fiscal_calendar ORDER BY ticker").fetchall() == [
            ("SUPN", "1356576"), ("XOM", XOM_NEW)]
    finally:
        con.close()
