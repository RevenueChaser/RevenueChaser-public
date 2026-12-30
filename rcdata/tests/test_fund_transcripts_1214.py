"""``earnings_transcript`` (#1214): Alpha Vantage's earnings-call transcripts, one request per fiscal quarter.

The provider's key travels in the query string only; these tests also pin that it is never stored or noted.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.rcdata.build.fundamentals.av_earnings import fiscal_of as _real_fiscal_of

from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import av_earnings, av_estimates, transcripts

from . import fund_fixture as fx

KEY = "av-test-key-not-a-real-one"


def call(turns) -> str:
    import json
    return json.dumps({"symbol": "MSFT", "quarter": "2025Q1",
                       "transcript": [{"speaker": s, "title": t, "content": c, "sentiment": 0.0}
                                      for s, t, c in turns]})


MEASURED = call([("Brett Iversen", "Vice President of Investor Relations", "Good afternoon, and welcome."),
                 ("Satya Nadella", "CEO", "We are off to a solid start to our fiscal year."),
                 ("Amy Hood", "CFO", "Revenue was $65.6 billion, up 16%."),
                 ("Operator", "Operator", "We will now open the line for questions."),
                 ("Keith Weiss", "Analyst", "Can you unpack the guidance assumption?"),
                 ("Satya Nadella", "CEO", "It assumes no change in pricing.")])

HISTORY = [{"cik": "789019", "period_end": date(2024, 9, 30), "report_date": date(2024, 10, 30),
            "fiscal_year": 2025, "fiscal_quarter": 1},
           {"cik": "789019", "period_end": date(2024, 6, 30), "report_date": date(2024, 7, 30),
            "fiscal_year": 2024, "fiscal_quarter": 4},
           {"cik": "46619", "period_end": date(2024, 10, 31), "report_date": date(2024, 12, 18),
            "fiscal_year": 2024, "fiscal_quarter": 4}]


FISCAL = {"MSFT": {"fiscal_year_end_month": 6, "latest_label": "2025Q1", "latest_report_date": date(2024, 10, 30)},
          "HEI": {"fiscal_year_end_month": 10, "latest_label": "2024Q4", "latest_report_date": date(2024, 12, 18)}}

#: MSFT's EARNINGS answer, shaped as measured (annual row 0 may be year-to-date; the June year end is rows 1-3).
EARNINGS = {"symbol": "MSFT",
            "annualEarnings": [{"fiscalDateEnding": "2024-09-30", "reportedEPS": "3.30"},
                               {"fiscalDateEnding": "2024-06-30", "reportedEPS": "11.80"},
                               {"fiscalDateEnding": "2023-06-30", "reportedEPS": "9.68"},
                               {"fiscalDateEnding": "2022-06-30", "reportedEPS": "9.21"}],
            "quarterlyEarnings": [{"fiscalDateEnding": "2024-09-30", "reportedDate": "2024-10-30",
                                   "reportedEPS": "3.30", "estimatedEPS": "3.10", "surprise": "0.2",
                                   "surprisePercentage": "6.45", "reportTime": "post-market"},
                                  {"fiscalDateEnding": "2024-06-30", "reportedDate": "2024-07-30",
                                   "reportedEPS": "2.95", "estimatedEPS": "2.93", "surprise": "0.02",
                                   "surprisePercentage": "0.68", "reportTime": "post-market"}]}


@pytest.fixture
def av(monkeypatch, http_mock):
    monkeypatch.setenv("RC_ALPHAVANTAGE_BASE", "https://av.test")
    monkeypatch.setenv("ALPHAVANTAGE_API_KEY", KEY)
    fx.spine()
    # The fiscal label comes from another dataset's served table; these tests are about the fetch, so the label
    # source is given directly rather than by building the whole fundamentals file for it.
    from revenuechaser.rcdata import read
    monkeypatch.setattr(read, "earnings_report_history", lambda **kw: list(HISTORY))
    monkeypatch.setattr(read, "earnings_events", lambda **kw: [])
    # Alpha Vantage's own labels, as its EARNINGS answers on disk give them (#1870); the fetch tests below are about
    # the calls, so the answers are taken as held. ``test_a_company_with_no_av_answer_...`` asks one for real.
    monkeypatch.setattr(av_earnings, "fiscal_of", lambda t: FISCAL.get(t))
    # The estimates lane of the same run has its own tests (``test_fund_av_estimates_2778``).
    monkeypatch.setattr(av_estimates, "companies", lambda *a: [])
    return http_mock


@pytest.fixture
def october_2026(monkeypatch):
    """The clock at the day the runs below are made for: which quarter counts as old depends on the year (#3054)."""
    from datetime import datetime, timezone

    from revenuechaser.core import calendar
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 10, 28, 16, 0, tzinfo=timezone.utc))


def _raw_bytes() -> bytes:
    return b"".join(p.read_bytes() for p in base.raw_root().rglob("*") if p.is_file())


# ── The label ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_label_is_alpha_vantages_own_from_its_earnings_answer():
    """#1870 (avo, 7 Dec 2026 11:07 Amsterdam: "direk AV nin verdigine gore yapalim"): the quarter asked is the
    one Alpha Vantage names, from the fiscal year end and the newest reported quarter of its own EARNINGS answer."""
    import json
    cal = av_earnings.fiscal(json.dumps(EARNINGS))
    assert cal == {"fiscal_year_end_month": 6, "latest_period_end": date(2024, 9, 30),
                   "latest_report_date": date(2024, 10, 30), "latest_label": "2025Q1",
                   "previous_label": "2024Q4"}


def test_a_fiscal_year_ending_january_to_may_is_named_by_the_year_it_ends():
    """Measured: NVDA's October 2026 quarter is "the third quarter of fiscal 2027"; LULU's July 2025 quarter (Alpha
    Vantage's month end) is ``2026Q2``; CASY (April) ``2026Q1``. A December year end keeps its calendar year."""
    assert av_earnings.label_of(date(2026, 10, 31), 1) == "2027Q3"
    assert av_earnings.label_of(date(2025, 7, 31), 1) == "2026Q2"
    assert av_earnings.label_of(date(2025, 8, 3), 1) == "2026Q2"           # a 52-week end in a month's first week
    assert av_earnings.label_of(date(2025, 7, 31), 4) == "2026Q1"
    assert av_earnings.label_of(date(2026, 12, 31), 12) == "2026Q4"
    assert av_earnings.label_of(date(2026, 11, 30), 12) is None             # not a whole quarter from the year end


def test_who_is_asked_and_under_which_label():
    tickers = {"789019": ["MSFT"], "46619": ["HEI"]}
    pairs, ask = transcripts.wanted(HISTORY, tickers, FISCAL.get)
    assert pairs == [("HEI", "2024Q4"), ("MSFT", "2025Q1")] and ask == []
    newer = HISTORY + [{"cik": "46619", "period_end": date(2025, 1, 31), "report_date": date(2025, 3, 5)}]
    pairs, ask = transcripts.wanted(newer, tickers, FISCAL.get)
    assert pairs == [("MSFT", "2025Q1")] and ask == ["HEI"]              # HEI reported after its answer
    assert transcripts.wanted(HISTORY, tickers, lambda t: None) == ([], ["HEI", "MSFT"])


def test_a_company_with_no_av_answer_gets_its_earnings_asked_first_then_the_call_under_that_label(av, monkeypatch):
    monkeypatch.setattr(av_earnings, "fiscal_of", _real_fiscal_of)      # no answer on disk yet
    av.add("function=EARNINGS&", EARNINGS)
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28", names=["MSFT"])
    asked = [(r.url.params.get("function"), r.url.params.get("quarter")) for r in av.requests]
    assert asked == [("EARNINGS", None), ("EARNINGS_CALL_TRANSCRIPT", "2025Q1")], asked
    assert transcripts.held("MSFT", "2025Q1")
    assert av_earnings.fiscal_of("MSFT")["latest_label"] == "2025Q1"


def test_what_a_call_says_it_is_is_read_from_its_first_turns():
    turns = [{"content": "Good afternoon."}, {"content": "Welcome to the third quarter of fiscal 2027 call."}]
    assert transcripts.spoken_label(turns) == "2027Q3"
    assert transcripts.spoken_label([{"content": "Results for fiscal year 2025 second quarter."}]) == "2025Q2"
    assert transcripts.spoken_label([{"content": "Thank you all for joining."}]) is None


def test_what_the_call_says_it_is_is_kept_beside_the_file(av):
    av.add("av.test/query", call([("Op", "Operator", "Welcome."),
                                  ("CEO", "CEO", "Our first quarter of fiscal 2025 was solid.")]))
    fx.run(transcripts.NAME, "2026-10-28")
    from revenuechaser.rcdata.build.fundamentals import common
    assert base.read_raw_json(common.meta_path(transcripts.raw_path("MSFT", "2025Q1")))["spoken"] == "2025Q1"


def test_a_company_we_hold_no_ticker_for_is_left_out():
    assert transcripts.wanted(HISTORY, {}, FISCAL.get) == ([], [])


# ── The answer ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_turns_are_stored_in_the_order_spoken_with_the_providers_own_sentiment(av):
    av.add("av.test/query", MEASURED)
    check = fx.run(transcripts.NAME, "2026-10-28")
    assert check["result"] == "changed", check["note"]
    rows = fx.q("SELECT ticker, quarter, seq, title, content, provider_sentiment, source FROM earnings_transcript "
                "WHERE ticker = 'MSFT' ORDER BY seq")
    assert [(r[2], r[3]) for r in rows] == [(0, "Vice President of Investor Relations"), (1, "CEO"), (2, "CFO"),
                                            (3, "Operator"), (4, "Analyst"), (5, "CEO")]
    assert rows[1][4] == "We are off to a solid start to our fiscal year."
    assert rows[0][:2] == ("MSFT", "2025Q1") and rows[0][5] == 0.0 and rows[0][6] == transcripts.NAME


def test_the_key_is_in_the_request_only_and_never_in_a_raw_file_or_a_note(av):
    av.add("av.test/query", MEASURED)
    check = fx.run(transcripts.NAME, "2026-10-28")
    assert any(r.url.params.get("function") == transcripts.FUNCTION for r in av.requests)
    assert KEY.encode() not in _raw_bytes() and KEY not in (check["note"] or "")


def test_no_key_asks_nothing_and_says_so(av, monkeypatch):
    monkeypatch.delenv("ALPHAVANTAGE_API_KEY")
    check = fx.run(transcripts.NAME, "2026-10-28")
    assert "no ALPHAVANTAGE_API_KEY" in check["note"]
    assert not av.requests
    assert "missing_key" in [i["kind"] for i in ops.open_issues(transcripts.NAME)[1]]


@pytest.mark.parametrize("body", ['{"Information": "premium endpoint"}',
                                  '{"Note": "Thank you for using Alpha Vantage!"}',
                                  '{"Error Message": "Invalid API call"}'])
def test_a_refusal_is_not_an_empty_call_so_nothing_is_kept_and_the_name_is_asked_again(av, body):
    """Measured 21 Nov 2026: ``NVDA`` ``2025Q4`` answered ``{"Information": ...}`` with no ``transcript``. Keeping
    that as "this company has no call" would write a false absence and never retry, because a raw file on disk is
    this dataset's resume marker."""
    av.add("av.test/query", body)
    fx.run(transcripts.NAME, "2026-10-28")
    assert not list(base.raw_root().rglob("*.json.gz"))
    assert not transcripts.held("MSFT", "2025Q1")


def test_an_answer_with_no_turns_keeps_nothing_either(av):
    av.add("av.test/query", '{"symbol": "MSFT", "quarter": "2025Q1", "transcript": []}')
    fx.run(transcripts.NAME, "2026-10-28")
    assert not list(base.raw_root().rglob("*.json.gz"))


# ── The budget ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_quarter_already_on_disk_is_never_fetched_again(av):
    """A past quarter's call does not change, so the raw file is the resume marker: the second run spends the
    day's budget on the names it has not got, not on the ones it has."""
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28")
    first = len(av.requests)
    assert transcripts.held("MSFT", "2025Q1")
    fx.run(transcripts.NAME, "2026-10-29")
    assert len(av.requests) == first          # nothing left that is missing


def test_a_request_that_names_tickers_asks_those_and_no_others(av):
    """The day cap is 25 requests for every Alpha Vantage dataset together, so "fill this one name now" has to be
    a thing a request can say rather than a wait for the backfill to reach it (#265, ``honours_scope``)."""
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28", names=["MSFT"])
    asked = {r.url.params.get("symbol") for r in av.requests}
    assert asked == {"MSFT"}                  # HEI is in the universe and has a reported quarter too


def test_a_named_ticker_with_no_reported_quarter_asks_nothing_and_says_so(av):
    check = fx.run(transcripts.NAME, "2026-10-28", names=["ZZZZ"])
    assert not av.requests
    assert "no reported quarter for" in (check["note"] or ""), check["note"]


def test_the_run_stops_at_the_day_cap_and_says_what_is_left_for_the_next_one(av, monkeypatch):
    from revenuechaser.rcdata import caps
    monkeypatch.setitem(caps.DAY_CAPS, "alphavantage", 1)
    av.add("av.test/query", MEASURED)
    check = fx.run(transcripts.NAME, "2026-10-28")
    assert "left for the next run" in (check["note"] or ""), check["note"]
    assert len(av.requests) == 1              # one of the two companies, then the cap


def test_a_run_the_day_cap_stops_stays_due_the_same_day_for_the_next_keys(av, monkeypatch):
    """17 Dec 2026: the rotation opens 8 keys at a time; a run that met the cap closed the day at 16 of 137 keys."""
    from revenuechaser.rcdata import caps
    monkeypatch.setitem(caps.DAY_CAPS, "alphavantage", 1)
    av.add("av.test/query", MEASURED)
    check = fx.run(transcripts.NAME, "2026-10-28")
    assert check["next_check_due"] == "2026-10-28", check


def test_a_run_that_gets_everything_is_next_due_on_a_later_day(av):
    av.add("av.test/query", MEASURED)
    check = fx.run(transcripts.NAME, "2026-10-28")
    assert check["next_check_due"] > "2026-10-28", check


def test_the_calls_are_paced_so_the_free_key_does_not_refuse_a_burst(av, monkeypatch):
    """#1323, measured 6 Dec 2026: 25 unpaced calls in 3.7 s drew ~20 ``Information`` refusals, so a run kept 3
    calls of its 25. The run waits between calls instead (the window is made one call wide here to see the wait)."""
    monkeypatch.setattr(transcripts, "AV_PACE", (1, 60.0))
    now, waits = [0.0], []

    def sleep(s):
        waits.append(s)
        now[0] += s
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28", sleep=sleep, clock=lambda: now[0])
    assert len(av.requests) == 2 and waits and sum(waits) >= 59.0, waits


# ── The served table ─────────────────────────────────────────────────────────────────────────────────────────────

def test_a_whole_build_creates_the_table_rather_than_assuming_the_live_file_has_it():
    """A whole build's file is **fresh and holds no tables at all**, so a served table that only ever ran
    ``DELETE`` broke the whole fundamentals build -- and with it every board that reads the file (11 tests, CI run
    44919820644). Every served table of this kind goes through ``_clear``, which creates it when ``ciks`` is None.
    """
    import duckdb

    from revenuechaser.rcdata.build.fundamentals import tables

    assert "earnings_transcript" in tables.TABLES
    con = duckdb.connect(":memory:")
    try:
        tables._ensure_staging(con)                         # the sources' empty staging, as a build starts it
        tables._transcripts(con, None)                      # as a whole build calls it: no table yet
        assert con.execute("SELECT count(*) FROM earnings_transcript").fetchone()[0] == 0
        tables._transcripts(con, frozenset({"789019"}))     # as an incremental build calls it: table kept
        assert con.execute("SELECT count(*) FROM earnings_transcript").fetchone()[0] == 0
    finally:
        con.close()


def test_no_two_alpha_vantage_calls_go_in_the_same_second():
    """#1323, the provider's own refusal text (7 Dec 2026): "1 request per second ... the per-second burst limit".
    A 5-a-minute window let five calls go at once and four of them were refused."""
    now, sent = [0.0], []

    def sleep(s):
        now[0] += s
    pacer = base.Pacer(*transcripts.AV_PACE, clock=lambda: now[0], sleep=sleep)
    for _ in range(6):
        pacer.wait()
        sent.append(now[0])
    assert all(b - a >= 1.95 for a, b in zip(sent, sent[1:])), sent


def test_the_company_reporting_soonest_is_asked_first():
    """avo, 7 Dec 2026 00:30 Amsterdam: the calendar's coming reports, soonest first; a name with no coming report goes last."""
    pairs = [("AAA", "2026Q3"), ("MMM", "2026Q3"), ("ZZZ", "2026Q3"), ("BBB", "2026Q3")]
    events = [{"ticker": "ZZZ", "report_date": date(2026, 12, 8)},
              {"ticker": "MMM", "report_date": date(2027, 1, 20)},
              {"ticker": "MMM", "report_date": date(2026, 12, 15)}]
    assert transcripts.by_next_report(pairs, events) == [
        ("ZZZ", "2026Q3"), ("MMM", "2026Q3"), ("AAA", "2026Q3"), ("BBB", "2026Q3")]


def test_a_run_asks_in_calendar_order(av, monkeypatch):
    from revenuechaser.rcdata import read
    monkeypatch.setattr(read, "earnings_events", lambda **kw: [{"ticker": "MSFT", "report_date": date(2026, 10, 29)}])
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28")
    assert [r.url.params.get("symbol") for r in av.requests][:1] == ["MSFT"]     # HEI sorts first by name


# ── Several keys, one exit IP each (avo, 7 Dec 2026) ───────────────────────────────────────────────────────────────

@pytest.fixture
def four_keys(av, monkeypatch):
    from revenuechaser.rcdata.build.fundamentals import av_keys
    for n in (2, 3, 4):
        monkeypatch.setenv(f"ALPHAVANTAGE_API_KEY_{n}", f"{KEY}-{n}")
    monkeypatch.setattr(av_keys, "proxy_up", lambda url: not url.endswith(":8891"))     # key 4's container is down
    return av


def test_each_key_is_used_in_turn_and_a_key_whose_proxy_is_down_is_not_used(four_keys):
    four_keys.add("av.test/query", MEASURED)
    check = fx.run(transcripts.NAME, "2026-10-28")
    used = [r.url.params.get("apikey") for r in four_keys.requests]
    # Two companies, two keys in turn. Key 1 (no proxy) is left to the spine build and the calendar fetch.
    assert used == [f"{KEY}-2", f"{KEY}-3"], used
    assert f"{KEY}-4" not in used and "alphavantage-4: its proxy" in (check["note"] or ""), check["note"]


def test_a_proxied_key_goes_only_through_its_own_proxy():
    from revenuechaser.rcdata.build.fundamentals import av_keys
    assert dict((c, p) for c, _, p in av_keys.KEYS) == {
        "alphavantage": None, "alphavantage-2": "http://127.0.0.1:8889",
        "alphavantage-3": "http://127.0.0.1:8890", "alphavantage-4": "http://127.0.0.1:8891",
        "alphavantage-5": "http://127.0.0.1:8892", "alphavantage-6": "http://127.0.0.1:8893",
        "alphavantage-7": "http://127.0.0.1:8894", "alphavantage-8": "http://127.0.0.1:8895",
        "alphavantage-9": "http://127.0.0.1:8896", "alphavantage-10": "http://127.0.0.1:8897",
        **{f"alphavantage-{n}": f"http://127.0.0.1:{8900 + n}" for n in range(11, 139)},
        **{f"alphavantage-{n}": f"http://127.0.0.1:{19000 + n}" for n in range(139, 289)}}
    # Ports of life-vpn-uw, Prometheus and its node exporter.
    assert not {f"http://127.0.0.1:{p}" for p in (8898, 9090, 9100)} & {p for _, _, p in av_keys.KEYS}
    from revenuechaser.rcdata import caps
    assert {c for c, _, _ in av_keys.KEYS[1:]} == set(caps.KEY_COUNTERS)     # every extra key has its own day cap


def test_each_key_keeps_its_own_day_cap(four_keys, monkeypatch):
    """Key 1 spent for the day does not stop the run: the others still have their own 25."""
    from revenuechaser.rcdata import caps
    assert caps.cap_for("alphavantage-3") == caps.DAY_CAPS["alphavantage"]
    for _ in range(caps.DAY_CAPS["alphavantage"]):
        ops.count_calls("alphavantage")
    four_keys.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28")
    used = [r.url.params.get("apikey") for r in four_keys.requests]
    assert KEY not in used and len(used) == 2, used


# ── #1423 G-13: a refusal asked again and answered is closed ─────────────────────────────────────────────────────

def _refused_open() -> list[str]:
    return sorted(i["key"] for i in ops.open_issues(transcripts.NAME, limit=20)[1] if i["kind"] == "source")


def test_a_refused_quarter_answered_by_a_later_run_closes_its_row(av):
    """``ctx.issue`` only added rows, so a quarter refused at the day cap stayed open after a later run fetched it
    (37 open on 6 Dec 2026). The run that asks it again and gets the call closes the row."""
    av.add("av.test/query", '{"Note": "Thank you for using Alpha Vantage!"}')
    fx.run(transcripts.NAME, "2026-10-28")
    assert _refused_open() == ["HEI 2024Q4", "MSFT 2025Q1"]
    av.routes.clear()
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-29")
    assert transcripts.held("MSFT", "2025Q1")
    assert _refused_open() == []


def test_a_quarter_the_run_did_not_reach_keeps_its_row(av):
    av.add("av.test/query", '{"Note": "Thank you for using Alpha Vantage!"}')
    fx.run(transcripts.NAME, "2026-10-28")
    av.routes.clear()
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-29", names=["MSFT"])          # HEI is not asked
    assert _refused_open() == ["HEI 2024Q4"]


def test_a_whole_build_creates_the_fiscal_calendar_table_too():
    """``fiscal_calendar`` (#1870) is a served table of the same kind: a fresh build file has none, so it is made."""
    import duckdb

    from revenuechaser.rcdata.build.fundamentals import tables

    assert "fiscal_calendar" in tables.TABLES
    con = duckdb.connect(":memory:")
    try:
        tables._ensure_staging(con)
        assert tables._fiscal_calendar(con, None) == 0
    finally:
        con.close()


def test_a_key_whose_day_is_over_is_dropped_and_the_next_key_asks_the_same_quarter(four_keys):
    """A key whose day is over before our own count says so (another caller, a counter reset) refuses with "per
    day": that key is left out for the run and the same quarter goes to the next key."""
    def answer(request):
        if request.url.params.get("apikey") == f"{KEY}-2":
            return 200, b'{"Information": "Our standard API rate limit is 25 requests per day."}', {}
        return 200, MEASURED.encode(), {}
    four_keys.add("av.test/query", answer)
    fx.run(transcripts.NAME, "2026-10-28")
    used = [r.url.params.get("apikey") for r in four_keys.requests]
    assert used == [f"{KEY}-2", f"{KEY}-3", f"{KEY}-3"], used    # key 2 once, then key 3 takes both companies
    assert transcripts.held("HEI", "2024Q4") and transcripts.held("MSFT", "2025Q1")


def test_the_watch_lists_are_asked_first_then_the_rest_of_the_universe(av, monkeypatch):
    """avo, 7 Dec 2026 11:23-11:27 Amsterdam: his watch lists first, 500 calls for the first test; avo, 16 Dec 2026
    23:33 Amsterdam, "AV tum myuniverse i ceksin": every other company of the universe after them."""
    fiscal = {"MSFT": {**FISCAL["MSFT"], "previous_label": "2024Q4"}, "HEI": FISCAL["HEI"]}
    monkeypatch.setattr(av_earnings, "fiscal_of", lambda t: fiscal.get(t))
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: {"MSFT"})
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28")
    asked = [(r.url.params.get("symbol"), r.url.params.get("quarter")) for r in av.requests]
    # HEI's newest call after the lists' newest, and before the lists' call before it (24 Dec 2026)
    assert asked == [("MSFT", "2025Q1"), ("HEI", "2024Q4"), ("MSFT", "2024Q4")], asked
    av.requests.clear()
    monkeypatch.setattr(transcripts, "PILOT_CALLS", 1)
    fiscal["MSFT"] = {**fiscal["MSFT"], "previous_label": "2024Q3"}
    fx.run(transcripts.NAME, "2026-10-29")
    assert av.requests == []                                                  # every company holds its calls


def _asked(av) -> list[tuple[str, str, str]]:
    return [(r.url.params.get("function"), r.url.params.get("symbol"), r.url.params.get("quarter"))
            for r in av.requests]


def test_the_rest_of_the_universe_gets_only_what_the_day_cap_leaves_after_the_lists_newest_calls(av, monkeypatch):
    """PR 2353 review: the rest's EARNINGS labels must not spend the day before the watch lists' newest calls. Their
    older quarters wait for every company's newest call (24 Dec 2026)."""
    from revenuechaser.rcdata import caps
    fiscal = {"MSFT": {**FISCAL["MSFT"], "previous_label": "2024Q4"}}       # HEI has no answer: its label is due
    monkeypatch.setattr(av_earnings, "fiscal_of", lambda t: fiscal.get(t))
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: {"MSFT"})
    monkeypatch.setitem(caps.DAY_CAPS, "alphavantage", 2)
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28")
    F = transcripts.FUNCTION
    assert _asked(av) == [(F, "MSFT", "2025Q1"), (av_earnings.FUNCTION, "HEI", None)], _asked(av)


def test_every_newest_call_goes_before_any_older_quarter_and_the_watch_lists_lead_both(av, monkeypatch):
    monkeypatch.setattr(av_earnings, "fiscal_of", lambda t: FISCAL.get(t))
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: {"MSFT"})
    monkeypatch.setattr(transcripts, "PILOT_CALLS", 0)
    monkeypatch.setattr(transcripts, "PANEL_SKIP", frozenset())
    monkeypatch.setattr(av_earnings, "labels_between", lambda t, start, end: ["2024Q2"])
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28")
    F = transcripts.FUNCTION
    assert _asked(av) == [(F, "MSFT", "2025Q1"), (F, "HEI", "2024Q4"),
                          (F, "MSFT", "2024Q2"), (F, "HEI", "2024Q2")], _asked(av)


def test_a_request_that_names_a_ticker_asks_no_older_quarter_of_another_watch_list_name(av, monkeypatch):
    monkeypatch.setattr(av_earnings, "fiscal_of", lambda t: FISCAL.get(t))
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: {"MSFT", "HEI"})
    monkeypatch.setattr(transcripts, "PANEL_SKIP", frozenset())
    monkeypatch.setattr(av_earnings, "labels_between", lambda t, start, end: ["2024Q2"])
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28", names=["MSFT"])
    F = transcripts.FUNCTION
    assert _asked(av) == [(F, "MSFT", "2025Q1"), (F, "MSFT", "2024Q2")], _asked(av)


def test_a_company_on_a_list_under_one_share_class_is_not_asked_again_under_another(av, monkeypatch):
    """PR 2353 review: the rest is split by CIK, and a listed second ticker keeps its CIK for the label."""
    from revenuechaser.rcdata.build.fundamentals import common
    monkeypatch.setattr(common, "tickers_by_cik", lambda rows: {"789019": ["MSFT", "MSFTX"], "46619": ["HEI"]})
    fiscal = {"HEI": FISCAL["HEI"]}                                          # MSFTX's label is asked first
    monkeypatch.setattr(av_earnings, "fiscal_of", lambda t: fiscal.get(t))
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: {"MSFTX"})
    av.add("function=EARNINGS&", EARNINGS)
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28")
    assert [(f, t) for f, t, _ in _asked(av)] == [("EARNINGS", "MSFTX"), (transcripts.FUNCTION, "HEI")], _asked(av)


def test_with_no_readable_watch_list_every_company_s_newest_call_is_asked_and_no_panel(av, monkeypatch):
    monkeypatch.setattr(av_earnings, "fiscal_of", lambda t: FISCAL.get(t))
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: set())
    monkeypatch.setattr(transcripts, "PANEL_SKIP", frozenset())
    monkeypatch.setattr(av_earnings, "labels_between", lambda t, start, end: ["2024Q2"])
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28")
    assert {(t, q) for _, t, q in _asked(av)} == {("MSFT", "2025Q1"), ("HEI", "2024Q4")}, _asked(av)


def test_the_labels_of_the_quarters_reported_in_a_window_are_read_off_the_stored_answer():
    """R8 test plan v2 (avo, 8 Dec 2026): the watch-list calls of a fixed window of report dates."""
    import json
    assert av_earnings.labels_between("MSFT", date(2024, 1, 1), date(2024, 12, 31)) == []      # no answer on disk
    base.write_raw(av_earnings.raw_path("MSFT", "2026-10-28"), json.dumps(EARNINGS).encode())
    assert av_earnings.labels_between("MSFT", date(2024, 1, 1), date(2024, 12, 31)) == ["2025Q1", "2024Q4"]
    assert av_earnings.labels_between("MSFT", date(2024, 8, 1), date(2024, 12, 31)) == ["2025Q1"]
    assert av_earnings.labels_between("MSFT", date(2025, 1, 1), date(2025, 12, 31)) == []


def test_the_watch_list_calls_of_the_panel_window_are_asked_after_the_newest_and_before_the_call_before(
        av, monkeypatch):
    """avo, 8 Dec 2026 00:11 Amsterdam: the watch list, eight quarters back. Not capped by the pilot's 500."""
    fiscal = {"MSFT": {**FISCAL["MSFT"], "previous_label": "2024Q4"}}
    monkeypatch.setattr(av_earnings, "fiscal_of", lambda t: fiscal.get(t))
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: {"MSFT"})
    monkeypatch.setattr(transcripts, "PILOT_CALLS", 0)                        # the pilot has no room left
    monkeypatch.setattr(av_earnings, "labels_between",
                        lambda t, start, end: ["2025Q1", "2024Q3", "2024Q2"] if t == "MSFT" else [])
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28")
    calls = lambda: [(r.url.params.get("symbol"), r.url.params.get("quarter")) for r in av.requests
                     if r.url.params.get("function") == transcripts.FUNCTION]   # HEI's EARNINGS label is asked too
    asked = calls()
    assert asked == [("MSFT", "2025Q1"), ("MSFT", "2024Q3"), ("MSFT", "2024Q2")], asked   # 2025Q1 once, as newest
    av.requests.clear()
    fx.run(transcripts.NAME, "2026-10-29")
    assert calls() == []                                                      # a held quarter is never asked again




def test_the_panel_leaves_out_the_names_the_pilot_findings_came_from(av, monkeypatch):
    """R8 pre-registration, section 1: the nine discovery names are not in the sample, so their panel quarters are
    not bought; the newest call of such a name is still asked."""
    monkeypatch.setattr(av_earnings, "fiscal_of", lambda t: FISCAL.get(t))
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: {"MSFT", "HEI"})
    monkeypatch.setattr(transcripts, "PILOT_CALLS", 0)
    monkeypatch.setattr(av_earnings, "labels_between", lambda t, start, end: ["2024Q2"])
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28")
    asked = {(r.url.params.get("symbol"), r.url.params.get("quarter")) for r in av.requests}
    assert asked == {("MSFT", "2025Q1"), ("HEI", "2024Q4"), ("MSFT", "2024Q2")}, asked


def test_an_answer_with_no_turns_is_not_asked_again_for_a_week(av, october_2026):
    """Run 2167 (8 Dec 2026) spent 19 of its 33 calls on quarters Alpha Vantage has no call for."""
    import os
    import time
    av.add("av.test/query", '{"symbol": "MSFT", "quarter": "2025Q1", "transcript": []}')
    fx.run(transcripts.NAME, "2026-10-28")
    first = len(av.requests)
    assert first and transcripts.empty_lately("MSFT", "2025Q1")
    fx.run(transcripts.NAME, "2026-10-28")
    assert len(av.requests) == first                                          # nothing asked again
    old = time.time() - (transcripts.EMPTY_DAYS + 1) * 86400
    for mark in base.raw_root().rglob("*.empty"):
        os.utime(mark, (old, old))
    fx.run(transcripts.NAME, "2026-10-28")
    asked = [(r.url.params.get("symbol"), r.url.params.get("quarter")) for r in av.requests]
    assert ("HEI", "2024Q4") in asked[:first]
    assert asked[first:] == [("MSFT", "2025Q1")]    # a week on, a recent quarter is asked again (an old one waits a year)


def test_a_refused_key_is_closed_and_its_counter_holds_only_the_requests_sent(four_keys):
    """Run 2177 (8 Dec 2026): eight keys were refused "per day" with our counter at 3, and the rotation kept them open.
    Filling the counter closed them, but on 22 Dec 2026 it then said 3,250 calls for the 922 that were sent."""
    from revenuechaser.rcdata.build.fundamentals import av_keys

    def answer(request):
        if request.url.params.get("apikey") == f"{KEY}-2":
            return 200, b'{"Information": "Our standard API rate limit is 25 requests per day."}', {}
        return 200, MEASURED.encode(), {}
    four_keys.add("av.test/query", answer)
    fx.run(transcripts.NAME, "2026-10-28")
    assert ops.calls_today("alphavantage-2") == 1 and ops.calls_today("alphavantage-3") == 2
    state = av_keys.rotation()
    assert state[2] == {"calls": 1, "ready": False, "refused": True}
    assert state[3] == {"calls": 2, "ready": True, "refused": False}      # in the middle of its 25: still open
    assert len(state) == 287 and state[288] == {"calls": 0, "ready": True, "refused": False}


def _age(counter: str, what: str, hours: float) -> None:
    import os
    import time
    from revenuechaser.rcdata.build.fundamentals import av_keys
    av_keys.mark(counter, what)
    at = time.time() - hours * 3600
    os.utime(av_keys._mark_path(counter, what), (at, at))


@pytest.mark.parametrize("what", ["called", "refused"])
def test_a_key_opens_only_24_full_hours_after_its_last_call_or_refusal(four_keys, what):
    """22 Dec 2026: keys opened 22.9 to 23.99 hours after the day before were refused, and the day kept 230 calls."""
    _age("alphavantage-2", what, 23.99)
    _age("alphavantage-3", what, 24.01)
    four_keys.add("av.test/query", MEASURED)
    check = fx.run(transcripts.NAME, "2026-10-28")
    used = [r.url.params.get("apikey") for r in four_keys.requests]
    assert used == [f"{KEY}-3", f"{KEY}-3"], used
    assert "1 key(s) not used" in (check["note"] or ""), check["note"]


def test_a_key_that_used_its_25_calls_is_not_ready_and_not_used(four_keys):
    """24 Dec 2026: seven keys at 25 of 25 still read as ready, and a test by hand was sent to them and refused."""
    from revenuechaser.rcdata import caps
    from revenuechaser.rcdata.build.fundamentals import av_keys
    for _ in range(caps.DAY_CAPS["alphavantage"]):
        ops.count_calls("alphavantage-2")
        ops.count_calls("alphavantage-4")       # the rotation has closed this one's proxy too: done, not down (#3368)
    assert av_keys.rotation()[2] == {"calls": 25, "ready": False, "refused": False}
    four_keys.add("av.test/query", MEASURED)
    check = fx.run(transcripts.NAME, "2026-10-28")
    assert {r.url.params.get("apikey") for r in four_keys.requests} == {f"{KEY}-3"}
    assert "2 key(s) not used: today's calls used up" in (check["note"] or ""), check["note"]
    assert "is down" not in check["note"], check["note"]


def test_the_home_key_is_not_spent_while_the_other_keys_rest(four_keys):
    for n in (2, 3):
        _age(f"alphavantage-{n}", "called", 1)
    four_keys.add("av.test/query", MEASURED)
    check = fx.run(transcripts.NAME, "2026-10-28")
    assert four_keys.requests == [] and check["next_check_due"] == "2026-10-28", check


# ── 10 Dec 2026: a quarter Alpha Vantage has no call for, and the label, are not asked every run ───────────────────

def test_a_quarter_refused_with_an_error_message_is_not_asked_again_for_a_week(av):
    """FCX 2023Q4 and LHX 2024Q3 were refused with ``Error Message`` and asked again every 2 minutes."""
    av.add("av.test/query", '{"Error Message": "Invalid API call"}')
    fx.run(transcripts.NAME, "2026-10-28")
    first = len(av.requests)
    assert first and transcripts.empty_lately("MSFT", "2025Q1")
    fx.run(transcripts.NAME, "2026-10-28")
    assert len(av.requests) == first


def test_a_rate_refusal_is_still_asked_again_on_the_next_run(av):
    av.add("av.test/query", '{"Note": "Thank you for using Alpha Vantage!"}')
    fx.run(transcripts.NAME, "2026-10-28")
    first = len(av.requests)
    assert not transcripts.empty_lately("MSFT", "2025Q1")
    fx.run(transcripts.NAME, "2026-10-28")
    assert len(av.requests) == 2 * first


def test_a_companys_earnings_answer_is_asked_once_a_day(av, monkeypatch):
    """The label is read from the served file, which a fetch-only run does not rebuild: 3 of each run's 5 calls
    on 10 Dec 2026 were the same EARNINGS answers again."""
    monkeypatch.setattr(av_earnings, "fiscal_of", lambda t: None)
    av.add("function=EARNINGS&", EARNINGS)
    fx.run(transcripts.NAME, "2026-10-28", names=["MSFT"])
    earnings = [r for r in av.requests if r.url.params.get("function") == "EARNINGS"]
    assert len(earnings) == 1
    fx.run(transcripts.NAME, "2026-10-28", names=["MSFT"])
    assert len([r for r in av.requests if r.url.params.get("function") == "EARNINGS"]) == 1
    fx.run(transcripts.NAME, "2026-10-29", names=["MSFT"])
    assert len([r for r in av.requests if r.url.params.get("function") == "EARNINGS"]) == 2


def test_a_label_that_did_not_move_is_asked_weekly_and_daily_around_a_report(av, monkeypatch):
    """20-23 Dec 2026: 470 companies' labels were asked every day, 14 % of each day, and 459 did not move."""
    from revenuechaser.rcdata import read
    monkeypatch.setattr(read, "earnings_report_history", lambda **kw: [
        {"cik": "789019", "report_date": date(2026, 8, 1)},               # MSFT: nothing near
        {"cik": "46619", "report_date": date(2026, 10, 27)},              # HEI: just reported
        {"cik": "1094517", "report_date": date(2026, 8, 1)},              # TM: reports on 6 Nov
        {"cik": "1341439", "report_date": date(2026, 8, 1)}])             # ORCL: refused, no answer on disk
    monkeypatch.setattr(read, "earnings_events", lambda **kw: [
        {"cik": "1094517", "ticker": "TM", "report_date": date(2026, 11, 6)}])
    monkeypatch.setattr(av_earnings, "fiscal_of", lambda t: None)
    av.add("symbol=ORCL", '{"Note": "Please spread out your requests."}')      # not the day's refusal: no week's wait
    av.add("function=EARNINGS&", EARNINGS)
    asked = {}
    for day in ("2026-10-28", "2026-10-29", "2026-11-03", "2026-11-04", "2026-11-05"):
        av.requests.clear()
        fx.run(transcripts.NAME, day)
        asked[day[5:]] = sorted(t for _, t, _ in _asked(av))
    assert asked == {"10-28": ["HEI", "MSFT", "ORCL", "TM"], "10-29": ["HEI", "ORCL"], "11-03": ["HEI", "ORCL", "TM"],
                     "11-04": ["HEI", "MSFT", "ORCL", "TM"], "11-05": ["HEI", "ORCL", "TM"]}, asked


def test_quarters_from_before_the_first_price_bar_are_asked_last_not_never(av, monkeypatch):
    """23 Dec 2026: on the watch lists 472 of 521 such quarters had no call, against 965 of 10,754 after the first bar."""
    from revenuechaser.rcdata import read
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: {"ORCL"})
    monkeypatch.setattr(transcripts, "PANEL_SKIP", frozenset())
    monkeypatch.setattr(read, "first_sessions", lambda tickers: {"MSFT": date(2024, 1, 2), "HEI": date(2010, 1, 4)})
    monkeypatch.setattr(av_earnings, "labels_between",
                        lambda t, start, end: ["2024Q2"] if start.year == 2024 else ["2024Q2", "2023Q3"])
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28")
    asked = [(t, q) for _, t, q in _asked(av)]
    assert asked == [("HEI", "2024Q4"), ("MSFT", "2025Q1"), ("MSFT", "2024Q2"), ("HEI", "2024Q2"),
                     ("HEI", "2023Q3"), ("MSFT", "2023Q3")], asked


# ── 12 Dec 2026: every quarter since 2017, and an old quarter with no call waits a year ────────────────────────────

def test_the_panel_asks_every_quarter_reported_since_2017_up_to_the_run_day(av, monkeypatch):
    """avo, 12 Dec 2026 "e gelsin hepsi": the window was 2023-10-01..2025-09-30, so nothing before 2023Q4 was asked
    and the quarters reported after September 2025 stayed thin."""
    from datetime import date
    windows = []

    def labels(t, start, end):
        windows.append((start, end))
        return ["2017Q2", "2026Q1"]
    monkeypatch.setattr(av_earnings, "fiscal_of", lambda t: FISCAL.get(t))
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: {"MSFT"})
    monkeypatch.setattr(transcripts, "PILOT_CALLS", 0)
    monkeypatch.setattr(av_earnings, "labels_between", labels)
    av.add("av.test/query", MEASURED)
    fx.run(transcripts.NAME, "2026-10-28")
    assert windows and all(w == (date(2017, 1, 1), date(2026, 10, 28)) for w in windows), windows
    asked = {r.url.params.get("quarter") for r in av.requests if r.url.params.get("symbol") == "MSFT"}
    assert {"2017Q2", "2026Q1"} <= asked, asked


def test_an_old_quarter_with_no_call_is_not_asked_again_for_a_year(av, october_2026):
    import os
    import time
    old_q = "2024Q1"
    mark = transcripts.empty_path("MSFT", old_q)
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.touch()
    month = time.time() - 30 * 86400
    os.utime(mark, (month, month))
    assert transcripts.empty_lately("MSFT", old_q)                            # a month on: still left alone
    year = time.time() - (transcripts.OLD_EMPTY_DAYS + 1) * 86400
    os.utime(mark, (year, year))
    assert not transcripts.empty_lately("MSFT", old_q)                        # a year on: asked again


def test_the_old_quarter_year_is_new_yorks_not_the_boxs(av, monkeypatch):
    """20-F8: at 22:00 on 31 Dec in New York the box is already in the next year; the quarter's age is New York's."""
    import os
    import time
    from datetime import datetime, timezone

    from revenuechaser.core import calendar

    class _BoxDate(date):
        @classmethod
        def today(cls):
            return cls(2027, 1, 1)

    monkeypatch.setattr(transcripts, "date", _BoxDate)
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2027, 1, 1, 3, 0, tzinfo=timezone.utc))
    mark = transcripts.empty_path("MSFT", "2025Q1")       # 2026 - 2 = 2024 in New York: not an old quarter yet
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.touch()
    month = time.time() - 30 * 86400
    os.utime(mark, (month, month))
    assert not transcripts.empty_lately("MSFT", "2025Q1")  # a month on: asked again after EMPTY_DAYS, not a year
