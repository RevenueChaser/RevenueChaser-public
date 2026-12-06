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
    lists: list[str] = []
    yield r, p, src, ingest.Ingest(src, r, lambda: list(lists), prefix=p), lists
    for key in r.scan_iter(f"{p}:*"):
        r.delete(key)


def test_a_listed_symbol_gets_a_line_and_the_next_frame_carries_its_quote(lane):
    r, p, src, ing, lists = lane
    first = quotes.frame(r, 0, T0, prefix=p)
    assert first["seq"] == 0 and first["quotes"] == {} and first["feed"]["state"] == "down"   # no ingest yet
    lists[:] = ["AAPL"]
    ing.step(T0)
    assert src.subscribed == {"AAPL"}
    src.push(("quote", "AAPL", {"last": 101.5, "vol": 1200}))
    ing.step(T0 + 1)
    got = quotes.frame(r, first["seq"], T0 + 1.2, prefix=p)
    assert got["feed"]["state"] == "live"
    assert got["quotes"]["AAPL"]["last"] == 101.5 and got["quotes"]["AAPL"]["ts"] == T0 + 1
    assert quotes.frame(r, got["seq"], T0 + 1.5, prefix=p) is None              # nothing moved: 204


def test_only_quotes_that_moved_since_seq_are_sent(lane):
    r, p, src, ing, lists = lane
    lists[:] = ["A", "B", "C"]
    ing.step(T0)
    src.push(("quote", "A", {"last": 1.0}), ("quote", "B", {"last": 2.0}), ("quote", "C", {"last": 3.0}))
    ing.step(T0 + 1)
    seq = quotes.frame(r, 0, T0 + 1, prefix=p)["seq"]
    src.push(("quote", "B", {"last": 2.5}))
    ing.step(T0 + 2)
    assert set(quotes.frame(r, seq, T0 + 2, prefix=p)["quotes"]) == {"B"}


def test_a_released_symbols_old_quote_is_not_served(lane):
    r, p, src, ing, lists = lane
    lists[:] = ["A", "B"]
    ing.step(T0)
    src.push(("quote", "A", {"last": 1.0}), ("quote", "B", {"last": 2.0}))
    ing.step(T0 + 1)
    lists[:] = ["A"]
    end = T0 + ingest.SYMBOLS_EVERY_S + ingest.RELEASE_S + 1
    t = T0 + 2
    while t <= end:
        ing.step(t)
        t += 1
    assert set(quotes.frame(r, 0, end, prefix=p)["quotes"]) == {"A"}


def test_a_down_feed_is_always_sent_and_a_dead_ingest_reads_stale(lane):
    r, p, src, ing, lists = lane
    lists[:] = ["A"]
    ing.step(T0)
    seq = quotes.frame(r, 0, T0, prefix=p)["seq"]
    src.drop("gateway restart")
    src.down = True
    ing.step(T0 + 1)
    got = quotes.frame(r, seq, T0 + 1.5, prefix=p)
    assert got is not None and got["feed"]["state"] == "down" and float(got["feed"]["since"]) == T0 + 1
    src.down = False
    ing.step(T0 + 3)
    assert quotes.frame(r, seq, T0 + 3 + ingest.STALE_S + 1, prefix=p)["feed"]["state"] == "stale"


def test_a_refused_symbol_is_named(lane):
    r, p, src, ing, lists = lane
    src.max_lines = 1
    lists[:] = ["A", "B"]
    ing.step(T0)
    got = quotes.frame(r, 0, T0 + 0.5, prefix=p)
    assert "101" in got["feed"]["not_live"]["B"] and "A" not in got["feed"]["not_live"]
