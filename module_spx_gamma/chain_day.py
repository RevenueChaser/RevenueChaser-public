"""A board day built from the stored ThetaData chain, in UW's payload shapes (#2014 step 1.9).

Unusual Whales ended on 6 December 2026. The board's Fetch now reads the evening SPX/SPXW chain the builder stores
(``thetadata/spx_chain``, need ``options.spx_chain``, one row per session, expiry and strike) and hands
``normalize_snapshot`` the same ``raw`` dict a UW day gave it, so every panel below it is unchanged. A day built this
way is stored as a **marker** (``origin`` ``chain``, no answer files, owner's K1): the chain is read again at render
time, as the greek grid and the 0-1 DTE slice already are (``run.with_store_inputs``).

**Scale, measured** (claude-coordinator plan ``2026-12-11_1759_claude-a_spx-gamma-step-1-9-plan.md``; #2014 comment
of 11 Dec, 5 sessions 2026-11-30..12-04, ~147 strikes within 5 % of spot each): the chain's ``*_gex`` sits on UW's
greek-exposure scale and its ``*_gamma_oi`` on UW's spot-exposure scale, both within 3-15 %; delta and vanna on UW's
greek-exposure scale. Charm is ours per calendar day (UW's is per year and more); the cards read its sign and its
relative size only. In UW's spot exposures puts carry charm and vanna with the opposite sign, so they are flipped
there. The put charm is flipped in the per-expiry rows too, so the session table sums the dealers' charm (long calls,
short puts) as the cards and the dealer book do (#2765). The rows per expiry and strike keep calls plus puts: the
report's pin is defined on that sum, and its strike sets a scenario edge.

**What has no source** (owner's K5: shown as n/a): the volume-mode levels and flips, net premium, IV rank, the
variance risk premium, realized vol, the intraday flows, the 30-minute SPY bars and the VIX greeks. The core levels
are **ours** (``core/gex.py``'s rule, owner's K2), never UW's ``gex-levels``. v2 alone fills the three empty tiles of the
overview with what the chain does say (#3264, ``v2_split._chain_tiles``); none of these figures gets a stand-in.

The chain carries no quotes per contract on this table: the contracts built for the structures, the skew and the dealer
book are one per strike and side with SPXW's IV and delta (the dealer book: the OI-weighted IV), so their prices come out "modeled"
(``chains.normalize_option_chain``, owner's K4).
"""
from __future__ import annotations

import math
from datetime import date, timedelta, timezone

import numpy as np

from ..core import calendar, gex
from ..core.gex_profile import cumulative_crossings, nearest_crossing
from . import store_reads
from .brier import target_day
from .dealer_book import bs_greeks
from .expected_move import trading_day_iv

ORIGIN = "chain"
SOURCE = store_reads.CHAIN_DATASET
SNAPSHOT_AFTER = timedelta(minutes=15)   # the chain's quote time: 16:15 New York, 13:15 on a half day (#2867)
LOOK_BACK_SESSIONS = 5             # how far a Fetch walks back for the newest session the chain holds
MAGNET_BAND = 0.05                 # the magnet is the largest |net gamma| within this share of spot
MAX_PAIN_EXPIRIES = 12
PM_ATM_BAND = 0.01                 # SPXW's at-the-money IV is one within this share of spot; else the weighted one is read
SKEW_DAYS = {"1m": 30, "3m": 90}


def _f(v) -> float:
    return float(v) if v is not None else 0.0


def _is_session(d: date) -> bool:
    try:
        return calendar.is_trading_day(d)
    except ValueError:                     # outside the calendar table only weekends are known
        return d.weekday() < 5


def chain(day: date) -> list[dict]:
    """The chain's rows of one session (``[]`` when it does not hold it)."""
    rows, _status = store_reads._chain_rows(day, day, days=True)
    return rows


def newest_session(asof: date, look_back: int = LOOK_BACK_SESSIONS) -> tuple[date, list[dict]] | None:
    """The newest session on or before ``asof`` the chain holds, with its rows; None within ``look_back`` sessions."""
    d, seen = asof, 0
    while seen < look_back:
        if _is_session(d):
            rows = chain(d)
            if rows:
                return d, rows
            seen += 1
        d -= timedelta(days=1)
    return None


def snapshot_time(session: date) -> str:
    """The quote time of ``session`` as the UTC stamp ``api_snapshot_time`` carries."""
    t = calendar.day_close(session) + SNAPSHOT_AFTER
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _live(rows: list[dict], session: date) -> list[dict]:
    """Rows of expiries after ``session``: the session's own expiry has settled at the 16:15 quote (NULL greeks)."""
    return [r for r in rows if _day(r["expiry"]) > session]


def _day(v) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def _by_strike(rows: list[dict], fields: tuple[str, ...]) -> dict[float, dict]:
    out: dict[float, dict] = {}
    for r in rows:
        a = out.setdefault(float(r["strike"]), {f: 0.0 for f in fields})
        for f in fields:
            a[f] += _f(r.get(f))
    return out


SIDES = ("gex", "delta", "charm", "vanna", "gamma_oi")
STRIKE_FIELDS = tuple(f"{s}_{f}" for f in SIDES for s in ("call", "put"))


def zero_gamma(live: list[dict], spot: float, session: date) -> list[float]:
    """Spot levels where the whole book's dealer gamma changes sign, nearest to ``spot`` first.

    The book is re-priced at each spot of a +-10 % sweep: per strike and side, OI x Black-Scholes gamma on the side's
    OI-weighted IV (r = 0), calls positive and puts negative, x S^2. A cumulative crossing over strikes, as UW's levels
    were read, never crosses when the book is short gamma everywhere (2026-12-10: -1.0e11 at every strike), so the
    flip is the zero of this profile, the usual "zero gamma" level.
    """
    book = []
    for r in live:
        t = max(_f(r.get("dte_days")) / 365.0, gex.MIN_YEARS)
        for side, sign in (("call", 1.0), ("put", -1.0)):
            oi, iv = r.get(f"{side}_oi"), r.get(f"{side}_iv")
            if oi and iv and iv > 0:
                book.append((float(r["strike"]), t, float(iv), sign * float(oi)))
    return gex.zero_gamma(book, spot)


def levels(strikes: dict[float, dict], spot: float, flips: list[float] | None = None) -> dict:
    """Call wall, put wall, flip and magnet by our rule (``core/gex.chain_profile``'s walls, the zero-gamma flip), as
    UW's ``gex-levels`` keys. ``flips`` are :func:`zero_gamma`'s; without them the cumulative crossing is used."""
    ks = sorted(strikes)
    above = [k for k in ks if k > spot]
    below = [k for k in ks if k < spot]
    net = [(k, strikes[k]["call_gamma_oi"] + strikes[k]["put_gamma_oi"]) for k in ks]
    crossings = cumulative_crossings(net)
    near = [(k, v) for k, v in net if abs(k - spot) <= MAGNET_BAND * spot]
    return {
        "call_wall": max(above, key=lambda k: strikes[k]["call_gamma_oi"]) if above else None,
        "put_wall": min(below, key=lambda k: strikes[k]["put_gamma_oi"]) if below else None,
        "gamma_flip": flips[0] if flips else nearest_crossing(crossings, spot),
        "gamma_magnet": max(near, key=lambda kv: abs(kv[1]))[0] if near else None,
        "nearby_flips": (flips or sorted(crossings, key=lambda c: abs(c - spot)))[:5],
        "source": f"ours ({SOURCE})",
    }


def _atm_iv(rows: list[dict], spot: float) -> float | None:
    """The IV at the strike nearest spot: the mean of the call's and the put's that are there.

    SPXW's own where the expiry lists it: a monthly SPX settles at the open, so on the eve of a third Friday the IV
    weighted over both prices little more than the night (#3015)."""
    for fields, reach in ((("call_pm_iv", "put_pm_iv"), PM_ATM_BAND * spot), (("call_iv", "put_iv"), math.inf)):
        have = [r for r in rows if any(r.get(f) for f in fields) and abs(float(r["strike"]) - spot) <= reach]
        if have:
            r = min(have, key=lambda x: abs(float(x["strike"]) - spot))
            ivs = [float(r[f]) for f in fields if r.get(f)]
            return sum(ivs) / len(ivs)
    return None


def _trading_day_ivs(session: date, term: list[dict]) -> list[dict]:
    """The term structure on the trading-day clock, for the one-day range and the five-session tails (#2991)."""
    from ..rcdata.build.options.ibkr_spx_chain import sessions_to

    counted = [(t, sessions_to(session, _day(t["expiry"]))) for t in term]
    return [{"days": t["dte"], "sessions": n, "volatility": trading_day_iv(t["volatility"], t["dte"], n)}
            for t, n in counted if n]


def max_pain(rows: list[dict]) -> float | None:
    """The strike where the options of one expiry pay their holders least (OI-weighted intrinsic value)."""
    book = [(float(r["strike"]), _f(r.get("call_oi")), _f(r.get("put_oi"))) for r in rows]
    if not book or not any(c or p for _, c, p in book):
        return None
    strikes, calls, puts = np.array(book, dtype=float).T
    paid = [float((calls * np.maximum(0.0, k - strikes) + puts * np.maximum(0.0, strikes - k)).sum()) for k in strikes]
    return float(strikes[int(np.argmin(paid))])


def _contracts(rows: list[dict], expiry: date) -> dict:
    """One contract per strike and side of ``expiry`` in UW's option-contract shape (no quote: priced as modeled).

    It is priced as the SPXW it is named, on SPXW's own IV where there is one (#3015). Its delta is the
    stored one, except where that is the mean of both classes or leaves out a contract without greeks whose open
    interest still counts (#3115): there it follows from the IV it carries. ``book_iv`` is the IV of the open interest
    it carries, which is both classes': the dealer book sums that. A strike SPXW has an IV for is there without open
    interest too, as a leg that can be priced (#3402: a fifth of the sides in December 2026); open interest without an
    IV of its own is not carried, so neither kind enters the book."""
    from ..rcdata.build.options.ibkr_spx_chain import R, occ_symbol, years_to

    data = []
    for r in rows:
        if _day(r["expiry"]) != expiry:
            continue
        for side, right in (("call", "C"), ("put", "P")):
            oi, iv, pm = r.get(f"{side}_oi"), r.get(f"{side}_iv"), r.get(f"{side}_pm_iv")
            if not pm and not (oi and iv):
                continue
            own_iv, delta = pm or iv, _f(r.get(f"{side}_delta")) / (oi * 100) if oi else None
            if not (oi and iv) or r.get("with_greeks") != r.get("contracts") or not math.isclose(own_iv, iv, rel_tol=1e-6):
                # the store's clock: from the quote to the expiry's close, each day's own (``alpaca_chain.ours``)
                years = years_to(expiry - timedelta(days=r["dte_days"]), expiry) - SNAPSHOT_AFTER / timedelta(days=365)
                own = bs_greeks(float(r["spot"]) * math.exp(R * years), float(r["strike"]), years, own_iv, right)
                delta = own and own["delta"]
            data.append({"option_symbol": occ_symbol("SPXW", expiry.strftime("%Y%m%d"), right, float(r["strike"])),
                         "implied_volatility": own_iv, "book_iv": iv, "open_interest": oi if iv else None,
                         "volume": r.get(f"{side}_volume"), "delta": delta})
    return {"data": data}


def _nearest_expiry(expiries: list[date], session: date, days: int) -> date | None:
    return min(expiries, key=lambda e: abs((e - session).days - days)) if expiries else None


def raw(session: date, rows: list[dict] | None = None, prev_rows: list[dict] | None = None) -> dict | None:
    """The ``raw`` dict of one session from the chain, or None when the chain holds no live expiry for it."""
    rows = chain(session) if rows is None else rows
    live = _live(rows, session)
    if not live:
        return None
    spot = float(next(r["spot"] for r in live if r.get("spot") is not None))
    sess = session.isoformat()
    strikes = _by_strike(live, STRIKE_FIELDS)

    def strike_payload(by: dict[float, dict]) -> dict:
        return {"data": [{"date": sess, "strike": k, **{f"{s}_{f}": v[f"{s}_{f}"] for f in SIDES[:4]
                                                         for s in ("call", "put")}}
                         for k, v in sorted(by.items())]}

    expiries = sorted({_day(r["expiry"]) for r in live})
    by_expiry: dict[date, list[dict]] = {e: [] for e in expiries}
    for r in live:
        by_expiry[_day(r["expiry"])].append(r)

    expiry_rows, term, se_all = [], [], {}
    for e in expiries:
        er = by_expiry[e]
        dte = (e - session).days
        sums = {f: sum(_f(r.get(f)) for r in er) for f in STRIKE_FIELDS}
        expiry_rows.append({"expiry": e.isoformat(), "dte": dte, **{f: sums[f] for f in STRIKE_FIELDS
                                                                    if not f.endswith("gamma_oi")},
                            "put_charm": -sums["put_charm"]})
        iv = _atm_iv(er, spot)
        if iv is not None:
            term.append({"expiry": e.isoformat(), "dte": dte, "volatility": iv,
                         "implied_move_perc": iv * math.sqrt(max(dte, 1) / 365.0)})
        se_all[e.isoformat()] = {"data": [
            {"date": sess, "expiry": e.isoformat(), "strike": float(r["strike"]), "dte": dte,
             **{f"{s}_{f}": r.get(f"{s}_{f}") for f in ("gex", "charm", "delta", "vanna") for s in ("call", "put")}}
            for r in er]}

    front = expiries[0]
    raw_day = {
        "gex_levels": {"data": levels(strikes, spot, zero_gamma(live, spot, session))},
        "strike_exposure": strike_payload(strikes),
        "expiry_exposure": {"data": expiry_rows},
        "strike_expiry": {},
        "strike_expiry_all": se_all,
        "spot_exposure": {"data": [
            {"strike": k, "price": spot, "call_gamma_oi": v["call_gamma_oi"], "put_gamma_oi": v["put_gamma_oi"],
             "call_charm_oi": v["call_charm"], "put_charm_oi": -v["put_charm"],
             "call_vanna_oi": v["call_vanna"], "put_vanna_oi": -v["put_vanna"]}
            for k, v in sorted(strikes.items())]},
        "interpolated_iv": {"data": _trading_day_ivs(session, term)},
        "vol_term_structure": {"data": term},
        "max_pain": {"data": [{"expiry": e.isoformat(), "max_pain": mp} for e in expiries[:MAX_PAIN_EXPIRIES]
                              if (mp := max_pain(by_expiry[e])) is not None]},
        "options_volume": {"data": [{"date": sess,
                                     "call_volume": sum(_f(r.get("call_volume")) for r in rows),
                                     "put_volume": sum(_f(r.get("put_volume")) for r in rows)}]},
        "option_chain": _contracts(live, front),
        "target_chain": _contracts(live, date.fromisoformat(target_day(sess))),
        "skew_chains": {k: _contracts(live, e) for k, d in SKEW_DAYS.items()
                        if (e := _nearest_expiry(expiries, session, d)) is not None},
        "spot": {"source": SOURCE, "value": spot},
    }
    if prev_rows:
        prev_session = _day(prev_rows[0]["session_date"]) if prev_rows[0].get("session_date") else session
        raw_day["strike_exposure_prev"] = strike_payload(_by_strike(_live(prev_rows, prev_session), STRIKE_FIELDS))
    return raw_day


def previous_rows(session: date) -> list[dict]:
    """The chain's rows of the session before ``session`` (the "previous close" exposure), or ``[]``."""
    found = newest_session(session - timedelta(days=1))
    return found[1] if found else []


def manifest(session: date, requested: str, spot: float, oi_date) -> dict:
    """The stored marker day's manifest: no files, the chain is read at render time."""
    return {"origin": ORIGIN, "source": SOURCE, "requested_date": requested, "effective_date": session.isoformat(),
            "asof_date": session.isoformat(), "api_snapshot_time": snapshot_time(session),
            "spot": {"source": SOURCE, "value": spot}, "oi_date": None if oi_date is None else str(oi_date)[:10],
            "files": {}}
