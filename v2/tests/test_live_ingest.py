"""#1763: the live ingest against the fake source and a real Redis (CI runs one): A8, A14, A15 and the symbol set."""
from __future__ import annotations

import json
import os
import uuid

import pytest

from revenuechaser.v2.live import ingest
from revenuechaser.v2.live.fake import FakeSource

pytestmark = pytest.mark.skipif(not os.getenv("RC_REDIS_URL"), reason="needs a Redis at RC_REDIS_URL (CI runs one)")

T0 = 1_800_000_000.0


@pytest.fixture
def r():
    import redis
    client = redis.Redis.from_url(os.environ["RC_REDIS_URL"], decode_responses=True)
    prefix = f"rc:test:live:{uuid.uuid4().hex[:12]}"
    yield client, prefix
    for key in client.scan_iter(f"{prefix}:*"):
        client.delete(key)


LISTS: list[str] = []


def make(r, **kw):
    client, prefix = r
    src = FakeSource(**kw)
    LISTS.clear()
    return src, ingest.Ingest(src, client, lambda: list(LISTS), prefix=prefix), client, prefix


def want(client, prefix, now, *syms):
    """What the watch lists name from now on (the ingest reads them once a minute)."""
    LISTS[:] = syms


def feed(client, prefix):
    return client.hgetall(f"{prefix}:feed")


def test_only_moved_values_are_written_with_a_new_seq_and_a_ttl(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "AAPL", "MSFT")
    ing.step(T0)
    assert src.subscribed == {"AAPL", "MSFT"}
    src.push(("quote", "AAPL", {"last": 10.0, "bid": 9.9}), ("quote", "MSFT", {"last": 20.0}))
    ing.step(T0 + 1)
    first = c.hgetall(f"{p}:quote:AAPL")
    assert first["last"] == "10.0" and first["bid"] == "9.9" and first["ts"] == str(T0 + 1)
    assert 0 < c.ttl(f"{p}:quote:AAPL") <= ingest.QUOTE_TTL_S
    src.push(("quote", "AAPL", {"last": 10.0, "bid": 9.9}))           # nothing moved: no write
    ing.step(T0 + 2)
    assert c.hgetall(f"{p}:quote:AAPL")["seq"] == first["seq"]
    src.push(("quote", "AAPL", {"bid": 9.95}))
    ing.step(T0 + 3)
    after = c.hgetall(f"{p}:quote:AAPL")
    assert int(after["seq"]) > int(first["seq"]) and after["last"] == "10.0" and after["bid"] == "9.95"
    since = c.hget(f"{p}:quote:MSFT", "seq")                           # the frame a client took after step 1
    assert c.zrangebyscore(f"{p}:quote:changed", f"({since}", "+inf") == ["AAPL"]  # MSFT did not move since


def test_a_quiet_symbol_never_makes_the_feed_stale_but_a_dead_ingest_does(r):
    src, ing, c, p = make(r)
    for t in range(0, 120):                                            # two quiet minutes, no quote at all
        want(c, p, T0 + t, "QUIET")
        ing.step(T0 + t)
    assert ingest.feed_status(feed(c, p), T0 + 119.5) == "live"
    assert ingest.feed_status(feed(c, p), T0 + 119 + ingest.STALE_S + 1) == "stale"
    assert ingest.feed_status({}, T0) == "down"


def test_gateway_restart_is_survived_without_a_manual_step_and_the_set_comes_back(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "AAPL", "MSFT", "NVDA")
    ing.step(T0)
    src.drop("gateway restart")
    src.down = True
    t = T0 + 1
    ing.step(t)
    f = feed(c, p)
    assert f["state"] == "down" and float(f["since"]) == t and "gateway restart" in f["last_error"]
    for t in range(int(T0) + 2, int(T0) + 180):                        # three minutes of restart
        want(c, p, t, "AAPL", "MSFT", "NVDA")
        ing.step(t)
    assert float(feed(c, p)["since"]) == T0 + 1                        # "down since" keeps the first moment
    assert src.connects == 1 and len(src.subscribed) == 0
    tries_while_down = ing.backoff
    assert tries_while_down == ingest.BACKOFF_MAX_S                    # backed off, never once a second
    src.down = False
    back = t
    while src.connects < 2:
        t += 1
        want(c, p, t, "AAPL", "MSFT", "NVDA")
        ing.step(t)
    assert t - back <= 300                                             # A14: within 5 min of the Gateway's return
    assert src.subscribed == {"AAPL", "MSFT", "NVDA"}
    assert feed(c, p)["state"] == "up"


def test_a_line_limit_error_is_recorded_and_never_retried_in_a_loop(r):
    src, ing, c, p = make(r, max_lines=2)
    for t in range(0, 30):
        want(c, p, T0 + t, "A", "B", "C")
        ing.step(T0 + t)
    assert src.subscribe_calls == 3                                    # C asked once, refused, not asked again
    f = feed(c, p)
    assert "101" in f["last_error"] and "101" in json.loads(f["not_live"])["C"]
    assert f["state"] == "up" and f["lines_used"] == "2"


def test_pacing_error_stops_too(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(("error", "A", 100, "Max rate of messages per second has been exceeded"))
    for t in range(1, 20):
        want(c, p, T0 + t, "A")
        ing.step(T0 + t)
    assert src.subscribe_calls == 1 and "A" not in src.subscribed
    assert "100" in json.loads(feed(c, p)["not_live"])["A"]


def test_at_most_90_lines_and_a_freed_line_goes_to_the_next_symbol(r):
    src, ing, c, p = make(r)
    syms = [f"S{i:03d}" for i in range(95)]
    want(c, p, T0, *syms)
    ing.step(T0)
    assert len(src.subscribed) == ingest.MAX_LINES
    over = json.loads(feed(c, p)["not_live"])
    assert len(over) == 5 and all("cap" in why for why in over.values())
    # S000 stops being needed; the rest keep being needed. After RELEASE_S its line goes to an over-cap symbol.
    for t in range(int(T0) + 1, int(T0) + ingest.RELEASE_S + ingest.SYMBOLS_EVERY_S + 2):
        want(c, p, t, *syms[1:])
        ing.step(t)
    assert "S000" not in src.subscribed and len(src.subscribed) == ingest.MAX_LINES
    assert len(json.loads(feed(c, p)["not_live"])) == 4


def test_scrolling_does_not_churn_lines(r):
    """A set that stays the same keeps the same lines: no subscribe per step."""
    src, ing, c, p = make(r)
    for t in range(0, 50):
        want(c, p, T0 + t, "A", "B")
        ing.step(T0 + t)
    assert src.subscribe_calls == 2


def test_connectivity_notices_mark_down_and_up_and_data_lost_resubscribes(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "A", "B")
    ing.step(T0)
    src.push(("error", None, 1100, "Connectivity between IB and TWS has been lost"))
    ing.step(T0 + 1)
    assert feed(c, p)["state"] == "down"
    assert ingest.feed_status(feed(c, p), T0 + 1) == "down"
    src.subscribed.clear()                                             # the Gateway forgot them
    src.push(("error", None, ingest.DATA_LOST, "Connectivity restored - data lost"))
    ing.step(T0 + 2)
    assert src.subscribed == {"A", "B"} and feed(c, p)["state"] == "up"
    src.push(("error", None, 2103, "Market data farm connection is broken:usfarm"))
    ing.step(T0 + 3)
    assert feed(c, p)["state"] == "down"
    src.push(("error", None, 2104, "Market data farm connection is OK:usfarm"))
    ing.step(T0 + 4)
    assert ingest.feed_status(feed(c, p), T0 + 4) == "live"


def test_the_door_set_is_the_symbols_on_a_line_and_a_dashboard_restart_keeps_them(r):
    src, ing, c, p = make(r, max_lines=2)
    want(c, p, T0, "A", "B", "C")
    ing.step(T0)
    assert c.smembers(f"{p}:symbols") == {"A", "B"}                     # C was refused, so the door does not serve it

    def down():
        raise OSError("connection refused")
    ing.symbols = down
    for t in range(1, 400):
        ing.step(T0 + t)
    assert src.subscribed == {"A", "B"} and "watch lists" in feed(c, p)["last_error"]


def test_a_symbol_off_the_lists_is_released_about_a_minute_after_the_read_that_drops_it(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "A", "B")
    ing.step(T0)
    want(c, p, T0, "A")
    for t in range(1, ingest.SYMBOLS_EVERY_S + 1):                       # the read at +60 no longer names B
        ing.step(T0 + t)
    assert "B" in src.subscribed
    for t in range(ingest.SYMBOLS_EVERY_S + 1, ingest.SYMBOLS_EVERY_S + ingest.RELEASE_S + 1):
        ing.step(T0 + t)
    assert src.subscribed == {"A"} and c.smembers(f"{p}:symbols") == {"A"}


def test_tickers_come_from_every_list_in_menu_order_once():
    payload = {"ok": True, "lists": [{"id": "own1", "tickers": ["nvda", "AAPL"]},
                                     {"id": "jobs.stock", "tickers": ["AAPL", "MSFT", ""]}]}
    assert ingest.tickers_from(payload) == ["NVDA", "AAPL", "MSFT"]
