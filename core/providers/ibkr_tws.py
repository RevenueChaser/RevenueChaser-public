"""A minimal TWS API client for the IBKR Gateway: historical bars, contract ids and news headlines, nothing else.

**Market data only.** The IBKR rule of this project: the gateway is used for market data, contract data and
history, never for an account, a position or an order. ``ib_async``'s ``IB.connect`` asks for the positions on every
connect (``IB.connectAsync`` sends ``reqPositionsAsync``, ``ib_async/ib.py`` 2.1.0), so it is not used: this module
speaks the socket protocol itself, as ``core/ibkr_login.py`` does for its probe, and has no code for any request but
the two below. Its framing was read off ``ib_async`` 2.1.0:

- the version handshake of ``core/ibkr_login.py`` (``b"API\\0"``, a 4-byte big-endian length, ``v157..178``), answered
  by one message ``[server version, connection time]``;
- ``startApi`` (``[71, 2, client id, ""]``, ``client.py`` ``startApi``); the gateway answers with the next valid id
  (9), the account list (15) and farm notices (4). Only the next valid id is read; **the account list is dropped
  unread**, never kept and never logged;
- ``reqContractDetails`` (``[9, 8, req id, <contract>, includeExpired, secIdType, secId(, issuerId from server
  176)]``, ``client.py`` ``reqContractDetails``), answered by ``CONTRACT_DATA`` (10; from server 164 ``[10, req id,
  symbol, secType, lastTimes, strike, right, exchange, currency, localSymbol, marketName, tradingClass, conId, ...]``,
  one field more before 164, ``decoder.py`` ``contractDetails``) and ``CONTRACT_DATA_END`` (52). Only the conId is
  read: the News board needs it to ask for a name's headlines;
- ``reqHistoricalNews`` (``[86, req id, conId, providerCodes, start, end, totalResults, options]``), answered by
  ``HISTORICAL_NEWS`` (86: ``[86, req id, time, providerCode, articleId, headline]``) rows and
  ``HISTORICAL_NEWS_END`` (87). Headlines only: the article body (``reqNewsArticle``) is never asked for. The News
  board's source since avo's choice, 9 Nov 2026 20:54 Amsterdam ("Ibkr kullanalim");
- ``reqMktData`` on a broad-tape news contract (``[1, 11, req id, <contract>, deltaNeutral, "mdoff,292", snapshot,
  regulatorySnapshot, options]``, ``client.py`` ``reqMktData``; contract ``secType=NEWS``, symbol ``<code>:<code>_ALL``,
  exchange ``<code>``), answered by ``TICK_NEWS`` (84: ``[84, req id, time ms, providerCode, articleId, headline,
  extraData]``, ``decoder.py`` ``tickNews``). Headlines only, as above; the News board's market lane (#673);
- ``reqMktData`` on an option (``[1, 11, req id, <option contract>, deltaNeutral, "101", snapshot, regulatorySnapshot,
  options]``), answered by ``TICK_SIZE`` (2: ``[2, version, req id, tick type, size]``, ``decoder.py`` ``tickSize``)
  and ``TICK_PRICE`` (1: ``[1, version, req id, tick type, price, size, attrMask]``, ``decoder.py``
  ``priceSizeTick``). Read: the day's volume (tick 8), the close (9) and the option open interest of generic tick 101
  (27 for a call, 28 for a put). The far-dated open-interest snapshot of #746 (``rcdata/build/options/
  ibkr_far_contracts.py``); cancelled with ``cancelMktData`` after the wait;
- the SPX chain of ``rcdata/build/options/ibkr_spx_chain.py`` (A5/M35, avo 9 Dec 2026): ``reqMarketDataType``
  (``[59, 1, type]``, ``client.py`` ``reqMarketDataType``; 3 asks for delayed data where no live subscription is held,
  answered by the delayed ticks 66 bid, 67 ask, 68 last and 75 close), ``reqSecDefOptParams`` (``[78, req id,
  underlying symbol, futFopExchange, underlying secType, underlying conId]``), answered by ``SECURITY_DEFINITION_OPTION_
  PARAMETER`` (75: ``[75, req id, exchange, underlying conId, tradingClass, multiplier, n, n expirations, m, m
  strikes]``, ``decoder.py`` ``securityDefinitionOptionParameter``) and its end (76: ``[76, req id]``); every option
  contract of one expiry and trading class by ``reqContractDetails`` (the layout above, read in full: symbol,
  expiry, strike, right, tradingClass, conId, multiplier); and an option's quote with generic ticks
  ``100,101,106`` and the model greeks of ``TICK_OPTION_COMPUTATION`` (21: ``[21, req id, tick type, tickAttrib,
  impliedVol, delta, optPrice, pvDividend, gamma, vega, theta, undPrice]``, ``decoder.py``
  ``tickOptionComputation``; tick type 13 is the model's; -1 is no value for a price or the IV, -2 for a greek);
- ``reqHistoricalData`` (``[20, req id, <contract>, includeExpired, endDateTime, barSize, duration, useRTH,
  whatToShow, formatDate, keepUpToDate, chartOptions]``, ``client.py`` ``reqHistoricalData``), answered by
  ``HISTORICAL_DATA`` (17: ``[17, req id, start, end, n, then per bar date, open, high, low, close, volume, average,
  bar count]``, ``decoder.py`` ``historicalData``) or an error (4: ``[4, version, req id, code, text, ...]``).

Every message is NUL-terminated fields behind a 4-byte big-endian length. Pacing (IBKR allows 60 historical requests
in 10 minutes) is the caller's (``rcdata/build/options/ibkr_iv.py``).

**Spend** (ops logging plan step 5): every request id sent is one call on the day's ledger under ``ibkr``, the
builder's name (``providers/spend.py``): ``history``, ``con_id`` and ``news`` one each, ``subscribe_news`` one, and
``option_quotes`` one per contract. A cancel sends no new request id and is not one. Only requests are counted, not
the market-data lines a subscription holds (that is step 6, measured first), and no failure is booked: a refusal's
code says nothing yet about whose trouble it is. The builder's IBKR jobs count with ``ctx.count`` and run this client
inside ``spend.owned_by_caller``.
"""
from __future__ import annotations

import os
import socket
import struct
import time
from dataclasses import dataclass
from datetime import date, datetime, time as clock_time
from pathlib import Path

from .. import calendar, config, ibkr_login
from . import spend

# The socket seam: the tests replace it with a fake gateway, so the suite opens no socket.
CONNECT = socket.create_connection
# This client's id on the gateway. A second API client with the same id is refused (326), so it is a fixed id no
# other RevenueChaser code uses.
PROVIDER = "ibkr"
CLIENT_ID = 73
CONNECT_TIMEOUT_S = 5.0
# A year of daily bars comes back in a second or two; a minute leaves room for a busy historical farm.
READ_TIMEOUT_S = 60.0
# Interactive Brokers' published daily reset for North America, New York time, Sunday to Friday (interactivebrokers.ie,
# system status page): its servers may not answer then (#3470).
RESET = clock_time(0, 15), clock_time(1, 45)
MAX_FRAME = 16 * 1024 * 1024
START_API, REQ_HISTORICAL_DATA, REQ_CONTRACT_DETAILS, REQ_HISTORICAL_NEWS, REQ_MKT_DATA = 71, 20, 9, 86, 1
CANCEL_MKT_DATA = 2
REQ_MARKET_DATA_TYPE, REQ_SEC_DEF_OPT_PARAMS = 59, 78
SEC_DEF_OPT_PARAM, SEC_DEF_OPT_PARAM_END = "75", "76"
TICK_OPTION_COMPUTATION = "21"
# The model's option computation (tick type 13 of TICK_OPTION_COMPUTATION); 10-12 are the bid's, ask's, last's.
TICK_MODEL_OPTION = 13
# The delayed ticks of market data type 3 (a quote with no live subscription, 15 minutes late): bid, ask, last, close.
DELAYED_TICKS = {66: "bid", 67: "ask", 68: "last", 75: "close"}
LIVE, DELAYED = 1, 3
NEXT_VALID_ID, ERR_MSG, HISTORICAL_DATA = "9", "4", "17"
CONTRACT_DATA, CONTRACT_DATA_END, HISTORICAL_NEWS, HISTORICAL_NEWS_END = "10", "52", "86", "87"
TICK_NEWS = "84"
TICK_PRICE, TICK_SIZE = "1", "2"
# TWS tick types read off an option's market data: the day's volume, the close, and generic tick 101's open interest.
TICK_VOLUME, TICK_CLOSE, TICK_CALL_OI, TICK_PUT_OI = 8, 9, 27, 28
# The quote's bid, ask and last trade price (#1640 part 2: the ATM straddle's mids and the stock's spot).
TICK_BID, TICK_ASK, TICK_LAST = 1, 2, 4
# Error codes the gateway sends as notices (farm connection status and the like), never a request's failure.
NOTICE_CODES = range(2100, 2200)
CONTRACTS_ENV = "RC_IBKR_CONTRACTS"
# "Connectivity restored, data lost": the gateway forgot every market data subscription; the caller resubscribes.
DATA_LOST = 1101
# The historical data farm's notices: 2105 "HMDS data farm connection is broken", 2106 "... is OK". While it is broken
# a historical news request gets no answer at all, not even an error (measured on homesrv, 18 Nov 2026: 3 of 3 news
# requests silent for 20 s while the contract lookup answered in 0.2 s and the notice said "broken: ushmds").
HMDS_BROKEN, HMDS_OK = 2105, 2106


class TWSError(RuntimeError):
    """The gateway is not there, closed the connection, or did not answer in time."""


class NoAnswer(TWSError):
    """Nothing came within the read timeout. The session still stands: the next request may be answered, and a late
    answer to this one is skipped by its request id."""


class HistoryError(TWSError):
    """The gateway refused one history request: ``code`` and ``text`` are its error message."""

    def __init__(self, code: int, text: str):
        super().__init__(f"IBKR error {code}: {text}")
        self.code, self.text = code, text


@dataclass(frozen=True)
class Contract:
    symbol: str
    sec_type: str
    exchange: str
    currency: str = "USD"

    def fields(self) -> list:
        """The contract as ``reqHistoricalData`` sends it: conId, symbol, secType, lastTradeDateOrContractMonth,
        strike, right, multiplier, exchange, primaryExchange, currency, localSymbol, tradingClass."""
        return [0, self.symbol, self.sec_type, "", 0.0, "", "", self.exchange, "", self.currency, "", ""]


@dataclass(frozen=True)
class OptionContract:
    """One listed option by its gateway contract id (cached from the contract list, so no lookup is made)."""
    con_id: int
    symbol: str
    expiry: str                 # YYYYMMDD
    strike: float
    right: str                  # "C" or "P"
    trading_class: str = ""
    multiplier: str = "100"

    def fields(self) -> list:
        return [self.con_id, self.symbol, "OPT", self.expiry, self.strike, self.right, self.multiplier, "SMART", "",
                "USD", "", self.trading_class]


def in_daily_reset() -> bool:
    """Whether Interactive Brokers resets its servers now (:data:`RESET`)."""
    now = calendar.now_ny()
    return now.weekday() != 5 and RESET[0] <= now.time() < RESET[1]


def contracts_file() -> Path:
    """The IBKR contract list: ``RC_IBKR_CONTRACTS``, else ``options_contracts/contracts_all.csv`` beside the market
    raw root (on homesrv ``/mnt/data/apps/revenuechaser/data/``)."""
    env = (os.getenv(CONTRACTS_ENV) or "").strip()
    return Path(env) if env else Path(config.MARKET_RAW_DIR).parent / "options_contracts" / "contracts_all.csv"


# Index names the gateway knows as an index on its own exchange; everything else is a stock or ETF routed SMART.
INDEXES = {"SPX": "CBOE", "NDX": "NASDAQ", "RUT": "RUSSELL", "VIX": "CBOE"}


def news_contract(code: str) -> Contract:
    """The broad-tape contract of a news provider (``BRFG`` -> ``BRFG:BRFG_ALL`` on exchange ``BRFG``)."""
    code = code.strip().upper()
    return Contract(f"{code}:{code}_ALL", "NEWS", code, "")


def contract_for(ticker: str) -> Contract:
    """The contract of a ticker: an index on its exchange, else a US stock through SMART (``BRK.B`` is ``BRK B``)."""
    t = ticker.strip().upper()
    if t in INDEXES:
        return Contract(t, "IND", INDEXES[t])
    return Contract(t.replace(".", " "), "STK", "SMART")


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value)


def _spent(requests: int) -> None:
    """Book ``requests`` request ids on the day's ledger, before they are sent: a request cut off was still made."""
    spend.count(PROVIDER, calls=requests)


def encode(*fields) -> bytes:
    body = "".join(f"{_text(f)}\0" for f in fields).encode()
    return struct.pack(">I", len(body)) + body


class TWSClient:
    """One connection to the gateway. ``with TWSClient(host, port) as c: c.history(req_id, contract)``."""

    def __init__(self, host: str, port: int, *, client_id: int = CLIENT_ID, timeout: float = READ_TIMEOUT_S):
        self.host, self.port, self.client_id, self.timeout = host, port, client_id, timeout
        self.server_version: int | None = None
        self.hmds_broken: str | None = None     # the text of the last 2105 notice, cleared by a 2106
        self.opening: list[list[str]] = []      # the errors and farm notices that came before the session was open
        self._sock = None
        self._buf = b""

    def __enter__(self) -> "TWSClient":
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def open(self) -> None:
        refused = ""
        self._buf, self.hmds_broken = b"", None                # opened again: nothing of the old session counts
        try:
            self._sock = CONNECT((self.host, self.port), timeout=CONNECT_TIMEOUT_S)
            self._sock.settimeout(self.timeout)
            self._sock.sendall(ibkr_login._handshake())
            reply = self._read()
            self.server_version = int(reply[0])
            self._sock.sendall(encode(START_API, 2, self.client_id, ""))
            while (got := self._read())[0] != NEXT_VALID_ID:   # the account list goes by unread
                if got[0] != ERR_MSG or len(got) < 5:
                    continue
                self.opening.append(got)
                if int(got[3]) not in NOTICE_CODES:
                    refused = f"IBKR error {got[3]}: {got[4]}; "    # 326 (client id in use) comes before the close
        except (OSError, ValueError, IndexError, TWSError) as e:
            self.close()
            where = f"{self.host}:{self.port}"
            raise TWSError(f"no API session with the gateway at {where}: {refused}{type(e).__name__}: {e}") from e

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _read(self) -> list[str]:
        """The next message's fields. Raises ``TWSError`` on a closed connection or a timeout."""
        while True:
            if len(self._buf) >= 4:
                n = struct.unpack(">I", self._buf[:4])[0]
                if n > MAX_FRAME:
                    raise TWSError(f"a {n}-byte message is not a TWS frame")
                if len(self._buf) >= 4 + n:
                    msg, self._buf = self._buf[4:4 + n], self._buf[4 + n:]
                    fields = msg.decode(errors="replace").split("\0")[:-1]
                    if fields[:1] == [ERR_MSG] and len(fields) >= 5 and fields[3] in (str(HMDS_BROKEN), str(HMDS_OK)):
                        self.hmds_broken = fields[4] if fields[3] == str(HMDS_BROKEN) else None
                    return fields
            try:
                data = self._sock.recv(65536)
            except OSError as e:
                kind = NoAnswer if isinstance(e, TimeoutError) else TWSError
                raise kind(f"the gateway did not answer: {type(e).__name__}: {e}") from e
            if not data:
                raise TWSError("the gateway closed the connection")
            self._buf += data

    def history(self, req_id: int, contract: Contract, *, duration: str = "1 Y", bar_size: str = "1 day",
                what: str = "OPTION_IMPLIED_VOLATILITY", use_rth: bool = True) -> list[dict]:
        """The daily bars of ``contract`` up to now: ``[{date, open, high, low, close}]``, oldest first."""
        _spent(1)
        self._send(encode(REQ_HISTORICAL_DATA, req_id, *contract.fields(), False, "", bar_size, duration,
                                  use_rth, what, 1, False, ""))
        while True:
            fields = self._read()
            if fields[0] == ERR_MSG and len(fields) >= 5 and fields[2] == str(req_id):
                code = int(fields[3])
                if code not in NOTICE_CODES:
                    raise HistoryError(code, fields[4])
            elif fields[0] == HISTORICAL_DATA and fields[1] == str(req_id):
                return _bars(fields)


    def _request_error(self, fields: list[str], req_id: int) -> None:
        """Raise ``HistoryError`` when ``fields`` is this request's error (a notice code is not one)."""
        if fields[0] == ERR_MSG and len(fields) >= 5 and fields[2] == str(req_id):
            code = int(fields[3])
            if code not in NOTICE_CODES:
                raise HistoryError(code, fields[4])

    def con_id(self, req_id: int, contract: Contract) -> int:
        """The gateway's contract id of ``contract`` (the first match). ``HistoryError`` 200 for an unknown name."""
        fields = [REQ_CONTRACT_DETAILS, 8, req_id, *contract.fields(), False, "", ""]
        if (self.server_version or 0) >= 176:
            fields.append("")                                   # issuerId
        _spent(1)
        self._send(encode(*fields))
        found = None
        at = 12 if (self.server_version or 0) >= 164 else 13
        while True:
            got = self._read()
            self._request_error(got, req_id)
            if got[0] == CONTRACT_DATA and req_id == int(got[at - 11]) and found is None:
                found = int(got[at])
            elif got[0] == CONTRACT_DATA_END and got[2] == str(req_id):
                if found is None:
                    raise HistoryError(200, "no contract details came back")
                return found

    def market_data_type(self, kind: int) -> None:
        """Ask for live (1) or, where no live subscription is held, delayed (3) market data from now on."""
        self._send(encode(REQ_MARKET_DATA_TYPE, 1, kind))

    def option_params(self, req_id: int, symbol: str, sec_type: str, con_id: int) -> list[dict]:
        """``reqSecDefOptParams`` of an underlying: one ``{exchange, trading_class, multiplier, expirations,
        strikes}`` per exchange and trading class the gateway answers (expirations ``YYYYMMDD``, sorted)."""
        _spent(1)
        self._send(encode(REQ_SEC_DEF_OPT_PARAMS, req_id, symbol, "", sec_type, con_id))
        out = []
        while True:
            got = self._read()
            self._request_error(got, req_id)
            if got[0] == SEC_DEF_OPT_PARAM and got[1] == str(req_id):
                n = int(got[6])
                rest = got[7:]
                expirations, m = rest[:n], int(rest[n])
                out.append({"exchange": got[2], "trading_class": got[4], "multiplier": got[5],
                            "expirations": sorted(expirations),
                            "strikes": sorted(float(x) for x in rest[n + 1:n + 1 + m])})
            elif got[0] == SEC_DEF_OPT_PARAM_END and got[1] == str(req_id):
                return out

    def option_contracts(self, req_id: int, symbol: str, expiry: str, trading_class: str,
                         exchange: str = "SMART") -> list[OptionContract]:
        """Every listed option of ``symbol`` on ``expiry`` (``YYYYMMDD``) in ``trading_class``, by
        ``reqContractDetails``: an empty strike and right ask for all of them. ``HistoryError`` on a refusal."""
        contract = [0, symbol, "OPT", expiry, 0.0, "", "", exchange, "", "USD", "", trading_class]
        fields = [REQ_CONTRACT_DETAILS, 8, req_id, *contract, False, "", ""]
        if (self.server_version or 0) >= 176:
            fields.append("")                                   # issuerId
        _spent(1)
        self._send(encode(*fields))
        shift = 0 if (self.server_version or 0) >= 164 else 1   # a version field before 164
        out = []
        while True:
            got = self._read()
            if got[0] == ERR_MSG and len(got) >= 5 and got[2] == str(req_id) and int(got[3] or 0) == 200:
                return out                                      # no contract on that expiry and class
            self._request_error(got, req_id)
            if got[0] == CONTRACT_DATA and got[1 + shift] == str(req_id):
                f = got[shift:]
                mult = f[14] if shift == 0 else f[15]
                out.append(OptionContract(int(f[12]), f[2], f[4][:8], float(f[5]), f[6], f[11], mult or "100"))
            elif got[0] == CONTRACT_DATA_END and got[2] == str(req_id):
                return out

    def news(self, req_id: int, con_id: int, providers: str, start: str, end: str, total: int) -> list[dict]:
        """Headlines of one contract, newest first: ``[{time, provider, article_id, headline}]``.

        ``start`` and ``end`` are ``yyyy-MM-dd HH:mm:ss.0`` (UTC), or empty; ``providers`` joined with ``+``. The
        gateway reads ``start`` as the newest time to return (measured 11 Nov on NVDA: ``start`` = a day ago gave
        nothing newer than a day ago), so pass ``""`` for the newest ``total`` and cut older ones yourself."""
        _spent(1)
        self._send(encode(REQ_HISTORICAL_NEWS, req_id, con_id, providers, start, end, total, ""))
        out = []
        while True:
            try:
                got = self._read()
            except NoAnswer as e:
                if self.hmds_broken:
                    raise NoAnswer(f"IBKR's historical data farm is down ({self.hmds_broken}), so no headlines "
                                   "came back") from e
                raise
            self._request_error(got, req_id)
            if got[0] == HISTORICAL_NEWS and got[1] == str(req_id):
                out.append({"time": got[2], "provider": got[3], "article_id": got[4], "headline": got[5]})
            elif got[0] == HISTORICAL_NEWS_END and got[1] == str(req_id):
                return out

    def subscribe_news(self, req_id: int, contract: Contract) -> None:
        """Start the headlines of a broad-tape ``contract`` (``news_contract``); they arrive through ``next_news``."""
        _spent(1)
        self._send(encode(REQ_MKT_DATA, 11, req_id, *contract.fields(), False, "mdoff,292", False, False, ""))

    def cancel_news(self, req_id: int) -> None:
        """Stop a ``subscribe_news`` subscription (``cancelMktData``, ``[2, 2, req id]``)."""
        self._send(encode(CANCEL_MKT_DATA, 2, req_id))

    def option_quotes(self, first_req_id: int, contracts: list[OptionContract], wait_s: float, *,
                      bid_ask: bool = False, generic: str = "101", greeks: bool = False) -> dict[int, dict]:
        """``{con_id: {volume, oi, close, error}}`` of ``contracts``: all subscribed at once, read for ``wait_s``
        seconds, then cancelled. A value the gateway did not send stays None; ``error`` is a refusal's code.
        ``bid_ask`` adds the quote's ``bid`` and ``ask`` (#1640 part 2); ``generic`` is the generic tick list asked
        for; ``greeks`` adds the ``last`` trade and the model's ``iv``, ``delta``, ``gamma``, ``vega``, ``theta``,
        ``model_price`` and ``und_price`` (the SPX chain)."""
        ids = {first_req_id + i: c for i, c in enumerate(contracts)}
        out = {c.con_id: {"volume": None, "oi": None, "close": None, "error": None,
                          **({"bid": None, "ask": None} if bid_ask else {}),
                          **({"last": None, **{k: None for k in GREEK_KEYS}} if greeks else {})} for c in contracts}
        for rid, c in ids.items():
            _spent(1)
            self._send(encode(REQ_MKT_DATA, 11, rid, *c.fields(), False, generic, False, False, ""))
        deadline = time.monotonic() + wait_s
        while (left := deadline - time.monotonic()) > 0:
            self._sock.settimeout(left)
            try:
                got = self._read()
            except TWSError as e:
                if isinstance(e.__cause__, TimeoutError):      # the wait is over
                    break
                raise
            at = 1 if got[0] == TICK_OPTION_COMPUTATION else 2     # 21 carries no version field (server >= 156)
            rid = int(got[at]) if len(got) >= 5 and got[at].lstrip("-").isdigit() else None
            c = ids.get(rid)
            if c is None:
                continue
            q = out[c.con_id]
            if got[0] == ERR_MSG and int(got[3] or 0) not in NOTICE_CODES:
                q["error"] = int(got[3])
            elif got[0] == TICK_SIZE:
                tick, size = int(got[3]), _number(got[4])
                if tick == TICK_VOLUME:
                    q["volume"] = size
                elif tick == (TICK_CALL_OI if c.right == "C" else TICK_PUT_OI):
                    q["oi"] = size
            elif got[0] == TICK_PRICE and int(got[3]) == TICK_CLOSE:
                q["close"] = _number(got[4])
            elif bid_ask and got[0] == TICK_PRICE and int(got[3]) in (TICK_BID, TICK_ASK):
                q["bid" if int(got[3]) == TICK_BID else "ask"] = _number(got[4])
            elif greeks and got[0] == TICK_PRICE and int(got[3]) == TICK_LAST:
                q["last"] = _number(got[4])
            elif greeks and got[0] == TICK_OPTION_COMPUTATION and len(got) >= 12 and got[2] == str(TICK_MODEL_OPTION):
                q.update(_computation(got))
        self._sock.settimeout(self.timeout)
        for rid in ids:
            self._send(encode(CANCEL_MKT_DATA, 2, rid))
        return out

    def stock_quote(self, req_id: int, contract: Contract, wait_s: float) -> dict:
        """``{bid, ask, last, close, error}`` of one stock or index (``contract_for``): subscribed, read for
        ``wait_s`` seconds, then cancelled. Market data only, like ``option_quotes``."""
        out = {"bid": None, "ask": None, "last": None, "close": None, "error": None}
        names = {TICK_BID: "bid", TICK_ASK: "ask", TICK_LAST: "last", TICK_CLOSE: "close", **DELAYED_TICKS}
        self._send(encode(REQ_MKT_DATA, 11, req_id, *contract.fields(), False, "", False, False, ""))
        deadline = time.monotonic() + wait_s
        while (left := deadline - time.monotonic()) > 0:
            self._sock.settimeout(left)
            try:
                got = self._read()
            except TWSError as e:
                if isinstance(e.__cause__, TimeoutError):
                    break
                raise
            if len(got) < 5 or got[2] != str(req_id):
                continue
            if got[0] == ERR_MSG and int(got[3] or 0) not in NOTICE_CODES:
                out["error"] = int(got[3])
            elif got[0] == TICK_PRICE and int(got[3]) in names:
                out[names[int(got[3])]] = _number(got[4])
        self._sock.settimeout(self.timeout)
        self._send(encode(CANCEL_MKT_DATA, 2, req_id))
        return out

    def _send(self, data: bytes) -> None:
        try:
            self._sock.sendall(data)
        except OSError as e:                                   # a closed socket is a reconnect, not a crash
            raise TWSError(f"the gateway went away: {type(e).__name__}: {e}") from e

    def next_news(self) -> dict | None:
        """The next message if it is a headline: ``{req_id, time_ms, provider, article_id, headline}``; ``None`` for
        any other message or a quiet ``timeout``. A refused subscription raises ``HistoryError`` with ``req_id`` set."""
        try:
            got = self._read()
        except TWSError as e:
            if isinstance(e.__cause__, TimeoutError):          # a quiet tape is not a dead gateway
                return None
            raise
        if got[0] == ERR_MSG and len(got) >= 5 and got[3] == str(DATA_LOST):
            raise TWSError(f"IBKR {DATA_LOST}: {got[4]}")        # the gateway dropped every subscription
        if got[0] == ERR_MSG and len(got) >= 5 and int(got[3] or 0) not in NOTICE_CODES and got[2] not in ("", "-1"):
            err = HistoryError(int(got[3]), got[4])
            err.req_id = int(got[2])
            raise err
        if got[0] == TICK_NEWS and len(got) >= 6:
            return {"req_id": int(got[1]), "time_ms": got[2], "provider": got[3], "article_id": got[4],
                    "headline": got[5]}
        return None


GREEK_KEYS = ("iv", "delta", "gamma", "vega", "theta", "model_price", "und_price")


def _computation(fields: list[str]) -> dict:
    """The model's ``TICK_OPTION_COMPUTATION`` as ``GREEK_KEYS``: -1 is no value for the IV and the prices, -2 for a
    greek (``wrapper.py`` ``tickOptionComputation``); a field that is not a number is no value too."""
    def val(text: str, none: float) -> float | None:
        try:
            v = float(text)
        except (TypeError, ValueError):
            return None
        return None if v != v or v == none or abs(v) == float("inf") or abs(v) > 1e100 else v
    _, _, _, _, iv, delta, price, _div, gamma, vega, theta, und = fields[:12]
    return {"iv": val(iv, -1), "delta": val(delta, -2), "model_price": val(price, -1), "gamma": val(gamma, -2),
            "vega": val(vega, -2), "theta": val(theta, -2), "und_price": val(und, -1)}


def _number(text: str) -> float | None:
    """A tick's value; the gateway's "no value" (empty, negative, not a number) is None."""
    try:
        v = float(text)
    except (TypeError, ValueError):
        return None
    return None if v != v or v < 0 else v


def _bars(fields: list[str]) -> list[dict]:
    n, rest = int(fields[4]), fields[5:]
    out = []
    for i in range(n):
        d, o, h, lo, c = rest[8 * i:8 * i + 5]
        out.append({"date": _bar_date(d), "open": float(o), "high": float(h), "low": float(lo), "close": float(c)})
    return out


def _bar_date(text: str) -> date:
    """A daily bar's date (``formatDate=1``: ``YYYYMMDD``, sometimes with a time after it)."""
    return datetime.strptime(text.strip()[:8], "%Y%m%d").date()
