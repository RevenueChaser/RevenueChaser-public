"""RC-public #1238 step 17: price alerts on the live lane. Pure rules first, then the ingest with a real Redis (CI runs one)."""
from __future__ import annotations

import json
import os
import uuid
from datetime import date, datetime

import pytest

from revenuechaser.core import alert_store, calendar
from revenuechaser.core.providers.ibkr_tws import OptionContract
from revenuechaser.rcdata import ops
from revenuechaser.v2.live import alerts as live
from revenuechaser.v2.live import flow, ingest
from revenuechaser.v2.live.fake import FakeSource

needs_redis = pytest.mark.skipif(not os.getenv("RC_REDIS_URL"), reason="needs a Redis at RC_REDIS_URL (CI runs one)")
T0 = 1_800_000_000.0
OPENS, CLOSES = T0 - 600, T0 + 20_000


class Kept(dict):
    """The one Redis call ``sync`` makes."""

    def set(self, key, value):
        self[key] = value


@pytest.fixture(autouse=True)
def known(monkeypatch):
    monkeypatch.setattr(alert_store, "_close", lambda t: (True, None, ""))


def armed(op="above", price=150.0, ticker="NVDA", note="", r=None):
    alert = alert_store.save(ticker, op, price, note, by="avo")
    a = live.PriceAlerts(Kept() if r is None else r, session=lambda now: (OPENS, CLOSES))
    a.sync(T0)
    a.step(T0, {}, True, "", {})
    return a, alert


def said(a, now=T0 + 100):
    a.sync(now)
    return [f["text"] for f in alert_store.fired()]


def test_it_fires_once_when_the_price_and_the_book_are_there_and_is_then_off():
    a, alert = armed(note="buy zone")
    a.tick("NVDA", {"last": 149.0, "bid": 148.9}, T0 + 1)
    a.tick("NVDA", {"last": 150.02, "bid": 149.99}, T0 + 2)
    a.tick("NVDA", {"last": 151.0, "bid": 150.9}, T0 + 3)
    assert said(a) == ["Last price 150.02"]
    [row] = alert_store.payload()["alerts"]
    assert row["armed"] is False and row["fired"]["at"] == T0 + 2 and row["fired"]["note"] == "buy zone"
    a.tick("NVDA", {"last": 152.0, "bid": 151.9}, T0 + 200)
    assert len(said(a)) == 1 and a.armed == {}


@pytest.mark.parametrize("op, side", [("above", "bid"), ("below", "ask")])
def test_one_odd_print_does_not_fire_however_long_it_stands_but_a_second_trade_does(op, side):
    a, _ = armed(op)
    away, there = (140.0, 151.0) if op == "above" else (160.0, 149.0)
    odd = {"last": there, side: away, "vol": 100}
    a.tick("NVDA", odd, T0 + 1)
    a.tick("NVDA", {**odd, "vol": 200}, T0 + 1)                    # the print's own volume
    for t in range(2, 100):
        a.step(T0 + t, {"NVDA": {**odd, "vol": 200}}, True, "", {})
    a.tick("NVDA", {"last": away, side: away, "vol": 200}, T0 + 100)
    a.tick("NVDA", {"last": away, side: away, "vol": 300}, T0 + 100)
    assert said(a) == []
    for vol in (300, 400, 500):                                    # a wide market where trades do happen at the level
        a.tick("NVDA", {**odd, "vol": vol}, T0 + 101)
    assert len(said(a, T0 + 102)) == 1


def test_with_no_bid_or_ask_the_price_must_stand():
    a, _ = armed("below")
    quote = {"last": 149.0, "ask": -1.0}
    a.tick("NVDA", quote, T0 + 1)
    a.step(T0 + live.STANDS_S, {"NVDA": quote}, True, "", {})
    assert said(a) == []
    a.step(T0 + 1 + live.STANDS_S, {"NVDA": quote}, True, "", {})
    assert len(said(a)) == 1


def test_a_quote_held_from_before_a_pause_proves_nothing_and_the_first_new_one_counts():
    a, _ = armed()
    a.tick("NVDA", {"last": 149.0, "bid": 149.0}, T0 + 1)
    old = {"NVDA": {"last": 155.0, "bid": 155.0}}
    a.step(T0 + 2, old, False, "gateway restart", {})
    a.tick("NVDA", old["NVDA"], T0 + 3)                            # still down
    for t in range(4, 60):
        a.step(T0 + t, old, True, "", {})
    assert said(a) == []
    a.tick("NVDA", {"last": 155.5, "bid": 155.0}, T0 + 60)
    assert said(a) == ["Last price 155.50, already there at the first price after a pause"]


def test_a_price_far_past_the_level_asks_for_a_look_at_a_split():
    a, _ = armed("below", 100.0)
    a.tick("NVDA", {"last": 101.0, "ask": 101.0}, T0 + 1)
    a.tick("NVDA", {"last": 14.0, "ask": 14.0}, T0 + 2)
    assert "check for a split" in said(a)[0]


def test_nothing_fires_or_wants_a_line_outside_the_session():
    a, _ = armed()
    hit = {"NVDA": {"last": 151.0, "bid": 151.0}}
    for now in (OPENS - 1, CLOSES):
        a.step(now, hit, True, "", {})
        a.tick("NVDA", hit["NVDA"], now)
    a.step(CLOSES - 1, {}, True, "", {})
    a.tick("NVDA", hit["NVDA"], CLOSES)                             # the loop that crosses the close
    assert said(a) == []
    assert a.symbols(OPENS - 61) == [] and a.symbols(CLOSES) == []
    assert a.symbols(OPENS - 60) == a.symbols(CLOSES - 1) == ["NVDA"]


def test_the_session_is_new_yorks_own_with_its_half_days_and_holidays():
    at = lambda *t: datetime(*t, tzinfo=calendar.NY).timestamp()
    assert live.session(at(2026, 12, 24, 10, 0)) == (at(2026, 12, 24, 9, 30), at(2026, 12, 24, 13, 0))
    assert live.session(at(2026, 12, 24, 13, 0)) == (at(2026, 12, 28, 9, 30), at(2026, 12, 28, 16, 0))
    assert live.session(at(2026, 12, 25, 12, 0))[0] == at(2026, 12, 28, 9, 30)


def test_a_store_that_is_away_loses_no_firing_and_writes_it_once(monkeypatch):
    a, _ = armed()
    a.tick("NVDA", {"last": 150.0, "bid": 150.0}, T0 + 1)
    real = ops.setting_change
    def landed_but_timed_out(*args, **kw):
        real(*args, **kw)
        raise TimeoutError("busy")
    monkeypatch.setattr(ops, "setting_change", landed_but_timed_out)
    with pytest.raises(TimeoutError):
        a.sync(T0 + 2)
    monkeypatch.setattr(ops, "setting_change", real)
    assert len(said(a)) == 1 and len(ops.setting_changes(alert_store.FIRED)) == 1


def test_a_late_source_is_said_once_and_once_more_when_it_is_back_also_after_a_restart():
    a, _ = armed()
    for t in range(1, 700):
        a.step(T0 + t, {}, False, "connect: refused", {})
    assert said(a, T0 + 700) == ["No live prices for 5 minutes: connect: refused"]
    b = live.PriceAlerts(Kept(), session=lambda now: (OPENS, CLOSES))
    b.sync(T0 + 701)
    b.step(T0 + 702, {}, True, "", {})
    b.step(T0 + 703, {}, True, "", {})
    b.sync(T0 + 704)
    assert [f["title"] for f in alert_store.fired()] == ["Price alerts are not watched", "Price alerts are watched again"]
    assert alert_store.payload()["armed"] == 1                     # a message about the feed turns no alert off


def test_nothing_is_said_about_a_late_source_with_no_alert_armed():
    a = live.PriceAlerts(Kept(), session=lambda now: (OPENS, CLOSES))
    a.sync(T0)
    for t in range(0, 700):
        a.step(T0 + t, {}, False, "down", {})
    assert said(a) == []


def test_a_refused_ticker_is_said_once():
    a, _ = armed(ticker="XYZ")
    for t in range(1, 5):
        a.step(T0 + t, {}, True, "", {"XYZ": "200 No security definition"})
    assert said(a) == ["200 No security definition"] and alert_store.payload()["armed"] == 1


def test_the_doors_copy_says_what_fired_how_many_are_armed_and_when_new_york_trades():
    r = Kept()
    a, _ = armed(r=r)
    before = json.loads(r["rc:alerts"])
    assert before == {"at": T0, "armed": 1, "tickers": ["NVDA"], "version": "0", "open": OPENS, "close": CLOSES, "events": []}
    a.tick("NVDA", {"last": 150.0, "bid": 150.0}, T0 + 1)
    a.sync(T0 + 2)
    doc = json.loads(r["rc:alerts"])
    assert doc["armed"] == 0 and doc["version"] == "1" and doc["events"][0]["title"] == "NVDA at or above 150.00"


# ── the ingest ──
@pytest.fixture
def redis_prefix():
    import redis
    client = redis.Redis.from_url(os.environ["RC_REDIS_URL"], decode_responses=True)
    prefix = f"rc:test:alerts:{uuid.uuid4().hex[:12]}"
    yield client, prefix
    for key in client.scan_iter(f"{prefix}:*"):
        client.delete(key)


@needs_redis
def test_an_armed_ticker_holds_a_line_with_no_screen_open_and_fires_on_the_tick(redis_prefix):
    client, prefix = redis_prefix
    a, _ = armed()
    src = FakeSource()
    ing = ingest.Ingest(src, client, lambda: [f"S{i:03d}" for i in range(95)], prefix=prefix, alerts=a)
    ing.step(T0)
    assert "NVDA" in src.subscribed and len(src.subscribed) == ingest.MAX_LINES
    src.push(("quote", "NVDA", {"last": 150.5, "bid": 150.4}), ("quote", "NVDA", {"last": 149.0}))
    ing.step(T0 + 1)                                              # there and back within one step
    assert said(a) == ["Last price 150.50, already there at the first price after a pause"]
    ing.step(T0 + 2)
    assert "NVDA" not in src.subscribed


@needs_redis
def test_a_fault_in_the_alerts_costs_no_price_and_no_heartbeat(redis_prefix, capsys):
    client, prefix = redis_prefix

    class Broken:
        def __getattr__(self, name):
            def fail(*args):
                raise RuntimeError(name)
            return fail

    src = FakeSource()
    ing = ingest.Ingest(src, client, lambda: ["AAPL"], prefix=prefix, alerts=Broken())
    for t in range(5):
        src.push(("quote", "AAPL", {"last": 10.0 + t}))
        ing.step(T0 + t)
    assert client.hget(f"{prefix}:quote:AAPL", "last") == "14.0"
    assert client.hget(f"{prefix}:feed", "state") == "up" and client.hget(f"{prefix}:feed", "heartbeat") == str(T0 + 4)
    assert "live alerts: tick: RuntimeError" in capsys.readouterr().out


@needs_redis
@pytest.mark.parametrize("count, strikes", [(4, 10), (30, 6)])
def test_the_option_flow_leaves_every_armed_ticker_its_line(redis_prefix, count, strikes):
    client, prefix = redis_prefix
    chain = [OptionContract(1000 * e + 2 * k + (right == "C"), "NVDA", f"202701{15 + e}", float(k), right, "NVDA")
             for e in range(6) for k in range(50, 151, 5) for right in "CP"]
    for i in range(count):
        alert_store.save(f"A{i}", "above", 150, by="avo")
    a = live.PriceAlerts(Kept(), session=lambda now: (OPENS, CLOSES))
    a.sync(T0)
    src = FakeSource()
    ing = ingest.Ingest(src, client, lambda: ["NVDA"] + [f"S{i:03d}" for i in range(95)], prefix=prefix, alerts=a,
                        flow=flow.OptionFlow(lambda: "NVDA", lambda: True, lambda: date(2027, 1, 15), lambda sym: chain))
    ing.step(T0)
    src.push(("quote", "NVDA", {"last": 101.0}))
    ing.step(T0 + 1)
    ing.step(T0 + 2)
    assert len(src.options) == flow.EXPIRIES * strikes * 2
    assert {f"A{i}" for i in range(count)} | {"NVDA"} <= src.subscribed
    assert len(src.options) + len(src.subscribed) == ingest.MAX_LINES
