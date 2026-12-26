"""``lda/lobbying`` (#1864): the filing list read page by page and gone on with, the amendment that replaces its
report, and the company names. The filings are invented; their shape is LDA.gov's answer of 22 Dec 2026."""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.rcdata import ops, read, serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.ownership import common, lobbying

from . import ownership_fixture as ox


def _f(uuid, client="ACME INC.", kind="Q3", posted="2026-10-19T10:00:00-04:00", income=None, expenses=None,
       registrant=1, client_id=11):
    return {"filing_uuid": uuid, "filing_type": kind, "income": income, "expenses": expenses, "dt_posted": posted,
            "filing_document_url": f"https://lda.gov/filings/{uuid}/", "lobbying_activities": [],
            "registrant": {"id": registrant, "name": f"FIRM {registrant}"},
            "client": {"id": client_id, "name": client, "client_self_select": expenses is not None}}


class Lda:
    """The filing list of 2026 Q3 (every other quarter is empty), two filings a page."""

    def __init__(self, filings):
        self.filings, self.asked, self.before, self.extra = filings, [], {}, 0

    def __call__(self, request):
        q = request.url.params
        assert (q["ordering"], q["page_size"]) == ("dt_posted", "2")
        listed = self.filings if (q["filing_year"], q["filing_period"]) == ("2026", "third_quarter") else []
        page = int(q["page"])
        if listed:
            self.before.pop(page, lambda: None)()
        if listed:
            self.asked.append(page)
        rows = listed[2 * page - 2:2 * page]
        if page > 1 and not rows:
            return 404, b'{"detail": "Invalid page."}', {}
        import json
        return 200, json.dumps({"count": len(listed) + self.extra * bool(listed), "next": "more" if 2 * page < len(listed) else None,
                                "previous": None, "results": rows}).encode(), {}


@pytest.fixture
def lda(monkeypatch, http_mock):
    monkeypatch.setattr(lobbying, "PAGE_SIZE", 2)
    ox.make_spine(tickers=("ACME", "GOOG", "GOOGL", "TWIN", "TWNB"),
                  ciks={"ACME": "1", "GOOG": "2", "GOOGL": "2", "TWIN": "3", "TWNB": "4"})
    con = duckdb.connect(str(serving.live_path("spine")))
    con.execute("ALTER TABLE security ADD COLUMN name TEXT")
    con.executemany("UPDATE security SET name = ? WHERE ticker = ?", [
        ["Acme Inc", "ACME"], ["Alphabet Inc.", "GOOG"], ["Alphabet Inc.", "GOOGL"], ["Twin Corp", "TWIN"],
        ["Twin Holdings", "TWNB"]])
    con.close()
    api = Lda([_f("a", income="50000.00"), _f("b", kind="RR"), _f("c", registrant=2, expenses="900000.00")])
    http_mock.add("lda.gov/api/v1/filings/", api)
    return api


def _run(day="2026-11-20", **params) -> dict:
    return base.run_request({"dataset": lobbying.NAME, "params": {"as_of": day, **params}}, sleep=lambda s: None)


def _open_issues() -> list[tuple]:
    return [(r["kind"], r["key"]) for r in ops.open_issues(lobbying.NAME)[1]]


def _served(sql: str) -> list[tuple]:
    with serving.open_read("ownership") as con:
        return con.execute(sql).fetchall()


def test_a_run_reads_every_page_and_serves_the_reports_without_the_registrations(lda):
    row = _run()
    assert row["result"] == "changed" and row["source_as_of"] == "2026-10-19" and lda.asked == [1, 2]
    assert _served("SELECT filing_uuid, quarter, ticker, ticker_source, income, expenses, self_filed "
                   "FROM lobbying_filing ORDER BY filing_uuid") == [
        ("a", "2026q3", "ACME", "lda:name", 50000.0, None, False),
        ("c", "2026q3", "ACME", "lda:name", None, 900000.0, True)]


def test_the_next_run_asks_the_last_full_page_again_and_an_amendment_replaces_its_report(lda):
    _run()
    lda.filings.append(_f("d", kind="3A", posted="2026-11-21T09:00:00-05:00", registrant=2, expenses="950000.00"))
    lda.asked.clear()
    _run("2026-11-23")
    assert lda.asked == [1, 2]
    assert _served("SELECT filing_uuid, effective FROM lobbying_filing ORDER BY filing_uuid") == [
        ("a", True), ("c", False), ("d", True)]
    assert [r["filing_uuid"] for r in read.lobbying_filings(["ACME"])] == ["d", "a"]


def test_a_run_stops_at_its_share_and_the_next_goes_on(lda, monkeypatch):
    monkeypatch.setattr(lobbying, "MAX_PAGES", 1)
    row = _run()
    assert lda.asked == [1] and row["next_check_due"] == "2026-11-20"
    assert _served("SELECT filing_uuid, whole FROM lobbying_filing") == [("a", False)]
    assert read.lobbying_whole_quarters() == set()
    monkeypatch.setattr(lobbying, "MAX_PAGES", 200)
    _run()
    assert _served("SELECT filing_uuid, whole FROM lobbying_filing ORDER BY 1") == [("a", True), ("c", True)]
    assert read.lobbying_whole_quarters() == {"2026q3"}


def test_a_run_that_stops_right_after_a_full_last_page_leaves_the_quarter_not_whole(lda, monkeypatch):
    lda.filings.append(_f("d", registrant=3))             # [a, b] [c, d]: the last page is full
    _run()
    lda.filings.append(_f("e", registrant=4))
    monkeypatch.setattr(lobbying, "MAX_PAGES", 2)         # pages 1 and 2, not the new page 3
    _run("2026-11-23")
    assert set(_served("SELECT whole FROM lobbying_filing")) == {(False,)}


def test_a_list_that_grew_during_an_unfinished_second_reading_is_not_whole(lda, monkeypatch):
    lda.filings[:] = [_f(x, registrant=n) for n, x in enumerate("abcdef")]
    _run()
    lda.filings[:] = lda.filings[1:] + [_f(x, registrant=9 + n) for n, x in enumerate("ghij")]
    monkeypatch.setattr(lobbying, "MAX_PAGES", 2)         # page 2 differs, then page 1; the old page 3 says "last"
    _run("2026-11-23", allow_shrink=True)
    assert set(_served("SELECT whole FROM lobbying_filing")) == {(False,)}


def test_a_withdrawn_filing_has_the_quarter_read_again_from_its_first_page(lda, monkeypatch):
    lda.filings[:] = [_f(x, registrant=n) for n, x in enumerate("abcdef")]
    _run()
    del lda.filings[0]                                    # [b, c] [d, e] [f]: c moved to a page not asked again
    lda.asked.clear()
    monkeypatch.setattr(lobbying, "MAX_PAGES", 2)
    _run("2026-11-23", allow_shrink=True)
    assert lda.asked == [2, 1]
    monkeypatch.setattr(lobbying, "MAX_PAGES", 200)
    _run("2026-11-24", allow_shrink=True)
    assert lda.asked == [2, 1, 1, 2, 3]
    assert {r[0] for r in _served("SELECT filing_uuid FROM lobbying_filing")} == set("bcdef")


def test_a_list_that_moves_again_during_the_second_reading_starts_it_over(lda, monkeypatch):
    lda.filings[:] = [_f(x, registrant=n) for n, x in enumerate("abcdefgh")]
    _run()
    del lda.filings[0]
    monkeypatch.setattr(lobbying, "MAX_PAGES", 3)
    _run("2026-11-23", allow_shrink=True)                 # page 3 differs, then pages 1 and 2: [b, c] [d, e]
    del lda.filings[0]                                    # [c, d] [e, f] [g, h]: f left page 3 for page 2
    monkeypatch.setattr(lobbying, "MAX_PAGES", 200)
    lda.asked.clear()
    _run("2026-11-24", allow_shrink=True)
    assert lda.asked == [2, 1, 2, 3]
    assert {r[0] for r in _served("SELECT filing_uuid FROM lobbying_filing")} == set("cdefgh")


def test_a_page_past_the_new_end_no_longer_counts(lda):
    lda.filings[:] = [_f(x, registrant=n) for n, x in enumerate("abcde")]
    _run()
    del lda.filings[3:]                                   # [a, b] [c]: page 3 is gone
    _run("2026-11-23", allow_shrink=True)
    assert {r[0] for r in _served("SELECT filing_uuid FROM lobbying_filing")} == set("abc")


def test_a_last_page_that_empties_takes_its_filing_out(lda):
    lda.filings[:] = [_f(x, registrant=n) for n, x in enumerate("abcde")]
    _run()
    del lda.filings[4]                                    # [a, b] [c, d]: no other page changes
    _run("2026-11-23", allow_shrink=True)
    assert {r[0] for r in _served("SELECT filing_uuid FROM lobbying_filing")} == set("abcd")


def test_a_list_that_gets_shorter_while_it_is_read_is_read_again(lda):
    lda.filings[:] = [_f(x, registrant=n) for n, x in enumerate("abcdef")]
    lda.before = {2: lambda: lda.filings.pop(0)}          # a goes after page 1 was read: c moves to page 1
    _run()
    assert "c" not in {r[0] for r in _served("SELECT filing_uuid FROM lobbying_filing")}
    _run("2026-11-23", allow_shrink=True)
    assert {r[0] for r in _served("SELECT filing_uuid FROM lobbying_filing")} == set("bcdef")


def test_a_count_that_does_not_fit_is_an_issue_and_asks_for_one_second_reading(lda):
    lda.extra = 1                                         # the source says one more than it lists
    _run()
    assert _open_issues() == [("filings_missing", "2026q3")]
    lda.asked.clear()
    _run("2026-11-23")
    assert lda.asked == [1, 2] and lobbying._reread("2026q3") == {"page": None, "gap": 1}
    lda.extra = 0
    lda.filings.append(_f("d", registrant=3))
    _run("2026-11-24")
    assert _open_issues() == [] and lobbying._reread("2026q3") == {"page": None, "gap": 0}


def test_the_issue_closes_when_only_the_sources_count_is_put_right(lda):
    lda.extra = 1
    _run()
    _run("2026-11-23")
    lda.extra = 0
    _run("2026-11-24")
    assert _open_issues() == [] and lobbying._reread("2026q3") == {"page": None, "gap": 0}


def test_an_alias_the_spine_does_not_hold_is_said(lda):
    lda.filings.append(_f("d", client="AMAZON.COM SERVICES LLC", registrant=3))
    assert "alias ticker(s) the spine does not hold, left unnamed: amazoncom services (AMZN)" in _run()["note"]


def test_an_alias_follows_its_company_to_a_new_ticker_2784(lda, monkeypatch):
    """Paramount's PSKY became SKYD, and its 66 reports lost their company. An alias the spine holds stays, and a
    symbol another company gave up long ago names nobody."""
    con = duckdb.connect(str(serving.live_path("spine")))
    con.execute("CREATE TABLE security_history (ticker TEXT, gvkey TEXT, iid TEXT, field TEXT, value TEXT, "
                "valid_from DATE, valid_to DATE, source TEXT)")
    con.executemany("INSERT INTO security_history VALUES (?, ?, '01', 'tic', ?, ?, ?, 'wrds/sec_idhist')", [
        ["TWIN", "3", "OLDT", date(2001, 1, 1), date(2005, 1, 1)],
        ["TWIN", "3", "GONE", date(2005, 1, 1), date(2010, 1, 1)],
        ["ACME", "1", "OLDT", date(2020, 1, 1), date(2026, 10, 6)],
        ["ACME", "1", "GOOG", date(1999, 1, 1), date(2001, 1, 1)]])
    con.close()
    monkeypatch.setitem(lobbying.ALIASES, "acme services", "OLDT")
    monkeypatch.setitem(lobbying.ALIASES, "search", "GOOG")
    monkeypatch.setitem(lobbying.ALIASES, "left", "GONE")
    assert lobbying.key_tickers({"acme services", "search", "left"}) == {
        "acme services": ("ACME", "lda:alias"), "search": ("GOOG", "lda:alias"), "left": (None, None)}


def test_a_source_that_knows_no_first_page_hides_no_stored_page(lda, http_mock):
    _run()
    http_mock.routes[:] = [("lda.gov/api/v1/filings/", b"{}", 404, {})]
    assert _run("2026-11-23")["result"] in ("failed", "skipped")
    assert len(lobbying.pages("2026q3")) == 2


def test_a_backfill_types_a_stored_quarter_again(lda, monkeypatch):
    _run()
    monkeypatch.setattr(lobbying, "client_key", lambda name: "twin")
    base.run_request({"dataset": lobbying.NAME, "params": {"mode": "backfill", "from": "2026-07-01",
                                                           "to": "2026-11-20"}}, sleep=lambda s: None)
    assert {r[0] for r in _served("SELECT client_key FROM lobbying_filing")} == {"twin"}


def test_pages_a_failed_run_left_are_typed_by_the_next(lda, http_mock):
    answers = [lda, lambda r: (500, b"", {})]
    http_mock.routes[:] = [("lda.gov/api/v1/filings/", lambda r: (answers.pop(0) if len(answers) > 1 else answers[0])(r),
                            200, {})]
    assert _run()["result"] in ("failed", "skipped")
    assert not list(lobbying.parquet_dir().glob("quarter=*/part-0.parquet"))
    answers[:] = [lda]
    _run()
    assert len(_served("SELECT 1 FROM lobbying_filing")) == 2


@pytest.mark.parametrize("name, key", [
    ("META PLATFORMS, INC. AND VARIOUS SUBSIDIARIES", "meta platforms"),
    ("AT&T SERVICES INC AND ITS AFFILIATES", "at and t services"),
    ("THE CIGNA GROUP AND SUBSIDIARIES (FORMERLY CIGNA CORPORATION AND SUBSIDIARIES)", "cigna"),
    ("DOW CHEMICAL COMPANY DBA DOW", "dow chemical"), ("ORACLE AMERICA INC. FKA ORACLE CORPORATION", "oracle america"),
    ("UPS (UNITED PARCEL SERVICE)", "ups"), ("CVS HEALTH (AND SUBSIDIARIES)", "cvs health"),
    ("FIRM LLC ON BEHALF OF ACME INC.", "firm llc on behalf of acme"), (None, "")])
def test_a_client_name_is_cleaned(name, key):
    assert lobbying.client_key(name) == key


@pytest.mark.parametrize("name, ticker", [
    ("AMAZON.COM SERVICES LLC", "AMZN"), ("GOOGLE CLIENT SERVICES LLC", "GOOGL"), ("ALTRIA CLIENT SERVICES LLC", "MO"),
    ("CHEVRON U.S.A. INC.", "CVX"), ("T-MOBILE USA, INC.", "TMUS"), ("JOHNSON & JOHNSON SERVICES INC", "JNJ"),
    ("PMI US CORPORATE SERVICES INC. (FKA PMI GLOBAL SERVICES INC.)", "PM"), ("MASTERCARD WORLDWIDE", "MA"),
    ("EXXON MOBIL CORP", "XOM"), ("PACIFIC GAS AND ELECTRIC COMPANY", "PCG"), ("TRANSCANADA PIPELINES, LTD", "TRP"),
    ("TARGET CORPORATION", "TGT"), ("BLUE OWL CAPITAL INC.", "OWL"), ("THE TORO COMPANY", "TTC"),
    ("UBS GROUP AG", "UBS"), ("INTERNATIONAL PAPER", "IP"), ("U.S. BANCORP", "USB"),
    ("STATE STREET BANK AND TRUST COMPANY", "STT"), ("UNION PACIFIC RAILROAD COMPANY", "UNP"),
    ("ROCKET LAB USA, INC.", "RKLB"), ("NORTHROP GRUMMAN SYSTEMS CORPORATION", "NOC"),
    ("FRESENIUS MEDICAL CARE NORTH AMERICA", "FMS"), ("HONEYWELL AEROSPACE US LLC", "HONA"),
    ("GENERAL MILLS SERVICES INC. (FKA GENERAL MILLS)", "GIS"),
    ("COGNIZANT TECHNOLOGY SOLUTIONS U.S. CORPORATION", "CTSH"), ("RIO TINTO SERVICES, INC.", "RIO"),
    ("WASTE CONNECTIONS US, INC.", "WCN"), ("NATIONAL GRID USA", "NGG"),
    ("CHARTER COMMUNICATIONS OPERATING, LLC", "CHTR"), ("VENTURE GLOBAL LNG", "VG"), ("T-MOBILE", "TMUS"),
    ("DUKE ENERGY BUSINESS SERVICES LLC", "DUK"), ("BEONE MEDICINES USA, INC. (FKA BEIGENE USA, INC.)", "ONC"),
    ("LIVE OAK BANK", "LOB"), ("ELBIT SYSTEMS OF AMERICA", "ESLT"), ("D-WAVE GOVERNMENT, INC", "QBTS"),
    ("TARGA RESOURCES PARTNERS LP", "TRGP"), ("ENERGY TRANSFER PARTNERS", "ET"),
    ("GENERAL DYNAMICS LAND SYSTEMS INC.", "GD"), ("CONSOLIDATED EDISON COMPANY OF NEW YORK INC", "ED"),
    ("BERKSHIRE HATHAWAY ENERGY", "BRK-B"), ("RAI SERVICES COMPANY", "BTI"),
    ("PARAMOUNT SKYDANCE CORPORATION", "SKYD"), ("PARAMOUNT GLOBAL (FORMERLY VIACOMCBS INC.)", "SKYD"),
    ("HONEYWELL TECHNOLOGIES, FORMERLY REPORTED AS, HONEYWELL INTERNATIONAL INC.", "HON")])
def test_the_large_filers_have_an_alias(name, ticker):
    assert lobbying.ALIASES[lobbying.client_key(name)] == ticker


@pytest.mark.parametrize("filed, listed", [
    ("META PLATFORMS, INC. AND VARIOUS SUBSIDIARIES", "Meta Platforms, Inc."),
    ("RTX CORPORATION AND AFFILIATES", "RTX Corp"),
    ("VERIZON COMMUNICATIONS INC AND VARIOUS SUBSIDIARIES", "VERIZON COMMUNICATIONS INC"),
    ("EXXON MOBIL CORP", "EXXON MOBIL CORP"), ("JPMORGAN CHASE HOLDINGS LLC", "JPMORGAN CHASE & CO"),
    ("THE CIGNA GROUP AND SUBSIDIARIES (FORMERLY CIGNA CORPORATION AND SUBSIDIARIES)", "Cigna Group")])
def test_a_large_filer_meets_its_listed_name(filed, listed):
    assert lobbying.client_key(filed) == lobbying.normalise_sponsor(listed)


def test_a_name_two_companies_share_or_a_blocked_name_takes_no_ticker(lda, monkeypatch):
    monkeypatch.setitem(lobbying.ALIASES, "acme", None)
    got = lobbying.key_tickers({"twin", "acme", "alphabet", "google client services", "amazoncom services", "nobody"})
    assert got == {"twin": (None, None), "acme": (None, None), "alphabet": ("GOOG", "lda:name"),
                   "google client services": ("GOOGL", "lda:alias"), "amazoncom services": (None, None),
                   "nobody": (None, None)}


def test_a_company_takes_the_share_class_on_the_list(lda, monkeypatch):
    """23 Dec 2026: the first by the alphabet named Comcast CCZ (a note) and Novo Nordisk NONOF."""
    monkeypatch.setattr(read, "my_universe_tickers", lambda *_a: ["GOOGL"])
    assert lobbying.key_tickers({"alphabet"}) == {"alphabet": ("GOOGL", "lda:name")}


def test_the_notes_dollars_count_a_company_once(lda, monkeypatch):
    """The company's own 9 million already hold the 5 million its outside firm reports, under another name too."""
    monkeypatch.setitem(lobbying.ALIASES, "acme services", "ACME")
    lda.filings[:] = [_f("a", income="5000000.00"), _f("c", "ACME SERVICES LLC", registrant=2, expenses="9000000.00")]
    _run()
    assert "lobbying: 2 of 2 reports name a listed company, $9M of $9M" in ops.latest_check(lobbying.NAME)["note"]


def test_the_quarters_asked_are_the_ones_that_ended():
    assert lobbying.ended_quarters(date(2027, 1, 1), 3) == ["2026q4", "2026q3", "2026q2"]
    assert lobbying.quarter_of(date(2026, 12, 31)) == "2026q4"


def test_a_company_is_read_by_any_of_its_share_classes(lda):
    assert read.company_tickers("goog") == ["GOOG", "GOOGL"] and read.company_tickers("ZZZ") == ["ZZZ"]
    assert common.spine_names()["ACME"] == "Acme Inc"
