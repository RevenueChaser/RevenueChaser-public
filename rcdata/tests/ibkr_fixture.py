"""A fake IBKR Gateway socket for the options tests: it answers the TWS API handshake, ``startApi`` and
``reqHistoricalData`` the way the gateway does (framing read off ib_async 2.1.0), and keeps every message the client
sent, so a test can assert what was asked. No real socket is ever opened (the root conftest refuses them anyway).
"""
from __future__ import annotations

import struct
from datetime import date, timedelta

from revenuechaser.core import calendar

SERVER_VERSION = 176
# The account list the gateway sends after startApi: a placeholder, never a real id. The client must drop it unread.
ACCOUNT_PLACEHOLDER = "ACCT-PLACEHOLDER-0"


def frame(*fields) -> bytes:
    body = "".join(f"{f}\0" for f in fields).encode()
    return struct.pack(">I", len(body)) + body


def year_of_bars(last: date, n: int = 252) -> list[tuple[date, float]]:
    days, d = [], last
    while len(days) < n:
        if calendar.is_trading_day(d):
            days.append(d)
        d -= timedelta(days=1)
    return [(d, 0.2 + i / 10_000) for i, d in enumerate(reversed(days))]


class FakeGateway:
    """Its ``connect`` replaces the client's socket seam, ``core.providers.ibkr_tws.CONNECT``."""

    def __init__(self, last_bar: date):
        self.last_bar = last_bar
        self.sent: list[list[str]] = []          # every framed message the client sent, as fields
        self.handshake: bytes | None = None
        self.connects = 0
        self.errors: dict[str, tuple[int, str]] = {}    # symbol -> (code, message) answered instead of bars
        self.extra_bars: dict[str, list[tuple[date, float]]] = {}
        self.down = False
        # Option market data (#746 step 6): conId -> {"volume", "oi", "close"} answered to reqMktData; an unknown
        # conId gets error 200. Once one is asked, an empty socket reads as a timeout (the client's wait ends).
        self.option_ticks: dict[int, dict] = {}
        # Stock market data (#1640 part 2): symbol -> {"bid", "ask", "last", "close"}; an unknown one gets error 200.
        self.stock_ticks: dict[str, dict] = {}
        # conId -> (code, message): a refusal answered instead of ticks (10197 while the live user is logged in).
        self.option_refusals: dict[int, tuple[int, str]] = {}
        # The SPX chain (A5/M35): reqSecDefOptParams rows, the listed contracts of (class, expiry) as
        # (conId, strike, right), the index's contract id, the symbols only delayed data answers (354 live), the
        # market data type asked (59), and a notice code sent before each option's ticks (10090).
        self.sec_def: list[dict] = []
        self.chain: dict[tuple[str, str], list[tuple[int, float, str]]] = {}
        self.index_con_ids: dict[str, int] = {"SPX": 416904}
        self.delayed_only: set[str] = set()
        self.market_data_type = 1
        self.option_notice: int | None = None
        self.streaming = False
        self._out = b""
        self._in = b""

    # ── the socket the client gets ──
    def connect(self, address, timeout=None):
        if self.down:
            raise ConnectionRefusedError(111, "Connection refused")
        self.connects += 1
        self._out, self._in, self.handshake, self.streaming = b"", b"", None, False
        return self

    def settimeout(self, t):
        pass

    def close(self):
        pass

    def sendall(self, data: bytes) -> None:
        self._in += data
        if self.handshake is None:
            if not self._in.startswith(b"API\0") or len(self._in) < 8:
                return
            n = struct.unpack(">I", self._in[4:8])[0]
            self.handshake, self._in = self._in[:8 + n], self._in[8 + n:]
            self._out += frame(SERVER_VERSION, "20261026 17:00:00 EST")
        while len(self._in) >= 4:
            n = struct.unpack(">I", self._in[:4])[0]
            if len(self._in) < 4 + n:
                return
            fields = self._in[4:4 + n].decode().split("\0")[:-1]
            self._in = self._in[4 + n:]
            self.sent.append(fields)
            self._answer(fields)

    def recv(self, n: int) -> bytes:
        if not self._out and self.streaming:
            raise TimeoutError("timed out")
        out, self._out = self._out[:n], self._out[n:]
        return out

    # ── the gateway's side ──
    def _answer(self, fields: list[str]) -> None:
        msg = fields[0]
        if msg == "71":                            # startApi
            self._out += frame(15, 1, ACCOUNT_PLACEHOLDER) + frame(9, 1, 1)
            self._out += frame(4, 2, -1, 2104, "Market data farm connection is OK:usfarm", "")
        elif msg == "59":                          # reqMarketDataType: [59, 1, type]
            self.market_data_type = int(fields[2])
        elif msg == "78":                          # reqSecDefOptParams: [78, req id, symbol, "", secType, conId]
            req_id = fields[1]
            for p in self.sec_def:
                self._out += frame(75, req_id, p["exchange"], fields[5], p["trading_class"], p.get("multiplier", 100),
                                   len(p["expirations"]), *p["expirations"], len(p["strikes"]), *p["strikes"])
            self._out += frame(76, req_id)
        elif msg == "9":                           # reqContractDetails: [9, 8, req id, conId, symbol, secType, expiry, ..]
            req_id, symbol, sec_type, expiry, tclass = fields[2], fields[4], fields[5], fields[6], fields[14]
            if sec_type == "IND":
                found = [(self.index_con_ids[symbol], 0.0, "", "")] if symbol in self.index_con_ids else []
            else:
                found = [(c, k, r, expiry) for c, k, r in self.chain.get((tclass, expiry), [])]
            if not found:
                self._out += frame(4, 2, req_id, 200, "No security definition has been found", "")
                return
            for con_id, strike, right, exp in found:
                self._out += frame(10, req_id, symbol, sec_type, exp, strike, right, "SMART", "USD", "", "", tclass,
                                   con_id, 0.05, 100, "", "", 1, "", "", "", "", "", "", "", "", "", "", "", 0)
            self._out += frame(52, 1, req_id)
        elif msg == "1" and fields[5] == "OPT":     # reqMktData on an option: [1, 11, req id, conId, symbol, OPT, ...]
            self.streaming = True
            req_id, con_id, right = fields[2], int(fields[3]), fields[8]
            if self.option_notice is not None:
                self._out += frame(4, 2, req_id, self.option_notice, "Part of requested market data is not subscribed",
                                   "")
            if con_id in self.option_refusals:
                code, text = self.option_refusals[con_id]
                self._out += frame(4, 2, req_id, code, text, "")
                return
            t = self.option_ticks.get(con_id)
            if t is None:
                self._out += frame(4, 2, req_id, 200, "No security definition has been found", "")
                return
            if t.get("volume") is not None:
                self._out += frame(2, 6, req_id, 8, t["volume"])
            if t.get("oi") is not None:
                self._out += frame(2, 6, req_id, 27 if right == "C" else 28, t["oi"])
            if t.get("close") is not None:
                self._out += frame(1, 6, req_id, 9, t["close"], 0, 0)
            for key, tick in (("bid", 1), ("ask", 2), ("last", 4)):
                if t.get(key) is not None:
                    self._out += frame(1, 6, req_id, tick, t[key], 1, 0)
            if t.get("gamma") is not None:             # the model's computation: [21, req id, 13, attrib, iv, delta,
                self._out += frame(21, req_id, 13, 1, t.get("iv", -1), t.get("delta", -2), t.get("price", -1), 0,
                                   t["gamma"], t.get("vega", -2), t.get("theta", -2), -1)  # price, div, gamma, ...]
        elif msg == "1" and fields[5] in ("STK", "IND"):   # reqMktData on a stock: [1, 11, req id, 0, symbol, STK, ...]
            self.streaming = True
            req_id, symbol = fields[2], fields[4]
            t = self.stock_ticks.get(symbol)
            if t is None:
                self._out += frame(4, 2, req_id, 200, "No security definition has been found", "")
                return
            if symbol in self.delayed_only:
                if self.market_data_type != 3:
                    self._out += frame(4, 2, req_id, 354, "Requested market data is not subscribed", "")
                    return
                self._out += frame(4, 2, req_id, 10167, "Displaying delayed market data", "")
                for key, tick in (("bid", 66), ("ask", 67), ("last", 68), ("close", 75)):
                    if t.get(key) is not None:
                        self._out += frame(1, 6, req_id, tick, t[key], 1, 0)
                return
            for key, tick in (("bid", 1), ("ask", 2), ("last", 4), ("close", 9)):
                if t.get(key) is not None:
                    self._out += frame(1, 6, req_id, tick, t[key], 1, 0)
        elif msg == "20":                          # reqHistoricalData
            req_id, symbol = fields[1], fields[3]
            if symbol in self.errors:
                code, text = self.errors[symbol]
                self._out += frame(4, 2, req_id, code, text, "")
                return
            bars = year_of_bars(self.last_bar) + self.extra_bars.get(symbol, [])
            out = [17, req_id, "20251027  00:00:00", "20261026  00:00:00", len(bars)]
            for d, v in bars:
                out += [d.strftime("%Y%m%d"), v, v + 0.01, v - 0.01, v, -1, v, 1]
            self._out += frame(*out)

    def message_ids(self) -> list[str]:
        return [f[0] for f in self.sent]

    def history_requests(self) -> list[list[str]]:
        return [f for f in self.sent if f[0] == "20"]
