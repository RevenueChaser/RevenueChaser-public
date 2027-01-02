"""The Earnings Radar pipeline: every input is read from the store (no Unusual Whales call since 9 Dec 2026, #1860).

A name the store has nothing for misses that input; nothing is asked of a provider during a run.
"""
import json
import logging
import statistics
from collections import Counter
from datetime import date, datetime, timedelta, timezone

from revenuechaser.module_earnings_radar.classifier import classify_ticker, TICKER_OVERRIDES, get_cluster_label
from revenuechaser.module_earnings_radar.rules import (
    rule1_drivers, rule2_guidance, rule3_financial, rule4_volatility,
    rule5_positioning, rule6_macro, rule7_accounting, rule8_sentiment,
)
from revenuechaser.module_earnings_radar.composite import compute_composite_scores, select_action, classify_bias, classify_conviction, recommend_options_structure
from revenuechaser.module_earnings_radar import financials, report_day, report_inputs, results, shown, store_reads, stored_inputs
from revenuechaser.core import calendar
from revenuechaser.rcdata import read
from revenuechaser.core import universe as _spine
from revenuechaser.core.config import (
    RULE_WEIGHTS, INST_FLOW_MIN_NET, MAX_DEEP_CHECKS_PER_DAY,
    EARNINGS_SCORE_WORKERS as SCORE_WORKERS,
)
from revenuechaser.core.calendar import now_ny, today_ny
from revenuechaser.core.reaction_anchor import reaction_anchor, session_closes, timing_kind
from revenuechaser.module_earnings_radar.models import TradeCard, RuleResult
from revenuechaser.module_sector_rotation.engine import get_quadrant_for_ticker
from revenuechaser.module_sector_rotation.etf_holdings import ticker_weights
from revenuechaser.rcdata import opens  # #566: pooled reads count for this run

logger = logging.getLogger(__name__)

# Sessions of price history per ticker the reaction columns read from the stored bars. Four quarterly prints span
# ~190 sessions; 270 leaves a margin.
REACTION_OHLC_SESSIONS = 270
READER_OHLC_SESSIONS = 60


def yield_beta_tstat(stock_by_date: dict[str, float], yield_by_date: dict[str, float],
                     beta: float | None, exclude: frozenset | set = frozenset()) -> float | None:
    """The OLS t-stat of R6's yield beta, over the same return pairs as ``rule6_macro.yield_beta``.

    ``rule6_macro.score`` does not name the rate event when ``|t| < 2`` (the noise gate, ``docs/module_earnings_radar/r6_macro.md``): a
    60-return beta of a volatile name can pass 4 from noise alone. None when there is no beta or the t-stat
    cannot be formed (fewer than three pairs, no yield variance, a perfect fit) — since #635 a missing t
    counts as noise too.
    """
    if beta is None:
        return None
    dates = sorted(set(stock_by_date) & set(yield_by_date))
    r, dy = rule6_macro.pairs(dates, stock_by_date, yield_by_date, exclude)
    n = len(r)
    if n < 3:
        return None
    mean_r, mean_dy = sum(r) / n, sum(dy) / n
    sxx = sum((x - mean_dy) ** 2 for x in dy)
    sse = sum((ri - mean_r - beta * (di - mean_dy)) ** 2 for ri, di in zip(r, dy))
    if sxx == 0 or sse == 0:
        return None
    return beta / ((sse / (n - 2)) / sxx) ** 0.5


def r6_beta(bars: list, yield_by_date: dict[str, float],
            gap_sessions: frozenset | set = frozenset()) -> tuple[float | None, float | None]:
    """``(beta, t)``: R6's yield beta and its t-stat from the reader's bar slice (the last 60 sessions).

    The one place the card's R6 inputs are formed, so the E5 card script counts what the board does. The return
    ending on each of ``gap_sessions`` (``_gap_sessions``) is left out of both (review N1).
    """
    stock_by_date = {}
    for c in bars or []:
        d = str(c.get("date") or c.get("datetime") or "")[:10]
        if d and c.get("close"):
            try:
                stock_by_date[d] = float(c["close"])
            except (TypeError, ValueError):
                continue
    beta = rule6_macro.yield_beta(stock_by_date, yield_by_date or {}, exclude=gap_sessions)
    return beta, yield_beta_tstat(stock_by_date, yield_by_date or {}, beta, gap_sessions)


def _gap_sessions(days, bars: list, accepted) -> set[str]:
    """The reaction session of every report of ``days`` (ISO report days) that falls in ``bars``: the earnings-gap days R6's
    beta drops (docs/module_earnings_radar/redesign.md R6, review N1). ``accepted`` are the times of the company's 8-Ks with
    results; a report they do not settle (``shown.reaction_session``, most often a foreign company's) stays in the beta."""
    held = {str(b.get("date") or b.get("datetime") or "")[:10] for b in bars or []} - {""}
    if not held or not accepted:
        return set()
    # A report's session is its own day or the next one: a week before the first bar holds every day that can reach it.
    first = (date.fromisoformat(min(held)) - timedelta(days=7)).isoformat()
    recent = {d for d in (str(day or "")[:10] for day in days) if first <= d <= max(held)}
    return {s for s in (shown.reaction_session(d, accepted) for d in recent) if s in held}


def _agh_context(ticker: str) -> dict:
    """Cache-first AGH snapshot from ticker_store. Missing row → empty defaults."""
    out = {"agh_points": None, "agh_accel": None, "agh_owners": "", "agh_dilution": False}
    try:
        from revenuechaser.core.ticker_store import get as ts_get
        row = ts_get(ticker)
    except Exception:
        row = None
    if not row:
        return out
    pts = row.get("total_points")
    try:
        out["agh_points"] = int(pts) if pts is not None else None
    except (TypeError, ValueError):
        out["agh_points"] = None
    for sig in row.get("signals") or []:
        if sig.get("key") != "growth":
            continue
        for sub in sig.get("subs") or []:
            label = (sub.get("label") or "") + " " + (sub.get("param") or "")
            if "accelerat" in label.lower():
                out["agh_accel"] = bool(sub.get("passed"))
                break
    buy, sell = row.get("inst_buy_flow"), row.get("inst_sell_flow")
    if buy is not None and sell is not None:
        try:
            b, s = float(buy), float(sell)
            if b > s:
                out["agh_owners"] = "Accumulating"
            elif s > b:
                out["agh_owners"] = "Distributing"
            else:
                out["agh_owners"] = "Mixed"
        except (TypeError, ValueError):
            pass
    out["agh_dilution"] = bool(row.get("dilution_warning"))
    return out


def _strike_fields(payload) -> list[dict]:
    """A spot-exposure answer cut to the 13 fields ``normalize_strike_rows`` reads (strike, 3 greeks x 2 books x
    call/put); the rest of each UW strike row is not kept."""
    from revenuechaser.core.gex_profile import _GREEKS
    keep = ["strike"] + [f"{side}_{g}{book}" for g in _GREEKS for book in ("_oi", "_vol") for side in ("call", "put")]
    data = payload.get("data") if isinstance(payload, dict) else payload
    return [{k: r.get(k) for k in keep if k in r} for r in data or [] if isinstance(r, dict)]


def nrc_acceleration(card) -> float | None:
    """NRC acceleration 0–100 from AGH accel flag. Unknown → None (skip weight)."""
    flag = getattr(card, "agh_accel", None)
    if flag is True:
        return 80.0
    if flag is False:
        return 25.0
    return None


def nrc_quality(card) -> float | None:
    """Map R7 Sloan score (−100..+100) to 0–100. Unavailable, or R7 at weight 0 (no vote anywhere) → None."""
    if RULE_WEIGHTS.get("rule7_accounting", 0) <= 0:
        return None
    r7 = (getattr(card, "rule_audit", None) or {}).get("rule7_accounting") or {}
    if not r7.get("available") or r7.get("score") is None:
        return None
    try:
        return max(0.0, min(100.0, (float(r7["score"]) + 100.0) / 2.0))
    except (TypeError, ValueError):
        return None


#: The pre-score of a name with no screener row: above 0 (it is ranked), below any name that passed the gates on a row
#: (OptVol >= 500 alone gives 0.35 * log 501 > 2).
NO_ROW_PRE_SCORE = 0.001

class EarningsPipeline:
    def __init__(self, tickers: list[str], cal_meta: dict = None, nrc_results: dict = None, etf_quadrant_map: dict = None):
        self.tickers = tickers
        self.cal_meta = cal_meta or {}
        self.nrc = nrc_results or {}
        self.etf_quadrant_map = etf_quadrant_map or {}
        self._screener_cache = None
        self._shorts_cache = None
        self._dgs10_cache = None
        self._transcripts_cache = None
        self._rate_events = None        # the stored economic calendar, read once per run (E5d, #372)
        self._preselected_tickers = None
        # The stored D01 bars for the tickers that will be scored, read once before the workers start (E5e, #372).
        self._ohlc_bars = None
        # Shown only, never a rule's input (#2819): two years of closes, and the last option evening before a past report.
        self._past_closes = None
        self._confirmed = None
        self._releases = None
        self._filing_days = None
        self._evenings_before = None
        # The stored IV30 and IV rank of the names that will be scored, from ``iv_daily`` (#1640), read once.
        self._iv_store = None
        # The company names of the names that will be scored (#2666), read once.
        self._names: dict[str, str] = {}
        # The market caps of the same names (#2915): shown and kept in the ledger, no gate or score reads them.
        self._market_caps: dict[str, float] = {}
        # The insider buys of the names that will be scored (#1867), read once; None = not read.
        self._insider_buys = None
        # The SEC quarters R3 and R7 score, or why there are none, of the names that will be scored (#2350), read once.
        self._financials: dict[str, tuple[list[dict], str]] = {}
        # The stored estimate snapshots for the tickers that will be scored (E6, #372, D14).
        self._estimates = None
        self._estimate_quarters = None
        # Which tickers read their year of bars from the store and which have none (the input_sources note).
        self._ohlc_stored: set = set()
        # The evening's option set of the scored names (avo's O1 = A): R4's GEX levels, strikes and term structure.
        self._er_options = None
        # The stored ``/earnings/{ticker}`` tape of the names that will be scored (#644), read once per run.
        self._earnings_tape = None
        self._tape_stored: set = set()
        self._tape_missing: set = set()
        self._options_stored: set = set()
        self._options_missing: set = set()
        self._ohlc_missing: set = set()
        self._bypass_tickers = set()
        self._pre_scores = {}
        self._watchlist = set()
        self._filter_outcome = {}
        self._filter_stats = {"total": 0, "passed": 0, "bypassed": 0, "filtered": 0,
                               "by_reason": {}, "excluded": []}
        # What this run read from the store and what the store lacked (E5, #372): the runner fills
        # "calendar" from the calendar read, each warm step fills its own slot, and the run's history records it.
        self.input_sources = {
            "calendar": {"av": 0, "missing": 0, "av_as_of": None},
            "short_interest": {"stored": 0, "missing": 0, "source_as_of": None},
            "short_interest_note": None,
            "dgs10": "none",
            "dgs10_note": None,
            "rate_events": "none",
            "ohlc": {"stored": 0, "missing": 0},
            "estimates": {"stored": 0, "missing": 0},
            "estimates_note": None,
            "estimate_quarters": {},
            "financials": {},
            "options": {"stored": 0, "missing": 0},
            "options_note": None,
        }

    @property
    def screener_cache(self) -> dict[str, dict]:
        if self._screener_cache is None:
            # The liquidity gate reads the nightly chain's sums (UW off since 7 Dec 2026; ThetaData's since 11 Dec,
            # Alpaca's before): real volume, open interest, premium and expected move. A name the chain lacks has
            # no screener row.
            self._screener_cache = stored_inputs.liquidity_rows(self.tickers, self.cal_meta) if self.tickers else {}
            counts: dict[str, int] = {}
            for row in self._screener_cache.values():
                counts[row.get("source") or "alpaca"] = counts.get(row.get("source") or "alpaca", 0) + 1
            self.input_sources["screener"] = {**counts, "none": len(set(self.tickers) - set(self._screener_cache))}
        return self._screener_cache

    def _warm_short_interest(self) -> dict[str, dict]:
        """R5's squeeze inputs for the tickers that will be deep-scored, read once per run from the ownership store.

        FINRA's twice-monthly settlement short interest (``store_reads.short_interest``, the need
        ``ownership.short_interest``; the owner's B on #287): shares short over the float, days to cover, and IBKR's
        borrow fee. No provider call: a name the store does not cover has no squeeze read and R5 reads the lean only.
        UW's daily figure is not mixed in, because the two series measure different things.

        Since #256 the squeeze is a ``none`` / ``fuel`` tag off these two figures, so nothing is compared across
        names and no peer group is built.
        """
        if self._shorts_cache is None:
            rows, note = store_reads.short_interest(self.tickers)
            self._shorts_cache = rows
            self.input_sources["short_interest"] = {
                "stored": len(rows), "missing": len(set(self.tickers) - set(rows)),
                "source_as_of": note.get("source_as_of")}
            self.input_sources["short_interest_note"] = note.get("label")
        return self._shorts_cache

    def _warm_transcripts(self) -> dict[str, dict]:
        """R8's text half for the names that will be deep-scored, read once per run from the fundamentals store.

        Each name's last **reported** earnings call, split at the first analyst turn into prepared remarks and
        Q&A (``store_reads.transcript_halves``, the need ``earnings.transcript``; #1214). No provider call: the
        builder fetches the calls under the provider's day cap, so a run never asks Alpha Vantage itself.

        Partial coverage is the normal state: the free tier buys about 22 new transcripts a day, so a name with no
        stored call is simply absent and R8 scores the retail-call-share slot it has always had. Tests that pre-set
        ``_transcripts_cache`` skip the store.
        """
        if self._transcripts_cache is not None:
            return self._transcripts_cache
        rows, note = store_reads.transcript_halves(self.tickers)
        self._transcripts_cache = rows
        self.input_sources["transcripts"] = {
            "stored": len(rows), "missing": len(set(self.tickers) - set(rows))}
        self.input_sources["transcripts_note"] = note.get("label")
        return self._transcripts_cache

    def _warm_dgs10(self) -> dict[str, float]:
        """The 10-year yield observations R6 pairs its reaction returns with, read once per run from the market store
        (``store_reads.dgs10_map``, the need ``macro.dgs10``).

        No provider call: the market build fetches the series, and a run never asks FRED itself. A store that holds
        no fresh series leaves an empty map — R6 stays unavailable and the run continues, with the reader's own note
        in ``input_sources``. Tests that pre-set ``_dgs10_cache`` skip the store.
        """
        if self._dgs10_cache is not None:
            return self._dgs10_cache
        rows, note = store_reads.dgs10_map()
        self._dgs10_cache = rows
        self.input_sources["dgs10"] = "stored" if rows else "none"
        self.input_sources["dgs10_note"] = note.get("label")
        return self._dgs10_cache

    def _warm_rate_events(self) -> list[dict]:
        """The stored ``economic_calendar`` rows, read once per run (E5d, #372): every card's overlap is a lookup
        in this list, not a table read of its own."""
        if self._rate_events is None:
            self._rate_events = stored_inputs.rate_events()
        return self._rate_events

    def _year_of_bars(self, ticker: str, report_date: date | None = None) -> list:
        """The year of bars the reaction columns read: the stored D01 series when it is current, else none (E5e).

        "Current" is the reaction columns' own anchor: the newest bar must be the latest complete session, or the
        reactions would be measured against a stale close.

        In the US session (09:30-16:30 New York) the latest complete session is yesterday, and the store has no bar
        for today. A name that reports today, or reported on the previous trading day (before or after its open),
        measures "Current" and "Since ER" against today's bar — with the stored series both read +0.0% (review M3) —
        so it has no bars. No provider is asked (#1860).
        """
        stored = (self._ohlc_bars or {}).get(ticker) or []
        if (stored and stored[-1].get("date") == calendar.latest_complete_session().isoformat()
                and not self._reports_around_now(report_date)):
            self._ohlc_stored.add(ticker)
        else:
            stored = []
            self._ohlc_missing.add(ticker)
        self.input_sources["ohlc"] = {"stored": len(self._ohlc_stored), "missing": len(self._ohlc_missing)}
        return stored

    @staticmethod
    def _reports_around_now(report_date: date | None) -> bool:
        """In the US session, and the print is today or on the previous trading day."""
        if report_date is None or not calendar.in_us_session_window():
            return False
        today = today_ny()
        return report_date in (today, calendar.previous_trading_day(today - timedelta(days=1)))

    def _warm_estimates(self) -> dict[str, dict]:
        """The current-quarter estimates for the run's tickers, from the fundamentals store
        (``store_reads.estimates``, the need ``fundamentals.estimates``).

        Only a read, and no provider call: the fundamentals build fetches the estimates. R1 is logged only
        (weight 0), so a name the store has no row for just leaves R1 unavailable on that card.
        """
        if self._estimates is None:
            rows, note = store_reads.estimates(self.tickers)
            self._estimates = rows
            named = {str(t).strip().upper() for t in self.tickers if t}
            self.input_sources["estimates"] = {"stored": len(rows), "missing": len(named - set(rows))}
            self.input_sources["estimates_note"] = note.get("label")
        return self._estimates

    def _warm_estimate_quarters(self, tickers) -> None:
        """Whether each stored estimate is about the card's own report (#3183), after ``_warm_earnings_tape``, which can name the day."""
        cards = {}
        for t in tickers:
            if row := (self._estimates or {}).get(t):
                cal = self.cal_meta.get(t, {})
                cards[t] = (cal.get("cik"), stored_inputs._as_date(self._report_date(t)), stored_inputs._as_date(cal.get("awaited_period")),
                            row.get("quarter_end"))
        self._estimate_quarters = stored_inputs.estimate_quarters(cards)
        self.input_sources["estimate_quarters"] = dict(Counter(
            why if why in (stored_inputs.RIGHT, stored_inputs.UNDATED, stored_inputs.OPEN) else
            "not known" if why.startswith(stored_inputs.UNKNOWN) else "of another quarter" for why in self._estimate_quarters.values()))

    def _report_date(self, ticker: str) -> str:
        """The report day the card is scored for, as ISO text: the calendar's, else the stored tape's, else ``""``."""
        cal_raw = self.cal_meta.get(ticker, {})
        earn = ((self._earnings_tape or {}).get(ticker) or [{}])[0]
        return str(cal_raw.get("earnings_date") or cal_raw.get("report_date") or earn.get("report_date") or "")[:10]

    def _warm_financials(self, tickers) -> None:
        """The SEC quarters of R3 and R7 for each name's own report day (after ``_warm_earnings_tape``, which can name the day).
        ``input_sources["financials"]`` counts the names with rows and the others by reason."""
        days = {t: stored_inputs._as_date(self._report_date(t)) for t in tickers}
        self._financials = store_reads.rule_financials(days)
        self.input_sources["financials"] = dict(Counter(why or "stored" for _rows, why in self._financials.values()))

    def _warm_er_options(self, tickers) -> dict[str, dict]:
        """The options store's earnings set for the scored names (``store_reads.earnings_options``, the need
        ``earnings.options``; avo's O1 = A). A name it lacks has no GEX levels, strikes or term structure."""
        if self._er_options is None:
            rows, note = store_reads.earnings_options(tickers)
            self._er_options = rows
            self.input_sources["options_note"] = note.get("label")
        return self._er_options

    def _warm_earnings_tape(self, tickers) -> dict[str, list[dict]]:
        """The stored ``/earnings/{ticker}`` tape of the scored names (``stored_inputs.earnings_tape``, the need
        ``earnings.tape``; #644). One read for the lot, before the workers start; a name it lacks has no tape."""
        if self._earnings_tape is None:
            self._earnings_tape = stored_inputs.earnings_tape(tickers)
        return self._earnings_tape

    def _earnings_rows(self, ticker: str) -> tuple[dict, list[dict]]:
        """``(the upcoming event, the print history)`` of ``ticker``: the stored tape when the earnings set holds
        a fresh one for this name (#644), else ``({}, [])``.

        The stored rows carry UW's own field names and come newest report first, so ``rows[0]`` is the upcoming event.
        """
        stored = (self._earnings_tape or {}).get(ticker)
        if stored:
            self._tape_stored.add(ticker)
            return stored[0], stored
        self._tape_missing.add(ticker)
        return {}, []

    def _stored_options(self, ticker: str, report_date: str) -> dict:
        """The stored evening of ``ticker`` when it was fetched for this ``report_date``, else ``{}``. For a report that came
        after the calendar's day it was fetched for that day (#2990)."""
        row, cal = (self._er_options or {}).get(ticker) or {}, self.cal_meta.get(ticker, {})
        days = {report_date, cal.get("calendar_date") if cal.get("day_state") == report_day.OUT else None}
        if row and row.get("report_date") is not None and row["report_date"].isoformat() in days:
            self._options_stored.add(ticker)
            return row
        self._options_missing.add(ticker)
        return {}

    def _shown_market(self, ticker: str, spot: float | None, stored_opt: dict, closes: list) -> dict:
        """The price and the GEX levels the card shows. No rule reads them (#2819).

        The price is the rules' own ``spot``, else the last stored close. The levels are the evening R4 read, else the last
        one before a report that has passed; ``gex_spot`` is the price they are compared with, the close of that same
        evening. ``price_as_of`` and ``gex_as_of`` are the ISO day of a value older than the latest complete session,
        else ""."""
        latest = calendar.latest_complete_session().isoformat()
        price, price_day = spot, ""
        if price is None and (last := shown.last_close(closes)):
            price_day, price = last
        evening = stored_opt if any(v is not None for v in (stored_opt.get("gex_levels") or {}).values()) else (
            (self._evenings_before or {}).get(ticker) or {})
        gex_day = str(evening.get("session_date") or "")[:10]
        gex_as_of = gex_day if gex_day and gex_day != latest else ""
        gex_spot = (shown.close_on(closes, gex_day) or spot) if gex_day else price
        return {"price": price, "price_as_of": price_day if price_day and price_day != latest else "",
                "gex": evening.get("gex_levels") or {}, "gex_as_of": gex_as_of, "gex_spot": gex_spot}

    def _gex_profile(self, ticker: str, spot, em_pct: float | None, capture: dict | None = None,
                     stored: list | None = None) -> dict:
        """Strike-level GEX profile (Directionalized Volume) for R4.

        Read from the stored evening's strikes when ``R4_GEX_PROFILE_ENABLED``. No stored strikes, any failure or
        rows without usable values return ``{}`` — R4 then falls back to the ``gex-levels`` flip (never fabricated,
        never a block).
        """
        from revenuechaser.core.config import R4_GEX_PROFILE_ENABLED
        from revenuechaser.core.gex_profile import normalize_strike_rows, build_profile
        if not R4_GEX_PROFILE_ENABLED or not em_pct:
            return {}
        if not stored:
            return {}
        try:
            payload = stored
            if capture is not None:
                capture["spot_exposures"] = _strike_fields(payload)   # the fields R4 reads, kept in the history row
            rows = normalize_strike_rows(payload)
            spot_f = _fmt_price_float(spot)
            if not rows or spot_f is None:
                return {}
            return build_profile(rows, spot_f, em_pct=em_pct)
        except Exception as e:  # noqa: BLE001 — a missing profile must never kill a score
            logger.debug("gex profile %s unavailable: %s", ticker, e)
            return {}

    def _term_slope(self, ticker: str, em_pct: float | None, capture: dict | None = None,
                    stored: list | None = None, earnings_date=None,
                    after_close: bool = False) -> tuple[float | None, bool]:
        """Per-day ATM-IV slope (nearest expiry -> 45 DTE) for R4's slope term, and whether it is ex-event.

        Read from the stored evening's term rows when ``R4_TERM_STRUCTURE_ENABLED``
        (mirrors ``_gex_profile``). When the earnings event is still ahead of the
        curve's date the slope is read on ``vol_metrics.ex_event_curve`` (the
        event's variance stripped out), else on the plain curve. Any failure, an
        empty or missing curve, or a curve that cannot span near -> horizon returns
        ``(None, False)`` — R4 then simply has no slope term; a slope is never
        fabricated.
        """
        from revenuechaser.core.config import R4_TERM_STRUCTURE_ENABLED
        from revenuechaser.core.vol_metrics import ex_event_curve, term_structure_curve, term_structure_slope
        if not R4_TERM_STRUCTURE_ENABLED or not em_pct:
            return None, False
        if not stored:
            return None, False
        try:
            rows = stored
            if capture is not None:
                capture["term_structure"] = rows             # the answer, kept in the card's history row
            ex_curve = ex_event_curve(rows, earnings_date, after_close)
            if ex_curve:
                ex_slope = term_structure_slope(ex_curve)
                if ex_slope is not None:
                    return ex_slope, True
            return term_structure_slope(term_structure_curve(rows)), False
        except Exception as e:  # noqa: BLE001 — a missing slope must never kill a score
            logger.debug("term structure %s unavailable: %s", ticker, e)
            return None, False

    def _yz_rv30(self, ticker: str, ohlc: list) -> float | None:
        """Yang-Zhang RV30 from the OHLC the pipeline already fetched (offline).

        Drops any bar dated today-or-later so a still-forming bar never feeds
        realized vol (the skill's ``bars_through`` rule). Returns None when there
        are too few clean bars — R4 then falls back to the screener RV.
        """
        from revenuechaser.core.vol_metrics import clean_ohlc, yang_zhang
        try:
            bars = clean_ohlc(ohlc, as_of=today_ny())
        except Exception as e:  # noqa: BLE001
            logger.debug("yz ohlc %s unavailable: %s", ticker, e)
            return None
        return yang_zhang(bars)

    def run(self, use_preselect: bool = True, watchlist: set = None, score_all: bool = False) -> list[TradeCard]:
        """The scored cards. ``score_all`` (the daily record) scores the names the gates throw out too: each card then
        says in ``filter_status`` and ``filter_reasons`` what the gates said, whatever the number of names."""
        logger.info(f"Reading the stored liquidity rows for {len(self.tickers)} tickers...")
        _ = self.screener_cache  # warm cache

        wl = watchlist or read.picked()           # avo's own lists and the stock list, as the runner reads them
        self._watchlist = wl

        # The tickers that get the deep (12+ provider calls) score. A run past 20 names applies the
        # filter gates and the daily cap; before this the preselect result was dropped and every
        # calendar name was scored (#198).
        scoring = list(self.tickers)
        if score_all:
            self.preselect(wl)
        elif use_preselect and len(self.tickers) > 20:
            scoring = self.preselect(wl)
            logger.info(f"Preselect kept {len(scoring)} of {len(self.tickers)} tickers for deep scoring")

        self._warm_short_interest()
        self._warm_dgs10()
        self._warm_rate_events()
        # One D01 read for the names that will be scored, before the scoring workers start (E5e, #372).
        self._ohlc_bars = stored_inputs.ohlc_bars(scoring)
        self._past_closes = stored_inputs.past_closes(scoring)
        self._iv_store = iv_from_store(scoring)
        self._names = store_reads.company_names(scoring)
        self._market_caps = store_reads.market_caps(scoring)
        self.input_sources["market_cap"] = {"stored": len(self._market_caps), "missing": len(scoring) - len(self._market_caps)}
        self._insider_buys = store_reads.insider_buys(scoring)
        self.input_sources["insider_buys"] = (
            "none" if self._insider_buys is None
            else {"with_buys": sum(1 for b in self._insider_buys.values() if b.get("usd"))})
        self._warm_earnings_tape(scoring)
        self._warm_financials(scoring)
        reported = store_reads.reported_quarters(scoring)
        self._reported = reported or {}
        self.input_sources["reported"] = (
            "none" if reported is None else {"stored": len(reported), "missing": len(scoring) - len(reported)})
        self._releases = stored_inputs.release_times(self._reported)
        timed = sum(1 for times in self._releases.values() if times)
        self.input_sources["release_times"] = {"stored": timed, "missing": len(self._reported) - timed}
        self._filing_days = stored_inputs.filing_days(self._reported)
        self._warm_estimates()
        self._warm_estimate_quarters(scoring)
        self._warm_er_options(scoring)
        self._confirmed = stored_inputs.confirmed_reports({t: stored_inputs._as_date(self._report_date(t)) for t in scoring})
        self._evenings_before = store_reads.evenings_before(
            {t: stored_inputs._as_date(self._report_date(t)) for t in scoring})
        # R8's transcripts too, before the workers start: warmed lazily, each worker read the store again (08.1-F3).
        self._warm_transcripts()
        if getattr(self, "_spine_gics", None) is None:
            self._spine_gics = _spine.spine_gics()   # once, before the workers start
        if self.etf_quadrant_map and getattr(self, "_rotation_weights", None) is None:
            self._rotation_weights = ticker_weights()   # once too: every map fund's holdings (7e)

        failed: list[str] = []

        def score_one(ticker):
            try:
                card = self._score(ticker)
                if card:
                    status, reasons = self._filter_outcome.get(ticker, ("", []))
                    card.filter_status = status
                    card.filter_reasons = ", ".join(reasons)
                return card
            except Exception as e:
                logger.error(f"Score failed {ticker}: {e}")
                failed.append(ticker)   # list.append is atomic: safe from the scoring workers
                return None

        workers = max(1, min(SCORE_WORKERS, len(scoring)))
        if workers == 1:
            scored = [score_one(t) for t in scoring]
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=workers, **opens.pool_kwargs()) as ex:
                scored = list(ex.map(score_one, scoring))
        cards = [c for c in scored if c]
        # The workers are done: the OHLC source counts are settled (E5e, #372).
        self.input_sources["ohlc"] = {"stored": len(self._ohlc_stored), "missing": len(self._ohlc_missing)}
        self.input_sources["options"] = {"stored": len(self._options_stored), "missing": len(self._options_missing)}
        self.input_sources["earnings_tape"] = {"stored": len(self._tape_stored), "missing": len(self._tape_missing)}
        # A name whose scoring raised is counted, not only logged, so the run's history says how many fell out (08.1-F4).
        self.input_sources["scoring"] = {"attempted": len(scoring), "failed": len(failed),
                                         "failed_tickers": sorted(failed)[:50]}
        cards.sort(key=lambda c: (-(c.confidence_score + c.pre_score), -c.expected_move_pct))
        return cards

    def preselect(self, watchlist: set = None) -> list[str]:
        from revenuechaser.core.config import (
            MIN_OPTION_VOLUME, MIN_TOTAL_OI,
            MIN_DOLLAR_OPTION_VOLUME, MIN_EXPECTED_MOVE_PCT, MAX_EXPECTED_MOVE_PCT,
            WATCHLIST_BYPASS, FLOW_SWEEP_BLOCK_MIN,
        )
        wl = watchlist or set()
        import math

        scored = []
        to_score: dict[str, tuple] = {}   # a name past the gates: volume, open interest, premium, move; None = unknown
        stats = {"opt_vol": 0, "oi": 0, "dollar_vol": 0, "em_low": 0, "em_high": 0}
        for t in self.tickers:
            self._filter_stats["total"] += 1
            cache = self.screener_cache
            scr = cache.get(t, {})
            cal = self.cal_meta.get(t, {})

            # Bypass check
            bypassed = False
            if WATCHLIST_BYPASS and t in wl:
                bypassed = True
                self._bypass_tickers.add(t)

            if bypassed:
                scored.append((t, 100.0))
                self._filter_stats["bypassed"] += 1
                self._filter_outcome[t] = ("bypassed", [])
                continue

            # A name with no screener row is unknown liquidity, not thin (#383 E2): it is not held to gates the
            # missing row would fail, and keeps its card with liquidity N/A, ranked after every name with a row
            # (avo, 11 Dec 2026 13:00 Amsterdam: "kartlar kalsin liqidite n.a. olsun"; was ER-D option 1, #372).
            if t not in cache:
                scored.append((t, NO_ROW_PRE_SCORE))
                self._filter_stats["passed"] += 1
                self._filter_outcome[t] = ("passed", ["no screener row"])
                self._filter_stats["no_row"] = self._filter_stats.get("no_row", 0) + 1
                continue

            opt_vol = int(float(scr.get("call_volume", 0) or 0) + float(scr.get("put_volume", 0) or 0))
            oi = int(float(scr.get("total_open_interest", 0) or 0))
            # A stored row whose chain came without open interest: unknown, not thin (#3211).
            oi_unknown = scr.get("total_open_interest", 0) is None
            dollar_opt_vol = option_premium(scr)   # None when the screener served no premium: fails $Vol

            em = _expected_move_pct(cal, scr)     # the calendar's first, else the stored chain's straddle
            # A report that is out with no stored evening before it: the move is unknown, not small (#2822).
            em_unknown = not em and bool(scr.get("report_out"))

            # Filter gates
            passed = True
            reasons = []
            if opt_vol < MIN_OPTION_VOLUME: passed = False; reasons.append("OptVol"); stats["opt_vol"] += 1
            if oi < MIN_TOTAL_OI and not oi_unknown: passed = False; reasons.append("OI"); stats["oi"] += 1
            if dollar_opt_vol is None or dollar_opt_vol < MIN_DOLLAR_OPTION_VOLUME:
                passed = False; reasons.append("$Vol"); stats["dollar_vol"] += 1
            if em < MIN_EXPECTED_MOVE_PCT and not em_unknown: passed = False; reasons.append("EM<1.5%"); stats["em_low"] += 1
            if em > MAX_EXPECTED_MOVE_PCT: passed = False; reasons.append("EM>25%"); stats["em_high"] += 1
            
            if not passed:
                scored.append((t, 0.0))
                self._filter_stats["filtered"] += 1
                self._filter_outcome[t] = ("excluded", reasons)
                self._filter_stats["excluded"].append({"ticker": t, "reasons": reasons})
                for r in reasons:
                    self._filter_stats["by_reason"][r] = self._filter_stats["by_reason"].get(r, 0) + 1
                continue
            
            self._filter_stats["passed"] += 1
            self._filter_outcome[t] = ("passed", [])
            
            # The pre-score needs the whole day's moves, so it is filled in below; the name keeps its place here.
            to_score[t] = (opt_vol, None if oi_unknown else oi, dollar_opt_vol, None if em_unknown else em)
            scored.append((t, 0.0))

        # Pre-score. An unknown is not 0 (#3405). An unknown open interest is left out and the other three carry its
        # weight. An unknown move is not left out: the terms are not on one scale (the move's log is 2.8 to 5.5 within
        # the gates, the others start at 5.3 to 10.8), so sharing its weight out would put every name whose report is
        # out above the same name with a 25 % move. It counts as the median known move of this run's names past the
        # gates; with none known, all of them stay at 0 and the rest orders them.
        known = [em for *_, em in to_score.values() if em is not None]
        typical = statistics.median(known) if known else 0.0
        for i, (t, _) in enumerate(scored):
            if t not in to_score:
                continue
            opt_vol, oi, dollar_opt_vol, em = to_score[t]
            pre = (0.35 * math.log(1 + opt_vol) +
                   0.30 * math.log(1 + (oi or 0)) +
                   0.20 * math.log(1 + dollar_opt_vol) +
                   0.15 * math.log(1 + (typical if em is None else em) * 10))
            scored[i] = (t, round(pre / 0.70 if oi is None else pre, 2))

        # Store scores for use in _score()
        self._pre_scores = {t: s for t, s in scored}
        
        # Sort by pre-score descending
        scored.sort(key=lambda x: -x[1])
        
        # Take the top N (bypassed names carry 100, so they come first). A name past the cap is
        # not scored: it is recorded as excluded by the cap, like a name that failed a gate.
        ranked = [t for t, s in scored if s > 0]
        result = ranked[:MAX_DEEP_CHECKS_PER_DAY]
        for t in ranked[MAX_DEEP_CHECKS_PER_DAY:]:
            kind = self._filter_outcome.get(t, ("passed", []))[0]
            self._filter_stats["bypassed" if kind == "bypassed" else "passed"] -= 1
            self._filter_stats["filtered"] += 1
            self._filter_outcome[t] = ("excluded", ["cap"])
            self._filter_stats["excluded"].append({"ticker": t, "reasons": ["cap"]})
            self._filter_stats["by_reason"]["cap"] = self._filter_stats["by_reason"].get("cap", 0) + 1
        return result

    @property
    def data_day(self) -> str | None:
        """The newest session (ISO) of the closes this run's cards show; None before a run, or when no close was read (#3033)."""
        return max((bars[-1]["date"] for bars in (self._past_closes or {}).values() if bars), default=None)

    def _reported_series(self, ticker: str) -> list[dict]:
        """R2's input: the company's quarters of ``earnings_reported`` reported by today, in the shape
        ``report_inputs.inputs_of`` builds. One store read per run (``run`` makes it before the workers start)."""
        if getattr(self, "_reported", None) is None:
            self._reported = store_reads.reported_quarters(self.tickers) or {}
        rows = self._reported.get(str(ticker).upper())
        return report_inputs.inputs_of(rows, today_ny()) if rows else []

    def _score(self, ticker: str) -> TradeCard:
        captured: dict = {}      # stored answers behind R4 that only a derived value keeps (the history row's inputs)
        # #644: the stored earnings set's tape when it holds this name's, else none.
        earn, hist = self._earnings_rows(ticker)
        # R2 reads the served earnings_reported (#1977) and nothing else: the stored tape's history is another source with
        # other estimates, so a company without rows says "no data" instead of a score from a second scale (#2276).
        r2_hist = self._reported_series(ticker)
        # The option tape has no store (UW is off, #1860): the flow terms (R5's lean, R8's retail share, the
        # institutional flow column) read "no data", never a value.
        flow_recent_raw: list = []
        flow: dict = {}
        cal_raw = self.cal_meta.get(ticker, {})
        scr = self.screener_cache.get(ticker, {})
        # ── Identity ──
        # R5 (#88): the sector is the spine's; the UW calendar / earnings sector no longer feeds it.
        # #266: a Morningstar sector name plus the spine's industry text (the cluster hints read it).
        # One store read per run, not per ticker (each read opens a connection, ~50 ms).
        if getattr(self, "_spine_gics", None) is None:
            self._spine_gics = _spine.spine_gics()
        gics = _spine.gics_of(ticker, self._spine_gics)
        sector = gics.sector
        industry = gics.industry
        cluster = classify_ticker(ticker, sector, industry)
        name = cal_raw.get("full_name") or earn.get("company_name") or self._names.get(ticker.upper()) or ticker
        report_time_raw = cal_raw.get("report_time") or cal_raw.get("earnings_time") or earn.get("report_time") or ""
        before_open = report_inputs.is_before_open(report_time_raw)
        report_time_label = "—" if before_open is None else "AM" if before_open else "PM"

        rotation_quadrant = rotation_basis = ""
        if self.etf_quadrant_map:
            if getattr(self, "_rotation_weights", None) is None:
                self._rotation_weights = ticker_weights()
            rotation_quadrant, rotation_basis = get_quadrant_for_ticker(
                ticker, self._rotation_weights, self.etf_quadrant_map, sector)

        em_pct = _expected_move_pct(cal_raw, earn, scr)
        report_date = self._report_date(ticker)
        ed = date.fromisoformat(report_date) if report_date else today_ny()

        agh = _agh_context(ticker)
        eps_est = cal_raw.get("street_mean_est") or earn.get("street_mean_est")

        # ── Price history from OHLC (needed by earnings reactions + price changes) ──
        # One request: the reaction columns need a year of sessions (four quarterly prints), every
        # other reader keeps the last READER_OHLC_SESSIONS bars.
        ohlc_year = self._year_of_bars(ticker, ed)
        ohlc = ohlc_year[-READER_OHLC_SESSIONS:]
        closes = [float(c["close"]) for c in ohlc if c.get("close")]

        # ── Earnings Reactions (5 columns, post-close vs today) ──
        year_closes = [float(c["close"]) for c in ohlc_year if c.get("close")]
        # The quarters the card shows: the tape's, else ``earnings_reported``'s. The rules below read ``hist`` (#2819).
        past_closes = (self._past_closes or {}).get(ticker) or (self._ohlc_bars or {}).get(ticker) or []
        shown_hist, earn_note, earn_days, own_day, since_day = hist, "", [], report_date, report_date
        unconfirmed = cal_raw.get("day_state") == report_day.UNCONFIRMED
        if hist:
            earn_reactions = _compute_earnings_reactions(hist, year_closes, ohlc_year)
        else:
            shown_hist = shown.past_reports((self._reported or {}).get(ticker.upper()), past_closes, today_ny())
            confirmed = (report_date,) if cal_raw.get("day_state") == report_day.OUT else (self._confirmed or {}).get(ticker.upper()) or ()
            # An 8-K with results long before the filing is the report's own day only where a stored result stands on it (#2890).
            early = cal_raw.get("results_date") or ""
            stored_day, stored = shown.own_report(early, shown_hist)
            own_day = since_day = stored_day if stored else report_date
            if cal_raw.get("filed_form") and not confirmed and not early:
                confirmed = (report_date,)          # its 10-Q or 10-K was filed that day (#2830)
            earn_days = shown.print_days(own_day, shown_hist, confirmed, today_ny())
            earn_reactions = dict(zip(("m1", "m2", "m3", "m4"), shown.since_prints(earn_days, past_closes)))
            earn_note = shown.since_print_note(own_day, earn_days, past_closes)
            if unconfirmed:
                since_day, earn_note = "", cal_raw["day_note"]
            if early and not earn_days[0] and past_closes:
                since_day = ""
                earn_note = (f"An 8-K with results came on {early}, before the filing of {report_date}, and no stored result says "
                             "which of them is the report: no return is measured.")
        # R3 and R7: the SEC quarters known before the report day, or the reason there are none (#2350).
        fin_records, no_financials = self._financials.get(ticker) or ([], financials.UNREADABLE)
        detail = _build_earnings_detail(shown_hist, fin_records)
        if (detail and not hist and report_date and report_date < today_ny().isoformat()
                and not shown.own_report(own_day, shown_hist)[1]):
            detail[-1]["not_this"] = report_date          # the newest quarter is an older report: the drawer says so
        detail_json = json.dumps(detail)

        # ── Price Action ──
        # The company's own 8-K says whether the report came before the open; the calendar often has no time (#2990).
        eight_ks = (self._releases or {}).get(ticker.upper(), None if ticker.upper() in (self._reported or {}) else [])
        filed_at = cal_raw.get("filed_at") if own_day == report_date and not cal_raw.get("results_date") else None
        released = shown.release_time(own_day, report_time_raw, eight_ks, filed_at)
        if released and own_day == report_date:
            report_time_label = "AM" if released == "bmo" else "PM"      # the day cell, Trade By and this return say one session
        price_changes = _compute_price_action(ohlc, own_day, released)
        return_since_er, last_er_label, since_er_chart = _compute_return_since_er(hist, closes, ohlc, since_day, released)

        # ── Scoring ──
        spot = scr.get("close") or earn.get("price") or None
        spot = _fmt_price_float(spot)
        # O1 = A: R4's three option answers come from the evening's option set when the store has it for this report;
        # a part it lacks is missing.
        stored_opt = self._stored_options(ticker, report_date)
        gex = stored_opt.get("gex_levels") or {}
        spot_num = _fmt_price_float(earn.get("price") or spot)
        gex_profile = self._gex_profile(ticker, spot_num, em_pct, captured, stored_opt.get("strikes"))
        scr_rv = _safe_float(scr.get("realized_volatility"))
        yz_rv30 = self._yz_rv30(ticker, ohlc)
        ts_slope, ts_ex_event = self._term_slope(ticker, em_pct, captured, stored_opt.get("term"),
                                                 earnings_date=ed if report_date else None,
                                                 after_close=report_time_label == "PM")
        # Once the report is out the stored estimate is the next quarter's (#3006), and the implied volatility has fallen while
        # the realized one holds the report's own jump: their ratio says nothing about the options before it.
        out = bool(cal_raw.get("filed_form")) or cal_raw.get("day_state") == report_day.OUT or (
            not cal_raw.get("day_state") and bool(report_date) and report_date < today_ny().isoformat())
        opt = {
            "underlying_price": spot_num,
            "expected_move_pct": em_pct,
            "gamma_flip": gex.get("gamma_flip"),
            "gex_profile": gex_profile,
            # #1640: IV30 and IV rank from the stored ``iv_daily`` (UW's back-filled history, IBKR's) before the UW
            # screener's own fields, which end with UW.
            "implied_volatility": (self._iv_store or {}).get(ticker, {}).get("iv30", _safe_float(scr.get("iv30d"))),
            # YZ-RV30 (offline from the OHLC above) when it exists, else the
            # screener RV — same construction the skill's 1.25 threshold assumes.
            "realized_volatility": yz_rv30 if yz_rv30 is not None else scr_rv,
            "rv_source": "yang_zhang" if yz_rv30 is not None else "screener",
            "ts_slope": ts_slope,
            "ts_slope_ex_event": ts_ex_event,
            "iv_rank": (self._iv_store or {}).get(ticker, {}).get("iv_rank", _safe_float(scr.get("iv_rank"))),
            "straddle_payoff_median": _straddle_payoff_median(hist),
        }
        if out:
            opt["implied_volatility"] = opt["iv_rank"] = None
            opt["report_out"] = True
        edge_median, edge_ratio = _compute_edge(hist, em_pct)
        opt["hist_move_ratio"] = edge_ratio if edge_median is not None else None
        edge_note = ""
        if not hist:                 # shown only, and set after R4's field: no rule reads it (#2825)
            edge_median, edge_ratio, edge_note = shown.edge(shown_hist, past_closes, (self._releases or {}).get(ticker.upper()), em_pct,
                                                            report_date, today_ny())
            edge_note = cal_raw["day_note"] if unconfirmed else edge_note
        r2 = rule2_guidance.score(ticker, r2_hist)
        r3 = _score_financials(ticker, cluster, fin_records, no_financials)
        r4 = rule4_volatility.score(opt) if em_pct else rule4_volatility.score(None)
        shorts = (self._shorts_cache or {}).get(ticker, {})
        lean_flow: dict = {}                # no option tape: R5 reads the squeeze only
        r5 = rule5_positioning.score(
            short_interest_pct_float=shorts.get("si_pct"),
            days_to_cover=shorts.get("days_to_cover"),
            borrow_fee=shorts.get("borrow_fee"),
            institutional_net_delta=lean_flow.get("inst_lean_net"),
            institutional_call_premium=lean_flow.get("inst_bull_side"),
            institutional_put_premium=lean_flow.get("inst_bear_side"),
            institutional_side_served=lean_flow.get("side_served"),
            institutional_package_premium=lean_flow.get("inst_package"),
            short_as_of=shorts.get("settlement_date"),
            si_basis=shorts.get("si_basis"),
        )
        # The company's reported quarters, and this card's own report once it is out (avo, 31 Dec 2026).
        report_days = [r.get("report_date") for r in (self._reported or {}).get(ticker.upper()) or [] if r.get("eps_reported") is not None]
        beta, beta_t = r6_beta(ohlc, self._dgs10_cache or {}, _gap_sessions([*report_days, own_day if out else ""], ohlc, eight_ks))
        # rate_event_overlap: FOMC/CPI within the print's ±1 trading day, from the stored economic calendar
        # (E5d, #372). None (the store does not span the window) or a noisy beta (|t| < 2): R6's warning stands
        # without the rate event.
        overlap = stored_inputs.rate_event_overlap(ed, self._warm_rate_events())
        if overlap is not None:
            self.input_sources["rate_events"] = "stored"
        r6 = rule6_macro.score(rate_sensitivity=beta, rate_event_overlap=overlap, beta_tstat=beta_t)
        r7 = _score_accounting(fin_records, no_financials)
        r8 = _score_sentiment(flow, self._warm_transcripts().get(ticker))

        quarter = (self._estimate_quarters or {}).get(ticker, stored_inputs.UNDATED)
        r1 = rule1_drivers.score((self._estimates or {}).get(ticker), report_out=out, confirmed=quarter == stored_inputs.RIGHT,
                                 other_quarter="" if quarter in (stored_inputs.RIGHT, stored_inputs.UNDATED, stored_inputs.OPEN) else quarter)
        composite = compute_composite_scores(r1=r1, r2=r2, r3=r3, r4=r4, r5=r5, r6=r6, r7=r7, r8=r8)
        direction = composite["direction_score"]
        vol_edge = composite["volatility_edge_score"]
        conf = composite["confidence_score"]
        action = select_action(direction, vol_edge, conf)
        bias_label = classify_bias(direction)
        conviction = classify_conviction(direction, conf, composite.get("rule_results", {}))
        r4m = r4.raw_metrics if r4 else {}
        suggested_structure = recommend_options_structure(direction, spot, gex, gex_profile)

        # ── Phase 1B: trade summary (read, edge, liquidity, badges) ──
        has_row = ticker in self.screener_cache
        opt_vol_raw = int(float(scr.get("call_volume", 0) or 0) + float(scr.get("put_volume", 0) or 0))
        oi_raw = scr.get("total_open_interest", 0)
        oi_raw = None if oi_raw is None else int(float(oi_raw or 0))
        # A name with no screener row has unknown liquidity, not thin liquidity (E2, #372); a present
        # row with zero volume/OI is still evaluated and stays "Thin".
        liquidity = _liquidity_label(opt_vol_raw, oi_raw) if has_row else "N/A"
        binary = em_pct > 25.0
        trade_read = _trade_read(direction, conf, binary, liquidity)

        if trade_read == "AVOID":
            if binary:
                trade_reason = f"Binary expected move ({em_pct:.0f}%)"
            else:
                trade_reason = "Thin options liquidity"
        else:
            parts = []
            if rotation_quadrant in ("LEADING", "IMPROVING"):
                parts.append("favorable rotation")
            elif rotation_quadrant == "LAGGING":
                parts.append("lagging rotation")
            flow_part = _trade_flow_part(flow, trade_read)
            if flow_part:
                parts.append(flow_part)
            if trade_read == "BULLISH":
                trade_reason = "Bullish — " + (" · ".join(parts) or "directional edge")
            elif trade_read == "BEARISH":
                trade_reason = "Bearish — " + (" · ".join(parts) or "directional edge")
            else:
                trade_reason = "Mixed — " + (" · ".join(parts) or "no clear edge")

        detail_qs = json.loads(detail_json)
        n_completed = len(detail_qs)
        has_implied = any(q.get("implied") is not None for q in detail_qs)
        badges = []
        if ticker in self._watchlist:
            badges.append("WATCHLIST")
        if n_completed < 3:
            badges.append("DATA PARTIAL")
        if liquidity == "Thin":
            badges.append("LOW LIQUIDITY")
        if not has_row:
            badges.append("NO SCREENER ROW")
        if binary:
            badges.append("BINARY RISK")
        if not cluster or "unmapped" in str(cluster).lower():
            badges.append("UNMAPPED")
        if not has_implied:
            badges.append("HIST. IMPLIED N/A")

        thesis = []
        for rule_name, result in composite.get("rule_results", {}).items():
            if rule_name in ("rule1_drivers", "rule3_financial", "rule7_accounting"):
                # R1 is logged only (E6): it speaks in its audit row, not in the thesis. The thesis is cut at
                # 200 characters and NRC reads "beat"/"miss" from it, so R1's text could move NRC (review S5).
                # R3 and R7 have no vote (#2350): their text would push out what R5 and R8 read.
                continue
            for reason in result.reasons:
                if reason and "no " not in reason[:5] and "neutral" not in reason[:10] and "fundamentals not" not in reason:
                    thesis.append(reason)

        nrc_info = self.nrc.get(ticker, {})
        nrc_score = nrc_info.get("nrc", 0)
        nrc_tier = nrc_info.get("tier", "")
        attention = _attention_score(conf, vol_edge, liquidity, rotation_quadrant, ed)
        inst_label, inst_net, inst_tone = f"No flow data, {WAIT_FLOW}", 0.0, "neutral"   # no stored option tape (#1860)
        inst_prints, inst_span = _flow_window(flow_recent_raw)
        display = self._shown_market(ticker, spot, stored_opt, past_closes)
        gex_struct = _gex_structure_label(display["gex_spot"], display["gex"], gex_profile)
        if display["gex_as_of"] and gex_struct not in (GEX_MISSING, GEX_NO_CLOSE):
            gex_struct += f" · levels of the evening of {display['gex_as_of']}"

        inst_call_premium = float(flow.get("inst_call", 0) or 0)
        inst_put_premium = float(flow.get("inst_put", 0) or 0)
        sweep_premium = float(flow.get("sweep", 0) or 0)
        block_premium = float(flow.get("block", 0) or 0)

        raw_packet = {
            "earnings_history": hist,
            "flow_recent": flow_recent_raw,
            "screener": scr,
            "gex_levels": gex,
            "gex_profile": gex_profile,
            "ohlc_year": ohlc_year,
            "short_interest": shorts,
            "rate_event_overlap": overlap,
            "spot_exposures": captured.get("spot_exposures"),
            "term_structure": captured.get("term_structure"),
            "options_source": (f"stored {stored_opt['session_date']}" if stored_opt else "none"),
            "fin_records": fin_records,
            "current_price": spot,
            "calendar_event": cal_raw,
            "estimate_quarter_end": ((self._estimates or {}).get(ticker) or {}).get("quarter_end"),
            "rotation_quadrant": rotation_quadrant,
            "rotation_basis": rotation_basis,
            "watchlist": ticker in self._watchlist,
            "agh": agh,
            "filter_status": self._filter_outcome.get(ticker, ("", []))[0],
            "filter_reasons": self._filter_outcome.get(ticker, ("", []))[1],
        }
        if r2_hist:
            raw_packet["r2_series"] = r2_hist
        # R4 and R6 are in the audit below only with a score; why they have none is kept here, for the daily record.
        raw_packet["no_score"] = {name: r.reasons for name, r in (("rule4_volatility", r4), ("rule6_macro", r6))
                                  if r is not None and not (r.available and r.score is not None)}
        raw_packet_json = json.dumps(raw_packet, default=str)

        # Build rule audit for expandable drawer
        rule_results = composite.get("rule_results", {})
        active_weight_sum = sum(RULE_WEIGHTS.get(rn, 0) for rn, r in rule_results.items() if r.available)
        rule_labels = {
            "rule1_drivers": "Drivers",
            "rule2_guidance": "EPS surprise history", "rule3_financial": "Financials",
            "rule5_positioning": "Positioning", "rule7_accounting": "Accounting",
            "rule8_sentiment": "Sentiment",
        }
        rule_audit = {}
        for rule_name, result in rule_results.items():
            wt = RULE_WEIGHTS.get(rule_name, 0)
            rule_audit[rule_name] = {
                "label": rule_labels.get(rule_name, rule_name),
                "score": result.score,
                "weight": wt,
                "coverage": result.coverage,
                "available": result.available,
                "contribution": (result.score * wt / max(active_weight_sum, 0.01)) if result.available and result.score is not None else None,
                "reasons": result.reasons,
                "flags": result.flags,
                # The figures behind the score, for the frozen rule record (#1250); the drawer does not read them.
                "metrics": result.raw_metrics,
            }

        # R4 is not a direction rule (0% weight, excluded from rule_results), so
        # surface it explicitly: the page shows its option figures without the
        # score, the daily record keeps the score too (avo, 31 Dec 2026).
        if r4 is not None and r4.available and r4.score is not None:
            rule_audit["rule4_volatility"] = {
                "label": "Vol Edge",
                "score": r4.score,
                "weight": 0.0,
                "coverage": r4.coverage,
                "available": True,
                "contribution": None,
                "reasons": r4.reasons,
                "flags": r4.flags or [],
                "metrics": r4.raw_metrics,
            }
        if r6 is not None and r6.available:
            rule_audit["rule6_macro"] = {
                "label": "Macro",
                "score": r6.score,
                "weight": 0.0,
                "coverage": r6.coverage,
                "available": True,
                "contribution": None,
                "reasons": r6.reasons,
                "flags": r6.flags or [],
                # rate_sensitivity, beta_tstat, noisy_beta: the warning's inputs, so it can be audited (#635).
                "metrics": r6.raw_metrics,
            }

        # ── Liquidity from screener + endpoints ──
        stk_vol = _fmt_int(scr.get("stock_volume") or ohlc[-1].get("volume", 0) if ohlc else 0)
        mcap_value = self._market_caps.get(ticker.upper())     # unrounded, for the ledger freeze (#580)
        mcap = "" if mcap_value is None else next(
            (f"${mcap_value / size:.1f}{unit}" for size, unit in ((1e12, "T"), (1e9, "B"), (1e6, "M")) if mcap_value >= size),
            f"${mcap_value:,.0f}")

        opt_vol = _fmt_int((scr.get("call_volume") or 0) + (scr.get("put_volume") or 0))
        oi = _fmt_int(scr.get("total_open_interest") or scr.get("open_interest"))

        try:
            beats = results.mark_unfiled(store_reads.beat_history(ticker), (self._filing_days or {}).get(ticker.upper()), today_ny())
        except Exception as exc:  # noqa: BLE001 - a display column; the card stands without it
            logger.warning("beat history %s: %s", ticker, exc)
            beats = []
        return TradeCard(
            beat_history=beats,
            insider_buys=None if self._insider_buys is None else self._insider_buys.get(ticker.upper(), {}),
            ticker=ticker, name=name, company=ticker, cluster=get_cluster_label(cluster),
            sector=sector,
            earnings_date=ed, earnings_time=report_time_raw, report_time_label=report_time_label,
            day_note=((f"A result of the awaited quarter is stored for {report_date}" if cal_raw["filed_form"] == stored_inputs.RESULT
                       else f"The {cal_raw['filed_form']} was filed on {report_date}")
                      + f", so this report is out. The calendar still waits for it on {cal_raw['calendar_date']}."
                      + (f" An 8-K with results came earlier, on {cal_raw['results_date']}." if cal_raw.get("results_date") else "")
                      ) if cal_raw.get("filed_form") else cal_raw.get("day_note") or "",
            day_state=cal_raw.get("day_state") or "",
            final_action=action, direction_score=direction,
            bias_label=bias_label, conviction=conviction,
            suggested_structure=suggested_structure,
            r2_score=r2.display_score(), r3_score=r3.display_score(),
            r5_score=r5.display_score(), r7_score=r7.display_score(),
            r8_score=r8.display_score(), r4_score=r4.display_score(),
            volatility_edge_score=vol_edge, confidence_score=conf,
            expected_move_pct=round(em_pct, 1),
            iv_rv_ratio=round(r4m.get("iv_rv") or 0, 2),
            key_thesis="; ".join(thesis)[:200] if thesis else "",
            data_completeness=conf,
            nrc_score=nrc_score, nrc_tier=nrc_tier,
            eps_estimate=str(eps_est) if eps_est else "",
            earn_m4_pct=earn_reactions.get("m4", ""),
            earn_m3_pct=earn_reactions.get("m3", ""),
            earn_m2_pct=earn_reactions.get("m2", ""),
            earn_m1_pct=earn_reactions.get("m1", ""),
            earn_m4_eps=earn_reactions.get("m4_eps", ""),
            earn_m3_eps=earn_reactions.get("m3_eps", ""),
            earn_m2_eps=earn_reactions.get("m2_eps", ""),
            earn_m1_eps=earn_reactions.get("m1_eps", ""),
            earn_current_pct=earn_reactions.get("current", ""),
            return_since_er=return_since_er,
            last_er_label=last_er_label,
            since_er_chart=since_er_chart,
            past_1d=price_changes.get("1d", ""),
            past_1w=price_changes.get("1w", ""),
            past_2w=price_changes.get("2w", ""),
            return_4w=price_changes.get("4w", ""),
            last_beat=earn_reactions.get("m1", ""),
            stock_volume=stk_vol, option_volume=opt_vol,
            market_cap=mcap, market_cap_value=mcap_value, shown_price=display["price"],
            total_open_interest=oi,
            rotation_quadrant=rotation_quadrant,
            rotation_basis=rotation_basis,
            current_price=_fmt_gex(display["price"]), price_as_of=display["price_as_of"],
            gex_call_wall=_fmt_gex(display["gex"].get("call_wall")),
            gex_put_wall=_fmt_gex(display["gex"].get("put_wall")),
            gex_gamma_flip=_fmt_gex(display["gex"].get("gamma_flip")),
            gex_gamma_magnet=_fmt_gex(display["gex"].get("gamma_magnet")),
            gex_spot=_fmt_gex(display["gex_spot"]), gex_as_of=display["gex_as_of"],
            pre_score=self._pre_scores.get(ticker, 0.0),
            agh_points=agh.get("agh_points"),
            agh_accel=agh.get("agh_accel"),
            agh_owners=agh.get("agh_owners") or "",
            agh_dilution=bool(agh.get("agh_dilution")),
            rule_audit=rule_audit,
            detail_json=detail_json,
            trade_read=trade_read,
            trade_read_reason=trade_reason,
            edge_ratio=round(edge_ratio, 2) if edge_ratio else 0.0, edge_note=edge_note, earn_note=earn_note, earn_days=earn_days,
            edge_median_realized=round(edge_median, 2) if edge_median else 0.0,
            liquidity_label=liquidity,
            badges_json=json.dumps(badges),
            attention_score=attention,
            inst_flow_label=inst_label,
            inst_flow_net=round(inst_net, 2) if inst_net else 0.0,
            inst_flow_tone=inst_tone,
            inst_flow_prints=inst_prints,
            inst_flow_span_hours=inst_span,
            gex_structure=gex_struct,
            inst_call_premium=inst_call_premium,
            inst_put_premium=inst_put_premium,
            sweep_premium=sweep_premium,
            block_premium=block_premium,
            raw_packet_json=raw_packet_json,
            flow_source="none",
        )


def option_premium(scr: dict) -> float | None:
    """The day's call plus put premium of a screener row, None when either is missing. The $Vol gate reads it
    (Fable review N3: volume x 100 made $Vol the OptVol gate again); the options data's earnings set reads the same
    rule (``rcdata/build/options/uw_screener.premium``)."""
    try:
        calls, puts = scr.get("call_premium"), scr.get("put_premium")
        if calls in (None, "") or puts in (None, ""):
            return None
        return float(calls) + float(puts)
    except (TypeError, ValueError):
        return None


def _expected_move_pct(*sources: dict) -> float:
    """The implied earnings move in percent from provider rows (0.0 when none usable).

    ``expected_move_perc`` is a ratio in every UW payload (0.05 = 5%), so it is always
    scaled by 100: a binary name's 1.2 is 120%, not 1.2%. A plain ``expected_move`` key
    is of unknown unit and keeps the legacy "below 1 means ratio" read.
    """
    for src in sources:
        raw = rule2_guidance.first_present(src or {}, "expected_move_perc")
        if raw is not None:
            try:
                return float(raw) * 100
            except (TypeError, ValueError):
                continue
    for src in sources:
        raw = (src or {}).get("expected_move")
        if raw:
            try:
                v = float(raw)
            except (TypeError, ValueError):
                continue
            return v * 100 if v < 1 else v
    return 0.0


def _lean_move_frac(em_pct: float | None) -> float | None:
    """R5's band wants the expected move as a fraction; ``_expected_move_pct`` serves percent (#1528).

    8% arrives as ``8.0`` and the band is ``abs(move) * slack``, so handing the percent straight to
    ``lean.select`` made the band 1200% wide and kept every strike. Zero or unusable means "unknown",
    which the slice reads as "keep every strike" - not as an empty band.
    """
    try:
        value = float(em_pct)
    except (TypeError, ValueError):
        return None
    return value / 100 if value else None


def _compute_earnings_reactions(hist: list[dict], closes: list[float], ohlc: list[dict]) -> dict[str, str]:
    """-4E to -1E: post-close price vs today. Current: pre-close vs today. Capped at —50%.
    Also computes EPS surprise % (actual vs estimate) per quarter as mN_eps keys."""
    today_close = closes[-1] if closes else None
    if not today_close:
        return {"m4": "", "m3": "", "m2": "", "m1": "", "current": "",
                "m4_eps": "", "m3_eps": "", "m2_eps": "", "m1_eps": ""}

    dates, by_date = session_closes(ohlc)

    today_str = today_ny().isoformat()
    completed_dates = []  # (rd, anchor_close or None, actual_eps, estimate)
    upcoming_date = None

    for h in hist:
        a = h.get("actual_eps")
        estimate = rule2_guidance.first_present(h, "street_mean_est", "eps_estimate", "estimated_eps")
        rd = str(h.get("report_date") or "")
        if not rd:
            continue
        rd = rd[:10]
        if a is not None and rd <= today_str:
            # the reaction session's close (next session for an after-close print); None when
            # the print predates the OHLC window or its reaction session has no bar yet
            anchor = reaction_anchor(ohlc, rd, h.get("report_time"))
            completed_dates.append((rd, anchor[1] if anchor else None, a, estimate))
        elif a is None and rd == today_str:
            # reporting today, EPS not in yet: the move since the pre-report close is live.
            # A future event has no move to show (it read +0.0% for every upcoming name).
            if upcoming_date is None:
                upcoming_date = rd

    result = {"m4": "", "m3": "", "m2": "", "m1": "", "current": "",
              "m4_eps": "", "m3_eps": "", "m2_eps": "", "m1_eps": ""}

    if upcoming_date:
        pre_close = None
        for d in reversed(dates):
            if d < upcoming_date:
                pre_close = by_date[d]
                break
        if pre_close and pre_close > 0:
            pct = round((today_close / pre_close - 1) * 100, 2)
            sign = "+" if pct >= 0 else ""
            result["current"] = f"{sign}{pct:.1f}%"

    keys = ["m1", "m2", "m3", "m4"]
    for i, key in enumerate(keys):
        if i < len(completed_dates):
            _, post_close, actual, estimate = completed_dates[i]
            if post_close and post_close > 0:
                pct = round((today_close / post_close - 1) * 100, 2)
                sign = "+" if pct >= 0 else ""
                result[key] = f"{sign}{pct:.1f}%"
            else:
                result[key] = ""
            result[f"{key}_eps"] = _eps_surprise_pct(actual, estimate)
        else:
            result[key] = ""
            result[f"{key}_eps"] = ""

    return result


def _eps_surprise_pct(actual, estimate) -> str:
    """Signed EPS surprise as % of |estimate|. Empty if unavailable."""
    if actual is None or estimate is None:
        return ""
    try:
        a = float(actual)
        e = float(estimate)
    except (ValueError, TypeError):
        return ""
    if abs(e) < 1e-10:
        return ""
    pct = (a - e) / abs(e) * 100
    return f"{pct:+.1f}%"


def _quarter_label(fiscal_end: str) -> str:
    """Derive a 'Q{n} YYYY' label from a fiscal period end date like '2026-03-31'."""
    try:
        d = date.fromisoformat(str(fiscal_end)[:10])
        q = (d.month - 1) // 3 + 1
        return f"Q{q} {d.year}"
    except (ValueError, TypeError):
        return str(fiscal_end)[:10]


def _build_earnings_detail(hist: list[dict], fin_records: list[dict] = None,
                           rev_est: dict = None) -> list[dict]:
    """Build normalized quarterly detail for the earnings drawer.

    Returns completed quarters (oldest first), capped at the last 8. Historical
    implied move is only set when the record itself carries expected_move_perc
    (never reused from today). Missing values become None, not zero.

    ``fin_records`` (``financials.rule_records``) adds per-quarter
    actual revenue keyed by ``fiscal_date``. ``rev_est`` maps a quarter date to
    an analyst revenue estimate (Advanced+ earnings-estimates feed); absent ->
    None.
    """
    rev_est = rev_est or {}
    rev_by_date = {}
    for fr in (fin_records or []):
        fd = (fr.get("fiscal_date") or "")[:10]
        rev = fr.get("revenue")
        if fd and rev is not None:
            rev_by_date[fd] = float(rev)

    today_str = today_ny().isoformat()
    completed = []
    for h in hist:
        actual_raw = rule2_guidance.first_present(h, "actual_eps", "reported_eps")
        rd = str(h.get("report_date") or "")
        if not rd:
            continue
        rd = rd[:10]
        if actual_raw is None or rd > today_str:
            continue
        try:
            actual = float(actual_raw)
        except (ValueError, TypeError):
            continue

        estimate_raw = rule2_guidance.first_present(h, "street_mean_est", "estimated_eps")
        estimate = None
        if estimate_raw is not None:
            try:
                estimate = float(estimate_raw)
            except (ValueError, TypeError):
                estimate = None

        implied = None
        imp_raw = h.get("expected_move_perc")
        if imp_raw is not None:
            try:
                implied = round(float(imp_raw) * 100, 2)
            except (ValueError, TypeError):
                implied = None

        actual_move = None
        two_day = h.get("post_earnings_move_1d") is None and h.get("post_earnings_move_2d") is not None      # (#2819)
        am_raw = h.get("post_earnings_move_2d" if two_day else "post_earnings_move_1d")
        if am_raw is not None:
            try:
                actual_move = round(float(am_raw) * 100, 2)
            except (ValueError, TypeError):
                actual_move = None

        fiscal_end = str(h.get("ending_fiscal_quarter") or "")[:10]
        revenue_actual = rev_by_date.get(fiscal_end)

        surprise_dollar = None
        surprise_pct = None
        if estimate is not None:
            surprise_dollar = round(actual - estimate, 4)
            if abs(estimate) >= 0.01:
                surprise_pct = round(100 * (actual - estimate) / abs(estimate), 2)

        completed.append({
            "q": _quarter_label(h.get("ending_fiscal_quarter") or rd),
            "date": rd,
            "implied": implied,
            "actual": actual_move,
            "two_day": two_day,
            "eps_actual": actual,
            "eps_est": estimate,
            "eps_basis": h.get("eps_basis") or shown.eps_basis(h),      # which kind of EPS number the two are; a tape row names no source (#2777)
            "surprise_dollar": surprise_dollar,
            "surprise_pct": surprise_pct,
            "revenue_actual": revenue_actual,
            # Analyst revenue estimate for the same fiscal quarter (Advanced+),
            # mapped by date; None when the feed is off/unavailable.
            "revenue_est": (rev_est or {}).get(fiscal_end),
        })

    completed.sort(key=lambda x: x["date"])
    return completed[-8:]


def _liquidity_label(opt_vol_raw: float, oi_raw: float | None) -> str:
    if oi_raw is None and opt_vol_raw >= 500:
        return "N/A"        # open interest unknown (#3211); under 500 contracts the volume alone says Thin
    oi_raw = oi_raw or 0
    if opt_vol_raw >= 10000 and oi_raw >= 10000:
        return "Excellent"
    if opt_vol_raw >= 500 and oi_raw >= 200:
        return "Tradeable"
    return "Thin"


def _compute_edge(hist: list[dict], em_pct: float):
    """Median absolute historical 1D move (last 4 completed) vs current implied.
    Returns (median, ratio) or (None, None) if insufficient data."""
    today_str = today_ny().isoformat()
    moves = []
    for h in hist:
        if len(moves) >= 4:
            break
        a = rule2_guidance.first_present(h, "actual_eps", "reported_eps")
        rd = str(h.get("report_date") or "")[:10]
        if a is None or rd > today_str:
            continue
        am = h.get("post_earnings_move_1d")
        if am is None:
            continue
        try:
            moves.append(abs(float(am)) * 100)
        except (ValueError, TypeError):
            pass
    if len(moves) < 3 or not em_pct or em_pct <= 0:
        return None, None
    median = statistics.median(moves)        # 4 prints: the mean of the two middle ones (#2128)
    return median, median / em_pct


def _straddle_payoff_median(hist: list[dict]):
    """Median 1-day long-straddle payoff (percent) across the last 4 completed
    prints, or None with <3 usable events. UW reports it as a decimal fraction
    of premium (0.05 = +5%); missing field -> no signal (never 0)."""
    today_str = today_ny().isoformat()
    pays = []
    for h in hist or []:
        if len(pays) >= 4:
            break
        a = rule2_guidance.first_present(h, "actual_eps", "reported_eps")
        rd = str(h.get("report_date") or "")[:10]
        if a is None or not rd or rd > today_str:
            continue
        raw = h.get("long_straddle_1d")
        if raw is None:
            continue
        try:
            pays.append(float(raw) * 100)
        except (ValueError, TypeError):
            continue
    if len(pays) < 3:
        return None
    return statistics.median(pays)


def _trade_read(direction: float, confidence: float, binary: bool, liquidity: str) -> str:
    # Only "Thin" liquidity avoids: "N/A" (no screener row) is unknown, never a reason to avoid (E2, #372).
    if binary or liquidity == "Thin":
        return "AVOID"
    if direction >= 12 and confidence >= 50:
        return "BULLISH"
    if direction <= -12 and confidence >= 50:
        return "BEARISH"
    if abs(direction) < 12:
        return "NEUTRAL"
    return "WATCH"


def _attention_score(conf: float, vol_edge: float, liquidity: str, rotation_quadrant: str, ed) -> float:
    liq = {"Excellent": 100, "Tradeable": 60, "Thin": 20}.get(liquidity, 40)
    rot = 50   # D1 (avo 17 Nov 2026): the rotation quadrant is neutral here until a backtest shows it helps
    try:
        days = (ed - today_ny()).days if ed else 999
    except TypeError:
        days = 999
    if days <= 1:
        prox = 100
    elif days <= 7:
        prox = 60
    elif days <= 30:
        prox = 30
    else:
        prox = 0
    return round(0.35 * conf + 0.25 * vol_edge + 0.20 * liq + 0.10 * rot + 0.10 * prox, 1)


def _flow_window(prints: list) -> tuple[int, float | None]:
    n = len(prints or [])
    ts = []
    for p in prints or []:
        raw = (p or {}).get("executed_at")
        if not raw:
            continue
        try:
            dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ts.append(dt)
    if len(ts) < 2:
        return n, None
    span = (max(ts) - min(ts)).total_seconds() / 3600.0
    return n, round(span, 1)


def _trade_flow_part(flow: dict, trade_read: str):
    """The trade reason's flow part: the institutional lean, only when the read is already on its side (R5 is a
    tag, "tape on the same side", never a vote; docs/module_earnings_radar/redesign.md R5). None otherwise."""
    _, _, tone = _institutional_flow_comment(flow)
    if (tone, trade_read) == ("bull", "BULLISH"):
        return "institutional bullish lean"
    if (tone, trade_read) == ("bear", "BEARISH"):
        return "institutional bearish lean"
    return None


def _institutional_flow_comment(flow: dict):
    """Deterministic institutional lean read. Returns (label, net, tone).

    The lean is read from the print side (``aggregate_flow``; docs/module_earnings_radar/redesign.md R5, review S4): net = bullish
    side premium (ask-side calls + bid-side puts) minus bearish (bid-side calls + ask-side puts), mid dropped. No
    print side served is no lean, never a call-minus-put guess. A package at or above ``INST_FLOW_MIN_NET`` is left
    out of the net and marked "(package risk)".
    """
    bull = float(flow.get("inst_bull_side", 0) or 0)
    bear = float(flow.get("inst_bear_side", 0) or 0)
    outside = float(flow.get("inst_mid", 0) or 0) + float(flow.get("inst_no_side", 0) or 0)
    package = float(flow.get("inst_package", 0) or 0)
    sweep = float(flow.get("sweep", 0) or 0)
    block = float(flow.get("block", 0) or 0)
    risk = " (package risk)" if package >= INST_FLOW_MIN_NET else ""

    if bull + bear + outside == 0:
        return ("Package flow only" + risk, 0.0, "neutral") if package else ("No institutional flow", 0.0, "neutral")
    if not flow.get("side_served"):
        return "Lean unavailable (no print side)" + risk, 0.0, "neutral"

    inst_net = bull - bear
    if abs(inst_net) < INST_FLOW_MIN_NET:
        return "Thin flow" + risk, inst_net, "neutral"

    imbalance = abs(inst_net) / (bull + bear)

    if imbalance < 0.15:
        label, tone = "Mixed institutional lean", "neutral"
    elif inst_net > 0:
        label, tone = "Institutional bullish lean", "bull"
    else:
        label, tone = "Institutional bearish lean", "bear"

    if sweep > 0 and imbalance >= 0.15:
        label = label.replace("Institutional", "Inst.") + " · sweep"
    elif block > 0 and imbalance >= 0.15:
        label = label.replace("Institutional", "Inst.") + " · block"

    return label + risk, inst_net, tone


#: Board text for the option prints UW served and nothing serves now; the store gets them from ThetaData (#1860).
WAIT_FLOW = "waiting for ThetaData (#2018 flow)"
#: The GEX levels come from ThetaData's nightly chain since 17 Dec 2026, which keeps a name's levels on the two evenings
#: before its report (``rcdata/build/options/names.REPORT_DAYS``); a name it does not hold has none (#2819).
GEX_MISSING = "GEX unavailable: no stored options for this report"
GEX_NO_CLOSE = "GEX unavailable: no stored close to compare the levels with"


def _gex_structure_label(spot, gex: dict, gex_profile: dict = None) -> str:
    """Concise structural read from spot vs gamma levels. 1% proximity = 'near'.

    ``gex_profile`` (Directionalized Volume) supplies the volume-book flip and
    magnet; when present they win over ``gex-levels`` for the regime and the
    structure text so an OI flip far from spot cannot mislabel the regime.
    """
    try:
        spot_f = float(spot)
    except (ValueError, TypeError):
        spot_f = None
    try:
        call_wall = float(gex.get("call_wall")) if gex.get("call_wall") is not None else None
        put_wall = float(gex.get("put_wall")) if gex.get("put_wall") is not None else None
        gamma_flip = float(gex.get("gamma_flip")) if gex.get("gamma_flip") is not None else None
    except (ValueError, TypeError):
        call_wall = put_wall = gamma_flip = None

    profile = gex_profile or {}
    prof_regime = profile.get("regime")
    prof_flip = profile.get("flip")
    if prof_flip is not None:
        try:
            gamma_flip = float(prof_flip)
        except (TypeError, ValueError):
            gamma_flip = gamma_flip
    magnet = profile.get("magnet") or {}

    if call_wall is None and put_wall is None and gamma_flip is None \
            and prof_regime is None and magnet.get("strike") is None:
        return GEX_MISSING
    if spot_f is None:
        return GEX_NO_CLOSE

    near = abs(spot_f) * 0.01
    parts = []
    if prof_regime == "short":
        parts.append("Negative gamma regime (volume)")
    elif prof_regime == "long":
        parts.append("Positive gamma regime (volume)")
    elif gamma_flip is not None:
        parts.append("Positive gamma regime" if spot_f > gamma_flip else "Negative gamma regime")
    if magnet.get("strike") is not None:
        side = "below" if magnet.get("side") == "below" else "above"
        parts.append(f"magnet ${magnet['strike']:.2f} {side}")
    if call_wall is not None:
        if spot_f >= call_wall:
            parts.append("At call-wall resistance")
        elif abs(spot_f - call_wall) <= near:
            parts.append("Approaching call wall")
        else:
            parts.append(f"call wall ${call_wall:.2f}")
    if put_wall is not None:
        if spot_f <= put_wall:
            parts.append("At put-wall support")
        elif abs(spot_f - put_wall) <= near:
            parts.append("Approaching put wall")
        else:
            parts.append(f"put wall ${put_wall:.2f}")

    return " · ".join(parts) if parts else GEX_MISSING


def _compute_price_action(ohlc: list[dict], ed_str: str = "", timing: str = "") -> dict[str, str]:
    """Price Action: 1D/1W/2W/4W lookbacks ENDING at the earnings release anchor.
    AM (BMO): anchor = last close strictly before ed_str.
    PM (AMC): anchor = last close <= ed_str.
    Falls back to most recent close if no anchor found."""
    by_date = {}
    for c in ohlc:
        d = str(c.get("date") or c.get("datetime", ""))[:10]
        if c.get("close"):
            by_date[d] = float(c["close"])
    dates = sorted(by_date.keys())

    if not dates:
        return {"1d": "", "1w": "", "2w": "", "4w": ""}

    is_am = timing_kind(timing) == "bmo"
    ed_str = str(ed_str or "")[:10]

    anchor_date = None
    if ed_str:
        if is_am:
            for d in reversed(dates):
                if d < ed_str:
                    anchor_date = d
                    break
        else:
            for d in reversed(dates):
                if d <= ed_str:
                    anchor_date = d
                    break
    if anchor_date is None:
        anchor_date = dates[-1]

    if anchor_date not in by_date:
        return {"1d": "", "1w": "", "2w": "", "4w": ""}

    idx = dates.index(anchor_date)
    anchor_close = by_date[anchor_date]
    if anchor_close <= 0:
        return {"1d": "", "1w": "", "2w": "", "4w": ""}

    lookbacks = {"1d": 1, "1w": 5, "2w": 10, "4w": 20}
    result = {}
    for label, k in lookbacks.items():
        j = idx - k
        if j >= 0 and by_date[dates[j]] > 0:
            pct = (anchor_close / by_date[dates[j]] - 1) * 100
            result[label] = f"{pct:+.1f}%"
        else:
            result[label] = ""
    return result


def _compute_return_since_er(hist: list[dict], closes: list[float], ohlc: list[dict],
                             ed_str: str = "", timing: str = "") -> tuple[str, str, str]:
    """Since ER chart: pre-close vs current price. N/A if not yet released.
    BMO (AM): anchor = previous trading day close. Released from the 09:30 ET open.
    AMC (PM): anchor = same trading day close. Released from that day's close (13:00 ET on a half day, #3490).
    A future event, or one today that has not been released yet, returns blanks.
    The clock is New York time (``core.calendar``), not the machine's local time."""
    import json
    now = now_ny()
    today = now.date()
    now_hour = now.hour + now.minute / 60

    # Time gate: hide if earnings not yet released
    if ed_str:
        try:
            ed_date = date.fromisoformat(str(ed_str)[:10])
            if ed_date > today:
                return "", "", ""
            if ed_date == today:
                is_am = timing_kind(timing) == "bmo"
                is_pm = not is_am  # anything not AM is PM (afterhours, amc, pm, etc.)
                if is_am and now_hour < 9.5:
                    return "", "", ""
                if is_pm and now < calendar.day_close(today):
                    return "", "", ""
        except ValueError:
            pass

    today_close = closes[-1] if closes else None
    if not today_close:
        return "", "", ""

    by_date = {}
    for c in ohlc:
        d = str(c.get("date") or c.get("datetime", ""))[:10]
        if c.get("close"):
            by_date[d] = float(c["close"])
    dates = sorted(by_date.keys())

    if not ed_str:
        return "", "", ""

    ed_str = str(ed_str)[:10]
    is_am = timing_kind(timing) == "bmo"

    pre_close = None
    pre_date = ""
    if is_am:
        for d in reversed(dates):
            if d < ed_str:
                pre_close = by_date[d]
                pre_date = d
                break
        # Fallback: use most recent close if no previous day found
        if not pre_close and dates:
            pre_close = by_date[dates[-1]]
            pre_date = dates[-1]
    else:
        # AMC: anchor = close ON earnings date. If not yet available, use most recent.
        for d in reversed(dates):
            if d <= ed_str:
                pre_close = by_date[d]
                pre_date = d
                break
        if not pre_close and dates:
            pre_close = by_date[dates[-1]]
            pre_date = dates[-1]

    if not pre_close or pre_close <= 0:
        return "", "", ""

    pct = round((today_close / pre_close - 1) * 100, 2)
    anchor_label = f"{pre_date[-5:]} M"  # M = market close (anchor is always a regular session close)

    now_label = f"{dates[-1][-5:]} M"  # the last stored close, never a live price

    chart_dates = [d for d in dates if d >= pre_date]
    if len(chart_dates) < 2:
        if dates and dates[-1] != chart_dates[0]:
            chart_dates.append(dates[-1])
        else:
            chart_dates = [chart_dates[0], chart_dates[0]]

    chart_points = []
    for d in chart_dates:
        chart_points.append([d[-5:], round(by_date[d], 2)])

    chart_json = json.dumps({
        "anchor": anchor_label, "anchor_price": round(pre_close, 2),
        "pct": pct, "now_label": now_label, "points": chart_points,
        "note": "" if timing_kind(timing) else shown.TIME_NOT_KNOWN,
    })
    return f"{anchor_label}: {pct:+.1f}%", pre_date[-5:], chart_json


def _nrc_beat(card) -> float:
    """NRC's event-beat slot: 60 a strong beat history, 45 a beat, 30 a miss, 50 neither.

    Read from R2's own result in the card's rule audit (the sign of its score, and its "strong beat" reason), not
    from the thesis text, where R2's "beat trend declining" read as a beat (review N2). A card without an R2 audit
    keeps the keyword read, "miss" before "beat".
    """
    r2 = (getattr(card, "rule_audit", None) or {}).get("rule2_guidance")
    if isinstance(r2, dict):
        score = r2.get("score")
        if not r2.get("available") or score is None or score == 0:
            return 50.0
        if score < 0:
            return 30.0
        return 60.0 if any("strong beat" in str(r).lower() for r in r2.get("reasons") or []) else 45.0
    thesis = (card.key_thesis or "").lower()
    if "strong beat" in thesis:
        return 60.0
    if "miss" in thesis:
        return 30.0
    if "beat" in thesis:
        return 45.0
    return 50.0


def nrc_from_card(card, watchlist: set = None) -> dict:
    """Build one NRC result dict from a TradeCard (live slots only)."""
    growth = max(0.0, min(100.0, 50.0 + (card.direction_score or 0) * 0.5))
    beat = _nrc_beat(card)
    # D1 (avo 17 Nov 2026): the Sector Rotation quadrant adds nothing to the score until a backtest shows it helps.
    rot_bonus = 0
    accel = nrc_acceleration(card)
    quality = nrc_quality(card)
    nrc, tier = compute_nrc_score(
        growth=growth, quality=quality, beat=beat,
        acceleration=accel, rotation_bonus=rot_bonus,
    )
    wl = watchlist or set()
    return {
        "nrc": nrc, "tier": tier,
        "growth": round(growth, 1),
        "acceleration": accel,
        "quality": None if quality is None else round(quality, 1),
        "beat": round(beat, 1),
        "watchlist": card.ticker in wl,
    }


def compute_nrc_score(growth: float = None, quality: float = None, beat: float = None,
                      acceleration: float = None, rotation_bonus: float = 0) -> tuple[float, str]:
    """NRC from live slots only. Missing slots skip their weight (no 50-fill).

    ``revision`` / ``corroboration`` were dropped — they were always 50.
    """
    from revenuechaser.core.config import NRC_WEIGHTS
    slots = {
        "growth": growth,
        "acceleration": acceleration,
        "quality": quality,
        "event": beat,
    }
    w = NRC_WEIGHTS
    live = {k: v for k, v in slots.items() if v is not None and k in w}
    tw = sum(w[k] for k in live)
    if tw <= 0:
        return 0.0, "Ignore"
    nrc = sum(w[k] * live[k] for k in live) / tw + rotation_bonus
    nrc = round(max(0, min(100, nrc)), 1)

    if nrc >= 70:
        tier = "Tier A — Revenue Catalyst"
    elif nrc >= 55:
        tier = "Tier B — Watchlist"
    elif nrc >= 40:
        tier = "Tier C — Emerging"
    else:
        tier = "Ignore"
    return nrc, tier


#: The sessions IV rank looks back over: one trading year, as UW's screener field (#1640).
IV_RANK_SESSIONS = 252
#: A name's newest stored volatility may be this many sessions old, one trading week: a thin name has evenings without a
#: quote. Older is no volatility of today (#3527: 139 names, last priced by a source that ended, some in February 2025).
IV_MAX_LAG = 5


def iv_summary(rows: list[dict], today: date | None = None) -> dict:
    """``{"iv30", "iv_rank", "iv_source"}`` of one name's 30-day ``iv_daily`` rows, or ``{}`` without any
    from the last ``IV_MAX_LAG`` sessions before ``today`` (New York's when None).

    The source whose newest session is the latest wins (a tie goes to ``uw``, whose back-filled history is the
    longer); IV rank is UW's definition, ``100 * (today - low) / (high - low)`` over the last ``IV_RANK_SESSIONS``
    sessions of that source, None when the range is flat. One source's own series only, never mixed (avo 13 Dec
    2026 00:33 Amsterdam: "Direk thetadata yi cek, ibkr ile karsilastirma"): ThetaData's rank comes from its own
    history."""
    by: dict[str, list[tuple]] = {}
    for r in rows:
        v = _safe_float(r.get("volatility"))
        if v is not None and r.get("session_date") is not None:
            by.setdefault(r.get("source"), []).append((r["session_date"], v))
    if not by:
        return {}
    source = max(by, key=lambda s: (max(d for d, _ in by[s]), s == "uw"))
    lag = store_reads._sessions_after(max(d for d, _ in by[source]), today or today_ny())
    if lag is None or lag > IV_MAX_LAG:                     # None: more sessions back than that count goes
        return {}
    series = [v for _, v in sorted(by[source])][-IV_RANK_SESSIONS:]
    lo, hi, now = min(series), max(series), series[-1]
    rank = 100.0 * (now - lo) / (hi - lo) if hi > lo else None
    return {"iv30": now, "iv_rank": rank, "iv_source": source}


def iv_from_store(tickers) -> dict:
    """``{ticker: iv_summary}`` of ``tickers`` from ``iv_daily`` (30-day rows, about 400 days back), in one read."""
    names = sorted({str(t).upper() for t in tickers or [] if t})
    if not names:
        return {}
    rows = read.iv_history(names, start=today_ny() - timedelta(days=400), days=30)
    grouped: dict[str, list[dict]] = {}
    for r in rows:
        grouped.setdefault(r["ticker"], []).append(r)
    return {t: s for t, rs in grouped.items() if (s := iv_summary(rs))}


def _safe_float(v):
    """Coerce to float, or ``None`` when missing/malformed — never a fake 0.

    A missing IV must stay unknown (not 0), or IV/RV would read as "vol cheap".
    """
    try:
        return float(v) if v not in (None, "") else None
    except (ValueError, TypeError):
        return None


def _fmt_price_float(v):
    """Coerce a price (UW returns strings) to float, or None if unavailable."""
    try:
        return float(v) if v not in (None, "") else None
    except (ValueError, TypeError):
        return None


def _fmt_int(val) -> str:
    if val is None:
        return ""
    try:
        num = int(float(val))
        if num >= 1_000_000_000:
            return f"{num/1e9:.1f}B"
        if num >= 1_000_000:
            return f"{num/1e6:.1f}M"
        if num >= 1_000:
            return f"{num/1e3:.1f}K"
        return str(num) if num else ""
    except (ValueError, TypeError):
        return str(val) if val else ""


def _fmt_gex(val) -> str:
    """Format a GEX price level as a dollar string, empty if unavailable."""
    if val is None or val == "":
        return ""
    try:
        f = float(val)
        return f"${f:.2f}"
    except (ValueError, TypeError):
        return ""


def _score_financials(ticker: str, cluster: str, records: list, why: str) -> RuleResult:
    """Score R3 from already-read ``fin_records``; ``why`` is the reason when there are none."""
    if not records:
        return RuleResult(score=None, available=False, coverage=0, reasons=[why])
    try:
        return rule3_financial.score(ticker, cluster, records)
    except Exception as e:
        logger.debug(f"R3 financials failed {ticker}: {e}")
        return RuleResult(score=None, available=False, coverage=0, reasons=["financial data unavailable"])


def _score_accounting(records: list, why: str) -> RuleResult:
    """Score R7 from already-read ``fin_records``; ``why`` is the reason when there are none."""
    if not records:
        return RuleResult(score=None, available=False, coverage=0, reasons=[why])
    try:
        return rule7_accounting.score(records)
    except Exception as e:
        logger.debug(f"R7 accounting failed: {e}")
        return RuleResult(score=None, available=False, coverage=0, reasons=["accounting data unavailable"])


def _score_sentiment(flow: dict, halves: dict | None = None) -> RuleResult:
    """R8: retail call share from flow-recent prints; the last reported call's tone is stored in shadow only.

    ``halves`` is one name's entry from ``store_reads.transcript_halves``: management's prepared remarks and Q&A
    answers of its last reported call. Their Loughran-McDonald rates go into ``raw_metrics["text_shadow"]`` (with the
    quarter and how the call was split), so the frozen rule record keeps them for the test (#1873, #1874), and they do
    **not** reach the score: the word lists R8 counted until 7 Dec 2026 were not Loughran-McDonald and the
    thresholds were never measured (#1868, avo's "B" of 7 Dec 2026). A name with or without a stored call scores the
    same.
    """
    retail_call = float(flow.get("retail_call", 0) or 0)
    inst_call = float(flow.get("inst_call", 0) or 0)
    total_call = retail_call + inst_call
    share = retail_call / total_call if total_call > 0 else None
    result = rule8_sentiment.score(retail_call_share=share)
    shadow = rule8_sentiment.text_metrics((halves or {}).get("prepared"), (halves or {}).get("qa"))
    if shadow is not None:
        shadow = {**shadow, **{k: halves.get(k) for k in ("quarter", "split", "boundary", "checked")}}
        prev = halves.get("prev") or {}
        before = rule8_sentiment.text_metrics(prev.get("prepared"), prev.get("qa")) if prev else None
        if before is not None and "tone_delta" in before and "tone_delta" in shadow:
            # The original rule's quarter-on-quarter figure (#1872): this call's tone delta minus the one before.
            shadow.update(prev_quarter=prev.get("quarter"), prev_tone_delta=before["tone_delta"],
                          tone_delta_qoq=round(shadow["tone_delta"] - before["tone_delta"], 4))
        result.raw_metrics["text_shadow"] = shadow
    return result
