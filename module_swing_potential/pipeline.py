"""Swing pipeline — broad US universe -> indicators -> screeners -> ranking -> payload.

Two-phase:
  1. Reuse the Asymmetric Growth Hunter's universe (the SEC exchange file's
     Nasdaq / NYSE / CBOE rows with Yahoo screener quotes joined on, cached), then the
     7-A prefilter (price and dollar volume on D04's quotes, ``core.screen_common.prefilter``).
  2. Two years of D01 bars per kept ticker (threaded; levels nominal, returns adjusted,
     ``screen_common.load_bars``) -> indicators -> 3 screeners -> RS/quality ranking over every
     scored name -> every LONG setup -> JSON payload. No shortlist cap and no top-N cut (#383 R3 C12, card C).

Market-cap filtering is NOT applied here — it is applied client-side with the
same buckets as the Growth Hunter. Dynamic metrics (universe_total, per-gate
pass counts, avg_quality) are computed from the live run.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from revenuechaser.core.index_registry import annotate_cards
from revenuechaser.core import calendar, job_control, price_hygiene, screen_common
from revenuechaser.core import universe as _universe
from revenuechaser.core.reporting_common import write_artifact
from revenuechaser.core.taxonomy import assign_themes

from . import config
from . import settings as swing_settings
from revenuechaser.core.scan_quality import ohlc_drop_reason
from .indicators import compute_indicators, normalize_ohlcv, return_measures
from .reclaim import STOCK_TYPES, reclaim
from .ranking import composite, execution_levels, ma_alignment, percentile_ranks, quality_403030, return_ranks
from .screeners import evaluate_direction, evaluate_minervini, evaluate_qullamaggie, evaluate_weinstein

_METHOD_KEYS = ("minervini", "weinstein", "qullamaggie")

logger = logging.getLogger(__name__)


def _to_float(v) -> float | None:
    try:
        if v is None:
            return None
        f = float(v)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def data_as_of() -> str | None:
    """The D01 date of the names this board last scored (the chip, ``core/provenance.py``; K7, #383 R3)."""
    from revenuechaser.core import provenance
    return provenance.data_as_of("module_swing_potential")


def fetch_universe_stats(refreshed_by: str | None = None,
                         refresh: bool = False,
                         no_fetch: bool = False) -> tuple[list[dict], dict]:
    return _universe.universe_with_stats(board="swing_potential")


def prefilter(rows: list[dict], eff=None) -> screen_common.Prefiltered:
    """The 7-A prefilter with this board's thresholds (``core.screen_common.prefilter``).

    The price and dollar-volume floors are the effective settings (#384 SW-S4): a saved override applies to
    the next Fetch, a default is still read from ``config`` at call time.
    """
    e = eff or swing_settings.effective()
    return screen_common.prefilter(rows, e.prefilter_cfg())


def _compute_row(row: dict, spy_df, no_fetch: bool = False, spine: dict | None = None,
                 drops: list | None = None) -> dict | None:
    """One ticker's row, or None. ``drops`` (a list) collects the reason for each None (#205)."""
    def _drop(reason: str):
        if drops is not None:
            drops.append(reason)
        return None

    t = row["ticker"]
    df, adjusted = screen_common.load_bars(t)          # D01: levels nominal, returns adjusted (C12, D3)
    if df.empty:
        return _drop("no_bars")
    reason = ohlc_drop_reason(df)
    if reason:
        return _drop(reason)
    ind = compute_indicators(df, spy_df, returns_df=adjusted)
    if ind.get("price") is None:
        return _drop("no_price")

    # #645 (avo 10 Nov, option A): the name is the spine's, never Yahoo's ``.info`` (Swing review F1, 17 Nov).
    name = row.get("name") or ""
    # R5 (#88), #266: the sector and industry are the spine's (UW's two levels); the vendor ``.info`` ones never
    # fill the row's own fields. The theme labels are the pinned NMF medium run (C21, #383).
    gics = _universe.gics_of(t, _universe.spine_gics([t]) if spine is None else spine)
    themes = assign_themes(t)
    earnings_date = _to_float((row.get("quote") or {}).get("earningsTimestampStart"))

    stale = bool(df.attrs.get("stale"))
    # #1834 N2: stocks only, and only on the newest session: an older last bar would list a cross of another day.
    crossed = reclaim(df) if row.get("security_type") in STOCK_TYPES and not stale else None

    return {
        "ticker": row["ticker"],
        "name": name,
        "market_cap": _to_float(row.get("market_cap")),
        "sector": gics.sector,
        "industry": gics.industry,
        "themes": themes,
        "earnings_date": earnings_date,
        "ind": ind,
        "ohlc_stale": stale,
        "reclaim": crossed,
    }


def rank_only(tickers: list[str], spy_df, now=None) -> list[dict]:
    """The names the price and volume floors cut, as rank-only rows (``{ticker, ind}`` with the two ranked returns,
    #2401): one with 252 bars, a bar of SPY's newest session and no price-hygiene flag, as a scored name has. They
    are ranked against and never scored, stored or shown. ``now`` is the scan's clock. An unreadable chunk gives no
    pool at all: a part of it would move the ratings, and the scan stands without it."""
    if spy_df is None or spy_df.empty:
        return []                                       # no RS for anyone: momentum ranks the scored names, as before
    out: list[dict] = []
    spy, session, now = normalize_ohlcv(spy_df)["Close"], spy_df.index[-1].date(), now or calendar.now_ny()
    for i in range(0, len(tickers), screen_common.BARS_CHUNK):
        if job_control.stop_requested():
            job_control.stop_pool([])
        try:
            bars = screen_common.load_bars_many(tickers[i:i + screen_common.BARS_CHUNK], now)
        except Exception as exc:  # noqa: BLE001 - a failed read never costs the finished scan
            logger.warning("swing: ratings rank the scored names only, the cut names' bars are unread: %s", exc)
            return []
        for t, (nominal, adjusted) in bars.items():
            try:
                if (ohlc_drop_reason(nominal) or nominal.index[-1].date() != session
                        or price_hygiene.evaluate(nominal, adjusted)):
                    continue
                out.append({"ticker": t, "ind": return_measures(normalize_ohlcv(adjusted)["Close"], spy)})
            except Exception as exc:  # noqa: BLE001 - one ticker never aborts the scan (#147 U5)
                logger.warning("swing: %s left out of the rank population: %s", t, exc)
    return out


def _known_passes(gate: dict) -> int:
    """The number of KNOWN-passed rules in a gate (#384 SW-S1): an unknown rule never counts."""
    return sum(1 for r in gate.get("rules", []) if r.get("passed") is True)


def _slim_gate(gate: dict) -> dict:
    """A candidate's gate without the static text: the card renders it from ``GATE_SPEC`` (#384 SW-S2).

    Per rule only ``id`` / ``passed`` / ``actual`` stay; a Refresh of an old stored payload still renders its own
    label (``report.py`` falls back to the row's ``label`` when ``GATE_SPEC`` has no entry).
    """
    return {
        "passed": bool(gate["passed"]),
        "score": gate["score"],
        "rules": [{"id": r["id"], "passed": r["passed"], "actual": r.get("actual")}
                  for r in gate.get("rules", [])],
    }


def build_payload(results: list[dict], top_n: int | None = None, run_stats: dict = None, eff=None,
                  rank_pool: list[dict] | None = None) -> dict:
    """The board payload. Every candidate is a LONG setup that passes the direction gate and one method (#384 SW-S1);
    ``top_n`` cuts only when given. ``eff`` is the run's effective settings (#384 SW-S4), resolved once here when
    the caller has none. ``rank_pool`` (``rank_only``) joins the RS and momentum percentiles only (#2401).
    ``reclaims`` holds the scored names with a Reclaim (``reclaim``), whatever else they pass: v2's second list. v1's
    page does not read it. A run whose bars are behind (more stale names than ``STALE_DROP_MAX_SHARE``) has no such
    key: an empty list would say that no name crossed, when the session was not read."""
    e = eff or swing_settings.effective()
    run_stats = run_stats or {}
    results = results or []

    rs_pct = return_ranks(results, "rs_vs_spy_12m", rank_pool)
    mom_pct = return_ranks(results, "mom_12_1", rank_pool)
    prox_pct = percentile_ranks([(r["ticker"], r["ind"].get("within_52w_high_pct")) for r in results])
    cons_pct = percentile_ranks([(r["ticker"], r["ind"].get("consistency_6m")) for r in results])

    passing = {"minervini": 0, "weinstein": 0, "qullamaggie": 0, "direction": 0}
    candidates, reclaims = [], []
    direction_failed: list[str] = []          # passed a method, failed the direction rule: the funnel names them
    # #116 flags: a flagged name is dropped by ``run_screen`` under the cap, so a flag that reaches a card is one
    # the cap kept (above ``price_hygiene.DROP_MAX_SHARE`` nothing drops). The card says so (Swing review F6).
    price_flag = {t: k for k, names in (run_stats.get("price_flags") or {}).items() for t in names}
    for r in results:
        t = r["ticker"]
        ind = r["ind"]
        rs_rating = rs_pct.get(t)
        gates = {
            "minervini": evaluate_minervini(ind, rs_rating, eff=e),
            "weinstein": evaluate_weinstein(ind, eff=e),
            "qullamaggie": evaluate_qullamaggie(ind, eff=e),
            "direction": evaluate_direction(ind),
        }
        for k in passing:
            if gates[k]["passed"]:
                passing[k] += 1

        methods = [k for k in _METHOD_KEYS if gates[k]["passed"]]
        direction_ok = bool(gates["direction"]["passed"])
        if methods and not direction_ok:
            direction_failed.append(t)
        setup = direction_ok and bool(methods)          # direction required, at least one method (#384 SW-S1)
        crossed = r.get("reclaim")
        if not setup and not crossed:
            continue

        quality = quality_403030(_known_passes(gates["minervini"]), _known_passes(gates["weinstein"]),
                                 _known_passes(gates["qullamaggie"]))
        momentum = composite(mom_pct.get(t), prox_pct.get(t), cons_pct.get(t), eff=e)
        levels = execution_levels(ind, eff=e)
        card = {
            "ticker": t,
            "name": r.get("name", ""),
            "price": ind["price"],
            "change_pct": ind.get("change_pct"),
            "change_1w": ind.get("change_1w"),
            "change_1m": ind.get("change_1m"),
            "market_cap": r.get("market_cap"),
            "sector": r.get("sector"),
            "industry": r.get("industry", ""),
            "themes": r.get("themes") or [],
            "earnings_date": r.get("earnings_date"),
            "quality": quality,
            "momentum": momentum,
            "direction_ok": direction_ok,
            "methods": methods,
            "bucket": "+".join(methods),
            "rs_rating": rs_rating,
            "ma_alignment": ma_alignment(ind),
            "entry": levels["entry"],
            "target": levels["target"],
            "stop": levels["stop"],
            "rr": levels["rr"],
            "atr": levels.get("atr"),
            "gates": {k: _slim_gate(v) for k, v in gates.items()},
            # Swing review F15: above the stale-drop cap a stale name is scored; its card says so.
            **({"ohlc_stale": True} if r.get("ohlc_stale") else {}),
            **({"price_flag": price_flag[t]} if t in price_flag else {}),
        }
        if setup:
            candidates.append(card)
        if crossed:
            reclaims.append({**card, **crossed})

    candidates.sort(key=lambda c: (-c["quality"],
                                   -(c["momentum"] if c["momentum"] is not None else float("-inf")),
                                   c["ticker"]))
    run_stats["passed_screens"] = len(candidates)       # before any top_n cut (the C16 funnel)
    quals = [c["quality"] for c in candidates if c["quality"] is not None]
    avg_quality = round(sum(quals) / len(quals), 2) if quals else None  # every passing candidate, before any top_n cut (#2260 BC-SWING-M3-w)
    # The C16 funnel: names that passed a method but not the direction rule are their own step, not "passed none
    # of the board's three screens" (#384 review).
    run_stats["screen_drops"] = [("direction_failed", "Passed a method but not the direction rule (50-day MA ≥ "
                                  "200-day MA, 3-month return ≥ 0)", direction_failed)]
    if top_n:
        candidates = candidates[:top_n]
    reclaims.sort(key=lambda c: (-c["below_sessions"], c["ticker"]))       # the longest time below first
    annotate_cards(candidates + reclaims)
    behind = sum(1 for r in results if r.get("ohlc_stale")) > screen_common.STALE_DROP_MAX_SHARE * len(results)

    regime = run_stats.get("regime")
    return {
        "generated_at": _now(),
        "data_as_of": run_stats.get("data_as_of"),
        "selection_version": config.SELECTION_VERSION,
        "regime": regime,
        # every stored row; the tile shows summary.filtered_universe (#2260 BC-SWING-M1-w)
        "universe_total": run_stats.get("raw_universe", len(results)),
        "universe_generated_at": run_stats.get("universe_generated_at"),
        "universe_refreshed_by": run_stats.get("universe_refreshed_by"),
        "universe_partial": bool(run_stats.get("universe_partial")),
        "passing": passing,
        "avg_quality": avg_quality,
        "no_data": False,
        "data_quality": {"stale_ohlc": run_stats.get("stale_ohlc", 0),
                         # SPY's frame, the only one ``load_ohlc`` can still refuse (review 8): 0 or 1
                         "short_refetch_refused": int(bool(run_stats.get("spy_short_refetch_refused"))),
                         "spy_stale": bool(run_stats.get("spy_stale")),
                         "dropped": run_stats.get("dropped") or {}},
        "summary": {
            "stale_ohlc": run_stats.get("stale_ohlc", 0),
            "spy_stale": bool(run_stats.get("spy_stale")),
            "spy_missing": bool(run_stats.get("spy_missing")),
            "regime": regime,
            "spy_price": run_stats.get("spy_price"),
            "spy_sma200": run_stats.get("spy_sma200"),
            "spy_3m_return": run_stats.get("spy_3m_return"),
            "filtered_universe": run_stats.get("filtered_universe"),
            "out_of_universe": run_stats.get("out_of_universe"),
            "hygiene": run_stats.get("hygiene"),
            "excluded_types": run_stats.get("excluded_types", 0),
            "no_spine_gics": run_stats.get("no_spine_gics", 0),
            "data_short": run_stats.get("data_short"),
            "passing": passing,
            "avg_quality": avg_quality,
            "rs_ranked": len(rs_pct),          # how many names the RS rating is a percentile of (#2401)
            "top_n": len(candidates),
        },
        "candidates": candidates,
        **({} if behind else {"reclaims": reclaims}),
        "settings": e.payload(),               # the run's thresholds: card text and ledger version read these
    }


def run_scan(uw=None, top_n: int = None, refresh_universe: bool = False,
             no_fetch: bool = False, rows_sink: dict | None = None) -> dict:
    """End-to-end scan; returns the JSON payload. ``uw`` is unused.

    ``refresh_universe=True`` re-fetches the shared ticker universe; otherwise the
    cached universe is reused. ``no_fetch=True`` (a Refresh) scores nothing: it returns
    the payload the last Fetch recorded (K4, ``screen_common.stored_payload``), and no
    network is touched. The shared body is ``core.screen_common.run_screen``.
    ``rows_sink`` (a dict) receives the score and gate rows a Fetch persisted (``scores.persist``), for the result
    history; a Refresh persists nothing and leaves it empty.
    """
    from . import scores
    cut: list[str] = []            # the names the two floors dropped, ranked against but not scored (#2401)
    baseline: dict = {}            # the scan's SPY frame and clock, for the cut names' bars
    extra: dict = {}               # empty without a pool, so a plain call stays as it was (stand-ins keep working)

    def prefilter_and_cut(rows):
        pf = prefilter(rows)
        cut.extend(t for k in ("low_price", "low_dollar_volume") for t in pf.drops.get(k, []))
        return pf

    def load_spy():
        baseline.update(now=calendar.now_ny(), spy_df=screen_common.load_spy())
        return baseline["spy_df"]

    def build(results, top_n=None, run_stats=None):
        if results and cut:
            extra["rank_pool"] = rank_only(cut, **baseline)
        return build_payload(results, top_n=top_n, run_stats=run_stats, **extra)

    def persist(results):
        return scores.persist(results, **({} if rows_sink is None else {"sink": rows_sink}), **extra)

    # The settings are resolved once and pinned for the whole run (Swing review finding 2): prefilter /
    # build_payload / persist each still call ``effective()``, and all of them get these.
    with swing_settings.pinned(swing_settings.effective()) as eff:
        payload = screen_common.run_screen(
            board="swing", refreshed_by="Swing Potential", cfg=config,
            load_universe=fetch_universe_stats, prefilter=prefilter_and_cut,
            load_spy=load_spy,
            compute_row=_compute_row, build_payload=build, persist=persist,
            top_n=top_n, refresh_universe=refresh_universe, no_fetch=no_fetch,
            history_board="module_swing_potential", saved=config.SWING_JSON,
            operating_only=eff.operating_only)
    return payload


def save_payload(payload: dict) -> str:
    write_artifact(config.SWING_JSON, json.dumps(payload, ensure_ascii=False))
    return str(config.SWING_JSON)
