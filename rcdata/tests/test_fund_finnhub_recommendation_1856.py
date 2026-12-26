"""#1856: ``finnhub/recommendation``, the monthly analyst rating counts per company, into ``recommendation_trend``.

A company is due by its own newest answer (30 days), a run stops at its own budget and the next run goes on, a name
the source refuses is parked for a week, and a bad or empty answer never replaces a good month. Every response body
here is invented (Finnhub terms N1: no Finnhub data in this repository).
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from revenuechaser.rcdata import ops, read
from revenuechaser.rcdata.build import DATASETS, base, finnhub
from revenuechaser.rcdata.build.fundamentals import recommendation as rec

from . import fund_fixture as fx

KEY = "test-finnhub-sentinel-1856-000000"
NAME = rec.NAME
PATH = "stock/recommendation"
SERVED = ("SELECT ticker, period, strong_buy, buy, hold, sell, strong_sell FROM recommendation_trend "
          "ORDER BY ticker, period")


def _month(symbol, period, strong_buy=5, buy=10, hold=4, sell=1, strong_sell=0):
    return {"symbol": symbol, "period": period, "strongBuy": strong_buy, "buy": buy, "hold": hold, "sell": sell,
            "strongSell": strong_sell}


def _answers(by_symbol: dict, clock=None, step: float = 0.0):
    """A route that answers each symbol its own body (a list, or ``(status, body)``); other symbols get ``[]``."""
    def answer(request):
        if clock is not None:
            clock[0] += step
        body = by_symbol.get(request.url.params["symbol"], [])
        status, body = body if isinstance(body, tuple) else (200, body)
        return status, body if isinstance(body, (bytes, str)) else json.dumps(body), {}
    return answer


def _asked(fh) -> list[str]:
    return [r.url.params["symbol"] for r in fh.calls(PATH)]


def _kinds() -> set[str]:
    return {i["kind"] for i in ops.open_issues(NAME, limit=50)[1]}


@pytest.fixture
def fh(market_roots, monkeypatch, http_mock, tmp_path):
    monkeypatch.setenv("RC_FINNHUB_BASE", "https://finnhub.test/api/v1")
    monkeypatch.setenv("FINNHUB_API_KEY", KEY)
    folder = tmp_path / "pace"
    folder.mkdir()
    now = [1_900_000_000.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    pace = finnhub.FilePacer(folder, 1.1, clock=lambda: now[0], sleep=sleep)
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: pace)
    http_mock.wait = sleep                           # a test lets a stop of the pace file run out
    fx.spine()
    return http_mock


def test_the_dataset_is_daily_by_hand_first_and_feeds_the_served_table():
    ds = DATASETS[NAME]
    assert ds.cadence == "daily" and ds.providers == ("finnhub",) and ds.starts_by_hand
    assert ds.feeds == ("recommendation_trend",)
    assert rec.symbol_of("BRK-B") == "BRK.B" and rec.symbol_of("msft") == "MSFT"


def test_a_sweep_asks_each_company_once_under_its_shortest_ticker_and_serves_the_months(fh):
    fh.add(PATH, _answers({"MSFT": [_month("MSFT", "2027-03-01"), _month("MSFT", "2027-02-01", hold=6)],
                           "HEI": [_month("HEI", "2027-03-01", strong_buy=2, buy=3, hold=1, sell=0)]}))
    check = fx.run(NAME, "2027-03-10")
    assert check["result"] == "changed", check["note"]
    assert sorted(_asked(fh)) == ["HEI", "MSFT", "ORCL", "TM"], "one call a Tier A company, HEI not HEI-A"
    assert all(r.headers["X-Finnhub-Token"] == KEY and "token" not in r.url.params for r in fh.calls(PATH))
    assert fx.q(SERVED) == [("HEI", date(2027, 3, 1), 2, 3, 1, 0, 0),
                            ("MSFT", date(2027, 2, 1), 5, 10, 6, 1, 0),
                            ("MSFT", date(2027, 3, 1), 5, 10, 4, 1, 0)]
    newest = read.recommendation("hei-a")
    assert (newest["ticker"], newest["period"], newest["strong_buy"]) == ("HEI", date(2027, 3, 1), 2), "another class of the company"
    assert read.recommendation("MSFT")["period"] == date(2027, 3, 1) and read.recommendation("ORCL") is None
    assert "4 companies asked" in check["note"] and _kinds() == set()
    fh.requests.clear()
    fx.run(NAME, "2027-03-15")
    assert _asked(fh) == [], "nobody is due again inside 30 days, a company with an empty answer neither"
    fx.run(NAME, "2027-04-09")
    assert sorted(_asked(fh)) == ["HEI", "MSFT", "ORCL", "TM"], "30 days on, every company is due"


def test_a_run_stops_at_its_budget_as_a_normal_run_and_the_next_one_asks_only_the_rest(fh):
    clock = [0.0]
    fh.add(PATH, _answers({s: [_month(s, "2027-03-01")] for s in ("MSFT", "ORCL", "HEI", "TM")}, clock,
                          step=rec.RUN_BUDGET_S * 0.6))
    check = fx.run(NAME, "2027-03-10", clock=lambda: clock[0])
    first = _asked(fh)
    assert len(first) == 2 and check["result"] == "changed", check
    assert "2 not asked: the run's budget" in check["note"]
    assert len(fx.q(SERVED)) == 2
    fh.requests.clear()
    clock[0] = 0.0
    fx.run(NAME, "2027-03-11", clock=lambda: clock[0])
    assert len(_asked(fh)) == 2 and not set(_asked(fh)) & set(first), "the next run asks only the two left"
    assert len(fx.q(SERVED)) == 4, "the first day's answers are still served"


@pytest.mark.parametrize("refusal", [(404, "no such symbol"), (200, {"error": "bad symbol"}), (200, "not json"),
                                     (200, [_month("OTHER", "2027-03-01")])])
def test_a_name_the_source_refuses_is_an_issue_parked_a_week_and_ends_no_run(fh, refusal, monkeypatch):
    monkeypatch.setattr(rec, "FAIL_STREAK", 1)
    fh.add(PATH, _answers({"HEI": refusal, "MSFT": refusal, "ORCL": [_month("ORCL", "2027-03-01")],
                           "TM": [_month("TM", "2027-03-01")]}))
    check = fx.run(NAME, "2027-03-10")
    assert check["result"] == "changed", check["note"]
    assert sorted(_asked(fh)) == ["HEI", "MSFT", "ORCL", "TM"], "two refused names do not end the run"
    assert [r[0] for r in fx.q(SERVED)] == ["ORCL", "TM"] and _kinds() == {"fetch_failed"}
    fh.requests.clear()
    fx.run(NAME, "2027-03-12")
    assert _asked(fh) == [], "a refused name is not asked again the same week"
    fh.routes.clear()
    fh.add(PATH, _answers({"HEI": [_month("HEI", "2027-03-01")], "MSFT": [_month("MSFT", "2027-03-01")]}))
    fx.run(NAME, "2027-03-17")
    assert sorted(_asked(fh)) == ["HEI", "MSFT"], "a week on, only the refused names are asked again"
    assert [r[0] for r in fx.q(SERVED)] == ["HEI", "MSFT", "ORCL", "TM"] and _kinds() == set()


def test_an_outage_ends_the_run_after_a_streak_and_those_names_stay_due(fh, monkeypatch):
    monkeypatch.setattr(rec, "FAIL_STREAK", 2)
    fh.add(PATH, b"upstream down", status=503)
    check = fx.run(NAME, "2027-03-10")
    assert check["result"] == "failed" and "every request failed" in check["note"], check
    assert len(set(_asked(fh))) == 2, "two names in a row failed, the other two were not asked"
    assert not list(base.raw_root().rglob("*.json.gz")) and _kinds() == {"fetch_failed"}
    fh.routes.clear()
    fh.requests.clear()
    fh.add(PATH, _answers({s: [_month(s, "2027-03-01")] for s in ("MSFT", "ORCL", "HEI", "TM")}))
    fx.run(NAME, "2027-03-11")
    assert sorted(_asked(fh)) == ["HEI", "MSFT", "ORCL", "TM"] and _kinds() == set()


def test_a_429_ends_the_run_and_the_answers_before_it_are_served_by_the_next_run(fh):
    seen = []

    def answer(request):
        seen.append(request.url.params["symbol"])
        return (429, b"{}", {}) if len(seen) == 3 else (200, json.dumps([_month(seen[-1], "2027-03-01")]), {})
    fh.add(PATH, answer)
    check = fx.run(NAME, "2027-03-10")
    assert check["result"] not in ("changed", "failed") and len(seen) == 3, check
    assert len(list(base.raw_root().rglob("*.json.gz"))) == 2, "the two answers before the stop are kept"
    assert KEY not in (check["note"] or "")
    fh.routes.clear()
    fh.wait(120)                                     # the 429's stop of 60 s is over
    fh.add(PATH, _answers({s: [_month(s, "2027-03-01")] for s in ("MSFT", "ORCL", "HEI", "TM")}))
    fh.requests.clear()
    fx.run(NAME, "2027-03-11")
    assert len(_asked(fh)) == 2, "only the two names the stop left"
    assert len(fx.q(SERVED)) == 4, "the stopped day's answers reach the served table with the next run"


def test_a_count_that_is_no_whole_number_keeps_the_month_out_and_is_named(fh):
    fh.add(PATH, _answers({"MSFT": [_month("MSFT", "2027-03-01", buy=10.0, hold=4.0),
                                    _month("MSFT", "2027-02-01", buy=2.5),
                                    _month("MSFT", "2027-01-01", sell=-1),
                                    _month("MSFT", "not a day"),
                                    {"symbol": "MSFT", "period": "2026-12-01", "strongBuy": 1, "buy": 2}]}))
    fx.run(NAME, "2027-03-10")
    assert fx.q(SERVED) == [("MSFT", date(2027, 3, 1), 5, 10, 4, 1, 0)], "an integral float is a whole number"
    assert _kinds() == {"bad_number"}


def test_months_accumulate_a_restated_month_takes_the_newer_counts_and_a_bad_one_never_replaces_a_good(fh):
    fh.add(PATH, _answers({"MSFT": [_month("MSFT", p) for p in ("2027-03-01", "2027-02-01", "2027-01-01",
                                                                 "2026-12-01")]}))
    fx.run(NAME, "2027-03-10")
    fh.routes.clear()
    fh.add(PATH, _answers({"MSFT": [_month("MSFT", "2027-04-01", buy=12), _month("MSFT", "2027-03-01", buy=11),
                                    _month("MSFT", "2027-02-01", buy="many"), _month("MSFT", "2027-01-01")]}))
    fx.run(NAME, "2027-04-09")
    assert [(r[1], r[3]) for r in fx.q(SERVED)] == [
        (date(2026, 12, 1), 10), (date(2027, 1, 1), 10), (date(2027, 2, 1), 10), (date(2027, 3, 1), 11),
        (date(2027, 4, 1), 12)], "five months of our own: the month that left the answer stays, March is restated"
    fh.routes.clear()
    fh.add(PATH, _answers({}))                                       # every answer is now the empty list
    fx.run(NAME, "2027-05-09")
    assert len(fx.q(SERVED)) == 5, "an empty answer removes nothing"
    snaps = sorted(p.parent.name for p in base.parquet_root().rglob("part-0.parquet") if "recommendation" in str(p))
    assert snaps == ["date=2027-03-10", "date=2027-04-09", "date=2027-05-09"], "every snapshot day is kept"


def test_no_key_is_a_failed_run_that_refuses_no_name(fh, monkeypatch):
    """The run's own fault is not a name's: no ``.refused`` file may park every company for a week."""
    monkeypatch.delenv("FINNHUB_API_KEY")
    fx.run(NAME, "2027-03-10")
    assert ops.latest_check(NAME)["result"] in ("failed", "skipped")
    assert not fh.requests and not list(base.raw_root().rglob("*.json.gz"))


def test_a_raw_file_that_cannot_be_read_is_named_and_the_rest_of_the_day_is_served(fh):
    fh.add(PATH, _answers({s: [_month(s, "2027-03-01")] for s in ("MSFT", "ORCL", "HEI")}))
    fx.run(NAME, "2027-03-10")
    # Toyota's answer was the empty list: losing a file with months would shrink the table, which the build's own
    # guard refuses, and that is another test's subject.
    (victim,) = base.raw_root().rglob("1094517.json.gz")
    victim.write_bytes(b"not gzip at all")
    fh.routes.clear()
    fh.add(PATH, _answers({}))
    check = fx.run(NAME, "2027-04-09")
    assert check["result"] != "failed", check
    assert "raw_unreadable" in _kinds() and len(fx.q(SERVED)) == 3


def test_a_home_listing_symbol_is_the_same_company_and_any_other_symbol_is_not(fh):
    """The source answers a dual-listed company under its home listing (``TM`` -> ``TM.T``): served, not refused."""
    assert rec.same_listing("TM", "TM.T") and rec.same_listing("BRK.B", "BRK.B") and rec.same_listing("TM", None)
    assert not rec.same_listing("TM", "TMO") and not rec.same_listing("TM", "T") and not rec.same_listing("TM", "")
    fh.add(PATH, _answers({"TM": [_month("TM.T", "2027-03-01")], "MSFT": [_month("MSFTX", "2027-03-01")]}))
    fx.run(NAME, "2027-03-10")
    assert [r[0] for r in fx.q(SERVED)] == ["TM"] and _kinds() == {"fetch_failed"}


def _with_foreign_names() -> None:
    more = [{"ticker": t, "cik": c, "name": n, "exchange": "NYSE", "tier": tier} for t, c, n, tier in (
        ("GOOG", "1652044", "Alphabet Inc.", "A"), ("GOOGL", "1652044", "Alphabet Inc.", "A"),
        ("FMX", "1061736", "MEXICAN ECONOMIC DEVELOPMENT INC", "A"), ("PUK", "1116578", "PRUDENTIAL PLC", "A"),
        ("PRU", "1137774", "PRUDENTIAL FINANCIAL INC", "C"))]
    fx.spine([*fx.COMPANIES, *more])


def test_an_answer_under_another_symbol_is_taken_only_when_it_is_the_companys_own(fh):
    """GOOG is answered as GOOGL and TM as 7203.T: the company's own class, and the home listing its own profile names.
    Another security's ticker (PRU, which we never ask about), a name that only contains ours and a profile that names a
    third symbol stay refused."""
    _with_foreign_names()
    under = {"MSFT": "MSFT", "GOOG": "GOOGL", "TM": "7203.T", "FMX": "FEMSAUBD.MX", "PUK": "PRU",
             "ORCL": "9999.XX", "HEI": "8888.YY"}
    fh.add(PATH, _answers({asked: [_month(answered, "2027-03-01")] for asked, answered in under.items()}))
    fh.add("stock/profile2", _answers({
        "TM": {"ticker": "7203.T", "name": "TOYOTA MOTOR CORPORATION"},
        "FMX": {"ticker": "FEMSAUBD.MX", "name": "Fomento Economico Mexicano SAB de CV"},
        "ORCL": {"ticker": "9999.XX", "name": "Oracle Financial Services Software Ltd"},
        "HEI": {"ticker": "7777.ZZ", "name": "HEICO CORP"}}))
    check = fx.run(NAME, "2027-03-10")
    assert "7 companies asked: 4 answered, 3 refused" in check["note"], check
    assert {c for c, in fx.q("SELECT DISTINCT cik FROM recommendation_trend")} == {
        "789019", "1652044", "1094517", "1061736"}, "MSFT, Alphabet, Toyota, FEMSA"
    assert sorted(r.url.params["symbol"] for r in fh.calls("stock/profile2")) == ["FMX", "HEI", "ORCL", "TM"], \
        "the second request only where our own tickers do not settle it"
    why = {i["key"]: i["detail"] for i in ops.open_issues(NAME, limit=50)[1]}
    assert set(why) == {"1116578", "1341439", "46619"}
    assert "Oracle Financial Services Software Ltd, not ORACLE CORP" in why["1341439"], "both names"


@pytest.mark.parametrize("ours, theirs, same", [
    ("BANK OF CHILE", "Banco de Chile", True), ("Macro Bank Inc.", "Banco Macro SA", True),
    ("ENI SPA", "Eni S.p.A", True), ("PRUDENTIAL PLC", "PRUDENTIAL FINANCIAL INC", False),
    ("Sanofi", "Sanofi India Ltd", False), ("NATIONAL STEEL CO", rec.OWN_NAMES["SID"], False),
    ("ORACLE CORP", None, False), (None, "Oracle", False), ("", "", False)])
def test_two_names_are_one_companys_only_when_all_their_words_are_alike(ours, theirs, same):
    assert rec.same_name(ours, theirs) is same


def test_a_profile_that_does_not_answer_refuses_no_name(fh):
    fh.add(PATH, _answers({"TM": [_month("7203.T", "2027-03-01")], "MSFT": [_month("MSFT", "2027-03-01")]}))
    fh.add("stock/profile2", b"upstream down", status=503)
    fx.run(NAME, "2027-03-10")
    assert not list(base.raw_root().rglob("1094517*")), "neither an answer nor a week's refusal"
    fh.routes.clear()
    fh.requests.clear()
    fh.add(PATH, _answers({"TM": [_month("7203.T", "2027-03-01")]}))
    fh.add("stock/profile2", _answers({"TM": {"ticker": "7203.T", "name": "TOYOTA MOTOR CORPORATION"}}))
    fx.run(NAME, "2027-03-11")
    assert _asked(fh) == ["TM"] and [r[0] for r in fx.q(SERVED)] == ["MSFT", "TM"] and _kinds() == set()


def test_a_refusal_of_the_old_rule_is_asked_again_first(fh, monkeypatch):
    last = rec.OLD_RULE_UNTIL
    monkeypatch.setattr(rec, "newest", lambda: {"789019": (last, True), "1341439": (last + timedelta(days=1), True)})
    assert [t for _, t in rec.due(last + timedelta(days=2))] == ["MSFT", "TM", "HEI"], \
        "MSFT before the two never asked; ORCL, refused by the new rule, waits its week"
    assert "MSFT" not in [t for _, t in rec.due(last)], "not twice on the old rule's last day"
