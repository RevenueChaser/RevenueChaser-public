"""The shared skeleton of the Swing and Fundamentals scans (#147, 27-3a; U20).

Both boards ran the same ``run_scan`` body, copied: load the stored universe, drop the identity master's excluded
types (R5), prefilter on D04's quotes, score every kept ticker on a thread pool (no shortlist cap since C12, #383 R3:
the whole screenable universe), build the payload, and persist on a Fetch. ``run_screen`` is that body once; what differs per board stays in the
board's package and is passed in: ``compute_row``, ``build_payload`` and ``persist`` (and the board's own report
and score tables).

``prefilter`` and ``spy_summary`` are the two helpers that were identical in both pipelines. ``prefilter`` is the one
hook for the quote-level hygiene rule (7-A: price and dollar volume on D04, #383 R3 C12); the thresholds come from the
board's config, which holds the same values in both boards today. ``load_bars`` is a scored name's D01 bars (levels
nominal, returns adjusted), read for a chunk of names at a time in a scan (``load_bars_many``); a name with no bar of
SPY's newest D01 session drops as ``stale_bars`` (#434 review S1, S3). ``funnel_steps`` is the payload's
``funnel_steps`` (C16): where every stored name went.

``load_spy`` is the SPY baseline of both boards: D01 when it holds the latest complete session, else the board's old
read (U1, #402).

A Refresh (``no_fetch=True``) scores nothing (K4, #383 R1): ``stored_payload`` returns the board the last Fetch
built (its history header's payload, or the saved board JSON when that is newer), so the board shows what that Fetch
showed.

Behaviour is unchanged except U5 (``core/tests/test_screen_parity_147.py`` pins that against a golden captured before
the refactor): a ticker whose row raises is counted as ``compute_error`` and the scan carries on, instead of the whole
scan dying on the first unguarded ``f.result()``.
"""
from __future__ import annotations

import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pandas as pd

from revenuechaser.core import calendar, earnings_dates, fiscal_year, funnel, job_control, ledger, price_hygiene
from revenuechaser.core import universe as _universe
from revenuechaser.core.config import to_float
from revenuechaser.core.gics_map import UNCLASSIFIED
from revenuechaser.core.scan_quality import DROP_LABELS, count_drops, no_data_payload
from revenuechaser.rcdata import opens  # #566: pooled reads count for this run

logger = logging.getLogger(__name__)

WORKERS = 8


PREFILTER_REASONS = ("no_quote", "low_price", "low_dollar_volume")


@dataclass
class Prefiltered:
    """What the prefilter kept, and the tickers it dropped per reason (``PREFILTER_REASONS``, in input order).

    ``quote_session`` is the newest session of the quotes it read; ``older_quotes`` counts the names whose quote is
    from an earlier session (U9: the board says which session its prefilter saw). ``no_volume`` lists the kept names
    with no average volume anywhere in D04, which the dollar-volume rule could not test (S4, #434 review). ``cfg`` is
    the thresholds it dropped on, so the funnel names those and not the board's defaults (Swing review finding 1).
    """
    kept: list[dict]
    drops: dict[str, list[str]] = field(default_factory=dict)
    quote_session: date | None = None
    older_quotes: int = 0
    no_volume: list[str] = field(default_factory=list)
    cfg: Any = None

    @property
    def dropped(self) -> int:
        return sum(len(v) for v in self.drops.values())


def prefilter(rows: list[dict], cfg: Any, quotes: dict[str, dict] | None = None) -> Prefiltered:
    """The 7-A prefilter (avo 2026-10-02; #383 R3 C12): price and dollar volume only.

    The inputs are the prices store's (``rcdata.read.latest_volume``: each name's newest close and its average daily
    volume; the old D04 quote table went with the old store, #860), not the universe row's screener quote; ``quotes`` stands in for that read in tests. A name drops as ``no_quote`` with no
    D04 price, ``low_price`` under ``cfg.MIN_PRICE``, ``low_dollar_volume`` when price times the average daily volume
    is under ``cfg.MIN_DOLLAR_VOLUME``. The volume is the average over the name's last ``read.VOLUME_SESSIONS`` bars
    that have one, on today's share basis; a name with none anywhere is kept, since its price passed, and listed in
    ``no_volume`` so the board counts it (S4, #434 review). The trend rules (52-week distance, above the 50-day average) are gone: the gates test them on fresh bars.
    """
    if quotes is None:
        from revenuechaser.rcdata import read as _read
        quotes = _read.latest_volume([r.get("ticker") for r in rows])
    kept: list[dict] = []
    drops: dict[str, list[str]] = {}
    no_volume: list[str] = []
    sessions: list[date] = []
    for r in rows:
        q = quotes.get(r.get("ticker")) or {}
        if q.get("session_date") is not None:
            sessions.append(q["session_date"])
        price = to_float(q.get("price"))
        volume = to_float(q.get("avg_volume"))
        if price is None:
            reason = "no_quote"
        elif price < cfg.MIN_PRICE:
            reason = "low_price"
        elif volume and price * volume < cfg.MIN_DOLLAR_VOLUME:
            reason = "low_dollar_volume"
        else:
            kept.append(r)
            if not volume:
                no_volume.append(r.get("ticker"))
            continue
        drops.setdefault(reason, []).append(r.get("ticker"))
    newest = max(sessions) if sessions else None
    return Prefiltered(kept, drops, newest, sum(1 for d in sessions if d < newest) if newest else 0, no_volume,
                       SimpleNamespace(MIN_PRICE=cfg.MIN_PRICE, MIN_DOLLAR_VOLUME=cfg.MIN_DOLLAR_VOLUME))


def spy_summary(spy_df) -> dict:
    """SPY price, 200-day average, 3-month return and the regime they give.

    Price and average are levels: closes as traded, splits applied, dividends not (``Level``; D3, as each name's own
    averages). The return counts dividends (``Close``). On dividend-adjusted closes the average is too low and the
    regime leans to RISK-ON (#3022). A frame without ``Level`` gives both from ``Close``.

    No usable SPY trend means no regime (``None``), never a made-up RISK-ON (#145 U6).
    """
    out = {"regime": None, "spy_price": None, "spy_sma200": None, "spy_3m_return": None}
    if spy_df is None or spy_df.empty:
        return out
    close = spy_df["Close"]
    level = spy_df["Level"] if "Level" in spy_df else close
    price = to_float(level.iloc[-1])
    sma200 = to_float(level.rolling(200).mean().iloc[-1]) if len(level) >= 200 else None
    spy_3m = to_float(close.iloc[-1] / close.iloc[-64] - 1.0) if len(close) >= 64 else None
    out["spy_price"] = round(price, 2) if price is not None else None
    out["spy_sma200"] = round(sma200, 2) if sma200 is not None else None
    out["spy_3m_return"] = round(spy_3m, 4) if spy_3m is not None else None
    if price is not None and sma200 is not None:
        out["regime"] = "RISK-ON" if price > sma200 else "RISK-OFF"
    return out


SPY_BASELINE_DAYS = 730          # the window of the old read (``load_ohlc``: yfinance ``period="2y"``)


def _spy_frame(session: date) -> pd.DataFrame:
    """SPY's D01 bars over the last ``SPY_BASELINE_DAYS``: the split- and dividend-adjusted series, which RS and the
    returns read, plus ``Level``, the close without dividends, for price against average (``spy_summary``)."""
    from revenuechaser.core import prices
    both = prices.daily_bars_bases(["SPY"], start=session - timedelta(days=SPY_BASELINE_DAYS))
    frame = _ohlcv(both["adjusted"])
    if not frame.empty:
        frame["Level"] = _ohlcv(both["nominal"])["Close"]
    return frame


def load_spy(now=None):
    """SPY's daily bars, the Swing and Fundamentals baseline (U1, #402; K8b's SPY part).

    D01 (the prices store) when its SPY bar of the latest complete session is complete: the test the freeze anchor
    uses (``ledger.d01_has_session``), so the baseline and the anchor agree. The series is ``_spy_frame``'s.
    Otherwise an empty frame marked ``fetch_failed``: the old ``swing_ohlc`` fallback went with raw.duckdb (#860).
    """
    try:
        session = calendar.latest_complete_session(now)
        if ledger.d01_has_session(session, "SPY"):
            frame = _spy_frame(session)
            if not frame.empty:
                logger.info("SPY baseline: D01 through %s (%d bars)", session, len(frame))
                return frame
        logger.warning("SPY baseline: D01 has no complete %s bar", session)
    except Exception as exc:  # noqa: BLE001 - a missing baseline is an empty frame, never a failed scan
        logger.warning("SPY baseline: D01 could not be read (%s)", exc)
    empty = pd.DataFrame()
    empty.attrs["fetch_failed"] = True
    return empty


def load_spy_newest(now=None):
    """``load_spy``, else SPY's newest stored session (avo L1, 18 Nov 2026, Fundamentals only): when D01 lacks the
    latest complete session, RS is scored as of the newest SPY bar it holds and the frame is marked
    ``attrs["behind"]`` with that day, so the board says "prices behind". The freeze anchor is not moved: the ledger
    still refuses on the calendar session."""
    frame = load_spy(now)
    if not frame.empty:
        return frame
    try:
        session = calendar.latest_complete_session(now)
        newest = _spy_frame(session)
        newest = newest[newest.index.date <= session] if not newest.empty else newest
        if not newest.empty:
            newest.attrs["behind"] = newest.index[-1].date().isoformat()
            logger.warning("SPY baseline: scored as of SPY's newest stored session %s", newest.attrs["behind"])
            return newest
    except Exception as exc:  # noqa: BLE001 - as load_spy: a missing baseline is an empty frame
        logger.warning("SPY baseline: D01 could not be read (%s)", exc)
    return frame


def _ohlcv(bars: pd.DataFrame) -> pd.DataFrame:
    """D01 rows as a date-indexed Open/High/Low/Close/Volume frame, marked ``attrs["source"] = "d01"``."""
    if bars is None or bars.empty:
        return pd.DataFrame()
    frame = pd.DataFrame({"Open": bars["open"].to_numpy(), "High": bars["high"].to_numpy(),
                          "Low": bars["low"].to_numpy(), "Close": bars["close"].to_numpy(),
                          "Volume": bars["volume"].to_numpy()},
                         index=pd.DatetimeIndex(bars["session_date"]))
    frame = frame.apply(pd.to_numeric, errors="coerce").dropna(subset=["Close"])
    frame.attrs["source"] = "d01"
    return frame


BAR_DAYS = SPY_BASELINE_DAYS     # a scored name's window: the old read's two years, as for SPY
BARS_CHUNK = 200                 # names per D01 read in a scan (S3, #434 review): one bars and one actions query each

_PRELOADED = threading.local()   # the scan's preloaded bars of the name a pool thread is scoring (``_score``)


def _split_bars(frame: pd.DataFrame, ticker: str, session: date) -> pd.DataFrame:
    """One ticker's rows of a ``daily_bars`` frame in the ``load_ohlc`` shape, ``attrs["stale"]`` set."""
    rows = frame[frame["ticker"] == ticker] if not frame.empty else frame
    if not rows.empty and rows["session_date"].duplicated().any():
        # One bar a session: the price checks and the indicators index by day. The store held two rows a day of
        # WQEY for 44 sessions (wrds/compustat and yfinance/bars, 14 Dec 2026, #2213), and the Fundamentals Fetch
        # failed on them. The WRDS row stands (the store's truth for prices), else the first in read order; the
        # choice reads the row's source, so the nominal and the adjusted frame keep the same vendor's bar.
        logger.warning("%s: %d duplicate session(s) in the D01 bars; one row a day kept, WRDS first", ticker,
                       int(rows["session_date"].duplicated().sum()))
        rank = (~rows["source"].astype(str).str.startswith("wrds/")).astype(int) if "source" in rows else 0
        rows = (rows.assign(_rank=rank).sort_values(["session_date", "_rank"], kind="stable")
                .drop_duplicates("session_date", keep="first").drop(columns="_rank"))
    one = _ohlcv(rows) if not rows.empty else pd.DataFrame()
    if not one.empty:
        # Never a bar after the session (Swing review F17); trimmed here, not with ``end=``, which costs a third read
        # per chunk. SPY needs none: ``d01_has_session`` refuses a later bar.
        one = one[one.index.date <= session]
    if not one.empty:
        one.attrs["stale"] = bool(one.index[-1].date() < session)
    return one


def load_bars_many(tickers, now=None) -> dict[str, tuple[pd.DataFrame, pd.DataFrame]]:
    """``{ticker: (nominal, adjusted)}`` for many names from one D01 read (S3, #434 review), each pair equal to
    ``load_bars(ticker)``. A name D01 has no bar of in the window gets two empty frames."""
    from revenuechaser.core import prices
    names = list(dict.fromkeys(str(t).strip().upper() for t in tickers if t))
    session = calendar.latest_complete_session(now)
    both = prices.daily_bars_bases(names, start=session - timedelta(days=BAR_DAYS))
    return {t: (_split_bars(both["nominal"], t, session), _split_bars(both["adjusted"], t, session))
            for t in names}


def load_bars(ticker: str, now=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One scored name's D01 bars (#383 R3 C12, D3): ``(nominal, adjusted)`` frames in the ``load_ohlc`` shape.

    Both cover the last ``BAR_DAYS`` before the latest complete session (``prices.daily_bars`` windowed read, K8a).
    The nominal frame gives the levels and the adjusted one the returns (``compute_indicators(returns_df=)``).
    ``nominal.attrs["stale"]`` is true when the last bar is before that session. Store only: no ``swing_ohlc`` read
    or write, no yfinance call. An empty nominal frame means D01 holds no bar of the name in the window. Inside a
    scan the pair comes from the chunk ``run_screen`` read for this name (``load_bars_many``), with no store read.
    """
    pre = getattr(_PRELOADED, "bars", None)
    if pre is not None and pre[0] == str(ticker).strip().upper():
        return pre[1]
    return load_bars_many([ticker], now).get(str(ticker).strip().upper(), (pd.DataFrame(), pd.DataFrame()))


STALE_DROP_MAX_SHARE = 0.05      # at most this share of the scored names drops as ``stale_bars`` (S1, #434 review)
STALE_HARD_SESSIONS = 5          # more than this many sessions behind the reference always drops (#2265 IN2-F5)
STALE_HARD_MAX_SHARE = STALE_DROP_MAX_SHARE   # ... unless more than that: an outage, none drops and the freeze refuses
#   (measured 13 Dec 2026: 236 of 9230 names with a bar in the last year, 2.6 %, had none in the week before)


def _last_sessions(tickers) -> dict[str, date]:
    """``rcdata.read.last_sessions``, with ``{}`` for a store that cannot be read.

    Not ``ledger.d01_last_bars``: the view it reads takes 14 s and 1.4 GB for one name or for all (#2943).
    """
    from revenuechaser.rcdata import read
    try:
        return read.last_sessions(tickers)
    except Exception as exc:  # noqa: BLE001 - as in d01_last_bars: no prices is no date, never a failed Fetch
        logger.warning("the newest stored sessions could not be read (%s)", exc)
        return {}


def stale_names(tickers, reference: date | None) -> set[str]:
    """The names whose newest stored session with a close is before ``reference`` (SPY's newest session): one store read.

    A name more than ``STALE_HARD_SESSIONS`` sessions behind ``reference`` always drops as ``stale_bars``: a real
    data gap, never a few halted names (#2265 IN2-F5). The rest (soft-stale) drop only while they are a few
    (``STALE_DROP_MAX_SHARE`` of ``tickers``): a halt or a Daily Bars ``failed_both`` name, which would otherwise
    become a pick that refuses the whole board's freeze. More soft-stale names than that is a Daily Bars failure,
    not a few gaps: only the hard-stale names drop, the rest are scored as before (marked stale) and the freeze
    refuses the day, so a failed nightly job never empties the board. ``set()`` with no reference.
    """
    if reference is None:
        return set()
    names = [str(t).strip().upper() for t in tickers if t]
    last = _last_sessions(names)
    from revenuechaser.rcdata.needs.serve import lag_sessions   # lazy: the needs layer is not needed at import

    lag_by_day: dict[date, int] = {}
    stale: set[str] = set()
    hard: set[str] = set()
    for t in names:
        if t not in last or last[t] >= reference:
            continue
        stale.add(t)
        last_day = last[t]
        lag = lag_by_day.get(last_day)
        if lag is None:
            try:
                lag = lag_sessions(last_day, reference)
            except Exception:  # noqa: BLE001 - an unreadable day or calendar never fails the Fetch
                lag = 0                     # an unreadable day is never proof of a long gap: soft at most
            lag_by_day[last_day] = lag
        if lag > STALE_HARD_SESSIONS:
            hard.add(t)
    if len(hard) > STALE_HARD_MAX_SHARE * len(names):
        logger.warning("%d of %d names are more than %d sessions behind %s: a Daily Bars outage, not dead names; "
                       "none drops and the freeze refuses the day", len(hard), len(names), STALE_HARD_SESSIONS, reference)
        return set()
    soft = stale - hard
    if len(soft) > STALE_DROP_MAX_SHARE * len(names):
        logger.warning("%d of %d names have no recent D01 bar of %s: a Daily Bars failure, not a few gaps; "
                       "only the %d more than %d sessions behind drop, the rest are scored as stale",
                       len(soft), len(names), reference, len(hard), STALE_HARD_SESSIONS)
        return hard
    return stale


def bars_reference_session() -> date | None:
    """SPY's newest stored session with a close: the session every scored name must have a bar of (S1, #434 review).

    ``None`` when the prices store holds no SPY bar or cannot be read: then no name drops as ``stale_bars`` (the
    freeze's SPY anchor decides that day). A SPY row without a close is no session, as in the bar reads.
    """
    return _last_sessions(["SPY"]).get("SPY")


def _score(compute_row: Callable[..., dict | None], ticker: str, bars, *args):
    """``compute_row(*args)`` on a pool thread with ``ticker``'s preloaded ``bars`` served to ``load_bars``."""
    _PRELOADED.bars = (ticker, bars) if bars is not None else None
    try:
        return compute_row(*args)
    finally:
        _PRELOADED.bars = None


def stored_payload(*, board: str, refreshed_by: str, build_payload: Callable[..., dict],
                   load_universe: Callable[..., tuple[list[dict], dict]], history_board: str | None = None,
                   saved: Path | None = None) -> dict:
    """What a Refresh shows (K4, #383 R1): the board the last Fetch built, never a re-score.

    The board's saved JSON (``saved``, written by every render); the last history header's payload that could also
    hold it went with the old history file (#860), so ``history_board`` is ignored. A saved board that is empty or the
    demo fixture never counts. Without one, the board's no-data message: no stored universe, or a universe with no
    stored scan. No ``compute_row``, no pool, no network, no write.
    """
    shown = None
    if saved is not None:
        try:
            shown = json.loads(Path(saved).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            shown = None
        if not isinstance(shown, dict) or shown.get("no_data") or shown.get("is_fixture"):
            shown = None
    if shown is not None:
        return shown
    rows, _ = load_universe(refreshed_by=refreshed_by, refresh=False, no_fetch=True)
    reason = "no_scan_stored" if rows else "no_universe_stored"
    logger.info("%s: Refresh has no stored scan to show (%s)", board, reason)
    return no_data_payload(build_payload([], run_stats={}), reason)


# The funnel's typed drops after the excluded types (C16, #383 R3), in the order a name can leave: the prefilter's on
# D04, then the scorer's on D01 and EDGAR. ``(key, label, by design)``: a by-design drop is a board rule; the rest are
# data gaps that need a look. A scorer reason not listed here still gets its own step (``DROP_LABELS``' text).
def _drop_steps(cfg: Any, floors: Any = None) -> tuple[tuple[str, str, bool], ...]:
    """``floors`` (the thresholds the prefilter used, Swing review 1) names the price and volume floors; ``cfg`` (the
    board's config) the rest. Fundamentals' sector and stale-annual gates are board rules (review N3); its Rule of 40
    barrier stays a data gap, because the code drops an implausible figure as a data problem, not as a pick rule."""
    floors = floors or cfg
    sectors = ", ".join(getattr(cfg, "EXCLUDED_SECTORS", None) or ())
    barrier = getattr(cfg, "RO40_BARRIER", None)
    span = getattr(cfg, "BAR_SPAN_MAX_DAYS", None)
    return (
        # #116 D: the three are a LIQUIDITY prefilter and the printed text says so, distinct from the hygiene
        # drops under them. The keys are stored in payloads and never change.
        ("no_quote", "Liquidity prefilter: no stored daily price (D01) to prefilter on", False),
        ("low_price", f"Liquidity prefilter: price under ${floors.MIN_PRICE:,.2f}", True),
        ("low_dollar_volume",
         f"Liquidity prefilter: average daily dollar volume under ${floors.MIN_DOLLAR_VOLUME:,.0f}", True),
        # #116 C: one step per price-hygiene reason, in ``price_hygiene.REASONS`` order, right after the
        # prefilter and before the scoring drops, so the panel reads in the order names were lost. A broken
        # series is a data gap, never a board rule: ``by_design`` is False.
        *((key, f"Price hygiene: {price_hygiene.LABELS[key]}", False) for key in price_hygiene.REASONS),
        ("no_bars", "No stored daily price bars (D01)", False),
        ("stale_bars", "No D01 bar of the latest stored session (a halt or a Daily Bars gap)", False),
        ("short_bars", "Fewer than 252 stored daily bars", True),
        # #2431 BD-P10-D9: a data gap (a halt, or a de-SPAC joined under one id), beside the other bar-count reasons.
        ("bar_gap", (f"The newest 253 daily bars span more than {span:g} days (a gap in the series)" if span
                     else "A long gap inside the newest year of daily bars"), False),
        ("no_price", "No usable price", False),
        ("sector_excluded", f"Excluded sector ({sectors})" if sectors else "Excluded sector", True),
        ("edgar_fetch_failed", "EDGAR request failed", False),
        ("no_edgar_annual", "No EDGAR annual data", False),
        ("stale_annual", f"Latest annual report ended more than {fiscal_year.STALE_DAYS} days ago", True),
        ("annual_not_in_sec_data", "A newer annual report is filed, its figures are not in the SEC data", False),
        ("ro40_barrier", (f"Rule of 40 above {barrier:g}: an implausible figure, check the filing" if barrier
                          else "Implausible Rule of 40: check the filing"), False),
        ("compute_error", "Scoring errors (see the log)", False),
    )


def funnel_steps(*, universe: int, excluded_types: int, prefiltered: Prefiltered, dropped: dict[str, list[str]],
                 scored: int, passed: int, shown: int, cfg: Any,
                 screen_drops: list[tuple[str, str, list[str]]] | None = None,
                 hygiene: price_hygiene.Decision | None = None) -> list[dict]:
    """The board's funnel (``core.funnel`` format; C16, #383 R3): the stored universe, every typed reason a name has
    no card, then the candidates shown.

    ``prefiltered`` carries the prefilter's drops and ``dropped`` the scorer's (reason -> tickers). ``scored`` names
    got a score row, ``passed`` of them pass at least one of the board's three screens, and ``shown`` of those are on
    the board (fewer only under an explicit ``top_n``). Each drop lists at most ``funnel.MAX_TICKERS`` names, sorted.
    Whatever no reason accounts for is an ``unrecorded`` drop, so the steps add up; a reason with no names has no
    step. ``screen_drops`` (``(key, label, tickers)``, from the board's ``run_stats``) names scored names that a board
    rule other than its three screens kept off the board (Swing's direction rule, #384): each is its own by-design
    step, taken out of "passed none of the board's three screens". ``hygiene`` (``price_hygiene.decide``) adds the
    ``note`` step for a tripped cap: those names were flagged and KEPT, so they are outside the drop arithmetic.
    """
    step = funnel.step
    steps = [step("universe", "Universe, all stored names", universe, "start")]
    accounted = excluded_types
    if excluded_types:
        steps.append(step("excluded_types", "Excluded security types (ETF, CEF, SPAC, preferred, unit, warrant)",
                          excluded_types, "drop", by_design=True))
    by_reason = {**prefiltered.drops, **dropped}
    known = _drop_steps(cfg, getattr(prefiltered, "cfg", None))
    listed = {key for key, _, _ in known}
    extra = [(k, DROP_LABELS.get(k, k).capitalize(), False) for k in sorted(by_reason) if k not in listed]
    for key, label, by_design in (*known, *extra):
        names = sorted(t for t in by_reason.get(key, []) if t)
        if names:
            accounted += len(names)
            steps.append(step(key, label, len(names), "drop", by_design=by_design,
                              tickers=names[:funnel.MAX_TICKERS]))
    rest = universe - accounted - scored
    if rest > 0:
        steps.append(step("unrecorded", "Not scored, reason not recorded", rest, "drop", by_design=False))
    rest_scored = scored - passed
    for key, label, names in screen_drops or []:
        names = sorted(t for t in names if t)
        if names and len(names) <= rest_scored:
            rest_scored -= len(names)
            steps.append(step(key, label, len(names), "drop", by_design=True, tickers=names[:funnel.MAX_TICKERS]))
    if rest_scored > 0:
        steps.append(step("passed_no_screen", "Scored, passed none of the board's three screens", rest_scored,
                          "drop", by_design=True))
    if passed > shown:
        steps.append(step("beyond_top_n", "Beyond the requested top N", passed - shown, "drop", by_design=True))
    if hygiene is not None and hygiene.capped and hygiene.flagged:
        # #116 C: above the cap nothing drops. The names are on the board and the board says why (a note is never
        # counted in the arithmetic), so a gate with a wrong threshold is visible instead of silently emptying it.
        names = sorted(hygiene.flagged)
        steps.append(step("price_hygiene_capped",
                          f"Flagged by the price-hygiene gates and kept: {hygiene.share:.1%} of the scan is over "
                          f"the {price_hygiene.DROP_MAX_SHARE:.0%} cap, so nothing was dropped for it",
                          len(names), "note", tickers=names[:funnel.MAX_TICKERS]))
    steps.append(step("candidates", "Candidates (a card on the board)", shown, "result"))
    return steps


def run_screen(*, board: str, refreshed_by: str, cfg: Any,
               load_universe: Callable[..., tuple[list[dict], dict]],
               prefilter: Callable[[list[dict]], Prefiltered],
               load_spy: Callable[[], Any],
               compute_row: Callable[..., dict | None],
               build_payload: Callable[..., dict],
               persist: Callable[[list[dict]], Any],
               extra_stats: Callable[[], dict] | None = None,
               top_n: int | None = None, refresh_universe: bool = False, no_fetch: bool = False,
               history_board: str | None = None, saved: Path | None = None,
               operating_only: bool = True) -> dict:
    """End-to-end scan for one board; returns its JSON payload.

    ``operating_only`` is the board's type filter (PR 2): True (every screener's default, the set it read
    before the universe became A+B) leaves the excluded security types out before the prefilter and counts
    them as ``excluded_types``; False screens every type the universe holds.

    ``no_fetch=True`` (a Refresh, or the plain-load self-heal) scores nothing: it returns ``stored_payload`` (the last
    Fetch's recorded payload, ``history_board``; else the board's ``saved`` JSON), so it never loads the universe
    from the network, never fetches a bar or a filing, and persists nothing (#145, K4). ``compute_row(row, spy_df, no_fetch, spine, drops)``
    returns a row or ``None`` and appends the reason for each ``None`` to ``drops`` (#205; one list per row, so the
    funnel knows each reason's tickers). ``extra_stats`` adds board-specific run stats after the scan.
    ``persist(results)`` runs only on a Fetch with at least one result. The payload's ``funnel_steps`` (C16) says where
    every stored name went; ``build_payload`` reports ``run_stats["passed_screens"]``, the names that pass at least
    one screen before any ``top_n`` cut.
    """
    if no_fetch:
        return stored_payload(board=board, refreshed_by=refreshed_by, build_payload=build_payload,
                              load_universe=load_universe, history_board=history_board, saved=saved)
    rows, u_stats = load_universe(refreshed_by=refreshed_by, refresh=refresh_universe, no_fetch=no_fetch)
    if not rows:
        # A Refresh never loads the universe (#145 D1): an empty store is its own reason.
        reason = "no_universe_stored" if no_fetch else "no_universe"
        logger.warning("%s: no universe (%s); reporting no data", board, reason)
        return no_data_payload(build_payload([], run_stats={}), reason)

    # R5 D-2 (#88): with the board's type filter on (``operating_only``, PR 2), the identity master's excluded
    # types (CEF, ETF/ETP, SPAC, preferred, unit, warrant) do not screen.
    excluded = _universe.excluded_tickers() if operating_only else set()
    n_excluded = sum(1 for r in rows if r.get("ticker") in excluded)
    all_rows = rows
    rows = [r for r in rows if r.get("ticker") not in excluded]
    spine = _universe.spine_gics()
    # #304: one read per run; Yahoo's date where neither has one. #2484: the served calendar (Finnhub, then AV) under
    # the options layer's, the AG idiom, since UW is off (7 Dec 2026) and the layer answers nothing.
    stored_earnings = {**earnings_dates.calendar_next_dates(), **earnings_dates.stored_next_dates()}

    pf = prefilter(rows)
    filtered = pf.kept                   # every kept name is scored: no shortlist cap (C12, card C)
    earnings_stored = sum(1 for r in filtered if str(r.get("ticker") or "").strip().upper() in stored_earnings)
    logger.info("%s: %d of %d names score the layer's or the served calendar's earnings date (%d in all), the rest "
                "keep Yahoo's",
                board, earnings_stored, len(filtered), len(stored_earnings))

    now = calendar.now_ny()              # #2176 L10: one session for every chunk, also when a scan runs past the close
    spy_df = load_spy()
    spy = spy_summary(spy_df)

    results: list[dict] = []
    data_short = 0
    drops: list[str] = []
    dropped: dict[str, list[str]] = {}      # reason -> tickers, for the funnel (C16)
    stale = stale_names([r.get("ticker") for r in filtered], bars_reference_session())   # S1 (#434 review)
    flagged: dict[str, str] = {}            # ticker -> price-hygiene reason (#116)
    with ThreadPoolExecutor(max_workers=WORKERS, **opens.pool_kwargs()) as ex:
        # S3 (#434 review): D01 is read once per chunk of names, both bases from that read, not per name.
        for i in range(0, len(filtered), BARS_CHUNK):
            chunk = filtered[i:i + BARS_CHUNK]
            if job_control.stop_requested():
                job_control.stop_pool([])
            try:
                preloaded = load_bars_many([r.get("ticker") for r in chunk], now)
            except Exception as exc:  # noqa: BLE001 - each name then reads its own bars (``load_bars``)
                logger.warning("%s: the D01 bars of %d names could not be read in one go (%s); reading per name",
                               board, len(chunk), exc)
                preloaded = {}
            futs = {}
            for r in chunk:
                mine: list[str] = []        # this row's own reasons, so each one is known by ticker
                t = str(r.get("ticker") or "").strip().upper()
                if t in stale:
                    # No bar of SPY's session (a halt, a Daily Bars ``failed_both`` name): never a pick, so it
                    # can never refuse the board's freeze (S1).
                    mine.append("stale_bars")
                    drops.extend(mine)
                    data_short += 1
                    dropped.setdefault("stale_bars", []).append(r.get("ticker"))
                    continue
                flag = price_hygiene.evaluate(*preloaded[t]) if t in preloaded else None
                if flag:
                    flagged[t] = flag       # #116, flag only: the name is still scored
                fut = ex.submit(_score, compute_row, t, preloaded.get(t), earnings_dates.with_stored_date(r, stored_earnings),
                                spy_df, no_fetch, spine, mine)
                futs[fut] = (r, mine)
            for f in as_completed(futs):
                if job_control.stop_requested():  # a cancel or a passed deadline (#243): no more tickers, no persist
                    job_control.stop_pool(futs)
                r, mine = futs[f]
                try:
                    res = f.result()
                except Exception as exc:  # noqa: BLE001 - one ticker never aborts the scan (#147 U5)
                    logger.warning("%s: %s could not be scored: %s", board, r.get("ticker"), exc)
                    mine.append("compute_error")
                    res = None
                drops.extend(mine)
                if res:
                    results.append(res)
                else:
                    data_short += 1
                    if mine:                # the last reason is why it left; none is the funnel's "unrecorded"
                        dropped.setdefault(mine[-1], []).append(r.get("ticker"))

    no_edgar = drops.count("no_edgar_annual")  # a name EDGAR has nothing on is not a short price history (#148 U19)
    data_short -= no_edgar
    # #116 C: the gates drop, under ``price_hygiene.DROP_MAX_SHARE``. Only a SCORED row can be dropped here: a
    # flagged name the scorer already dropped keeps its own reason, so the funnel never counts one name twice.
    scored_names = {str(r.get("ticker") or "").strip().upper() for r in results}
    hygiene = price_hygiene.decide({t: v for t, v in flagged.items() if t in scored_names}, len(filtered))
    if hygiene.capped and hygiene.flagged:
        logger.warning("%s: %d of %d scored names (%.1f%%) are flagged by the price-hygiene gates, over the %.0f%% "
                       "cap: nothing dropped for it", board, len(hygiene.flagged), len(filtered),
                       100 * hygiene.share, 100 * price_hygiene.DROP_MAX_SHARE)
    for reason, names in hygiene.dropped.items():
        dropped.setdefault(reason, []).extend(names)
        drops.extend([reason] * len(names))
    if hygiene.dropped:
        out = {t for names in hygiene.dropped.values() for t in names}
        results = [r for r in results if str(r.get("ticker") or "").strip().upper() not in out]
        logger.info("%s: %d names dropped by the price-hygiene gates (%s)", board, len(out),
                    ", ".join(f"{k} {len(v)}" for k, v in sorted(hygiene.dropped.items())))
    run_stats = {
        "regime": spy["regime"],
        "spy_price": spy["spy_price"],
        "spy_sma200": spy["spy_sma200"],
        "spy_3m_return": spy["spy_3m_return"],
        "raw_universe": len(all_rows),
        "excluded_types": n_excluded,
        "no_spine_gics": sum(1 for r in filtered
                               if _universe.gics_of(r.get("ticker"), spine).sector == UNCLASSIFIED),
        "filtered_universe": len(filtered),
        "out_of_universe": u_stats.get("out_of_universe", 0),
        "hygiene": pf.dropped,
        "data_short": data_short,
        "no_edgar": no_edgar,
        "earnings_stored": earnings_stored,
        "stale_ohlc": sum(1 for r in results if r.get("ohlc_stale")),
        "spy_stale": bool(getattr(spy_df, "attrs", {}).get("stale")),
        # No SPY baseline at all (D01 lacks SPY's latest complete session, #881): RS is unknown; the board says so
        # (Swing review F2). The freeze refuses on its own anchor, with the precise reason.
        "spy_missing": bool(getattr(spy_df, "attrs", {}).get("fetch_failed")),
        # avo L1 (Fundamentals): the SPY session RS was scored on when D01 lacks the latest one (``load_spy_newest``).
        "spy_behind": getattr(spy_df, "attrs", {}).get("behind"),
        # Only the SPY fallback (``load_ohlc``) can refuse a short refetch now; D01 bars never do (Swing review 8).
        "spy_short_refetch_refused": bool(getattr(spy_df, "attrs", {}).get("short_refetch_refused")),
        "dropped": count_drops(drops),
        # #116: reason -> every flagged name, scored or not.
        "price_flags": {k: sorted(t for t, v in flagged.items() if v == k) for k in sorted(set(flagged.values()))},
        # #116 C: the flagged names that actually left the board, and whether the cap kept them all instead.
        "price_dropped": {k: list(v) for k, v in hygiene.dropped.items()},
        "price_flags_capped": hygiene.capped,
        "universe_generated_at": u_stats.get("universe_generated_at"),
        "universe_refreshed_by": u_stats.get("universe_refreshed_by"),
        "universe_partial": bool(u_stats.get("partial")),
    }
    # K7 (#383 R3): the payload's data date is the newest D01 bar over the names this Fetch scored.
    from revenuechaser.core import provenance
    run_stats["data_as_of"] = provenance.d01_day(r.get("ticker") for r in results)
    if extra_stats is not None:
        run_stats.update(extra_stats())
    payload = build_payload(results, top_n=top_n, run_stats=run_stats)
    shown = len(payload.get("candidates") or [])
    # U9: the session of the D04 quotes the prefilter read, and how many names had only an older one.
    # S4 (#434 review): the kept names the dollar-volume rule could not test (no average volume in D04).
    payload.setdefault("data_quality", {}).update(
        quote_session=pf.quote_session.isoformat() if pf.quote_session else None, older_quotes=pf.older_quotes,
        no_avg_volume=len(pf.no_volume))
    payload["funnel_steps"] = funnel_steps(
        universe=len(all_rows), excluded_types=n_excluded, prefiltered=pf, dropped=dropped, scored=len(results),
        passed=max(int(run_stats.get("passed_screens") or 0), shown), shown=shown, cfg=cfg,
        screen_drops=run_stats.get("screen_drops"), hygiene=hygiene)
    if not results:
        # Never the demo fixture for a real run (#205): say why nothing scored.
        logger.warning("%s: no ticker could be scored (%s)", board, run_stats["dropped"])
        return no_data_payload(payload, "no_scorable_tickers", run_stats["dropped"], len(filtered))
    if not no_fetch:
        # Only a Fetch writes the durable score tables; a Refresh renders and leaves them alone (#145 D5).
        persist(results)
    return payload
