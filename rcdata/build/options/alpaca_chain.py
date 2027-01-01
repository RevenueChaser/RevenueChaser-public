"""``alpaca/option_chain``: every night after the US close, the whole option chain of every name in ``my_universe``
from Alpaca's free ``indicative`` feed, with our own implied volatility, delta and gamma (#1947; decision F34, avo
7 Dec 2026 13:13 Amsterdam: "evet, gecelik zincir Alpaca'dan, greek ve IV bizim hesaplamamız"; 13:14 "sonra butun
evrene cikartiriz"; built on avo's "Alpaca zincirini kur", 7 Dec 2026 22:53).

Measured before it was built (claude-coordinator ``repos/revenuechaser/store_options/nightly_chain/logs/``): M31, 235
names and 318,512 contracts in 474 calls and 334 s with no 429; M32 (A2), the same session against IBKR.

**The window of session D**: from ``READ_FROM`` New York on D (ETF options trade to 16:15 and Alpaca's trades are 15
minutes late, so the day bar is whole only after 16:30) to ``READ_UNTIL`` on the next session's morning (before its
quotes move). Outside it nothing is asked.

**The read**, paced only by the run's shared Alpaca pacer (``alpaca.pacer``: Alpaca's own 200 calls a minute,
``caps.WINDOWS``; the chain's second brake of 95 a minute was removed, avo 10 Dec 2026 01:19), in three steps,
each resumable because every answer is kept as it came:

1. The contract list, ``GET {trading host}/v2/options/contracts`` (the paper host answers our key; M30), ``BATCH``
   names a call, every page: which contracts exist, and each one's open interest and close price **with their own
   dates** (the open interest is one session late: on D's evening it is dated D-1; M31 section 6).
2. The spot, ``GET {data host}/v2/stocks/bars`` (SIP, daily, raw), ``BATCH`` names a call: D's 16:00 close.
3. The chain, ``GET {data host}/v1beta1/options/snapshots/{name}?feed=indicative&limit=1000``, every page, only for
   the names the contract list holds a contract of.

Raw: ``raw/alpaca/option_chain/<D>/`` holds ``plan.json.gz`` (the names, fixed at the first run of the session, so
the batches do not move), ``contracts/b<NNNN>.json.gz`` and ``stocks/b<NNNN>.json.gz`` (a list of the pages of one
batch), ``snapshots/<NAME>.json.gz`` (a list of one name's pages), ``progress.json.gz`` (calls and seconds so far)
``refused.json.gz`` (the names Alpaca answered 400/422 "invalid ... symbols: X" for: left out of their batch,
which is asked again without them; #1954) and ``done.json.gz`` once every step is done.

**The rows of D** (``ALPACA_OPTION_CHAIN``, one Parquet file per name under ``date=<D>/``):

- a contract of the snapshot that is not in the contract list is dropped (the 310 NVDA contracts with 2024 quotes
  of M31: a stale ghost) and counted in the name's check note;
- ``dailyBar`` is the last day the contract traded, not D (M31): its volume and prices are D's only when its New
  York date is D, else the day's volume is 0 and ``bar_date`` keeps the bar's own date;
- ``quote_age_s`` is how long before the name's close (16:00, or 16:15 for an ETF in ``my_universe``; 13:00 and 13:15
  on a half day, #2867) the quote was made; ``quote_stale`` when it is older than ``STALE_S`` or not of D (thin names: 6 to 75 minutes, M32);
- ``iv``, ``delta``, ``gamma``: **ours** (``greeks_by = 'ours'``), Black-76 on the forward ``F = S e^{rT}`` from the
  bid/ask mid (``module_oipd.opd_math.implied_vol_black76``), ``R`` 4 %, no dividend, expiry at that day's close, ``T``
  from the quote's time; only for a quote of D with a bid and an ask above zero and a spot; ``greeks_note`` says why
  a row has none.
- ``alpaca_iv``, ``alpaca_delta``, ``alpaca_gamma``, ``alpaca_theta``, ``alpaca_vega``, ``alpaca_rho``: **Alpaca's own**
  ``impliedVolatility`` and ``greeks`` as the snapshot gives them, kept beside ours to compare (avo, 8 Dec 2026 15:44:
  "alpaca'nın greeklerini tutalım karşılaştırma için"). Filled on about 62.5 % of contracts and computed by Alpaca at
  the pull time, not at the close (M31); never used in place of ours.

**Known limits, not fixed here** (``docs/data_architecture.md``): delta within 0.02 of IBKR's on about 81-88 % (IBKR
uses its own IV, not the mid; with IBKR's IV the same formula gives 94-95 %); 0DTE IV is not comparable with IBKR's
(IBKR's expiry clock is about 16:15-16:22 New York); volume is checked against the UW tape (98.1 % within 5 %, never
larger on 4 Dec), not against IBKR, which over-counts small contracts; the quote is a free derivative of OPRA, not
the NBBO; SPX and SPXW are not on Alpaca.

The contracts are not served; their per-expiry sums are, as ``option_expiry_liquidity`` (:func:`expiry_rows`,
options 4; the Earnings Radar liquidity gate and expected move without UW). It ``starts_by_hand``; after its first run the hourly pass
runs it under the options automation, and a run stopped by its budget resumes on the next pass the same night. A
night of the whole ``my_universe`` (8,195 names on 8 Dec 2026, #1954) is about 6,100 calls: about 31 minutes at 200 a
minute, inside one pass's ``RUN_BUDGET_S`` (which stays inside the pass's own limit); a pass that still stops on it
keeps the session due (#2033). It is a ``long_read``: run by hand with
``--no-duckdb`` it holds only its own fetch lock, not the builder's. A stage-only run (the hourly pass, or
``--no-duckdb``) writes no check of its own, so the night's report rides on its row as a note (:func:`report`).
"""
from __future__ import annotations

import logging
import math
import os
import re
import time
from datetime import date, datetime, timedelta
from datetime import time as dtime
from pathlib import Path

import duckdb

from ....core import calendar
from .. import base
from ..sources import alpaca
from . import KIND, chain_derived, tables

logger = logging.getLogger(__name__)

NAME = "alpaca/option_chain"
SOURCE = NAME
PROVIDER = "alpaca"
ROW_SOURCE = "alpaca"
TABLE_NAME = "alpaca_option_chain"
OWNED = ("option_expiry_liquidity", "option_quote")

READ_FROM = dtime(16, 35)       # New York on D: the ETF close (16:15) + Alpaca's 15-minute trade delay + a margin
READ_UNTIL = dtime(9, 15)       # New York on the next session, before its quotes move
CLOSE = dtime(16, 0)            # a full day's close; a half day ends at 13:00 (``calendar.day_close``)
ETF_EXTRA = timedelta(minutes=15)   # an ETF's options trade 15 minutes longer, on a half day too
BATCH = 100                     # names a call of the contract list and of the stock bars
SNAPSHOT_LIMIT = 1000           # Alpaca's largest snapshot page
CONTRACTS_LIMIT = 10_000        # Alpaca's largest contract-list page
CONTRACT_YEARS = 5              # expiration_date_lte: Alpaca's default stops at the next weekend
STALE_S = 15 * 60               # a quote older than this before the close is stale
RUN_BUDGET_S = 45 * 60          # a run stops asking here; the next hourly pass goes on where it stopped.
#                                 It must end well inside the hourly storage fetch's own limit (RC-Store-Fetch, 120
#                                 min, which also fetches every other due source): 4 h was killed there at 2 h on
#                                 8 Dec 2026 before it typed anything. my_universe (8,195 names) is ~6,100 calls,
#                                 ~31 min at Alpaca's 200 a minute (caps.WINDOWS): one pass of the night.
REFUSED = (400, 422)            # Alpaca's answer to a symbol it does not list; read, not raised (#1954)
R = 0.04                        # flat rate, as C9 and A2
TRADING_BASE_ENV = "RC_ALPACA_TRADING_BASE"
DEFAULT_TRADING_BASE = "https://paper-api.alpaca.markets"

ALPACA_OPTION_CHAIN = tables.Table(
    TABLE_NAME,
    [("session_date", "DATE"), ("ticker", "TEXT"), ("contract", "TEXT"), ("expiry", "DATE"), ("right", "TEXT"),
     ("strike", "DOUBLE"),
     ("bid", "DOUBLE"), ("ask", "DOUBLE"), ("bid_size", "DOUBLE"), ("ask_size", "DOUBLE"), ("mid", "DOUBLE"),
     ("quote_at", "TEXT"), ("quote_age_s", "DOUBLE"), ("quote_stale", "BOOLEAN"),
     ("last_price", "DOUBLE"), ("last_size", "DOUBLE"), ("last_at", "TEXT"),
     ("bar_date", "DATE"), ("day_open", "DOUBLE"), ("day_high", "DOUBLE"), ("day_low", "DOUBLE"),
     ("day_close", "DOUBLE"), ("day_volume", "BIGINT"), ("day_trades", "BIGINT"), ("day_vwap", "DOUBLE"),
     ("open_interest", "BIGINT"), ("oi_date", "DATE"), ("close_price", "DOUBLE"), ("close_price_date", "DATE"),
     ("spot", "DOUBLE"), ("iv", "DOUBLE"), ("delta", "DOUBLE"), ("gamma", "DOUBLE"), ("greeks_by", "TEXT"),
     ("greeks_note", "TEXT"),
     ("alpaca_iv", "DOUBLE"), ("alpaca_delta", "DOUBLE"), ("alpaca_gamma", "DOUBLE"), ("alpaca_theta", "DOUBLE"),
     ("alpaca_vega", "DOUBLE"), ("alpaca_rho", "DOUBLE")]
    + tables.PROVENANCE,
    ("session_date", "contract"), (SOURCE,))


# ── where things are ──

def trading_base() -> str:
    return (os.getenv(TRADING_BASE_ENV) or DEFAULT_TRADING_BASE).strip().rstrip("/")


def session_root(session: date) -> Path:
    return base.raw_root() / "alpaca" / "option_chain" / session.isoformat()


def plan_path(session: date) -> Path:
    return session_root(session) / "plan.json.gz"


def refused_path(session: date) -> Path:
    return session_root(session) / "refused.json.gz"


def done_path(session: date) -> Path:
    return session_root(session) / "done.json.gz"


def progress_path(session: date) -> Path:
    return session_root(session) / "progress.json.gz"


def contracts_path(session: date, i: int) -> Path:
    return session_root(session) / "contracts" / f"b{i:04d}.json.gz"


def stocks_path(session: date, i: int) -> Path:
    return session_root(session) / "stocks" / f"b{i:04d}.json.gz"


def snapshot_path(session: date, name: str) -> Path:
    return session_root(session) / "snapshots" / f"{name}.json.gz"


def parquet_path(session: date, name: str) -> Path:
    return tables.source_root(SOURCE) / TABLE_NAME / f"date={session.isoformat()}" / f"{name}.parquet"


# ── the window ──

def window(session: date) -> tuple[datetime, datetime]:
    return (datetime.combine(session, READ_FROM, tzinfo=calendar.NY),
            datetime.combine(calendar.next_trading_day(session), READ_UNTIL, tzinfo=calendar.NY))


def window_open(session: date) -> bool:
    start, end = window(session)
    return calendar.is_trading_day(session) and start <= calendar.now_ny() < end


def session_now(now: datetime | None = None) -> date:
    """The session whose window is open or last opened: today once ``READ_FROM`` has passed on a trading day,
    else the trading day before."""
    ny = (now or calendar.now_ny()).astimezone(calendar.NY)
    d = ny.date()
    if calendar.is_trading_day(d) and ny.time() >= READ_FROM:
        return d
    return calendar.previous_trading_day(d - timedelta(days=1))


# ── small rules ──

def alpaca_symbol(ticker: str) -> str:
    """The spine's ticker as Alpaca writes it (``BRK-B`` -> ``BRK.B``): the prices store's rule."""
    from ..prices import alpaca_symbol as rule
    return rule(ticker)


def spine_ticker(symbol: str) -> str:
    """Alpaca's symbol as the spine writes it (``BRK.B`` -> ``BRK-B``): the ``ticker`` column, as the boards read."""
    from ..prices import sec_ticker
    return sec_ticker(symbol)


def ny_date(ts: str | None) -> date | None:
    """The New York date of an Alpaca RFC-3339 time (a daily bar's ``t`` is midnight New York, in UTC)."""
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone(calendar.NY).date()
    except ValueError:
        return None


def parse_time(ts: str | None) -> datetime | None:
    if not ts:
        return None
    s = str(ts).replace("Z", "+00:00")
    if "." in s:            # Alpaca writes nanoseconds; Python reads at most six digits
        head, _, rest = s.partition(".")
        n = 0
        while n < len(rest) and rest[n].isdigit():
            n += 1
        digits, tz = rest[:n], rest[n:]
        s = f"{head}.{digits[:6]}{tz}"
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def num(v) -> float | None:
    """Alpaca writes the contract list's numbers as strings; '' and None are no value."""
    if v is None or v == "":
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def mid(bid, ask) -> float | None:
    return (bid + ask) / 2 if bid and ask and bid > 0 and ask > 0 and ask >= bid else None


def _n(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def ours(spot: float | None, strike: float, expiry: date, right: str, price: float | None,
         at: datetime | None) -> tuple[dict | None, str | None]:
    """Our Black-76 ``{iv, delta, gamma}`` from an option price, or ``(None, why)``. ``F = S e^{RT}``, no dividend,
    expiry at that day's close (``calendar.day_close``: 16:00 New York, 13:00 on a half day), ``T`` in years of 365 days
    from ``at``. Delta is the spot delta ``N(d1)`` (call) or
    ``N(d1) - 1`` (put); gamma ``phi(d1) / (S sigma sqrt T)``."""
    from ....module_oipd.opd_math import implied_vol_black76
    if not spot or spot <= 0:
        return None, "no spot"
    if price is None:
        return None, "no bid and ask"
    if at is None:
        return None, "no quote time"
    t = (calendar.day_close(expiry) - at).total_seconds() / (365 * 86400)
    if t <= 0:
        return None, "expired at the quote time"
    f = spot * math.exp(R * t)
    sig = implied_vol_black76(f, strike, t, R, price, right)
    if not sig:
        return None, "no implied volatility for the mid"
    d1 = (math.log(f / strike) + 0.5 * sig * sig * t) / (sig * math.sqrt(t))
    delta = _n(d1) if right == "C" else _n(d1) - 1
    gamma = math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi) / (spot * sig * math.sqrt(t))
    return {"iv": sig, "delta": delta, "gamma": gamma}, None


def close_of(session: date, etf: bool) -> datetime:
    """When a name's options stop trading on ``session``: the day's close, 15 minutes later for an ETF."""
    return calendar.day_close(session) + (ETF_EXTRA if etf else timedelta())


# ── raw reads ──

def read_pages(path: Path) -> list:
    if not path.exists():
        return []
    return base.read_raw_json(path)


def read_plan(session: date) -> dict | None:
    return base.read_raw_json(plan_path(session)) if plan_path(session).exists() else None


_UNKNOWN = re.compile(r"invalid (?:underlying )?symbols?:\s*(.+)$", re.IGNORECASE)


def unknown_symbols(body) -> list[str]:
    """The names Alpaca says it does not list, from a 400/422 answer such as ``{"code": 42210000, "message":
    "invalid underlying symbols: CRMT"}`` (measured 8 Dec 2026, #1954); empty when the answer says something else."""
    msg = body.get("message") if isinstance(body, dict) else None
    m = _UNKNOWN.search(str(msg or "").strip())
    return [s.strip() for s in m.group(1).split(",") if s.strip()] if m else []


def read_refused(session: date) -> list[str]:
    return base.read_raw_json(refused_path(session)) if refused_path(session).exists() else []


def batches(names: list[str]) -> list[list[str]]:
    return [names[i:i + BATCH] for i in range(0, len(names), BATCH)]


def listed_contracts(session: date, plan: dict) -> dict[str, dict]:
    """``{OCC symbol: contract}`` of every contract-list page of ``session`` read so far."""
    out: dict[str, dict] = {}
    for i in range(len(batches(plan["names"]))):
        for page in read_pages(contracts_path(session, i)):
            for c in page or []:
                if c.get("symbol"):
                    out[c["symbol"]] = c
    return out


def spot_closes(session: date, plan: dict) -> dict[str, float]:
    """``{Alpaca symbol: D's close}`` from the stock-bar pages of ``session``."""
    out: dict[str, float] = {}
    for i in range(len(batches(plan["names"]))):
        for page in read_pages(stocks_path(session, i)):
            for sym, bars in (page or {}).items():
                for b in bars or []:
                    if ny_date(b.get("t")) == session and b.get("c"):
                        out[sym] = float(b["c"])
    return out


# ── rows ──

def rows_of(session: date, name: str, pages: list, listed: dict[str, dict], spot: float | None, etf: bool,
            prov: dict) -> tuple[list[dict], int]:
    """The rows of one name from its snapshot pages, and the count of contracts dropped as not listed."""
    snaps: dict[str, dict] = {}
    for page in pages:
        snaps.update(page or {})
    rows, dropped = [], 0
    close = close_of(session, etf)
    for occ, s in sorted(snaps.items()):
        c = listed.get(occ)
        if c is None:
            dropped += 1
            continue
        q, tr, bar = s.get("latestQuote") or {}, s.get("latestTrade") or {}, s.get("dailyBar") or {}
        bid, ask = num(q.get("bp")), num(q.get("ap"))
        m = mid(bid, ask)
        qat = parse_time(q.get("t"))
        age = (close - qat).total_seconds() if qat else None
        q_day = qat.astimezone(calendar.NY).date() if qat else None
        stale = qat is None or q_day != session or (age is not None and age > STALE_S)
        bar_date = ny_date(bar.get("t"))
        of_d = bar_date == session
        expiry = date.fromisoformat(c["expiration_date"])
        right = "C" if str(c.get("type", "")).lower().startswith("c") else "P"
        strike = num(c.get("strike_price"))
        g, why = (None, "quote not of the session") if q_day != session else \
            ours(spot, strike, expiry, right, m, qat)
        rows.append({
            "session_date": session, "ticker": spine_ticker(name), "contract": occ, "expiry": expiry, "right": right,
            "strike": strike, "bid": bid, "ask": ask, "bid_size": num(q.get("bs")), "ask_size": num(q.get("as")),
            "mid": m, "quote_at": q.get("t"), "quote_age_s": age, "quote_stale": stale,
            "last_price": num(tr.get("p")), "last_size": num(tr.get("s")), "last_at": tr.get("t"),
            "bar_date": bar_date,
            "day_open": num(bar.get("o")) if of_d else None, "day_high": num(bar.get("h")) if of_d else None,
            "day_low": num(bar.get("l")) if of_d else None, "day_close": num(bar.get("c")) if of_d else None,
            "day_volume": int(num(bar.get("v")) or 0) if of_d else 0,
            "day_trades": int(num(bar.get("n")) or 0) if of_d else 0,
            "day_vwap": num(bar.get("vw")) if of_d else None,
            "open_interest": None if num(c.get("open_interest")) is None else int(num(c.get("open_interest"))),
            "oi_date": date.fromisoformat(c["open_interest_date"]) if c.get("open_interest_date") else None,
            "close_price": num(c.get("close_price")),
            "close_price_date": date.fromisoformat(c["close_price_date"]) if c.get("close_price_date") else None,
            "spot": spot, "iv": g["iv"] if g else None, "delta": g["delta"] if g else None,
            "gamma": g["gamma"] if g else None, "greeks_by": "ours" if g else None, "greeks_note": why,
            "alpaca_iv": num(s.get("impliedVolatility")),
            **{f"alpaca_{k}": num((s.get("greeks") or {}).get(k)) for k in ("delta", "gamma", "theta", "vega", "rho")},
            **prov})
    return rows, dropped


def typed_whole(final: Path, con: duckdb.DuckDBPyConnection | None = None) -> bool:
    """Whether a typed file holds every column of the table: one typed before a column was added (Alpaca's own
    greeks, 8 Dec 2026) is typed again from its raw pages, which kept them. ``con``: one connection for a session's
    5,000 files instead of one each."""
    own = con is None
    con = con or base.scratch_con()
    try:
        have = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet({base.sql_path(final)})").fetchall()}
    finally:
        if own:
            con.close()
    return {c for c, _ in ALPACA_OPTION_CHAIN.schema} <= have


def expiry_rows(rows: list[dict]) -> list[dict]:
    """``option_expiry_liquidity`` rows of one name's contract rows: per expiry the day's call and put volume, open
    interest (None when no contract of that side has one: unknown, not 0; #3211) and premium (``day_volume x day_vwap x
    100``, the close when no VWAP; a contract that did not trade on the session adds nothing), and the call and put mid at the
    at-the-money strike: the strike nearest the spot where both sides have a mid. A stale quote is still a quote: the Earnings Radar gate reads a thin name too."""
    by: dict[date, list[dict]] = {}
    for r in rows:
        by.setdefault(r["expiry"], []).append(r)
    out = []
    for expiry, group in sorted(by.items()):
        first = group[0]
        sums = {"call_volume": 0, "put_volume": 0, "call_premium": 0.0, "put_premium": 0.0,
                "call_open_interest": chain_derived._sum_oi([r for r in group if r["right"] == "C"]),
                "put_open_interest": chain_derived._sum_oi([r for r in group if r["right"] != "C"])}
        mids: dict[float, dict[str, float]] = {}
        for r in group:
            side = "call" if r["right"] == "C" else "put"
            vol = int(r.get("day_volume") or 0)
            price = r.get("day_vwap") or r.get("day_close") or 0.0
            sums[f"{side}_volume"] += vol
            sums[f"{side}_premium"] += vol * price * 100
            if r.get("mid") is not None and r.get("strike") is not None:
                mids.setdefault(r["strike"], {})[r["right"]] = r["mid"]
        spot = first.get("spot")
        both = [k for k, v in mids.items() if "C" in v and "P" in v]
        atm = min(both, key=lambda k: (abs(k - spot), k)) if spot and both else None
        out.append({"session_date": first["session_date"], "ticker": first["ticker"], "expiry": expiry,
                    "contracts": len(group), **sums, "spot": spot, "atm_strike": atm,
                    "atm_call_mid": mids[atm]["C"] if atm is not None else None,
                    "atm_put_mid": mids[atm]["P"] if atm is not None else None,
                    **{k: first.get(k) for k in ("source", "source_as_of", "fetched_at", "run_id", "observed")}})
    return out


def watch_earnings_served(session: date) -> set[str]:
    """Spine tickers served in ``option_quote`` for ``session``: ``names.watch_earnings_names`` minus SPX."""
    from ... import read
    from . import names
    try:
        return {n for n in names.watch_earnings_names(session) if n != "SPX"}
    except read.JobListUnreadable as exc:
        # The chain typing and its sums must not stop on the watch list: no quotes this pass, the repair scan
        # of the next pass projects them.
        logger.warning("%s: watch list unreadable, option_quote not projected this pass: %s", NAME, exc)
        return set()


def plan_etfs(session: date, plan: dict | None = None) -> tuple[set[str] | None, str | None]:
    """The ETF set (Alpaca spelling) from ``session``'s ``plan.json.gz``, or ``(None, why)`` when unavailable."""
    plan = read_plan(session) if plan is None else plan
    if plan is None:
        return None, f"{session}: no plan.json.gz; option_quote left unprojected"
    if "etfs" not in plan or not isinstance(plan["etfs"], list):
        return None, f"{session}: plan.json.gz has no 'etfs' key; option_quote left unprojected"
    return set(plan["etfs"]), None


def quote_cutoff_of(session: date, name: str, etfs: set[str]) -> str:
    """:func:`close_of` as an ISO-8601 instant, an ETF being a name in ``plan.json.gz`` ``etfs``."""
    return close_of(session, name in etfs or spine_ticker(name) in etfs).isoformat()


def quote_rows_from_parquet(path: Path, cutoff: str,
                            con: duckdb.DuckDBPyConnection | None = None) -> list[dict]:
    """Project ``option_quote`` rows from one name's existing ``alpaca_option_chain`` Parquet file."""
    own = con is None
    con = con or base.scratch_con()
    try:
        cur = con.execute(
            "SELECT session_date, ticker, contract AS option_symbol, expiry, strike, "
            "CASE WHEN upper(coalesce(\"right\", '')) LIKE 'C%' THEN 'call' "
            "WHEN upper(coalesce(\"right\", '')) LIKE 'P%' THEN 'put' ELSE NULL END AS option_type, "
            "bid, ask, quote_at, quote_stale, last_price, day_volume AS volume, open_interest, oi_date, "
            "spot, ? AS quote_cutoff, iv, delta, gamma, "
            "source, source_as_of, fetched_at, run_id, observed "
            f"FROM read_parquet({base.sql_path(path)})", [cutoff])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        if own:
            con.close()


def _quote_tickers(session: date, con: duckdb.DuckDBPyConnection) -> set[str]:
    """Spine tickers already present in ``option_quote``'s Parquet partition for ``session``."""
    part = tables.partition_path(SOURCE, tables.OPTION_QUOTE.name, session)
    if not part.exists():
        return set()
    return {str(r[0]) for r in con.execute(
        f"SELECT DISTINCT ticker FROM read_parquet({base.sql_path(part)}) WHERE ticker IS NOT NULL").fetchall()}


def _note_quote_skip(ctx: base.RunContext, session: date, why: str) -> None:
    skipped = ctx.pending.setdefault(NAME, {}).setdefault("quote_skipped", {})
    key = session.isoformat()
    if key not in skipped:
        skipped[key] = why
        logger.warning("%s: %s", NAME, why)
        ctx.notes.append(why)


def project_missing_quotes(ctx: base.RunContext) -> list[Path]:
    """Repair scan: walk every ``alpaca_option_chain/date=<D>/`` folder and project any served name whose chain
    Parquet exists but whose ``option_quote`` rows are missing for that session."""
    chain_root = tables.source_root(SOURCE) / TABLE_NAME
    if not chain_root.is_dir():
        return []
    out: list[Path] = []
    con = base.scratch_con()
    try:
        for folder in sorted(chain_root.glob("date=*")):
            if not folder.is_dir():
                continue
            try:
                session = date.fromisoformat(folder.name.removeprefix("date="))
            except ValueError:
                continue
            served = watch_earnings_served(session)
            if not served:
                continue
            candidates = [(f, f.stem) for f in sorted(folder.glob("*.parquet")) if spine_ticker(f.stem) in served]
            if not candidates:
                continue
            present = _quote_tickers(session, con)
            missing = [(f, name) for f, name in candidates if spine_ticker(name) not in present]
            if not missing:
                continue
            etfs, why = plan_etfs(session)
            if etfs is None:
                _note_quote_skip(ctx, session, why)
                continue
            qrows: list[dict] = []
            for f, name in missing:
                qrows += quote_rows_from_parquet(f, quote_cutoff_of(session, name, etfs), con)
            if qrows:
                out += tables.upsert(SOURCE, tables.OPTION_QUOTE, qrows)
    finally:
        con.close()
    return out


# ── the dataset ──

class AlpacaOptionChain:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables = OWNED                    # per-expiry sums (options 4) and served option_quote (options 6, #2001)
    starts_by_hand = True
    long_read = True                  # ~31 minutes of calls a night: a pass stages it under its own fetch lock

    def default_as_of(self) -> date:
        return session_now()

    # ── fetch ──
    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        state = ctx.pending.setdefault(NAME, {"stopped": None, "calls": 0, "names_read": 0})
        if not done_path(as_of).exists():
            if window_open(as_of):
                self._read(ctx, as_of, state)
            else:
                state["stopped"] = (f"outside the reading window ({READ_FROM:%H:%M} New York to {READ_UNTIL:%H:%M} "
                                    "of the next session): nothing read")
        if window_open(as_of) and not done_path(as_of).exists():
            # The window is open and the night not done: the next hourly pass goes on, also when no check() runs (#2033)
            ctx.next_check_due = as_of.isoformat()
        folder = session_root(as_of) / "snapshots"
        return sorted(folder.glob("*.json.gz")) if folder.is_dir() else []

    def _names(self) -> tuple[list[str], list[str]]:
        """``my_universe``'s tickers, and its ETFs, each as Alpaca writes it."""
        from ... import read
        rows = read.my_universe()
        if not rows:
            raise base.NothingInScope("my_universe holds no names: nothing to ask")
        names = sorted({alpaca_symbol(r["ticker"]) for r in rows if r.get("ticker")})
        etfs = sorted({alpaca_symbol(r["ticker"]) for r in rows if r.get("ticker")
                       and str(r.get("kind") or "").lower() == "etf"})
        return names, etfs

    def _read(self, ctx: base.RunContext, session: date, state: dict) -> None:
        plan = read_plan(session)
        if plan is None:
            names, etfs = self._names()
            plan = {"session_date": session.isoformat(), "names": names, "etfs": etfs}
            base.write_raw_json(plan_path(session), plan)
        shared = alpaca.pacer(ctx)
        start = ctx.clock()
        progress = base.read_raw_json(progress_path(session)) if progress_path(session).exists() else \
            {"calls": 0, "seconds": 0.0}
        auth = alpaca.headers()

        def over() -> bool:
            return ctx.clock() - start >= RUN_BUDGET_S or calendar.now_ny() >= window(session)[1]

        refused = read_refused(session)

        def pages(url: str, params: dict, key: str, field: str | None = None) -> list:
            """Every page of one ask. With ``field`` (the comma list of names), a 400/422 that names symbols Alpaca
            does not list drops them from the list, keeps them in ``refused.json.gz`` and asks again (#1954: one
            unknown name, CRMT, rejected the whole 100-name batch)."""
            out, token = [], None
            names = params[field].split(",") if field else []
            for _ in range(alpaca.MAX_PAGES):
                if field and not names:
                    return out                 # every name of the batch is one Alpaca does not list
                q = {**params, **({field: ",".join(names)} if field else {}), **({"page_token": token} if token else {})}
                # The pacer goes in, so a retried 429/5xx waits its turn too
                r = base.http_get(ctx, PROVIDER, url, params=q, headers=auth, keyed=True,
                                  accept=REFUSED if field else (), pacer=shared)
                state["calls"] += 1
                try:
                    body = r.json()
                except ValueError as e:
                    raise base.SourceError(f"alpaca {url}: the answer is not JSON") from e
                if r.status_code in REFUSED:
                    bad = [n for n in unknown_symbols(body) if n in names]
                    if not bad or token:
                        raise base.SourceError(f"alpaca {url}: HTTP {r.status_code}: "
                                               f"{str((body or {}).get('message', ''))[:200]}", status=r.status_code)
                    names = [n for n in names if n not in bad]
                    refused.extend(n for n in bad if n not in refused)
                    base.write_raw_json(refused_path(session), sorted(refused))
                    continue
                if not isinstance(body, dict) or key not in body:
                    raise base.SourceError(f"alpaca {url}: no {key!r} in the answer")
                out.append(body.get(key))
                token = body.get("next_page_token")
                if not token:
                    return out
            raise base.SourceError(f"alpaca {url}: {alpaca.MAX_PAGES} pages without an end; not stored")

        def keep(path: Path, obj) -> None:
            base.write_raw_json(path, obj)

        try:
            groups = batches(plan["names"])
            lte = (session + timedelta(days=365 * CONTRACT_YEARS)).isoformat()
            for i, group in enumerate(groups):                    # 1. the contract list
                if contracts_path(session, i).exists():
                    continue
                if over():
                    state["stopped"] = f"contract list: {len(groups) - i} batches left for the next run"
                    return
                keep(contracts_path(session, i), pages(
                    trading_base() + "/v2/options/contracts",
                    {"underlying_symbols": ",".join(group), "status": "active", "expiration_date_gte":
                     session.isoformat(), "expiration_date_lte": lte, "limit": CONTRACTS_LIMIT}, "option_contracts",
                    "underlying_symbols"))
            start_t = datetime.combine(session, dtime(0, 0), tzinfo=calendar.NY)
            end_t = datetime.combine(session, CLOSE, tzinfo=calendar.NY)
            for i, group in enumerate(groups):                    # 2. the spot
                if stocks_path(session, i).exists():
                    continue
                if over():
                    state["stopped"] = f"spot: {len(groups) - i} batches left for the next run"
                    return
                keep(stocks_path(session, i), pages(
                    alpaca.base_url() + "/v2/stocks/bars",
                    {"symbols": ",".join(group), "timeframe": "1Day", "adjustment": "raw", "feed": "sip",
                     "start": start_t.isoformat(), "end": end_t.isoformat(), "limit": 10_000}, "bars", "symbols"))
            with_chain = sorted({c.get("underlying_symbol") or c.get("root_symbol")
                                 for c in listed_contracts(session, plan).values()} - {None})
            todo = [n for n in with_chain if not snapshot_path(session, n).exists()]
            for k, n in enumerate(todo):                           # 3. the chain
                if over():
                    state["stopped"] = f"chain: {len(todo) - k} names left for the next run"
                    return
                keep(snapshot_path(session, n), pages(
                    alpaca.base_url() + f"/v1beta1/options/snapshots/{n}",
                    {"feed": "indicative", "limit": SNAPSHOT_LIMIT}, "snapshots"))
                state["names_read"] += 1
            base.write_raw_json(done_path(session), {"session_date": session.isoformat(), "done_at": time.time(),
                                                     "run_id": ctx.run_id, "names": len(plan["names"]),
                                                     "with_chain": len(with_chain)})
        except base.CapReached as e:
            state["stopped"] = str(e)
        finally:
            progress = {"calls": progress["calls"] + state["calls"],
                        "seconds": round(progress["seconds"] + (ctx.clock() - start), 1)}
            if session_root(session).exists():
                base.write_raw_json(progress_path(session), progress)

    # ── type ──
    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out: list[Path] = []
        by_session: dict[date, list[Path]] = {}
        for p in raws:
            by_session.setdefault(date.fromisoformat(p.parent.parent.name), []).append(p)
        for session, paths in sorted(by_session.items()):
            plan = read_plan(session)
            if plan is None:
                continue
            listed = listed_contracts(session, plan)
            spots = spot_closes(session, plan)
            etfs = set(plan.get("etfs") or ())
            q_etfs, q_why = plan_etfs(session, plan)
            served = watch_earnings_served(session)
            dropped = ctx.pending.setdefault(NAME, {}).setdefault("dropped", {})
            prov = {"source": ROW_SOURCE, "source_as_of": session, "fetched_at": time.time(), "run_id": ctx.run_id,
                    "observed": True}
            sums: list[dict] = []
            quotes: list[dict] = []
            peek = base.scratch_con()
            try:
                todo = [raw for raw in sorted(paths)
                        if not ((final := parquet_path(session, raw.name.removesuffix(".json.gz"))).exists()
                                and final.stat().st_mtime >= raw.stat().st_mtime and typed_whole(final, peek))]
                for raw in todo:
                    name = raw.name.removesuffix(".json.gz")
                    final = parquet_path(session, name)
                    rows, gone = rows_of(session, name, read_pages(raw), listed, spots.get(name), name in etfs, prov)
                    if gone:
                        dropped[name] = gone
                    if rows:
                        out.append(base.upsert_partition(rows, ALPACA_OPTION_CHAIN.schema,
                                                         list(ALPACA_OPTION_CHAIN.key), final))
                        sums += expiry_rows(rows)
                        if spine_ticker(name) in served:
                            if q_etfs is None:
                                _note_quote_skip(ctx, session, q_why)
                            else:
                                quotes += quote_rows_from_parquet(
                                    final, quote_cutoff_of(session, name, q_etfs), peek)
            finally:
                peek.close()                  # typed since its raw file was written, with every column of today
            if sums:                          # one write a session: the names typed by this run join the earlier ones
                out += tables.upsert(SOURCE, tables.OPTION_EXPIRY_LIQUIDITY, sums)
            if quotes:
                out += tables.upsert(SOURCE, tables.OPTION_QUOTE, quotes)
        out += project_missing_quotes(ctx)
        if getattr(ctx, "skip_build", False) and ctx.as_of:
            # A stage-only run ends on a "skipped" row with no check() of its own: the report rides on it (8 Dec
            # 2026, the hourly pass's rows had no names / with a chain / quoted / refused)
            ctx.notes.append(report(ctx, ctx.as_of))
        return out

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        ctx.notes.append("no backfill: Alpaca's snapshot is the chain as it stands now")

    # ── build and check ──
    def dirty(self, ctx: base.RunContext):
        from .. import dirty
        return dirty.keyed(ctx, self, "date")

    def full_rebuild_reason(self, ctx: base.RunContext) -> str | None:
        return tables.full_rebuild_reason(ctx)

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return tables.build_tables(con, OWNED, ctx)

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        as_of = ctx.as_of or self.default_as_of()
        state = ctx.pending.get(NAME) or {}
        plan = read_plan(as_of)
        names = len(plan["names"]) if plan else 0
        read_n = len(list((session_root(as_of) / "snapshots").glob("*.json.gz"))) \
            if (session_root(as_of) / "snapshots").is_dir() else 0
        again = window_open(as_of) and not done_path(as_of).exists()
        note = report(ctx, as_of)
        return {"dataset": NAME, "result": "changed" if state.get("calls") else "unchanged",
                "source_as_of": as_of.isoformat(), "rows": read_n, "added": state.get("names_read", 0),
                "removed": 0, "coverage": round(read_n / names, 4) if names else None,
                "next_check_due": as_of.isoformat() if again else base.next_due(as_of),
                "note": None if note in ctx.notes else note}


def report(ctx: base.RunContext, as_of: date) -> str:
    """The run's note: the night's report, what was dropped as not listed, why it stopped, what Alpaca refused."""
    state = ctx.pending.get(NAME) or {}
    note = [night_report(as_of)]
    if state.get("dropped"):
        note.append(f"dropped as not in the contract list: {sum(state['dropped'].values())} "
                    f"({', '.join(f'{k} {v}' for k, v in sorted(state['dropped'].items())[:5])})")
    if state.get("stopped"):
        note.append(f"stopped: {state['stopped']}")
    if state.get("quote_skipped"):
        note.append("option_quote skipped: " + "; ".join(v for _, v in sorted(state["quote_skipped"].items())))
    refused = read_refused(as_of)
    if refused:
        note.append(f"not listed by Alpaca, left out: {len(refused)} ({', '.join(refused[:10])})")
    return "; ".join(note)


def night_report(session: date) -> str:
    """The night's report: names, names with a chain, contracts, calls, seconds and the share of contracts with a
    bid and an ask (read from the session's Parquet files and its progress file)."""
    plan = read_plan(session)
    if plan is None:
        return f"{session}: not started"
    progress = base.read_raw_json(progress_path(session)) if progress_path(session).exists() else {}
    folder = parquet_path(session, "x").parent
    contracts = quoted = stale = greeks = 0
    files = sorted(folder.glob("*.parquet")) if folder.is_dir() else []
    if files:
        con = base.scratch_con()
        try:
            contracts, quoted, stale, greeks = con.execute(
                "SELECT count(*), count(mid), count(*) FILTER (WHERE quote_stale), count(iv) FROM read_parquet(["
                + ", ".join(base.sql_path(f) for f in files) + "])").fetchone()
        finally:
            con.close()
    share = lambda x: f"{100 * x / contracts:.1f} %" if contracts else "-"  # noqa: E731
    return (f"{session}: names {len(plan['names'])}, with a chain {len(files)}, contracts {contracts:,}, "
            f"calls {progress.get('calls', 0):,}, seconds {progress.get('seconds', 0):,.0f}, quoted {share(quoted)}, "
            f"stale {share(stale)}, our IV {share(greeks)}" + (" (done)" if done_path(session).exists() else ""))


DATASET = AlpacaOptionChain()
