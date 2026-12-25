"""#1864: lobbying spend in the 13F row's detail, from LDA.gov's quarterly reports; the rows are invented here, the
dataset's own tests are ``rcdata/tests/test_ownership_lobbying.py``."""
from __future__ import annotations

from datetime import date

from revenuechaser.core import ownership
from revenuechaser.module_sec_13f import report

TODAY = date(2026, 12, 22)


def _r(quarter="2026q3", filer="ACME INC", income=None, expenses=None, **kw):
    return {"quarter": quarter, "registrant_name": filer, "registrant_id": filer,
            "filing_type": f"Q{quarter[5]}", "client_name": "ACME INC", "income": income,
            "expenses": expenses, "fetched_at": 1_797_940_800.0, **kw}


def test_the_in_house_amount_stands_alone_and_the_outside_firms_are_listed_not_added():
    v = report.lobbying_view([_r(filer="FIRM A", income=60_000.0), _r(expenses=2_000_000.0),
                              _r(filer="ACME SUB", expenses=500_000.0)], TODAY)
    assert v["newest"] == {"quarter": "2026q3", "amount": 2_500_000.0, "in_house": True, "partial": False}
    assert [(f["filer"], f["counted"]) for f in v["filers"]] == [("ACME INC", True), ("ACME SUB", True),
                                                                ("FIRM A", False)]


def test_without_an_in_house_report_the_firms_income_is_summed():
    v = report.lobbying_view([_r(filer="FIRM A", income=60_000.0), _r(filer="FIRM B", income=40_000.0),
                              _r(filer="FIRM C")], TODAY)
    assert (v["newest"]["amount"], v["newest"]["in_house"], v["total"]) == (100_000.0, False, 2)


def test_there_are_eight_slots_of_ended_quarters_and_a_quarter_with_no_report_stays_empty():
    v = report.lobbying_view([_r("2026q3", expenses=1.0), _r("2026q1", expenses=3.0), _r("2026q4", expenses=9.0)],
                             TODAY)
    assert [q["quarter"] for q in v["quarters"]] == ["2024q4", "2025q1", "2025q2", "2025q3", "2025q4", "2026q1",
                                                     "2026q2", "2026q3"]
    assert [q["amount"] for q in v["quarters"]][-3:] == [3.0, None, 1.0]


def test_a_quarter_whose_reports_still_arrive_is_partial_and_not_the_newest():
    rows = [_r("2026q4", expenses=5.0), _r("2026q3", expenses=7.0)]
    v = report.lobbying_view(rows, date(2027, 1, 26))
    assert v["quarters"][-1] == {"quarter": "2026q4", "amount": 5.0, "in_house": True, "partial": True}
    assert v["newest"]["quarter"] == "2026q3"
    assert report.lobbying_view(rows, date(2027, 1, 27))["newest"]["quarter"] == "2026q4"


def test_a_quarter_that_lost_its_in_house_report_is_partial_not_a_fall():
    rows = [_r("2026q1", expenses=9.0), _r("2026q2", expenses=8.0), _r("2026q3", filer="FIRM A", income=1.0)]
    v = report.lobbying_view(rows, TODAY)
    assert [(q["amount"], q["partial"]) for q in v["quarters"]][-3:] == [(9.0, False), (8.0, False), (1.0, True)]
    assert v["newest"]["quarter"] == "2026q2"


def test_an_in_house_report_that_stays_away_marks_one_quarter_and_then_counts_as_ended():
    """#2784: IFF's own registrant went silent without a termination, and the mark stayed for good."""
    rows = [_r("2026q1", expenses=9.0), _r("2026q2", filer="FIRM A", income=2.0),
            _r("2026q3", filer="FIRM A", income=1.0)]
    v = report.lobbying_view(rows, TODAY)
    assert [q["partial"] for q in v["quarters"]][-3:] == [False, True, False] and v["newest"]["quarter"] == "2026q3"
    back = [_r("2025q3", expenses=9.0), _r("2026q1", expenses=8.0), _r("2026q3", filer="FIRM A", income=1.0)]
    assert [q["partial"] for q in report.lobbying_view(back, TODAY)["quarters"]][-5:] == [
        False, True, False, True, False]                 # a quarter with no report at all is marked too


def test_a_quarter_still_arriving_or_not_fetched_is_no_silent_one():
    rows = [_r("2026q2", expenses=9.0), _r("2026q3", "FIRM A", income=2.0), _r("2026q4", "FIRM A", income=1.0)]
    v = report.lobbying_view(rows, date(2027, 2, 20), whole={"2026q2", "2026q4"})
    assert [q["partial"] for q in v["quarters"]][-3:] == [False, True, True] and v["newest"]["quarter"] == "2026q2"


def test_a_quarter_not_read_to_its_end_is_partial_and_not_the_newest():
    v = report.lobbying_view([_r("2026q2", expenses=8.0), _r("2026q3", expenses=1.0)], TODAY, whole={"2026q2"})
    assert [q["partial"] for q in v["quarters"]][-2:] == [False, True] and v["newest"]["quarter"] == "2026q2"
    v = report.lobbying_view([_r("2026q2", expenses=8.0)], TODAY, whole={"2026q2"})      # on a page not read
    assert (v["quarters"][-1]["amount"], v["quarters"][-1]["partial"]) == (None, True)


def test_a_company_that_ended_its_own_reports_is_complete_with_its_outside_firms():
    rows = [_r("2026q1", expenses=9.0, self_filed=True, filing_type="Q1"),
            _r("2026q2", expenses=3.0, self_filed=True, filing_type="2T"), _r("2026q3", filer="FIRM A", income=1.0)]
    v = report.lobbying_view(rows, TODAY)
    assert [q["partial"] for q in v["quarters"]][-3:] == [False] * 3 and v["newest"]["quarter"] == "2026q3"


def test_a_subsidiarys_termination_does_not_excuse_the_companys_missing_report():
    rows = [_r("2026q2", expenses=9.0), _r("2026q2", filer="ACME SUB", expenses=1.0),
            _r("2026q3", "FIRM A", income=1.0), _r("2026q3", "ACME SUB", self_filed=True, filing_type="3T")]
    assert report.lobbying_view(rows, TODAY)["quarters"][-1]["partial"]


def test_a_missing_report_of_the_larger_of_two_own_registrants_is_marked():
    rows = [_r("2026q2", expenses=9.0), _r("2026q2", "ACME SUB", expenses=1.0), _r("2026q3", "ACME SUB", expenses=1.0)]
    v = report.lobbying_view(rows, TODAY)
    assert v["quarters"][-1]["partial"] and v["newest"]["quarter"] == "2026q2"


def test_an_own_report_without_an_amount_is_not_a_missing_one():
    rows = [_r("2026q2", expenses=9.0), _r("2026q3", self_filed=True), _r("2026q3", "FIRM A", income=1.0)]
    assert not report.lobbying_view(rows, TODAY)["quarters"][-1]["partial"]


def test_a_registrant_that_spent_before_is_known_without_the_self_filed_mark():
    rows = [_r("2026q1", expenses=9.0), _r("2026q2", filing_type="2T"), _r("2026q2", "FIRM A", income=2.0),
            _r("2026q3", "FIRM A", income=1.0)]
    assert [q["partial"] for q in report.lobbying_view(rows, TODAY)["quarters"]][-3:] == [False] * 3


def test_a_company_with_no_amount_has_no_section():
    assert report.lobbying_view([], TODAY)["quarters"] == []
    assert report.lobbying_view([_r()], TODAY)["quarters"] == []


def test_the_extras_route_carries_the_lobbying_of_the_whole_company(monkeypatch):
    from revenuechaser.app import dashboard
    from revenuechaser.rcdata import read as rcread
    asked = []
    monkeypatch.setattr(ownership, "sec13f_ticker_extras", lambda t: {"options": [], "prn": []})
    monkeypatch.setattr(rcread, "company_tickers", lambda t: ["GOOG", "GOOGL"])
    monkeypatch.setattr(rcread, "lobbying_filings", lambda tickers: asked.append(tickers) or [])
    dashboard.app.config["TESTING"] = True
    body = dashboard.app.test_client().get("/api/sec_13f/goog/extras").get_json()
    assert body["ok"] and body["lobbying"]["quarters"] == [] and asked == [["GOOG", "GOOGL"]]


def test_a_broken_store_gives_no_section(monkeypatch):
    from revenuechaser.rcdata import read as rcread

    def broken(*a):
        raise OSError("no ownership store")
    monkeypatch.setattr(rcread, "company_tickers", broken)
    assert ownership.lobbying("AAPL") == []
    monkeypatch.setattr(rcread, "lobbying_whole_quarters", broken)
    assert ownership.lobbying_whole_quarters() is None          # not "no quarter is whole"


def test_the_detail_draws_the_section_with_the_sources_own_words():
    assert "if(hasL){ lobbying(box, d.lobbying); }" in report.EXTRAS_JS
    assert ("Senate Office of Public Records cannot vouch for the data or analyses derived from these data after the "
            "data have been retrieved from LDA.gov.") in report.EXTRAS_JS
