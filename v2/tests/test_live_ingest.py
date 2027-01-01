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
    ing.symbols = lambda: ["A", "B"]
    for t in range(400, 401 + ingest.SYMBOLS_EVERY_S):
        ing.step(T0 + t)
    assert feed(c, p)["last_error"] == ""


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


COMPETING = "No market data during competing live session"


def test_a_competing_session_pauses_the_feed_keeps_the_lines_and_asks_again_each_minute(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "A", "B")
    ing.step(T0)
    src.push(("error", "A", 10197, COMPETING), ("error", "B", 10197, COMPETING))
    ing.step(T0 + 1)
    f = feed(c, p)
    assert f["state"] == "down" and "another session" in f["last_error"] and json.loads(f["not_live"]) == {}
    assert src.subscribed == {"A", "B"} and src.subscribe_calls == 2
    for t in range(2, 61):
        ing.step(T0 + t)
    assert src.subscribe_calls == 2                                      # not once a second
    ing.step(T0 + 61)
    assert src.subscribe_calls == 4 and feed(c, p)["state"] == "down"
    src.push(("error", "A", 10197, COMPETING))                           # still his session: down, the next try waits
    ing.step(T0 + 62)
    for t in range(63, 121):
        ing.step(T0 + t)
    assert src.subscribe_calls == 4
    ing.step(T0 + 121)
    assert src.subscribe_calls == 6
    src.push(("quote", "A", {"last": 1.0}))
    ing.step(T0 + 122)
    assert feed(c, p)["state"] == "up"


def test_a_tick_already_on_its_way_does_not_end_a_pause(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "A", "B")
    ing.step(T0)
    src.push(("error", "A", 10197, COMPETING), ("quote", "B", {"last": 1.0}))
    ing.step(T0 + 1)
    assert feed(c, p)["state"] == "down"


def test_a_quote_before_the_set_was_asked_for_again_does_not_end_a_pause(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "A", "B")
    ing.step(T0)
    src.push(("error", "A", 10197, COMPETING))
    ing.step(T0 + 1)
    src.push(("quote", "B", {"last": 1.0}))
    ing.step(T0 + 30)
    assert feed(c, p)["state"] == "down"
    ing.step(T0 + 61)
    src.push(("quote", "B", {"last": 1.1}))
    ing.step(T0 + 62)
    assert feed(c, p)["state"] == "up"


BROKEN = ("error", None, 2103, "Market data farm connection is broken:usfarm")


@pytest.mark.parametrize("quoted_before", [True, False])
def test_a_healthy_farms_quotes_do_not_hide_the_lines_a_broken_farm_froze(r, quoted_before):
    src, ing, c, p = make(r)
    want(c, p, T0, "A", "B")
    ing.step(T0)
    if quoted_before:
        src.push(("quote", "A", {"last": 1.0}), ("quote", "B", {"last": 1.0}))
        ing.step(T0 + 1)
    src.push(BROKEN)
    ing.step(T0 + 2)
    for t in range(3, 200):
        src.push(("quote", "A", {"last": float(t)}), *([BROKEN] if t == 150 else []))
        ing.step(T0 + t)
    assert feed(c, p)["state"] == "down"
    src.push(("quote", "B", {"last": 2.0}))                              # 2104 never came, but every line moves again
    ing.step(T0 + 200)
    assert feed(c, p)["state"] == "up"


def test_a_line_that_was_quiet_before_the_fault_does_not_hold_the_feed_down(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "A", "B")
    ing.step(T0)
    src.push(("quote", "A", {"last": 1.0}), ("quote", "B", {"last": 1.0}))
    ing.step(T0 + 1)
    src.push(("quote", "A", {"last": 2.0}))
    ing.step(T0 + 100)
    src.push(BROKEN)
    ing.step(T0 + 101)
    src.push(("quote", "A", {"last": 3.0}))
    ing.step(T0 + 110)
    assert feed(c, p)["state"] == "up"


def test_a_fault_after_a_quiet_minute_is_not_ended_by_one_line(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "A", "B")
    ing.step(T0)
    src.push(("quote", "A", {"last": 1.0}), ("quote", "B", {"last": 1.0}))
    ing.step(T0 + 1)
    src.push(BROKEN)
    ing.step(T0 + 121)
    src.push(("quote", "A", {"last": 2.0}))
    ing.step(T0 + 130)
    assert feed(c, p)["state"] == "down"
    src.push(("quote", "B", {"last": 2.0}))
    ing.step(T0 + 131)
    assert feed(c, p)["state"] == "up"


def test_a_farm_that_carries_no_stocks_leaves_the_feed_up(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "A", "B")
    src.push(("error", None, 2103, "Market data farm connection is broken:cashfarm"))
    ing.step(T0)
    assert feed(c, p)["state"] == "up"


def test_one_farm_coming_back_does_not_end_the_fault_of_another(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(("error", None, 2103, "Market data farm connection is broken:usfarm"),
             ("error", None, 2104, "Market data farm connection is OK:usfarm.nj"))
    ing.step(T0 + 1)
    assert feed(c, p)["state"] == "down"
    src.push(("error", None, 2104, "Market data farm connection is OK:usfarm"))
    ing.step(T0 + 2)
    assert feed(c, p)["state"] == "up"


def test_a_new_session_asks_a_refused_symbol_once_more(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(("error", "A", 354, "Requested market data is not subscribed"))
    ing.step(T0 + 1)
    assert "354" in json.loads(feed(c, p)["not_live"])["A"]
    src.drop("gateway restart")
    for t in range(2, 10):
        ing.step(T0 + t)
    assert src.connects == 2 and src.subscribed == {"A"} and src.subscribe_calls == 2


def test_a_warning_on_one_request_is_not_a_refusal(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(("error", "A", 2176, "Warning: fractional share size rules"))
    ing.step(T0 + 1)
    assert src.subscribed == {"A"} and json.loads(feed(c, p)["not_live"]) == {}


def test_a_reopened_symbol_sends_its_unchanged_quote_again(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(("quote", "A", {"last": 1.0}))
    ing.step(T0 + 1)
    first = int(c.hget(f"{p}:quote:A", "seq"))
    want(c, p, T0)
    for t in range(2, ingest.RELEASE_S + 2 * ingest.SYMBOLS_EVERY_S + 2):
        ing.step(T0 + t)
    assert src.subscribed == set()
    want(c, p, T0, "A")
    ing.step(T0 + 100)
    src.push(("quote", "A", {"last": 1.0}))                              # after hours: the same price
    ing.step(T0 + 101)
    assert int(c.hget(f"{p}:quote:A", "seq")) > first


# ── charts (#1684) ──
def chart(r, *syms, **kw):
    src, ing, c, p = make(r, **kw)
    opened = list(syms)
    ing.charts = lambda: list(opened)
    return src, ing, c, p, opened


def bars(c, p, sym):
    """The chart as one document: the settled bars with the newest one behind them."""
    got = c.hgetall(f"{p}:chart:{sym}")
    if not got:
        return None
    held, newest = json.loads(got["held"]), json.loads(got["newest"])
    return {**{k: held[k] + newest[i:i + 1] for i, k in enumerate("tohlcv")}, "ts": float(got["ts"]),
            **({"error": got["error"]} if got["error"] else {})}


def test_an_opened_ticker_gets_its_bars_and_an_update_replaces_the_forming_one(r):
    src, ing, c, p, opened = chart(r, "A")
    want(c, p, T0, "A")
    ing.step(T0)
    assert src.charts == {"A"} and feed(c, p)["lines_used"] == "2"       # the quote and the chart are a line each
    src.push(("bars", "A", [(60, 1.0, 2.0, 0.5, 1.5, 10.0), (120, 1.5, 1.6, 1.4, 1.5, 5.0)]))
    ing.step(T0 + 1)
    src.push(("bars", "A", [(120, 1.5, 1.9, 1.4, 1.8, 9.0)]))
    ing.step(T0 + 2)
    assert bars(c, p, "A") == {"t": [60, 120], "o": [1.0, 1.5], "h": [2.0, 1.9], "l": [0.5, 1.4], "c": [1.5, 1.8],
                               "v": [10.0, 9.0], "ts": T0 + 2}
    assert 0 < c.ttl(f"{p}:chart:A") <= ingest.QUOTE_TTL_S
    opened.clear()
    for t in range(3, ingest.RELEASE_S):                                  # a stream's reconnect is not a close
        ing.step(T0 + t)
    assert src.charts == {"A"}
    for t in range(ingest.RELEASE_S, ingest.RELEASE_S + 2 * ingest.SYMBOLS_EVERY_S + 1):
        ing.step(T0 + t)
    assert src.charts == set() and src.subscribed == {"A"} and bars(c, p, "A") is None


def test_the_settled_bars_are_written_with_a_new_minute_and_not_with_each_move(r):
    """Ten days are 0.2 MB; every second only the newest bar changes."""
    src, ing, c, p, _ = chart(r, "A")
    want(c, p, T0, "A")
    ing.step(T0)
    written = []

    def push(t, *rows):
        c.hset(f"{p}:chart:A", "at", "untouched")
        src.push(("bars", "A", list(rows)))
        ing.step(T0 + t)
        written.append(c.hget(f"{p}:chart:A", "at") != "untouched")
        return bars(c, p, "A")

    push(1, (60, 1.0, 2.0, 0.5, 1.5, 10.0), (120, 1.5, 1.6, 1.4, 1.5, 5.0))
    assert push(2, (120, 1.5, 1.9, 1.4, 1.8, 9.0))["c"] == [1.5, 1.8]
    assert push(3, (180, 1.8, 1.8, 1.8, 1.8, 1.0))["c"] == [1.5, 1.8, 1.8]
    assert push(4, (120, 1.5, 1.9, 1.4, 1.7, 9.5))["c"] == [1.5, 1.7, 1.8]          # a late word on the bar before
    assert push(5, (180, 1.8, 2.0, 1.8, 2.0, 2.0))["c"] == [1.5, 1.7, 2.0]
    assert push(6, (180, 1.8, 2.1, 1.8, 2.1, 2.0), (240, 2.1, 2.1, 2.1, 2.1, 1.0))["c"] == [1.5, 1.7, 2.1, 2.1]
    amended = push(7, (180, 1.8, 2.2, 1.8, 2.2, 3.0), (240, 2.1, 2.3, 2.1, 2.3, 2.0))   # both in one word
    assert amended["c"] == [1.5, 1.7, 2.2, 2.3] and amended["h"] == [2.0, 1.9, 2.2, 2.3]
    assert written == [True, False, True, True, False, True, True]


def test_a_refused_chart_says_why_and_leaves_the_quote_alone(r):
    src, ing, c, p, _ = chart(r, "A")
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(("bar_error", "A", 162, "Historical Market Data Service error message:No market data permissions"))
    for t in range(1, 10):
        ing.step(T0 + t)
    assert src.charts == set() and "162" in bars(c, p, "A")["error"]
    assert src.subscribed == {"A"} and json.loads(feed(c, p)["not_live"]) == {} and feed(c, p)["state"] == "up"
    ing.step(T0 + 1 + ingest.CHART_RETRY_S)
    assert src.charts == {"A"}                                            # asked again a minute later


def test_a_refused_chart_closed_before_its_retry_leaves_no_old_chart(r):
    src, ing, c, p, opened = chart(r, "A")
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(("bars", "A", [(60, 1.0, 2.0, 0.5, 1.5, 10.0)]))
    ing.step(T0 + 1)
    opened.clear()
    for t in range(2, 30):
        ing.step(T0 + t)
    src.push(("bar_error", "A", 162, "Historical Market Data Service error message"))
    for t in range(30, ingest.RELEASE_S + 2 * ingest.SYMBOLS_EVERY_S + 1):
        ing.step(T0 + t)
    assert bars(c, p, "A") is None


def test_a_new_symbol_is_in_the_doors_set_before_its_first_quote_is_written(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "A")
    seen = []
    ing._quote = lambda *a: seen.append(c.smembers(f"{p}:symbols"))
    src.push(("quote", "A", {"last": 1.0}))
    ing.step(T0)
    assert seen == [{"A"}]


def test_a_competing_session_reported_on_a_chart_pauses_the_feed_and_keeps_the_chart(r):
    src, ing, c, p, _ = chart(r, "A")
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(("bar_error", "A", 10197, COMPETING))
    ing.step(T0 + 1)
    assert feed(c, p)["state"] == "down" and src.charts == {"A"}


def test_a_session_that_opens_and_drops_at_once_backs_off_until_a_quote_arrives(r):
    src, ing, c, p = make(r)
    want(c, p, T0, "A")
    for t in range(0, 120):
        ing.step(T0 + t)
        if ing.connected:
            src.drop("closed by IBKR")
    assert src.connects < 12 and ing.backoff == ingest.BACKOFF_MAX_S
    while not ing.connected:
        t += 1
        ing.step(T0 + t)
    assert feed(c, p)["last_error"] == ""                                  # an old fault is not shown on a live feed
    src.push(("quote", "A", {"last": 1.0}))
    ing.step(T0 + t + 1)
    assert ing.backoff == 1.0


def test_charts_are_capped_and_take_their_lines_from_the_same_90(r):
    syms = [f"S{i:03d}" for i in range(95)]
    src, ing, c, p, _ = chart(r, *syms[:6])
    want(c, p, T0, *syms)
    ing.step(T0)
    assert src.charts == set(syms[:ingest.MAX_CHARTS])
    assert len(src.subscribed) == ingest.MAX_LINES - ingest.MAX_CHARTS
    assert feed(c, p)["lines_used"] == str(ingest.MAX_LINES)


def test_a_ticker_opened_over_a_full_list_gets_a_line_at_once(r):
    syms = [f"S{i:03d}" for i in range(ingest.MAX_LINES)]
    src, ing, c, p = make(r)
    want(c, p, T0, *syms)
    ing.step(T0)
    want(c, p, T0, "NVDA", *syms)
    ing.step(T0 + ingest.SYMBOLS_EVERY_S)
    assert "NVDA" in src.subscribed and len(src.subscribed) == ingest.MAX_LINES
    assert set(json.loads(feed(c, p)["not_live"])) == {syms[-1]}


def test_lost_data_and_a_new_session_bring_the_charts_back(r):
    src, ing, c, p, _ = chart(r, "A")
    want(c, p, T0, "A")
    ing.step(T0)
    src.charts.clear()
    src.push(("error", None, ingest.DATA_LOST, "Connectivity restored - data lost"))
    ing.step(T0 + 1)
    assert src.charts == {"A"}
    src.drop("gateway restart")
    for t in range(2, 10):
        ing.step(T0 + t)
    assert src.connects == 2 and src.charts == {"A"}


def asks(src, monkeypatch):
    """Every bars request the source got, in order."""
    got, ask = [], src.subscribe_bars
    monkeypatch.setattr(src, "subscribe_bars", lambda sym: (got.append(sym), ask(sym)))
    return got


@pytest.mark.parametrize("back", [
    (2106, "HMDS data farm connection is OK:ushmds"),
    (2107, "HMDS data farm connection is inactive but should be available upon demand.ushmds")])
def test_a_broken_history_farm_is_named_on_the_empty_chart_and_its_return_asks_again(r, monkeypatch, back):
    src, ing, c, p, opened = chart(r, "A", "B")
    got = asks(src, monkeypatch)
    want(c, p, T0, "A", "B")
    ing.step(T0)
    src.push(("bars", "B", [(60, 1.0, 2.0, 0.5, 1.5, 10.0)]),
             ("error", None, 2105, "HMDS data farm connection is broken:ushmds"))
    ing.step(T0 + 1)
    assert "2105" in bars(c, p, "A")["error"] and "error" not in bars(c, p, "B")
    assert feed(c, p)["state"] == "up"                                    # the prices come from another farm
    opened.append("C")                                                    # opened during the fault: told at once
    ing.step(T0 + 3)
    assert "2105" in bars(c, p, "C")["error"]
    assert got == ["A", "B", "C"]
    src.push(("error", None, *back))
    ing.step(T0 + 20)
    assert got[3:] == ["A", "B", "C"]
    src.push(("error", None, *back),
             ("bars", "A", [(60, 1.0, 2.0, 0.5, 1.5, 10.0)]))
    ing.step(T0 + 21)
    assert len(got) == 6 and "error" not in bars(c, p, "A")               # nothing was broken: no second round


def test_the_fault_of_a_history_farm_for_another_market_says_nothing(r):
    src, ing, c, p, _ = chart(r, "A")
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(("error", None, 2105, "HMDS data farm connection is broken:euhmds"))
    ing.step(T0 + 1)
    assert bars(c, p, "A") is None


def test_a_chart_ibkr_never_answers_says_so_and_is_asked_for_again_each_minute(r, monkeypatch):
    src, ing, c, p, _ = chart(r, "A")
    got = asks(src, monkeypatch)
    want(c, p, T0, "A")
    for t in range(ingest.CHART_RETRY_S):
        ing.step(T0 + t)
    assert got == ["A"] and bars(c, p, "A") is None
    ing.step(T0 + ingest.CHART_RETRY_S)
    assert got == ["A", "A"] and "no answer" in bars(c, p, "A")["error"]
    src.push(("bars", "A", [(60, 1.0, 2.0, 0.5, 1.5, 10.0)]))
    for t in range(ingest.CHART_RETRY_S + 1, 3 * ingest.CHART_RETRY_S):
        ing.step(T0 + t)
    assert got == ["A", "A"] and "error" not in bars(c, p, "A")


def test_an_empty_chart_leaves_the_asking_and_the_reason_to_a_competing_session(r, monkeypatch):
    src, ing, c, p, _ = chart(r, "A")
    got = asks(src, monkeypatch)
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(("bar_error", "A", 10197, COMPETING))
    for t in range(1, 2 * ingest.COMPETING_RETRY_S):
        ing.step(T0 + t)
    assert got == ["A", "A"] and bars(c, p, "A") is None                  # one round a minute, not two


def test_a_drawn_chart_asked_for_again_after_lost_data_is_repeated_when_it_stays_silent(r, monkeypatch):
    src, ing, c, p, _ = chart(r, "A")
    got = asks(src, monkeypatch)
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(("bars", "A", [(60, 1.0, 2.0, 0.5, 1.5, 10.0)]), ("error", None, ingest.DATA_LOST, "data lost"))
    for t in range(1, ingest.CHART_RETRY_S + 2):
        ing.step(T0 + t)
    assert got == ["A"] * 3 and bars(c, p, "A")["t"] == [60]


ROW = (60, 1.0, 2.0, 0.5, 1.5, 10.0)
HISTORY_BROKEN = ("error", None, 2105, "HMDS data farm connection is broken:ushmds")
HISTORY_BACK = ("error", None, 2106, "HMDS data farm connection is OK:ushmds")


@pytest.mark.parametrize("trouble", [
    ("error", None, ingest.DATA_LOST, "data lost"), ("bar_error", "A", 162, "Historical Market Data Service error")])
def test_a_drawn_chart_that_gets_no_new_bars_keeps_the_time_of_its_last_ones(r, trouble):
    src, ing, c, p, _ = chart(r, "A")
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(("bars", "A", [ROW]))
    ing.step(T0 + 1)
    src.push(trouble)
    for t in range(2, 3 * ingest.CHART_RETRY_S):
        ing.step(T0 + t)
    got = bars(c, p, "A")
    assert got["ts"] == T0 + 1 and got["t"] == [60] and got["error"]
    src.push(("bars", "A", [ROW]))
    ing.step(T0 + 500)
    assert bars(c, p, "A")["ts"] == T0 + 500 and "error" not in bars(c, p, "A")


def test_an_answer_ends_a_history_fault_whose_all_clear_never_came(r, monkeypatch):
    src, ing, c, p, opened = chart(r, "A", "B")
    got = asks(src, monkeypatch)
    want(c, p, T0, "A", "B")
    ing.step(T0)
    src.push(("bars", "B", [ROW]), HISTORY_BROKEN)
    ing.step(T0 + 1)
    src.push(("bars", "A", [ROW]))                                        # already on its way: proves nothing
    ing.step(T0 + 2)
    opened.append("C")
    ing.step(T0 + 4)
    assert "2105" in bars(c, p, "C")["error"]
    src.push(("bars", "B", [ROW]))                                        # an open stream is not an answer either
    ing.step(T0 + 20)
    assert got == ["A", "B", "C"]
    src.push(("bars", "C", [ROW]))
    ing.step(T0 + 21)
    assert got[3:] == ["A", "B"]                                          # the others may be silent since the fault
    opened.append("D")
    ing.step(T0 + 24)
    assert bars(c, p, "D") is None                                        # no old fault on a chart opened now


@pytest.mark.parametrize("back", [HISTORY_BACK, ("error", None, ingest.DATA_LOST, "data lost")])
def test_the_late_error_of_a_replaced_request_does_not_stop_the_new_one(r, back):
    src, ing, c, p, _ = chart(r, "A")
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(HISTORY_BROKEN)
    ing.step(T0 + 1)
    src.push(back, ("bar_error", "A", 162, "Historical Market Data Service error"))
    ing.step(T0 + 20)
    ing.step(T0 + 21)
    assert src.charts == {"A"}


def test_a_drawn_chart_gone_silent_in_a_history_fault_is_asked_for_and_its_answer_ends_the_fault(r, monkeypatch):
    src, ing, c, p, _ = chart(r, "A", "B")
    got = asks(src, monkeypatch)
    want(c, p, T0, "A", "B")
    ing.step(T0)
    src.push(("bars", "A", [ROW]), ("bars", "B", [ROW]), HISTORY_BROKEN)
    ing.step(T0 + 1)
    src.push(("bars", "B", [ROW]))                                        # B's stream goes on for a while
    ing.step(T0 + 40)
    ing.step(T0 + 1 + ingest.CHART_RETRY_S)
    assert got == ["A", "B", "A"]
    src.push(("bars", "A", [ROW]))
    ing.step(T0 + 65)
    assert got[3:] == ["B"] and ing.history_fault == ""


def test_a_competing_session_told_right_after_lost_data_keeps_its_pause(r):
    src, ing, c, p, _ = chart(r, "A")
    want(c, p, T0, "A")
    ing.step(T0)
    calls = src.subscribe_calls
    src.push(("error", None, ingest.DATA_LOST, "data lost"), ("error", "A", 10197, COMPETING))
    ing.step(T0 + 1)
    src.push(("quote", "A", {"last": 1.0}))                               # was on its way
    ing.step(T0 + 10)
    assert feed(c, p)["state"] == "down" and src.subscribe_calls == calls
    ing.step(T0 + 1 + ingest.COMPETING_RETRY_S)
    src.push(("quote", "A", {"last": 2.0}))
    ing.step(T0 + 2 + ingest.COMPETING_RETRY_S)
    assert feed(c, p)["state"] == "up" and src.subscribe_calls == calls + 1


def test_a_history_farm_that_breaks_again_at_once_or_a_chart_just_asked_for_is_not_asked(r, monkeypatch):
    src, ing, c, p, opened = chart(r, "A")
    got = asks(src, monkeypatch)
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(HISTORY_BROKEN)
    ing.step(T0 + 1)
    src.push(HISTORY_BACK, HISTORY_BROKEN)
    ing.step(T0 + 30)
    assert got == ["A"] and ing.history_fault
    opened.append("B")
    ing.step(T0 + 32)
    src.push(HISTORY_BACK)
    ing.step(T0 + 33)
    assert got == ["A", "B", "A"]                                         # B was asked for a second ago


def test_bars_in_the_step_of_an_error_get_a_later_time_than_the_error(r):
    src, ing, c, p, _ = chart(r, "A")
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(HISTORY_BROKEN, ("bars", "A", [ROW]))
    ing.step(T0 + 1)                                                      # a client may have read the error in between
    assert T0 + 1 < bars(c, p, "A")["ts"] < T0 + 1.01


def test_a_chart_answered_just_before_a_short_fault_is_asked_for_again_later(r, monkeypatch):
    src, ing, c, p, _ = chart(r, "A")
    got = asks(src, monkeypatch)
    want(c, p, T0, "A")
    ing.step(T0)
    src.push(("bars", "A", [ROW]))
    ing.step(T0 + 1)
    src.push(HISTORY_BROKEN)
    ing.step(T0 + 3)
    src.push(HISTORY_BACK)
    ing.step(T0 + 10)
    assert got == ["A"]
    ing.step(T0 + ingest.CHART_RETRY_S)
    assert got == ["A", "A"]                                              # silent since the fault
