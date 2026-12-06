"""#1764: the quotes frame, fed end to end by the ingest on the fake source and a real Redis (CI runs one)."""
from __future__ import annotations

import os
import uuid

import pytest

from revenuechaser.v2.door import quotes
from revenuechaser.v2.live import ingest
from revenuechaser.v2.live.fake import FakeSource

pytestmark = pytest.mark.skipif(not os.getenv("RC_REDIS_URL"), reason="needs a Redis at RC_REDIS_URL (CI runs one)")

T0 = 1_800_000_000.0


@pytest.fixture
def lane():
    import redis
    r = redis.Redis.from_url(os.environ["RC_REDIS_URL"], decode_responses=True)
    p = f"rc:test:quotes:{uuid.uuid4().hex[:12]}"
    src = FakeSource()
    yield r, p, src, ingest.Ingest(src, r, prefix=p)
    for key in r.scan_iter(f"{p}:*"):
        r.delete(key)


def test_asking_puts_a_symbol_on_a_line_and_the_next_frame_carries_its_quote(lane):
    r, p, src, ing = lane
    first = quotes.frame(r, ["aapl"], 0, T0, prefix=p)
    assert first["quotes"] == {} and first["feed"]["state"] == "down"   # no ingest step yet
    ing.step(T0)
    assert src.subscribed == {"AAPL"}
    src.push(("quote", "AAPL", {"last": 101.5, "vol": 1200}))
    ing.step(T0 + 1)
    got = quotes.frame(r, ["AAPL"], first["seq"], T0 + 1.2, prefix=p)
    assert got["feed"]["state"] == "live"
    assert got["quotes"]["AAPL"]["last"] == 101.5 and got["quotes"]["AAPL"]["ts"] == T0 + 1
    assert quotes.frame(r, ["AAPL"], got["seq"], T0 + 1.5, prefix=p) is None     # nothing moved: 204


def test_only_the_clients_symbols_that_moved_are_sent(lane):
    r, p, src, ing = lane
    quotes.frame(r, ["A", "B", "C"], 0, T0, prefix=p)
    ing.step(T0)
    src.push(("quote", "A", {"last": 1.0}), ("quote", "B", {"last": 2.0}), ("quote", "C", {"last": 3.0}))
    ing.step(T0 + 1)
    seq = quotes.frame(r, ["A", "B"], 0, T0 + 1, prefix=p)["seq"]
    src.push(("quote", "B", {"last": 2.5}), ("quote", "C", {"last": 3.5}))
    ing.step(T0 + 2)
    got = quotes.frame(r, ["A", "B"], seq, T0 + 2, prefix=p)
    assert set(got["quotes"]) == {"B"}                                   # A did not move, C is not this client's


def test_a_down_feed_is_always_sent_even_with_nothing_moved(lane):
    r, p, src, ing = lane
    quotes.frame(r, ["A"], 0, T0, prefix=p)
    ing.step(T0)
    seq = quotes.frame(r, ["A"], 0, T0, prefix=p)["seq"]
    src.drop("gateway restart")
    src.down = True
    ing.step(T0 + 1)
    got = quotes.frame(r, ["A"], seq, T0 + 1.5, prefix=p)
    assert got is not None and got["feed"]["state"] == "down" and float(got["feed"]["since"]) == T0 + 1
    # The ingest itself stops: its heartbeat ages past 5 s and the feed reads stale, not live.
    src.down = False
    ing.step(T0 + 3)
    assert quotes.frame(r, ["A"], seq, T0 + 3 + ingest.STALE_S + 1, prefix=p)["feed"]["state"] == "stale"


def test_a_refused_symbol_is_named_to_its_client(lane):
    r, p, src, ing = lane
    src.max_lines = 1
    quotes.frame(r, ["A", "B"], 0, T0, prefix=p)
    ing.step(T0)
    got = quotes.frame(r, ["A", "B"], 0, T0 + 0.5, prefix=p)
    assert "101" in got["feed"]["not_live"]["B"] and "A" not in got["feed"]["not_live"]


def test_at_most_90_symbols_are_stamped(lane):
    r, p, _, _ = lane
    quotes.frame(r, [f"S{i}" for i in range(200)], 0, T0, prefix=p)
    assert r.zcard(f"{p}:want") == ingest.MAX_LINES
