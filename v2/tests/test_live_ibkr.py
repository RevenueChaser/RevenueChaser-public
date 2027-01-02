"""#1763: the real source on a fake Gateway socket: framing, the send rate, the ids and the time window of a poll.
No Redis and no real socket; the clock moves only when a read waits."""
from __future__ import annotations

import struct

import pytest

from revenuechaser.core.providers import ibkr_tws
from revenuechaser.rcdata.tests.ibkr_fixture import frame
from revenuechaser.v2.live import ibkr


class Socket:
    """Answers the handshake, then gives the chunks a test queued; an empty queue waits its timeout out."""

    def __init__(self, opening: bytes = frame(9, 1, 1)):
        self.now = 1000.0
        self.opening = opening
        self.chunks: list[bytes] = []
        self.sent: list[tuple[float, list[str]]] = []
        self.timeout = 0.0
        self.closed = False
        self.hello = False

    def connect(self, address, timeout=None):
        self.address, self.closed, self.hello = address, False, False
        return self

    def settimeout(self, t):
        self.timeout = t

    def close(self):
        self.closed = True

    def sendall(self, data: bytes) -> None:
        if not self.hello:
            self.hello = True
            self.chunks.append(frame(176, "20261222 10:00:00 EST") + self.opening)
            return
        while data:
            n = struct.unpack(">I", data[:4])[0]
            self.sent.append((self.now, data[4:4 + n].decode().split("\0")[:-1]))
            data = data[4 + n:]

    def recv(self, n: int) -> bytes:
        if not self.chunks:
            self.now += self.timeout
            raise TimeoutError("timed out")
        return self.chunks.pop(0)

    def messages(self, kind: str) -> list[list[str]]:
        return [m for _, m in self.sent if m[0] == kind]


@pytest.fixture
def lane(monkeypatch):
    sock = Socket()
    monkeypatch.setattr(ibkr_tws, "CONNECT", sock.connect)
    src = ibkr.IbkrSource("127.0.0.1", 4001, clock=lambda: sock.now)
    src.connect()
    return src, sock


def ask(src, sock, sym="AAPL", how="subscribe") -> str:
    """The request id the Gateway saw."""
    getattr(src, how)(sym)
    src.poll()
    message = sock.sent[-1][1]
    return message[2] if how == "subscribe" else message[1]


def test_a_quote_line_is_asked_as_a_stream_and_its_ticks_become_quotes(lane):
    src, sock = lane
    rid = ask(src, sock, "BRK.B")
    assert sock.messages("71") == [["71", "2", str(ibkr.CLIENT_ID), ""]]
    asked = sock.messages("1")[0]
    assert asked[4:6] == ["BRK B", "STK"] and asked[-4:] == ["", "0", "0", ""]       # no generic ticks, not a snapshot
    sock.chunks.append(frame(1, 6, rid, 1, 9.9, 100, 0) + frame(1, 6, rid, 2, 10.1, 100, 0)
                       + frame(1, 6, rid, 4, 10.0, 100, 0) + frame(2, 6, rid, 8, 12345))
    assert src.poll() == [("quote", "BRK.B", {"bid": 9.9}), ("quote", "BRK.B", {"ask": 10.1}),
                          ("quote", "BRK.B", {"last": 10.0}), ("quote", "BRK.B", {"vol": 12345.0})]


def test_no_price_and_a_delayed_price_are_never_a_quote(lane):
    src, sock = lane
    rid = ask(src, sock)
    sock.chunks.append(frame(1, 6, rid, 1, -1, 0, 0) + frame(1, 6, rid, 2, 0, 0, 0) + frame(1, 6, rid, 4, "", 0, 0)
                       + frame(1, 6, rid, 68, 10.0, 1, 0) + frame(1, 6, rid, 9, 9.0, 0, 0) + frame(2, 6, rid, 0, 3))
    assert src.poll() == []


def test_a_message_cut_into_pieces_and_by_the_end_of_a_poll_is_read_whole(lane):
    src, sock = lane
    rid = ask(src, sock)
    whole = frame(1, 6, rid, 4, 10.25, 100, 0)
    sock.chunks += [whole[:2], whole[2:9]]
    assert src.poll() == []                       # the window ended inside the message
    sock.chunks.append(whole[9:])
    assert src.poll() == [("quote", "AAPL", {"last": 10.25})]


def test_a_poll_ends_by_the_clock_when_the_socket_is_never_quiet(lane):
    src, sock = lane
    rid = ask(src, sock)

    def busy(n):
        sock.now += 0.01
        return frame(1, 6, rid, 4, 10.0, 100, 0)
    sock.recv = busy
    start = sock.now
    assert src.poll() and sock.now - start <= ibkr.POLL_WINDOW_S + 0.02


def test_a_farm_reported_broken_during_connect_is_in_the_first_poll(monkeypatch):
    text = "Market data farm connection is broken:usfarm"
    sock = Socket(opening=frame(4, 2, -1, 2103, text, "") + frame(9, 1, 1))
    monkeypatch.setattr(ibkr_tws, "CONNECT", sock.connect)
    src = ibkr.IbkrSource("127.0.0.1", 4001, clock=lambda: sock.now)
    src.connect()
    assert src.poll() == [("error", None, 2103, text)]
    assert src.poll() == []


def test_90_lines_at_once_never_send_more_than_40_messages_in_a_second(lane):
    src, sock = lane
    for i in range(90):
        src.subscribe(f"S{i:03d}")
    for _ in range(20):
        src.poll()
    times = [t for t, m in sock.sent if m[0] == "1"]
    assert len(times) == 90
    assert max(sum(t <= u < t + 1 for u in times) for t in times) <= 40


def test_asking_again_cancels_the_old_request_and_its_late_answers_are_dropped(lane):
    src, sock = lane
    old = ask(src, sock)
    new = ask(src, sock)
    assert sock.messages("2") == [["2", "2", old]] and new != old
    sock.chunks.append(frame(1, 6, old, 4, 1.0, 1, 0) + frame(4, 2, old, 300, "Can't find EId with tickerId", "")
                       + frame(1, 6, new, 4, 2.0, 1, 0))
    assert src.poll() == [("quote", "AAPL", {"last": 2.0})]
    src.unsubscribe("AAPL")
    src.unsubscribe("AAPL")
    src.poll()
    assert sock.messages("2") == [["2", "2", old], ["2", "2", new]]


def test_errors_name_the_symbol_the_chart_or_the_whole_feed(lane):
    src, sock = lane
    rid, chart = ask(src, sock), ask(src, sock, how="subscribe_bars")
    sock.chunks.append(frame(4, 2, rid, 354, "not subscribed", "") + frame(4, 2, chart, 162, "no permissions", "")
                       + frame(4, 2, -1, 1100, "Connectivity lost", ""))
    assert src.poll() == [("error", "AAPL", 354, "not subscribed"), ("bar_error", "AAPL", 162, "no permissions"),
                          ("error", None, 1100, "Connectivity lost")]


def test_the_chart_is_history_and_then_the_forming_bar(lane):
    """Field orders from ib_async 2.1.0: a history row is open, high, low, close; an update open, close, high, low."""
    src, sock = lane
    rid = ask(src, sock, how="subscribe_bars")
    asked = sock.messages("20")[0]
    assert asked[-9:] == ["0", "", "1 min", "10 D", "1", "TRADES", "2", "1", ""]
    sock.chunks.append(frame(17, rid, "from", "to", 2, 1766413800, 1.0, 4.0, 0.5, 2.0, 100, 1.5, 7,
                             1766413860, 2.0, 3.0, 1.5, 2.5, 50, 2.2, 3)
                       + frame(90, rid, 5, 1766413860, 2.0, 2.75, 3.5, 1.25, 2.3, 80))
    assert src.poll() == [
        ("bars", "AAPL", [(1766413800, 1.0, 4.0, 0.5, 2.0, 100.0), (1766413860, 2.0, 3.0, 1.5, 2.5, 50.0)]),
        ("bars", "AAPL", [(1766413860, 2.0, 3.5, 1.25, 2.75, 80.0)])]
    src.unsubscribe_bars("AAPL")
    src.poll()
    assert sock.sent[-1][1] == ["25", "1", rid]


def test_one_odd_message_does_not_end_the_feed(lane):
    src, sock = lane
    rid = ask(src, sock)
    sock.chunks.append(frame(1, 6, rid) + frame(1, 6, rid, 4, 10.0, 1, 0))
    got = src.poll()
    assert got[0][:3] == ("error", None, 0) and got[1] == ("quote", "AAPL", {"last": 10.0})


def test_a_closed_socket_is_a_drop_and_the_next_session_starts_clean(lane):
    src, sock = lane
    ask(src, sock)
    src.subscribe("MSFT")
    sock.chunks.append(b"")
    got = src.poll()
    assert got[-1][0] == "dropped" and "closed the connection" in got[-1][1] and sock.closed
    sock.chunks.clear()
    sock.sent.clear()
    src.connect()
    src.poll()
    assert sock.messages("1") == []               # the ingest asks for its lines itself


def test_a_refused_session_says_ibkrs_reason_and_closes_the_socket(monkeypatch):
    sock = Socket(opening=frame(4, 2, -1, 326, "Unable to connect as the client id is already in use.", ""))
    sock.recv = lambda n: sock.chunks.pop(0) if sock.chunks else b""
    monkeypatch.setattr(ibkr_tws, "CONNECT", sock.connect)
    with pytest.raises(ibkr_tws.TWSError, match="326.*already in use"):
        ibkr.IbkrSource("127.0.0.1", 4001, clock=lambda: sock.now).connect()
    assert sock.closed


def test_an_indexs_late_price_is_asked_alone_and_is_never_a_quote(lane):
    src, sock = lane
    src.subscribe_late("SPX")
    src.subscribe("AAPL")
    src.poll()

    def kinds():
        return [m for _, m in sock.sent if m[0] in ("1", "59")]
    assert [m[0] for m in kinds()] == ["59", "1"]                           # AAPL waits: it would be asked as late
    assert kinds()[0][2] == "3" and kinds()[1][4:6] == ["SPX", "IND"]
    rid = kinds()[1][2]
    sock.chunks.append(frame(4, 2, rid, 10167, "Displaying delayed market data", ""))
    assert src.poll() == [("late_error", "SPX", 10167, "Displaying delayed market data")]
    assert len(kinds()) == 2                                                # the notice comes before the price
    sock.chunks.append(frame(1, 6, rid, 67, -1, 0, 0) + frame(1, 6, rid, 68, 7240.55, 0, 0) + frame(1, 6, rid, 75, 7200.0, 0, 0))
    assert src.poll() == [("late", "SPX", {"last": 7240.55}), ("late", "SPX", {"close": 7200.0})]
    assert [m[0] for m in kinds()] == ["59", "1", "59", "1"] and kinds()[2][2] == "1" and kinds()[3][4] == "AAPL"
    src.unsubscribe_late("SPX")
    src.poll()
    assert sock.sent[-1][1] == ["2", "2", rid]


@pytest.mark.parametrize("refused", [True, False])
def test_a_late_price_refused_or_never_answered_holds_nothing_back_for_long(lane, refused):
    src, sock = lane
    src.subscribe_late("VIX")
    src.subscribe("AAPL")
    src.poll()
    start, rid = sock.sent[-1][0], sock.sent[-1][1][2]
    if refused:
        sock.chunks.append(frame(4, 2, rid, 354, "not subscribed", ""))
    while len(sock.messages("1")) < 2:
        src.poll()
        assert sock.now - start <= ibkr.LATE_ANSWER_S + 2 * ibkr.POLL_WINDOW_S
    assert [m[2] for m in sock.messages("59")] == ["3", "1"] and sock.messages("1")[1][4] == "AAPL"
    assert not refused or sock.sent[-1][0] - start <= 2 * ibkr.POLL_WINDOW_S


def test_an_option_line_gives_its_quote_and_its_trades(lane):
    src, sock = lane
    contract = ibkr_tws.OptionContract(777, "AAPL", "20270115", 250.0, "C", "AAPL")
    src.subscribe_option(contract)
    src.poll()
    asked = sock.messages("1")[0]
    rid = asked[2]
    assert asked[3:6] == ["777", "AAPL", "OPT"] and asked[-4:] == ["233", "0", "0", ""]
    sock.chunks.append(frame(1, 6, rid, 1, 2.0, 10, 0)
                       + frame(46, 6, rid, 48, "2.1;5;1800000000123;1200;2.05;false")
                       + frame(46, 6, rid, 48, ";0;1800000000200;1201;2.05;true")
                       + frame(1, 6, rid, 1, -1, 0, 0) + frame(46, 6, rid, 48, "2.1;1;;;;true")
                       + frame(46, 6, rid, 45, "1800000000") + frame(4, 2, rid, 354, "not subscribed", ""))
    assert src.poll() == [("option", 777, {"bid": 2.0}),
                          ("option", 777, {"trade": (2.1, 5.0, 1800000000123, 1200.0, 2.05)}),
                          ("option", 777, {"trade": (None, 0.0, 1800000000200, 1201.0, 2.05)}),
                          ("option", 777, {"bid": None}), ("option_error", 777, 354, "not subscribed")]
    src.unsubscribe_option(777)
    src.poll()
    assert sock.sent[-1][1] == ["2", "2", rid]


def test_a_refusal_right_behind_a_full_burst_ends_the_wait(lane):
    """From a stock's flow to an index: its cancels and the late request use the whole burst, and IBKR answers at once."""
    src, sock = lane
    for i in range(ibkr.BURST - 2):
        src.subscribe(f"S{i}")
    src.subscribe_late("VIX")
    src.subscribe("AAPL")
    sock.chunks.append(frame(4, 2, src.ids[("late", "VIX")], 354, "not subscribed", ""))
    start = sock.now
    while not any("AAPL" in m for m in sock.messages("1")):
        src.poll()
        assert sock.now - start < 1


@pytest.mark.parametrize("sent", [False, True])
def test_a_late_price_nobody_waits_for_any_more_holds_nothing_back(lane, sent):
    src, sock = lane
    if sent:
        src.subscribe_late("SPX")
        src.poll()
    else:                                                                  # the panel closes while the request waits its turn
        for i in range(ibkr.BURST):
            src.subscribe(f"S{i}")
        src.subscribe_late("SPX")
    src.unsubscribe_late("SPX")
    src.subscribe("AAPL")
    start = sock.now
    while not any("AAPL" in m for m in sock.messages("1")):
        src.poll()
        assert sock.now - start < 1
    assert [m[2] for m in sock.messages("59")] == (["3", "1"] if sent else [])      # live again before AAPL, or never left
    assert len(sock.messages("2")) == (1 if sent else 0)
