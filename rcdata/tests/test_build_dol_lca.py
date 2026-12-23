"""The Department of Labor's H-1B applications (#1866): the ``dol`` source of ``market_series``."""
from __future__ import annotations

import io
import re
import zipfile
from datetime import date, datetime

import pytest

from revenuechaser.rcdata import ops, read
from revenuechaser.rcdata.build import base, market_series as ms
from revenuechaser.rcdata.build.dol_employers import EMPLOYERS
from revenuechaser.rcdata.build.sources import dol

from . import dol_fixture
from .test_build_market_series import sources  # noqa: F401 - the fixture that mocks every source

#: The end of fiscal 2026 Q4, July to September.
Q4 = date(2026, 9, 30)


def _run(as_of="2026-10-27"):
    return base.run_request({"dataset": ms.NAME, "params": {"as_of": as_of}}, sleep=lambda s: None)


def _served(ticker) -> dict:
    return {r["obs_date"]: r["value"] for r in read.market_series([dol.series_id(ticker)])}


def test_a_fiscal_quarter_ends_where_the_department_says():
    assert [dol.quarter_end(2026, q) for q in (1, 2, 3, 4)] == [
        date(2025, 12, 31), date(2026, 3, 31), date(2026, 6, 30), date(2026, 9, 30)]


def test_the_links_come_from_the_page_and_stay_on_its_host(monkeypatch):
    monkeypatch.setattr(dol, "BASE", "https://dol.test")
    text = dol_fixture.page(((2026, 1), (2025, 4))) + (
        '<a href="https://elsewhere.test/LCA_Disclosure_Data_FY2025_Q3.xlsx">x</a>'
        '<a href="/media/LCA_Record_Layout_FY2026_Q1.pdf">x</a>')
    assert dol.links(text) == {
        (2026, 1): "https://dol.test/media/LCA_Disclosure_Data_FY2026_Q1.xlsx",
        (2025, 4): "https://dol.test/sites/dolgov/files/ETA/oflc/pdfs/LCA_Disclosure_Data_FY2025_Q4.xlsx"}


def test_only_certified_h1b_cases_count_wherever_the_columns_stand(tmp_path):
    want = {"710794409": 1, "770493581": 1, "813622947": 1}
    for heads, title in ((dol_fixture.HEADS, "Sheet1"), (tuple(reversed(dol_fixture.HEADS)), "LCA_FY2026")):
        path = tmp_path / f"{title}.xlsx"
        path.write_bytes(dol_fixture.workbook(heads=heads, title=title))
        assert dol.count_cases(path, Q4) == want


@pytest.mark.parametrize("cell", [datetime, lambda *day: date(*day).isoformat()], ids=["date", "text"])
def test_a_case_decided_in_an_earlier_quarter_is_not_counted_again(tmp_path, cell):
    path = tmp_path / "FY2026_Q4.xlsx"
    case = ("Certified", "H-1B", "GOOGLE LLC", "77-0493581")
    decided = [cell(2026, 6, 30), cell(2026, 7, 1), cell(2026, 9, 30), cell(2026, 10, 1)]
    path.write_bytes(dol_fixture.workbook([case] * 4, decided=decided))
    assert dol.count_cases(path, Q4) == {"770493581": 2}


def test_a_workbook_without_the_columns_is_refused(tmp_path):
    path = tmp_path / "FY2026_Q4.xlsx"
    path.write_bytes(dol_fixture.workbook(heads=("CASE_NUMBER", "CASE_STATUS", "VISA_CLASS")))
    with pytest.raises(base.SourceError, match="EMPLOYER_FEIN"):
        dol.count_cases(path, Q4)


def test_the_employer_list_names_each_number_once_and_writes_a_share_class_with_a_dash():
    numbers = [e for _, eins in EMPLOYERS for e in eins]
    tickers = [t for ts, _ in EMPLOYERS for t in ts]
    assert len(set(numbers)) == len(numbers) and all(re.fullmatch(r"\d{9}", e) for e in numbers)
    assert len(set(tickers)) == len(tickers) and all(re.fullmatch(r"[A-Z]+(-[A-Z])?", t) for t in tickers)


def test_a_run_serves_a_row_for_every_listed_ticker_and_quarter(sources):  # noqa: F811
    assert _run()["result"] == "changed"
    days = {date(2026, 6, 30), date(2026, 9, 30)}
    assert _served("GOOGL") == _served("GOOG") == dict.fromkeys(days, 2.0)         # every share class
    assert _served("WMT") == dict.fromkeys(days, 1.0)
    assert _served("NVDA") == dict.fromkeys(days, 0.0)                             # no filing is a 0, not a gap
    row = read.market_series([dol.series_id("WMT")])[0]
    assert row["source"] == "dol" and row["frequency"] == "quarterly"


def test_the_page_is_asked_once_a_week_and_a_workbook_once(sources):  # noqa: F811
    _run()
    assert len(sources.calls("dol.test")) == 3                                     # the page and two workbooks
    _run("2026-10-28")
    assert len(sources.calls("dol.test")) == 3
    _run("2026-11-02")                                                             # the next Monday: the page only
    assert len(sources.calls("dol.test")) == 4 and len(sources.calls(".xlsx")) == 2 + len(sources.calls("ssga.test"))


def test_an_edited_employer_list_reaches_the_stored_quarters_without_a_download(sources, monkeypatch):  # noqa: F811
    _run()
    monkeypatch.setattr(dol, "EMPLOYERS", ((("GOOGL", "GOOG"), {"770493581": "GOOGLE LLC"}),))
    calls = len(sources.calls("dol.test"))
    assert _run()["result"] == "changed"
    assert set(_served("GOOGL").values()) == {1.0} and len(sources.calls("dol.test")) == calls


def test_a_new_counting_rule_reads_the_stored_workbooks_again(sources, monkeypatch):  # noqa: F811
    _run()
    monkeypatch.setattr(dol, "RULE", dol.RULE + 1)
    monkeypatch.setattr(dol, "count_cases", lambda path, end: {"710794409": 7})
    calls = len(sources.calls("dol.test"))
    _run()
    assert set(_served("WMT").values()) == {7.0} and len(sources.calls("dol.test")) == calls


def test_one_bad_workbook_is_an_issue_and_the_other_quarter_is_served(sources):  # noqa: F811
    sources.routes.insert(0, ("FY2026_Q4.xlsx", b"<html>moved</html>", 200, {}))
    _run()
    assert set(_served("WMT")) == {date(2026, 6, 30)}
    assert [r["key"] for r in ops.rows("build_issues") if r["kind"] == "fetch_failed"] == ["dol:FY2026_Q4"]
    sources.routes.pop(0)
    _run()                                                                         # not kept, so asked for again
    assert set(_served("WMT")) == {date(2026, 6, 30), date(2026, 9, 30)}


def _damaged() -> bytes:
    """A whole zip whose sheet breaks some way into its rows; the sheet is long enough to open first."""
    whole = dol_fixture.workbook(dol_fixture.CASES * 40)
    with zipfile.ZipFile(io.BytesIO(whole)) as z:
        sheet = z.getinfo("xl/worksheets/sheet1.xml")
    at = sheet.header_offset + 30 + len(sheet.filename) + sheet.compress_size // 2
    return whole[:at] + bytes(8) + whole[at + 8:]


def test_an_error_in_the_middle_of_the_rows_is_a_source_error(tmp_path):
    path = tmp_path / "FY2026_Q4.xlsx"
    path.write_bytes(_damaged())
    with pytest.raises(base.SourceError, match="cannot be read"):
        dol.count_cases(path, Q4)


def test_a_damaged_download_is_not_kept_and_costs_its_own_quarter_only(sources):  # noqa: F811
    sources.routes.insert(0, ("FY2026_Q4.xlsx", _damaged(), 200, {}))
    _run()
    assert set(_served("WMT")) == {date(2026, 6, 30)}
    sources.routes.pop(0)
    _run()
    assert set(_served("WMT")) == {date(2026, 6, 30), date(2026, 9, 30)}


def test_counts_cut_off_before_their_sidecar_are_made_again(sources):  # noqa: F811
    _run()
    counts = base.raw_root() / "dol" / "lca" / "FY2026_Q4.counts.json"
    ms.meta_path(counts).unlink()
    _run()
    assert ms.meta_path(counts).exists() and len(_served("WMT")) == 2


def test_the_newest_eight_quarters_are_kept_and_a_gap_is_named(sources):  # noqa: F811
    quarters = [(y, q) for y in (2024, 2025, 2026) for q in (1, 2, 3, 4) if (y, q) != (2025, 3)]
    sources.routes.insert(0, ("foreign-labor/performance", dol_fixture.page(quarters), 200, {}))
    _run()
    assert min(_served("WMT")) == date(2024, 9, 30) and len(_served("WMT")) == 8 == len(sources.calls("/LCA_"))
    assert [r["detail"] for r in ops.rows("build_issues") if r["kind"] == "missing_quarter"] == [
        "the page links no workbook for the quarter before FY2025_Q4"]


def test_a_page_without_a_workbook_is_not_kept(sources):  # noqa: F811
    sources.routes.insert(0, ("foreign-labor/performance", b"<html>maintenance</html>", 200, {}))
    row = _run()
    assert row["result"] == "changed" and "dol" in row["note"] and _served("WMT") == {}
    sources.routes.pop(0)
    _run()
    assert len(_served("WMT")) == 2
