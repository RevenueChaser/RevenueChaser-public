"""#1764: the quotes frame, fed end to end by the ingest on the fake source and a real Redis (CI runs one)."""
from __future__ import annotations

import asyncio
import json
import os
import uuid
from datetime import datetime, timezone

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


def test_the_feed_says_whether_new_york_trades_today(lane):
    r, p, *_ = lane
    at = lambda *day: datetime(*day, 15, 0, tzinfo=timezone.utc).timestamp()  # 10:00 in New York
    said = {day: quotes.frame(r, 0, at(*day), prefix=p)["feed"]["trading_day"]
            for day in [(2026, 12, 24), (2026, 12, 25), (2026, 12, 26), (2099, 1, 5)]}
    assert list(said.values()) == [True, False, False, None]


def test_the_feed_says_when_todays_session_ends(lane):
    r, p, *_ = lane
    at = lambda *t: int(datetime(*t, tzinfo=timezone.utc).timestamp())
    said = [quotes.frame(r, 0, at(*day, 15, 0), prefix=p)["feed"]["closes"]
            for day in [(2026, 12, 24), (2026, 12, 23), (2026, 12, 25), (2099, 1, 5)]]
    assert said == [at(2026, 12, 24, 18, 0), at(2026, 12, 23, 21, 0), None, None]   # 13:00 and 16:00 in New York


def test_the_feed_names_the_two_sessions_before_today(lane):
    r, p, *_ = lane
    at = lambda *day: datetime(*day, 15, 0, tzinfo=timezone.utc).timestamp()
    said = [quotes.frame(r, 0, at(*day), prefix=p)["feed"]["prior"]
            for day in [(2026, 12, 24), (2026, 12, 25), (2026, 12, 28), (2099, 1, 5)]]
    assert said == [["2026-12-23", "2026-12-22"], ["2026-12-24", "2026-12-23"], ["2026-12-24", "2026-12-23"], None]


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


def test_a_number_taken_before_its_quote_is_written_is_not_skipped(lane):
    r, p, src, ing, lists = lane
    lists[:] = ["A"]
    ing.step(T0)
    src.push(("quote", "A", {"last": 1.0}))
    ing.step(T0 + 1)
    r.incr(f"{p}:quote:seq")                          # the ingest is between its two writes
    seq = quotes.frame(r, 0, T0 + 1, prefix=p)["seq"]
    r.hset(f"{p}:quote:A", mapping={"last": 2.0, "seq": seq + 1})
    r.zadd(f"{p}:quote:changed", {"A": seq + 1})
    assert quotes.frame(r, seq, T0 + 1, prefix=p)["quotes"]["A"]["last"] == 2.0


def test_a_client_from_before_redis_was_emptied_starts_again(lane):
    r, p, src, ing, lists = lane
    lists[:] = ["A"]
    ing.step(T0)
    src.push(("quote", "A", {"last": 1.0}))
    ing.step(T0 + 1)
    assert quotes.frame(r, 999_999, T0 + 1, prefix=p)["quotes"]["A"]["last"] == 1.0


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


fastapi_testclient = pytest.importorskip("fastapi.testclient")


@pytest.fixture
def door(lane, monkeypatch):
    from revenuechaser.v2.door import app as door_app
    r, p, src, ing, lists = lane
    monkeypatch.setenv("RC_DOOR_HOSTS", "127.0.0.1")
    monkeypatch.setattr(quotes, "PREFIX", p)
    with fastapi_testclient.TestClient(door_app.create_app(), base_url="http://127.0.0.1:8100") as c:
        yield c, lane


def test_the_route_answers_a_frame_then_204_and_a_down_feed_always(door, monkeypatch):
    c, (r, p, src, ing, lists) = door
    lists[:] = ["AAPL"]
    ing.step(T0)
    src.push(("quote", "AAPL", {"last": 101.5}))
    ing.step(T0 + 1)
    monkeypatch.setattr(quotes, "now", lambda: T0 + 1.2)
    got = c.get("/api/v1/quotes", params={"since": 0})
    assert got.status_code == 200 and got.headers["cache-control"] == "no-store"
    body = got.json()
    assert body["quotes"]["AAPL"]["last"] == 101.5 and body["feed"]["state"] == "live"
    assert c.get("/api/v1/quotes", params={"since": body["seq"]}).status_code == 204
    src.drop("gateway restart")
    src.down = True
    ing.step(T0 + 1.1)
    again = c.get("/api/v1/quotes", params={"since": body["seq"]})
    assert again.status_code == 200 and again.json()["feed"]["state"] == "down"


def test_the_route_is_503_without_a_live_lane_and_refuses_a_bad_since(door, monkeypatch):
    c, _ = door
    assert c.get("/api/v1/quotes", params={"since": -1}).status_code == 422
    monkeypatch.delenv("RC_REDIS_URL")
    assert c.get("/api/v1/quotes").status_code == 503
    assert c.post("/api/v1/quotes").status_code == 405


def test_the_route_marks_the_open_list_and_board_and_refuses_an_unknown_one(door):
    from revenuechaser.v2.live import wants
    c, (r, p, src, ing, lists) = door
    assert c.get("/api/v1/quotes", params={"list": "1-buyume-motoru", "board": "module_swing_potential"}).status_code == 200
    assert 0 < r.ttl(f"{p}:want:list:1-buyume-motoru") <= wants.WANT_TTL_S
    assert 0 < r.ttl(f"{p}:want:board:module_swing_potential") <= wants.WANT_TTL_S
    assert c.get("/api/v1/quotes", params={"board": "module_nope"}).status_code == 404
    assert c.get("/api/v1/quotes", params={"list": "../x"}).status_code == 422
    assert not list(r.scan_iter(f"{p}:want:board:module_nope"))


def test_an_opened_ticker_is_marked_in_upper_case(door):
    c, (r, p, src, ing, lists) = door
    assert c.get("/api/v1/quotes", params={"sym": "brk.b"}).status_code == 200
    assert r.exists(f"{p}:want:sym:BRK.B") and not r.exists(f"{p}:want:sym:brk.b")


def test_bars_answer_200_then_204_and_404_without_any(door, monkeypatch):
    c, (r, p, src, ing, lists) = door
    assert c.get("/api/v1/bars/NVDA").status_code == 404
    lists[:] = ["NVDA"]
    ing.charts = lambda: ["NVDA"]
    ing.step(T0)
    src.push(("bars", "NVDA", [(60, 1.0, 2.0, 0.5, 1.5, 10.0)]))
    ing.step(T0 + 1)
    got = c.get("/api/v1/bars/nvda")
    assert got.status_code == 200 and got.headers["cache-control"] == "no-store"
    assert got.json()["t"] == [60] and got.json()["c"] == [1.5]
    assert c.get("/api/v1/bars/NVDA", params={"since": got.json()["ts"]}).status_code == 204
    monkeypatch.delenv("RC_REDIS_URL")
    assert c.get("/api/v1/bars/NVDA").status_code == 503


@pytest.fixture
def charted(door):
    """NVDA's chart: 30 bars from the open of a full day."""
    c, (r, p, src, ing, lists) = door
    lists[:] = ["NVDA"]
    ing.charts = lambda: ["NVDA"]
    ing.step(T0)
    first = int(datetime(2026, 12, 22, 14, 30, tzinfo=timezone.utc).timestamp())
    src.push(("bars", "NVDA", [(first + 60 * i, 10.0 + i, 11.0 + i, 9.0 + i, 10.5 + i, 100.0) for i in range(30)]))
    ing.step(T0 + 1)
    yield c, door[1], first
    quotes._CHARTS.clear()


def test_bars_without_a_choice_are_the_stored_minutes(charted):
    """The app from before the indicators reads these columns."""
    c, (r, p, *_), first = charted
    got = c.get("/api/v1/bars/NVDA").json()
    assert got == {"t": [first + 60 * i for i in range(30)], "o": [10.0 + i for i in range(30)],
                   "h": [11.0 + i for i in range(30)], "l": [9.0 + i for i in range(30)],
                   "c": [10.5 + i for i in range(30)], "v": [100.0] * 30, "ts": T0 + 1, "tf": 1, "end": first + 1800, "ind": []}


def test_ten_sessions_are_held_and_their_5_minute_candles_all_sent():
    assert ingest.MAX_BARS == 10 * 390 and ingest.MAX_BARS // 5 <= quotes.chart_indicators.SENT


def test_an_unchanged_chart_is_not_read_again(charted, monkeypatch):
    """Ten days are 200 kB, and a screen asks every second."""
    c, *_ = charted
    ts = c.get("/api/v1/bars/NVDA").json()["ts"]
    monkeypatch.setattr(quotes, "json", None)
    assert c.get("/api/v1/bars/NVDA", params={"since": ts}).status_code == 204


def test_bars_fold_and_carry_the_indicators_asked_for(charted):
    c, _, first = charted
    stored = c.get("/api/v1/bars/NVDA").json()
    got = c.get("/api/v1/bars/nvda", params={"tf": 5, "ind": "sma:2,vwap"})
    assert got.status_code == 200 and got.headers["cache-control"] == "no-store"
    body = got.json()
    assert body["tf"] == 5 and body["ts"] == stored["ts"] and body["end"] == first + 1800
    assert body["t"] == [first + 300 * i for i in range(6)] and body["v"] == [500.0] * 6
    assert [i["key"] for i in body["ind"]] == ["sma:2", "vwap"]
    assert body["ind"][0]["series"][0]["v"][:2] == [None, 17.0]          # closes 14.5 and 19.5
    alone = c.get("/api/v1/bars/NVDA", params={"ind": "sma:2"}).json()
    assert alone["tf"] == 1 and alone["t"] == stored["t"]


def test_a_chosen_chart_answers_204_until_its_bars_change(charted):
    c, (r, p, src, ing, lists), first = charted
    ask = {"tf": 5, "ind": "ema:9"}
    ts = c.get("/api/v1/bars/NVDA", params=ask).json()["ts"]
    assert c.get("/api/v1/bars/NVDA", params={**ask, "since": ts}).status_code == 204
    src.push(("bars", "NVDA", [(first + 60 * 29, 39.0, 90.0, 38.0, 80.0, 700.0)]))
    ing.step(T0 + 6)
    again = c.get("/api/v1/bars/NVDA", params={**ask, "since": ts})
    assert again.status_code == 200 and again.json()["c"][-1] == 80.0


def test_between_two_minutes_only_the_newest_bar_is_read_and_a_new_minute_reads_all(charted, monkeypatch):
    c, (r, p, src, ing, lists), first = charted
    ask = {"tf": 5, "ind": "ema:9,vwap"}
    asked, real = [], type(r).hmget
    monkeypatch.setattr(type(r), "hmget", lambda self, key, *names: asked.append("held" in names) or real(self, key, *names))

    def after(t, *row):
        asked.clear()
        src.push(("bars", "NVDA", [row]))
        ing.step(T0 + t)
        got = c.get("/api/v1/bars/NVDA", params=ask).json()
        quotes._CHARTS.clear()
        read = list(asked)
        assert c.get("/api/v1/bars/NVDA", params=ask).json() == got          # what a door that just started answers
        return got, read

    c.get("/api/v1/bars/NVDA", params=ask)
    got, read = after(6, first + 60 * 29, 39.0, 90.0, 38.0, 80.0, 700.0)
    assert read == [False] and got["c"][-1] == 80.0 and got["h"][-1] == 90.0 and got["v"][-1] == 1100.0
    got, read = after(7, first + 60 * 30, 80.0, 81.0, 79.0, 80.5, 10.0)
    assert read == [False, True] and got["t"][-1] == first + 1800 and len(got["ind"][0]["series"][0]["v"]) == 7


def test_a_chart_with_an_error_says_it_and_loses_it_with_the_next_bar(charted):
    c, (r, p, src, ing, lists), first = charted
    assert "error" not in c.get("/api/v1/bars/NVDA").json()
    src.push(("bar_error", "NVDA", 162, "no permissions"))
    ing.step(T0 + 6)
    assert "162" in c.get("/api/v1/bars/NVDA").json()["error"]
    ing.step(T0 + 7 + ingest.CHART_RETRY_S)
    src.push(("bars", "NVDA", [(first + 60 * 29, 39.0, 90.0, 38.0, 80.0, 700.0)]))
    ing.step(T0 + 8 + ingest.CHART_RETRY_S)
    got = c.get("/api/v1/bars/NVDA").json()
    assert "error" not in got and got["c"][-1] == 80.0


def test_two_readers_of_one_chart_calculate_once(charted, monkeypatch):
    c, *_ = charted
    calls = []
    real = quotes.chart_indicators.Chart.text
    monkeypatch.setattr(quotes.chart_indicators.Chart, "text", lambda *a: calls.append(1) or real(*a))
    ask = {"tf": 5, "ind": "ema:9"}
    assert c.get("/api/v1/bars/NVDA", params=ask).json() == c.get("/api/v1/bars/NVDA", params=ask).json()
    assert len(calls) == 1
    assert c.get("/api/v1/bars/NVDA", params={**ask, "tf": 15}).json()["tf"] == 15 and len(calls) == 2
    for n in range(2, 2 + 2 * quotes.KEPT_CHARTS):
        assert c.get("/api/v1/bars/NVDA", params={"ind": f"sma:{n}"}).status_code == 200
    assert len(quotes._CHARTS) == quotes.KEPT_CHARTS


def test_a_calculated_chart_is_gzipped_for_a_client_that_takes_it(charted):
    c, *_ = charted
    ask = {"tf": 5, "ind": "ema:9"}
    packed, plain = (c.get("/api/v1/bars/NVDA", params=ask, headers={"Accept-Encoding": e}) for e in ("gzip", "identity"))
    assert packed.headers["content-encoding"] == "gzip" and "content-encoding" not in plain.headers
    assert packed.json() == plain.json() and packed.headers["vary"] == plain.headers["vary"] == "Accept-Encoding"


def test_a_bad_choice_is_refused_before_the_204(charted):
    c, *_ = charted
    late = {"since": T0 + 1000}
    bad = c.get("/api/v1/bars/NVDA", params={**late, "ind": "ema:1"})
    assert bad.status_code == 400 and "2 to 400" in bad.json()["detail"]
    assert c.get("/api/v1/bars/NVDA", params={**late, "tf": 7}).status_code == 422
    assert c.get("/api/v1/bars/NVDA", params={**late, "ind": "ema:9"}).status_code == 204
    assert c.get("/api/v1/bars/AMD", params={"ind": "ema:9"}).status_code == 404


def test_a_full_store_counts_as_cut(charted, monkeypatch):
    """The ingest drops the oldest bars at its cap, so a first day that then starts late has lost its start."""
    c, (r, p, src, ing, lists), first = charted
    monkeypatch.setattr(ingest, "MAX_BARS", 20)
    monkeypatch.setattr(quotes, "MAX_BARS", 20)
    src.push(("bars", "NVDA", [(first + 60 * 30, 40.0, 41.0, 39.0, 40.5, 100.0)]))
    ing.step(T0 + 6)
    got = c.get("/api/v1/bars/NVDA", params={"tf": 5, "ind": "vwap"}).json()
    assert got["t"][0] == first + 60 * 15 and set(got["ind"][0]["series"][0]["v"]) == {None}


def test_the_indicators_are_listed_without_a_live_lane(door, monkeypatch):
    c, _ = door
    monkeypatch.delenv("RC_REDIS_URL")
    got = c.get("/api/v1/indicators")
    assert got.status_code == 200 and [i["id"] for i in got.json()["indicators"]] == ["sma", "ema", "vwap", "bb", "rsi", "macd"]


def sent(body: str) -> list[dict]:
    """The frames of a stream's body, each checked against its event id."""
    out = []
    for block in body.strip().split("\n\n"):
        event_id, data = block.split("\n")
        out.append(json.loads(data.removeprefix("data: ")))
        assert event_id == f"id: {out[-1]['seq']}"
    return out


def test_the_stream_sends_a_first_frame_marks_the_need_and_ends_at_its_cap(door, monkeypatch):
    c, (r, p, src, ing, lists) = door
    monkeypatch.setattr(quotes, "STREAM_MAX_S", 0.2)
    monkeypatch.setattr(quotes, "STREAM_EVERY_S", 0.05)
    monkeypatch.setattr(quotes, "now", lambda: T0 + 1.2)
    lists[:] = ["AAPL"]
    ing.step(T0)
    src.push(("quote", "AAPL", {"last": 101.5}))
    ing.step(T0 + 1)
    got = c.get("/api/v1/quotes/stream", params={"sym": "AAPL"})
    assert got.status_code == 200 and got.headers["content-type"].startswith("text/event-stream")
    assert got.headers["x-accel-buffering"] == "no" and "Content-Security-Policy" in got.headers
    frames = sent(got.text)
    assert len(frames) == 1 and frames[0]["quotes"]["AAPL"]["last"] == 101.5      # a quiet feed repeats nothing
    assert r.exists(f"{p}:want:sym:AAPL") and quotes._STREAMS == {}
    again = c.get("/api/v1/quotes/stream", headers={"Last-Event-ID": str(frames[0]["seq"])})
    assert [f["quotes"] for f in sent(again.text)] == [{}]                          # resumed: nothing is sent twice


def test_a_stream_carries_a_later_move_and_ends_when_the_reader_leaves(lane, monkeypatch):
    r, p, src, ing, lists = lane
    monkeypatch.setattr(quotes, "PREFIX", p)
    monkeypatch.setattr(quotes, "STREAM_EVERY_S", 0)
    monkeypatch.setattr(quotes, "now", lambda: T0 + 1)
    lists[:] = ["AAPL"]
    ing.step(T0)
    looks = {"n": 0}

    async def gone():
        looks["n"] += 1
        if looks["n"] == 3:
            src.push(("quote", "AAPL", {"last": 5.0}))
            ing.step(T0 + 1)
        return looks["n"] > 5

    async def read():
        return [chunk async for chunk in quotes.events(gone, r, 0, [])]
    frames = sent("".join(asyncio.run(read())))
    assert [f["quotes"].get("AAPL", {}).get("last") for f in frames] == [None, 5.0] and looks["n"] == 6


def test_the_stream_after_the_last_free_one_is_refused(door, monkeypatch):
    import time
    c, _ = door
    monkeypatch.setattr(quotes, "_STREAMS", {i: time.monotonic() for i in range(quotes.MAX_STREAMS)})
    got = c.get("/api/v1/quotes/stream")
    assert got.status_code == 503 and "streams" in got.json()["detail"]
    monkeypatch.setattr(quotes, "STREAM_MAX_S", 0)
    quotes._STREAMS[0] = float("-inf")                                    # one that never said it ended
    assert c.get("/api/v1/quotes/stream").status_code == 200


def test_flow_is_marked_and_answers_like_the_bars(door):
    c, (r, p, src, ing, lists) = door
    assert c.get("/api/v1/quotes", params={"flow": "nvda"}).status_code == 200
    assert r.exists(f"{p}:want:flow:NVDA")
    assert c.get("/api/v1/flow/NVDA").status_code == 404
    r.set(f"{p}:flow:NVDA", json.dumps({"ts": T0, "contracts": []}))
    got = c.get("/api/v1/flow/nvda")
    assert got.status_code == 200 and got.json()["contracts"] == []
    assert c.get("/api/v1/flow/NVDA", params={"since": T0}).status_code == 204


def _alerts_copy(r, p, **more):
    doc = {"at": T0, "armed": 1, "tickers": ["NVDA"], "version": "3", "open": T0 - 60, "close": T0 + 600,
           "events": [{"key": "a:1", "title": "NVDA at or above 150.00", "text": "Last price 150.02", "at": T0}], **more}
    r.set(f"{p}:alerts", json.dumps(doc))


def test_the_alerts_say_what_fired_whether_prices_are_watched_and_when_the_phone_asked(door, monkeypatch):
    c, (r, p, src, ing, lists) = door
    monkeypatch.setattr(quotes, "now", lambda: T0 + 1)
    assert c.get("/api/v1/alerts").status_code == 404                  # the live lane has not read them yet
    _alerts_copy(r, p)
    lists[:] = ["NVDA"]
    ing.step(T0)
    src.push(("quote", "NVDA", {"last": 149.0}))
    ing.step(T0 + 1)
    body = c.get("/api/v1/alerts").json()
    assert body["watched"] is True and body["why"] == "" and body["phone_asked"] is None
    assert body["events"][0]["key"] == "a:1" and body["quotes"]["NVDA"]["last"] == 149.0 and body["not_live"] == {}
    assert c.get("/api/v1/alerts", params={"phone": 1}).json()["phone_asked"] == T0 + 1
    src.push(("error", "NVDA", 200, "No security definition"))
    ing.step(T0 + 1)
    assert "200" in c.get("/api/v1/alerts").json()["not_live"]["NVDA"]


def test_alerts_are_not_watched_when_the_feed_is_down_or_the_copy_is_old(door, monkeypatch):
    c, (r, p, src, ing, lists) = door
    _alerts_copy(r, p)
    src.down = True
    ing.step(T0)
    monkeypatch.setattr(quotes, "now", lambda: T0)
    body = c.get("/api/v1/alerts").json()
    assert body["watched"] is False and "connect" in body["why"]
    src.down = False
    ing.step(T0 + 100)
    monkeypatch.setattr(quotes, "now", lambda: T0 + 100)
    body = c.get("/api/v1/alerts").json()                              # the feed lives, the alerts' own thread does not
    assert body["watched"] is False and "stopped reading" in body["why"]


def test_a_held_alerts_answer_comes_when_the_version_changes_and_at_its_end_without_one(door, monkeypatch):
    import threading
    import time
    c, (r, p, src, ing, lists) = door
    _alerts_copy(r, p)
    began = time.monotonic()
    assert c.get("/api/v1/alerts", params={"seen": "2", "wait": 20}).json()["version"] == "3"
    assert c.get("/api/v1/alerts", params={"seen": "3", "wait": 1}).json()["version"] == "3"
    assert 1 <= time.monotonic() - began < 10
    threading.Timer(1.0, lambda: _alerts_copy(r, p, version="4")).start()
    assert c.get("/api/v1/alerts", params={"seen": "3", "wait": 20}).json()["version"] == "4"
    assert time.monotonic() - began < 15
    assert c.get("/api/v1/alerts", params={"wait": 26}).status_code == 422
    assert c.get("/api/v1/alerts", params={"seen": "x"}).status_code == 422
