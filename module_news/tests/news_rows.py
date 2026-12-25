"""One invented week of the News board, for the tests of what v2 reads and for the sample its web and phone tests draw.
Every name, headline and number here is made up."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from revenuechaser.core import rawstore
from revenuechaser.module_news import calendar as cal

NOW = datetime(2027, 3, 10, 13, 0, tzinfo=cal.AMS).timestamp()          # Wed 10 Mar 2027 13:00 Amsterdam
SNAP = date(2027, 3, 10)


def at(day: int, hh: int, mm: int = 0) -> float:
    return datetime(2027, 3, day, hh, mm, tzinfo=cal.AMS).timestamp()


def _econ(ts, event, kind="report", level=2, forecast=None, prev=None):
    return {"event_ts": ts, "event": event, "type": kind, "importance": level, "forecast": forecast, "prev": prev,
            "reported_period": None, "first_seen": 1.0, "last_seen": 1.0, "retired_at": None, "run_id": "t",
            "run_at": NOW - 600}


def _fda(day, event, indication, status, precision="day", text=None, outcome=None, level=2):
    ts = datetime(day.year, day.month, day.day, tzinfo=cal.AMS).timestamp()
    return {**_econ(ts, event, "fda", level), "ticker": event.split()[0], "drug": "Samplimab", "catalyst": "PDUFA",
            "indication": indication, "status": status, "outcome": outcome, "url": None, "target_text": text,
            "target_precision": precision}


def _head(hid, minutes, text, source="Dow Jones", tickers=(), url=None, provider="ibkr", kind=None, option=None,
          check=None):
    return {"headline_id": hid, "provider": provider, "published_at": NOW - minutes * 60, "headline": text,
            "source": source, "tickers": json.dumps(list(tickers)), "url": url, "kind": kind, "option": option,
            "x_check": json.dumps(check) if check else None, "fetched_at": NOW - minutes * 60 + 5, "run_id": "t",
            "run_at": NOW - minutes * 60 + 5}


def _ipo(day, name, status, symbol="", exchange=None, price=None, value=None):
    return {"snapshot_date": SNAP, "ipo_date": day, "name": name, "calendar_symbol": symbol, "exchange": exchange,
            "ipo_status": status, "price_text": price, "total_value": value}


IPOS = [
    *(_ipo(date(2027, 3, 12) + timedelta(days=i), f"Example Holdings {i + 1}", "expected", f"EXH{i + 1}", "NASDAQ Global",
           "14.00-16.00", 150e6) for i in range(9)),
    _ipo(date(2027, 3, 2), "Late Listing Ltd", "expected", "LATE", "NYSE", "9.00", 45e6),
    _ipo(date(2027, 3, 10), "Sample Biotech Inc", "priced", "SMPB", "NASDAQ Capital", "17.00", 81.34e9),
    _ipo(date(2027, 3, 1), "Invented Software Inc", "filed", value=172.5e6),
    _ipo(date(2027, 2, 20), "Gone Away Corp", "withdrawn"),
]
CHECK = {"status": "seen", "occ": "AAAA270319C00100000", "ticker": "AAAA", "strike": 100.0, "right": "C",
         "expiry": "2027-03-19", "session": "2027-03-10", "trades": 3, "contracts": 1200, "premium": 450000.0,
         "ask": 900, "bid": 200, "mid": 100, "first": NOW - 5400, "last": NOW - 5300, "oi_change": 800,
         "px": [[NOW - 5400, 101.0], [NOW - 3600, 102.0]], "pts": [[NOW - 5400, 1200, 450000.0, "ask"]]}
HEALTH = {"provider": "ibkr", "calls": 10, "failed": 2, "failures": [{"endpoint": "historicalNews", "error": "timeout"}]}
EARNINGS_AT = NOW - 1800


def _earn(day, ticker, company, when):
    return {"week_start": "2027-03-08", "ticker": ticker, "company": company, "report_date": f"2027-03-{day:02d}",
            "report_time": when, "confirmed": True, "source": "alphavantage", "run_id": "t", "run_at": EARNINGS_AT}


def seed(monkeypatch) -> None:
    from revenuechaser.module_news import earnings, headlines
    from revenuechaser.rcdata import read
    rawstore.write_rows("news_events", [
        _econ(at(8, 16), "Invented factory orders", forecast="0.4%", prev="-0.2%"),
        _econ(at(10, 9), "Sample governor speaks", "fed-speaker", 1),
        _econ(at(10, 14, 30), "Made-up price index, Y/Y%", level=3, forecast="3.6%", prev="3.7%"),
        _econ(at(12, 20), "Example rate decision", "fomc", 3, prev="4.25%"),
        _fda(date(2027, 3, 9), "AAAA Samplimab: PDUFA date", "Invented rash", "BLA", outcome="Approved"),
        _fda(date(2027, 3, 11), "BBBB Examplinib: PDUFA date",
             "A made-up disease with a description that is far longer than the seventy-two characters a row shows", None),
        _fda(date(2027, 4, 1), "CCCC Placebix: PDUFA date", "Sample fever", "NDA", "quarter", "2027-Q2"),
    ])
    rawstore.write_rows("news_highlight", [{
        "session_date": "2027-03-10", "event_ts": at(10, 14, 30), "event": "Made-up price index, Y/Y%", "type": "report",
        "importance": 3, "forecast": "3.6%", "prev": "3.7%", "text": "Prices of invented goods. The market reads it first.",
        "text_source": "template", "run_id": "t", "run_at": NOW}])
    rawstore.write_rows("news_headlines", [
        _head("m1", 3, "Invented index rises", "Dow Jones"),
        _head("m2", 90, "Sample bank keeps its rate", "Briefing", url="https://example.com/m2"),
        _head("s1", 8, "Example Corp opens a second plant", tickers=("AAAA", "BBBB"), url="https://example.com/s1"),
        _head("s2", 200, "Placeholder Mining cuts its forecast", tickers=("CCCC",), url="javascript:alert(1)"),
        _head("s3", 25 * 60, "Example Corp names a sample chief", "Briefing", ("AAAA",)),
        _head("s4", 4 * 24 * 60, "Example Corp sets its report day", tickers=("AAAA",), url="https://example.com/s4"),
        _head("x1", 30, "$AAAA first sample post", "@sample_one", ("AAAA",), provider="x-follow", kind="news"),
        _head("x2", 80, "AAAA 100C 03/19 $450k", "@sample_two", ("AAAA",), provider="x-follow", kind="option",
              option="AAAA 100C 03/19", check=CHECK),
        _head("x3", 82, "AAAA 100C 03/19 again", "@sample_one", ("AAAA",), provider="x-follow", kind="option",
              option="AAAA 100C 03/19", check=CHECK),
        _head("x4", 10, "A sample macro post", "@sample_two", provider="x-follow", kind="macro"),
        _head("x5", 50, "$BBBB sample level", "@sample_one", ("BBBB",), provider="x-follow", kind="level"),
    ])
    rawstore.write_rows("news_sentiment", [
        {"headline_id": hid, "label": label, "p_pos": None, "p_neu": None, "p_neg": None, "model_version": "t",
         "scored_at": NOW, "run_id": "t"}
        for hid, label in (("m1", "positive"), ("s1", "Neutral"), ("s2", "negative"))])
    rawstore.write_rows(earnings.TABLE, [_earn(9, "AAAA", "Example Corp", "pre-market"),
                                         _earn(11, "BBBB", "Sample Industries", "amc"),
                                         _earn(11, "CCCC", None, None)])
    asks = {"AAAA": None, "CCCC": "the historical data farm is down", "DDDD": "IBKR does not know DDDD"}
    rawstore.write_rows(earnings.META, [
        {"key": earnings.MARK_KEY, "value": repr(EARNINGS_AT), "run_at": EARNINGS_AT},
        *({"key": headlines.ASK_KEY + name, "value": json.dumps({"at": NOW - 7200, "stored": 1, "found": 1, "error": error}),
           "run_at": NOW} for name, error in asks.items())])
    headlines.keep_health("stocks", HEALTH, NOW)
    monkeypatch.setattr(read, "ipo_calendar", lambda *a, **k: list(IPOS))


def _cited(source: str, quote: str, **fields) -> dict:
    return {**fields, "source": source, "quote": quote}


CALL = {
    "ticker": "AAAA", "quarter": "2026Q4", "prompt_version": "earnings.call-4", "state": "shown",
    "hidden": ["analyst_figures", "capital_actions", "one_offs"],
    "peers": [{"ticker": "BBBB", "quarter": "2026Q4", "direction": "cut"}],
    "against": {"against": [_cited("T9", "why did orders slow?", kind="pushback", point="Orders slowed")]},
    "answer": {
        "guide_direction": _cited("R1", "we now expect more", value="raise"),
        "guide": [_cited("R2", "revenue of $4.1 billion to $4.3 billion", metric="Revenue", period="FY2027", low=4.1, high=4.3,
                         unit="USD billion", basis="gaap", in_release=True),
                  _cited("T3", "margin in the mid twenties", metric="Margin", period="Q1", words="mid twenties", in_release=False,
                         release_conflict=True)],
        "not_in_guide": [_cited("T4", "excludes the plant", item="The second plant")],
        "segment_kpis": [_cited("R5", "up from 3", name="Sample units", value=5, unit="million", direction="up", compared=True)],
        "unanswered": [{"topic": "Price of the plant", "label": "no_number", "question_source": "T6", "question_quote": "how much?",
                        "answer_source": "T7", "answer_quote": "we will say later"}],
        "management_change": [_cited("R8", "will leave", person="A. Sample", role="CFO", effective="1 April", change="leaves",
                                     item_502=True)],
        "promises": [_cited("T8", "open by June", promise="Open the second plant", due="June 2027")],
        "promise_status": [_cited("T8", "it is open", ref="P1", status="kept")],
        "checked": {"kept": 9, "dropped": 2, "release": True},
    },
}


def web_sample() -> dict:
    """``v2/web/src/news/news.sample.json``: what the routes answer for :func:`seed`'s week."""
    from revenuechaser.module_news import call_card, headlines, v2_split
    waiting = {"ticker": "CCCC", "quarter": "2026Q4", "prompt_version": "earnings.call-9", "state": "not_audited"}
    return json.loads(json.dumps({
        "board": v2_split.answer(NOW),
        "stock": {name: headlines.ticker_rows(name, NOW) for name in ("AAAA", "BBBB", "CCCC", "DDDD")},
        "call": {"AAAA": call_card.blocks(CALL), "BBBB": None, "CCCC": call_card.blocks(waiting), "DDDD": None},
    }))
