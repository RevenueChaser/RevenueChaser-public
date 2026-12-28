"""``house/ptr``: the House Clerk's year index read for its PTRs, each electronic report's table parsed from its
``pdftotext -layout`` text (two real reports of 2026), a paper filing listed and never asked, a report not published
yet asked again on the next run, a run's share of reports, and the rows typed and named by the spine."""
from __future__ import annotations

import io
import zipfile
from datetime import date

import duckdb
import pytest

from revenuechaser.rcdata import serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.ownership import house

from . import ownership_fixture as ox

HEAD = "Prefix\tLast\tFirst\tSuffix\tFilingType\tStateDst\tYear\tFilingDate\tDocID"
INDEX = [HEAD, "Hon.\tJackson\tJonathan\t\tP\tIL01\t2026\t11/13/2026\t20035757",
         "Hon.\tWilliams\tRoger\t\tP\tTX25\t2026\t1/15/2026\t20033783",
         "Hon.\tPaper\tPat\t\tP\tCA01\t2026\t3/2/2026\t9115001",
         "\tCandidate\tCasey\t\tC\tMN02\t2026\t6/11/2026\t10078673"]


def index_zip(lines=INDEX, year=2026) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{year}FD.txt", "\n".join(lines) + "\n")
        z.writestr(f"{year}FD.xml", "<FinancialDisclosure/>")
    return buf.getvalue()


def test_the_index_lists_the_ptrs_only():
    got = house.parse_index(index_zip())
    assert [(f["doc_id"], f["filer_name"], f["state_district"], f["filing_date"]) for f in got] == [
        ("20035757", "Jonathan Jackson", "IL01", date(2026, 11, 13)),
        ("20033783", "Roger Williams", "TX25", date(2026, 1, 15)),
        ("9115001", "Pat Paper", "CA01", date(2026, 3, 2))]
    assert [house.is_paper(f["doc_id"]) for f in got] == [False, False, True]


def test_an_answer_that_is_not_the_index_zip_is_refused():
    with pytest.raises(base.SourceError):
        house.parse_index(b"<html>Access denied</html>")


def test_a_report_with_owners_wrapped_names_and_accounts(fixture_text):
    got = house.parse_ptr(fixture_text("house/ptr_20035757.txt"))
    assert [(t["owner"], t["source_symbol"], t["txn_type"], t["transaction_date"], t["notification_date"])
            for t in got] == [
        ("joint", "BP", "sell_partial", date(2026, 10, 1), date(2026, 11, 2)),
        ("self", "DDOG", "buy", date(2026, 10, 22), date(2026, 11, 2)),
        ("spouse", "EL", "buy", date(2026, 10, 12), date(2026, 11, 2)),
        ("spouse", "SPHR", "sell", date(2026, 10, 12), date(2026, 11, 2))]
    assert got[1]["asset_name"] == "Datadog, Inc. - Class A Common Stock" and got[1]["asset_type"] == "ST"
    assert {(t["amount_range"], t["amount_min"], t["amount_max"]) for t in got} == {
        ("$1,001 - $15,000", 1001.0, 15000.0)}
    assert [t["account"] for t in got] == ["Morgan Stanley Trust Account", "Morgan Stanley SEP IRA",
                                           "Morgan Stanley - Rollover IRA", "Morgan Stanley - Rollover IRA"]


def test_an_amount_that_wraps_onto_the_next_line_is_joined(fixture_text):
    got = house.parse_ptr(fixture_text("house/ptr_20033783.txt"))
    assert [t["source_symbol"] for t in got] == ["CVX", "FANG", "JPM", "RTX"]
    assert (got[0]["amount_min"], got[0]["amount_max"]) == (15001.0, 50000.0)
    assert got[1]["asset_name"] == "Diamondback Energy, Inc. - Common Stock"
    assert got[1]["txn_type_raw"] == "S (partial)"


@pytest.mark.parametrize("text, want", [
    ("$15,001 - $50,000", ("$15,001 - $50,000", 15001.0, 50000.0)),
    ("Over $50,000,000", ("Over $50,000,000", 50000001.0, None)),
    ("$50,000,001 +", ("$50,000,001 +", 50000001.0, None)),
    ("$344.99", ("$344.99", 344.99, 344.99)),
    ("", (None, None, None))])
def test_the_amount_bands(text, want):
    assert house.parse_amount(text) == want


@pytest.fixture
def src(monkeypatch, http_mock, fixture_text):
    texts = {b"pdf-20035757": fixture_text("house/ptr_20035757.txt"),
             b"pdf-20033783": fixture_text("house/ptr_20033783.txt")}
    monkeypatch.setattr(house, "pdf_text", lambda body: texts[body])
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    http_mock.add("/financial-pdfs/2026FD.zip", index_zip())
    http_mock.add("/ptr-pdfs/2026/20035757.pdf", b"pdf-20035757")     # 20033783 is not published yet: 404
    ox.make_spine(tickers=("BP", "DDOG", "EL", "CVX"))
    return http_mock


def _run(day: str) -> dict:
    return base.run_request({"dataset": house.NAME, "params": {"as_of": day}}, sleep=lambda s: None)


def _served(sql: str) -> list[tuple]:
    with serving.open_read("ownership") as con:
        return con.execute(sql).fetchall()


def test_a_run_types_the_reports_it_has_and_lists_the_others(src):
    row = _run("2026-11-20")
    assert row["result"] == "changed" and row["source_as_of"] == "2026-11-13"
    assert [str(c.url).rsplit("/", 1)[1] for c in src.calls("/ptr-pdfs/")] == ["20035757.pdf", "20033783.pdf"]
    assert _served("SELECT doc_id, status, line, symbol, ticker, owner FROM house_ptr ORDER BY filing_date, doc_id, "
                   "line") == [
        ("20033783", "missing", None, None, None, None),
        ("9115001", "paper", None, None, None, None),
        ("20035757", "ok", 1, "BP", "BP", "joint"),
        ("20035757", "ok", 2, "DDOG", "DDOG", "self"),
        ("20035757", "ok", 3, "EL", "EL", "spouse"),
        ("20035757", "ok", 4, "SPHR", None, "spouse")]


def test_the_reader_gives_the_trades_and_the_paper_reports_filed_since_a_day(src):
    """#1864: a report with no trade read yet (``missing``) is not a paper report, and a file with no Senate table
    gives the House rows alone."""
    from revenuechaser.rcdata import read
    _run("2026-11-20")
    got = read.congress_reports(date(2026, 1, 1))
    assert {(r["chamber"], r["report_id"], r["office"], r["report_status"]) for r in got} == {
        ("House", "20035757", "IL01", "ok"), ("House", "9115001", "CA01", "paper")}
    assert {r["report_id"] for r in read.congress_reports(date(2026, 11, 13))} == {"20035757"}
    con = duckdb.connect(str(serving.live_path("ownership")))
    con.execute("UPDATE house_ptr SET status = 'no_text' WHERE doc_id = '9115001'")
    con.close()
    assert [r["report_status"] for r in read.congress_reports(date(2026, 1, 1)) if r["report_id"] == "9115001"] == [
        "paper"]


def test_a_report_published_later_is_asked_again_and_a_stored_one_is_not(src):
    _run("2026-11-20")
    src.add("/ptr-pdfs/2026/20033783.pdf", b"pdf-20033783")
    src.requests.clear()
    _run("2026-11-21")
    assert [str(c.url).rsplit("/", 1)[1] for c in src.calls("/ptr-pdfs/")] == ["20033783.pdf"]
    assert _served("SELECT ticker FROM house_ptr WHERE doc_id = '20033783' ORDER BY line") == [
        ("CVX",), (None,), (None,), (None,)]


def test_a_run_asks_at_most_its_share_and_asks_to_be_due_again_today(src, monkeypatch):
    monkeypatch.setattr(house, "MAX_PDFS", 1)
    row = _run("2026-11-20")
    assert len(src.calls("/ptr-pdfs/")) == 1
    assert row["next_check_due"] == "2026-11-20"


def test_a_report_of_the_older_font_is_read_too(fixture_text):
    """The reports of 2020 to 2022: labels in capitals, the table head in lower case, check boxes as lone letters
    (445 reports of 2020 read as no transaction before)."""
    got = house.parse_ptr(fixture_text("house/ptr_20016924.txt"))
    assert [(t["source_symbol"], t["txn_type"], t["transaction_date"], t["amount_min"], t["amount_max"], t["account"])
            for t in got] == [("NYMX", "sell", date(2021, 1, 22), 50001.0, 100000.0, "Vanguard Funds")]
    assert got[0]["asset_name"] == "Nymox Pharmaceutical Corporation"


def test_a_backfill_types_a_stored_year_again_without_asking_for_it(src, monkeypatch):
    """#1621: a parser change reaches the years already stored; nothing is asked twice."""
    base.run_request({"dataset": house.NAME, "params": {"mode": "backfill", "from": "2026-01-01",
                                                        "to": "2026-11-20"}}, sleep=lambda s: None)
    src.requests.clear()
    monkeypatch.setattr(house, "parse_ptr", lambda text: [])
    base.run_request({"dataset": house.NAME, "params": {"mode": "backfill", "from": "2026-01-01",
                                                        "to": "2026-11-20"}}, sleep=lambda s: None)
    assert [str(c.url).rsplit("/", 1)[1] for c in src.calls("/ptr-pdfs/")] == ["20033783.pdf"]   # the 404 only
    part = house.parquet_dir() / "year=2026" / "part-0.parquet"
    assert duckdb.sql(f"SELECT DISTINCT status FROM read_parquet('{part}') WHERE doc_id = '20035757'").fetchall() == [
        ("no_transaction",)]


def test_a_2020_report_whose_font_writes_the_sell_in_lower_case_is_read(fixture_text):
    """#1635: 13 reports of 2020 read as no transaction. Their font writes the type letter ``s`` and the asset code
    ``[sT]`` in lower case (the report's own text, 20016116)."""
    got = house.parse_ptr(fixture_text("house/ptr_20016116.txt"))
    assert [(t["source_symbol"], t["asset_type"], t["txn_type"], t["txn_type_raw"], t["transaction_date"],
             t["amount_min"], t["amount_max"]) for t in got] == [
        ("DENN", "ST", "sell", "s", date(2020, 2, 12), 1001.0, 15000.0)]
    assert got[0]["asset_name"] == "Denny's Corporation"


def test_a_2020_report_keeps_its_sells_beside_its_buys_and_reads_its_mixed_case_tickers(fixture_text):
    """#1635: in 36 reports of 2020 the upper-case ``P`` lines parsed and the lower-case ``s`` lines (275) were
    dropped; tickers such as ``(aaPl)`` and ``(MsFT)`` gave no symbol (2,309 rows of 2020). The first two lines are
    20014991's text; the buy and the partial sell are written in the same layout."""
    got = house.parse_ptr(fixture_text("house/ptr_2020_mixed.txt"))
    assert [(t["owner"], t["source_symbol"], t["asset_type"], t["txn_type"], t["transaction_date"]) for t in got] == [
        ("self", "AM", "ST", "sell", date(2020, 1, 8)), ("self", "UBER", "ST", "sell", date(2020, 1, 21)),
        ("joint", "AAPL", "ST", "buy", date(2020, 1, 22)), ("self", "MSFT", "ST", "sell_partial", date(2020, 1, 23))]
    assert (got[0]["amount_min"], got[0]["amount_max"]) == (15001.0, 50000.0)
    assert got[2]["comment"] == "This stock was inherited on 11/29/2019"


@pytest.mark.parametrize("word", ["(Fund)", "(Nasdaq)", "(also)"])
def test_a_bracketed_word_is_no_ticker(word):
    """#1635: the font's lower-case letters are a, g, l, o, s and u only; any other, or no capital, is a word."""
    assert not house._TICKER.findall(f"Some Fund {word}")


def test_a_year_without_its_index_is_a_failed_check_except_in_january(src):
    """#3195: a moved index ended the run ``unchanged``, so a dead source read as a quiet one."""
    _run("2026-11-20")
    assert _run("2027-01-04")["result"] != "failed"               # the Clerk has not published 2027 yet
    row = _run("2027-02-01")
    assert row["result"] == "failed" and "no index for 2027" in row["note"]


def test_a_new_year_without_an_answer_fails_and_the_old_years_reports_are_typed(src):
    """In January the run reads two years. The old one's new files read as unchanged the next day."""
    _run("2026-12-30")
    src.add("/ptr-pdfs/2026/20033783.pdf", b"pdf-20033783")
    src.add("/financial-pdfs/2027FD.zip", b"<html>")
    assert _run("2027-01-04")["result"] == "failed"
    src.routes[:] = [r for r in src.routes if "2027FD" not in r[0]]          # 404: not published yet
    assert _run("2027-01-05")["result"] == "changed"
    assert _served("SELECT DISTINCT status FROM house_ptr WHERE doc_id = '20033783'") == [("ok",)]
