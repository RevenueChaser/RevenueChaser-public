"""``wrds/bonds`` into ``bond`` and ``bond_day`` (#3456): the yearly pull that goes on where it stopped, the three rules that
give a bond its company, and what a day's row holds. A fake worker answers (never WRDS); the bonds are made up."""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.rcdata import ops, read, serving_versions
from revenuechaser.rcdata.build import DATASETS, base, dirty
from revenuechaser.rcdata.build.fundamentals import tables, wrds_bonds as wb
from revenuechaser.rcdata.build.spine import wrds as spine_wrds
from revenuechaser.rcdata.needs import catalog

from . import fund_fixture as fx

MSFT_BOND, HEI_BOND, HEI_NEW, ORCL_BOND = "594918AA1", "90001AAA1", "90001AAC7", "68389XZZ9"
PULL = {"mode": "backfill", "from": "2025-01-01", "to": "2026-10-27"}
DAYS = "trade_date, cusip, ticker, price_close, yield_close"


@pytest.fixture
def fake(monkeypatch):
    fx.spine(fx.BOND_SPINE)
    conn = fx.FakeFundWrds()
    monkeypatch.setattr(spine_wrds, "_factory", lambda: conn)
    spine_wrds.reset()
    yield conn
    spine_wrds.reset()


def _asked(fake, since: int = 0) -> list[str]:
    """``table`` or ``table year`` of each query, in order."""
    out = []
    for q in fake.queries[since:]:
        table = q.split(" FROM ")[1].split()[0].split(".")[1]
        out.append(table + (f" {q.split('DATE ')[1][1:5]}" if "trans_dt >=" in q else ""))
    return out


def _days() -> list[tuple]:
    return fx.q(f"SELECT {DAYS} FROM bond_day ORDER BY trade_date, cusip")


# ── The pull ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_first_pull_asks_the_small_tables_and_then_each_year_newest_first(fake):
    check = fx.run(wb.NAME, **PULL)
    assert check["result"] == "changed", check["note"]
    assert _asked(fake) == ["camasterfile", "bondcrsp_link", "stocknames_v2",
                            "trade_summary 2026", "trade_summary_btds144a 2026",
                            "trade_summary 2025", "trade_summary_btds144a 2025"]
    assert not any(c in q for q in fake.queries for c in ("bond_sym_id", "issuer,", "permco"))
    assert all("sub_prd_type = 'CORP'" in q for q in fake.queries if "trans_dt >=" in q)
    assert wb.snapshots() == ["2026-10-27"] and check["rows"] == 6


def test_a_whole_pull_starts_with_the_first_year_of_each_table():
    asked = wb.DATASET._years(date(2026, 12, 31))
    assert asked[0] == ("trade_summary", 2026) and asked[-1] == ("trade_summary", 2012)
    assert len(asked) == 15 + 13 and ("trade_summary_btds144a", 2013) not in asked


def test_a_settled_year_is_never_asked_again_and_the_open_one_is(fake):
    fx.run(wb.NAME, **PULL)
    before = len(fake.queries)
    fx.run(wb.NAME, **{**PULL, "to": "2026-10-28"})
    assert _asked(fake, before) == ["camasterfile", "bondcrsp_link", "stocknames_v2",
                                    "trade_summary 2026", "trade_summary_btds144a 2026"]


def test_the_monthly_run_waits_its_month_and_leaves_the_past_to_the_backfill(fake):
    fx.run(wb.NAME, **PULL)
    before = len(fake.queries)
    check = fx.run(wb.NAME, "2026-11-10")
    assert "pull of 2026-10-27 is current" in check["note"] and len(fake.queries) == before
    check = fx.run(wb.NAME, "2026-11-30")
    assert _asked(fake, before) == ["trade_summary 2026", "trade_summary_btds144a 2026",
                                    "camasterfile", "bondcrsp_link", "stocknames_v2"]
    assert "24 past year(s) missing (2012 to 2024): run the backfill" in check["note"]


def test_a_pull_that_stopped_goes_on_from_the_first_missing_year(fake, monkeypatch):
    answer = fake.query

    def dies(sql, out):
        if "trans_dt >= DATE '2025" in sql:
            raise base.SourceError("wrds query failed: the connection is gone")
        return answer(sql, out)
    monkeypatch.setattr(fake, "query", dies)
    assert fx.run(wb.NAME, **PULL)["result"] == "failed"
    assert wb.partition_path("trade_summary", 2026).is_file() and wb.snapshots() == []      # not a whole pull
    monkeypatch.setattr(fake, "query", answer)
    before = len(fake.queries)
    assert fx.run(wb.NAME, **{**PULL, "to": "2026-10-28"})["result"] == "changed"
    assert "trade_summary 2025" in _asked(fake, before)
    assert not {"camasterfile", "bondcrsp_link", "stocknames_v2"} & set(_asked(fake, before))   # typed from what is held
    assert wb.snapshots() == ["2026-10-27"] and len(_days()) == 6


def test_small_tables_of_two_days_are_no_snapshot_so_a_retry_asks_all_three(fake, monkeypatch):
    answer = fake.query

    def dies(sql, out):
        if ".stocknames_v2" in sql:
            raise base.SourceError("wrds query failed: the connection is gone")
        return answer(sql, out)
    monkeypatch.setattr(fake, "query", dies)
    assert fx.run(wb.NAME, **PULL)["result"] == "failed"
    monkeypatch.setattr(fake, "query", answer)
    before = len(fake.queries)
    assert fx.run(wb.NAME, **{**PULL, "to": "2026-10-28"})["result"] == "changed"
    assert _asked(fake, before)[:3] == ["camasterfile", "bondcrsp_link", "stocknames_v2"]
    assert wb.snapshots() == ["2026-10-28"] and len(_days()) == 6


def test_a_cut_small_table_leaves_the_old_snapshot_and_is_asked_again(fake, monkeypatch):
    fx.run(wb.NAME, **PULL)
    bonds = fx.q("SELECT cusip, name_source FROM bond ORDER BY 1")
    whole = fx.BOND_ROWS["bondcrsp_link"]
    monkeypatch.setitem(fx.BOND_ROWS, "bondcrsp_link", whole[:1])
    fx.run(wb.NAME, **{**PULL, "to": "2026-10-28"})
    assert ("wrds_fewer_rows", "bondcrsp_link") in {(i["kind"], i["key"]) for i in ops.open_issues(wb.NAME, limit=50)[1]}
    assert wb.snapshots() == ["2026-10-27"] and fx.q("SELECT cusip, name_source FROM bond ORDER BY 1") == bonds
    monkeypatch.setitem(fx.BOND_ROWS, "bondcrsp_link", whole)
    before = len(fake.queries)
    fx.run(wb.NAME, **{**PULL, "to": "2026-10-29"})
    assert "bondcrsp_link" in _asked(fake, before) and wb.snapshots() == ["2026-10-27", "2026-10-29"]


def test_a_year_held_is_asked_once_more_after_it_settled(fake):
    """2026 settles on 30 April 2027: a partition of 10 April is not its last answer, one of 10 May is."""
    fx.run(wb.NAME, mode="backfill", to="2027-04-10", **{"from": "2026-01-01"})
    before = len(fake.queries)
    check = fx.run(wb.NAME, "2027-05-10")
    assert {"trade_summary 2026", "trade_summary_btds144a 2026"} <= set(_asked(fake, before))
    assert "(2012 to 2025)" in check["note"]                    # 2026 is held, so it is not one of the missing
    before = len(fake.queries)
    fx.run(wb.NAME, "2027-06-10")
    assert "trade_summary 2026" not in _asked(fake, before) and len(fake.queries) > before


def test_the_window_reads_a_fourth_year(monkeypatch, tmp_path):
    """On the first trading day of 2027 the years 2025 to 2027 hold 502 sessions, two fewer than are served."""
    monkeypatch.setattr(wb.common, "parquet_dir", lambda name: tmp_path)
    for year in range(2022, 2028):
        wb.partition_path("trade_summary", year).parent.mkdir(parents=True)
        wb.partition_path("trade_summary", year).touch()
    assert [p.parent.name for p in wb.day_files()] == ["year=2024", "year=2025", "year=2026", "year=2027"]


def test_a_year_the_source_has_not_reached_is_no_error_and_a_past_one_is(fake):
    check = fx.run(wb.NAME, mode="backfill", to="2027-01-05", **{"from": "2026-01-01"})
    assert check["result"] == "changed" and "trade_summary 2027: no rows yet" in check["note"], check["note"]
    assert not wb.partition_path("trade_summary", 2027).exists()
    check = fx.run(wb.NAME, mode="backfill", to="2027-01-06", **{"from": "2024-01-01"})
    assert check["result"] == "failed" and "2024 came back empty" in check["note"]
    before = len(fake.queries)
    fx.run(wb.NAME, mode="backfill", to="2027-01-07", **{"from": "2024-01-01"})
    assert "trade_summary 2024" in _asked(fake, before)         # an empty answer is not taken up again


def test_a_cut_answer_does_not_replace_the_year_held(fake, monkeypatch):
    fx.run(wb.NAME, **PULL)
    days = _days()
    whole = fx.BOND_ROWS["trade_summary"]
    monkeypatch.setitem(fx.BOND_ROWS, "trade_summary", whole[:2])
    fx.run(wb.NAME, **{**PULL, "to": "2026-10-28"})
    assert ("wrds_fewer_rows", "trade_summary:2026") in {
        (i["kind"], i["key"]) for i in ops.open_issues(wb.NAME, limit=50)[1]}
    assert _days() == days
    monkeypatch.setitem(fx.BOND_ROWS, "trade_summary", whole)
    before = len(fake.queries)
    fx.run(wb.NAME, **{**PULL, "to": "2026-10-29"})
    assert "trade_summary 2026" in _asked(fake, before)         # the cut answer is not taken up again
    assert wb._rows_and_day(wb.partition_path("trade_summary", 2026))[1] == date(2026, 10, 29)


# ── A bond's company ──────────────────────────────────────────────────────────────────────────────────────────

def test_each_rule_names_its_bond_and_a_bond_of_nobody_is_counted_not_served(fake):
    check = fx.run(wb.NAME, **PULL)
    assert fx.q("SELECT cusip, ticker, cik, name_source FROM bond ORDER BY cusip") == [
        (MSFT_BOND, "MSFT", "789019", "wrds_link"),             # its newest link, not the older one
        (ORCL_BOND, "ORCL", "1341439", "issuer_number"),
        (HEI_BOND, "HEI", "46619", "wrds_link"),                # a finance arm with an issuer number of its own
        (HEI_NEW, "HEI", "46619", "issuer_link")]               # no link yet: the issuer's other bond is HEICO's
    # The gone share's bond, the one of a company off our list and the unknown one have no row. The equity-linked note
    # is not even a bond here.
    assert "4 of 7 bonds are of our companies (2 by WRDS's link, 1 by the issuer number, 1 by" in check["note"]
    assert "link and issuer number agree on 1 of 1" in check["note"]


def test_a_cusip_two_companies_share_names_nobody(fake):
    """The spine gives one issuer number to two companies: the number is no proof then."""
    fx.spine([{**c, "cusip": "68389X204"} if c["ticker"] == "TM" else c for c in fx.BOND_SPINE])
    fx.run(wb.NAME, **PULL)
    assert fx.q(f"SELECT count(*) FROM bond WHERE cusip = '{ORCL_BOND}'") == [(0,)]


def _links(monkeypatch, *more: dict) -> None:
    monkeypatch.setitem(fx.BOND_ROWS, "bondcrsp_link", [*fx.BOND_ROWS["bondcrsp_link"], *more])


def _name(cusip: str) -> list[tuple]:
    return fx.q(f"SELECT ticker, name_source FROM bond WHERE cusip = '{cusip}'")


def test_two_companies_that_tie_for_the_newest_link_name_nobody(fake, monkeypatch):
    _links(monkeypatch, fx._bond_link(HEI_BOND, 10107, "2020-01-02", "2025-12-31"))      # HEICO's and Microsoft's
    fx.run(wb.NAME, **PULL)
    assert _name(HEI_BOND) == [] and _name(HEI_NEW) == []       # nor does it name the issuer's new bond


def test_a_link_with_no_end_is_the_newest(fake, monkeypatch):
    """The bond went from Microsoft to HEICO, and HEICO's link is still open."""
    links = [r for r in fx.BOND_ROWS["bondcrsp_link"] if r["cusip"] != HEI_BOND]
    monkeypatch.setitem(fx.BOND_ROWS, "bondcrsp_link", [
        *links, fx._bond_link(HEI_BOND, 10107, "2015-01-01", "2019-01-01"),
        {**fx._bond_link(HEI_BOND, 20001, "2019-01-02", "2025-12-31"), "link_enddt": None}])
    fx.run(wb.NAME, **PULL)
    assert _name(HEI_BOND) == [("HEI", "wrds_link")]


def test_a_gone_share_that_ties_with_a_listed_one_does_not_hide_it(fake, monkeypatch):
    """One company, two classes: the lower permno left the market."""
    _links(monkeypatch, {**fx._bond_link(HEI_BOND, 101, "2020-01-02", "2025-12-31"), "crsp_enddt": "2023-01-01"})
    fx.run(wb.NAME, **PULL)
    assert _name(HEI_BOND) == [("HEI", "wrds_link")]


def test_an_issuer_with_a_bond_of_a_gone_share_does_not_name_its_new_bond(fake, monkeypatch):
    """The issuer's later bond went with a share that left the market: who owes the newest one is not known."""
    monkeypatch.setitem(fx.BOND_ROWS, "camasterfile",
                        [*fx.BOND_ROWS["camasterfile"], fx._terms("90001AAB9", "HEICO FINANCE")])
    _links(monkeypatch, fx._bond_link("90001AAB9", 30001, "2021-01-02", "2022-06-27", listed=False))
    fx.run(wb.NAME, **PULL)
    assert _name(HEI_BOND) == [("HEI", "wrds_link")] and _name(HEI_NEW) == []


def test_an_earlier_cusip_of_the_share_still_names_the_company(fake):
    """A company that got a new CUSIP this year: its bonds carry the old issuer number, which the spine's history holds."""
    fx.spine([{**c, "cusip": "123456105"} if c["ticker"] == "ORCL" else c for c in fx.BOND_SPINE],
             history=[{"ticker": "ORCL", "cik": "1341439", "field": "cusip", "value": "68389X105",
                       "valid_from": date(2000, 1, 1), "valid_to": date(2026, 5, 1), "source": "wrds/sec_idhist"}])
    fx.run(wb.NAME, **PULL)
    assert fx.q(f"SELECT ticker, name_source FROM bond WHERE cusip = '{ORCL_BOND}'") == [("ORCL", "issuer_number")]


# ── What is served ────────────────────────────────────────────────────────────────────────────────────────────

def test_a_bond_carries_its_newest_terms(fake):
    fx.run(wb.NAME, **PULL)
    ours, = [b for b in read.bonds(["msft"])]
    assert (ours["issuer"], ours["coupon"], ours["maturity"], ours["grade"], ours["convertible"], ours["rule_144a"]) == (
        "MICROSOFT", 4.25, None, "I", False, False)             # 9999-12-31 is no maturity
    assert [(b["cusip"], b["maturity"], b["convertible"], b["rule_144a"]) for b in read.bonds(["HEI"])] == [
        (HEI_BOND, date(2035, 2, 12), True, False), (HEI_NEW, date(2035, 2, 12), False, True)]
    assert read.bonds([]) == [] and read.bonds(["TM"]) == []


def test_a_day_has_one_price_a_bond_and_no_made_up_yield(fake):
    fx.run(wb.NAME, **PULL)
    assert _days() == [
        (date(2025, 3, 3), ORCL_BOND, "ORCL", 97.0, 5.5), (date(2025, 6, 2), HEI_NEW, "HEI", 95.0, 6.5),
        (date(2026, 9, 16), MSFT_BOND, "MSFT", 100.5, 4.0),
        (date(2026, 9, 17), MSFT_BOND, "MSFT", 99.0, None),      # a yield of 0 is none; the when-issued trade lost
        (date(2026, 9, 17), HEI_BOND, "HEI", 120.0, -1.2),       # below zero; the public table wins over the 144A one
        (date(2026, 9, 17), HEI_NEW, "HEI", 96.0, 6.0)]          # Oracle's halt of that day has no price: no row
    row, = read.bond_days(["MSFT"], end="2026-09-16")
    assert (row["price_high"], row["price_low"], row["yield_high"], row["yield_low"]) == (101.0, 99.5, 4.1, 3.9)
    assert [r["trade_date"] for r in read.bond_days(["HEI"], start="2026-01-01")] == [date(2026, 9, 17)] * 2
    assert row["source"] == wb.NAME


def test_only_the_newest_days_are_served_and_parquet_keeps_all(fake, monkeypatch):
    monkeypatch.setattr(wb, "SERVED_SESSIONS", 2)
    fx.run(wb.NAME, **PULL)
    assert {d for d, *_ in _days()} == {date(2026, 9, 16), date(2026, 9, 17)}
    assert fx.q("SELECT column_name, first_value FROM serving_window WHERE table_name = 'bond_day'") == [
        ("trade_date", "2026-09-16")]
    kept = duckdb.sql(f"SELECT count(*) FROM read_parquet('{wb.partition_path('trade_summary', 2025)}')").fetchone()
    assert kept == (1,)


def test_a_day_with_only_a_strangers_bond_does_not_shorten_the_window(fake, monkeypatch):
    """The unknown issuer's bond trades on a Saturday. Counted as a day, it would leave the table one day short of the live
    file's, and the swap of every fundamentals table would be refused."""
    monkeypatch.setattr(wb, "SERVED_SESSIONS", 3)
    fx.run(wb.NAME, **PULL)
    served = {d for d, *_ in _days()}
    assert served == {date(2025, 6, 2), date(2026, 9, 16), date(2026, 9, 17)}
    monkeypatch.setitem(fx.BOND_ROWS, "trade_summary",
                        [*fx.BOND_ROWS["trade_summary"], fx._traded("2026-09-19", "99999AAA1", "50.0")])
    check = fx.run(wb.NAME, **{**PULL, "to": "2026-10-28"})
    assert check["result"] != "failed", check["note"]
    assert {d for d, *_ in _days()} == served


def test_a_build_on_the_live_copy_writes_only_the_bonds_whose_name_changed(fake, monkeypatch):
    fx.run(wb.NAME, **PULL)
    before = _days()
    cuts = []
    real = wb.day_sql
    monkeypatch.setattr(wb, "day_sql", lambda files, first, only=None: cuts.append(only) or real(files, first, only))
    fx.run(tables.NAME, "2026-10-28")
    assert _days() == before and cuts == ["_bond_changed"]
    fx.spine([{**c, "ticker": "ORAC"} if c["ticker"] == "ORCL" else c for c in fx.BOND_SPINE])
    check = fx.run(tables.NAME, "2026-10-28")
    assert "built on the live file" in check["note"] and cuts == ["_bond_changed"] * 2
    renamed = _days()
    assert renamed == [(d, c, "ORAC" if t == "ORCL" else t, p, y) for d, c, t, p, y in before]
    monkeypatch.setenv(dirty.WHOLE_ENV, "1")
    fx.run(tables.NAME, "2026-10-28")
    assert _days() == renamed and cuts[-1] is None


def test_a_new_pull_writes_every_day_again(fake, monkeypatch):
    fx.run(wb.NAME, **PULL)
    late = fx._traded("2026-10-20", MSFT_BOND, "98.5", "4.4")
    monkeypatch.setitem(fx.BOND_ROWS, "trade_summary", [*fx.BOND_ROWS["trade_summary"], late])
    fx.run(wb.NAME, **{**PULL, "to": "2026-10-28"})
    assert (date(2026, 10, 20), MSFT_BOND, "MSFT", 98.5, 4.4) in _days() and len(_days()) == 7
    assert fx.q("SELECT DISTINCT source_as_of FROM bond_day WHERE trade_date >= DATE '2026-01-01'") == [
        (date(2026, 10, 28),)]


def test_with_no_pull_yet_the_tables_are_there_and_empty(fake):
    check = fx.run(tables.NAME, "2026-10-28")
    assert check["result"] != "failed", check["note"]
    assert fx.q("SELECT (SELECT count(*) FROM bond), (SELECT count(*) FROM bond_day)") == [(0, 0)]


def test_the_tables_are_declared_everywhere_a_served_table_has_to_be():
    assert DATASETS[wb.NAME] is wb.DATASET and wb.DATASET.starts_by_hand and wb.DATASET.cadence == "monthly"
    assert {"bond", "bond_day"} <= set(serving_versions.SHRINKS_BY_CHOICE)      # they follow avo's list
    for table, need in (("bond", "fundamentals.bonds"), ("bond_day", "fundamentals.bond_days")):
        assert table in tables.TABLES and table in wb.DATASET.feeds
        assert read.KIND_OF_TABLE[table] == "fundamentals" and read.DATASET_OF_TABLE[table] == wb.NAME
        assert catalog.NEEDS[need].table == table and catalog.NEEDS[need].key_column == "ticker"
