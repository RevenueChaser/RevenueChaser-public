"""#1765 (Brain, 6 Dec 2026 19:15): the live set is what the screens want — the open list first, then the board on screen,
each in its own order, cut at 90 by the ingest; nothing open, nothing live. Real Redis (CI runs one)."""
from __future__ import annotations

import json
import os
import uuid

import pytest

from revenuechaser.v2.live import ingest, wants
from revenuechaser.v2.live.fake import FakeSource

T0 = 1_800_000_000.0
LISTS = {"big": [f"L{i:03d}" for i in range(140)], "small": ["NVDA", "AAPL"]}


def test_lists_by_id_keeps_each_lists_order_once():
    payload = {"lists": [{"id": "a", "tickers": ["nvda", "AAPL", "NVDA", ""]}, {"id": "b", "tickers": []}]}
    assert wants.lists_by_id(payload) == {"a": ["NVDA", "AAPL"], "b": []}


def test_tickers_in_walks_a_board_envelope_in_row_order():
    data = {"as_of": "x", "rows": [{"ticker": "msft", "peers": [{"ticker": "AAPL"}]}, {"ticker": "MSFT"}, {"name": "-"}]}
    assert wants.tickers_in(data) == ["MSFT", "AAPL"]


def test_a_bad_want_key_is_refused():
    with pytest.raises(ValueError):
        wants.mark(None, "list", "../etc")
    with pytest.raises(ValueError):
        wants.mark(None, "screen", "x")


needs_redis = pytest.mark.skipif(not os.getenv("RC_REDIS_URL"), reason="needs a Redis at RC_REDIS_URL (CI runs one)")


@pytest.fixture
def r():
    import redis
    client = redis.Redis.from_url(os.environ["RC_REDIS_URL"], decode_responses=True)
    prefix = f"rc:test:wants:{uuid.uuid4().hex[:12]}"
    yield client, prefix
    for key in client.scan_iter(f"{prefix}:*"):
        client.delete(key)


def make(r, boards=None):
    client, p = r
    calls = {"lists": 0, "board": 0}

    def lists():
        calls["lists"] += 1
        return LISTS

    def board(key):
        calls["board"] += 1
        return (boards or {}).get(key, [])

    clock = {"t": 0.0}
    w = wants.Wants(client, prefix=p, lists=lists, board=board, clock=lambda: clock["t"])
    return client, p, w, calls, clock


@needs_redis
def test_nothing_open_means_an_empty_set_and_no_line(r):
    client, p, w, calls, _ = make(r)
    src = FakeSource()
    ing = ingest.Ingest(src, client, w, prefix=p)
    for t in range(30):
        ing.step(T0 + t)
    assert w() == [] and src.subscribe_calls == 0 and calls["lists"] == 0   # no need: not even a read of the lists


@needs_redis
def test_the_open_list_comes_first_then_the_board_and_a_long_list_keeps_its_own_first_90(r):
    client, p, w, calls, _ = make(r, boards={"module_swing_potential": ["AAPL", "TSLA"]})
    wants.mark(client, "board", "module_swing_potential", prefix=p)
    wants.mark(client, "list", "big", prefix=p)
    assert w() == LISTS["big"] + ["AAPL", "TSLA"]
    src = FakeSource()
    ing = ingest.Ingest(src, client, w, prefix=p)
    ing.step(T0)
    assert src.subscribed == set(LISTS["big"][:ingest.MAX_LINES])
    not_live = json.loads(client.hget(f"{p}:feed", "not_live"))
    assert set(not_live) == set(LISTS["big"][ingest.MAX_LINES:]) | {"AAPL", "TSLA"}   # named, never dropped silently


@needs_redis
def test_a_want_lapses_without_a_poll_and_the_http_reads_are_cached(r):
    client, p, w, calls, clock = make(r)
    wants.mark(client, "list", "small", prefix=p)
    assert 0 < client.ttl(f"{p}:want:list:small") <= wants.WANT_TTL_S
    assert w() == ["NVDA", "AAPL"] and w() == ["NVDA", "AAPL"]
    assert calls["lists"] == 1                                            # one dashboard read per LISTS_EVERY_S
    clock["t"] = wants.LISTS_EVERY_S
    w()
    assert calls["lists"] == 2
    client.delete(f"{p}:want:list:small")                                  # what the TTL does when the screen closes
    assert w() == []


def _no_scan(real):
    def execute(self, *args, **kw):
        assert args[0] not in ("SCAN", "KEYS"), "that walks the ops state's 200,000 keys at every step"
        return real(self, *args, **kw)
    return execute


@needs_redis
def test_the_needs_are_read_without_scanning_redis_and_a_lapsed_one_is_forgotten(r, monkeypatch):
    import redis
    client, p, w, calls, _ = make(r)
    wants.mark(client, "list", "small", prefix=p)
    wants.mark(client, "sym", "TSLA", prefix=p)
    with monkeypatch.context() as m:
        m.setattr(redis.Redis, "execute_command", _no_scan(redis.Redis.execute_command))
        assert w() == ["TSLA", "NVDA", "AAPL"]
    client.delete(f"{p}:want:sym:TSLA")
    assert w() == ["NVDA", "AAPL"] and client.smembers(f"{p}:wants") == {"list:small"}


@needs_redis
def test_the_opened_ticker_comes_before_the_lists_and_is_the_one_charted(r):
    client, p, w, calls, _ = make(r)
    wants.mark(client, "list", "small", prefix=p)
    wants.mark(client, "sym", "BRK.B", prefix=p)
    client.pexpire(f"{p}:want:sym:BRK.B", 4000)                            # the ticker opened before this one
    wants.mark(client, "sym", "TSLA", prefix=p)
    assert w() == ["TSLA", "BRK.B", "NVDA", "AAPL"] and w.opened == ["TSLA", "BRK.B"]
    client.pexpire(f"{p}:want:sym:TSLA", 3000)                             # the other screen renews its own first
    wants.mark(client, "sym", "BRK.B", prefix=p)
    w()
    assert w.opened == ["TSLA", "BRK.B"]                                   # still the last one opened
    client.delete(f"{p}:want:sym:TSLA", f"{p}:want:sym:BRK.B")
    assert w() == ["NVDA", "AAPL"] and w.opened == []


@needs_redis
def test_a_failed_read_keeps_what_was_read_and_is_not_repeated_at_once(r):
    client, p, w, calls, clock = make(r)
    wants.mark(client, "list", "small", prefix=p)
    assert w() == ["NVDA", "AAPL"]
    tries = []

    def down():
        tries.append(clock["t"])
        raise OSError("timed out")
    w.lists = down
    clock["t"] = wants.LISTS_EVERY_S
    with pytest.raises(OSError):
        w()
    assert w() == ["NVDA", "AAPL"] and len(tries) == 1
    clock["t"] += wants.RETRY_S
    with pytest.raises(OSError):
        w()


@needs_redis
def test_an_open_flow_names_one_ticker_and_keeps_its_price_live_before_the_list(r):
    client, p, w, calls, _ = make(r)
    wants.mark(client, "list", "small", prefix=p)
    wants.mark(client, "flow", "MSFT", prefix=p)
    client.pexpire(f"{p}:want:flow:MSFT", 4000)                            # opened before this one
    wants.mark(client, "flow", "TSLA", prefix=p)
    assert w() == ["TSLA", "MSFT", "NVDA", "AAPL"] and w.flow == "TSLA" and w.opened == []
    client.delete(f"{p}:want:flow:TSLA", f"{p}:want:flow:MSFT")
    assert w() == ["NVDA", "AAPL"] and w.flow is None
