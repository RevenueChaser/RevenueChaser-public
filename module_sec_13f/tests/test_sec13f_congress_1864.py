"""#1864: the 13F board's Congress tab. The trades of the House and Senate reports filed in the last year; the rows are
invented here, the builders' own tests (``rcdata/tests/test_ownership_house.py``, ``..._senate.py``) make real ones."""
from __future__ import annotations

from datetime import timedelta

import pytest

from revenuechaser.core import calendar, ownership
from revenuechaser.module_sec_13f import report

HOUSE_URL = "https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/2026/1.pdf"


def _t(ticker="NVDA", report_id="1", filed="2026-12-18", traded="2026-12-01", line=1, **kw):
    return {"chamber": "House", "report_id": report_id, "office": "CA11", "filer_name": "Ann Example",
            "filing_date": filed, "report_status": "ok", "line": line, "owner": "spouse", "asset_name": "NVIDIA Corp",
            "asset_type": "ST", "ticker": ticker, "txn_type": "buy", "txn_type_raw": "P", "transaction_date": traded,
            "amount_range": "$15,001 - $50,000", "amount_min": 15001.0, "amount_max": 50000.0, "url": HOUSE_URL, **kw}


def test_a_trade_reads_as_one_row_with_its_lag_and_link():
    [row] = report.congress_view([_t()])["rows"]
    assert row == {"ticker": "NVDA", "asset": "NVIDIA Corp", "tag": None, "member": "Ann Example",
                   "office": "House · CA-11", "owner": "spouse", "type": "buy", "type_raw": "P",
                   "amount": "$15K–50K", "traded": "2026-12-01", "date_bad": False, "filed": "2026-12-18", "lag": 17,
                   "url": HOUSE_URL}


def test_the_newest_filing_comes_first_then_the_newest_trade():
    rows = [_t("A", filed="2026-12-01", traded="2026-11-20"), _t("B", filed="2026-12-18", traded="2026-11-01"),
            _t("C", filed="2026-12-18", traded="2026-12-10")]
    assert [r["ticker"] for r in report.congress_view(rows)["rows"]] == ["C", "B", "A"]


def test_a_trade_on_two_reports_is_shown_once_from_the_first_and_two_equal_lines_of_one_report_stay():
    rows = [_t(report_id="late", filed="2026-12-18"), _t(report_id="early", filed="2026-12-05"),
            _t(report_id="early", filed="2026-12-05", line=2)]
    view = report.congress_view(rows)
    assert [r["filed"] for r in view["rows"]] == ["2026-12-05", "2026-12-05"] and view["repeats"] == 1


def test_equal_trades_in_two_accounts_are_two_trades():
    view = report.congress_view([_t(report_id="a", account="IRA"), _t(report_id="b", account="Trust")])
    assert (len(view["rows"]), view["repeats"]) == (2, 0)


def test_a_trade_date_after_the_filing_is_not_shown():
    [row] = report.congress_view([_t(traded="3031-04-30")])["rows"]
    assert (row["traded"], row["date_bad"], row["lag"]) == (None, True, None)


def test_assets_with_no_ticker_are_counted_and_an_option_is_tagged():
    view = report.congress_view([_t(None, asset_type="GS"), _t("AAPL", asset_type="OP"),
                                 _t("MSFT", asset_type="Stock", chamber="Senate", office="Example, Ann (Senator)")])
    assert view["no_ticker"] == 1
    assert {r["ticker"]: (r["tag"], r["office"]) for r in view["rows"]} == {
        "AAPL": ("option", "House · CA-11"), "MSFT": (None, "Senate")}


def test_a_repeated_trade_with_no_ticker_counts_as_no_ticker_and_not_as_shown_once():
    view = report.congress_view([_t(None, report_id="a"), _t(None, report_id="b")])
    assert (view["rows"], view["no_ticker"], view["repeats"]) == ([], 2, 0)


def test_a_link_to_another_host_is_dropped():
    rows = [_t("A", url="javascript:alert(1)"), _t("B", url="https://disclosures-clerk.house.gov.example.com/x")]
    assert {r["url"] for r in report.congress_view(rows)["rows"]} == {None}


def test_the_paper_reports_are_listed_apart():
    paper = {**_t(None), "report_status": "paper", "line": None, "transaction_date": None}
    view = report.congress_view([paper])
    assert view["rows"] == [] and view["no_ticker"] == 0
    assert view["paper"] == [{"member": "Ann Example", "office": "House · CA-11", "filed": "2026-12-18",
                              "url": HOUSE_URL}]


@pytest.mark.parametrize("lo, hi, raw, want", [
    (1001.0, 15000.0, "$1,001 - $15,000", "$1K–15K"), (500001.0, 1000000.0, "", "$500K–1M"),
    (50000001.0, None, "Over $50,000,000", "over $50M"), (1001.0, None, "$1,001 -", "$1,001 -"), (224.0, 224.0, "$224.00", "$224"),
    (None, None, None, "—")])
def test_the_amount_bands_in_short(lo, hi, raw, want):
    assert report._band(lo, hi, raw) == want


def _client():
    from revenuechaser.app import dashboard
    dashboard.app.config["TESTING"] = True
    return dashboard.app.test_client()


def test_the_route_answers_the_trades_and_says_when_the_store_cannot_be_read(monkeypatch):
    monkeypatch.setattr(ownership, "congress_reports", lambda: [_t()])
    body = _client().get("/api/sec_13f/congress").get_json()
    assert body["ok"] and body["days"] == 365 and [r["ticker"] for r in body["rows"]] == ["NVDA"]
    monkeypatch.setattr(ownership, "congress_reports", lambda: None)
    answer = _client().get("/api/sec_13f/congress")
    assert answer.status_code == 503 and answer.get_json()["ok"] is False


def test_the_reader_asks_for_a_year_and_a_broken_store_is_not_an_empty_one(monkeypatch):
    from revenuechaser.rcdata import read as rcread
    asked = []
    monkeypatch.setattr(rcread, "congress_reports", lambda since: asked.append(since) or [])
    assert ownership.congress_reports() == [] and asked == [calendar.today_ny() - timedelta(days=365)]

    def broken(since):
        raise OSError("no ownership store")
    monkeypatch.setattr(rcread, "congress_reports", broken)
    assert ownership.congress_reports() is None


def test_the_board_has_a_congress_tab():
    page = report.render_sec13f_dashboard({}, {})
    assert 'data-tab="congress"' in page and '<div id="pane-congress" hidden>' in page
    assert "'/api/sec_13f/congress'" in page and "location.hash === '#congress'" in page
