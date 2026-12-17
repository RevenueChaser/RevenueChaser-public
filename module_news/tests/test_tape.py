"""The live listener (#673): broad-tape headlines from the IBKR Gateway into a JSON-lines tape, the 5-minute trigger
of the dashboard job, and the job's load of the tape into ``boards/news.duckdb``. No real socket, no real dashboard."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

import httpx
import pytest

from revenuechaser.core import rawstore
from revenuechaser.core.providers import ibkr_tws as ibkr
from revenuechaser.module_news import headlines, tape
from revenuechaser.rcdata.tests.ibkr_fixture import FakeGateway, frame

NOW = datetime(2026, 11, 10, 15, 0, tzinfo=timezone.utc).timestamp()


class TapeGateway(FakeGateway):
    """Answers ``reqMktData`` on a news contract with its queued ticks, or refuses a feed the account lacks."""

    def __init__(self):
        super().__init__(last_bar=date(2026, 11, 6))
        self.ticks: dict[str, list[tuple]] = {}
        self.refused: set[str] = set()

    def _answer(self, fields):
        if fields[0] == "1":                   # [1, 11, reqId, conId, symbol, secType, ..., exchange, ...]
            req_id, symbol = fields[2], fields[4]
            if symbol in self.refused:
                self._out += frame(4, 2, req_id, 10197, "No market data during competing live session", "")
                return
            for t in self.ticks.get(symbol, []):
                self._out += frame(84, req_id, *t)
        else:
            super()._answer(fields)


def test_the_client_subscribes_to_a_news_contract_and_reads_its_headlines(monkeypatch):
    gw = TapeGateway()
    monkeypatch.setattr(ibkr, "CONNECT", gw.connect)
    gw.ticks["BRFG:BRFG_ALL"] = [("1794322800000", "BRFG", "BRFG$1", "Stocks open higher", "")]
    with ibkr.TWSClient("127.0.0.1", 4001, client_id=tape.CLIENT_ID) as c:
        c.subscribe_news(1, ibkr.news_contract("brfg"))
        got = c.next_news() or c.next_news()          # the farm notice after startApi reads as None
    sub = [f for f in gw.sent if f[0] == "1"][0]
    assert sub[4:6] == ["BRFG:BRFG_ALL", "NEWS"] and sub[10] == "BRFG" and "mdoff,292" in sub
    assert got == {"req_id": 1, "time_ms": "1794322800000", "provider": "BRFG", "article_id": "BRFG$1",
                   "headline": "Stocks open higher"}
    assert set(gw.message_ids()) <= {"71", "1"}           # never an account, a position or an order


def test_a_refused_feed_raises_with_its_request_id(monkeypatch):
    gw = TapeGateway()
    monkeypatch.setattr(ibkr, "CONNECT", gw.connect)
    gw.refused.add("DJNL:DJNL_ALL")
    with ibkr.TWSClient("127.0.0.1", 4001, client_id=tape.CLIENT_ID) as c:
        c.subscribe_news(3, ibkr.news_contract("DJNL"))
        with pytest.raises(ibkr.HistoryError) as e:
            c.next_news(), c.next_news()              # the farm notice first, then the refusal
    assert e.value.req_id == 3 and e.value.code == 10197


class FakeClient:
    """``subscribe_news`` / ``next_news`` from a script: an item, an error, or None (a quiet read)."""

    def __init__(self, script):
        self.script, self.subs = list(script), []

    def subscribe_news(self, req_id, contract):
        self.subs.append((req_id, contract.symbol))

    def cancel_news(self, req_id):
        self.subs.append((req_id, "cancel"))

    def next_news(self):
        step = self.script.pop(0) if self.script else None
        if isinstance(step, Exception):
            raise step
        return step


def _refused(req_id):
    e = ibkr.HistoryError(10197, "not subscribed")
    e.req_id = req_id
    return e


def test_listen_appends_each_headline_and_drops_a_refused_feed():
    script = [_refused(2), {"req_id": 1, "time_ms": "1794322800000", "provider": "BRFG", "article_id": "a",
                            "headline": "Stocks open higher"},
              {"req_id": 2, "time_ms": "1794322801000", "provider": "X", "article_id": "b", "headline": "late"}, None]
    client, posts = FakeClient(script), []
    tape.listen(client, ["BRFG", "BRFUPDN"], clock=lambda: NOW,
                post=lambda *a, **k: posts.append(a) or httpx.Response(202), until=lambda: not client.script)
    lines = [json.loads(x) for x in tape.day_file(NOW).read_text(encoding="utf-8").splitlines()]
    assert [x["headline"] for x in lines] == ["Stocks open higher"]       # the refused feed's tick is not kept
    assert lines[0]["feed"] == "BRFG"
    assert client.subs == [(1, "BRFG:BRFG_ALL"), (2, "BRFUPDN:BRFUPDN_ALL"), (2, "cancel")]
    assert len(posts) == 1 and posts[0][0].endswith("/run/news_headlines")


def test_the_trigger_fires_every_five_minutes_and_survives_a_down_dashboard():
    t = [NOW]
    client = FakeClient([None] * 4)

    def clock():
        t[0] += 160.0                       # every read moves the clock on
        return t[0]

    calls = []

    def post(*a, **k):
        calls.append(t[0])
        raise httpx.ConnectError("refused")

    tape.listen(client, [], clock=clock, post=post, until=lambda: not client.script)
    assert len(calls) == 2 and calls[1] - calls[0] >= tape.TRIGGER_S


def test_the_feed_list_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("RC_NEWS_TAPE_FEEDS", "djnl, brfg ,DJNL")
    assert tape.feeds() == ["DJNL", "BRFG"]
    monkeypatch.delenv("RC_NEWS_TAPE_FEEDS")
    assert tape.feeds() == list(tape.DEFAULT_FEEDS)


def test_the_default_feeds_leave_out_brfupdn():
    # IBKR answers 200 "no security definition" for BRFUPDN:BRFUPDN_ALL: Analyst Actions has no broad tape,
    # only per-ticker headlines (11 Nov 2026, Joker-6), so asking for it every RESUB_S is wasted.
    assert tape.DEFAULT_FEEDS == ("BRFG", "DJNL")


def _tape(lines, now=NOW, tail=""):
    p = tape.day_file(now)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write("".join(json.dumps(x) + "\n" for x in lines) + tail)


def _line(text, at=NOW - 60, provider="BRFG"):
    return {"received_at": at, "feed": provider, "time_ms": str(int(at * 1000)), "provider": provider,
            "article_id": "x", "headline": text}


def _heads():
    return {r["headline"]: r for r in rawstore.query("SELECT * FROM news_headlines", db="news")}


def test_load_tape_stores_market_headlines_once_and_moves_the_mark():
    _tape([_line("Fed holds rates"), _line("Fed holds rates"), _line("Oil slips", provider="DJ-N")])
    assert headlines.load_tape(now=NOW, run_id="r1") == {"read": 3, "stored": 2}
    rows = _heads()
    assert json.loads(rows["Fed holds rates"]["tickers"]) == [] and rows["Fed holds rates"]["source"] == "BRFG"
    assert rows["Oil slips"]["source"] == "Dow Jones" and rows["Oil slips"]["published_at"] == pytest.approx(NOW - 60)
    assert headlines.load_tape(now=NOW + 300, run_id="r2") == {"read": 0, "stored": 0}   # nothing new


def test_load_tape_leaves_a_half_written_line_for_the_next_pass():
    _tape([_line("First")], tail='{"headline": "Sec')
    assert headlines.load_tape(now=NOW)["read"] == 1
    with open(tape.day_file(NOW), "a", encoding="utf-8") as f:
        f.write('ond", "time_ms": "%d", "provider": "BRFG"}\n' % int(NOW * 1000))
    assert headlines.load_tape(now=NOW + 300) == {"read": 1, "stored": 1} and "Second" in _heads()


def test_load_tape_reads_into_the_next_day_and_keeps_a_ticker_already_stored():
    rawstore.write_rows("news_headlines", [{
        "headline_id": headlines.story_id("Apple beats"), "provider": "ibkr", "published_at": NOW - 120,
        "headline": "Apple beats", "source": "Dow Jones", "tickers": json.dumps(["AAPL"]), "url": None,
        "fetched_at": NOW, "run_id": "s", "run_at": NOW}])
    _tape([_line("Apple beats")])
    headlines.load_tape(now=NOW)
    tomorrow = NOW + 86400
    _tape([_line("Asia opens", at=tomorrow)], now=tomorrow)
    assert headlines.load_tape(now=tomorrow)["stored"] == 1
    rows = _heads()
    assert json.loads(rows["Apple beats"]["tickers"]) == ["AAPL"] and "Asia opens" in rows


def test_a_story_met_again_keeps_its_first_time_source_and_link():
    """#2154, BC-NEWS-F5: a later sighting of a stored story must not move its ``published_at`` past the reading that
    cites it, nor replace its source or link; the tape does not write it again at all."""
    rawstore.write_rows("news_headlines", [{
        "headline_id": headlines.story_id("Fed holds rates"), "provider": "ibkr", "published_at": NOW - 900,
        "headline": "Fed holds rates", "source": "Dow Jones", "tickers": "[]", "url": "https://example.test/a",
        "fetched_at": NOW - 900, "run_id": "s", "run_at": NOW - 900}])
    _tape([_line("Fed holds rates", at=NOW - 60)])
    assert headlines.load_tape(now=NOW) == {"read": 1, "stored": 0}
    row = _heads()["Fed holds rates"]
    assert row["published_at"] == pytest.approx(NOW - 900) and row["source"] == "Dow Jones"
    assert row["url"] == "https://example.test/a" and row["run_id"] == "s"
    # The per-name path: the story gains a ticker and is written, still with its first time and source.
    again = [{"headline_id": headlines.story_id("Fed holds rates"), "provider": "ibkr", "published_at": NOW,
              "headline": "Fed holds rates", "source": "BRFG", "tickers": ["SPY"], "url": None,
              "fetched_at": NOW, "run_id": "r2", "run_at": NOW}]
    out = headlines._merge_tickers(again)
    assert len(out) == 1 and out[0]["published_at"] == pytest.approx(NOW - 900)
    assert out[0]["source"] == "Dow Jones" and out[0]["url"] == "https://example.test/a"
    assert json.loads(out[0]["tickers"]) == ["SPY"]


def test_peek_tape_shows_the_lines_not_stored_yet_and_writes_nothing():
    _tape([_line("Fed holds rates"), _line("Fed holds rates", provider="DJ-N")])
    rows = headlines.peek_tape(now=NOW)
    assert [(r["headline"], r["tickers"], r["run_at"]) for r in rows] == [("Fed holds rates", "[]", None)]
    assert _heads() == {}                                   # nothing stored, no mark moved
    headlines.load_tape(now=NOW)
    assert headlines.peek_tape(now=NOW) == []               # stored now: the poll reads it from the table


def test_a_recurring_title_on_a_later_day_is_a_new_row_and_the_old_one_keeps_its_time():
    """#2154: "North American Morning Briefing" comes every day; the next day's is its own row (shown again), while
    yesterday's row, which a reading may cite, keeps its time."""
    rawstore.write_rows("news_headlines", [{
        "headline_id": headlines.story_id("Morning Briefing"), "provider": "ibkr", "published_at": NOW - 86400,
        "headline": "Morning Briefing", "source": "Dow Jones", "tickers": "[]", "url": None,
        "fetched_at": NOW - 86400, "run_id": "s", "run_at": NOW - 86400}])
    _tape([_line("Morning Briefing", at=NOW - 60, provider="DJ-N")])
    assert [r["headline_id"] for r in headlines.peek_tape(now=NOW)] == [
        headlines.story_id("Morning Briefing") + ":20261110"]
    assert headlines.load_tape(now=NOW)["stored"] == 1
    got = {r["headline_id"]: r["published_at"] for r in
           rawstore.query("SELECT headline_id, published_at FROM news_headlines", db="news")}
    assert got == {headlines.story_id("Morning Briefing"): pytest.approx(NOW - 86400),
                   headlines.story_id("Morning Briefing") + ":20261110": pytest.approx(NOW - 60)}


def test_peek_tape_leaves_out_a_story_already_stored():
    """#2154: a re-sighted story is not shown again at its new time; the table's row stands."""
    rawstore.write_rows("news_headlines", [{
        "headline_id": headlines.story_id("Fed holds rates"), "provider": "ibkr", "published_at": NOW - 900,
        "headline": "Fed holds rates", "source": "BRFG", "tickers": "[]", "url": None,
        "fetched_at": NOW - 900, "run_id": "s", "run_at": NOW - 900}])
    _tape([_line("Fed holds rates"), _line("Oil slips")])
    assert [r["headline"] for r in headlines.peek_tape(now=NOW)] == ["Oil slips"]


def test_an_entity_in_a_headline_is_unescaped_once_and_keeps_one_id():
    """BC-NEWS-F6: ``clean`` turns ``&amp;`` into ``&``, so a story has one id whichever source sent it; a text
    that already held ``&lt;`` literally (Finnhub's ``&amp;lt;``) is unescaped once, not twice."""
    assert headlines.clean("{A:1:C:2}!AT&amp;T up") == "AT&T up"
    assert headlines.story_id(headlines.clean("AT&amp;T up")) == headlines.story_id("AT&T up")
    assert headlines.clean("a &amp;lt; b") == "a &lt; b"


def test_a_refused_feed_is_asked_again_and_an_unknown_request_error_is_ignored():
    t = [NOW]
    client = FakeClient([_refused(1), _refused(99), None, None])

    def clock():
        return t[0]

    def until():
        t[0] += tape.RESUB_S / 2                 # each loop moves half the wait on
        return not client.script

    tape.listen(client, ["BRFG"], clock=clock, post=lambda *a, **k: httpx.Response(202), until=until)
    # cancelled, then asked again under a new id, once
    assert client.subs == [(1, "BRFG:BRFG_ALL"), (1, "cancel"), (2, "BRFG:BRFG_ALL")]


def test_the_five_minute_schedule_carries_over_a_reconnect():
    state, posts = {}, []
    post = lambda *a, **k: posts.append(1) or httpx.Response(202)
    for _ in range(3):                          # three short connections inside one five-minute window
        client = FakeClient([None])
        tape.listen(client, [], clock=lambda: NOW, post=post, until=lambda: not client.script, state=state)
    assert len(posts) == 1


def test_data_lost_ends_the_connection_so_the_listener_resubscribes(monkeypatch):
    gw = TapeGateway()
    monkeypatch.setattr(ibkr, "CONNECT", gw.connect)
    gw.ticks["BRFG:BRFG_ALL"] = []
    with ibkr.TWSClient("127.0.0.1", 4001, client_id=tape.CLIENT_ID) as c:
        c.subscribe_news(1, ibkr.news_contract("BRFG"))
        gw._out += frame(4, 2, -1, 1101, "Connectivity between IB and TWS has been restored- data lost.", "")
        with pytest.raises(ibkr.TWSError) as e:
            c.next_news(), c.next_news()
    assert not isinstance(e.value, ibkr.HistoryError) and "1101" in str(e.value)


# ── #1857: Finnhub's market stories are copied into the Market lane; company stories only into a name's list ──
# Every story, publisher and link below is invented.

def _finnhub(monkeypatch, market=(), company=()):
    from revenuechaser.rcdata import read
    monkeypatch.setattr(headlines, "_market_file", lambda: True)
    monkeypatch.setattr(read, "market_news", lambda fetched_after=None: [
        s for s in market if fetched_after is None or s["fetched_at"] > fetched_after])
    monkeypatch.setattr(read, "company_news", lambda ticker, published_from=0.0: [
        s for s in company if s["ticker"] == ticker and s["published_at"] >= published_from])


def _story(headline, fetched_at=NOW - 30, at=NOW - 60, **more):
    return {"news_id": abs(hash(headline)) % 10 ** 6, "published_at": at, "headline": headline,
            "publisher": "Example Wire", "url": "https://news.example/a", "fetched_at": fetched_at, **more}


def test_load_finnhub_copies_new_market_stories_once_and_moves_the_mark(monkeypatch):
    market = [_story("Invented rate decision surprises"), _story("  "), _story("Old invented story", at=NOW - 3 * 86400),
              _story("Invented buyer&apos;s offer &amp; terms")]
    _finnhub(monkeypatch, market)
    assert headlines.load_finnhub(now=NOW, run_id="r1") == {"read": 4, "stored": 2}
    assert "Invented buyer's offer & terms" in _heads()
    row = _heads()["Invented rate decision surprises"]
    assert (row["provider"], row["source"], row["url"], row["tickers"]) == (
        "finnhub", "Example Wire", "https://news.example/a", "[]")
    assert headlines.load_finnhub(now=NOW + 300) == {"read": 0, "stored": 0}          # the mark moved
    market.append(_story("A later invented story", fetched_at=NOW + 400, at=NOW + 390))
    assert headlines.load_finnhub(now=NOW + 600) == {"read": 1, "stored": 1}


def test_a_copy_run_twice_writes_no_second_row(monkeypatch):
    _finnhub(monkeypatch, [_story("Invented rate decision surprises")])
    monkeypatch.setattr(headlines, "_move_mark", lambda *a: None)          # the pass stopped before the mark
    headlines.load_finnhub(now=NOW)
    assert headlines.load_finnhub(now=NOW + 300) == {"read": 1, "stored": 0} and len(_heads()) == 1


def test_one_story_under_both_sources_is_one_row_in_either_order(monkeypatch):
    _finnhub(monkeypatch, [_story("Fed holds rates"), _story("Apple beats")])
    rawstore.write_rows("news_headlines", [{
        "headline_id": headlines.story_id("Apple beats"), "provider": "ibkr", "published_at": NOW - 120,
        "headline": "Apple beats", "source": "Dow Jones", "tickers": json.dumps(["AAPL"]), "url": None,
        "fetched_at": NOW, "run_id": "s", "run_at": NOW}])
    assert headlines.load_finnhub(now=NOW)["stored"] == 1                 # IBKR's row is left as it is
    rows = _heads()
    assert rows["Apple beats"]["provider"] == "ibkr" and json.loads(rows["Apple beats"]["tickers"]) == ["AAPL"]
    _tape([_line("Fed holds rates", provider="DJ-N")])                      # the tape brings the other one later
    headlines.load_tape(now=NOW + 60)
    rows = _heads()
    # #2154: the stored story keeps its row (time, publisher, link); the tape does not write it again.
    assert len(rows) == 2 and rows["Fed holds rates"]["provider"] == "finnhub"


def test_a_names_list_shows_both_sources_once_and_company_stories_reach_no_other_reader(monkeypatch):
    rawstore.write_rows("news_headlines", [{
        "headline_id": headlines.story_id("Apple beats"), "provider": "ibkr", "published_at": NOW - 120,
        "headline": "Apple beats", "source": "Dow Jones", "tickers": json.dumps(["AAPL"]), "url": None,
        "fetched_at": NOW, "run_id": "s", "run_at": NOW}])
    _finnhub(monkeypatch, company=[
        _story("Apple beats!", ticker="AAPL", url="https://news.example/beats"),
        _story("Invented supplier note on Apple", ticker="AAPL", at=NOW - 30),
        _story("Older than the window", ticker="AAPL", at=NOW - 30 * 86400),
        _story("Another name entirely", ticker="MSFT")])
    before = _heads()
    got = headlines.ticker_rows("aapl", now=NOW)["rows"]
    assert [(r["headline"], r["source"], r["url"]) for r in got] == [
        ("Invented supplier note on Apple", "Example Wire", "https://news.example/a"),
        ("Apple beats", "Dow Jones", "https://news.example/beats")]          # IBKR's row, Finnhub's link
    assert _heads() == before        # nothing written: the lanes, the poll, Welcome and the reading read this table


def test_a_recurring_title_sent_again_across_midnight_utc_stays_one_row():
    """#2154 (review of 18 Dec): the day's appearance at 23:58 UTC and its re-send at 00:03 are one story, not two."""
    late = datetime(2026, 11, 10, 23, 58, tzinfo=timezone.utc).timestamp()
    base = headlines.story_id("Asian Market Data")
    rawstore.write_rows("news_headlines", [{
        "headline_id": base, "provider": "ibkr", "published_at": late - 86400, "headline": "Asian Market Data",
        "source": "Dow Jones", "tickers": "[]", "url": None, "fetched_at": late - 86400, "run_id": "s",
        "run_at": late - 86400}])

    def seen(at):
        return [{"headline_id": base, "provider": "ibkr", "published_at": at, "headline": "Asian Market Data",
                 "source": "DJ-N", "tickers": [], "url": None, "fetched_at": at, "run_id": "r", "run_at": at}]
    rawstore.write_rows("news_headlines", headlines._merge_tickers(seen(late)))
    rawstore.write_rows("news_headlines", headlines._merge_tickers(seen(late + 300)))
    got = {r["headline_id"] for r in rawstore.query("SELECT headline_id FROM news_headlines", db="news")}
    assert got == {base, base + ":20261110"}
    # The other order: the 00:03 sighting stored first, the 23:58 one arriving later, joins it too.
    rawstore.write_rows("news_headlines", headlines._merge_tickers(seen(late + 86400 + 300)))
    rawstore.write_rows("news_headlines", headlines._merge_tickers(seen(late + 86400)))
    got = {r["headline_id"] for r in rawstore.query("SELECT headline_id FROM news_headlines", db="news")}
    assert got == {base, base + ":20261110", base + ":20261112"}     # the next day's appearance is its own row
