"""``sec/nport`` (#354 C1): the SEC's Form N-PORT data sets, newest listed quarter only, streamed to disk and typed
to two Parquet files (the series, the holdings); no served table yet. Offline: the page and the zips are fixtures."""
from __future__ import annotations

import io
from datetime import date
from types import SimpleNamespace
import zipfile

import duckdb
import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata import ops, serving
from revenuechaser.rcdata.build import base, dirty
from revenuechaser.rcdata.build.ownership import common, gleif, nport, sec
from revenuechaser.rcdata.build.spine import ncen

from . import ownership_fixture as ox

FOLDER = "/files/dera/data/form-n-port-data-sets/"
NEW, OLD = "2026q3_nport.zip", "2026q2_nport.zip"

TABLES = {
    "SUBMISSION": ("ACCESSION_NUMBER", "FILING_DATE", "SUB_TYPE", "REPORT_ENDING_PERIOD", "REPORT_DATE"),
    "REGISTRANT": ("ACCESSION_NUMBER", "CIK", "REGISTRANT_NAME"),
    "FUND_REPORTED_INFO": ("ACCESSION_NUMBER", "SERIES_NAME", "SERIES_ID", "TOTAL_ASSETS", "NET_ASSETS"),
    "FUND_REPORTED_HOLDING": ("ACCESSION_NUMBER", "HOLDING_ID", "ISSUER_NAME", "ISSUER_LEI", "ISSUER_TITLE",
                              "ISSUER_CUSIP", "BALANCE", "UNIT", "CURRENCY_CODE", "CURRENCY_VALUE", "PERCENTAGE",
                              "PAYOFF_PROFILE", "ASSET_CAT", "ISSUER_TYPE", "INVESTMENT_COUNTRY"),
    "IDENTIFIERS": ("HOLDING_ID", "IDENTIFIER_ISIN", "IDENTIFIER_TICKER"),
    "NONFOREIGN_EXCHANGE_SWAP": ("HOLDING_ID", "NOTIONAL_AMOUNT", "CURRENCY_CODE", "UNREALIZED_APPRECIATION",
                                 "FIXED_OR_FLOATING_RECEIPT", "FIXED_OR_FLOATING_PAYMENT"),
    "DESC_REF_OTHER": ("HOLDING_ID", "DESC_REF_OTHER_ID", "ISSUER_NAME", "CUSIP", "ISIN", "TICKER"),
}
ROWS = {
    "SUBMISSION": [("0000001-26-000001", "28-AUG-2026", "NPORT-P", "31-DEC-2026", "30-JUN-2026")],
    "REGISTRANT": [("0000001-26-000001", "0000036405", "VANGUARD INDEX FUNDS")],
    "FUND_REPORTED_INFO": [("0000001-26-000001", "Vanguard Total Stock Market", "S000002848", "1,000.5", "990")],
    "FUND_REPORTED_HOLDING": [
        ("0000001-26-000001", "11", "Microsoft Corp", "INR2EJN1ERAN0W5ZP974", "Microsoft Corp", "594918104",
         "100", "NS", "USD", "40000", "4.04", "Long", "EC", "CORP", "US"),
        ("0000001-26-000001", "12", "Cash collateral", "N/A", "Cash", "N/A", "1", "PA", "USD", "5", "0.01", "Long",
         "STIV", "RF", "US"),
        ("0000001-26-000001", "13", "Odd Corp", "", "Odd", "000000000", "", "NS", "EUR", "x", "", "Short", "EC",
         "CORP", "DE")],
    "IDENTIFIERS": [("11", "US5949181045", "msft"), ("11", "US5949181045", "MSFT2"), ("13", "DE0000000001", "")],
}


def _zip(tables=TABLES, rows=ROWS) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for t, cols in tables.items():
            z.writestr(f"{t}.tsv", "\n".join("\t".join(r) for r in [cols, *rows.get(t, [])]) + "\n")
    return buf.getvalue()


@pytest.fixture
def sets(monkeypatch, http_mock):
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    http_mock.add(nport.INDEX_PATH, ox.sets_page([FOLDER + OLD, FOLDER + NEW]))
    http_mock.add(FOLDER + NEW, _zip(), headers={"last-modified": "Mon, 02 Nov 2026 10:00:00 GMT"})
    http_mock.add(FOLDER + OLD, _zip())
    return http_mock


def _run() -> tuple[base.RunContext, list]:
    ctx = base.RunContext(run_id="r1", dataset=nport.NAME, sleep=lambda s: None)
    out = nport.DATASET.to_parquet_all(ctx, nport.DATASET.fetch(ctx, nport.DATASET.default_as_of()))
    return ctx, out


def _issues() -> list[tuple]:
    return [(r["kind"], r["detail"]) for r in ops.rows("build_issues")]


def _read(name: str, sql: str) -> list[tuple]:
    path = nport.parquet_dir() / "quarter=2026q3" / name
    return duckdb.connect().execute(sql.replace("{t}", f"read_parquet('{path}')")).fetchall()


def test_only_the_newest_set_is_fetched_and_typed(sets):
    ctx, out = _run()
    assert [str(r.url).rsplit("/", 1)[1] for r in sets.calls(FOLDER)] == [NEW]
    assert (nport.raw_dir() / NEW).exists() and not (nport.raw_dir() / (NEW + ".tmp")).exists()
    assert nport.typed(NEW) and len(out) == 5
    assert _read("fund.parquet", "SELECT quarter, cik, registrant, series_id, form, filed, report_date, total_assets, "
                                 "net_assets, run_id FROM {t}") == [
        ("2026q3", "36405", "VANGUARD INDEX FUNDS", "S000002848", "NPORT-P", date(2026, 8, 28),
         date(2026, 6, 30), 1000.5, 990.0, "r1")]
    rows = _read("holdings.parquet", "SELECT holding_id, cusip, isin, ticker, balance, currency_value, "
                                     "pct_of_net_assets, asset_cat FROM {t} ORDER BY holding_id")
    assert rows == [("11", "594918104", "US5949181045", "MSFT", 100.0, 40000.0, 4.04, "EC"),
                    ("12", None, None, None, 1.0, 5.0, 0.01, "STIV"),              # N/A is no CUSIP
                    ("13", None, "DE0000000001", None, None, None, None, "EC")]    # nor all zeros; "x" no number
    assert any("3 holdings (2 without a CUSIP)" in n for n in ctx.notes)
    assert nport.DATASET.tables == (nport.TABLE, nport.HISTORY, nport.SWAPS, nport.PRIVATE, nport.MF, nport.MF_TICKER,
                                     nport.DEBT)


def test_a_held_set_is_not_asked_again_and_one_not_typed_is_typed(sets):
    _run()
    (nport.parquet_dir() / "quarter=2026q3" / "fund.parquet").unlink()
    sets.requests.clear()
    ctx, out = _run()
    assert not sets.calls(FOLDER) and len(sets.calls(nport.INDEX_PATH)) == 1
    assert nport.typed(NEW) and any("typed now" in n for n in ctx.notes)
    sets.requests.clear()
    assert _run()[1] == [] and not sets.calls(FOLDER)


def test_an_answer_that_is_not_a_zip_is_not_kept(sets):
    sets.routes.insert(0, (FOLDER + NEW, b"<html>busy</html>", 200, {}))
    with pytest.raises(base.SourceError, match="not a zip"):
        _run()
    assert not (nport.raw_dir() / NEW).exists() and not (nport.raw_dir() / (NEW + ".tmp")).exists()


def test_a_refused_download_says_its_status(sets):
    """#2244 xs2-41-I2: a caller that branches on ``status`` reads an N-PORT failure like any other one."""
    sets.routes.insert(0, (FOLDER + NEW, b"busy", 503, {}))
    with pytest.raises(base.SourceError) as e:
        _run()
    assert e.value.status == 503


def test_a_set_without_an_optional_column_still_types(sets):
    tables = {**TABLES, "FUND_REPORTED_HOLDING": tuple(c for c in TABLES["FUND_REPORTED_HOLDING"] if c != "PERCENTAGE")}
    rows = {**ROWS, "FUND_REPORTED_HOLDING": [r[:10] + r[11:] for r in ROWS["FUND_REPORTED_HOLDING"]]}
    sets.routes.insert(0, (FOLDER + NEW, _zip(tables, rows), 200, {}))
    _run()
    assert _read("holdings.parquet", "SELECT count(*), count(pct_of_net_assets), count(asset_cat) FROM {t}") == [
        (3, 0, 3)]


def test_the_served_table_keeps_the_spine_etfs_newest_report_and_their_mapped_positions(sets, monkeypatch):
    """C2 (avo, 16 Nov 2026, Q11): ETFs only, each series' newest report, positions whose CUSIP is a spine ticker."""
    _run()
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000002848"), ("SPY", "S000000001")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})
    ctx = base.RunContext(run_id="b1", dataset=nport.NAME)
    con = duckdb.connect()
    counts = nport.DATASET.build(ctx, con)
    assert counts[nport.TABLE] == 1
    assert con.execute(f"SELECT etf_ticker, series_id, ticker, cusip, currency_value, quarter FROM {nport.TABLE}"
                       ).fetchall() == [("VTI", "S000002848", "MSFT", "594918104", 40000.0, "2026q3")]
    assert any("1 holdings of 1 spine ETFs, quarter 2026q3" in n for n in ctx.notes)


def test_no_spine_gives_an_empty_table_not_a_failed_build(sets, monkeypatch):
    _run()
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [])
    con = duckdb.connect()
    assert nport.DATASET.build(base.RunContext(run_id="b2", dataset=nport.NAME), con) == {
        nport.TABLE: 0, nport.HISTORY: 0, nport.SWAPS: 0, nport.PRIVATE: 0, nport.MF: 0, nport.MF_TICKER: 0,
        nport.DEBT: 0}


# ── #1448: single-name swaps (avo, 4 Dec 2026) ──────────────────────────────────────────────────────────────────

def _swap_rows() -> dict:
    """Two monthly reports of one levered fund (the newer one wins), a long and a short single-name swap, a swap on
    an index basket (two references: out), a credit swap and a euro swap."""
    hold = ("Swap", "", "Swap", "N/A", "1", "NC", "USD", "0", "0", "N/A", "DE", "CORP", "US")
    return {**ROWS,
            "SUBMISSION": ROWS["SUBMISSION"] + [("0000001-26-000002", "28-AUG-2026", "NPORT-P", "31-DEC-2026",
                                                 "31-JUL-2026")],
            "FUND_REPORTED_INFO": ROWS["FUND_REPORTED_INFO"] + [
                ("0000001-26-000002", "Vanguard Total Stock Market", "S000002848", "1,000.5", "2000")],
            "FUND_REPORTED_HOLDING": ROWS["FUND_REPORTED_HOLDING"] + [
                ("0000001-26-000001", "20", *hold), ("0000001-26-000002", "21", *hold),
                ("0000001-26-000002", "22", *hold), ("0000001-26-000002", "23", *hold),
                ("0000001-26-000002", "24", *hold), ("0000001-26-000002", "25", *hold)],
            "NONFOREIGN_EXCHANGE_SWAP": [("20", "999", "USD", "0", "Other", "Floating"),       # the older report
                                         ("21", "3,000", "USD", "5", "Other", "Floating"),
                                         ("22", "-500", "USD", "1", "Other", "Other"),
                                         ("23", "700", "USD", "0", "Other", "Floating"),       # an index: 2 refs
                                         ("24", "400", "USD", "0", "Fixed", "Other"),
                                         ("25", "800", "EUR", "0", "Other", "Floating")],
            "DESC_REF_OTHER": [("20", "1", "Microsoft", "594918104", "", "MSFT"),
                               ("21", "1", "Microsoft", "594918104", "", "MSFT"),
                               ("22", "1", "Microsoft", "", "US5949181045", "WRONG"),
                               ("23", "1", "A", "594918104", "", ""), ("23", "2", "B", "037833100", "", ""),
                               ("24", "1", "Microsoft", "594918104", "", ""),
                               ("25", "1", "Microsoft", "594918104", "", "")]}


def test_a_funds_single_name_swaps_are_served_with_their_side_and_size(sets, monkeypatch):
    """The newest report of the series only; one reference only; USD only; ``side`` from the notional's sign; the
    reference named by its CUSIP, else its ISIN, never by its own ticker field."""
    sets.routes.insert(0, (FOLDER + NEW, _zip(rows=_swap_rows()), 200, {}))
    _run()
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})
    monkeypatch.setattr(common, "spine_isin_history", lambda: [
        {"isin": "US5949181045", "ticker": "MSFT", "valid_from": date(2000, 1, 1), "valid_to": date(9999, 1, 1)}])
    con = duckdb.connect()
    nport.DATASET.build(base.RunContext(run_id="s1", dataset=nport.NAME), con)
    assert con.execute(f"SELECT report_date, holding_id, ticker, notional_usd, swap_kind, side, "
                       f"round(share_of_net_assets, 2) FROM {nport.SWAPS} ORDER BY holding_id").fetchall() == [
        (date(2026, 7, 31), "21", "MSFT", 3000.0, "total_return", "long", 1.5),
        (date(2026, 7, 31), "22", "MSFT", -500.0, "other", "short", 0.25),
        (date(2026, 7, 31), "24", "MSFT", 400.0, "credit_or_rate", "long", 0.2)]


def test_a_quarter_typed_before_the_swaps_gets_them_without_its_holdings_typed_again(sets):
    _run()
    folder = nport.parquet_dir() / "quarter=2026q3"
    (folder / "swaps.parquet").unlink()
    held = (folder / "holdings.parquet").stat().st_mtime_ns
    ctx, out = _run()
    assert out == [folder / "swaps.parquet"] and (folder / "holdings.parquet").stat().st_mtime_ns == held
    assert nport.typed(NEW)


# ── #1674: private shares, the fair-value level and the restricted mark (avo, 6 Dec 2026, option B) ─────────────

PRIVATE_TABLES = {**TABLES, "FUND_REPORTED_HOLDING": TABLES["FUND_REPORTED_HOLDING"]
                  + ("IS_RESTRICTED_SECURITY", "FAIR_VALUE_LEVEL")}


def _private_rows() -> dict:
    """Microsoft level 1, not restricted (out); a cash line with no marks (out); Anthropic level 3 and restricted;
    a level-3 share with no restricted mark; a restricted level-2 share; a lower-case "y"."""
    base_rows = ROWS["FUND_REPORTED_HOLDING"]
    hold = ("100", "NS", "USD", "1000", "0.1", "Long", "EP", "CORP", "US")
    return {**ROWS, "FUND_REPORTED_HOLDING": [
        base_rows[0] + ("N", "1"), base_rows[1] + ("", ""),
        ("0000001-26-000001", "31", "ANTHROPIC PBC", "N/A", "Anthropic PBC SER F-1 CVT PFD PP", "N/A", *hold,
         "Y", "3"),
        ("0000001-26-000001", "32", "OPENAI GROUP PBC", "N/A", "OpenAI Group", "N/A", *hold, "N", "3"),
        ("0000001-26-000001", "33", "Restricted Co", "N/A", "Restricted Co", "N/A", *hold, "Y", "2"),
        ("0000001-26-000001", "34", "Lower Co", "N/A", "Lower Co", "N/A", *hold, "y", "")]}


def test_a_typed_quarter_keeps_each_level_3_or_restricted_holdings_marks_beside_its_holdings(sets):
    sets.routes.insert(0, (FOLDER + NEW, _zip(PRIVATE_TABLES, _private_rows()), 200, {}))
    ctx, out = _run()
    folder = nport.parquet_dir() / "quarter=2026q3"
    assert folder / "private.parquet" in out and nport.typed(NEW)
    assert _read("private.parquet", "SELECT quarter, accession, holding_id, fair_value_level, is_restricted "
                                    "FROM {t} ORDER BY holding_id") == [
        ("2026q3", "0000001-26-000001", "31", "3", True),
        ("2026q3", "0000001-26-000001", "32", "3", False),
        ("2026q3", "0000001-26-000001", "33", "2", True),
        ("2026q3", "0000001-26-000001", "34", None, True)]


def test_a_set_without_the_two_marks_types_an_empty_private_file(sets):
    _run()
    assert _read("private.parquet", "SELECT count(*) FROM {t}") == [(0,)] and nport.typed(NEW)


def test_a_quarter_typed_before_the_private_file_gets_it_without_its_holdings_or_swaps_typed_again(sets):
    sets.routes.insert(0, (FOLDER + NEW, _zip(PRIVATE_TABLES, _private_rows()), 200, {}))
    _run()
    folder = nport.parquet_dir() / "quarter=2026q3"
    (folder / "private.parquet").unlink()
    assert not nport.typed(NEW)
    held = {f: (folder / f).stat().st_mtime_ns for f in ("holdings.parquet", "swaps.parquet", "fund.parquet")}
    ctx, out = _run()
    assert out == [folder / "private.parquet"] and nport.typed(NEW)
    assert {f: (folder / f).stat().st_mtime_ns for f in held} == held
    assert _read("private.parquet", "SELECT count(*) FROM {t}") == [(4,)]
    assert any("4 level-3 or restricted holdings" in n for n in ctx.notes)


def _two_funds_private() -> dict:
    """Two series. Series 1 files two monthly reports (only the newer counts); each newest report holds Anthropic
    under another spelling; one fund alone holds Waymo; both hold a "Microsoft PP" line that a listed Microsoft
    share keys the same; a level-2 restricted line and a level-3 bond stay out."""
    a1, a1_old, a2 = "0000001-26-000001", "0000001-26-000009", "0000002-26-000001"
    pv = ("NS", "USD")

    def h(acc, hid, name, title, cusip, value, cat, restricted, level):
        return (acc, hid, name, "N/A", title, cusip, "1", *pv, value, "0.1", "Long", cat, "CORP", "US",
                restricted, level)
    return {**ROWS,
            "SUBMISSION": [(a1, "28-AUG-2026", "NPORT-P", "31-DEC-2026", "31-JUL-2026"),
                           (a1_old, "28-JUL-2026", "NPORT-P", "31-DEC-2026", "30-JUN-2026"),
                           (a2, "20-AUG-2026", "NPORT-P", "31-MAR-2027", "30-JUN-2026")],
            "REGISTRANT": [(a1, "36405", "FUND ONE"), (a1_old, "36405", "FUND ONE"), (a2, "777", "FUND TWO")],
            "FUND_REPORTED_INFO": [(a1, "Growth One", "S000000001", "100", "100"),
                                   (a1_old, "Growth One", "S000000001", "100", "100"),
                                   (a2, "Growth Two", "S000000002", "100", "100")],
            "FUND_REPORTED_HOLDING": [
                h(a1, "1", "ANTHROPIC PBC", "Anthropic PBC", "N/A", "300", "EC", "Y", "3"),
                h(a1, "2", "Anthropic PBC SER F-1 CVT PFD PP", "Anthropic PBC SER F-1 CVT PFD PP", "N/A", "50",
                  "OTHER", "N", "3"),
                h(a1_old, "3", "ANTHROPIC PBC", "Anthropic PBC", "N/A", "999", "EC", "Y", "3"),
                h(a2, "4", "Anthropic PBC", "Anthropic PBC SER E PP", "N/A", "200", "EP", "N", "3"),
                h(a1, "5", "WAYMO LLC", "Waymo LLC SER A-2 CVT PFD UNITS PP", "N/A", "80", "EP", "Y", "3"),
                h(a1, "6", "MICROSOFT CORP PP", "Microsoft PP", "N/A", "10", "EC", "Y", "3"),
                h(a2, "7", "MICROSOFT CORP PP", "Microsoft PP", "N/A", "10", "EC", "Y", "3"),
                h(a2, "8", "Microsoft Corp", "Microsoft Corp", "594918104", "4000", "EC", "N", "1"),
                h(a2, "9", "Restricted Co", "Restricted Co", "N/A", "70", "EC", "Y", "2"),
                h(a1, "10", "Bond Co", "Bond Co PP", "N/A", "70", "DBT", "Y", "3"),
                h(a2, "11", "Bond Co", "Bond Co PP", "N/A", "70", "DBT", "Y", "3")],
            "IDENTIFIERS": []}


def _built_private(sets, monkeypatch, rows: dict | None = None) -> duckdb.DuckDBPyConnection:
    sets.routes.insert(0, (FOLDER + NEW, _zip(PRIVATE_TABLES, rows or _two_funds_private()), 200, {}))
    _run()
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("GRW", "S000000001")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})
    con = duckdb.connect()
    nport.DATASET.build(base.RunContext(run_id="p1", dataset=nport.NAME), con)
    return con


def test_a_private_company_is_served_per_company_key_from_each_series_newest_report(sets, monkeypatch):
    """Anthropic: two spellings and two series summed, the older report of series 1 left out (300 + 50 + 200).
    Waymo: one fund only, out. Microsoft PP: keyed like a listed Microsoft share, out. Level 2 and a bond: out."""
    con = _built_private(sets, monkeypatch)
    assert con.execute(f"SELECT quarter, company_key, company_name, funds, value_usd, period_from, period_to, "
                       f"filed_last, lines, issuer_names FROM {nport.PRIVATE}").fetchall() == [
        ("2026q3", "anthropic", "ANTHROPIC PBC", 2, 550.0, date(2026, 6, 30), date(2026, 7, 31),
         date(2026, 8, 28), 3, "ANTHROPIC PBC | Anthropic PBC | Anthropic PBC SER F-1 CVT PFD PP")]
    assert nport.PRIVATE in nport.DATASET.tables


def test_two_spellings_of_one_company_are_one_row_and_a_fund_that_writes_both_counts_once(sets, monkeypatch):
    """#3023: Crusoe's chip showed 192M of 404M, because "Crusoe Energy Systems" was a second key."""
    rows = _two_funds_private()
    names = {"4": "CRUSOE ENERGY SYSTEMS LLC", "1": "Crusoe Inc.", "2": "CRUSOE ENERGY SYSTEMS LLC"}
    rows["FUND_REPORTED_HOLDING"] = [(*r[:2], names[r[1]], *r[3:]) for r in rows["FUND_REPORTED_HOLDING"]
                                     if r[1] in names]
    con = _built_private(sets, monkeypatch, rows)
    assert con.execute(f"SELECT company_key, funds, value_usd, issuer_names FROM {nport.PRIVATE}").fetchall() == [
        ("crusoe", 2, 550.0, "CRUSOE ENERGY SYSTEMS LLC | Crusoe Inc.")]


def test_a_new_alias_restates_the_private_table_without_new_data(monkeypatch):
    """#3023: the name rules live outside the build package, so their change must be in the dataset's fingerprint."""
    before = dirty.dataset_fingerprint(nport.DATASET)
    monkeypatch.setitem(nport.private_names.ALIASES, "newco robotics systems", "newco robotics")
    assert dirty.dataset_fingerprint(nport.DATASET) != before


def test_a_quarter_without_the_private_file_serves_an_empty_private_table(sets, monkeypatch):
    _run()
    (nport.parquet_dir() / "quarter=2026q3" / "private.parquet").unlink()
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})
    con = duckdb.connect()
    counts = nport.DATASET.build(base.RunContext(run_id="p2", dataset=nport.NAME), con)
    assert counts[nport.PRIVATE] == 0 and con.execute(f"SELECT count(*) FROM {nport.PRIVATE}").fetchone() == (0,)


# ── #1925: a filing without a series id is a fund of its own (avo, 11 Dec 2026, option A) ──────────────────────
# 737 of the 14,066 filings of 2026q3 carry no series id: closed-end and interval funds, one fund per registrant. Keyed
# by series id alone, they were dropped (``WHERE series_id IS NOT NULL``) or would collapse into one fund.

def _closed_end_private() -> dict:
    """Series 1 holds Anthropic; two closed-end funds with no series id (CIK 888 and 999) hold it too; CIK 888 also
    files an older report (left out)."""
    a1, c8, c8_old, c9 = "0000001-26-000001", "0000888-26-000002", "0000888-26-000001", "0000999-26-000001"

    def h(acc, hid, value):
        return (acc, hid, "ANTHROPIC PBC", "N/A", "Anthropic PBC", "N/A", "1", "NS", "USD", value, "0.1", "Long",
                "EP", "CORP", "US", "Y", "3")
    return {**ROWS,
            "SUBMISSION": [(a1, "28-AUG-2026", "NPORT-P", "31-DEC-2026", "31-JUL-2026"),
                           (c8, "25-AUG-2026", "NPORT-P", "31-DEC-2026", "30-JUN-2026"),
                           (c8_old, "28-MAY-2026", "NPORT-P/A", "31-DEC-2026", "31-MAR-2026"),
                           (c9, "20-AUG-2026", "NPORT-P", "31-DEC-2026", "30-JUN-2026")],
            "REGISTRANT": [(a1, "36405", "FUND ONE"), (c8, "888", "CLOSED END ONE"),
                           (c8_old, "888", "CLOSED END ONE"), (c9, "999", "INTERVAL TWO")],
            "FUND_REPORTED_INFO": [(a1, "Growth One", "S000000001", "100", "100"),
                                   (c8, "Closed End One", "", "100", "100"),
                                   (c8_old, "Closed End One", "", "100", "100"),
                                   (c9, "Interval Two", "", "100", "100")],
            "FUND_REPORTED_HOLDING": [h(a1, "1", "300"), h(c8, "2", "40"), h(c8_old, "3", "999"),
                                      h(c9, "4", "60")],
            "IDENTIFIERS": []}


def test_a_closed_end_fund_without_a_series_id_counts_as_its_own_fund_in_the_private_table(sets, monkeypatch):
    """Three funds, 300 + 40 + 60: each fund without a series id is keyed by its registrant's CIK, so the two are
    neither dropped nor folded into one, and CIK 888's older report is left out like a series' older report."""
    sets.routes.insert(0, (FOLDER + NEW, _zip(PRIVATE_TABLES, _closed_end_private()), 200, {}))
    _run()
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("GRW", "S000000001")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})
    con = duckdb.connect()
    nport.DATASET.build(base.RunContext(run_id="c1", dataset=nport.NAME), con)
    assert con.execute(f"SELECT company_key, funds, value_usd, lines FROM {nport.PRIVATE}").fetchall() == [
        ("anthropic", 3, 400.0, 3)]


def test_a_closed_end_funds_single_name_swap_is_served(sets, monkeypatch):
    """A fund without a series id keeps its swap; ``series_id`` stays empty and ``series_name`` names the fund."""
    acc = "0000888-26-000002"
    rows = {**ROWS,
            "SUBMISSION": ROWS["SUBMISSION"] + [(acc, "25-AUG-2026", "NPORT-P", "31-DEC-2026", "30-JUN-2026")],
            "REGISTRANT": ROWS["REGISTRANT"] + [(acc, "888", "CLOSED END ONE")],
            "FUND_REPORTED_INFO": ROWS["FUND_REPORTED_INFO"] + [(acc, "Closed End One", "", "100", "1000")],
            "FUND_REPORTED_HOLDING": ROWS["FUND_REPORTED_HOLDING"] + [
                (acc, "40", "Swap", "", "Swap", "N/A", "1", "NC", "USD", "0", "0", "N/A", "DE", "CORP", "US")],
            "NONFOREIGN_EXCHANGE_SWAP": [("40", "250", "USD", "0", "Other", "Floating")],
            "DESC_REF_OTHER": [("40", "1", "Microsoft", "594918104", "", "")]}
    sets.routes.insert(0, (FOLDER + NEW, _zip(rows=rows), 200, {}))
    _run()
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})
    con = duckdb.connect()
    nport.DATASET.build(base.RunContext(run_id="c2", dataset=nport.NAME), con)
    assert con.execute(f"SELECT series_id, series_name, holding_id, ticker, notional_usd, side, "
                       f"round(share_of_net_assets, 2) FROM {nport.SWAPS}").fetchall() == [
        (None, "Closed End One", "40", "MSFT", 250.0, "long", 0.25)]


# ── #1925: fund-held debt per company and quarter (avo, 11 Dec 2026, option A) ─────────────────────────────────

DEBT_TABLES = {**TABLES, "DEBT_SECURITY": ("HOLDING_ID", "MATURITY_DATE", "COUPON_TYPE", "ANNUALIZED_RATE",
                                           "IS_DEFAULT", "IS_CONVTIBLE_MANDATORY", "IS_CONVTIBLE_CONTINGENT")}
MSFT_LEI = "INR2EJN1ERAN0W5ZP974"


def _debt_rows() -> dict:
    """Series 1's newest report (31 Jul) holds a CoreWeave note, a CoreWeave convertible, Beignet (no listed
    company), a short CoreWeave bond, CoreWeave's share, a $0 CoreWeave loan and a note of a Microsoft vehicle known
    only by Microsoft's LEI. Its older report (30 Jun) and a fund whose only filing is an amendment for 31 Mar are
    left out. A closed-end fund with no series id holds a CoreWeave note too. Microsoft's share is held on three
    lines with its LEI, which is how the vehicle's LEI names MSFT."""
    a1, a1_old, c8, a3 = "0000001-26-000001", "0000001-26-000009", "0000888-26-000001", "0000003-26-000001"

    def h(acc, hid, name, cusip, value, cat="DBT", profile="Long", lei="N/A"):
        return (acc, hid, name, lei, name, cusip, "1", "PA", "USD", value, "0.1", profile, cat, "CORP", "US")

    def d(hid, conv=""):
        return (hid, "01-JUN-2030", "Fixed", "9.25", "N", conv, "")
    return {"SUBMISSION": [(a1, "28-AUG-2026", "NPORT-P", "31-DEC-2026", "31-JUL-2026"),
                           (a1_old, "28-JUL-2026", "NPORT-P", "31-DEC-2026", "30-JUN-2026"),
                           (c8, "25-AUG-2026", "NPORT-P", "31-DEC-2026", "30-JUN-2026"),
                           (a3, "20-AUG-2026", "NPORT-P/A", "31-DEC-2026", "31-MAR-2026")],
            "REGISTRANT": [(a1, "36405", "FUND ONE"), (a1_old, "36405", "FUND ONE"), (c8, "888", "CLOSED END"),
                           (a3, "777", "FUND THREE")],
            "FUND_REPORTED_INFO": [(a1, "Income One", "S000000001", "100", "100"),
                                   (a1_old, "Income One", "S000000001", "100", "100"),
                                   (c8, "Closed End", "", "100", "100"),
                                   (a3, "Income Three", "S000000003", "100", "100")],
            "FUND_REPORTED_HOLDING": [
                h(a1, "1", "CoreWeave Inc", "21873SAA1", "100"),
                h(a1, "2", "CoreWeave Inc", "21873SAB9", "50"),
                h(a1, "3", "Beignet Investor LLC", "07707MAA4", "300"),
                h(a1, "4", "CoreWeave Inc", "21873SAC7", "-20", profile="Short"),
                h(a1, "5", "CoreWeave Inc", "21873S108", "1000", cat="EC"),
                h(a1, "6", "Microsoft Funding LLC", "12345XAA1", "70", lei=MSFT_LEI),
                h(a1, "7", "Microsoft Corp", "594918104", "4000", cat="EC", lei=MSFT_LEI),
                h(a1, "10", "CoreWeave Inc", "21873SAD5", "0", cat="LON"),
                h(a1_old, "9", "Microsoft Corp", "594918104", "4000", cat="EC", lei=MSFT_LEI),
                h(a1_old, "11", "CoreWeave Inc", "21873SAA1", "999"),
                h(c8, "8", "Microsoft Corp", "594918104", "4000", cat="EC", lei=MSFT_LEI),
                h(c8, "12", "CoreWeave Inc", "21873SAA1", "40"),
                h(a3, "13", "CoreWeave Inc", "21873SAA1", "500")],
            "IDENTIFIERS": [],
            "DEBT_SECURITY": [d("1"), d("2", "Y"), d("3"), d("4"), d("6"), d("10"), d("11"), d("12"), d("13")]}


def test_a_typed_quarter_keeps_each_debt_securitys_terms_beside_its_holdings(sets):
    sets.routes.insert(0, (FOLDER + NEW, _zip(DEBT_TABLES, _debt_rows()), 200, {}))
    ctx, out = _run()
    assert nport.parquet_dir() / "quarter=2026q3" / "debt.parquet" in out and nport.typed(NEW)
    assert _read("debt.parquet", "SELECT accession, holding_id, maturity, coupon_type, rate, is_default, convertible "
                                 "FROM {t} WHERE holding_id IN ('1', '2')") == [
        ("0000001-26-000001", "1", date(2030, 6, 1), "Fixed", 9.25, False, False),
        ("0000001-26-000001", "2", date(2030, 6, 1), "Fixed", 9.25, False, True)]
    assert _read("debt.parquet", "SELECT count(*) FROM {t}") == [(9,)]


def test_a_set_without_the_debt_member_types_an_empty_debt_file(sets):
    _run()
    assert _read("debt.parquet", "SELECT count(*) FROM {t}") == [(0,)] and nport.typed(NEW)


def test_a_quarter_typed_before_the_debt_file_gets_it_without_its_holdings_typed_again(sets):
    sets.routes.insert(0, (FOLDER + NEW, _zip(DEBT_TABLES, _debt_rows()), 200, {}))
    _run()
    folder = nport.parquet_dir() / "quarter=2026q3"
    (folder / "debt.parquet").unlink()
    assert not nport.typed(NEW)
    held = {f: (folder / f).stat().st_mtime_ns for f in ("holdings.parquet", "swaps.parquet", "private.parquet")}
    ctx, out = _run()
    assert out == [folder / "debt.parquet"] and nport.typed(NEW)
    assert {f: (folder / f).stat().st_mtime_ns for f in held} == held
    assert _read("debt.parquet", "SELECT count(*) FROM {t}") == [(9,)]


def test_fund_held_debt_is_served_per_company_and_quarter(sets, monkeypatch):
    """CoreWeave: a note and a convertible of series 1 and a note of the closed-end fund, by CUSIP-6 (two funds,
    100 + 50 + 40); not the short bond, the share, the $0 loan, the older report or the old-period amendment.
    Microsoft: its vehicle's note by LEI. Beignet names no listed company: out."""
    sets.routes.insert(0, (FOLDER + NEW, _zip(DEBT_TABLES, _debt_rows()), 200, {}))
    _run()
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT", "21873S108": "CRWV"})
    con = duckdb.connect()
    counts = nport.DATASET.build(base.RunContext(run_id="d1", dataset=nport.NAME), con)
    assert con.execute(f"SELECT quarter, ticker, funds, value_usd, via_parent_usd, straight_usd, convertible_usd, "
                       f"period_from, period_to, lines, issuer_names FROM {nport.DEBT} ORDER BY ticker").fetchall() == [
        ("2026q3", "CRWV", 2, 190.0, 0.0, 140.0, 50.0, date(2026, 6, 30), date(2026, 7, 31), 3,
         "CoreWeave Inc"),
        ("2026q3", "MSFT", 1, 70.0, 0.0, 70.0, 0.0, date(2026, 7, 31), date(2026, 7, 31), 1,
         "Microsoft Funding LLC")]
    assert counts[nport.DEBT] == 2 and nport.DEBT in nport.DATASET.tables


@pytest.mark.parametrize("quarter, first, second, third, early, older", [
    ("2026q2", "28-FEB-2026", "31-MAR-2026", "30-APR-2026", "31-MAY-2026", "31-JAN-2026"),
    ("2026q1", "28-NOV-2025", "31-DEC-2025", "31-JAN-2026", "28-FEB-2026", "31-OCT-2025")])
def test_one_early_report_does_not_cut_the_first_month_of_the_quarters_debt(sets, monkeypatch, quarter, first, second,
                                                                           third, early, older):
    """#3017: a set's reports end in three months, and a few funds file a month early. Every month stays
    (1 + 2 + 4 + 8); an amendment for the month before them is the older quarter's (16). Red on base: three months
    back from the early report cut the first month's fund."""
    ends = [(e, "15-APR-2026", "NPORT-P") for e in (first, second, third, early)]
    assert _reports_debt(sets, monkeypatch, quarter, [*ends, (older, "15-APR-2026", "NPORT-P/A")]) == [
        (quarter, "CRWV", 4, 15.0)]


@pytest.mark.parametrize("quarter, moved, in_time, late", [("2024q1", "31-OCT-2023", "02-JAN-2024", "04-JAN-2024"),
                                                           ("2024q2", "31-JAN-2024", "01-APR-2024", "05-APR-2024")])
def test_a_report_whose_deadline_moved_into_the_quarter_counts_in_it(sets, monkeypatch, quarter, moved, in_time, late):
    """#3156: 60 days after 31 Oct 2023 is a Saturday before New Year, so 142 funds filed on time in the 2024q1 set, one
    day before its window ($14.5bn of debt). Theirs counts (1); a late report for the same month does not (2)."""
    assert _reports_debt(sets, monkeypatch, quarter, [(moved, in_time, "NPORT-P"), (moved, late, "NPORT-P")]) == [
        (quarter, "CRWV", 1, 1.0)]


def test_a_late_amendment_does_not_hide_the_report_a_fund_filed_on_time(sets, monkeypatch):
    """#3156, outside read of 28 Dec 2026: 10 funds of 2024q2 filed the moved month on time and amended it later. The
    amendment is outside the window and was the newest, so the fund had no debt. The report filed on time counts (1)."""
    assert _reports_debt(sets, monkeypatch, "2024q2", [("31-JAN-2024", "01-APR-2024", "NPORT-P"),
                                                       ("31-JAN-2024", "10-APR-2024", "NPORT-P/A")], one_fund=True) == [
        ("2024q2", "CRWV", 1, 1.0)]


def _reports_debt(sets, monkeypatch, quarter, reports, one_fund=False) -> list[tuple]:
    """The served debt of ``quarter``'s set with one fund per ``(report date, filing date, form)`` in ``reports`` (or
    all of them of ``one_fund``), the n-th holding 2**n dollars of one CoreWeave note."""
    accs = [f"000000{i}-26-000001" for i in range(1, len(reports) + 1)]
    funds = [0 if one_fund else i for i in range(len(reports))]
    rows = {"SUBMISSION": [(a, filed, form, "31-DEC-2026", end) for a, (end, filed, form) in zip(accs, reports)],
            "REGISTRANT": [(a, str(100 + i), f"FUND {i}") for a, i in zip(accs, funds)],
            "FUND_REPORTED_INFO": [(a, f"Income {i}", f"S00000000{i}", "100", "100") for a, i in zip(accs, funds)],
            "FUND_REPORTED_HOLDING": [(a, str(i), "CoreWeave Inc", "N/A", "CoreWeave Inc", "21873SAA1", "1", "PA",
                                       "USD", str(2 ** i), "0.1", "Long", "DBT", "CORP", "US")
                                      for i, a in enumerate(accs)],
            "IDENTIFIERS": [],
            "DEBT_SECURITY": [(str(i), "01-JUN-2030", "Fixed", "9.25", "N", "", "") for i in range(len(reports))]}
    name = f"{quarter}_nport.zip"
    sets.routes.insert(0, (nport.INDEX_PATH, ox.sets_page([FOLDER + name]), 200, {}))
    sets.routes.insert(0, (FOLDER + name, _zip(DEBT_TABLES, rows), 200, {}))
    _run()
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"21873S108": "CRWV"})
    con = duckdb.connect()
    nport.DATASET.build(base.RunContext(run_id="d2", dataset=nport.NAME), con)
    return con.execute(f"SELECT quarter, ticker, funds, value_usd FROM {nport.DEBT}").fetchall()


# ── #1925: debt named through the issuer's GLEIF parent ────────────────────────────────────────────────────────

AAPL_LEI = "HWUPKR0MPOU8FGXBT394"
PARENT_ACC = "0000001-26-000001"


def _ph(hid, name, cusip, value, lei="N/A", category="DBT"):
    return (PARENT_ACC, hid, name, lei, name, cusip, "1", "PA", "USD", value, "0.1", "Long", category, "CORP", "US")


def _write_parent_parquet(rows, day="2026-12-03") -> None:
    """``gleif/lei``'s newest ``parent.parquet`` (#1925), in the schema its Relationship Record typing writes."""
    folder = gleif.parquet_dir() / f"date={day}"
    folder.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("CREATE TABLE p (child_lei TEXT, parent_lei TEXT, relationship_type TEXT, "
                "relationship_status TEXT, registration_status TEXT, start_date DATE)")
    if rows:
        con.executemany("INSERT INTO p VALUES (?, ?, ?, ?, ?, ?)", rows)
    con.execute(f"COPY p TO '{folder / 'parent.parquet'}' (FORMAT parquet)")
    con.close()


def _parent_debt(sets, monkeypatch, holds, debt_ids, parents, run_id, wrap=None):
    """One fund's one report (31 Jul 2026) with ``holds`` and ``debt_ids``; three MSFT and three AAPL long-equity
    lines give ``_np_lei`` the two LEIs, and ``parents`` is gleif's newest ``parent.parquet``. ``wrap`` wraps the
    build's connection (the plan check of #2448)."""
    seed = [(PARENT_ACC, f"M{i}", "Microsoft Corp", MSFT_LEI, "Microsoft Corp", "594918104", "1", "NS", "USD",
             "10", "0.1", "Long", "EC", "CORP", "US") for i in range(3)]
    seed += [(PARENT_ACC, f"A{i}", "Apple Inc", AAPL_LEI, "Apple Inc", "037833100", "1", "NS", "USD",
              "10", "0.1", "Long", "EC", "CORP", "US") for i in range(3)]
    rows = {
        "SUBMISSION": [(PARENT_ACC, "28-AUG-2026", "NPORT-P", "31-DEC-2026", "31-JUL-2026")],
        "REGISTRANT": [(PARENT_ACC, "36405", "FUND ONE")],
        "FUND_REPORTED_INFO": [(PARENT_ACC, "Income One", "S000000001", "100", "100")],
        "FUND_REPORTED_HOLDING": [*holds, *seed],
        "IDENTIFIERS": [],
        "DEBT_SECURITY": [(hid, "01-JUN-2030", "Fixed", "9.25", "N", "", "") for hid in debt_ids],
    }
    sets.routes.insert(0, (FOLDER + NEW, _zip(DEBT_TABLES, rows), 200, {}))
    _run()
    _write_parent_parquet(parents)
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT", "037833100": "AAPL"})
    con = duckdb.connect()
    nport.DATASET.build(base.RunContext(run_id=run_id, dataset=nport.NAME), wrap(con) if wrap else con)
    return con


def test_an_active_ultimate_parent_names_a_debt_holding_and_counts_it_via_parent(sets, monkeypatch):
    """#1925: a financing subsidiary's note (its own CUSIP-6 and LEI, neither a spine ticker) is named through its
    GLEIF ultimate parent's LEI, and its value is ``via_parent_usd``. Red on base: no parent map was read, so the
    subsidiary named no company and the build had no ``via_parent_usd`` column."""
    child = "C0000000000000000001"
    con = _parent_debt(
        sets, monkeypatch, [_ph("1", "Subsidiary Note", "11111A101", "100", child)], ["1"],
        [(child, MSFT_LEI, "IS_ULTIMATELY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", date(2000, 1, 1))], "pa1")
    assert con.execute(f"SELECT ticker, funds, value_usd, via_parent_usd, lines, issuer_names "
                       f"FROM {nport.DEBT}").fetchall() == [("MSFT", 1, 100.0, 100.0, 1, "Subsidiary Note")]


def test_the_ultimate_parent_beats_the_direct_parent(sets, monkeypatch):
    """#1925: a child with both an ultimate parent (MSFT) and a direct parent (AAPL) takes the ultimate parent.
    Red on base: no parent map was read, so the holding was absent and ``via_parent_usd`` did not exist."""
    child = "C0000000000000000002"
    con = _parent_debt(
        sets, monkeypatch, [_ph("1", "Holding Note", "22222A101", "200", child)], ["1"],
        [(child, MSFT_LEI, "IS_ULTIMATELY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", date(2000, 1, 1)),
         (child, AAPL_LEI, "IS_DIRECTLY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", date(2000, 1, 1))], "pa2")
    assert con.execute(f"SELECT ticker, value_usd, via_parent_usd FROM {nport.DEBT}").fetchall() == [
        ("MSFT", 200.0, 200.0)]


def test_a_direct_parent_names_a_holding_with_no_ultimate_parent(sets, monkeypatch):
    """#1925: the direct parent names a holding when no ultimate parent is recorded. Red on base: no parent map was
    read, so the holding was absent and ``via_parent_usd`` did not exist."""
    child = "C0000000000000000007"
    con = _parent_debt(
        sets, monkeypatch, [_ph("1", "Direct Note", "77777A101", "700", child)], ["1"],
        [(child, AAPL_LEI, "IS_DIRECTLY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", date(2000, 1, 1))], "pa7")
    assert con.execute(f"SELECT ticker, value_usd, via_parent_usd FROM {nport.DEBT}").fetchall() == [
        ("AAPL", 700.0, 700.0)]


def test_two_ultimate_parents_name_none(sets, monkeypatch):
    """#1925: an active control names MSFT; a child whose two ACTIVE ultimate parents are MSFT and AAPL names neither
    and its $300 stays out. Red on base: even the active control was unnamed."""
    control, child = "C0000000000000000003", "C0000000000000000004"
    con = _parent_debt(
        sets, monkeypatch,
        [_ph("1", "Control Note", "33333A101", "100", control),
         _ph("2", "Two Parents Note", "33333A102", "300", child)], ["1", "2"],
        [(control, MSFT_LEI, "IS_ULTIMATELY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", date(2000, 1, 1)),
         (child, MSFT_LEI, "IS_ULTIMATELY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", date(2000, 1, 1)),
         (child, AAPL_LEI, "IS_ULTIMATELY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", date(2000, 1, 1))], "pa3")
    assert con.execute(f"SELECT ticker, value_usd, via_parent_usd, issuer_names FROM {nport.DEBT}").fetchall() == [
        ("MSFT", 100.0, 100.0, "Control Note")]


def test_an_issuers_own_lei_ticker_keeps_the_holding_and_is_not_via_parent(sets, monkeypatch):
    """#1925: a holding whose own LEI is MSFT's (on a non-Microsoft CUSIP) stays MSFT even though MSFT's parent LEI
    is AAPL, and its $400 is not counted in ``via_parent_usd``. Red on base: ``via_parent_usd`` did not exist."""
    con = _parent_debt(
        sets, monkeypatch, [_ph("1", "Own Lei Note", "44444A101", "400", MSFT_LEI)], ["1"],
        [(MSFT_LEI, AAPL_LEI, "IS_ULTIMATELY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", date(2000, 1, 1))], "pa4")
    assert con.execute(f"SELECT ticker, value_usd, via_parent_usd FROM {nport.DEBT}").fetchall() == [
        ("MSFT", 400.0, 0.0)]


def test_an_inactive_parent_relationship_names_none(sets, monkeypatch):
    """#1925: an active control names MSFT; a child's INACTIVE ultimate parent relationship names nothing and its
    $500 stays out. Red on base: the active control was unnamed."""
    control, child = "C0000000000000000005", "C0000000000000000006"
    con = _parent_debt(
        sets, monkeypatch,
        [_ph("1", "Control Note", "55555A101", "100", control),
         _ph("2", "Inactive Note", "55555A102", "500", child)], ["1", "2"],
        [(control, MSFT_LEI, "IS_ULTIMATELY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", date(2000, 1, 1)),
         (child, MSFT_LEI, "IS_ULTIMATELY_CONSOLIDATED_BY", "INACTIVE", "ISSUED", date(2000, 1, 1))], "pa5")
    assert con.execute(f"SELECT ticker, value_usd, via_parent_usd, issuer_names FROM {nport.DEBT}").fetchall() == [
        ("MSFT", 100.0, 100.0, "Control Note")]


def test_a_parent_relationship_starting_after_the_report_names_none(sets, monkeypatch):
    """#1925: an active control started in 2000 names MSFT; a child's ultimate relationship starting 1 Aug 2026 does
    not name the 31 Jul report and its $600 stays out. Red on base: the active control was unnamed."""
    control, child = "C0000000000000000008", "C0000000000000000009"
    con = _parent_debt(
        sets, monkeypatch,
        [_ph("1", "Control Note", "66666A101", "100", control),
         _ph("2", "Future Note", "66666A102", "600", child)], ["1", "2"],
        [(control, MSFT_LEI, "IS_ULTIMATELY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", date(2000, 1, 1)),
         (child, MSFT_LEI, "IS_ULTIMATELY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", date(2026, 8, 1))], "pa6")
    assert con.execute(f"SELECT ticker, value_usd, via_parent_usd, issuer_names FROM {nport.DEBT}").fetchall() == [
        ("MSFT", 100.0, 100.0, "Control Note")]


def test_a_cusip6_ticker_beats_a_ticker_bearing_parent(sets, monkeypatch):
    """#2448: a note on Microsoft's own CUSIP-6 whose issuer LEI has AAPL as its ultimate parent stays MSFT, and its
    $800 is not via a parent: the parent joins now run on every row (equality only), so the coalesce alone keeps the
    CUSIP first."""
    child = "C0000000000000000010"
    con = _parent_debt(
        sets, monkeypatch, [_ph("1", "Microsoft Note", "594918AA1", "800", child)], ["1"],
        [(child, AAPL_LEI, "IS_ULTIMATELY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", date(2000, 1, 1))], "pa8")
    assert con.execute(f"SELECT ticker, value_usd, via_parent_usd FROM {nport.DEBT}").fetchall() == [
        ("MSFT", 800.0, 0.0)]


def test_a_parent_relationship_with_no_start_date_names_none(sets, monkeypatch):
    """#2448: an active control names MSFT; a child's ultimate relationship with a NULL start date cannot be dated
    against the report and names nothing, so its $900 stays out (as before #2447 moved the date rule out of the ON)."""
    control, child = "C0000000000000000011", "C0000000000000000012"
    con = _parent_debt(
        sets, monkeypatch,
        [_ph("1", "Control Note", "88888A101", "100", control),
         _ph("2", "Undated Note", "88888A102", "900", child)], ["1", "2"],
        [(control, MSFT_LEI, "IS_ULTIMATELY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", date(2000, 1, 1)),
         (child, MSFT_LEI, "IS_ULTIMATELY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", None)], "pa9")
    assert con.execute(f"SELECT ticker, value_usd, via_parent_usd, issuer_names FROM {nport.DEBT}").fetchall() == [
        ("MSFT", 100.0, 100.0, "Control Note")]


def test_a_parent_link_gleif_leaves_out_names_the_reports_up_to_the_day_it_was_last_seen(sets, monkeypatch):
    """#3465: GLEIF left TD Securities out of its file while the LEI moved to another issuer, and bonds of 2022 lost
    TD's name. A child the newest file leaves out keeps its last link for the 31 Jul report when it was seen on 7 Aug,
    not when it was last seen on 24 Jul; a link the newest file ends stays ended. Red on base: the $200 was out."""
    control, moved, gone, ended = (f"C00000000000000000{n}" for n in (21, 22, 23, 24))

    def link(child, status="ACTIVE"):
        return child, MSFT_LEI, "IS_ULTIMATELY_CONSOLIDATED_BY", status, "ISSUED", date(2000, 1, 1)

    _write_parent_parquet([link(gone)], day="2026-07-24")
    _write_parent_parquet([link(control), link(moved), link(ended)], day="2026-08-07")
    con = _parent_debt(
        sets, monkeypatch,
        [_ph("1", "Control Note", "99999A101", "100", control), _ph("2", "Moved Note", "99999A102", "200", moved),
         _ph("3", "Gone Note", "99999A103", "400", gone), _ph("4", "Ended Note", "99999A104", "800", ended)],
        ["1", "2", "3", "4"], [link(control), link(ended, "INACTIVE")], "pa10")
    assert con.execute(f"SELECT ticker, value_usd, via_parent_usd, issuer_names FROM {nport.DEBT}").fetchall() == [
        ("MSFT", 300.0, 300.0, "Control Note | Moved Note")]


# ── #3018: a company's debt stands under its stock, never under its listed note ─────────────────────────────────

def _stock_debt(sets, monkeypatch, spine, holds, shares=(), parents=(), undated=()):
    """``{ticker: (value_usd, via_parent_usd)}`` of one fund's one report (31 Jul 2026) with the debt lines ``holds``
    ``[(cusip, value, lei[, asset category])]``, over a spine file of ``[(ticker, cik, cusip,
    security_type, tier[, name])]``; the lines of a CUSIP in ``undated`` have a debt row and no maturity. Each of
    ``shares`` ``(cusip, lei)`` is held on three long-equity lines, which ties the LEI to the CUSIP's ticker;
    ``parents`` are
    GLEIF's ``(child, parent, kind)``."""
    path = serving.live_path("spine")
    path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(path)) as con:
        con.execute("CREATE TABLE security (ticker TEXT, cik TEXT, cusip TEXT, security_type TEXT, tier TEXT, "
                    "name TEXT)")
        con.executemany("INSERT INTO security VALUES (?, ?, ?, ?, ?, ?)", [(*r, None)[:6] for r in spine])
    debt = [_ph(f"D{i}", f"Issuer {i}", cusip, value, *rest) for i, (cusip, value, *rest) in enumerate(holds)]
    equity = [(PARENT_ACC, f"E{i}{n}", "Share", lei, "Share", cusip, "1", "NS", "USD", "10", "0.1", "Long", "EC",
               "CORP", "US") for i, (cusip, lei) in enumerate(shares) for n in range(3)]
    rows = {"SUBMISSION": [(PARENT_ACC, "28-AUG-2026", "NPORT-P", "31-DEC-2026", "31-JUL-2026")],
            "REGISTRANT": [(PARENT_ACC, "36405", "FUND ONE")],
            "FUND_REPORTED_INFO": [(PARENT_ACC, "Income One", "S000000001", "100", "100")],
            "FUND_REPORTED_HOLDING": debt + equity, "IDENTIFIERS": [],
            "DEBT_SECURITY": [(h[1], "" if h[5] in undated else "01-JUN-2030", "Fixed", "9.25", "N", "", "")
                              for h in debt]}
    sets.routes.insert(0, (FOLDER + NEW, _zip(DEBT_TABLES, rows), 200, {}))
    _run()
    if parents:
        _write_parent_parquet([(c, p, f"IS_{kind}_CONSOLIDATED_BY", "ACTIVE", "ISSUED", date(2000, 1, 1))
                               for c, p, kind in parents])
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000002848")])
    con = duckdb.connect()
    nport.DATASET.build(base.RunContext(run_id="s3018", dataset=nport.NAME), con)
    return {t: (v, via) for t, v, via in con.execute(f"SELECT ticker, value_usd, via_parent_usd FROM {nport.DEBT}"
                                                     ).fetchall()}


DTE = [("DTE", "936340", "233331107", "common", "A"), ("DTB", "936340", "233331842", "etp", "B")]
TMUS = [("TMUS", "1283699", "872590104", "common", "A"), ("TMUSI", "1283699", "87264A101", "etp", "B")]
L1, L2, L3 = "L0000000000000000001", "L0000000000000000002", "L0000000000000000003"


def test_a_companys_debt_stands_under_its_stock_not_its_listed_note(sets, monkeypatch):
    """DTE Energy's stock and its listed note DTB share the issuer number 233331. Red on base: the first ticker by the
    alphabet, DTB, took the bonds and DTE had no row."""
    assert _stock_debt(sets, monkeypatch, DTE, [("233331AA1", "100", "N/A")]) == {"DTE": (100.0, 0.0)}


def test_a_note_with_an_issuer_number_of_its_own_is_its_registrants_stock(sets, monkeypatch):
    """T-Mobile USA's bonds and the listed note TMUSI carry 87264A, TMUS carries 872590: only the SEC registrant ties
    them. Red on base: TMUSI had the bonds."""
    assert _stock_debt(sets, monkeypatch, TMUS, [("87264AAA1", "100", "N/A"), ("872590AA1", "4", "N/A")]) == {
        "TMUS": (104.0, 0.0)}


def test_two_share_classes_are_one_company_under_the_first_listed_one(sets, monkeypatch):
    """GOOG names Alphabet's bonds by the issuer number and, new, by the LEI both classes carry (red on base: the LEI
    named neither); an ordinary share over the counter (``AAOTC``) does not come before the listed ADR."""
    spine = [("GOOGL", "1652044", "02079K305", "common", "A"), ("GOOG", "1652044", "02079K107", "common", "A"),
             ("NVO", "353278", "670100205", "adr", "A"), ("AAOTC", "353278", "K72807132", "common", "C")]
    assert _stock_debt(sets, monkeypatch, spine,
                       [("02079KAA1", "100", "N/A"), ("N/A", "20", L1), ("N/A", "7", L2)],
                       [("02079K305", L1), ("02079K107", L1), ("670100205", L2), ("K72807132", L2)]) == {
        "GOOG": (120.0, 0.0), "NVO": (7.0, 0.0)}


def test_a_note_names_the_debt_only_of_an_issuer_with_no_listed_stock(sets, monkeypatch):
    """NRUC's issuer has no stock anywhere: the note names it, as before. Entergy Arkansas (EAI) has none of its own,
    but its GLEIF parent has: ETR, counted as named through a parent. Red on base: EAI had the $30."""
    spine = [("NRUC", "70502", "637432105", "etp", "B"), ("EAI", "7323", "29364D100", "etp", "B"),
             ("ETR", "65984", "29364G103", "common", "A")]
    assert _stock_debt(sets, monkeypatch, spine, [("637432AA1", "50", "N/A"), ("29364DAA1", "30", L1)],
                       [("29364G103", L2)], [(L1, L2, "ULTIMATELY")]) == {"NRUC": (50.0, 0.0), "ETR": (30.0, 30.0)}


def test_an_untyped_company_keeps_its_debt_from_its_parent_and_its_note(sets, monkeypatch):
    """A listed name the spine leaves untyped may be the stock: its bonds stay with it and not with its GLEIF parent
    (XYZ), and it comes before its own note, whatever the alphabet says (red on base: ``BNOTE`` had the $5). An untyped
    line over the counter stands for no company: the subsidiary's bonds go to its parent."""
    spine = [("XYZ", "1", "111111100", "unknown", "A"), ("PAR", "2", "222222200", "common", "A"),
             ("CSTK", "3", "333333300", None, "A"), ("BNOTE", "3", "333333400", "etp", "B"),
             ("SUBN", "4", "444444400", "etp", "B"), ("SUBPF", "4", "555555500", "unknown", "C")]
    assert _stock_debt(sets, monkeypatch, spine, [("111111AA1", "30", L1), ("333333AA1", "5", "N/A"),
                                                  ("444444AA1", "7", L3)],
                       [("222222200", L2)], [(L1, L2, "ULTIMATELY"), (L3, L2, "ULTIMATELY")]
                       ) == {"XYZ": (30.0, 0.0), "CSTK": (5.0, 0.0), "PAR": (7.0, 7.0)}


def test_an_ultimate_parent_two_tickers_carry_does_not_take_a_direct_parents_name(sets, monkeypatch):
    """The LEI of a stock and its preferred (``ULT``, ``ULT-PA``) named nothing before #3018, so the listed direct
    parent ``DIR`` named its subsidiary's note: it still does. With no other parent, ``ULT`` now names it."""
    spine = [("ULT", "1", "111111100", "common", "A"), ("ULT-PA", "1", "111111209", "preferred", "B"),
             ("DIR", "2", "222222200", "common", "A")]
    assert _stock_debt(sets, monkeypatch, spine, [("N/A", "40", L3), ("N/A", "2", "L0000000000000000004")],
                       [("111111100", L1), ("111111209", L1), ("222222200", L2)],
                       [(L3, L1, "ULTIMATELY"), (L3, L2, "DIRECTLY"), ("L0000000000000000004", L1, "ULTIMATELY")]
                       ) == {"DIR": (40.0, 40.0), "ULT": (2.0, 2.0)}


def test_a_line_over_the_counter_is_the_companys_listed_stock(sets, monkeypatch):
    """HSBC's bonds on the issuer number of its two lines over the counter stand under the listed HSBC, in one row. Red
    on base: two rows. A company with two classes and none listed keeps its own ticker, and not its parent's."""
    spine = [("HSBC", "1089113", "404280406", "adr", "A"), ("HBCYF", "1089113", "G4634U169", "common", "C"),
             ("HBCYG", "1089113", "G4634U201", "common", "C"), ("PAR", "2", "222222200", "common", "A"),
             ("OTCA", "5", "555555500", "common", "C"), ("OTCB", "5", "555555609", "common", "C")]
    assert _stock_debt(sets, monkeypatch, spine, [("404280AA1", "100", "N/A"), ("G4634UAA1", "6", "N/A"),
                                                  ("555555AA1", "3", L1)],
                       [("222222200", L2)], [(L1, L2, "ULTIMATELY")]) == {"HSBC": (106.0, 0.0), "OTCA": (3.0, 0.0)}


def test_a_share_and_an_adr_over_the_counter_are_one_company(sets, monkeypatch):
    """#3155: Nissan has no listed line, so its bonds stood under NSANF and NSANY; now under the first by ticker."""
    spine = [("NSANY", "800937", "654744408", "adr", "C"), ("NSANF", "800937", "J57160129", "common", "C")]
    assert _stock_debt(sets, monkeypatch, spine, [("654744AA1", "100", "N/A"), ("J57160AA1", "20", "N/A"),
                                                  ("N/A", "3", L1)], [("654744408", L1)]) == {"NSANF": (123.0, 0.0)}


def test_a_share_with_an_empty_debt_row_is_not_debt(sets, monkeypatch):
    """#3104: up to the 2024q1 set Empower's funds wrote a debt row with no maturity for every stock they held, $22-69bn
    a quarter. An equity-linked note (a share by category, with a maturity) and a bond with no maturity stay."""
    spine = [("AAA", "1", "111111100", "common", "A")]
    assert _stock_debt(sets, monkeypatch, spine,
                       [("111111100", "500", "N/A", "EC"), ("111111AA1", "10", "N/A", "EC"), ("111111AB9", "3", "N/A")],
                       undated=("111111100", "111111AB9")) == {"AAA": (13.0, 0.0)}


def test_an_lei_of_another_company_on_a_tickers_shares_names_no_debt(sets, monkeypatch):
    """#3155: the funds wrote Landsea Homes' LEI on the shares of LFAC, a new shell, and its bonds stood under LFAC. The
    LEI stays where one thing ties it to the ticker: GLEIF lists an ISIN with its issuer number (OLDN, renamed), GLEIF's
    name fits (FITG), or the name on its bonds does (FITB, whose GLEIF name is an old one). A company's one-word name
    fits a longer one that holds it (#3171: QXO, whose bonds are QXO Building Products'), and a translated name fits by
    its first word (#3460: IRSA), but never by an initial (AOSX)."""
    l4, l5, l6, l7 = ("L000000000000000000" + n for n in "4567")
    folder = gleif.parquet_dir() / "date=2026-12-03"
    folder.mkdir(parents=True)
    rows = ", ".join(f"('{isin}', '{lei}', '{name}')" for isin, lei, name in [
        ("US51509P1030", L1, "LANDSEA HOMES CORPORATION"), ("US2222221009", L2, "FORMER NAME INC"),
        ("US9999991009", L3, "GAMMA FOODS INC"), ("US8888881009", l4, "EARLIER NAME INC"),
        ("US7777771009", l5, "ONEWORD BUILDING PRODUCTS, INC."),
        ("USP666661009", l6, "TRSA INVERSIONES Y REPRESENTACIONES SA"),
        ("USP777771009", l7, "OTRA EMPRESA S.A.")])
    duckdb.sql(f"COPY (SELECT * FROM (VALUES {rows}) t(isin, lei, legal_name)) TO "
               f"'{folder / 'part-0.parquet'}' (FORMAT parquet)")
    spine = [("LFAC", "1", "111111100", "common", "A", "Leapfrog Acquisition Corp"),
             ("OLDN", "2", "222222100", "common", "A", "Present Name Corp"),
             ("FITG", "3", "333333100", "common", "A", "Gamma Foods"),
             ("FITB", "4", "444444100", "common", "A", "Issuer 3 Trading"),
             ("ONEW", "5", "555555100", "common", "A", "Oneword, Inc."),
             ("TRSA", "6", "666666100", "adr", "A", "TRSA INVESTMENTS & REPRESENTATIONS INC"),
             ("AOSX", "7", "777777100", "common", "A", "A. O. Smithson Corp")]
    assert _stock_debt(sets, monkeypatch, spine, [("N/A", "100", L1), ("N/A", "20", L2), ("N/A", "3", L3),
                                                  ("N/A", "4", l4), ("N/A", "6", l5), ("N/A", "7", l6),
                                                  ("N/A", "8", l7)],
                       [("111111100", L1), ("222222100", L2), ("333333100", L3), ("444444100", l4),
                        ("555555100", l5), ("666666100", l6), ("777777100", l7)]) == {
        "OLDN": (20.0, 0.0), "FITG": (3.0, 0.0), "FITB": (4.0, 0.0), "ONEW": (6.0, 0.0), "TRSA": (7.0, 0.0)}


def test_a_mortgage_backed_security_is_not_the_companys_debt(sets, monkeypatch):
    """A claim on a pool of loans (``ABS-MBS``) counts for no company, by its own number, its LEI or its parent; another
    securitised line (a card or car loan trust) and one with no category stay."""
    spine = [("BNK", "1", "111111100", "common", "A")]
    assert _stock_debt(sets, monkeypatch, spine,
                       [("111111AA1", "10", "N/A"), ("111111AB9", "500", "N/A", "ABS-MBS"),
                        ("N/A", "600", L1, "ABS-MBS"), ("N/A", "700", L2, "ABS-MBS"), ("N/A", "4", L2, "ABS-O"),
                        ("111111AC7", "1", "N/A", "")],
                       [("111111100", L1)], [(L2, L1, "ULTIMATELY")]) == {"BNK": (15.0, 4.0)}


def test_debt_is_not_named_after_another_registrants_stock(sets, monkeypatch):
    """An LEI the funds report on the shares of two registrants names neither, and a note whose registrant has no stock
    does not borrow one from a note beside it: its bonds keep the note's ticker."""
    spine = [("AAA", "1", "111111100", "common", "A"), ("BBB", "2", "222222200", "common", "A"),
             ("NNA", "3", "333333300", "etp", "B"), ("NNB", "1", "333333400", "etp", "B")]
    assert _stock_debt(sets, monkeypatch, spine,
                       [("N/A", "9", L3), ("333333AA1", "5", "N/A"), ("111111AA1", "1", "N/A")],
                       [("111111100", L3), ("222222200", L3)]) == {"NNA": (5.0, 0.0), "AAA": (1.0, 0.0)}


class _Explaining:
    """The build's connection, which EXPLAINs every ``INSERT`` with a ``LEFT JOIN`` before it runs it (#2448)."""

    def __init__(self, con):
        self._con, self.plans = con, {}

    def execute(self, sql, *args, **kwargs):
        if isinstance(sql, str) and sql.lstrip().upper().startswith("INSERT INTO") and "LEFT JOIN" in sql.upper():
            rows = self._con.execute("EXPLAIN " + sql, *args, **kwargs).fetchall()
            self.plans.setdefault(sql.split()[2], []).append("\n".join(str(r[-1]) for r in rows))
        return self._con.execute(sql, *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._con, name)


def test_no_n_port_left_join_is_planned_as_a_nested_loop(sets, monkeypatch):
    """#2448: a condition on another table's column in a LEFT JOIN's ON (``c.ticker IS NULL AND ...``) makes DuckDB
    plan a BLOCKWISE_NL_JOIN, which stalled the 17 Dec deploy build (#2447 fixed the debt query). Every N-PORT
    insert with a LEFT JOIN is planned with no nested loop. Red on base: the ETF, mutual-fund and history
    queries still carried the pattern (a BLOCKWISE_NL_JOIN even with an empty ``_np_isin``)."""
    seen = []

    def wrap(con):
        seen.append(_Explaining(con))
        return seen[-1]
    child = "C0000000000000000013"
    _parent_debt(sets, monkeypatch, [_ph("1", "Subsidiary Note", "11111A101", "100", child)], ["1"],
                 [(child, MSFT_LEI, "IS_ULTIMATELY_CONSOLIDATED_BY", "ACTIVE", "ISSUED", date(2000, 1, 1))], "pa10",
                 wrap)
    plans = seen[0].plans
    # the swap table is built only from a set with swaps (this fixture has none): its join is the same form
    assert {nport.TABLE, nport.HISTORY, nport.MF, nport.DEBT} <= set(plans)
    looped = sorted(t for t, ps in plans.items() if any("BLOCKWISE_NL_JOIN" in p for p in ps))
    assert looped == []


# ── #1679: the mutual funds' side of a stock (avo, 6 Dec 2026 "1678 ve 1679 başlasın") ───────────────────────────

def _mf_rows() -> dict:
    """Five series, each one report holding Microsoft: S1 an index fund on two lines, S2 an active fund, S3 a spine
    ETF, S4 a money market fund by N-CEN, S5 no N-CEN row with a report a year older than the newest (stale), S6
    no N-CEN row and current. S2 also holds a bond and a short, which stay out."""
    acc = {s: f"000000{s}-26-000001" for s in range(1, 7)}
    sub_day = {1: "31-JUL-2026", 2: "30-JUN-2026", 3: "31-JUL-2026", 4: "31-JUL-2026", 5: "31-JUL-2025",
               6: "30-JUN-2026"}

    def h(s, hid, shares, value, profile="Long", cat="EC"):
        return (acc[s], hid, "Microsoft Corp", "N/A", "Microsoft Corp", "594918104", shares, "NS", "USD", value,
                "1.0", profile, cat, "CORP", "US")
    return {"SUBMISSION": [(acc[s], "20-AUG-2026", "NPORT-P", "31-DEC-2026", sub_day[s]) for s in acc],
            "REGISTRANT": [(acc[s], str(s), f"TRUST {s}") for s in acc],
            "FUND_REPORTED_INFO": [(acc[s], f"Fund {s}", f"S00000000{s}", "100", "100") for s in acc],
            "FUND_REPORTED_HOLDING": [h(1, "1", "10", "4000"), h(1, "2", "5", "2000"), h(2, "3", "7", "2800"),
                                      h(2, "4", "9", "900", cat="DBT"), h(2, "5", "3", "1200", profile="Short"),
                                      h(3, "6", "50", "20000"), h(4, "7", "1", "400"), h(5, "8", "2", "800"),
                                      h(6, "9", "4", "1600")],
            "IDENTIFIERS": []}


def _mf_ncen() -> None:
    folder = ncen.parquet_dir() / "quarter=2026q3"
    folder.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("CREATE TABLE t (series_id TEXT, ticker TEXT, is_etf BOOLEAN, is_index BOOLEAN, "
                "is_money_market BOOLEAN, is_fund_of_fund BOOLEAN, filing_date DATE, accession TEXT)")
    con.executemany("INSERT INTO t VALUES (?, ?, ?, ?, ?, ?, DATE '2026-03-01', ?)", [
        ("S000000001", None, False, True, False, False, "n1"), ("S000000002", None, False, False, False, False, "n2"),
        ("S000000003", "GRW", True, True, False, False, "n3"), ("S000000004", None, False, False, True, False, "n4")])
    con.execute(f"COPY t TO '{folder / 'part-0.parquet'}' (FORMAT parquet)")
    con.close()


def test_mutual_funds_are_served_by_kind_without_etfs_money_market_or_stale_reports(sets, monkeypatch):
    sets.routes.insert(0, (FOLDER + NEW, _zip(TABLES, _mf_rows()), 200, {}))
    _run()
    _mf_ncen()
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("GRW", "S000000003")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})
    con = duckdb.connect()
    counts = nport.DATASET.build(base.RunContext(run_id="m1", dataset=nport.NAME), con)
    assert con.execute(f"SELECT series_id, kind, ticker, shares, value_usd, lines FROM {nport.MF} "
                       f"ORDER BY series_id").fetchall() == [
        ("S000000001", "index", "MSFT", 15.0, 6000.0, 2), ("S000000002", "active", "MSFT", 7.0, 2800.0, 1),
        ("S000000006", "unknown", "MSFT", 4.0, 1600.0, 1)]
    assert con.execute(f"SELECT ticker, kind, funds, shares, value_usd FROM {nport.MF_TICKER}").fetchall() == [
        ("MSFT", "active", 1, 7.0, 2800.0), ("MSFT", "index", 1, 15.0, 6000.0), ("MSFT", "unknown", 1, 4.0, 1600.0)]
    assert counts[nport.MF] == 3 and counts[nport.MF_TICKER] == 3
    assert {nport.MF, nport.MF_TICKER} <= set(nport.DATASET.tables)


# ── C7: the older quarters (avo, 22 Nov 2026) ──────────────────────────────────────────────────────────────────

def _backfill(start, end=date(2026, 11, 22)) -> base.RunContext:
    ctx = base.RunContext(run_id="h1", dataset=nport.NAME, sleep=lambda s: None)
    nport.DATASET.backfill(ctx, start, end)
    return ctx


def _asked(sets) -> list[str]:
    return [str(r.url).rsplit("/", 1)[1] for r in sets.calls(FOLDER)]


def test_a_backfill_with_a_first_day_takes_every_quarter_that_reaches_it_oldest_first(sets):
    """C7: before this a backfill was the daily rule and the older quarters could not be asked at all."""
    ctx = _backfill(date(2026, 4, 1))
    assert _asked(sets) == [OLD, NEW]                       # oldest first, so a stopped run leaves a run of history
    assert nport.typed(OLD) and nport.typed(NEW)
    assert (nport.parquet_dir() / "quarter=2026q2" / "holdings.parquet").exists()
    assert any("2 listed quarter(s)" in n and "2 to go" in n for n in ctx.notes)


def test_a_quarter_whose_window_ends_before_the_first_day_is_not_asked(sets):
    ctx = _backfill(date(2026, 7, 1))
    assert _asked(sets) == [NEW] and not nport.typed(OLD)
    assert any("1 listed quarter(s)" in n for n in ctx.notes)


def test_only_a_first_day_asks_for_history_and_without_one_it_is_the_newest_quarter(sets):
    """Decision G (avo, 16 Nov 2026) is unchanged: only ``--from`` asks for history.

    The contrast is the rule, so both halves stand in one test: without a first day the run is the newest listed
    quarter, and the same dataset with one then takes the older quarter. The first half alone passes on the
    merge-base and would prove nothing about this change (``scripts/red_on_base.py``), because it is exactly the
    base's behaviour; the second half is what C7 adds.
    """
    nport.DATASET.backfill(base.RunContext(run_id="h0", dataset=nport.NAME, sleep=lambda s: None),
                           None, date(2026, 11, 22))
    assert _asked(sets) == [NEW]
    sets.requests.clear()
    _backfill(date(2026, 4, 1))
    assert _asked(sets) == [OLD]                             # NEW is held and typed, so only the older one is asked


def test_a_quarter_already_typed_is_not_asked_again_so_a_stopped_run_resumes(sets):
    _run()                                                   # 2026q3 held and typed
    sets.requests.clear()
    ctx = _backfill(date(2026, 4, 1))
    assert _asked(sets) == [OLD]
    assert any("1 already typed" in n for n in ctx.notes)


def test_at_most_a_runs_worth_of_quarters_and_the_note_says_how_many_are_left(sets, monkeypatch):
    monkeypatch.setattr(nport, "MAX_SETS_PER_RUN", 1)
    ctx = _backfill(date(2026, 4, 1))
    assert _asked(sets) == [OLD]
    assert any("1 quarter(s) left" in n for n in ctx.notes)


def test_a_full_disk_stops_the_run_before_the_download_and_keeps_what_is_held(sets, monkeypatch):
    """12 GB of raw zip must not fill the disk: a quarter is asked only while the raw disk keeps room for it."""
    monkeypatch.setattr(nport.shutil, "disk_usage",
                        lambda p: SimpleNamespace(total=0, used=0, free=nport.MIN_FREE_SETS - 1))
    ctx = _backfill(date(2026, 4, 1))
    assert _asked(sets) == [] and not nport.typed(OLD)
    assert any("stopped before" in n for n in ctx.notes)
    assert [k for k, _ in _issues()] == ["no_space"]


def test_room_for_a_quarter_lets_the_run_go_on(sets, monkeypatch):
    monkeypatch.setattr(nport.shutil, "disk_usage",
                        lambda p: SimpleNamespace(total=0, used=0, free=nport.MIN_FREE_SETS))
    _backfill(date(2026, 4, 1))
    assert _asked(sets) == [OLD, NEW] and not _issues()


# ── #1441: long equity only, and every quarter in the history table (avo, 22 Nov 2026) ─────────────────────────────

def _holding(acc, hid, name, cusip, shares, value, pct, profile="Long", cat="EC", country="US"):
    return (acc, hid, name, "", name, cusip, shares, "NS", "USD", value, pct, profile, cat, "CORP", country)


Q3 = {**ROWS, "FUND_REPORTED_HOLDING": [
    _holding("0000001-26-000001", "11", "Microsoft Corp", "594918104", "100", "40000", "4.04"),
    _holding("0000001-26-000001", "21", "Microsoft Corp", "594918104", "50", "20000", "2.0", profile="Short"),
    _holding("0000001-26-000001", "22", "Microsoft Corp", "594918104", "9", "900", "0.1", cat="DBT"),
    _holding("0000001-26-000001", "23", "Banco Santander SA", "N/A", "212710002", "3000", "0.47", country="ES"),
    _holding("0000001-26-000001", "24", "Banco Santander SA", "N/A", "4", "1", "0.0", country="ES"),
    _holding("0000001-26-000001", "25", "Anthropic PBC Series G", "N/A", "10", "109", "0.01")],
    "IDENTIFIERS": [("11", "US5949181045", "MSFT"), ("23", "ES0113900J37", ""), ("24", "ES0113900J37", "")]}
Q2 = {**ROWS,
      "SUBMISSION": [("0000001-26-000002", "28-MAY-2026", "NPORT-P", "31-DEC-2026", "31-MAR-2026")],
      "FUND_REPORTED_INFO": [("0000001-26-000002", "Vanguard Total Stock Market", "S000002848", "900", "890")],
      "FUND_REPORTED_HOLDING": [_holding("0000001-26-000002", "31", "Microsoft Corp", "594918104", "90", "35000",
                                         "3.9")],
      "IDENTIFIERS": [("31", "US5949181045", "MSFT")]}


@pytest.fixture
def two_quarters(sets, monkeypatch):
    sets.routes.insert(0, (FOLDER + NEW, _zip(TABLES, Q3), 200, {}))
    sets.routes.insert(0, (FOLDER + OLD, _zip(TABLES, Q2), 200, {}))
    _backfill(date(2026, 1, 1))
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})
    con = duckdb.connect()
    ctx = base.RunContext(run_id="b3", dataset=nport.NAME)
    return ctx, con, nport.DATASET.build(ctx, con)


def test_the_served_table_keeps_long_equity_only(two_quarters):
    """A short and a bond line of a spine CUSIP were served as holdings (~3,950 rows on 22 Nov 2026)."""
    _ctx, con, counts = two_quarters
    assert con.execute(f"SELECT ticker, balance, asset_cat FROM {nport.TABLE}").fetchall() == [("MSFT", 100.0, "EC")]
    assert counts[nport.TABLE] == 1


def test_the_history_keeps_every_quarter_and_every_long_equity_holding_one_row_each(two_quarters):
    """#1441: every typed quarter; a foreign or private holding is kept by its ISIN or name with no ticker, and the
    lines of one security are summed (VXUS reports Banco Santander twice)."""
    ctx, con, counts = two_quarters
    rows = con.execute(f"SELECT quarter, ticker, cusip, isin, issuer_name, country, balance, currency_value, lines "
                       f"FROM {nport.HISTORY} ORDER BY quarter, currency_value DESC").fetchall()
    assert rows == [
        ("2026q2", "MSFT", "594918104", "US5949181045", "Microsoft Corp", "US", 90.0, 35000.0, 1),
        ("2026q3", "MSFT", "594918104", "US5949181045", "Microsoft Corp", "US", 100.0, 40000.0, 1),
        ("2026q3", None, None, "ES0113900J37", "Banco Santander SA", "ES", 212710006.0, 3001.0, 2),
        ("2026q3", None, None, None, "Anthropic PBC Series G", "US", 10.0, 109.0, 1)]
    assert counts[nport.HISTORY] == 4
    assert any("4 holdings over 2 quarters (2 without a spine ticker)" in n for n in ctx.notes)


def test_the_history_names_a_holding_after_the_cusips_owner_at_the_report_date(sets, monkeypatch):
    """#1559: the history was named from an undated map, so a 2019q4 holding carried today's owner's ticker
    (``29476L107`` was served as VMRK back to 2019q4). The owner at the report date names it instead."""
    sets.routes.insert(0, (FOLDER + NEW, _zip(TABLES, Q3), 200, {}))
    sets.routes.insert(0, (FOLDER + OLD, _zip(TABLES, Q2), 200, {}))
    _backfill(date(2026, 1, 1))
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})
    monkeypatch.setattr(common, "spine_cusip_history", lambda: [
        {"cusip": "594918104", "ticker": "OLDCO", "valid_from": date(2019, 1, 1), "valid_to": date(2026, 5, 1)},
        {"cusip": "594918104", "ticker": "MSFT", "valid_from": date(2026, 5, 1), "valid_to": None}])
    con = duckdb.connect()
    ctx = base.RunContext(run_id="b4", dataset=nport.NAME)
    nport.DATASET.build(ctx, con)
    # Q2's report ends 31-Mar-2026, inside OLDCO's period; Q3's ends 30-Jun-2026, after the change.
    assert con.execute(f"SELECT quarter, report_date, ticker FROM {nport.HISTORY} WHERE cusip = '594918104' "
                       f"ORDER BY quarter").fetchall() == [("2026q2", date(2026, 3, 31), "OLDCO"),
                                                           ("2026q3", date(2026, 6, 30), "MSFT")]
    # the newest-quarter table is named from today's owner on purpose (it serves the newest quarter only)
    assert con.execute(f"SELECT ticker FROM {nport.TABLE}").fetchall() == [("MSFT",)]


def test_the_newest_table_keeps_a_holding_under_a_cusip_its_owner_changed_after_the_report(sets, monkeypatch):
    """#1831: Exxon's CUSIP moved 30231G102 -> 30233Q108 on 2 Jul 2026, after the funds' 30 Jun reports, so the
    newest table (named from today's CUSIPs only) dropped XOM from 303 series while the history kept it. The
    owner at the report date names it when today's map does not."""
    sets.routes.insert(0, (FOLDER + NEW, _zip(TABLES, Q3), 200, {}))
    sets.routes.insert(0, (FOLDER + OLD, _zip(TABLES, Q2), 200, {}))
    _backfill(date(2026, 1, 1))
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918999": "MSFT"})
    monkeypatch.setattr(common, "spine_cusip_history", lambda: [
        {"cusip": "594918104", "ticker": "MSFT", "valid_from": date(1999, 1, 1), "valid_to": date(2026, 7, 2)},
        {"cusip": "594918999", "ticker": "MSFT", "valid_from": date(2026, 7, 2), "valid_to": None}])
    con = duckdb.connect()
    nport.DATASET.build(base.RunContext(run_id="b1831", dataset=nport.NAME), con)
    assert con.execute(f"SELECT ticker, cusip, balance FROM {nport.TABLE}").fetchall() == [
        ("MSFT", "594918104", 100.0)]


def _build_with_isins(sets, monkeypatch, isin_rows, run_id):
    """A two-quarter build whose only spine ISIN items are ``isin_rows`` (``common.spine_isin_history``'s shape)."""
    sets.routes.insert(0, (FOLDER + NEW, _zip(TABLES, Q3), 200, {}))
    sets.routes.insert(0, (FOLDER + OLD, _zip(TABLES, Q2), 200, {}))
    _backfill(date(2026, 1, 1))
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})
    monkeypatch.setattr(common, "spine_isin_history", lambda: list(isin_rows))
    con = duckdb.connect()
    ctx = base.RunContext(run_id=run_id, dataset=nport.NAME)
    nport.DATASET.build(ctx, con)
    return con


def test_overlapping_isin_periods_of_one_ticker_do_not_double_a_cusip_named_holding(sets, monkeypatch):
    """#2448 (Fable plan read): ``spine_isin_history`` keeps two overlapping periods of the same ISIN and ticker. The
    ISIN join of the history runs only where the CUSIP names nothing (the rule is in the join key), so a holding the
    CUSIP names (MSFT, reported with US5949181045) is one line, not two. Red on a form that joins every row."""
    con = _build_with_isins(sets, monkeypatch, [
        {"isin": "US5949181045", "ticker": "MSFT", "valid_from": date(2019, 1, 1), "valid_to": date(9999, 12, 31)},
        {"isin": "US5949181045", "ticker": "MSFT", "valid_from": date(2020, 1, 1), "valid_to": date(9999, 12, 31)}],
        "b2448")
    rows = con.execute(f"SELECT quarter, lines FROM {nport.HISTORY} WHERE ticker = 'MSFT' ORDER BY quarter").fetchall()
    assert rows and all(lines == 1 for _, lines in rows)


def test_a_holding_reported_with_no_cusip_is_named_by_its_compustat_isin(sets, monkeypatch):
    """#1564, avo 26 Nov 2026: a foreign issuer that trades in the US has no spine ISIN, because the spine derives
    one from the CUSIP and a CINS cannot be turned into a real ISIN. The fund reports the real ISIN and no CUSIP
    (Accenture as IE00B4BNMY34, $191bn of ETF rows), so the holding was dropped from the served table and reached
    the history with no ticker. Compustat's own ISIN item names it."""
    con = _build_with_isins(sets, monkeypatch, [
        {"isin": "ES0113900J37", "ticker": "SAN", "valid_from": date(2019, 1, 1),
         "valid_to": date(9999, 12, 31)}], "b5")
    # Served table: the ISIN-only holding is kept and named, beside the CUSIP-named one. One row per reported line,
    # not per holding -- the fund lists Banco Santander twice (212,710,002 and 4 shares); only the history sums them.
    assert con.execute(f"SELECT ticker, count(*), count(cusip) FROM {nport.TABLE} GROUP BY ticker "
                       f"ORDER BY ticker").fetchall() == [("MSFT", 1, 1), ("SAN", 2, 0)]
    # history: the same holding, named in the quarter it is reported
    assert con.execute(f"SELECT ticker FROM {nport.HISTORY} WHERE isin = 'ES0113900J37'").fetchall() == [("SAN",)]


def test_an_isin_period_that_ended_before_the_report_date_does_not_name_the_holding(sets, monkeypatch):
    """The ISIN leg is dated for the reason #1559 gave on the CUSIP side: 4,558 securities changed ISIN at least
    once (Medtronic was US5850551061 until 2015-01-26), so an item out of force must name nothing."""
    con = _build_with_isins(sets, monkeypatch, [
        {"isin": "ES0113900J37", "ticker": "OLDSAN", "valid_from": date(2019, 1, 1),
         "valid_to": date(2026, 5, 1)}], "b6")
    assert con.execute(f"SELECT ticker FROM {nport.TABLE}").fetchall() == [("MSFT",)]
    assert con.execute(f"SELECT ticker FROM {nport.HISTORY} WHERE isin = 'ES0113900J37'").fetchall() == [(None,)]


def test_a_holding_reported_with_a_cusip_the_spine_does_not_hold_is_named_by_its_isin(sets, monkeypatch):
    """#1560, measured 7 Dec 2026: the ISIN leg ran only where the fund reported no CUSIP, so a holding reported
    with a CUSIP the spine does not hold (an ADR line, a CINS) stayed unnamed although Compustat's ISIN item names
    it: 811 rows, $8.5bn of 2026q3. The ISIN now names it wherever the CUSIP names no ticker; both lines of the
    holding still make one history row."""
    q3 = {**Q3, "FUND_REPORTED_HOLDING": [
        h if h[1] not in ("23", "24") else (*h[:5], "05964H105", *h[6:]) for h in Q3["FUND_REPORTED_HOLDING"]]}
    sets.routes.insert(0, (FOLDER + NEW, _zip(TABLES, q3), 200, {}))
    sets.routes.insert(0, (FOLDER + OLD, _zip(TABLES, Q2), 200, {}))
    _backfill(date(2026, 1, 1))
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})
    monkeypatch.setattr(common, "spine_isin_history", lambda: [
        {"isin": "ES0113900J37", "ticker": "SAN", "valid_from": date(2019, 1, 1), "valid_to": date(9999, 12, 31)}])
    con = duckdb.connect()
    nport.DATASET.build(base.RunContext(run_id="b1560", dataset=nport.NAME), con)
    assert con.execute(f"SELECT ticker, count(*), min(cusip) FROM {nport.TABLE} GROUP BY ticker "
                       f"ORDER BY ticker").fetchall() == [("MSFT", 1, "594918104"), ("SAN", 2, "05964H105")]
    assert con.execute(f"SELECT ticker, cusip, isin, lines FROM {nport.HISTORY} "
                       f"WHERE cusip = '05964H105'").fetchall() == [("SAN", "05964H105", "ES0113900J37", 2)]


def test_a_cusip_the_spine_holds_is_not_renamed_by_the_isin(sets, monkeypatch):
    """The ISIN only fills a gap: a CUSIP the spine names keeps its ticker even when an ISIN item says otherwise."""
    con = _build_with_isins(sets, monkeypatch, [
        {"isin": "US5949181045", "ticker": "NOTMSFT", "valid_from": date(2019, 1, 1),
         "valid_to": date(9999, 12, 31)}], "b1560b")
    assert con.execute(f"SELECT DISTINCT ticker FROM {nport.TABLE}").fetchall() == [("MSFT",)]
    assert con.execute(f"SELECT DISTINCT ticker FROM {nport.HISTORY} WHERE cusip = '594918104'").fetchall() == [
        ("MSFT",)]


def test_the_isin_periods_are_the_spines_own_history_named_through_gvkey_and_iid():
    """#1570: the ISIN periods come from the spine's ``security_history`` as the CUSIP ones do, half-open; a row with
    no ticker takes the spine ticker of its ``(gvkey, iid)``, and a period two tickers claim names neither (an ANTI
    JOIN: DuckDB 1.5.5's correlated NOT EXISTS let both through)."""
    src = "wrds/sec_idhist"
    ox.make_spine(tickers=("ACN", "MDT", "AAA", "BBB"), history=(
        ("ACN", "isin", "IE00B4BNMY34", date(2009, 9, 1), None, "143357", "01", src),
        (None, "isin", "IE00BTN1Y115", date(2015, 1, 27), None, "007257", "01", src),
        (None, "isin", "US0000000001", date(2015, 1, 1), None, "999999", "01", src),
        ("AAA", "isin", "US1111111111", date(2020, 1, 1), date(2021, 1, 1), "1", "01", src),
        ("BBB", "isin", "US1111111111", date(2020, 6, 1), None, "2", "01", src),
        ("ACN", "cusip", "G1151C101", date(2009, 9, 1), None, "143357", "01", src)))
    with duckdb.connect(str(serving.live_path("spine"))) as con:
        con.execute("UPDATE security SET gvkey = '007257', iid = '01' WHERE ticker = 'MDT'")
    assert sorted(common.spine_isin_history(), key=lambda r: r["isin"]) == [
        {"isin": "IE00B4BNMY34", "ticker": "ACN", "valid_from": date(2009, 9, 1), "valid_to": date(9999, 12, 31)},
        {"isin": "IE00BTN1Y115", "ticker": "MDT", "valid_from": date(2015, 1, 27), "valid_to": date(9999, 12, 31)}]
    serving.live_path("spine").unlink()
    ox.make_spine()                                                   # a spine built before its history table
    assert common.spine_isin_history() is None



def test_a_cusip_period_two_companies_claim_names_neither_but_a_cross_listing_keeps_its_name():
    """#1611: the CUSIP guard is an ANTI JOIN (DuckDB 1.5.5's correlated NOT EXISTS dropped nothing). A rival is another
    ticker, or a row with no ticker of another company; Compustat's cross-listing of the same security (same gvkey,
    iid ``01C``, no ticker) is not one, so AEM keeps its name."""
    src = "wrds/sec_idhist"
    ox.make_spine(tickers=("AEM", "AAA", "BBB", "CCC"), history=(
        ("AEM", "cusip", "008474108", date(2000, 1, 1), None, "001186", "01", src),
        (None, "cusip", "008474108", date(2000, 1, 1), None, "001186", "01C", src),
        ("AAA", "cusip", "111111111", date(2020, 1, 1), date(2021, 1, 1), "1", "01", src),
        ("BBB", "cusip", "111111111", date(2020, 6, 1), None, "2", "01", src),
        ("CCC", "cusip", "222222222", date(2020, 1, 1), None, "3", "01", src),
        (None, "cusip", "222222222", date(2020, 6, 1), None, "4", "01", src)))
    assert common.spine_cusip_history() == [
        {"cusip": "008474108", "ticker": "AEM", "valid_from": date(2000, 1, 1), "valid_to": date(9999, 12, 31)}]

def test_the_check_counts_a_change_in_the_history_too(two_quarters):
    """Grok xReview 22 Nov 2026: a live file whose served table matches but which has no history read as
    "unchanged", so a build that changes only the history was not seen."""
    from revenuechaser.rcdata import serving
    ctx, con, _ = two_quarters
    path = serving.live_path("ownership")
    path.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"ATTACH '{path}' AS live_w")
    con.execute(f"CREATE TABLE live_w.{nport.TABLE} AS SELECT * FROM {nport.TABLE}")
    con.execute("DETACH live_w")
    got = nport.DATASET.check(ctx, con)
    assert (got["result"], got["added"], got["removed"], got["rows"]) == ("changed", 4, 0, 5)


def test_the_history_reader_names_a_cusip_by_the_13f_map_of_the_reports_quarter(two_quarters):
    """N-PORT and 13F name a CUSIP alike: the 13F map of the report's quarter wins over the spine's current owner
    (the spine holds XOM under another CUSIP than the funds report, #1444)."""
    from revenuechaser.rcdata import read, serving
    _ctx, con, _ = two_quarters
    path = serving.live_path("ownership")
    path.parent.mkdir(parents=True, exist_ok=True)
    live = duckdb.connect(str(path))
    try:
        live.execute(ox.CUSIP_MAP_DDL)
        live.execute("INSERT INTO sec13f_cusip_map (cusip, period, ticker, map_source) "
                     "VALUES ('594918104', DATE '2026-03-31', 'MSFTQ1', 'wrds/sec_idhist')")
        cols = ", ".join(f"{c} {t}" for c, t in nport.HISTORY_SERVED)
        live.execute(f"CREATE TABLE {nport.HISTORY} ({cols})")
        live.executemany(f"INSERT INTO {nport.HISTORY} VALUES ({', '.join('?' * len(nport.HISTORY_SERVED))})",
                         con.execute(f"SELECT * FROM {nport.HISTORY}").fetchall())
    finally:
        live.close()
    got = [(r["quarter"], r["ticker"], r["ticker_source"], r["name"], r["lines"])
           for r in read.etf_holdings_history("vti", ["2026Q3", "2026q2"])]
    assert got == [("2026q3", "MSFT", "spine", "Microsoft Corp", 1),
                   ("2026q3", None, None, "Banco Santander SA", 2),
                   ("2026q3", None, None, "Anthropic PBC Series G", 1),
                   ("2026q2", "MSFTQ1", "13f", "Microsoft Corp", 1)]
    assert [(q["quarter"], q["holdings"], q["no_ticker"]) for q in read.etf_nport_quarters("VTI")] == [
        ("2026q3", 3, 2), ("2026q2", 1, 0)]
    assert read.etf_holdings_history("SPY", ["2026q3"]) == []
    now, was = (q["report_date"] for q in read.etf_nport_quarters("VTI"))
    assert (was, now) in read.etf_nport_date_pairs()            # what the 13F draw reads the splits ahead for (#3036)


def _serve_live(con) -> None:
    """The built tables as the live ownership file holds them."""
    from revenuechaser.rcdata import serving
    path = serving.live_path("ownership")
    path.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"ATTACH '{path}' AS live_w")
    for t in (nport.TABLE, nport.HISTORY):
        con.execute(f"CREATE TABLE live_w.{t} AS SELECT * FROM {t}")
    con.execute("DETACH live_w")


def test_a_spine_etf_ticker_change_rebuilds_with_no_parquet_change(two_quarters, monkeypatch):
    """Ticker plan PR 4 (avo, 24 Nov 2026): the spine renamed SPLG to SPYM (S000006983) and N-PORT kept serving both,
    because only a Parquet change rebuilt it. A live ETF ticker or series the spine no longer pairs rebuilds whole."""
    ctx, con, _ = two_quarters
    _serve_live(con)
    ctx.changed = []
    assert nport.DATASET.dirty(ctx).clean
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTIX", "S000002848")])
    assert not nport.DATASET.dirty(ctx).clean
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000009999")])
    assert not nport.DATASET.dirty(ctx).clean
    # a spine that cannot be read gives no ETFs; that must not read as every live ETF gone
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [])
    assert nport.DATASET.dirty(ctx).clean


# ── #1507 follow-up: a reorganised ETF keeps its holdings until its new series reports (avo's option A) ─────────────

def _ncen(*rows) -> None:
    """``sec/ncen`` Parquet as the spine's N-CEN step types it: ``(ticker, series_id, filing_date, accession)``."""
    folder = ncen.parquet_dir() / "quarter=2026q3"
    folder.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("CREATE TABLE t (ticker TEXT, series_id TEXT, is_etf BOOLEAN, filing_date DATE, accession TEXT)")
    con.executemany("INSERT INTO t VALUES (?, ?, TRUE, ?, ?)", rows)
    con.execute(f"COPY t TO '{folder / 'part-0.parquet'}' (FORMAT parquet)")
    con.close()


@pytest.fixture
def reorganised(sets, monkeypatch):
    """#1507 moved MAGA, YALL, EVNT and ARB to the SEC fund file's new series, which has filed no N-PORT yet; N-CEN
    still lists the ticker under its old series, whose reports the quarters hold (here: VTI, S000009999 new)."""
    sets.routes.insert(0, (FOLDER + NEW, _zip(TABLES, Q3), 200, {}))
    sets.routes.insert(0, (FOLDER + OLD, _zip(TABLES, Q2), 200, {}))
    _backfill(date(2026, 1, 1))
    _ncen(("VTI", "S000002848", date(2026, 3, 1), "0000002-26-000001"))
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000009999")])

    def build(run_id="b4"):
        con = duckdb.connect()
        ctx = base.RunContext(run_id=run_id, dataset=nport.NAME)
        nport.DATASET.build(ctx, con)
        return ctx, con
    return build


def test_a_spine_etf_whose_new_series_has_not_reported_keeps_its_old_series_holdings(reorganised):
    """220 live rows (MAGA 143, YALL 39, EVNT 21, ARB 17) would go on the next build, history with them."""
    ctx, con = reorganised()
    assert con.execute(f"SELECT etf_ticker, series_id, ticker FROM {nport.TABLE}").fetchall() == [
        ("VTI", "S000002848", "MSFT")]
    assert con.execute(f"SELECT DISTINCT etf_ticker, series_id, quarter FROM {nport.HISTORY} ORDER BY quarter"
                       ).fetchall() == [("VTI", "S000002848", "2026q2"), ("VTI", "S000002848", "2026q3")]
    assert any("VTI S000009999->S000002848" in n for n in ctx.notes)


def test_the_old_series_is_taken_only_for_one_ticker_and_only_until_the_new_series_reports(reorganised, monkeypatch):
    """The fallback's limits, each against the same N-CEN pair that is taken in the first step (so the steps are
    about this change, not the base, which takes nothing)."""
    assert reorganised()[1].execute(f"SELECT DISTINCT etf_ticker, series_id FROM {nport.TABLE}").fetchall() == [
        ("VTI", "S000002848")]
    # SPLG's N-CEN series is SPYM's: taking one another spine ETF carries would serve a fund under two tickers
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VOO", "S000002848"), ("VTI", "S000009999")])
    _ctx, con = reorganised()
    assert con.execute(f"SELECT DISTINCT etf_ticker FROM {nport.TABLE}").fetchall() == [("VOO",)]
    assert con.execute(f"SELECT DISTINCT etf_ticker FROM {nport.HISTORY}").fetchall() == [("VOO",)]
    # one old series two tickers ask for is taken by neither
    _ncen(("VTI", "S000002848", date(2026, 3, 1), "0000002-26-000001"),
          ("VTIX", "S000002848", date(2026, 3, 1), "0000002-26-000001"))
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000009999"), ("VTIX", "S000009998")])
    assert reorganised()[1].execute(f"SELECT count(*) FROM {nport.TABLE}").fetchone() == (0,)
    # once the spine's series reports it is read, whatever older series N-CEN still lists for the ticker
    _ncen(("VTI", "S000001111", date(2026, 3, 1), "0000002-26-000001"))
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VTI", "S000002848")])
    ctx, con = reorganised()
    assert con.execute(f"SELECT DISTINCT series_id FROM {nport.TABLE}").fetchall() == [("S000002848",)]
    assert not any("->" in n for n in ctx.notes)


def test_the_old_series_fallback_does_not_rebuild_every_run(reorganised):
    """#1516's rule (a live pair the spine does not hold rebuilds) reads the pairs the build used, so the served
    old series is not stale on every run."""
    ctx, con = reorganised()
    assert con.execute(f"SELECT DISTINCT etf_ticker, series_id FROM {nport.TABLE}").fetchall() == [
        ("VTI", "S000002848")]
    _serve_live(con)
    ctx.changed = []
    assert nport.DATASET.dirty(ctx).clean


# ── #1566: the history keeps the quarters a fund filed under its earlier series ──────────────────────────────────

NEW_SERIES, OLD_SERIES, FUND = "S000009999", "S000002848", "Vanguard Total Stock Market"
Q3_NEW = {**ROWS,
          "FUND_REPORTED_INFO": [("0000001-26-000001", FUND, NEW_SERIES, "1,000.5", "990")],
          "FUND_REPORTED_HOLDING": [_holding("0000001-26-000001", "11", "Microsoft Corp", "594918104", "100",
                                             "40000", "4.04")],
          "IDENTIFIERS": [("11", "US5949181045", "MSFT")]}
Q2_OLD = {**ROWS,
          "SUBMISSION": [("0000001-26-000002", "28-MAY-2026", "NPORT-P", "31-DEC-2026", "31-MAR-2026")],
          "FUND_REPORTED_INFO": [("0000001-26-000002", FUND, OLD_SERIES, "900", "890")],
          "FUND_REPORTED_HOLDING": [_holding("0000001-26-000002", "31", "Microsoft Corp", "594918104", "90",
                                             "35000", "3.9")],
          "IDENTIFIERS": [("31", "US5949181045", "MSFT")]}


@pytest.fixture
def switched(sets, monkeypatch):
    """The state #1507's funds reached: the new series now reports (2026q3 is filed under it), the earlier quarter
    is filed under the old series, and the spine serves the new one. The rebuild of 26 Nov 2026 dropped 85 such
    filings (6,556 rows) of MAGA, ARB and EVNT; avo's word that day was to fix it before the swap."""
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})

    def build(q3=Q3_NEW, q2=Q2_OLD, ncen_rows=(("VTI", OLD_SERIES, date(2026, 3, 1), "0000002-26-000001"),),
              spine=(("VTI", NEW_SERIES),), run_id="s1"):
        sets.routes.insert(0, (FOLDER + NEW, _zip(TABLES, q3), 200, {}))
        sets.routes.insert(0, (FOLDER + OLD, _zip(TABLES, q2), 200, {}))
        _backfill(date(2026, 1, 1))
        _ncen(*ncen_rows)
        monkeypatch.setattr(nport, "_spine_etfs", lambda: list(spine))
        con = duckdb.connect()
        ctx = base.RunContext(run_id=run_id, dataset=nport.NAME)
        nport.DATASET.build(ctx, con)
        return ctx, con
    return build


def test_the_history_keeps_a_quarter_the_fund_filed_under_its_earlier_series(switched):
    ctx, con = switched()
    # served: the newest quarter on the series the spine serves, as before
    assert con.execute(f"SELECT etf_ticker, series_id, quarter FROM {nport.TABLE}").fetchall() == [
        ("VTI", NEW_SERIES, "2026q3")]
    # history: both quarters, each under the ETF's own ticker and its own series of the day
    assert con.execute(f"SELECT etf_ticker, series_id, quarter, ticker FROM {nport.HISTORY} ORDER BY quarter"
                       ).fetchall() == [("VTI", OLD_SERIES, "2026q2", "MSFT"),
                                        ("VTI", NEW_SERIES, "2026q3", "MSFT")]
    assert any(f"VTI {OLD_SERIES}" in n and "older series" in n for n in ctx.notes)


def test_the_older_series_is_still_found_once_n_cen_names_the_new_one(switched):
    """N-CEN catches up with the new series, so the ticker's N-CEN pair says nothing about the old one. The fund
    name its own N-PORT reports carry still does."""
    _ctx, con = switched(ncen_rows=(("VTI", NEW_SERIES, date(2026, 9, 1), "0000002-26-000002"),))
    assert con.execute(f"SELECT series_id, quarter FROM {nport.HISTORY} ORDER BY quarter").fetchall() == [
        (OLD_SERIES, "2026q2"), (NEW_SERIES, "2026q3")]


def test_a_transition_quarter_is_read_once_and_the_earlier_one_is_still_kept(switched):
    """The fund filed 2026q3 under both ids. The earlier quarter is still kept (what the base drops), and the
    transition quarter is read once, on the served series, so no holding is served twice."""
    both = {**Q3_NEW,
            "SUBMISSION": [*ROWS["SUBMISSION"], ("0000001-26-000003", "30-AUG-2026", "NPORT-P", "31-DEC-2026",
                                                 "30-JUN-2026")],
            "REGISTRANT": [*ROWS["REGISTRANT"], ("0000001-26-000003", "0000036405", "VANGUARD INDEX FUNDS")],
            "FUND_REPORTED_INFO": [*Q3_NEW["FUND_REPORTED_INFO"],
                                   ("0000001-26-000003", FUND, OLD_SERIES, "900", "890")],
            "FUND_REPORTED_HOLDING": [*Q3_NEW["FUND_REPORTED_HOLDING"],
                                      _holding("0000001-26-000003", "41", "Microsoft Corp", "594918104", "7",
                                               "700", "0.1")],
            "IDENTIFIERS": [*Q3_NEW["IDENTIFIERS"], ("41", "US5949181045", "MSFT")]}
    _ctx, con = switched(q3=both)
    assert con.execute(f"SELECT series_id, quarter, balance FROM {nport.HISTORY} ORDER BY quarter").fetchall() == [
        (OLD_SERIES, "2026q2", 90.0), (NEW_SERIES, "2026q3", 100.0)]


def test_an_older_series_is_taken_unless_a_spine_etf_is_served_on_it(switched):
    """Taken when it is free -- the quarter the base drops -- and never when another spine ETF is served on it,
    because then one fund would be read under two tickers (the guard ``_with_old_series`` already applies)."""
    _ctx, con = switched()
    assert con.execute(f"SELECT etf_ticker, series_id, quarter FROM {nport.HISTORY} ORDER BY quarter").fetchall() == [
        ("VTI", OLD_SERIES, "2026q2"), ("VTI", NEW_SERIES, "2026q3")]
    _ctx, con = switched(spine=(("VOO", OLD_SERIES), ("VTI", NEW_SERIES)), run_id="s2")
    assert con.execute(f"SELECT etf_ticker, series_id, quarter FROM {nport.HISTORY} ORDER BY etf_ticker"
                       ).fetchall() == [("VOO", OLD_SERIES, "2026q2"), ("VTI", NEW_SERIES, "2026q3")]


# ── #1981: a local foreign listing is named after the company's US line (avo, 8 Dec 2026, option A) ──────────────

TSMC_LEI, MSFT_LEI = "549300KB6NK5SBD14S87", "INR2EJN1ERAN0W5ZP974"


def _local_rows() -> dict:
    """An ETF (S000002848) and a mutual fund (S000000009), one report each. Three ADR lines of TSM name TSMC's LEI on
    the spine's CUSIP; the funds also hold TSMC's local line (an ISIN and no CUSIP), and a line of Wal-Mart de Mexico
    that a fund reported under Microsoft's LEI."""
    etf, mf = "0000001-26-000001", "0000009-26-000001"

    def h(acc, hid, name, lei, cusip, shares, value):
        return (acc, hid, name, lei, name, cusip, shares, "NS", "USD", value, "1.0", "Long", "EC", "CORP", "TW")
    return {"SUBMISSION": [(etf, "28-AUG-2026", "NPORT-P", "31-DEC-2026", "30-JUN-2026"),
                           (mf, "28-AUG-2026", "NPORT-P", "31-DEC-2026", "30-JUN-2026")],
            "REGISTRANT": [(etf, "36405", "VANGUARD INDEX FUNDS"), (mf, "9", "TRUST 9")],
            "FUND_REPORTED_INFO": [(etf, "Vanguard Total World", "S000002848", "100", "100"),
                                   (mf, "Fund 9", "S000000009", "100", "100")],
            "FUND_REPORTED_HOLDING": [
                h(etf, "1", "Taiwan Semiconductor Manufacturing Co Ltd ADR", TSMC_LEI, "874039100", "10", "3000"),
                h(etf, "2", "Taiwan Semiconductor Manufacturing Co Ltd ADR", TSMC_LEI, "874039100", "1", "300"),
                h(mf, "3", "Taiwan Semiconductor Manufacturing Co Ltd ADR", TSMC_LEI, "874039100", "2", "600"),
                h(etf, "4", "Taiwan Semiconductor Manufacturing Co Ltd", TSMC_LEI, "N/A", "250", "15000"),
                h(mf, "5", "Taiwan Semiconductor Manufacturing Co Ltd", TSMC_LEI, "N/A", "50", "3000"),
                h(etf, "6", "Microsoft Corp", MSFT_LEI, "594918104", "1", "400"),
                h(etf, "7", "Microsoft Corp", MSFT_LEI, "594918104", "1", "400"),
                h(mf, "8", "Microsoft Corp", MSFT_LEI, "594918104", "1", "400"),
                h(etf, "9", "Wal-Mart de Mexico SAB de CV", MSFT_LEI, "N/A", "100", "500")],
            "IDENTIFIERS": [("4", "TW0002330008", ""), ("5", "TW0002330008", ""), ("9", "MX01WA000038", "")]}


@pytest.fixture
def local_built(sets, monkeypatch):
    sets.routes.insert(0, (FOLDER + NEW, _zip(TABLES, _local_rows()), 200, {}))
    _run()
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("VXUS", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT", "874039100": "TSM"})
    monkeypatch.setattr(common, "spine_names", lambda: {
        "MSFT": "MICROSOFT CORP", "TSM": "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD"})
    con = duckdb.connect()
    ctx = base.RunContext(run_id="l1981", dataset=nport.NAME)
    nport.DATASET.build(ctx, con)
    return ctx, con


def test_a_local_listing_is_named_after_the_companys_us_line(local_built):
    """$1.96T of 2026q3's ETF rows were local listings no join named (TSMC's TW0002330008 $110bn, SK hynix $62bn):
    the funds' own LEI on the spine's ADR CUSIP ties the local ISIN to TSM."""
    ctx, con = local_built
    assert con.execute(f"SELECT ticker, cusip, balance FROM {nport.TABLE} WHERE ticker = 'TSM' "
                       f"ORDER BY balance").fetchall() == [("TSM", "874039100", 1.0), ("TSM", "874039100", 10.0),
                                                          ("TSM", None, 250.0)]
    assert con.execute(f"SELECT ticker FROM {nport.HISTORY} WHERE isin = 'TW0002330008'").fetchall() == [("TSM",)]
    assert any("1 local listings named after their US line" in n for n in ctx.notes)


def test_an_lei_the_fund_typed_wrong_does_not_name_another_company(local_built):
    """Wal-Mart de Mexico reported under another company's LEI (measured 8 Dec 2026: under Walmart's, $1.2bn) stays
    unnamed: the names share no word."""
    _ctx, con = local_built
    assert con.execute(f"SELECT ticker FROM {nport.HISTORY} WHERE isin = 'MX01WA000038'").fetchall() == [(None,)]
    assert con.execute(f"SELECT count(*) FROM {nport.TABLE} WHERE issuer_name LIKE 'Wal-Mart%'").fetchone() == (0,)


def test_a_local_lines_shares_are_not_added_to_the_us_lines(local_built):
    """An ADR is several local shares (TSM is 5), so the mutual fund's shares count the US line only; its value
    counts both."""
    _ctx, con = local_built
    assert con.execute(f"SELECT ticker, shares, value_usd, lines FROM {nport.MF} WHERE ticker = 'TSM'"
                       ).fetchall() == [("TSM", 2.0, 3600.0, 2)]


def test_same_company_reads_the_names_the_measure_found():
    assert nport._same_company("SK HYNIX INC", "SK hynix Inc.")
    assert nport._same_company("Telefonaktiebolaget LM Ericsson", "ERICSSON LM TELEPHONE CO")
    assert nport._same_company("Eni SpA", "ENI SPA")
    assert not nport._same_company("Wal-Mart de Mexico SAB de CV", "Walmart Inc.")
    assert not nport._same_company("Walmart de Mexico SAB de CV", "Walmart Inc.")
    assert not nport._same_company("Toyota Industries Corp", "TOYOTA MOTOR CORP")
    assert nport._same_company("CSL Ltd", "CSL LTD")
    assert not nport._same_company("ORION Holdings Corp.", "Otter Tail Corp")
    assert not nport._same_company("Taseko Mines Ltd", "Trekor Metals Ltd")
    assert not nport._same_company(None, "Walmart Inc.")


# ── #1891: a mixed Vanguard series is split by its ETF class's dated share (avo 11 Dec 2026, option A) ───────────

def _mixed_rows(report="30-JUN-2026", filed="20-AUG-2026", tag="000001") -> dict:
    """VTI's series (the ETF Shares class beside mutual-fund classes) and GRW, a pure ETF series; each reports 100
    Microsoft shares worth 40,000 on ``report``, net assets 1,000."""
    acc = {"VTI": f"0000036405-26-{tag}", "GRW": f"0000000003-26-{tag}"}
    series = {"VTI": "S000002848", "GRW": "S000000003"}

    def h(t, hid):
        return (acc[t], hid, "Microsoft Corp", "N/A", "Microsoft Corp", "594918104", "100", "NS", "USD", "40000",
                "4.0", "Long", "EC", "CORP", "US")
    return {"SUBMISSION": [(acc[t], filed, "NPORT-P", "31-DEC-2026", report) for t in acc],
            "REGISTRANT": [(acc[t], str(i), f"TRUST {t}") for i, t in enumerate(acc, 1)],
            "FUND_REPORTED_INFO": [(acc[t], f"Fund {t}", series[t], "1000", "1000") for t in acc],
            "FUND_REPORTED_HOLDING": [h("VTI", "1"), h("GRW", "2")], "IDENTIFIERS": []}


def _add_report(rows: dict, acc: str, series: str, report: str, filed: str, hid: str) -> dict:
    """``rows`` with another report of ``series`` (100 Microsoft shares, net assets 1,000), #2095."""
    h = (acc, hid, "Microsoft Corp", "N/A", "Microsoft Corp", "594918104", "100", "NS", "USD", "40000",
         "4.0", "Long", "EC", "CORP", "US")
    return {"SUBMISSION": [*rows["SUBMISSION"], (acc, filed, "NPORT-P", "31-DEC-2026", report)],
            "REGISTRANT": [*rows["REGISTRANT"], (acc, "36405", "TRUST VTI")],
            "FUND_REPORTED_INFO": [*rows["FUND_REPORTED_INFO"], (acc, "Fund VTI", series, "1000", "1000")],
            "FUND_REPORTED_HOLDING": [*rows["FUND_REPORTED_HOLDING"], h],
            "IDENTIFIERS": [*rows["IDENTIFIERS"]]}


def _mixed_ncen(vti_classes=(("C1", "VTI", True), ("C2", "VTSAX", False)), fund_of_funds=False,
                old_series: str | None = None) -> None:
    """N-CEN as ``spine.ncen`` types it: the series file and ``class.parquet`` (#1891). GRW has one listed class;
    ``old_series`` when given is a second mixed series of VTI's fund (#2095)."""
    folder = ncen.parquet_dir() / "quarter=2026q3"
    folder.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("CREATE TABLE t (series_id TEXT, ticker TEXT, is_etf BOOLEAN, is_index BOOLEAN, "
                "is_money_market BOOLEAN, is_fund_of_fund BOOLEAN, filing_date DATE, accession TEXT)")
    funds = [("S000002848", "VTI", fund_of_funds, "n1"), ("S000000003", "GRW", False, "n3")]
    if old_series:
        funds.append((old_series, "VTI", fund_of_funds, "n0"))
    con.executemany("INSERT INTO t VALUES (?, ?, TRUE, TRUE, FALSE, ?, DATE '2026-03-01', ?)", funds)
    con.execute(f"COPY t TO '{folder / 'part-0.parquet'}' (FORMAT parquet)")
    con.execute("CREATE TABLE c (quarter TEXT, accession TEXT, series_id TEXT, class_id TEXT, class_name TEXT, "
                "ticker TEXT, listed BOOLEAN)")
    classes = ([("n1", "S000002848", c, t, t, listed) for c, t, listed in vti_classes]
               + [("n3", "S000000003", "C3", "GRW", "GRW", True)])
    if old_series:
        classes += [("n0", old_series, "C8", "VTI", "VTI", True), ("n0", old_series, "C9", "VTSAX", "VTSAX", False)]
    con.executemany("INSERT INTO c VALUES ('2026q3', ?, ?, ?, ?, ?, ?)", classes)
    con.execute(f"COPY c TO '{folder / 'class.parquet'}' (FORMAT parquet)")
    con.close()


def _secd(*rows) -> None:
    """Compustat ``secd`` as ``wrds/prices`` stores it: ``(tic, datadate, prccd, cshoc)``, optionally followed by
    ``gvkey`` and ``iid`` (else ``1:01``)."""
    from revenuechaser.rcdata.build import secd
    folder = secd.root() / "year=2026"
    folder.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("CREATE TABLE s (gvkey TEXT, iid TEXT, tic TEXT, datadate DATE, prccd DOUBLE, cshoc DOUBLE, "
                "curcdd TEXT)")
    con.executemany("INSERT INTO s VALUES (?, ?, ?, ?, ?, ?, 'USD')",
                    [(*(r[4:] or ("1", "01")), *r[:4]) for r in rows])
    con.execute(f"COPY s TO '{folder / 'part-0.parquet'}' (FORMAT parquet)")
    con.close()


@pytest.fixture
def mixed(sets, monkeypatch):
    sets.routes.insert(0, (FOLDER + NEW, _zip(TABLES, _mixed_rows()), 200, {}))
    _run()
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("GRW", "S000000003"), ("VTI", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})

    def build(run_id="x1"):
        con = duckdb.connect()
        ctx = base.RunContext(run_id=run_id, dataset=nport.NAME)
        return ctx, con, nport.DATASET.build(ctx, con)
    return build


def test_a_mixed_series_serves_only_its_etf_class_part_and_keeps_the_series_figure(mixed):
    """VTI is 250 of the series' 1,000 net assets on the report date (25 shares x 10): 25 of the 100 shares."""
    _mixed_ncen()
    _secd(("VTI", date(2026, 6, 29), 9.0, 25.0), ("VTI", date(2026, 6, 30), 10.0, 25.0),
          ("VTI", date(2026, 7, 2), 50.0, 25.0))
    ctx, con, _ = mixed()
    assert con.execute(f"SELECT etf_ticker, balance, currency_value, pct_of_net_assets, etf_class_share, "
                       f"series_balance FROM {nport.TABLE} ORDER BY etf_ticker").fetchall() == [
        ("GRW", 100.0, 40000.0, 4.0, 1.0, 100.0), ("VTI", 25.0, 10000.0, 4.0, 0.25, 100.0)]
    assert con.execute(f"SELECT etf_ticker, balance, currency_value, etf_class_share, series_balance "
                       f"FROM {nport.HISTORY} ORDER BY etf_ticker").fetchall() == [
        ("GRW", 100.0, 40000.0, 1.0, 100.0), ("VTI", 25.0, 10000.0, 0.25, 100.0)]
    assert any("1 mixed series, 1 reports split" in n for n in ctx.notes), ctx.notes


def test_the_mutual_fund_classes_of_a_mixed_series_are_served_with_the_rest(mixed):
    _mixed_ncen()
    _secd(("VTI", date(2026, 6, 30), 10.0, 25.0))
    _ctx, con, _ = mixed()
    rows = con.execute(f"SELECT series_id, kind, ticker, shares, value_usd, pct_of_net_assets, class_share "
                       f"FROM {nport.MF}").fetchall()
    assert [(s, k, t, round(sh, 6), round(v, 6), p, round(c, 6)) for s, k, t, sh, v, p, c in rows] == [
        ("S000002848", "index", "MSFT", 75.0, 30000.0, 4.0, 0.75)]
    got = con.execute(f"SELECT ticker, kind, funds, shares FROM {nport.MF_TICKER}").fetchall()
    assert [(t, k, f, round(s, 6)) for t, k, f, s in got] == [("MSFT", "index", 1, 75.0)]


def test_a_mixed_report_with_no_dated_share_is_served_whole_and_raises_an_issue(mixed):
    """No Compustat day within the window before the report: the series stays whole on the ETF side, no mutual-fund
    row is invented, and one issue names the series."""
    _mixed_ncen()
    _secd(("VTI", date(2026, 6, 15), 10.0, 25.0))
    ctx, con, _ = mixed()
    assert con.execute(f"SELECT balance, etf_class_share, series_balance FROM {nport.TABLE} "
                       f"WHERE etf_ticker = 'VTI'").fetchall() == [(100.0, None, 100.0)]
    assert con.execute(f"SELECT count(*) FROM {nport.MF}").fetchone() == (0,)
    assert [k for k, _ in _issues()].count(nport.SHARE_MISSING) == 1


def test_an_etf_class_larger_than_its_series_is_capped_at_the_whole_series(mixed):
    """A share above 1 is a dating error (the plan measured 8 of 69 on undated AUM); it is capped, never above."""
    _mixed_ncen()
    _secd(("VTI", date(2026, 6, 30), 10.0, 500.0))
    _ctx, con, _ = mixed()
    assert con.execute(f"SELECT balance, etf_class_share FROM {nport.TABLE} WHERE etf_ticker = 'VTI'"
                       ).fetchall() == [(100.0, 1.0)]
    assert con.execute(f"SELECT count(*) FROM {nport.MF}").fetchone() == (0,)
    assert [k for k, _ in _issues()].count(nport.SHARE_CAPPED) == 1, "a cap far above 1 is a wrong match: said"


def test_a_series_with_only_listed_classes_is_not_mixed(mixed):
    """All classes listed (or one class with no exchange row, the ETF itself): no split, whatever Compustat says."""
    _mixed_ncen(vti_classes=(("C1", "VTI", True),))
    _secd(("VTI", date(2026, 6, 30), 10.0, 25.0))
    _ctx, con, _ = mixed()
    assert con.execute(f"SELECT balance, etf_class_share FROM {nport.TABLE} WHERE etf_ticker = 'VTI'"
                       ).fetchall() == [(100.0, 1.0)]
    assert nport._mixed_series() == set()


def test_a_series_with_only_unlisted_classes_is_not_mixed(mixed):
    """Mixed needs a listed class too: one unlisted class alone (N-CEN without an exchange row) splits nothing."""
    _mixed_ncen(vti_classes=(("C2", "VTSAX", False),))
    assert nport._mixed_series() == set()


def test_a_priced_day_exactly_the_window_before_the_report_dates_the_share(mixed):
    """30 Jun's report and 23 Jun's close: at most 7 days back, so the share is 0.25, not missing."""
    _mixed_ncen()
    _secd(("VTI", date(2026, 6, 23), 10.0, 25.0))
    _ctx, con, _ = mixed()
    assert con.execute(f"SELECT balance, etf_class_share FROM {nport.TABLE} WHERE etf_ticker = 'VTI'"
                       ).fetchall() == [(25.0, 0.25)]
    assert nport.SHARE_MISSING not in [k for k, _ in _issues()]


def test_a_report_before_the_etf_class_was_priced_is_the_mutual_funds_alone(mixed):
    """VTI's first Compustat day is after the report: the class did not exist yet, so share 0, no ETF row, and the
    mutual-fund classes hold the whole series (not served whole as the ETF's)."""
    _mixed_ncen()
    _secd(("VTI", date(2026, 7, 2), 10.0, 25.0))
    _ctx, con, _ = mixed()
    assert con.execute(f"SELECT count(*) FROM {nport.TABLE} WHERE etf_ticker = 'VTI'").fetchone() == (0,)
    assert con.execute(f"SELECT count(*) FROM {nport.HISTORY} WHERE etf_ticker = 'VTI'").fetchone() == (0,)
    assert con.execute(f"SELECT shares, class_share FROM {nport.MF}").fetchall() == [(100.0, 1.0)]
    assert nport.SHARE_MISSING not in [k for k, _ in _issues()]


def test_two_compustat_series_of_one_ticker_take_the_larger_not_the_newest_day(mixed):
    """Both series carry VTI on their own newest day before the report: the larger figure, as the spine's
    ``shares_x_close`` (250 of iid 01 on 29 Jun, not 100 of iid 90 on 30 Jun)."""
    _mixed_ncen()
    _secd(("VTI", date(2026, 6, 29), 10.0, 25.0, "1", "01"), ("VTI", date(2026, 6, 30), 10.0, 10.0, "1", "90"))
    _ctx, con, _ = mixed()
    assert con.execute(f"SELECT etf_class_share FROM {nport.TABLE} WHERE etf_ticker = 'VTI'").fetchall() == [
        (0.25,)]


def test_a_compustat_series_that_moved_to_another_ticker_no_longer_claims_it(mixed):
    """A series whose newest day before the report carries another ticker is not VTI's any more, even though its VTI
    day (29 Jun, 900) is newer than the live series' (26 Jun, 250): read by ticker alone it would cap the class."""
    _mixed_ncen()
    _secd(("VTI", date(2026, 6, 26), 10.0, 25.0), ("VTI", date(2026, 6, 29), 10.0, 90.0, "7", "01"),
          ("ZZZ", date(2026, 6, 30), 10.0, 90.0, "7", "01"))
    _ctx, con, _ = mixed()
    assert con.execute(f"SELECT etf_class_share FROM {nport.TABLE} WHERE etf_ticker = 'VTI'").fetchall() == [
        (0.25,)]


def test_two_listed_etf_classes_of_one_series_each_take_their_own_share(mixed, monkeypatch):
    """VTI (250) and VTIX (100) are two listed classes of one series of 1,000: 25 and 10 of the 100 shares, and the
    mutual funds hold the other 65; never the larger share for both (counted twice)."""
    _mixed_ncen(vti_classes=(("C1", "VTI", True), ("C3", "VTIX", True), ("C2", "VTSAX", False)))
    _secd(("VTI", date(2026, 6, 30), 10.0, 25.0), ("VTIX", date(2026, 6, 30), 10.0, 10.0, "2", "01"))
    monkeypatch.setattr(nport, "_spine_etfs",
                        lambda: [("GRW", "S000000003"), ("VTI", "S000002848"), ("VTIX", "S000002848")])
    _ctx, con, _ = mixed()
    assert con.execute(f"SELECT etf_ticker, balance, etf_class_share FROM {nport.TABLE} "
                       f"WHERE etf_ticker LIKE 'VTI%' ORDER BY 1").fetchall() == [("VTI", 25.0, 0.25),
                                                                                 ("VTIX", 10.0, 0.1)]
    assert [(round(sh, 6), round(c, 6)) for sh, c in con.execute(f"SELECT shares, class_share FROM {nport.MF}"
                                                                    ).fetchall()] == [(65.0, 0.65)]


def test_a_mixed_fund_of_funds_is_never_served_as_a_mutual_fund(mixed):
    """The fund-of-funds guard holds for a mixed series too: its ETF class is split (25 of 100), but the rest is
    never served as a mutual fund, because its stocks are its underlying funds' already."""
    _mixed_ncen(fund_of_funds=True)
    _secd(("VTI", date(2026, 6, 30), 10.0, 25.0))
    _ctx, con, _ = mixed()
    assert con.execute(f"SELECT balance, etf_class_share FROM {nport.TABLE} WHERE etf_ticker = 'VTI'"
                       ).fetchall() == [(25.0, 0.25)]
    assert con.execute(f"SELECT count(*) FROM {nport.MF}").fetchone() == (0,)


def test_a_new_ncen_class_list_is_a_change_the_build_sees(mixed):
    """The build plan's changed files come from ``dirty.read_dirs``: N-CEN's ``class.parquet`` must be among them,
    or a series that turns mixed waits for the next N-PORT set (a quarter)."""
    _mixed_ncen()
    cls = ncen.parquet_dir() / "quarter=2026q3" / "class.parquet"
    assert cls.relative_to(base.parquet_root()).as_posix() in dirty.scan([nport.DATASET])
    ctx = base.RunContext(run_id="x", dataset=nport.NAME)
    ctx.changed = [cls]
    assert not nport.DATASET.dirty(ctx).clean


# ── #2095: a mixed series' launch day, scaled two-class shares, and served = the history's pick ───────────────────

def test_a_recycled_ticker_launches_on_its_new_owners_first_day(mixed):
    """The old gid carries VTI on 25 Jun then ZZZ on 10 Jul (its newest day); a new gid takes VTI on 2 Jul. A report
    on 30 Jun is before the 2 Jul launch (share 0, mutual funds alone), though the old gid still priced VTI 5 days
    before it. Red on base: base took ``min(datadate)`` of any row carrying VTI (25 Jun) and split 0.25."""
    _mixed_ncen()
    _secd(("VTI", date(2026, 6, 25), 10.0, 25.0, "7", "01"),
          ("ZZZ", date(2026, 7, 10), 10.0, 25.0, "7", "01"),
          ("VTI", date(2026, 7, 2), 10.0, 25.0, "8", "01"))
    _ctx, con, _ = mixed()
    assert con.execute(f"SELECT count(*) FROM {nport.TABLE} WHERE etf_ticker = 'VTI'").fetchone() == (0,)
    assert con.execute(f"SELECT count(*) FROM {nport.HISTORY} WHERE etf_ticker = 'VTI'").fetchone() == (0,)
    assert con.execute(f"SELECT shares, class_share FROM {nport.MF}").fetchall() == [(100.0, 1.0)]
    assert nport.SHARE_MISSING not in [k for k, _ in _issues()]


def test_a_renamed_etf_is_not_a_report_before_launch(mixed):
    """The gid carries VTI on 2 Jul (after the 30 Jun report) then ZZZ on 5 Jul (its newest day): no series carries
    VTI today, so it has no launch day and the report has no share (served whole as the ETF, one SHARE_MISSING),
    not share 0. Red on base: base took VTI's own first day 2 Jul and called it before launch."""
    _mixed_ncen()
    _secd(("VTI", date(2026, 7, 2), 10.0, 25.0, "7", "01"),
          ("ZZZ", date(2026, 7, 5), 10.0, 25.0, "7", "01"))
    _ctx, con, _ = mixed()
    assert con.execute(f"SELECT balance, etf_class_share FROM {nport.TABLE} WHERE etf_ticker = 'VTI'"
                       ).fetchall() == [(100.0, None)]
    assert con.execute(f"SELECT count(*) FROM {nport.MF}").fetchone() == (0,)
    assert [k for k, _ in _issues()].count(nport.SHARE_MISSING) == 1


def test_a_reorganisation_quarter_serves_the_picked_series_only_and_raises_nothing(sets, monkeypatch):
    """The fund's old series reported 10 Jul (ratio 5x its net assets) in the same quarter the spine's new series
    reported 30 Jun (0.25). The history's pick for the quarter is the new series (prefer 0), so the old report is
    served false and raises nothing. Red on base: base marked each series' own newest report served, so it raised
    SHARE_CAPPED for the old series the history never serves."""
    old = "S000008888"
    rows = _add_report(_mixed_rows(), "0000036405-26-000009", old, "10-JUL-2026", "20-AUG-2026", "9")
    sets.routes.insert(0, (FOLDER + NEW, _zip(TABLES, rows), 200, {}))
    _run()
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("GRW", "S000000003"), ("VTI", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})
    _mixed_ncen(old_series=old)
    _secd(("VTI", date(2026, 6, 30), 10.0, 25.0), ("VTI", date(2026, 7, 9), 10.0, 500.0))
    con = duckdb.connect()
    ctx = base.RunContext(run_id="x9", dataset=nport.NAME)
    nport.DATASET.build(ctx, con)
    kinds = [k for k, _ in _issues()]
    assert nport.SHARE_CAPPED not in kinds and nport.SHARE_MISSING not in kinds, kinds
    assert con.execute(f"SELECT etf_ticker, series_id, balance, etf_class_share FROM {nport.HISTORY} "
                       f"WHERE etf_ticker = 'VTI'").fetchall() == [("VTI", "S000002848", 25.0, 0.25)]
    assert con.execute(f"SELECT count(*) FROM {nport.HISTORY} WHERE series_id = ?", (old,)).fetchone() == (0,)
    assert con.execute(f"SELECT balance, etf_class_share FROM {nport.TABLE} WHERE etf_ticker = 'VTI'"
                       ).fetchall() == [(25.0, 0.25)]


def test_two_listed_classes_over_the_whole_series_scale_to_one_and_are_capped_issue(mixed, monkeypatch):
    """VTI (700) and VTIX (600) of a series with 1,000 net assets: ratios 0.7 and 0.6 sum to 1.3, so each is
    scaled by the sum to sum 1 (no mutual-fund part) and the sum is above 1 + SHARE_CAP_SLACK (1.05), raising one
    SHARE_CAPPED. Red on base: base left shares 0.7 and 0.6 unscaled and raised nothing."""
    _mixed_ncen(vti_classes=(("C1", "VTI", True), ("C3", "VTIX", True), ("C2", "VTSAX", False)))
    _secd(("VTI", date(2026, 6, 30), 10.0, 70.0), ("VTIX", date(2026, 6, 30), 10.0, 60.0, "2", "01"))
    monkeypatch.setattr(nport, "_spine_etfs",
                        lambda: [("GRW", "S000000003"), ("VTI", "S000002848"), ("VTIX", "S000002848")])
    _ctx, con, _ = mixed()
    rows = con.execute(f"SELECT etf_ticker, etf_class_share FROM {nport.TABLE} WHERE etf_ticker LIKE 'VTI%' "
                       f"ORDER BY 1").fetchall()
    assert [t for t, _ in rows] == ["VTI", "VTIX"]
    assert [s for _, s in rows] == pytest.approx([0.7 / 1.3, 0.6 / 1.3])
    assert sum(s for _, s in rows) == pytest.approx(1.0)
    assert con.execute(f"SELECT count(*) FROM {nport.MF}").fetchone() == (0,)
    capped = [d for k, d in _issues() if k == nport.SHARE_CAPPED]
    assert len(capped) == 1 and capped[0].startswith("VTI:") and "1.300" in capped[0], capped


def test_the_missing_share_issue_names_the_class_without_a_share(mixed, monkeypatch):
    """VTI has a priced share (0.25) and VTIX has none (its priced day is outside the window, so NULL): the
    SHARE_MISSING issue must name the class without a share (VTIX), not the one that has one. Red on base: base
    printed ``min(etf_ticker)`` = VTI for the series' missing report."""
    _mixed_ncen(vti_classes=(("C1", "VTI", True), ("C3", "VTIX", True), ("C2", "VTSAX", False)))
    _secd(("VTI", date(2026, 6, 30), 10.0, 25.0), ("VTIX", date(2026, 5, 1), 10.0, 10.0, "2", "01"))
    monkeypatch.setattr(nport, "_spine_etfs",
                        lambda: [("GRW", "S000000003"), ("VTI", "S000002848"), ("VTIX", "S000002848")])
    _ctx, con, _ = mixed()
    assert con.execute(f"SELECT etf_ticker, balance, etf_class_share FROM {nport.TABLE} "
                       f"WHERE etf_ticker LIKE 'VTI%' ORDER BY 1").fetchall() == [
        ("VTI", 25.0, 0.25), ("VTIX", 100.0, None)]
    missing = [d for k, d in _issues() if k == nport.SHARE_MISSING]
    assert len(missing) == 1 and missing[0].startswith("VTIX:"), missing


def test_an_unserved_monthly_report_with_a_missing_share_raises_nothing(sets, monkeypatch):
    """Coverage, green on base: VTI's series filed 31 May (no priced day in the window, so no share) and 30 Jun
    (0.25) in one quarter; only the newest report is served, so the older one raises no SHARE_MISSING."""
    rows = _add_report(_mixed_rows(), "0000036405-26-000005", "S000002848", "31-MAY-2026", "15-JUL-2026", "5")
    sets.routes.insert(0, (FOLDER + NEW, _zip(TABLES, rows), 200, {}))
    _run()
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("GRW", "S000000003"), ("VTI", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})
    _mixed_ncen()
    _secd(("VTI", date(2026, 5, 1), 10.0, 25.0), ("VTI", date(2026, 6, 30), 10.0, 25.0))
    con = duckdb.connect()
    ctx = base.RunContext(run_id="x5", dataset=nport.NAME)
    nport.DATASET.build(ctx, con)
    kinds = [k for k, _ in _issues()]
    assert nport.SHARE_MISSING not in kinds and nport.SHARE_CAPPED not in kinds, kinds
    assert con.execute(f"SELECT balance, etf_class_share FROM {nport.TABLE} WHERE etf_ticker = 'VTI'"
                       ).fetchall() == [(25.0, 0.25)]
    assert any("0 without a share" in n for n in ctx.notes), ctx.notes


def test_a_ratio_just_over_one_within_the_slack_raises_nothing(mixed):
    """Coverage, green on base: one listed class at 1.03x the series (103 of 100) is capped at 1, but 1.03 is
    within SHARE_CAP_SLACK (1.05), so no SHARE_CAPPED issue and no mutual-fund part."""
    _mixed_ncen()
    _secd(("VTI", date(2026, 6, 30), 10.0, 103.0))
    _ctx, con, _ = mixed()
    assert con.execute(f"SELECT balance, etf_class_share FROM {nport.TABLE} WHERE etf_ticker = 'VTI'"
                       ).fetchall() == [(100.0, 1.0)]
    assert con.execute(f"SELECT count(*) FROM {nport.MF}").fetchone() == (0,)
    assert nport.SHARE_CAPPED not in [k for k, _ in _issues()]


def test_three_quarter_history_across_a_launch_skips_the_pre_launch_quarters(sets, monkeypatch):
    """Coverage, green on base: a mixed series reported 31 Mar, 30 Jun and 30 Sep; its launch is 15 Jul, so the
    first two quarters have share 0 (mutual funds alone, no ETF history row) and only 2026q3 is split (0.25)."""
    q1 = "2026q1_nport.zip"
    sets.routes.insert(0, (FOLDER + NEW, _zip(TABLES, _mixed_rows("30-SEP-2026", "15-NOV-2026", "000003")),
                           200, {}))
    sets.routes.insert(0, (FOLDER + OLD, _zip(TABLES, _mixed_rows("30-JUN-2026", "15-AUG-2026", "000002")),
                           200, {}))
    sets.routes.insert(0, (FOLDER + q1, _zip(TABLES, _mixed_rows("31-MAR-2026", "15-MAY-2026", "000001")),
                           200, {}))
    sets.routes.insert(0, (nport.INDEX_PATH, ox.sets_page([FOLDER + q1, FOLDER + OLD, FOLDER + NEW]), 200, {}))
    _backfill(date(2026, 1, 1))
    monkeypatch.setattr(nport, "_spine_etfs", lambda: [("GRW", "S000000003"), ("VTI", "S000002848")])
    monkeypatch.setattr(common, "spine_cusips", lambda: {"594918104": "MSFT"})
    _mixed_ncen()
    _secd(("VTI", date(2026, 7, 15), 10.0, 10.0), ("VTI", date(2026, 9, 30), 10.0, 25.0))
    con = duckdb.connect()
    ctx = base.RunContext(run_id="x6", dataset=nport.NAME)
    nport.DATASET.build(ctx, con)
    assert con.execute(f"SELECT etf_ticker, series_id, quarter, balance, etf_class_share FROM {nport.HISTORY} "
                       f"WHERE etf_ticker = 'VTI' ORDER BY quarter").fetchall() == [
        ("VTI", "S000002848", "2026q3", 25.0, 0.25)]
    assert con.execute(f"SELECT balance, etf_class_share FROM {nport.TABLE} WHERE etf_ticker = 'VTI'"
                       ).fetchall() == [(25.0, 0.25)]
    assert con.execute(f"SELECT shares, class_share FROM {nport.MF}").fetchall() == [(75.0, 0.75)]
    assert any("2 before the ETF class was priced" in n for n in ctx.notes), ctx.notes


def test_the_plan_sees_a_new_ncen_class_list(mixed):
    """Coverage, green on base: ``dirty.plan`` (not only ``dirty.scan``) has ``class.parquet`` among the changed
    files and the ownership dataset dirty, so a series that turns mixed rebuilds."""
    with serving.build("ownership") as b:
        b.con.execute("CREATE TABLE t (i INTEGER)")
        b.con.execute("INSERT INTO t SELECT range FROM range(3)")
        dirty.write_manifest(b.con, dirty.Plan(None, {}, dirty.scan([nport.DATASET]),
                                               dirty.fingerprints([nport.DATASET]), ()))
        b.swap({"t": 3})
    _mixed_ncen()
    cls = ncen.parquet_dir() / "quarter=2026q3" / "class.parquet"
    ctx = base.RunContext(run_id="x", dataset=nport.NAME)
    plan = dirty.plan("ownership", ctx, [nport.DATASET])
    assert plan is not None and plan.reason is None, plan and plan.reason
    assert cls in plan.changed
    assert not plan.dirty[nport.NAME].clean


def test_a_downloaded_set_is_on_the_disk_before_it_gets_its_name(sets, renamed):
    _run()
    assert renamed[NEW] is True
