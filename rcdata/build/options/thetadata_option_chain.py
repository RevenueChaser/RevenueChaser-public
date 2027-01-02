"""``thetadata/option_chain``: every evening, the whole option chain of every optionable root ThetaData lists, from
the local ThetaData Terminal, into Parquet ``thetadata_option_chain``; the Option watch + earnings names are projected into
``option_quote`` (ThetaData plan v3.2 step 2, #2015; scope widened to the whole market by avo, 10 Dec 2026 21:12
Amsterdam: "B"; build alongside the review, 21:44: "Adim 2 kodu paralel baslasin"; the cutoff quote for the served
names only, 23:32: "A").

**The evening of session D**, from ``READ_FROM`` (17:20 New York, after the 17:15 end-of-day report) on, any pass:

1. ``option/list/contracts/quote`` of D (one call): the roots. Kept with the ETF set and the served roots in
   ``plan.json.gz`` at the session's first run, so a resumed pass asks the same roots.
2. Per **served** root only (``alpaca_chain.watch_earnings_served``, about 220), every expiration at once, ``WORKERS`` in
   flight (the account's four slots):
   - ``option/at_time/quote`` at its cutoff: 16:15 New York for an ETF in ``my_universe``, else 16:00;
     13:15 and 13:00 on a half day (``alpaca_chain.close_of``, #2867);
   - ``option/history/open_interest`` of D (stamped D 06:30: the close of the session before D, M47);
   - ``option/history/greeks/eod`` of D: the day's bar, the closing bid and ask, ThetaData's greeks and IV, and
     ``underlying_price`` (the underlying's last at about 16:04).
3. **Every other root** asks one call, the underlying's ``stock/history/eod`` of D (its close, ``stock_close``), and
   otherwise reads the whole-market ``eod`` and ``open_interest`` answers that
   ``thetadata/far_contracts`` fetched for D (every listed root, every expiration; 1,913,949 contracts
   for 2026-12-10 in about 6 minutes), with the closing bid and ask of the ``eod`` row (avo 11 Dec 2026 08:26
   Amsterdam, "B", after the 500-root measurement: ``greeks/eod`` takes about two minutes a root, some 41 hours for
   the whole market, and ``at_time/quote`` about a minute a call). Late answers (``far.late_files``, #3161) that come
   after the session was typed are typed on the next pass, those roots alone: the rows already stored stay.

Every answer is its own raw file, ``raw/thetadata/option_chain/<D>/<stem>/<ROOT>.csv.gz`` (an empty file for a 472:
the root has no data of that kind), so a pass that stops on ``RUN_BUDGET_S`` or a failed root goes on where it
stopped. ``done.json.gz`` is written when every served root holds its three answers and ``thetadata/far_contracts``
of D is done. Once the evening is over, at most ``GREEKS_NO_DATA_MAX`` roots that were asked and gave no answer do not
hold the session open: their answers are kept as no data, named in ``done`` (``unanswered``) and as open build issues
(#3161). A by-hand session is asked again instead.

**The rows of D**, typed only once the session is done (the completeness gate: a partial night writes no
``option_quote`` partition, so ``option_quote`` of that session stays Alpaca's whole; the table's owner order is
thetadata, then alpaca):

- ``thetadata_option_chain``, one Parquet file per root under ``date=<D>/``, one row per contract of the quote and
  end-of-day answers: for a served root the cutoff quote with its own time (``quote_time``, New York local as
  ThetaData writes it), ``quote_stale`` when it is older than ``alpaca_chain.STALE_S`` before the cutoff; for the
  others the closing bid and ask (``quote_kind`` ``close``, no time of its own); stale when there is no mid;
  the day's bar, the closing bid and ask, the open interest with its ``oi_date``, the spot (the Alpaca chain's 16:00
  close of the name, else the median ``underlying_price`` of a served root's rows), our IV, delta and gamma (``alpaca_chain.ours`` on the cutoff mid, as the
  Alpaca chain and the SPX chain), ThetaData's where a contract has no mid (``greek_source``), ThetaData's own kept
  beside.
- ``option_quote``, the Option watch + earnings names only (``alpaca_chain.watch_earnings_served``: the option watch list and the names
  reporting within 28 days, minus SPX), ``quote_at`` the cutoff asked for (the plan's rule, #2012).

- ``option_expiry_liquidity``, every root's per-expiry sums (``alpaca_chain.expiry_rows``), the Earnings Radar gate and
  expected move: owner ThetaData since avo 12 Dec 2026 22:47 Amsterdam ("evet"; Alpaca off since 10 Dec, F36 was
  Alpaca). A root not served takes its spot from the stock's end-of-day close of D (``STOCK``).

- the frozen UW tables ``option_strike``, ``option_expiry``, ``option_daily`` and ``option_eod`` for the list set,
  and ``er_options`` plus the earnings-set ``option_strike`` and ``option_expiry`` for names reporting on the next
  ``names.REPORT_DAYS`` sessions (``chain_derived.derive_session``, #2017/#2019): the same columns, sourced
  ``thetadata`` with the chain's provenance. A session typed before these rows existed is back-filled once.

Alpaca, when on, is the check and the backup.
Terms: individual use (F38); no ThetaData row in this public repository.
"""
from __future__ import annotations

import gzip
import itertools
import statistics
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from datetime import time as dtime
from pathlib import Path

import duckdb

from ....core import calendar
from ....core.config import to_float as _num
from ... import ops
from .. import base, thetadata
from ..thetadata import positive as _pos, stored_rows as _csv
from . import KIND, alpaca_chain, chain_derived, ibkr_spx_chain, names, tables, thetadata_spx_chain
from . import thetadata_far_contracts as far

NAME = "thetadata/option_chain"
SOURCE = tables.THETADATA_OPTION_CHAIN_SOURCE
PROVIDER = thetadata.PROVIDER
ROW_SOURCE = "thetadata"
TABLE_NAME = "thetadata_option_chain"
OWNED = ("option_quote",)
READ_FROM = dtime(17, 20)       # New York on D: after the 17:15 end-of-day report
#: A session with fewer IV names than this share of the session before is an open build issue (#3161: 17 Dec 2026 kept
#: 0.89 of them and nothing said so; every other session of 8 to 24 Dec kept 0.96 or more).
NAMES_KEPT_MIN = 0.95
ISSUE = "names_dropped"
UNANSWERED = far.ISSUE
WORKERS = thetadata.SLOTS
RUN_BUDGET_S = 45 * 60          # a pass stops asking here; the next pass goes on where it stopped (as the Alpaca chain)
STEMS = ("quote", "oi", "greeks")
#: At most this many roots, whatever they lack, are kept as no data after the evening (16 Dec 2026: one, BFLR); more
#: reads as a missing end-of-day report, and the session stays open for a look (PR 2413 review).
GREEKS_NO_DATA_MAX = 10
#: ``on_own_strikes``: under this share of contracts on an open-interest strike as it is, a root is in doubt (7 to 24 Dec 2026:
#: a moved root had 0.64 at most).
SHIFT_DOUBT = 0.7
#: The amount is taken from this share of the contracts on (#3526). 18 sessions of 7 to 31 Dec 2026: 25 roots fitted to 0.952 or
#: more, and the next session agreed; four fitted to 0.464 at most; none lay between.
SHIFT_FIT = 0.95
RENAMED, RENAMED_ROWS = 0.7, 5    # ``renamed_roots``: one or two equal rows are chance
SHIFT_CONTRACTS = 20             # fewer contracts fit an amount by chance (the smallest moved root had 70)
NO_ANSWER = "no data (472)"
QUERY = {
    "quote": ("option/at_time/quote", lambda d, cut: {"start_date": d, "end_date": d,
                                                      "time_of_day": f"{cut:%H:%M:%S}.000"}),
    "oi": ("option/history/open_interest", lambda d, cut: {"date": d}),
    "greeks": ("option/history/greeks/eod", lambda d, cut: {"start_date": d, "end_date": d}),
}
# The spot of a root that is not served (its far_contracts eod has no underlying): the stock's end-of-day close of D,
# one call a root (measured 12 Dec 2026: about 0.1 s; ``symbol=*`` answers 400). For option_expiry_liquidity.
STOCK = ("stock/history/eod", lambda d, cut: {"start_date": d, "end_date": d})

THETADATA_OPTION_CHAIN = tables.Table(
    TABLE_NAME,
    [("session_date", "DATE"), ("root", "TEXT"), ("ticker", "TEXT"), ("contract", "TEXT"), ("expiry", "DATE"),
     ("right", "TEXT"), ("strike", "DOUBLE"), ("spot", "DOUBLE"),
     ("bid", "DOUBLE"), ("ask", "DOUBLE"), ("bid_size", "DOUBLE"), ("ask_size", "DOUBLE"), ("mid", "DOUBLE"),
     ("quote_kind", "TEXT"), ("quote_cutoff", "TEXT"), ("quote_time", "TEXT"), ("quote_stale", "BOOLEAN"),
     ("day_open", "DOUBLE"), ("day_high", "DOUBLE"), ("day_low", "DOUBLE"), ("day_close", "DOUBLE"),
     ("day_volume", "BIGINT"), ("day_trades", "BIGINT"), ("eod_bid", "DOUBLE"), ("eod_ask", "DOUBLE"),
     ("open_interest", "BIGINT"), ("oi_date", "DATE"),
     ("iv", "DOUBLE"), ("delta", "DOUBLE"), ("gamma", "DOUBLE"), ("greek_source", "TEXT"), ("greek_why", "TEXT"),
     ("td_iv", "DOUBLE"), ("td_delta", "DOUBLE"), ("td_gamma", "DOUBLE"), ("td_underlying", "DOUBLE")]
    + tables.PROVENANCE,
    ("session_date", "contract"), (SOURCE,))


# ── where things are ──

def session_root(session: date) -> Path:
    return base.raw_root() / "thetadata" / "option_chain" / session.isoformat()


def plan_path(session: date) -> Path:
    return session_root(session) / "plan.json.gz"


def list_path(session: date) -> Path:
    return session_root(session) / "list.csv.gz"


def answer_path(session: date, stem: str, root: str) -> Path:
    return session_root(session) / stem / f"{root.replace('/', '_')}.csv.gz"


def greeks_472_path(session: date, root: str) -> Path:
    """Marks that ``root``'s greeks/eod answered 472 on a pass of D, so ``_close`` may keep it as no data later."""
    return session_root(session) / "greeks_472" / f"{root.replace('/', '_')}.json.gz"


def unanswered_path(session: date, stem: str, root: str) -> Path:
    """Marks that ``root``'s ``stem`` was asked on a pass of D and gave no answer (a failure, or a 472 where one is due):
    ``_close`` tells it from one the budget left unasked."""
    return session_root(session) / "unanswered" / stem / f"{root.replace('/', '_')}.json.gz"


def _given_up(session: date, stem: str, root: str) -> bool:
    """After the evening this missing answer may be kept as no data: it was asked and never came. In a by-hand session,
    which is asked again, only a greeks/eod that answered 472 beside a held quote and open interest (avo, 17 Dec 2026
    01:22 Amsterdam, "A": BFLR's held 6,416 roots open for good on 16 Dec)."""
    if (stem == "greeks" and greeks_472_path(session, root).exists()
            and answer_path(session, "quote", root).exists() and answer_path(session, "oi", root).exists()):
        return True
    return unanswered_path(session, stem, root).exists() and not by_hand(session)


def by_hand_path(session: date) -> Path:
    return session_root(session) / "by_hand.json.gz"


def done_path(session: date) -> Path:
    return session_root(session) / "done.json.gz"


def typed_path(session: date) -> Path:
    return session_root(session) / "typed.json.gz"


def parquet_path(session: date, root: str) -> Path:
    return (tables.source_root(SOURCE) / TABLE_NAME / f"date={session.isoformat()}"
            / f"{root.replace('/', '_')}.parquet")


def evening_open(session: date, now: datetime | None = None) -> bool:
    """From ``READ_FROM`` on D to midnight New York: after midnight the Terminal moves to the next day and may answer
    472 for D (plan section 4), which would be kept as "no data"."""
    now = now or calendar.now_ny()
    start = datetime.combine(session, READ_FROM, tzinfo=calendar.NY)
    return calendar.is_trading_day(session) and start <= now < start.replace(hour=0, minute=0) + timedelta(days=1)


# ── small rules ──

def evening_over(session: date, now: datetime | None = None) -> bool:
    """Past the evening of D (New York midnight): only a by-hand Fetch asks it then."""
    now = now or calendar.now_ny()
    return now >= datetime.combine(session + timedelta(days=1), dtime(0), tzinfo=calendar.NY)


def by_hand(session: date) -> bool:
    """A past session a Fetch with a date range started: every later pass asks what it still misses."""
    return by_hand_path(session).exists()


def cutoff_of(session: date, root: str, etfs: set[str]) -> datetime:
    """The root's quote cutoff: 16:15 New York for an ETF of ``my_universe``, else 16:00; 13:15 and 13:00 on a half
    day (#2867)."""
    return alpaca_chain.close_of(session, alpaca_chain.spine_ticker(root) in etfs)


def missing(session: date, plan: dict) -> list[tuple[str, str]]:
    """``(stem, root)`` of every answer the session still lacks: the three answers of every served root, and the
    stock close of every other root (its spot; the others ask no option data, see the module doc)."""
    served = plan.get("quote_roots") or ()
    return ([(stem, r) for stem in STEMS for r in served if not answer_path(session, stem, r).exists()]
            + [("stock", r) for r in sorted(set(plan.get("roots") or ()) - set(served))
               if not answer_path(session, "stock", r).exists()])


def stock_close(session: date, root: str) -> float | None:
    """D's close of ``root`` from its stored ``stock/history/eod`` answer, None without one."""
    path = answer_path(session, "stock", root)
    return next((c for r in _csv(path) if (c := _pos(r.get("close")))), None)


def needs_typing(session: date) -> bool:
    """A done session not typed yet, or typed before ``option_expiry_liquidity``/``iv_daily`` (12-13 Dec 2026) or the
    derived UW tables (``chain_derived``, #2017/#2019) and now due to be typed again. A session typed before the
    liquidity/iv rows waits until every stock close is held; one holding both lacks the derived rows, or late answers
    came since (``late_pending``)."""
    if not typed_path(session).exists():
        return True
    typed = base.read_raw_json(typed_path(session))
    if {"liquidity", "iv"} <= set(typed):
        return "derived" not in typed or late_pending(session, typed)
    return not missing(session, base.read_raw_json(plan_path(session)))


def late_pending(session: date, typed: dict) -> bool:
    """The session has late answers (``far.late_files``) that ``typed`` does not count."""
    return late_count(session) != typed.get("late", 0)


def late_count(session: date) -> int:
    """Both kinds: an open interest that comes after its end-of-day answer was typed is typed too."""
    return sum(len(far.late_files(session, stem)) for stem in far.STEMS)


OI_COLUMNS = ("symbol", "expiration", "strike", "right", "open_interest")
FAR_COLUMNS = ("symbol", "expiration", "strike", "right", "open", "high", "low", "close", "volume", "count", "bid", "ask")


def _has_rows(path: Path) -> bool:
    if not path.exists():
        return False
    with gzip.open(path, "rt", encoding="utf-8") as f:
        f.readline()
        return bool(f.readline().strip())


def _far_files(session: date, stem: str, late_only: bool = False) -> str | None:
    """The SQL list of ``thetadata/far_contracts``' files of ``session`` that hold rows, late answers included."""
    own = far.answer_path(session, stem)
    held = [*([own] if not late_only and _has_rows(own) else []), *far.late_files(session, stem)]
    return f"[{', '.join(base.sql_path(p) for p in held)}]" if held else None


def far_answers(session: date, late_only: bool = False):
    """``(root, answers)`` per root of ``thetadata/far_contracts``' whole-market ``eod`` and ``open_interest`` of
    ``session``, in root order, ``answers`` shaped as ``root_rows`` reads them (the ``eod`` row in the place of the
    greeks/eod row: the same end-of-day fields, no greeks). Read through DuckDB, sorted, a batch at a time: the
    answers hold about two million contracts. ``late_only``: the late answers alone (``far.late_files``)."""
    def by_root(stem: str, cols: tuple[str, ...]):
        held = _far_files(session, stem, late_only)
        if held is None:
            return
        known = " AND ".join(f'"{c}" IS NOT NULL' for c in (OI_COLUMNS if stem == "oi" else FAR_COLUMNS[:4]))
        columns = ", ".join(f'"{c}"' for c in cols)
        cur = con.cursor().execute(f"SELECT {columns} "
                                   f"FROM read_csv({held}, all_varchar = true) WHERE {known} ORDER BY symbol")
        rows = (dict(zip(cols, r)) for batch in iter(lambda: cur.fetchmany(50_000), []) for r in batch)
        yield from itertools.groupby(rows, key=lambda r: r["symbol"])

    con = base.scratch_con()
    try:
        ois = by_root("oi", OI_COLUMNS)
        at, held = next(ois, (None, ()))
        for root, eods in by_root("eod", FAR_COLUMNS):
            while at is not None and at < root:
                at, held = next(ois, (None, ()))
            # every open-interest row of the root, matched or not: ``on_own_strikes`` needs them
            yield root, {"greeks": list(eods), "oi": list(held) if at == root else []}
    finally:
        con.close()


def _int(v) -> int | None:
    x = _num(v)
    return None if x is None else int(x)


def ny_time(ts: str | None) -> datetime | None:
    """A quote's time (``thetadata.ny_time``: New York wall time), None when absent or unreadable."""
    try:
        return thetadata.ny_time(ts.strip('"')) if ts else None
    except (ValueError, base.SourceError):
        return None


def _key(r: dict[str, str]) -> tuple[str, float, str]:
    return r["expiration"][:10], float(r["strike"]), thetadata.right(r["right"])


def on_own_strikes(contracts, ois: dict) -> dict:
    """``ois`` keyed by the session's own strikes. On the day a cash distribution lowers every strike of a root, D's open
    interest (stamped 06:30) still has the strikes of the evening before (#3211; 15 Dec 2026: EWZ by 0.17), so no contract
    finds its own, or on a round amount finds a neighbour's (10 Dec: MUU by 0.50). Moved when one amount gives
    :data:`SHIFT_FIT` of the contracts their row; the others, such as a strike first listed that day, get none (#3526), and only
    when no amount one strike step beside it is likely too: a larger one that fits as well, or a smaller one that fits
    :data:`SHIFT_DOUBT`, because an even ladder whose lowest strike is new fits the payout plus one step as well or better.
    An amount that fits every contract of two expiries or more stands beside a smaller one: each expiry would have to gain its
    lowest strike and lose its highest the same day. Where most strikes agree as they are (a payout as large as the strike
    step) the two lists must be as long too. When an amount fits fewer but better than none, or the contracts are few, nothing
    is matched: empty, not a guess. The amount is above 0 only: a new grid beside an old one also fits a negative one.
    shortcut: a split that moves strikes by a ratio under the same root (3 for 1) is not seen; one that renames the old
    contracts is ``renamed_roots``'."""
    def share(by: float) -> float:
        return sum((exp, round(strike + by, 3), right) in ois for exp, strike, right in contracts) / len(contracts)

    if not contracts or not ois or (as_is := share(0.0)) == 1.0:
        return ois
    ours, theirs = {}, {}
    for low, keys in ((ours, contracts), (theirs, ois)):
        for exp, strike, right in keys:
            low[exp, right] = min(strike, low.get((exp, right), strike))
    gaps = Counter(by for g, low in ours.items() if g in theirs and (by := round(theirs[g] - low, 3)) > 0)
    fit, by = max(((share(by), by) for by, _ in gaps.most_common(3)), default=(0.0, 0.0))
    sure = as_is >= SHIFT_DOUBT
    if fit <= as_is or (sure and len(ois) > len(contracts)):         # the day after, the file holds both strike sets
        return ois
    exact = fit == 1.0 and len({exp for exp, _, _ in contracts}) > 1
    if len(contracts) < SHIFT_CONTRACTS or fit < SHIFT_FIT or (sure and not (exact and len(ois) == len(contracts))):
        return {}
    ladder = sorted({(exp, right, strike) for exp, strike, right in contracts})
    steps = {round(b[2] - a[2], 3) for a, b in itertools.pairwise(ladder) if a[:2] == b[:2]}
    beside = {round(by + s, 3) for step in steps for s in (step, -step)} | {b for b, _ in gaps.most_common(3)}
    if any(share(b) >= (fit if exact or b > by else SHIFT_DOUBT) for b in beside if b > 0 and b != by):
        return {}
    return {(exp, round(strike - by, 3), right): r for (exp, strike, right), r in ois.items()}


def renamed_roots(session: date) -> set[str]:
    """The roots whose open interest of ``session`` is their old contracts': on a split, a spin-off or a large payout those
    move to ``<ROOT>1`` (``<ROOT>2`` the next time), and the first session that lists new ones under ``<ROOT>`` still serves
    it the old list (#3227; TECL on 11 Dec 2026: 11,752 where the next session has 504). Seen by its non-zero rows, a copy of
    one such root's in the same answers: 7 to 24 Dec 2026 0.82 or more of them, at most half in every other such pair. The
    copy must be as large a part of that root too: a thin new root can hold a few equal rows by chance (#3403).
    shortcut: a ``<ROOT>1`` whose own answer comes late is not seen when the session is typed; type ``<ROOT>`` again with it
    if that ever happens."""
    held = _far_files(session, "oi")
    if held is None:
        return set()
    con = base.scratch_con()
    try:
        return {r[0] for r in con.execute(f"""
            WITH o AS MATERIALIZED (SELECT DISTINCT symbol, expiration, strike, "right" AS side, TRY_CAST(open_interest AS BIGINT) AS n
                       FROM read_csv({held}, all_varchar = true) WHERE TRY_CAST(open_interest AS BIGINT) > 0),
                 adjusted AS (SELECT * REPLACE (left(symbol, -1) AS symbol), symbol AS name FROM o
                              WHERE regexp_matches(symbol, '[1-9]$')),
                 total AS (SELECT symbol, count(*) AS held FROM o GROUP BY symbol)
            SELECT DISTINCT o.symbol FROM o JOIN adjusted a USING (symbol, expiration, strike, side, n)
                JOIN total ours ON ours.symbol = o.symbol JOIN total theirs ON theirs.symbol = a.name
            GROUP BY o.symbol, a.name, ours.held, theirs.held
            HAVING ours.held >= {RENAMED_ROWS} AND count(*) >= {RENAMED} * greatest(ours.held, theirs.held)""").fetchall()}
    finally:
        con.close()


# ── rows ──

def root_rows(session: date, root: str, answers: dict[str, list[dict]], cutoff: datetime,
              prov: dict, close: float | None = None, ticker: str | None = None) -> list[dict]:
    """One row per contract of one root, keyed on the quote and end-of-day answers. ``ticker`` is the root's name in the spine
    (``far.spine_names``), the root itself without one. The spot is ``close`` (the
    16:00 close the Alpaca chain read, when it has the name), else the median ``underlying_price`` (about 16:04:
    after a 16:01 report it is the price after the news, so the close is preferred)."""
    quotes, ois, eods = ({_key(r): r for r in answers.get(s, [])} for s in STEMS)
    keys = quotes.keys() | eods.keys()
    ois = on_own_strikes(keys, ois)
    cut = bool(quotes)                        # a served root: the quote at the cutoff; else the closing bid and ask
    spots = [x for x in (_pos(r.get("underlying_price")) for r in eods.values()) if x]
    spot = close or (statistics.median(spots) if spots else None)
    oi_date = thetadata_spx_chain.oi_date_of(session)
    ticker = ticker or alpaca_chain.spine_ticker(root)
    rows = []
    for key in sorted(keys):
        exp, strike, right = key
        q, o, e = quotes.get(key, {}), ois.get(key, {}), eods.get(key, {})
        expiry = date.fromisoformat(exp)
        bid, ask = (_pos(q.get("bid")), _pos(q.get("ask"))) if cut else (_pos(e.get("bid")), _pos(e.get("ask")))
        mid = alpaca_chain.mid(bid, ask)
        qt = ny_time(q.get("timestamp"))
        # The closing bid and ask carry no time of their own (the end-of-day row is dated, not timed): not stale
        # when there is a mid of the session's report.
        stale = mid is None or (cut and (qt is None or qt.date() != session
                                         or (cutoff - qt).total_seconds() > alpaca_chain.STALE_S))
        got, why = alpaca_chain.ours(spot, strike, expiry, right, mid, cutoff)
        src = "ours" if got else None
        td = thetadata_spx_chain.td_greeks(e)
        if got is None and mid is None and expiry > session and td["iv"] is not None:
            got, src = td, "thetadata"
        rows.append({
            "session_date": session, "root": root, "ticker": ticker,
            "contract": ibkr_spx_chain.occ_symbol(root, expiry.strftime("%Y%m%d"), right, strike),
            "expiry": expiry, "right": right, "strike": strike, "spot": spot,
            "bid": bid, "ask": ask, "bid_size": _num(q.get("bid_size")), "ask_size": _num(q.get("ask_size")),
            "mid": mid, "quote_kind": "cutoff" if cut else "close", "quote_cutoff": cutoff.isoformat(),
            "quote_time": q.get("timestamp"), "quote_stale": stale,
            "day_open": _pos(e.get("open")), "day_high": _pos(e.get("high")), "day_low": _pos(e.get("low")),
            "day_close": _pos(e.get("close")), "day_volume": _int(e.get("volume")) or 0,
            "day_trades": _int(e.get("count")) or 0, "eod_bid": _pos(e.get("bid")), "eod_ask": _pos(e.get("ask")),
            "open_interest": _int(o.get("open_interest")), "oi_date": oi_date,
            "iv": got and got["iv"], "delta": got and got["delta"], "gamma": got and got["gamma"],
            "greek_source": src, "greek_why": None if got else why,
            "td_iv": td["iv"], "td_delta": td["delta"], "td_gamma": td["gamma"],
            "td_underlying": _pos(e.get("underlying_price")), **prov})
    return rows


def _of_session(r: dict) -> bool:
    qt = ny_time(r.get("quote_time"))
    return qt is not None and qt.date() == r["session_date"]


def quote_rows(rows: list[dict]) -> list[dict]:
    """``option_quote`` rows of one root's chain rows: ``quote_at`` is the cutoff asked for (plan step 2.2), or NULL
    when the quote ThetaData holds at the cutoff is of an earlier day: the board's session filter drops it, as it
    drops such an Alpaca quote."""
    return [{"session_date": r["session_date"], "ticker": r["ticker"], "option_symbol": r["contract"],
             "expiry": r["expiry"], "strike": r["strike"], "option_type": "call" if r["right"] == "C" else "put",
             "bid": r["bid"], "ask": r["ask"], "quote_at": r["quote_cutoff"] if _of_session(r) else None,
             "quote_stale": r["quote_stale"],
             "last_price": r["day_close"], "volume": r["day_volume"], "open_interest": r["open_interest"],
             "oi_date": r["oi_date"], "spot": r["spot"], "quote_cutoff": r["quote_cutoff"], "iv": r["iv"],
             "delta": r["delta"], "gamma": r["gamma"],
             **{k: r[k] for k in ("source", "source_as_of", "fetched_at", "run_id", "observed")}}
            for r in rows]


IV_DAYS = 30                      # iv_daily's tenor, as IBKR's and UW's 30-day rows
IV_MIN_DTE = 2                    # a nearer expiry (0DTE, 1DTE) is left out of the 30-day curve
IV_REACH = 10                     # with no expiry on each side of 30 days, the nearest within this many days stands in


def atm_iv(group: list[dict]) -> float | None:
    """One expiry's at-the-money IV: the mean of our call and put IV at the strike nearest the spot that has both,
    else the one side's IV at the nearest strike that has one."""
    spot = group[0].get("spot")
    by: dict[float, dict[str, float]] = {}
    for r in group:
        if r.get("iv") and r.get("strike") is not None:
            by.setdefault(r["strike"], {})[r["right"]] = r["iv"]
    if not spot or not by:
        return None
    both = [k for k, v in by.items() if len(v) == 2]
    k = min(both or by, key=lambda k: (abs(k - spot), k))
    return sum(by[k].values()) / len(by[k])


def iv30(session: date, rows: list[dict]) -> float | None:
    """The 30-day IV of one root's contract rows: the at-the-money IV of the expiries on each side of 30 calendar
    days, interpolated in total variance (``sigma^2 T``, linear in ``T``); with none on one side, the nearest expiry
    within ``IV_REACH`` days of 30 stands in. None without one."""
    by: dict[date, list[dict]] = {}
    for r in rows:
        if (r["expiry"] - session).days >= IV_MIN_DTE:
            by.setdefault(r["expiry"], []).append(r)
    pts = sorted(((e - session).days, v) for e, g in by.items() if (v := atm_iv(g)))
    below = [p for p in pts if p[0] <= IV_DAYS]
    above = [p for p in pts if p[0] >= IV_DAYS]
    if below and above:
        (d1, v1), (d2, v2) = below[-1], above[0]
        if d1 == d2:
            return v1
        w = (d2 - IV_DAYS) / (d2 - d1)
        return ((w * v1 * v1 * d1 + (1 - w) * v2 * v2 * d2) / IV_DAYS) ** 0.5
    near = min(pts, key=lambda p: abs(p[0] - IV_DAYS), default=None)
    return near[1] if near and abs(near[0] - IV_DAYS) <= IV_REACH else None


# ── the dataset ──

def _quote_tickers(session: date) -> set[str] | None:
    """The distinct tickers of the session's ThetaData ``option_quote`` partition; None when it has none."""
    part = tables.partition_path(SOURCE, tables.OPTION_QUOTE.name, session)
    if not part.exists():
        return None
    con = base.scratch_con()
    try:
        return {str(r[0]) for r in con.execute(
            f"SELECT DISTINCT ticker FROM read_parquet({base.sql_path(part)}) WHERE ticker IS NOT NULL").fetchall()}
    finally:
        con.close()


def _derived_before(session: date) -> tuple[set[str], dict[str, tuple[date, str | None]]]:
    """The names the session's derived rows already hold: the list set (``option_daily``) and the reporters
    (``er_options``) with their report. Both empty on a first typing."""
    listed: set[str] = set()
    reports: dict[str, tuple[date, str | None]] = {}
    con = base.scratch_con()
    try:
        if (part := tables.partition_path(SOURCE, tables.OPTION_DAILY.name, session)).exists():
            listed = {r[0] for r in con.execute(
                f"SELECT DISTINCT ticker FROM read_parquet({base.sql_path(part)})").fetchall()}
        if (part := tables.partition_path(SOURCE, tables.ER_OPTIONS.name, session)).exists():
            reports = {t: (day, when) for t, day, when in con.execute(
                f"SELECT ticker, report_date, report_session FROM read_parquet({base.sql_path(part)})").fetchall()}
    finally:
        con.close()
    return listed, reports


def _derive(session: date, served: set[str]) -> list[Path] | None:
    """Derive the frozen UW tables of ``session`` for its served names; None when the job list cannot be read now
    (the session stays un-derived and the next pass tries again). A session derived again keeps every name it had:
    one that left the list, whose report moved or that never had a quote would keep its old rows (#2867)."""
    if tables.partition_path(tables.LIST_SOURCE, tables.OPTION_EOD.name, session).exists():
        return []                     # owner is per session: a UW session keeps all its UW rows (SPX, other names)
    from ... import read
    try:
        listed = set(names.list_names())
    except read.JobListUnreadable:
        return None
    held, held_reports = _derived_before(session)
    sets = {"list": (set(served) & listed | held) - {"SPX"}}
    reports = {**held_reports, **{t: v for t, v in names.coming_reports(session).items() if t in served}}
    return chain_derived.derive_session(session, sets, reports)


def _row_count(paths: list[Path]) -> int:
    """The rows the partitions ``paths`` hold."""
    if not paths:
        return 0
    con = base.scratch_con()
    try:
        return sum(int(con.execute(f"SELECT count(*) FROM read_parquet({base.sql_path(p)})").fetchone()[0])
                   for p in paths)
    finally:
        con.close()


class ThetaDataOptionChain:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables = OWNED                    # the contracts stay Parquet only; the Option watch + earnings names' quotes are served
    starts_by_hand = True
    long_read = True                  # about 660 calls an evening: a pass stages it under its own fetch lock

    def default_as_of(self) -> date:
        return calendar.latest_complete_session()

    # ── fetch ──
    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        state = ctx.pending.setdefault(NAME, {"stopped": None, "written": False, "calls": 0, "roots": 0})
        held = plan_path(as_of).exists() and not missing(as_of, base.read_raw_json(plan_path(as_of)))
        if not (done_path(as_of).exists() and held):  # a done session may still lack its stock closes (12 Dec 2026)
            if evening_open(as_of) or by_hand(as_of):
                self._evening(ctx, as_of, state)
            elif plan_path(as_of).exists():
                # Past the evening, nothing is asked; done once far_contracts of the session is (it may end later).
                self._close(ctx, as_of, base.read_raw_json(plan_path(as_of)), state)
            else:
                state["stopped"] = f"before {READ_FROM:%H:%M} New York on {as_of}: nothing asked"
                if not evening_over(as_of):           # still due tonight: the evening opens at READ_FROM
                    ctx.next_check_due = as_of.isoformat()
        if not done_path(as_of).exists() and (evening_open(as_of) or plan_path(as_of).exists()):
            ctx.next_check_due = as_of.isoformat()   # the next pass goes on where this one stopped
        root = base.raw_root() / "thetadata" / "option_chain"
        days = sorted(date.fromisoformat(p.parent.name) for p in root.glob("*/done.json.gz")) if root.exists() else []
        return [done_path(d) for d in days if needs_typing(d)]

    def _plan(self, ctx: base.RunContext, session: date, state: dict) -> dict | None:
        if plan_path(session).exists():
            return base.read_raw_json(plan_path(session))
        r = thetadata.get(ctx, "option/list/contracts/quote", {"date": session.strftime("%Y%m%d")})
        state["calls"] += 1
        roots = far.listed_roots(thetadata.rows(r))
        if not roots:
            return None
        from ... import read
        etfs = sorted({r["ticker"] for r in read.my_universe() if r.get("ticker")
                       and str(r.get("kind") or "").lower() == "etf"})
        base.write_raw(list_path(session), r.content)
        names, ticker_of = alpaca_chain.watch_earnings_served(session), far.spine_names(roots)
        plan = {"session_date": session.isoformat(), "roots": roots, "etfs": etfs,
                # avo 10 Dec 2026 23:32 "A", 11 Dec 08:26 "B": only the served roots are asked; the others read
                # thetadata/far_contracts' eod and open interest
                "quote_roots": [r for r in roots if ticker_of[r] in names]}
        base.write_raw_json(plan_path(session), plan)
        return plan

    def _evening(self, ctx: base.RunContext, session: date, state: dict) -> None:
        plan = self._plan(ctx, session, state)
        if plan is None:
            state["stopped"] = f"no contract list for {session} yet"
            return
        roots, etfs = plan["roots"], set(plan["etfs"])
        state["roots"] = len(roots)
        d = session.strftime("%Y%m%d")
        start = ctx.clock()
        lock = threading.Lock()
        # The workers share the run context: its counter is guarded here (as thetadata/far_contracts does).
        # shortcut: the client's circuit flag in ctx.pending is shared unguarded; a probe asked one call early or late
        # is the cost.
        count = ctx.count
        ctx.count = lambda *a, **k: _locked(lock, count, *a, **k)
        ctx.http                              # the client once, before the workers (it is made lazily)

        def one(job: tuple[str, str]) -> str | None:
            stem, root = job
            if ctx.clock() - start >= RUN_BUDGET_S:
                return "budget"
            path, params = STOCK if stem == "stock" else QUERY[stem]
            ask = ({"symbol": far.stock_symbol(ticker_of[root])} if stem == "stock"
                   else {"symbol": root, "expiration": "*"})
            try:
                got = thetadata.get(ctx, path, {**ask, **params(d, cutoff_of(session, root, etfs))})
            except base.SourceError as e:          # ProviderStop is no SourceError: it stops the pass
                base.write_raw_json(unanswered_path(session, stem, root), {"why": str(e), "run_id": ctx.run_id})
                return f"{stem} {root}: {e}"        # TooLarge included: the root stays open, counted, reported
            with lock:
                state["calls"] += 1
            # A served name's quote or greeks answered 472 (no data yet, or a late report): not an answer. No file is
            # kept, so the session stays open and the next pass asks again (plan step 0 "Done", G35).
            if stem in ("quote", "greeks") and (got.status_code == thetadata.NO_DATA or not got.content):
                base.write_raw_json(unanswered_path(session, stem, root), {"why": NO_ANSWER, "run_id": ctx.run_id})
                if stem == "greeks":
                    base.write_raw_json(greeks_472_path(session, root), {"at": time.time(), "run_id": ctx.run_id})
                return NO_ANSWER
            base.write_raw(answer_path(session, stem, root),
                           b"" if got.status_code == thetadata.NO_DATA else got.content)
            state["written"] = True
            return None

        jobs = missing(session, plan)
        ticker_of = far.spine_names({root for stem, root in jobs if stem == "stock"})
        try:
            with ThreadPoolExecutor(max_workers=WORKERS) as pool:
                errors = {job: e for job, e in zip(jobs, pool.map(one, jobs)) if e and e != "budget"}
            if 0 < len({r for _, r in errors}) <= GREEKS_NO_DATA_MAX:   # a few: once more, before they may be given up
                errors = thetadata.ask_again(ctx, one, errors)
        finally:
            ctx.count = count
        empty = [e for e in errors.values() if e == NO_ANSWER]
        failed = [e for e in errors.values() if e not in (NO_ANSWER, "budget")]
        if not self._close(ctx, session, plan, state):
            if empty:
                state["stopped"] += f"; {len(empty)} served answers with no data yet"
            if failed:
                state["stopped"] += f"; {len(failed)} failed (first: {failed[0]})"

    def _close(self, ctx: base.RunContext, session: date, plan: dict, state: dict) -> bool:
        """Write ``done`` when every served answer is held and far_contracts of the session is done."""
        left = missing(session, plan)
        lost: list[list[str]] = []
        if (left and evening_over(session) and far.done_path(session).exists()
                and all(_given_up(session, stem, r) for stem, r in left)):
            gone = sorted({r for _, r in left})
            if len(gone) > GREEKS_NO_DATA_MAX:
                ctx.notes.append(f"{NAME} {session}: {len(gone)} roots gave no answer, over {GREEKS_NO_DATA_MAX}: "
                                 "the session stays open")
            else:
                for stem, r in left:
                    mark = unanswered_path(session, stem, r)
                    lost.append([r, stem, base.read_raw_json(mark)["why"] if mark.exists() else NO_ANSWER])
                    base.write_raw(answer_path(session, stem, r), b"")
                ctx.notes.append(f"{NAME} {session}: kept as no data after the evening: "
                                 f"{', '.join(f'{r} {stem}' for r, stem, _ in lost)}")
                left = []
        why = [f"{len(left)} answers left for the next pass"] if left else []
        if not far.done_path(session).exists():
            why.append(f"waits for {far.NAME} of {session}")
        if why:
            state["stopped"] = "; ".join(why)
            return False
        base.write_raw_json(done_path(session), {"session_date": session.isoformat(), "done_at": time.time(),
                                                 "roots": len(plan["roots"]), "unanswered": lost,
                                                 "run_id": ctx.run_id})
        return True

    # ── type ──
    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out: list[Path] = []
        for session in sorted({date.fromisoformat(p.parent.name) for p in raws}):
            if not done_path(session).exists():
                continue                      # the completeness gate: nothing of a partial night is typed
            typed = base.read_raw_json(typed_path(session)) if typed_path(session).exists() else None
            if typed is not None and {"liquidity", "iv"} <= set(typed) and "derived" not in typed:
                served = _quote_tickers(session)
                if served is None:
                    served = alpaca_chain.watch_earnings_served(session)
                if not served:
                    continue
                derived_paths = _derive(session, served)
                if derived_paths is None:
                    continue
                out += derived_paths
                base.write_raw_json(typed_path(session), {**typed, "derived": _row_count(derived_paths)})
                continue
            # Typed already and only late answers are new: those roots alone, so no stored row changes (#3161).
            late_only = (typed is not None and {"liquidity", "iv", "derived"} <= set(typed)
                         and late_pending(session, typed))
            before = typed if late_only else {}
            late = late_count(session)
            plan = base.read_raw_json(plan_path(session))
            etfs = set(plan["etfs"])
            # A session typed again serves the names it had, no fewer and no more (#2867: 24 Dec 2026): the watch list
            # and the reports move on, a name left out would keep its old rows, and one added since was never asked
            # for its cutoff quote.
            served = _quote_tickers(session) or alpaca_chain.watch_earnings_served(session)
            if not served:
                continue                      # the watch list is unreadable: typed on a later pass, not marked
            a_plan = alpaca_chain.read_plan(session)
            closes = alpaca_chain.spot_closes(session, a_plan) if a_plan else {}
            prov = {"source": ROW_SOURCE, "source_as_of": session, "fetched_at": time.time(),
                    "run_id": ctx.run_id, "observed": True}
            quotes: list[dict] = []
            sums: list[dict] = []
            ivs: list[dict] = []
            contracts, no_oi = 0, set(before.get("no_oi") or ()) if late_only else set()
            quoted = set(plan.get("quote_roots") or ())
            ticker_of = far.spine_names({*plan["roots"], *quoted})

            renamed = renamed_roots(session)

            def typed(root: str, answers: dict[str, list[dict]]) -> None:
                nonlocal contracts
                if root in renamed:
                    answers = {**answers, "oi": []}         # not surely its own: empty, not a guess
                ticker = ticker_of.get(root)            # None: a root of far_contracts that the plan's list does not hold
                close = (closes.get(alpaca_chain.alpaca_symbol(ticker or alpaca_chain.spine_ticker(root)))
                         or (None if root in quoted else stock_close(session, root)))
                rows = root_rows(session, root, answers, cutoff_of(session, root, etfs), prov, close, ticker)
                if not rows:
                    return
                contracts += len(rows)
                bare = any(r["day_volume"] for r in rows) and all(r["open_interest"] is None for r in rows)
                (no_oi.add if bare else no_oi.discard)(root)
                out.append(base.upsert_partition(rows, THETADATA_OPTION_CHAIN.schema,
                                                 list(THETADATA_OPTION_CHAIN.key), parquet_path(session, root)))
                sums.extend(alpaca_chain.expiry_rows(rows))   # Earnings Radar's gate (avo 12 Dec 2026 22:47)
                if (v := iv30(session, rows)) is not None:     # IV30 and IV rank (#2019; avo 13 Dec 2026 00:22)
                    ivs.append({"session_date": session, "ticker": rows[0]["ticker"], "days": IV_DAYS,
                                "volatility": v, "implied_move_perc": None, "percentile": None, **prov})
                # A served root whose cutoff quote never came delivers none: ``lacking`` when Alpaca has it.
                if rows[0]["ticker"] in served and (root not in quoted or answers["quote"]):
                    quotes.extend(quote_rows(rows))

            for root in () if late_only else sorted(quoted):
                typed(root, {s: [r for r in _csv(answer_path(session, s, root)) if r.get("symbol")] for s in STEMS})
            for root, answers in far_answers(session, late_only):
                if root not in quoted:
                    typed(root, answers)
            if sums:
                out += tables.upsert(SOURCE, tables.OPTION_EXPIRY_LIQUIDITY, sums)
            if ivs:
                out += tables.upsert(SOURCE, tables.IV_DAILY, ivs)
            if late_only:                     # option_quote and the derived tables stay as the evening left them
                base.write_raw_json(typed_path(session), {
                    **before, "late": late, "late_contracts": contracts, "no_oi": sorted(no_oi),
                    "liquidity": _row_count([tables.partition_path(SOURCE, tables.OPTION_EXPIRY_LIQUIDITY.name, session)]),
                    "iv": _row_count([tables.partition_path(SOURCE, tables.IV_DAILY.name, session)])})
                continue
            # A served name Alpaca holds and ThetaData does not (a root spelled otherwise) would vanish from the
            # session, which the owner order serves from ThetaData alone: then the session stays Alpaca's.
            con = base.scratch_con()
            try:
                lacking = sorted(alpaca_chain._quote_tickers(session, con) - {q["ticker"] for q in quotes})
            finally:
                con.close()
            if lacking:
                ctx.notes.append(f"{NAME} {session}: option_quote left to Alpaca, ThetaData lacks {len(lacking)} "
                                 f"watch + earnings names ({', '.join(lacking[:10])})")
            elif quotes:
                out += tables.upsert(SOURCE, tables.OPTION_QUOTE, quotes)
            derived_paths = _derive(session, served)
            out += derived_paths or []
            base.write_raw_json(typed_path(session), {"typed_at": time.time(), "contracts": contracts, "no_oi": sorted(no_oi),
                                                      "liquidity": len(sums), "iv": len(ivs),
                                                      **({} if derived_paths is None else
                                                         {"derived": _row_count(derived_paths)}),
                                                      "quote_rows": 0 if lacking else len(quotes), "late": late,
                                                      "lacking": lacking, "run_id": ctx.run_id})
        return out

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        """A Fetch with a date range asks each past session of it now, not only on its evening (avo 12 Dec 2026
        21:17 Amsterdam, "Evet": the Friday session the evening missed). Measured 12 Dec 20:57: the Terminal still
        answered 11 Dec's at_time/quote, greeks/eod and open_interest (200). A session marked so is resumed by the
        later daily passes (``by_hand``) until it is done; a served root's empty answer is asked again as on its
        evening, except a greeks/eod that answered 472, which the same pass keeps as no data (``_close``). The range's
        ``thetadata/far_contracts`` sessions that are not done are asked first (#2573), about 10,000 calls each; a
        provider stop there ends the run before any session of this one is asked."""
        state = ctx.pending.setdefault(NAME, {"stopped": None, "written": False, "calls": 0, "roots": 0})
        # A session closes only once far_contracts of it is done: ask its past sessions first, so one command
        # closes the range (#2573).
        far.DATASET.backfill(ctx, start, end)
        day, asked = start or end, []
        while day <= end:
            if calendar.is_trading_day(day) and not done_path(day).exists():
                if not evening_over(day):
                    ctx.notes.append(f"{day}: its evening is not over; the evening pass asks it")
                else:
                    if not by_hand(day):
                        base.write_raw_json(by_hand_path(day), {"session_date": day.isoformat(),
                                                                "at": time.time(), "run_id": ctx.run_id})
                    state["stopped"] = None
                    self._evening(ctx, day, state)
                    asked.append(day)
                    if state.get("stopped"):
                        ctx.notes.append(f"{day}: {state['stopped']}")
                        ctx.next_check_due = day.isoformat()
            day += timedelta(days=1)
        self.to_parquet_all(ctx, [done_path(d) for d in asked if done_path(d).exists()])

    # ── build and check ──
    def dirty(self, ctx: base.RunContext):
        from .. import dirty
        return dirty.keyed(ctx, self, "date")

    def full_rebuild_reason(self, ctx: base.RunContext) -> str | None:
        return tables.full_rebuild_reason(ctx)

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        # alpaca/option_chain builds option_quote from both sources' Parquet (as ibkr/spx_chain beside thetadata's)
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        as_of = ctx.as_of or self.default_as_of()
        state = ctx.pending.get(NAME) or {}
        note = [evening_report(as_of), agreement(con, as_of)]
        if state.get("stopped"):
            note.append(f"stopped: {state['stopped']}")
        done = done_path(as_of).exists()
        dropped = names_dropped() + unanswered()
        ops.sync_issues(NAME, [ISSUE, UNANSWERED], dropped, run_id=ctx.run_id)
        note += [detail for _, _, detail in dropped]
        return {"dataset": NAME, "result": "changed" if state.get("written") else "unchanged",
                "source_as_of": as_of.isoformat(), "rows": None, "added": state.get("calls", 0), "removed": 0,
                "coverage": 1.0 if done else None,
                "next_check_due": base.next_due(as_of) if done else as_of.isoformat(), "note": "; ".join(note)}


def evening_report(session: date) -> str:
    """Roots, answers, contracts typed and the option_quote rows, from the session's raw files."""
    if not plan_path(session).exists():
        return f"{session}: not started"
    plan = base.read_raw_json(plan_path(session))
    left = len(missing(session, plan))
    typed = base.read_raw_json(typed_path(session)) if typed_path(session).exists() else {}
    return (f"{session}: roots {len(plan['roots']):,}, answers left {left:,}"
            + (f", contracts {typed['contracts']:,}, option_quote rows {typed['quote_rows']:,}" if typed else "")
            + (f", traded roots without open interest {len(typed['no_oi']):,}" if typed.get("no_oi") else "")      # #3211
            + (" (done)" if done_path(session).exists() else ""))


def names_dropped() -> list[tuple[str, str, str]]:
    """``(kind, session, detail)`` per typed session that holds fewer IV names than ``NAMES_KEPT_MIN`` of the session
    before it: every session, so an issue closes only when the names are back."""
    root = base.raw_root() / "thetadata" / "option_chain"
    held = [(p.parent.name, base.read_raw_json(p).get("iv"))
            for p in sorted(root.glob("*/typed.json.gz"))]
    return [(ISSUE, day, f"{day}: {n:,} names with an IV, {before:,} on {prev}")
            for (prev, before), (day, n) in zip(held, held[1:]) if before and n is not None and n < NAMES_KEPT_MIN * before]


def unanswered() -> list[tuple[str, str, str]]:
    """``(kind, key, detail)`` per answer a done session ended without, until its file holds one."""
    root = base.raw_root() / "thetadata" / "option_chain"
    return [(UNANSWERED, f"{p.parent.name} {name} {stem}",
             f"{p.parent.name}: {name} gave no {stem} answer ({why}); the session ended without it")
            for p in sorted(root.glob("*/done.json.gz"))
            for name, stem, why in base.read_raw_json(p).get("unanswered") or ()
            if not _has_rows(answer_path(date.fromisoformat(p.parent.name), stem, name))]


def agreement(con: duckdb.DuckDBPyConnection, session: date) -> str:
    """ThetaData against Alpaca on the Option watch + earnings names of one session (plan step 2.4: shares, no target yet): the
    contracts both hold, and among them the shares with equal open interest, a bid and ask within 5 % of each other's
    mid, and an equal day volume. Read from the two Parquet folders, not the served table (the owner order serves
    only one of them)."""
    a = [p for p in [tables.partition_path(alpaca_chain.SOURCE, "option_quote", session)] if p.exists()]
    t = [p for p in [tables.partition_path(SOURCE, "option_quote", session)] if p.exists()]
    if not a or not t:
        return f"{session}: no comparison (alpaca {'yes' if a else 'no'}, thetadata {'yes' if t else 'no'})"
    both, a_n, t_n, oi_eq, q_close, v_eq = con.execute(
        f"WITH a AS (SELECT * FROM read_parquet({base.sql_path(a[0])})), "
        f"t AS (SELECT * FROM read_parquet({base.sql_path(t[0])})) "
        "SELECT count(*), (SELECT count(*) FROM a), (SELECT count(*) FROM t), "
        "count(*) FILTER (WHERE a.open_interest = t.open_interest AND a.oi_date = t.oi_date), "
        "count(*) FILTER (WHERE a.bid > 0 AND t.bid > 0 AND a.ask > 0 AND t.ask > 0 "
        "  AND abs((a.bid + a.ask) - (t.bid + t.ask)) <= 0.05 * (t.bid + t.ask)), "
        "count(*) FILTER (WHERE a.volume = t.volume) "
        "FROM a JOIN t USING (option_symbol)").fetchone()

    def share(k: int) -> str:
        return f"{100 * k / both:.1f} %" if both else "-"
    return (f"vs alpaca: contracts alpaca {a_n:,}, thetadata {t_n:,}, both {both:,}; OI equal {share(oi_eq)}, "
            f"mid within 5 % {share(q_close)}, volume equal {share(v_eq)}")


def _locked(lock: threading.Lock, fn, *a, **k):
    with lock:
        return fn(*a, **k)


DATASET = ThetaDataOptionChain()
