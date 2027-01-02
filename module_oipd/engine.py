"""Implied Probability (OIPD) engine — option chain -> SVI surface -> risk-neutral PDF.

**The board's path is** :func:`build`: it reads one session's chain from the nightly options build
(``options.duckdb`` ``option_eod``, through ``rcdata.read``) for a name the build stores a quoted chain for (the option
watch list, the evening's earnings set) and makes no provider call (avo's decision B, 10 Nov 2026; F2, 18 Nov 2026).
Its spot is the session's close and its discount rate the stored FRED 10-year yield of that session
(``macro.dgs10``, ``session_risk_free``; avo's decision of 10 Nov 2026, #644), the 4% constant only as a fallback.

The older UW path (``run``, ``fetch_result`` and the board's own ``oipd_chain`` / ``oipd_meta`` store) was removed
with that store (#1422, avo 4 Dec 2026 "sil"): nothing had called it since #1059.

The fit itself is pure numpy/scipy (``opd_math``) and deterministic.
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timezone

import numpy as np

from revenuechaser.core import calendar
from revenuechaser.core.config import to_float

from . import config, expiry_map, opd_math, uw_chain

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _today() -> str:
    """The latest complete session: the ``as_of`` when no spot candle dates the run (#382)."""
    return calendar.latest_complete_session().isoformat()


def _curve_view(curve: opd_math.ProbCurve, n: int = 121) -> dict:
    """Down-sample the density/CDF to a display window around the bulk of mass."""
    lo = curve.quantile(0.005)
    hi = curve.quantile(0.995)
    mask = (curve.S >= lo) & (curve.S <= hi)
    S, pdf, cdf = curve.S[mask], curve.price_pdf[mask], curve.cdf[mask]
    if S.size > n:
        idx = np.linspace(0, S.size - 1, n).round().astype(int)
        S, pdf, cdf = S[idx], pdf[idx], cdf[idx]
    return {
        "S": [round(float(v), 4) for v in S],
        "pdf": [round(float(v), 8) for v in pdf],
        "cdf": [round(float(v), 6) for v in cdf],
    }


def _smile_view(contracts: list[dict], params: dict, F: float, T: float, r: float,
                n: int = 121) -> dict:
    k_mkt, iv_mkt = [], []
    for c in contracts:
        if c["strike"] <= 0:
            continue
        # The marker is the fit's own solved IV (the price's, not the vendor's) so the dots and
        # the fitted curve answer the same question (#382).
        iv = uw_chain.contract_iv(c, F, T, r)
        if iv is None or not (0.0 < iv < 5.0):
            continue
        k_mkt.append(float(np.log(c["strike"] / F)))
        iv_mkt.append(float(iv))
    if k_mkt:
        lo, hi = min(k_mkt), max(k_mkt)
    else:
        lo, hi = -0.5, 0.5
    k_fit = np.linspace(lo, hi, n)
    svi = {kk: params[kk] for kk in ("a", "b", "rho", "m", "sigma")}
    w = opd_math.svi_w(k_fit, **svi)
    iv_fit = np.sqrt(np.clip(w, 0.0, None) / T) if T > 0 else np.zeros_like(k_fit)
    return {
        "k_mkt": [round(v, 5) for v in k_mkt],
        "iv_mkt": [round(v, 5) for v in iv_mkt],
        "k_fit": [round(float(v), 5) for v in k_fit],
        "iv_fit": [round(float(v), 5) for v in iv_fit],
    }


def _past_quotes(p05: float, p95: float, lo: float, hi: float) -> str | None:
    """What the board says of an expiry whose 5 % or 95 % point lies outside the strikes ``lo`` to ``hi`` it was fitted
    on: there no quote holds the curve, and curves that fit the quotes alike differ widely (#2773). None: both inside."""
    past = [(name, x) for name, x in (("5%", p05), ("95%", p95)) if not lo <= x <= hi]
    if not past:
        return None
    if len(past) == 2:
        where = f"The 5% and 95% points lie outside the quoted strikes used ({lo:g} to {hi:g})"
    else:
        name, x = past[0]
        side = f"below the lowest quoted strike used ({lo:g})" if x < lo else f"above the highest quoted strike used ({hi:g})"
        where = f"The {name} point lies {side}"
    return where + ": an estimate of the curve, not something the quotes say."


def _fit_expiry(expiry: str, contracts: list[dict], spot: float, r: float,
                asof: str, svi: dict | None = None, *, quote_filter: bool = False) -> tuple[dict | None, str | None]:
    d = uw_chain.dte(asof, expiry)
    if d is None or d <= 0:
        return None, f"{expiry}: no valid DTE"
    if quote_filter or any("quote_cutoff" in c for c in contracts):
        contracts = uw_chain.filter_session_quotes(contracts, asof)
    T = d / 365.0
    F = uw_chain.infer_forward([c for c in contracts if uw_chain.two_sided(c)], T, r, spot)
    if not np.isfinite(F) or F <= 0:
        return None, f"{expiry}: no forward (no quoted put/call pairs)"

    inputs = uw_chain.fit_inputs(contracts, F, config.MAX_REL_SPREAD)
    ks, ws, strikes = [], [], []
    for c in inputs:
        iv = uw_chain.contract_iv(c, F, T, r)
        if iv is None:
            continue
        ks.append(float(np.log(c["strike"] / F)))
        ws.append(iv * iv * T)
        strikes.append(float(c["strike"]))
    if len(ks) < config.MIN_CONTRACTS:
        return None, f"{expiry}: only {len(ks)} usable strikes (< {config.MIN_CONTRACTS})"

    params = opd_math.fit_svi(ks, ws, g_floor=config.G_FLOOR,
                              penalty_weight=config.PENALTY_WEIGHT, guard_n=config.GUARD_N, min_bend=config.MIN_BEND,
                              **{key: config.GRID[key] for key in ("min_half_width", "sd_mult", "half_cap")})
    if params is None:
        return None, f"{expiry}: SVI fit failed"
    if svi is not None:                        # the fitted parameters, for the result history (#382)
        svi[expiry] = {k: float(params[k]) for k in ("a", "b", "rho", "m", "sigma")}
    # A negative g_min is not fatal — the board renders and flags it in the
    # skew KPI — so the expiry is kept rather than dropped.
    curve = opd_math.ProbCurve(expiry, T, F, params, r, **config.GRID)
    st = curve.stats()
    atm = opd_math.atm_iv(params, T)
    tail_ratio = (math.log(st["p95"] / st["p05"]) / (2 * 1.645 * atm * math.sqrt(T))
                  if atm and st["p05"] > 0 and st["p95"] > 0 else None)
    greeks = opd_math.atm_greeks(params, T, r, F)
    # With no spot (UW returned no regular-session bar) the fit stands on the
    # chain's forward; only the spot-relative probabilities are unknown.
    if spot is not None:
        up10, dn10 = spot * 1.10, spot * 0.90
        spot_probs = {
            "prob_below_spot": round(curve.prob_below(spot), 4),
            "prob_above_spot": round(curve.prob_above(spot), 4),
            "p_up10": round(curve.prob_above(up10), 4),
            "p_down10": round(curve.prob_below(dn10), 4),
        }
    else:
        spot_probs = dict.fromkeys(("prob_below_spot", "prob_above_spot", "p_up10", "p_down10"))
    entry = {
        "date": expiry, "dte": d, "T": round(T, 6),
        "forward": round(F, 4), "n": len(ks),
        "quoted": [min(strikes), max(strikes)],
        "past_quotes": _past_quotes(st["p05"], st["p95"], min(strikes), max(strikes)),
        "atm_iv": round(atm, 4) if atm else None,
        "g_min": round(params["g_min"], 5),
        "g_min_window": round(curve.g_min_window, 5),
        "clipped_pct": round(100.0 * curve.clipped_mass, 3),
        "cut_pct": round(100.0 * curve.cut_mass, 3),
        "min_var": round(curve.min_var, 6),
        **{f"density_{k}": v for k, v in opd_math.density_check(
            params["g_min"], curve.g_min_window, 100.0 * curve.clipped_mass, curve.min_var,
            config.CLIP_FLAG_PCT, tail_ratio, config.TAIL_FLAG_RATIO, config.G_FLAG_TOL,
            100.0 * curve.cut_mass, config.CUT_FLAG_PCT).items()},
        "tail_ratio": round(tail_ratio, 3) if tail_ratio is not None else None,
        "rmse": round(params["rmse"], 6),
        "mean": round(st["mean"], 4),
        "quantiles": {kk: round(st[kk], 4) for kk in
                      ("p05", "p10", "p25", "median", "p75", "p90", "p95")},
        **spot_probs,
        "greeks": {kk: round(float(v), 6) for kk, v in greeks.items()},
        "curve": _curve_view(curve),
        "smile": _smile_view(inputs, params, F, T, r),
    }
    return entry, None


def _fit_payload(ticker: str, contracts: list[dict], meta: dict,
                 warnings: list[str], svi: dict | None = None) -> dict:
    spot = meta.get("spot")
    r = meta.get("risk_free") or config.RISK_FREE_RATE
    asof = meta.get("as_of") or _today()

    by_expiry: dict[str, list[dict]] = {}
    for c in contracts:
        by_expiry.setdefault(c["expiry"], []).append(c)

    entries, curves = [], []
    quote_filter = meta.get("chain_source") in QUOTE_SOURCES
    for expiry in sorted(by_expiry):
        chain, dropped = uw_chain.one_root(by_expiry[expiry])
        if dropped:
            warnings.append(f"{expiry}: fitted the {chain[0].get('root')} chain; left out {', '.join(dropped)} "
                            "(a separate contract with its own settlement, e.g. SPX AM)")
        entry, err = _fit_expiry(expiry, chain, spot, r, asof, svi, quote_filter=quote_filter)
        if err:
            warnings.append(err)
            continue
        entries.append(entry)

    payload = {
        "ticker": ticker,
        "asof": asof,
        "spot": spot,
        "risk_free": r,
        # Where that rate came from: "dgs10" with the observation's date, or "default" (#644). The token is the
        # series and not the need name on purpose: a board that has not declared its reads may not name a catalog
        # need in its source (``rcdata/needs/boards.undeclared_uses``), and this board's migration is its own PR.
        "risk_free_source": meta.get("risk_free_source") or "default",
        "risk_free_as_of": meta.get("risk_free_as_of"),
        "source": meta.get("source") or "Unusual Whales",
        "chain_source": meta.get("chain_source") or "uw",
        "oi_date": meta.get("oi_date"),
        "no_oi_share": meta.get("no_oi_share"),
        "quote_cutoff_ny": meta.get("quote_cutoff_ny"),
        "generated_at": _now(),
        "fetched_at": meta.get("fetched_at"),
        "horizon_days": meta.get("horizon_days"),
        "n_contracts": len(contracts),
        "model_version": config.model_version(),
        "expiries": entries,
        "fan": None,
        "warnings": warnings,
        "error": None,
    }
    fanned = [e for e in entries if not e["density_flag"]]   # a flagged density is shown muted, never fanned
    if len(fanned) < len(entries):
        warnings.append(f"{len(entries) - len(fanned)} flagged expir{'y' if len(entries) - len(fanned) == 1 else 'ies'} "
                        "left out of the fan: " + "; ".join(f"{e['date']} {e['density_note']}"
                                                            for e in entries if e["density_flag"]))
    if fanned:
        # Fan chart from the trustworthy fitted curves (quantiles across expiries).
        fan = {"expiries": [e["date"] for e in fanned],
               "dte": [e["dte"] for e in fanned],
               "quantiles": {
                   q: [e["quantiles"][k] for e in fanned]
                   for q, k in (("0.05", "p05"), ("0.25", "p25"),
                                ("0.50", "median"), ("0.75", "p75"),
                                ("0.95", "p95"))},
               "spot_ref": [e["forward"] for e in fanned]}
        payload["fan"] = fan
    if contracts and not any(uw_chain.two_sided(c) for c in contracts):
        payload["error"] = (f"The stored {ticker} chain of {asof} carries no two-sided quote (no bid on any of "
                            f"{len(contracts):,} contracts), so nothing is fitted: the fit uses quotes, never last "
                            "trades or the vendor's IV.")
    if not entries and not payload["error"]:
        payload["error"] = (
            f"No expiry could be fitted for {ticker}."
            + ((" " + "; ".join(warnings)) if warnings else "")
        )
    return payload


def _empty_payload(ticker: str, message: str) -> dict:
    return {
        "ticker": ticker, "asof": _today(), "spot": None,
        "risk_free": config.RISK_FREE_RATE, "risk_free_source": "default", "risk_free_as_of": None,
        "source": "Unusual Whales",
        "generated_at": _now(), "fetched_at": None, "horizon_days": None,
        "n_contracts": 0, "expiries": [], "fan": None,
        "warnings": [], "error": message,
    }


# ── the nightly build (decision B; #2001 Alpaca option_quote) ────────────────────────────────────────────────
def list_names() -> list[str]:
    """The names the build stores a quoted chain for: the option watch list (``read.watched``, the one list source;
    strict, so an unreadable list raises ``read.JobListUnreadable``) without SPX, plus the names on the newest
    ``option_quote`` session."""
    from revenuechaser.rcdata import read
    # Not SPX: SPY stands for the S&P 500 here (avo's G1, 18 Nov 2026; #1061; SPX is not on Alpaca).
    names = set(read.watched("option")) - {"SPX"}
    names.update(t for t in read.option_quote_tickers() if t != "SPX")
    return sorted(names)


def thin_names() -> list[str]:
    """Names on the newest ``option_quote`` session with no expiry the fit could use (fewer than MIN_CONTRACTS usable
    quotes on every expiry): the picker greys them, they stay selectable (avo 10 Dec 2026)."""
    from revenuechaser.rcdata import read
    fit = set(read.option_quote_tickers(min_usable=config.MIN_CONTRACTS, min_dte=config.MIN_DTE,
                                        max_dte=config.MAX_DTE, max_rel_spread=config.MAX_REL_SPREAD))
    return [t for t in read.option_quote_tickers() if t not in fit]


def _iso_time(epoch) -> str | None:
    try:
        return datetime.fromtimestamp(float(epoch), timezone.utc).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return None


def stored_chain(ticker: str, session: str | None = None) -> tuple[str | None, list[dict], float | None, str | None]:
    """``(session, contracts, spot, fetched_at)`` of one name's stored chain: ``option_quote`` (ThetaData or Alpaca) if it holds
    rows for the name (and ``session`` when given), else ``option_eod`` (Unusual Whales). Spot is the row's ``spot``
    on ``option_quote``; on ``option_eod`` it is ``option_daily.close``, else ``option_strike.price`` (earnings set)."""
    from revenuechaser.rcdata import read
    qrows = read.option_quotes(ticker, session)
    if qrows:
        day = str(qrows[0]["session_date"])[:10]
        spot = next((to_float(r.get("spot")) for r in qrows if r.get("spot") is not None), None)
        fetched = max((r["fetched_at"] for r in qrows if r.get("fetched_at") is not None), default=None)
        return day, uw_chain.map_quote_rows(qrows), spot, _iso_time(fetched)
    rows = read.option_chain(ticker, session)
    if not rows:
        return None, [], None, None
    day = str(rows[0]["session_date"])[:10]
    spot = next((to_float(r.get("close")) for r in read.option_daily(ticker, day, day) if r.get("close")), None)
    if spot is None:
        spot = next((to_float(r.get("price")) for r in read.option_strikes(ticker, day, "earnings")
                     if r.get("price")), None)
    fetched = max((r["fetched_at"] for r in rows if r.get("fetched_at") is not None), default=None)
    return day, uw_chain.map_rows(rows), spot, _iso_time(fetched)


#: ``option_quote`` sources and their banner text (#2012), ``{close}`` the session's close (``uw_chain.close_ny``).
#: The ThetaData spot is the stored close (measured 17 Dec 2026: 177 of 177 names of the 15 Dec session equal
#: ``price_bars_daily.close``).
QUOTE_TEXT = {"alpaca": "Alpaca indicative quotes; spot is the {close} close",
              "thetadata": "ThetaData quotes at the close cutoff; spot is the {close} close"}
QUOTE_SOURCES = tuple(QUOTE_TEXT)


def _source_meta(contracts: list[dict]) -> dict:
    """Session source label and quote metadata (Alpaca or ThetaData) derived from the mapped contracts."""
    source = next((c["quote_source"] for c in contracts if c.get("quote_source") in QUOTE_SOURCES), None)
    if source is None:
        return {"source": "Unusual Whales, nightly options build", "chain_source": "uw",
                "oi_date": None, "no_oi_share": None, "quote_cutoff_ny": None}
    cut_dt = next((dt for c in contracts if (dt := uw_chain.parse_instant(c.get("quote_cutoff"))) is not None), None)
    cutoff_ny = cut_dt.astimezone(calendar.NY).strftime("%H:%M") if cut_dt is not None else None
    oi_dates = [c["oi_date"] for c in contracts if c.get("oi_date")]
    oi_date = max(oi_dates) if oi_dates else None
    no_oi = sum(1 for c in contracts if c.get("open_interest") is None)
    no_oi_share = round(no_oi / len(contracts), 4) if contracts else None
    close = uw_chain.close_ny(cut_dt.astimezone(calendar.NY).date() if cut_dt is not None else None)
    parts = [QUOTE_TEXT[source].format(close=close)]
    if cutoff_ny and cutoff_ny > close:         # an ETF's options trade 15 minutes longer
        parts.append(f"option quotes to {cutoff_ny}")
    if oi_date:
        parts.append(f"OI as of {oi_date}")
    if no_oi_share is not None:
        parts.append(f"{no_oi_share:.1%} without OI")
    return {"source": " · ".join(parts), "chain_source": source,
            "oi_date": oi_date, "no_oi_share": no_oi_share, "quote_cutoff_ny": cutoff_ny}


def pick_expiries(contracts: list[dict], asof: str) -> list[dict]:
    """The contracts of the expiries a fit uses: ``MIN_DTE``-``MAX_DTE`` days out, the ``MAX_EXPIRIES`` with the most
    open interest (the rule the UW fetch applied to the breakdown; the stored chain holds every expiry)."""
    oi: dict[str, float] = {}
    for c in contracts:
        d = uw_chain.dte(asof, c["expiry"])
        if d is not None and config.MIN_DTE <= d <= config.MAX_DTE:
            oi[c["expiry"]] = oi.get(c["expiry"], 0.0) + (c.get("open_interest") or 0.0)
    keep = set(sorted(oi, key=lambda e: (-oi[e], e))[:config.MAX_EXPIRIES])
    return [c for c in contracts if c["expiry"] in keep]


def session_risk_free(session: str | None) -> tuple[float, str, str | None, str | None]:
    """``(rate, source, as_of, warning)`` for a chain's session: the stored FRED 10-year yield of that session
    (``macro.dgs10``, avo's decision of 10 Nov 2026, #644), else the constant with a warning the board shows.

    The yield discounts every fitted expiry (``opd_math.black76_price``, the forward and the greeks), so the board
    says which day's yield it stood on rather than implying a rate it did not use.
    """
    from revenuechaser.core import risk_free
    held = risk_free.stored_dgs10(session, config.RISK_FREE_MAX_AGE_DAYS)
    if held is None:
        return (config.RISK_FREE_RATE, "default", None,
                f"No stored 10-year Treasury yield within {config.RISK_FREE_MAX_AGE_DAYS} days of "
                f"{session or 'this session'}; the fit discounts at the {config.RISK_FREE_RATE:.0%} default.")
    return held["value"], "dgs10", held["as_of"], None


def _skew(entries: list[dict], contracts: list[dict]) -> list[dict]:
    """Put minus call volatility at 25 delta of every fitted expiry, on the root that was fitted (#3260): SPX Gamma's own
    reading of it, None where either side has no such contract."""
    from revenuechaser.module_spx_gamma.chains import delta25_skew
    by: dict[str, list[dict]] = {}
    for c in contracts:
        by.setdefault(c["expiry"], []).append({**c, "type": c["option_type"]})
    found = {e["date"]: delta25_skew(uw_chain.one_root(by[e["date"]])[0]) or {} for e in entries}
    return [{"date": day, "put": f.get("put_iv"), "call": f.get("call_iv"), "skew": f.get("skew")} for day, f in found.items()]


def build(ticker: str | None = None, session: str | None = None) -> dict:
    """The board's payload for ``ticker`` from the stored chain: no provider call, no write."""
    from revenuechaser.rcdata import read
    try:
        names = list_names()
    except read.JobListUnreadable as exc:
        return _empty_payload((ticker or config.DEFAULT_TICKER).upper(),
                              f"The option list could not be read ({exc}). Try again in a moment.")
    default = config.DEFAULT_TICKER if config.DEFAULT_TICKER in names else (names[0] if names else None)
    ticker = (ticker or default or config.DEFAULT_TICKER).upper()
    if ticker not in names:
        p = _empty_payload(ticker, f"{ticker} is not on the option list nor in the newest served chain. Add it on the Watchlists board; "
                                   "its chain comes with the next session's build.")
        p.update(names=names, names_thin=thin_names())
        return p
    asof, contracts, spot, fetched = stored_chain(ticker, session)
    if not contracts:
        p = _empty_payload(ticker, f"No stored chain for {ticker} yet: the nightly options build stores it after "
                                   "the close.")
        p.update(names=names, names_thin=thin_names())
        return p
    rate, rate_source, rate_as_of, rate_warning = session_risk_free(asof)
    src = _source_meta(contracts)
    meta = {"as_of": asof, "spot": spot, "risk_free": rate, "risk_free_source": rate_source,
            "risk_free_as_of": rate_as_of, "horizon_days": config.MAX_DTE, "fetched_at": fetched, **src}
    warnings = [] if spot is not None else ["No close stored for this session; the forward stands on the chain."]
    if rate_warning:
        warnings.append(rate_warning)
    picked = pick_expiries(contracts, asof)
    payload = _fit_payload(ticker, picked, meta, warnings)
    in_map = picked
    if src.get("chain_source") in QUOTE_SOURCES:    # the fit's session rule; the open interest still counts as unused
        kept = {id(c) for c in uw_chain.filter_session_quotes(picked, asof)}
        in_map = [c if id(c) in kept else {**c, "gamma": None, "iv": None} for c in picked]
    payload["skew"] = _skew(payload.get("expiries") or [], in_map)
    payload["expiry_map"] = expiry_map.build(contracts, in_map, spot, asof)
    payload.update(source=src["source"], names=names, names_thin=thin_names())
    return payload
