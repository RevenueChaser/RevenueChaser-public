"""Asymmetric Growth Hunter — ABD hisseleri, 3 sinyal taraması.

Universe: the spine's (``core.universe``), the country of the non-US test among its columns; market cap and price
from the prices store. Financials: the stored SEC
EDGAR figures only (no Yahoo, #645). Momentum: the prices store's daily bars.
Üç sinyal (her biri 3 alt kriter, X/3):
  1. Accelerated Growth — rev >= 20%, hızlanan YoY, gross margin >= 40%
  2. Survival          — FCF > 0, net debt/assets <= 10%, runway >= 2 yıl
  3. Momentum/Volume   — 52w zirveye <= 10%, 10g hacim >= 1.4x 3ay, fiyat > 50g MA

Toplam puan = geçen alt kriter sayısı (0-8 with the default rules, #2252 F5). Kovalar: 8-7 · 6-5 · <5.
Tier (#380 S2): a signal is strong with at least 2 of its 3 sub-criteria passed; 3 strong = Balanced (3),
2 strong = Strong (2), otherwise no tier. Server-side, from the default thresholds.

Etiketler: Themed (any pinned rotation-map theme; AG review N-3), Technological
Breakthrough (R&D/Revenue >= 15%). Uyarı: High dilution (YoY hisse artışı > %20).
"""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone

from revenuechaser.core import earnings_dates, fiscal_year, trailing_year
from revenuechaser.core import funnel as funnel_mod
from revenuechaser.core import job_control
from revenuechaser.core import ownership
from revenuechaser.core import price_hygiene
from revenuechaser.core import tristate as tri
from revenuechaser.core.config import to_float
from revenuechaser.core.liquidity import liquid_assets
from revenuechaser.core.providers import sec_edgar
from revenuechaser.core import universe as _spine
from revenuechaser.core.taxonomy import themes_for_many
from revenuechaser.module_asymmetric_growth import sector_rules          # #18: AG's own rule, beside it now
from revenuechaser.module_fundamentals import debt as _debt              # decision B1 (avo, 17 Nov 2026)
from revenuechaser.rcdata import opens  # #566: pooled reads count for this run

logger = logging.getLogger(__name__)

REV_GROWTH_MIN = 0.20
GROSS_MARGIN_MIN = 0.40
NET_DEBT_ASSETS_MAX = 0.10   # "low debt" default (slider-ayarlanabilir)
RUNWAY_YEARS_MIN = 2.0
DIST_52W_MAX = 0.10   # "near 52w high" = within 10% of the 52-week high (not the 1% quick-remarks rule)
VOL_RATIO_MIN = 1.4   # volume-ratio floor; the band we accept is ~1.4-1.6x
RND_INTENSITY_MIN = 0.15
DILUTION_WARN = 0.20
TIER_MIN_PASSES = 2   # a signal counts toward the tier with at least 2 of its 3 sub-criteria passed (#380 S2)
# #41 (#66 checkbox 5): reporting only — a scored name under this average daily dollar volume (price * vol_90d) is
# counted in the run summary. A reporting-only default chosen by Claude, not the owner's number; it gates nothing.
THIN_DOLLAR_VOLUME = 250_000
EDGAR_SOURCE = "sec_edgar"   # ``financials["source"]`` when EDGAR supplied the annual figures (the card keeps it)

US_COUNTRY = "United States"

PRELOAD_BATCH = 500   # tickers whose stored rows one bulk read loads (bounds memory)

# Momentum from the stored daily bars (#380 S4, decision 2; the prices store since PR 11): the sessions each input needs, and how far back the one windowed read
# looks (380 calendar days: 252 sessions plus the market's closed days, with room for a gap).
BARS_52W = 252        # the 52-week high is the highest HIGH of these sessions
BARS_52W_MIN = 63     # decision D1 (avo, 17 Nov 2026): a recent listing reads its high from this many, flagged
BARS_SMA = 50         # the mean close of these sessions
BARS_3M = 63          # Yahoo's "3-month" average volume: the mean volume of these sessions
BARS_10D = 10         # the short volume mean
BARS_WINDOW_DAYS = 380

SIGNAL_NAMES = {
    "growth": "Accelerated Growth",
    "survival": "Survival / Runway",
    "momentum": "Momentum / Volume",
}


def _pos_div(num, den):
    # #2252 F7: a ratio over zero or negative revenue is unknown, never a sign flip.
    if num is None or den is None or den <= 0:
        return None
    return num / den


_fy, _anchor, _prior = fiscal_year.fy, fiscal_year.anchor, fiscal_year.prior  # shared with Fundamentals


def _card_anchor(annual: list[dict], as_of: date | None) -> tuple[int | None, list[str]]:
    """``(index of the record the card reads, flags)`` (#380, card O-2 fix).

    Normally ``fiscal_year.anchor``: the newest record with a revenue figure. When that record is stale on
    ``as_of`` but the newest record is not (the newer years carry no revenue figure, e.g. a revenue concept the
    extractor misses), the card reads the newest record instead: its revenue is unknown, and it is flagged
    ``no_recent_revenue`` (no tier). Without ``as_of`` nothing is judged (tests, research scripts).
    """
    ai = _anchor(annual)
    last = len(annual) - 1
    if (as_of is None or ai is None or ai == last or not fiscal_year.is_stale(annual[ai], as_of)
            or fiscal_year.is_stale(annual[last], as_of)):
        return ai, []
    return last, ["no_recent_revenue"]


# Review SF-4 (G6, build plan PR 14): the figures a trailing year is built for, and the ones read on its quarter.
_TTM_FLOWS = ("revenue", "gross_profit", "cost_of_revenue", "operating_cash_flow", "capex", "capital_expenditure",
              "rd_expense")
# #2252 F1: flows whose quarters must add up to the year, as Fundamentals' C15 rule; a restated year leaves the
# card on fiscal years.
_TTM_WHOLE_YEARS = ("revenue", "gross_profit", "cost_of_revenue")
_TTM_BALANCE = ("total_debt", "cash", "short_term_investments", "total_assets", "diluted_shares", "basic_shares")


def _trailing_years(annual: list[dict], quarterly: list[dict], ai: int | None) -> list[dict] | None:
    """Three trailing years a year apart, oldest first, on the anchor year and the two before it (review SF-4), or
    None: ``core.trailing_year`` on each, the two older ones on the same length of year to date and ending a year
    before the next. Three, because acceleration compares this year's growth with last year's."""
    pi = _prior(annual, ai)
    ppi = _prior(annual, pi)
    if ai is None or pi is None or ppi is None or not quarterly:
        return None
    r0 = trailing_year.trailing_year(annual, quarterly, ai, _TTM_FLOWS, _TTM_BALANCE,
                                     whole_years=_TTM_WHOLE_YEARS)
    if r0 is None:
        return None
    out = [r0]
    for j in (pi, ppi):
        r = trailing_year.trailing_year(annual, quarterly, j, _TTM_FLOWS, _TTM_BALANCE, months=r0["months"],
                                        near=trailing_year.year_before(out[-1]["period"]),
                                        whole_years=_TTM_WHOLE_YEARS)
        if r is None:
            return None
        out.append(r)
    return out[::-1]


def _debt_free(financials: dict, annual: list[dict], ai: int | None, ttm: dict | None) -> bool:
    """Decision B1 (avo, 17 Nov 2026): the Fundamentals rule (``module_fundamentals.debt``, #737) on this card's
    record. A US-GAAP filer whose anchor year tags no debt and no interest expense, and so does every quarter after it
    (up to the trailing year's balance-sheet quarter on a TTM card), owes nothing; anything else stays unknown."""
    if ai is None or financials.get("us_gaap") is False or not _debt.debt_free(annual[ai]):
        return False
    end = fiscal_year.period_end(annual[ai])
    if end is None:
        return False
    e0 = end.isoformat()
    upto = str(ttm["period"])[:10] if ttm else None
    later = [q for q in financials.get("quarterly") or []
             if str(q.get("period"))[:10] > e0 and (upto is None or str(q.get("period"))[:10] <= upto)]
    if upto and not any(str(q.get("period"))[:10] == upto for q in later):
        return False   # the trailing year's balance sheet is a quarter we cannot read
    return all(_debt.debt_free(q, quarterly=True) for q in later)


def _growth(annual: list[dict], i: int | None, field: str) -> tuple[float | None, list[str]]:
    """``(YoY change, flags)`` of ``field`` between ``annual[i]`` and its adjacent prior year, by the C18 rule
    (``fiscal_year.growth``, #380 S1): a prior that is not positive is unknown and flagged ``prior_nonpositive``,
    a change above +500 % keeps its value and is flagged ``suspicious_growth``."""
    j = _prior(annual, i)
    if i is None or j is None:
        return None, []
    return fiscal_year.growth(annual[i].get(field), annual[j].get(field))


def _share_change(cur: dict | None, prev: dict | None) -> tuple[float | None, list[str]]:
    """``(YoY share change, flags)`` on ONE share basis in both years (#380 S1): diluted when both years have it,
    else basic when both have it. No common basis is unknown and flagged ``mixed_share_basis``; a prior count that
    is not positive is unknown."""
    def basis(rec, key):
        return to_float((rec or {}).get(key))
    for key in ("diluted_shares", "basic_shares"):
        now, before = basis(cur, key), basis(prev, key)
        if now is not None and before is not None:
            return ((now - before) / before if before > 0 else None), []
    has = [any(basis(r, k) is not None for k in ("diluted_shares", "basic_shares")) for r in (cur, prev)]
    return None, (["mixed_share_basis"] if all(has) else [])


def tier_of(signals: list[dict]) -> int | None:
    """3 (Balanced) / 2 (Strong) / None: how many signals have at least ``TIER_MIN_PASSES`` known passes (#380 S2).

    Read from the signals as scored with the default thresholds; the board's sliders move points, never the tier.
    """
    strong = sum(1 for s in signals or [] if (s.get("passed") or 0) >= TIER_MIN_PASSES)
    return strong if strong >= 2 else None


def _end(rec: dict | None, *fields: str) -> str | None:
    """The period end (ISO date) of the first of ``fields`` that ``rec`` carries one for; None without
    ``period_ends`` (records stored before #239, yfinance shapes)."""
    ends = (rec or {}).get("period_ends") or {}
    if not isinstance(ends, dict):
        return None
    return next((str(ends[f])[:10] for f in fields if ends.get(f)), None)


def _provenance(annual: list[dict], ai: int | None, pi: int | None, series: list[dict] | None = None) -> dict:
    """What the card read (#380 S3, #66 provenance line): the anchor and prior fiscal years, the three revenue
    period ends (anchor, prior, the year before) and the anchor's balance-sheet and cash-flow period ends.
    """
    ppi = _prior(annual, pi)
    cur = annual[ai] if ai is not None else None
    # Review SF-4 (G6): on the trailing years (``series``, oldest first) every end is the quarter's.
    rows = [series[2], series[1], series[0]] if series else [annual[k] if k is not None else None
                                                             for k in (ai, pi, ppi)]
    return {
        "anchor_fy": _fy(cur),
        "prior_fy": _fy(annual[pi]) if pi is not None else None,
        "period_ends": {
            # Review SF-4 (G6): which years the card read; kept in ``period_ends`` so the stored card keeps it.
            "basis": "TTM" if series else "FY",
            "revenue": [_end(r, "revenue") for r in rows],
            "balance_sheet": _end(rows[0], "total_assets", "cash", "total_debt"),
            "cash_flow": _end(rows[0], "operating_cash_flow", "capex", "capital_expenditure"),
        },
    }


def _run_day() -> date:
    """The UTC day a Fetch judges anchor age against (card O-2)."""
    return datetime.now(timezone.utc).date()


def _is_us(info: dict) -> bool:
    # No exchange leg (G4 K1): the spine universe is US-listed by construction; a foreign listing is not the test.
    # ADRs leave as foreign, by the security type the universe row carries (#2252 M1).
    country = (info.get("country") or "").strip()
    return not country or country == US_COUNTRY


def _bar_day(row) -> date | None:
    """A bar row's session date as a ``date`` (the frame gives a timestamp, a test may give a date or ISO text)."""
    day = row.get("session_date")
    if isinstance(day, datetime):
        return day.date()
    if isinstance(day, date):
        return day
    try:
        return date.fromisoformat(str(day)[:10])
    except (TypeError, ValueError):
        return None


def _max_last(values: list, n: int):
    """The largest of the last ``n`` values, or None when fewer than ``n`` of them are known."""
    known = [v for v in values[-n:] if v is not None]
    return max(known) if len(known) >= n else None


def _mean_last(values: list, n: int):
    """The mean of the last ``n`` values, or None when fewer than ``n`` of them are known."""
    known = [v for v in values[-n:] if v is not None]
    return sum(known) / len(known) if len(known) >= n else None


def technical_from_bars(rows, session: date | None = None) -> dict:
    """Momentum inputs from the stored daily bars (#380 S4, decision 2), the keys the card reads.

    ``rows`` are bar rows of ONE ticker (the prices store's split basis, ``rcdata.read.ticker_bars``), up to and including
    ``session``; a later bar is ignored. price = the last close; ``high_52w`` = the highest **High** of the last
    ``BARS_52W`` sessions; ``dist_52w_pct`` keeps the quote path's sign, ``(high - price) / high`` (>= 0), because
    ``DIST_52W_MAX`` compares it with ``<=``; ``sma50`` = the mean of the last ``BARS_SMA`` closes; ``vol_10d`` /
    ``vol_90d`` = the mean volume of the last ``BARS_10D`` / ``BARS_3M`` sessions (Yahoo's "3-month" average, the
    "90d" label) and their ratio. Fewer bars than a window make that input unknown (None): 252 for the high (but see ``BARS_52W_MIN``), 63 for
    the volume, 50 for the mean, 10 for the short volume.
    """
    bars = []
    for row in rows or []:
        day = _bar_day(row)
        if day is None or (session is not None and day > session):
            continue
        bars.append((day, to_float(row.get("high")), to_float(row.get("close")), to_float(row.get("volume"))))
    bars.sort(key=lambda b: b[0])

    closes = [b[2] for b in bars]
    price = closes[-1] if closes else None
    high = _max_last([b[1] for b in bars], BARS_52W)
    short = high is None and _max_last([b[1] for b in bars], BARS_52W_MIN) is not None
    if short:
        high = max(h for h in [b[1] for b in bars][-BARS_52W:] if h is not None)
    sma50 = _mean_last(closes, BARS_SMA)
    vol_10d = _mean_last([b[3] for b in bars], BARS_10D)
    vol_90d = _mean_last([b[3] for b in bars], BARS_3M)
    return {
        "price": price,
        "bar_date": bars[-1][0].isoformat() if bars else None,   # the session this card's price is from (SF-1)
        "high_52w": high,
        "high_short_history": short,     # D1: fewer than BARS_52W bars, the high is over what there is
        "dist_52w_pct": (high - price) / high if (price is not None and high) else None,
        "sma50": sma50,
        "above_sma50": (price > sma50) if (price is not None and sma50 is not None) else None,
        "vol_10d": vol_10d,
        "vol_90d": vol_90d,
        "vol_ratio": vol_10d / vol_90d if (vol_10d is not None and vol_90d) else None,
    }


def score_ticker(ticker: str, financials: dict, technical: dict, meta: dict | None = None,
                 spine: dict | None = None, pinned_themes: dict | None = None,
                 as_of: date | None = None) -> dict | None:
    """Build the Small/Micro Cap card from already-fetched data; non-US or missing data -> None.

    ``pinned_themes`` is ``taxonomy.themes_for_many`` of the whole batch; without it the ticker is looked up alone.
    ``as_of`` is the run day the record choice is judged on (``_card_anchor``); a Fetch always passes it.
    """
    meta = meta or {}
    info = financials.get("info", {})
    annual = financials.get("annual", [])

    if not _is_us(info):
        return None

    ai, anchor_flags = _card_anchor(annual, as_of)
    pi = _prior(annual, ai)
    # Review SF-4 (G6): when 10-Qs follow the anchor year, the card reads three trailing years instead of three
    # fiscal years (``_trailing_years``); one basis for the whole card. Default chosen (plan): the trailing year
    # whenever the quarters give it, change if avo prefers the fiscal year. A card whose anchor is not the
    # revenue anchor (``no_recent_revenue``) stays on its years.
    trailing = None if anchor_flags else _trailing_years(annual, financials.get("quarterly") or [], ai)
    basis = "TTM" if trailing else "FY"
    series, si = (trailing, 2) if trailing else (annual, ai)
    sp = _prior(series, si)
    cur = series[si] if si is not None else {}
    # Everything below reads ONE year (the anchor, or the trailing year on it) and its adjacent prior year (#150
    # U8), through the C18 rules (#380 S1): ``flags`` names every figure a rule made unknown or marked; the
    # anchor year's only.
    rev_growth, flags = _growth(series, si, "revenue")
    rev_growth_last, _ = _growth(series, sp, "revenue")
    gross_margin, margin_flags = fiscal_year.gross_margin(cur)

    ocf = to_float(cur.get("operating_cash_flow"))
    capex = to_float(cur.get("capex"))
    if capex is None:
        capex = to_float(cur.get("capital_expenditure"))
    fcf = (ocf - capex) if (ocf is not None and capex is not None) else None

    # R5 (#88), #266: the sector and industry are the spine's (UW's two levels); the vendor sector and industry in
    # ``financials`` / ``meta`` never fill the card's own fields.
    gics = _spine.gics_of(ticker, _spine.spine_gics([ticker]) if spine is None else spine)
    sector = gics.sector
    # C17 (card 4, #380 S6): a Financial Services or Real Estate name (the spine sector) cannot be compared on revenue,
    # margin and FCF: it keeps its card and points, is flagged, and has no tier.
    not_comparable = sector_rules.sector_status(sector) == sector_rules.NOT_COMPARABLE

    total_debt = to_float(cur.get("total_debt"))
    # #2994: a lender's debt stands under labels the rule does not read (deposits, repos), so for it no debt line is
    # not "no debt" (ARR read -0.3 % of assets, Compustat about 84 %).
    if total_debt is None and not not_comparable and _debt_free(financials, annual, ai, cur if trailing else None):
        total_debt = 0.0
        flags.append("debt_inferred_none")
    # Liquidity = cash + short-term investments, both from the anchor record (#187).
    liquid, _liquidity_basis = liquid_assets(cur)
    total_assets = to_float(cur.get("total_assets"))
    net_debt = (total_debt - liquid) if (total_debt is not None and liquid is not None) else None
    net_debt_assets = _pos_div(net_debt, total_assets)   # #2252 F7

    # Runway: FCF>0 => self-funded (999.0 sentinel, JSON-safe); FCF == 0 funds nothing and has no runway: unknown,
    # #2252 F6; FCF<0 => liquidity/|FCF| years.
    runway = None
    if fcf is not None:
        if fcf > 0:
            runway = 999.0
        elif fcf < 0 and liquid is not None:
            runway = liquid / abs(fcf)

    rd_intensity = _pos_div(to_float(cur.get("rd_expense")), to_float(cur.get("revenue")))   # #2252 F7

    dilution_yoy, share_flags = _share_change(cur, series[sp] if sp is not None else None)
    flags = [*anchor_flags, *flags, *margin_flags, *share_flags,
             *(["short_price_history"] if technical.get("high_short_history") else [])]

    market_cap = financials.get("market_cap") or meta.get("market_cap")
    price = technical.get("price") or financials.get("current_price") or meta.get("price")
    revenue = to_float(cur.get("revenue"))
    ps_ratio = _pos_div(market_cap, revenue)   # #2252 F7

    if not_comparable:
        flags.append("sector_not_comparable")

    # ── Sinyal 1: Accelerated Growth ──
    # A sub-criterion whose input is missing is UNKNOWN (``passed`` None), never a fail (#151, decision 8-A).
    # A growth the board distrusts gives no accelerating point either (#2400).
    suspicious = "suspicious_growth" in flags
    s1 = [
        {"label": "Revenue growth ≥ 20%", "value": rev_growth, "unit": "pct", "threshold": "≥ 20%",
         "op": "gte", "param": "rev_growth",
         # Decision F1 (avo, 17 Nov 2026): growth above +500 % keeps its value and flag but scores as unknown.
         "suspicious": suspicious,
         "passed": None if suspicious else tri.rule((rev_growth,), lambda g: g >= REV_GROWTH_MIN)},
        {"label": "Growth accelerating YoY", "value": (rev_growth, rev_growth_last), "unit": "pair_pct", "threshold": "this > last",
         "op": "pair", "param": "accelerating",
         "suspicious": suspicious,
         "passed": None if suspicious else tri.rule((rev_growth, rev_growth_last), lambda a, b: a > b)},
        {"label": "Gross margin ≥ 40%", "value": gross_margin, "unit": "pct", "threshold": "≥ 40%",
         "op": "gte", "param": "gross_margin",
         "passed": tri.rule((gross_margin,), lambda g: g >= GROSS_MARGIN_MIN)},
    ]

    # ── Sinyal 2: Survival ──
    s2 = [
        {"label": "Free cash flow positive", "value": fcf, "unit": "usd", "threshold": "> 0",
         "op": "gt", "param": "fcf",
         "passed": tri.rule((fcf,), lambda f: f > 0)},
        {"label": "Net debt / assets ≤ 10%", "value": net_debt_assets, "unit": "pct", "threshold": "≤ 10%",
         "op": "lte", "param": "net_debt_assets",
         "passed": tri.rule((net_debt_assets,), lambda n: n <= NET_DEBT_ASSETS_MAX)},
        {"label": "Cash runway ≥ 2 years", "value": runway, "unit": "runway", "threshold": "≥ 2y",
         "op": "gte", "param": "runway",
         # Decision C1 (avo, 17 Nov 2026): positive FCF already scored the point; runway is not needed, so it is
         # neither a second point nor an unknown, and leaves the signal's count.
         "not_needed": bool(fcf is not None and fcf > 0),
         "passed": None if (fcf is not None and fcf > 0) else tri.rule((runway,), lambda r: r >= RUNWAY_YEARS_MIN)},
    ]

    # ── Sinyal 3: Momentum/Volume ──
    dist, vol_ratio, above = technical.get("dist_52w_pct"), technical.get("vol_ratio"), technical.get("above_sma50")
    s3 = [
        {"label": "Within 10% of 52-week high", "value": dist, "unit": "pct", "threshold": "≤ 10%",
         "op": "lte", "param": "dist_52w",
         "passed": tri.rule((dist,), lambda d: d <= DIST_52W_MAX)},
        {"label": "10d volume ≥ 1.4× 3m", "value": vol_ratio, "unit": "ratio", "threshold": "≥ 1.4×",
         "op": "gte", "param": "vol_ratio",
         "passed": tri.rule((vol_ratio,), lambda v: v >= VOL_RATIO_MIN)},
        {"label": "Price above 50-day SMA", "value": above, "unit": "bool", "threshold": "> SMA50",
         "op": "bool", "param": "above_sma50",
         "passed": tri.rule((above,), lambda a: a is True)},
    ]

    def _signal(key, subs):
        passed, n_known, total = tri.tally([x for x in subs if not x.get("not_needed")])
        return {"key": key, "name": SIGNAL_NAMES[key], "passed": passed, "known": n_known, "total": total,
                "subs": subs}

    signals = [_signal("growth", s1), _signal("survival", s2), _signal("momentum", s3)]
    total_points = sum(s["passed"] for s in signals)
    # No tier without a comparable sector (C17) or without a recent revenue figure (O-2 fix): the growth signal
    # cannot be read, so two other strong signals would rank a name nobody can judge on growth.
    tier = None if (not_comparable or anchor_flags) else tier_of(signals)

    from revenuechaser.core.taxonomy import themes_for
    # C21 (#383): a theme label is the pinned NMF medium run or nothing — no keyword matcher, no sector guess.
    themes = pinned_themes.get(ticker, []) if pinned_themes is not None else themes_for(ticker)
    tech_breakthrough = rd_intensity is not None and rd_intensity >= RND_INTENSITY_MIN
    dilution_warning = dilution_yoy is not None and dilution_yoy > DILUTION_WARN
    earnings_date = to_float((meta.get("quote") or {}).get("earningsTimestampStart"))

    return {
        "ticker": ticker,
        "fiscal_year": _fy(annual[ai]) if ai is not None else None,
        "name": info.get("longName") or info.get("shortName") or meta.get("name") or ticker,
        "sector": sector,
        "industry": gics.industry,
        "inst_ownership_pct": None,     # 13F, set with the rest of the institutional block after scoring (#481)
        "price": price,
        "market_cap": market_cap,
        "ps_ratio": ps_ratio,
        "rev_growth": rev_growth,
        "gross_margin": gross_margin,
        "fcf": fcf,
        "runway_years": runway,
        "rd_intensity": rd_intensity,
        "dilution_yoy": dilution_yoy,
        "earnings_date": earnings_date,
        "total_points": total_points,
        "tier": tier,
        "signals": signals,
        "flags": flags,
        "basis": basis,
        **_provenance(annual, ai, pi, series=trailing),
        "themes": themes,
        "tech_breakthrough": tech_breakthrough,
        "dilution_warning": dilution_warning,
        "us_listed": True,
        # EDGAR is the only source since #645 (``_cached_financials`` sets ``EDGAR_SOURCE`` and a name with no
        # SEC annual data gets no card), so there is no provider default to fall back on: a card without
        # provenance carries None and ``_summary`` counts it under ``unreadable_sec``.
        "source": financials.get("source"),
    }


def _cached_financials(ticker: str, no_fetch: bool = False, preload: dict | None = None,
                       spine_country: str | None = None, security_type: str | None = None) -> dict | None:
    """The stored SEC EDGAR annual and quarterly figures of ``ticker``, or None when there are none.

    Yahoo is not asked (owner, 10 Nov 2026, #645 option A): a name with no SEC annual data gets no card, and the
    card's market cap, price and name come from the universe row (the prices store) and the EDGAR entity name.
    ``preload`` is ``_preload`` of the batch: the stored EDGAR rows read in bulk. ``no_fetch`` keeps a store-only
    run off EDGAR's network for a name the bulk read did not hold.
    """
    if preload is not None and ticker in preload["edgar"]:
        edgar_annual, edgar_meta = preload["edgar"][ticker]
        edgar_quarterly = (preload.get("quarterly") or {}).get(ticker) or []
    elif preload is not None and no_fetch:
        return None   # no stored row; a store-only run never goes online
    else:
        edgar_annual, edgar_quarterly, edgar_meta = sec_edgar.get_fundamentals(ticker, no_fetch=no_fetch)
    if not edgar_annual:
        return None
    info: dict = {}
    # G4 K1: non-US = a 20-F / 40-F filer (``is_us`` False), a business outside the US, or an ADR (by security type,
    # which the universe row carries; #2252 M1). The country is the spine's (``security.country``, spine 10):
    # Compustat's own country of the company where it links one, which is the maintained source, and the SEC
    # submissions address only where it does not (avo, 21 Nov 2026). A name neither places is US, as the spine
    # universe is US-listed by construction.
    country = (spine_country or "").strip().upper() or (edgar_meta.get("business_country") or "").strip().upper()
    adr = (security_type or "").strip().lower() == "adr"
    if edgar_meta.get("is_us") is False or (country and country != "US") or adr:
        info["country"] = "Foreign"
    else:
        info["country"] = US_COUNTRY
    if edgar_meta.get("entity_name"):
        info["longName"] = edgar_meta["entity_name"]
    # review SF-4 (G6): the trailing years read the quarters. ``us_gaap`` gates the debt-free inference (B1).
    return {"info": info, "annual": edgar_annual, "quarterly": edgar_quarterly, "source": EDGAR_SOURCE,
            "us_gaap": edgar_meta.get("us_gaap")}


def _price_session() -> date | None:
    """The newest prices-store session SPY has a bar for: the session an AG card's momentum is read up to (#380 S4,
    PR 11: ``rcdata.read.last_sessions``). No store or no SPY bar reads as no session, and the scan then scores every
    card with unknown momentum instead of failing. The freeze checks the same served file (``freeze._make_anchor``).
    """
    from revenuechaser.rcdata import read
    return read.last_sessions(["SPY"]).get("SPY")


def _bars_by_ticker(tickers, session: date | None, basis: str = "split") -> dict[str, list[dict]]:
    """One windowed prices-store read for ``tickers`` up to ``session``: ``{ticker: rows}``.

    ``rcdata.read.ticker_bars``'s split basis (window: ``session - BARS_WINDOW_DAYS``), so a split is applied and a
    dividend is not, as D01's "nominal" was: the momentum inputs are the price levels of the scored session. No
    store reads as ``{}``.

    ``basis="total_return"`` is the same window on the returns basis — D01's "adjusted", every cash dividend taken
    out too. The price-hygiene gates need both bases of a name (#116, ``price_hygiene.unexplained_jump`` tells a bad
    print from an action the adjustment explains), which is one more read per batch and not one per name.
    """
    from revenuechaser.rcdata import read
    if not tickers or session is None:
        return {}
    frame = read.ticker_bars(list(tickers), start=session - timedelta(days=BARS_WINDOW_DAYS), end=session,
                             basis=basis)
    if frame is None or frame.empty:
        return {}
    return {str(ticker): rows.to_dict("records") for ticker, rows in frame.groupby("ticker", sort=False)}


def _newest_bar_sessions(bars: dict) -> dict[str, date]:
    """Each ticker's newest bar day in a batch's ``bars`` (``ticker_bars`` sorts by ticker then date)."""
    out = {}
    for ticker, rows in bars.items():
        for row in reversed(rows or []):
            day = _bar_day(row)
            if day is not None:
                out[ticker] = day
                break
    return out


def _preload(tickers: list[str], no_fetch: bool, session: date | None = None) -> dict:
    """The stored EDGAR rows, cached payloads, pinned themes and split-basis daily bars of ``tickers``.

    The boards read the store in a fixed number of queries per batch, and the price bars are no exception: ONE
    windowed prices-store read for the batch (``rcdata.read.ticker_bars``), up to ``session``, the newest session SPY
    has. ``{"bars": {}, "session": None}`` when the store holds no SPY bar at all.
    """
    session = session or _price_session()
    stored = sec_edgar.stored_fundamentals_many(tickers)
    return {
        "edgar": {t: (annual, meta) for t, (annual, _q, meta) in stored.items()},
        "quarterly": {t: quarterly for t, (_a, quarterly, _m) in stored.items()},     # review SF-4 (G6)
        "themes": themes_for_many(tickers),
        "bars": _bars_by_ticker(tickers, session),
        # #116: the returns basis of the same window, read only for the gates (the momentum inputs stay on the
        # split basis). One extra read per batch, so the board keeps its fixed number of queries per batch.
        "bars_adjusted": _bars_by_ticker(tickers, session, basis="total_return"),
        "session": session,
    }


def _hygiene_frame(rows: list[dict] | None):
    """Bar rows of ONE ticker as the date-indexed Open/High/Low/Close/Volume frame the gates read
    (``core.price_hygiene``, the ``screen_common.load_bars`` shape). No rows is an empty frame."""
    import pandas as pd
    if not rows:
        return pd.DataFrame()
    days, cols = [], {k: [] for k in ("Open", "High", "Low", "Close", "Volume")}
    for row in rows:
        day = _bar_day(row)
        if day is None:
            continue
        days.append(day)
        for key, field in (("Open", "open"), ("High", "high"), ("Low", "low"), ("Close", "close"),
                           ("Volume", "volume")):
            cols[key].append(to_float(row.get(field)))
    if not days:
        return pd.DataFrame()
    frame = pd.DataFrame(cols, index=pd.DatetimeIndex(days)).sort_index()
    return frame.dropna(subset=["Close"])


def _price_flags(preload: dict) -> dict[str, str]:
    """``{ticker: reason}`` of the batch's names the price-hygiene gates flag (#116).

    Pure: the gates read the two frames the batch already loaded (``bars`` as the nominal levels, ``bars_adjusted``
    as the returns basis) and nothing else. A name with no bars has no flag.
    """
    bars, adjusted = preload.get("bars") or {}, preload.get("bars_adjusted") or {}
    flags: dict[str, str] = {}
    for ticker, rows in bars.items():
        reason = price_hygiene.evaluate(_hygiene_frame(rows), _hygiene_frame(adjusted.get(ticker)))
        if reason:
            flags[str(ticker)] = reason
    return flags


class _Drops:
    """Why names got no card, by reason (#150 / #232): the funnel's drop steps. Thread-safe.

    It also carries the run's reporting note (#41): the scored names under ``THIN_DOLLAR_VOLUME``, counted in the
    summary and never entering the drop arithmetic.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self.by_reason: dict[str, list[str]] = {}
        self.thin: list[str] = []      # scored names under THIN_DOLLAR_VOLUME (#41): a note, never a drop

    def add(self, reason: str, ticker: str) -> None:
        with self._lock:
            self.by_reason.setdefault(reason, []).append(ticker)

    def note_thin(self, ticker: str) -> None:
        """A scored name whose ``price * vol_90d`` is under ``THIN_DOLLAR_VOLUME``: reported, never dropped."""
        with self._lock:
            self.thin.append(ticker)


def _technical_for(ticker: str, financials: dict, meta: dict, preload: dict | None) -> dict:
    """The momentum inputs of one name: its stored bars, the price falling back to financials / the quote (#380 S4).

    In a Fetch the batch's ``preload`` carries the bars (``_preload``); the per-ticker path (a research script)
    reads the ticker's own window. A name with no bars keeps a card with unknown momentum (decision 3): only the
    PRICE falls back, to ``financials.current_price`` and then the quote's ``regularMarketPrice``, so a card still
    shows what it costs. Nothing here calls a provider.
    """
    if preload is not None and "bars" in preload:
        rows, session = preload["bars"].get(ticker), preload.get("session")
    else:
        session = _price_session()
        rows = _bars_by_ticker([ticker], session).get(ticker)
    technical = technical_from_bars(rows or [], session)
    technical["session"] = session.isoformat() if session is not None else None
    if technical.get("price") is None:
        quote = meta.get("quote") or {}
        technical["price"] = (to_float(financials.get("current_price")) or to_float(meta.get("price"))
                              or to_float(quote.get("regularMarketPrice")))
    return technical


def _mark_bar_date(card: dict, technical: dict) -> None:
    """The card's own price session (AG review SF-1, PR 6): ``period_ends["price_bar"]`` (stored with the card, so a
    Refresh shows it), and the ``price_bar_older`` data check when it is before the session the scan read up to (a
    halt or a Daily Bars gap). No bars: no date, no check; the momentum is already unknown."""
    day, session = technical.get("bar_date"), technical.get("session")
    card.setdefault("period_ends", {})["price_bar"] = day
    if day and session and day < session:
        card["flags"] = [*(card.get("flags") or []), "price_bar_older"]


def _is_thin(price, vol_90d) -> bool:
    """True when ``price * vol_90d`` is under ``THIN_DOLLAR_VOLUME`` (#41).

    Unknown inputs (no price, no 90-day volume) are UNTESTED, never thin: the name is counted nowhere, because
    calling a name whose volume nobody read "thin" would be a lie.
    """
    return price is not None and vol_90d is not None and price * vol_90d < THIN_DOLLAR_VOLUME


def enrich_and_score(ticker: str, meta: dict, no_fetch: bool = False,
                     spine: dict | None = None, preload: dict | None = None) -> dict | None:
    """Scores one name from its stored EDGAR figures; momentum from the prices store's bars (#380 S4, PR 11).

    A name that gets no card is recorded in ``preload["drops"]`` (when the batch has one) with the reason.
    A US name whose newest annual record ended more than ``fiscal_year.STALE_DAYS`` before the run day
    (``preload["as_of"]``, else today in UTC) gets no card (card O-2, #380 S1; ``fiscal_year.latest_is_stale``: a fresh
    filer whose last revenue figure is older keeps its card, see ``_card_anchor``).
    ``no_price`` is decided on every price source (the stored close, ``financials.current_price``, the quote), never on
    the momentum inputs: a name with a price but no bars is a card with unknown momentum (decision 3), so an expired
    or missing quote costs no request.
    """
    drops = preload.get("drops") if preload is not None else None

    def dropped(reason: str) -> None:
        if drops is not None:
            drops.add(reason, ticker)
        return None

    try:
        financials = _cached_financials(ticker, no_fetch=no_fetch, preload=preload,
                                        spine_country=(meta or {}).get("country"),
                                        security_type=(meta or {}).get("security_type"))
    except (OSError, ValueError, KeyError) as exc:  # pragma: no cover - network / bad payload
        # Anything else (AttributeError, TypeError, ...) is a programming error: it
        # propagates so the runner counts it in ``score_errors`` (#202).
        logger.debug("fin %s: %s", ticker, exc)
        return dropped("fetch_failed")
    if not financials or not financials.get("annual"):
        return dropped("no_annual")
    annual = financials["annual"]
    as_of = (preload or {}).get("as_of") or _run_day()
    if fiscal_year.latest_is_stale(annual, as_of) and _is_us(financials.get("info") or {}):  # foreign stays "foreign"
        return dropped("stale_annual")
    technical = _technical_for(ticker, financials, meta, preload)
    if technical.get("price") is None:
        return dropped("no_price")            # no price in any source, momentum unknown is still a card
    # #2338: UW's screener is stale since UW is off (7 Dec 2026), the served calendar answers, as on Welcome (#1860).
    stored = (preload["earnings"] if preload is not None and "earnings" in preload
              else {**earnings_dates.calendar_next_dates(), **earnings_dates.stored_next_dates()})
    scored_meta = earnings_dates.with_stored_date({**meta, "ticker": ticker}, stored)
    card = score_ticker(ticker, financials, technical, scored_meta, spine,
                        pinned_themes=preload["themes"] if preload is not None else None, as_of=as_of)
    if card is None:
        return dropped("foreign")
    _mark_bar_date(card, technical)
    # #41: the one place the technical inputs are in hand for a scored name (the card does not carry vol_90d).
    if drops is not None and _is_thin(technical.get("price"), technical.get("vol_90d")):
        drops.note_thin(ticker)
    return card


# Funnel steps in the order a name can leave: (key, label, by design). ``excluded_types`` and the scorer's own
# reasons come first; ``score_errors`` and ``unrecorded`` are added by ``_funnel_steps``.
_DROP_STEPS = (
    ("foreign", "Non-US filers and depositary receipts (a 20-F / 40-F filer, an SEC business address outside the US, or an ADR)", True),
    ("stale_annual", f"Latest annual report ended more than {fiscal_year.STALE_DAYS} days ago", True),
    ("no_annual", "No stored SEC EDGAR annual financials", False),
    ("no_price", "No price in any source (the stored close, the financials, the stored quote)", False),
    ("fetch_failed", "Provider error while reading the financials", False),
    # #116: one step per price-hygiene reason, after the board's own reasons. A broken or untradeable series is a
    # data gap, never a board rule, so ``by_design`` is False.
    *((key, f"Price hygiene: {price_hygiene.LABELS[key]}", False) for key in price_hygiene.REASONS),
)


def _funnel_steps(universe_total: int, excluded_types: int, drops: _Drops, score_errors: dict[str, list[str]],
                  scored: int, low_liquidity: int | None = 0, unreadable_sec: int = 0,
                  momentum_unknown: list[str] | None = None,
                  hygiene: price_hygiene.Decision | None = None) -> list[dict]:
    """The shared-format funnel (``core.funnel``): universe, then every reason a name has no card, then scored.

    The drops sum to ``universe_total - scored`` by construction: whatever no reason accounts for is shown as
    ``unrecorded`` instead of vanishing. A reason with no names has no row.

    ``low_liquidity`` and ``unreadable_sec`` (#41) are ``note`` steps, never drops: those names HAVE a card, so
    counting them as drops would break the arithmetic above and misstate the board. They overlap each other by
    design, and ``low_liquidity`` is ``None`` where no liquidity basis was read — an unknown note is left out
    rather than shown as 0. ``momentum_unknown`` (AG review N-2) names the cards whose momentum signal is not fully
    known (no or too few stored bars): a note too, since they have a card. ``hygiene``
    (``price_hygiene.decide``, #116) adds the note for a tripped cap: those names were flagged and KEPT, so they
    are outside the drop arithmetic as well.
    """
    step = funnel_mod.step
    steps = [step("universe", "Universe, all market caps", universe_total, "start")]
    accounted = excluded_types
    if excluded_types:
        steps.append(step("excluded_types", "Excluded security types (ETF, CEF, SPAC, preferred, unit, warrant)",
                          excluded_types, "drop", by_design=True))
    for key, label, by_design in _DROP_STEPS:
        names = sorted(drops.by_reason.get(key, []))
        if names:
            accounted += len(names)
            steps.append(step(key, label, len(names), "drop", by_design=by_design,
                              tickers=names[:funnel_mod.MAX_TICKERS]))
    errored = sorted(t for names in score_errors.values() for t in names)
    if errored:
        accounted += len(errored)
        steps.append(step("score_errors", "Scoring errors (see the log)", len(errored), "drop", by_design=False,
                          tickers=errored[:funnel_mod.MAX_TICKERS]))
    rest = universe_total - accounted - scored
    if rest > 0:
        steps.append(step("unrecorded", "Not scored, reason not recorded", rest, "drop", by_design=False))
    if low_liquidity:
        steps.append(step("low_liquidity", f"Scored, under ${THIN_DOLLAR_VOLUME:,} average daily dollar volume",
                          low_liquidity, "note"))
    if unreadable_sec:
        steps.append(step("unreadable_sec", "Scored, but the financials do not say they came from EDGAR filings",
                          unreadable_sec, "note"))
    if momentum_unknown:
        names = sorted(momentum_unknown)
        steps.append(step("momentum_unknown", "Scored, but momentum unknown (no or too few stored price bars)",
                          len(names), "note", tickers=names[:funnel_mod.MAX_TICKERS]))
    if hygiene is not None and hygiene.capped and hygiene.flagged:
        # #116: above ``DROP_MAX_SHARE`` nothing drops, so the cards stay and the board says why.
        names = sorted(hygiene.flagged)
        steps.append(step("price_hygiene_capped",
                          f"Flagged by the price-hygiene gates and kept: {hygiene.share:.1%} of the scan is over "
                          f"the {price_hygiene.DROP_MAX_SHARE:.0%} cap, so nothing was dropped for it",
                          len(names), "note", tickers=names[:funnel_mod.MAX_TICKERS]))
    steps.append(step("scored", "Scored (a card on the board)", scored, "result"))
    return steps


def _momentum_unknown(cards: list[dict]) -> list[str]:
    """The cards whose momentum signal has an unknown input (AG review N-2): they cannot pass it."""
    return [c["ticker"] for c in cards for s in (c.get("signals") or [])
            if s.get("key") == "momentum" and (s.get("known") or 0) < (s.get("total") or 0)]


def _quarter(period) -> tuple[int, int] | None:
    """``(year, quarter)`` of a 13F period key (an ISO quarter end), else None."""
    try:
        d = date.fromisoformat(str(period)[:10])
    except ValueError:
        return None
    return d.year, (d.month - 1) // 3 + 1


def _settled(periods: dict) -> list:
    """The 13F periods whose filing deadline has passed, oldest first: a quarter still arriving holds a part of
    itself (#514)."""
    return sorted(k for k, v in periods.items() if v.get("complete", True))


def _institutional(ticker: str, totals: dict, shares_outstanding: float | None = None,
                   shares_out_source: str = "stored", factors: dict | None = None) -> dict:
    """13F institutional ownership: the newest settled quarter, and its share change against the quarter right
    before it. ``inst_quarter`` / ``inst_prev_quarter`` name them (``2026 Q1``); when the quarter before is not
    stored, there is no QoQ change rather than one over two quarters (AG review SF-3, PR 6).

    A quarter whose filing deadline has not passed (``complete`` false) holds a part of itself (#514) and is skipped.
    ``factors`` maps an ISO quarter end to the split factor that puts its share count on today's basis (shares ÷
    factor, a split after the quarter: avo, 9 Nov 2026, GOSS read 6,242 % without it). ``inst_ownership_pct`` is
    that quarter's shares ÷ ``shares_outstanding``, the 13F board's ``% Out`` (#481), and ``ownership`` says which
    quarter it came from and where the shares outstanding came from (``shares_out_source``); without either there
    is no share and no provenance. A 13F share above shares outstanding cannot be a holding: the bases differ, so
    the share is unknown and ``inst_over_100`` says so (#2399: a holding of another class of the issuer). The QoQ change is
    computed only when both quarters have a known split factor, on one basis; otherwise there is no change rather
    than two bases mixed (#2399 F4)."""
    out = {"inst_holders": None, "inst_new": None, "inst_exited": None,
           "inst_buy_flow": None, "inst_sell_flow": None,
           "inst_shares": None, "inst_shares_delta_pct": None,
           "inst_quarter": None, "inst_prev_quarter": None,
           "inst_ownership_pct": None, "ownership": None, "inst_over_100": None}
    periods = totals.get(ticker)
    if not periods:
        return out
    try:
        sorted_periods = _settled(periods)
    except TypeError:
        return out
    if not sorted_periods:
        return out
    latest = sorted_periods[-1]
    p = periods[latest]
    factors = factors or {}
    f_cur = factors.get(str(latest)[:10])
    out["inst_holders"] = p.get("holders")
    out["inst_new"] = p.get("new_holders")
    out["inst_exited"] = p.get("exited_holders")
    out["inst_buy_flow"] = p.get("buy_flow")
    out["inst_sell_flow"] = p.get("sell_flow")
    out["inst_shares"] = p.get("shares")
    if p.get("shares") is not None and shares_outstanding:
        ratio = p["shares"] / (f_cur or 1.0) / shares_outstanding
        out["inst_ownership_pct"] = None if ratio > 1 else ratio
        out["inst_over_100"] = ratio > 1
        out["ownership"] = {"source": "sec13f", "session": str(latest)[:10], "shares_out": shares_out_source,
                            "split_factor": f_cur, "over_100": ratio > 1}
    q = _quarter(latest)
    out["inst_quarter"] = f"{q[0]} Q{q[1]}" if q else None
    if len(sorted_periods) >= 2 and q:
        pq = _quarter(sorted_periods[-2])
        if pq and pq[0] * 4 + pq[1] == q[0] * 4 + q[1] - 1:          # the quarter right before, not two back
            out["inst_prev_quarter"] = f"{pq[0]} Q{pq[1]}"
            prev_key = sorted_periods[-2]
            prev_shares = periods[prev_key].get("shares")
            cur = p.get("shares")
            f_prev = factors.get(str(prev_key)[:10])
            # A quarter with no known flow (#2664: the share became reportable then) has no change either.
            if (p.get("buy_flow", 0) is not None and prev_shares is not None and cur is not None and prev_shares
                    and f_cur is not None and f_prev is not None):
                cur_adj = cur / f_cur
                prev_adj = prev_shares / f_prev
                if prev_adj:
                    out["inst_shares_delta_pct"] = (cur_adj - prev_adj) / prev_adj
    return out


def _points_bucket(p: int) -> str:
    # #2252 F5: the default rules reach at most 8 points; 9 is no longer a band.
    if p >= 7:
        return "pts_8_7"
    if p >= 5:
        return "pts_6_5"
    return "pts_lt5"


GROWTH_SORT_CAP = 1.0   # growth sorts capped at +100 %: a bigger base effect does not outrank a steadier name


def _sort_growth(c: dict) -> tuple:
    """The growth part of the sort key: capped at ``GROWTH_SORT_CAP``; unknown, or flagged ``suspicious_growth``
    (> +500 %, #380 S1), after every known growth."""
    g = c.get("rev_growth")
    if g is None or "suspicious_growth" in (c.get("flags") or []):
        return (1, 0.0)
    return (0, -min(g, GROWTH_SORT_CAP))


def _sort_cards(cards: list[dict]) -> None:
    """Tier (3, 2, none), then points, then capped growth, then ticker (#380 S2)."""
    cards.sort(key=lambda c: (-(c.get("tier") or 0), -(c["total_points"] or 0), _sort_growth(c), c["ticker"]))


def scored_before(cards: list[dict]) -> bool:
    """True when a card was scored by an older model version than this code's (rows a Fetch stored before an
    upgrade: no ``model_version``, or another one). The board then shows every card under a banner (#380 S2)."""
    from revenuechaser.module_asymmetric_growth import freeze
    current = freeze.model_version()
    return any(c.get("model_version") != current for c in cards)


def _ownership_counts(cards: list[dict]) -> dict:
    """``{"sec13f", "quarter"}`` (#481): how many scored names show a 13F institutional share, and the newest quarter
    behind them. ``stored_result`` restores the provenance from ``period_ends["inst_13f_source"]`` (#2252 M3); a
    card without it (a row stored before the key) carries no provenance, so a summary counted from cards alone
    answers ``None``/``None`` — unknown, never 0, the rule ``low_liquidity`` follows."""
    if not any("ownership" in c for c in cards):
        return {"sec13f": None, "quarter": None}
    # A card whose share is unknown (13F above 100 %, #2399) shows no institutional share, so it is not counted.
    marks = [c["ownership"] for c in cards
             if c.get("ownership") and c.get("inst_ownership_pct") is not None]
    return {"sec13f": len(marks), "quarter": max((m["session"] for m in marks), default=None)}


def _summary(cards: list[dict], excluded_types: int | None, score_errors: dict[str, int],
             thin: list[str] | None = None) -> dict:
    """The run's counts. ``thin`` is the batch's low-liquidity note (``_Drops.thin``, #41).

    ``low_liquidity`` and ``unreadable_sec`` answer two independent questions — is this name too thin to read, and
    were its financials read from EDGAR — so they OVERLAP by design: a thin name without EDGAR provenance is in
    both. The
    "counted once" rule belongs to drops, which have to sum to the universe; ``core.funnel.validate`` sums only
    ``kind == "drop"``, so excluding one note from the other would buy no arithmetic and would instead make
    ``unreadable_sec`` answer a different question than its label asks (#106 review).

    A summary counted from cards alone (a Refresh with no stored header) has no liquidity basis, so its
    ``low_liquidity`` is ``None`` (unknown) and never 0: the cards do not carry ``vol_90d``, and a board that prints
    0 for a figure nobody measured is making a claim. ``unreadable_sec`` is a card property, so it is counted on
    that path too — and it is the same number there as on a Fetch, which the exclusion would have broken.
    ``ownership`` (#34 D20) is counted the same way, from the cards' provenance.
    """
    thin_names = set(thin or ())
    return {
        "scanned": len(cards),
        "excluded_types": excluded_types,
        "no_spine_gics": sum(1 for c in cards if c["sector"] == "Unclassified"),
        "pts_8_7": sum(1 for c in cards if (c["total_points"] or 0) >= 7),   # #2252 F5
        "pts_6_5": sum(1 for c in cards if 5 <= (c["total_points"] or 0) <= 6),
        "pts_lt5": sum(1 for c in cards if (c["total_points"] or 0) < 5),
        "tier_3": sum(1 for c in cards if c.get("tier") == 3),
        "tier_2": sum(1 for c in cards if c.get("tier") == 2),
        "tier_none": sum(1 for c in cards if c.get("tier") not in (2, 3)),
        "sector_not_comparable": sum(1 for c in cards if "sector_not_comparable" in (c.get("flags") or [])),
        "no_recent_revenue": sum(1 for c in cards if "no_recent_revenue" in (c.get("flags") or [])),
        "disruptive_themed": sum(1 for c in cards if c["themes"]),
        "tech_breakthrough": sum(1 for c in cards if c["tech_breakthrough"]),
        "score_errors": sum(score_errors.values()),
        "score_error_types": score_errors,
        # #41: reporting only, and the two overlap on purpose (a thin name without EDGAR provenance is in both)
        # answers its own question. The names that got no card for a filings reason (``no_annual`` /
        # ``fetch_failed``) are drops and are not counted here.
        "low_liquidity": None if thin is None else sum(1 for c in cards if c["ticker"] in thin_names),
        "unreadable_sec": sum(1 for c in cards if c.get("source") != EDGAR_SOURCE),
        "momentum_unknown": len(_momentum_unknown(cards)),   # AG review N-2: no or too few stored bars
        "ownership": _ownership_counts(cards),   # #481: names with a 13F institutional share
    }


HEADER_KEYS = ("asof", "data_as_of", "universe_total", "universe_generated_at", "universe_refreshed_by",
               "universe_partial", "funnel_steps", "summary")


def cards_key(cards: list[dict]) -> str:
    """A key of the stored rows a card list holds: a Fetch's header belongs to the stored rows it wrote, their
    points, model and price session (#2252 F8)."""
    import hashlib
    rows = []
    for c in cards:
        pts = c.get("total_points")
        points = "" if pts is None else str(int(round(float(pts))))
        model = c.get("model_version") or ""
        price_bar = (c.get("period_ends") or {}).get("price_bar") or ""
        rows.append(f"{str(c.get('ticker'))}|{points}|{model}|{price_bar}")
    return hashlib.sha256("\n".join(sorted(rows)).encode()).hexdigest()[:16]


def fetch_header(result: dict) -> dict:
    """The part of a Fetch's result a Refresh cannot count from the cards (review F3): when it ran, the prices session,
    the universe, the funnel and the run's notes; keyed to the cards it wrote (``cards_key``)."""
    return {**{k: result.get(k) for k in HEADER_KEYS}, "cards_key": cards_key(result.get("cards") or [])}


def stored_result(header: dict | None = None) -> dict:
    """What a Refresh shows (S5, Common K4 #383 R1): the last Fetch, read back, never re-scored.

    The cards are the ``ticker_scores`` rows (``ticker_store``), sorted as a Fetch sorts them, with their index
    labels. ``header`` is the last Fetch's ``fetch_header``: used when it was written for these very rows (same
    ``cards_key``), so the page keeps its date, prices session and funnel (review F3); otherwise the summary is
    counted from the cards and there is no funnel. No stored card: the no-data message (no stored universe, or no
    stored scan). No scorer, no network, no write.
    """
    from revenuechaser.core import ticker_store
    from revenuechaser.core.index_registry import annotate_cards
    from revenuechaser.core.scan_quality import no_data_message

    cards = ticker_store.all_cards()
    asof = ticker_store.asof()
    result = {"asof": asof or "", "data_as_of": None, "universe_total": None, "universe_generated_at": None,
              "universe_refreshed_by": None, "universe_partial": False, "funnel_steps": None, "summary": {},
              "cards": cards, "thresholds": THRESHOLDS}
    if not cards:
        stored = _spine.has_universe()        # the universe the boards read (Opus review M1), not the old table
        reason = "no_scan_stored" if stored else "no_universe_stored"
        result.update(universe_total=0, no_data_reason=reason, no_data_message=no_data_message(reason))
        return result
    for c in cards:
        # The two card fields the table keeps under another name (#587 live check, 17 Nov 2026): a Refresh's JSON
        # carries them as a Fetch's does. The 13F provenance rides in ``period_ends["inst_13f_source"]``
        # (#2252 M3); rows stored before it carry no key and keep answering unknown.
        c.setdefault("fiscal_year", c.get("anchor_fy"))
        c.setdefault("basis", (c.get("period_ends") or {}).get("basis"))
        pe = c.get("period_ends") or {}
        if "inst_13f_source" in pe:
            c["ownership"] = pe["inst_13f_source"]
    _sort_cards(cards)
    annotate_cards(cards)
    if header and header.get("cards_key") == cards_key(cards):
        result.update({k: header.get(k) for k in HEADER_KEYS})
    else:
        result["summary"] = _summary(cards, None, {})
    return result


def run_asymmetric_growth_hunter(uw=None, max_workers: int = 10,
                                 refresh_universe: bool = False,
                                 no_fetch: bool = False, run_id: str | None = None) -> dict:
    """Evreni çeker, paralel skorlar, 13F ile zenginleştirir, özet + kart listesi döndürür.

    ``no_fetch=True`` (store only) never goes online, not even to EDGAR for a name the store lacks. No provider
    besides EDGAR is asked (#645).

    ``data_as_of`` is the newest prices-store session among the cards this Fetch scored (#380 S4): the price session their
    momentum came from, None when no card has a bar.
    """
    universe, u_stats = _spine.universe_with_stats(board="asymmetric_growth")
    # R5 D-2 (#88): the board's type filter (PR 2, ``BOARD_OPERATING_ONLY``): growth signals need company data,
    # so by default the identity master's excluded types (CEF, ETF/ETP, SPAC, preferred, unit, warrant) do not screen.
    excluded = (_spine.excluded_tickers() if _spine.BOARD_OPERATING_ONLY["module_asymmetric_growth"] else set())
    to_score = [r for r in universe if r["ticker"] not in excluded]
    spine = _spine.spine_gics()
    cards = []
    card_days: dict[str, date] = {}          # ticker -> the session its bars end on, for ``data_as_of`` (#380 S4)
    score_errors: dict[str, int] = {}  # exception type -> tickers dropped by it (#202)
    error_tickers: dict[str, list[str]] = {}  # the same, by name (the funnel lists them)
    drops = _Drops()
    run_day = _run_day()                    # anchor age is judged against the day the scan runs (card O-2)
    scan_session = _price_session()         # one price cutoff for the whole Fetch, so no batch reads a newer SPY bar
    # #2338: UW's screener is stale since UW is off (7 Dec 2026), the served calendar answers, as on Welcome (#1860);
    # the screener wins where it holds a name. One read per run, not per batch (#304).
    stored_earnings = {**earnings_dates.calendar_next_dates(), **earnings_dates.stored_next_dates()}
    flagged: dict[str, str] = {}            # ticker -> price-hygiene reason (#116), decided once the scan is in
    with ThreadPoolExecutor(max_workers=max_workers, **opens.pool_kwargs()) as ex:
        # The store is read in bulk per batch (a fixed number of queries each), not once per ticker (#150 U13);
        # a batch bounds how many EDGAR and payload rows are in memory at once.
        for start in range(0, len(to_score), PRELOAD_BATCH):
            job_control.checkpoint()            # a cancel or a passed deadline (#243) loads no further batch
            batch = to_score[start:start + PRELOAD_BATCH]
            preload = _preload([r["ticker"] for r in batch], no_fetch, scan_session)
            preload["earnings"] = stored_earnings   # #304: read once per run, not per batch
            preload["drops"] = drops
            preload["as_of"] = run_day
            bar_sessions = _newest_bar_sessions(preload.get("bars") or {})   # where each card's price date comes from
            flagged.update(_price_flags(preload))      # #116: pure, on the bars this batch already read
            futs = {ex.submit(enrich_and_score, r["ticker"], r, no_fetch, spine, preload): r["ticker"]
                    for r in batch}
            for fut in as_completed(futs):
                if job_control.stop_requested():  # stop scoring: nothing is returned to write or freeze
                    job_control.stop_pool(futs)
                try:
                    card = fut.result()
                except Exception as exc:  # per-ticker isolation; counted and shown, never silent
                    score_errors[type(exc).__name__] = score_errors.get(type(exc).__name__, 0) + 1
                    error_tickers.setdefault(type(exc).__name__, []).append(futs[fut])
                    logger.warning("AG scoring failed for %s: %s: %s", futs[fut], type(exc).__name__, exc)
                    continue
                if card:
                    cards.append(card)
                    day = bar_sessions.get(card["ticker"])
                    if day is not None:
                        card_days[card["ticker"]] = day
    # #116 C: the gates drop, under ``price_hygiene.DROP_MAX_SHARE`` of the scanned names. Only a name WITH a card
    # can be dropped here, so a name that already left for another reason is never counted twice.
    carded = {c["ticker"] for c in cards}
    hygiene = price_hygiene.decide({t: v for t, v in flagged.items() if t in carded}, len(to_score))
    if hygiene.capped and hygiene.flagged:
        logger.warning("AG: %d of %d scanned names (%.1f%%) are flagged by the price-hygiene gates, over the %.0f%% "
                       "cap: nothing dropped for it", len(hygiene.flagged), len(to_score), 100 * hygiene.share,
                       100 * price_hygiene.DROP_MAX_SHARE)
    if hygiene.dropped:
        out = {t for names in hygiene.dropped.values() for t in names}
        for reason, names in hygiene.dropped.items():
            for ticker in names:
                drops.add(reason, ticker)
        cards = [c for c in cards if c["ticker"] not in out]
        logger.info("AG: %d names dropped by the price-hygiene gates (%s)", len(out),
                    ", ".join(f"{k} {len(v)}" for k, v in sorted(hygiene.dropped.items())))
    # #380 S4: the newest session among the cards the board SHOWS, so a dropped name never dates the board.
    days = [d for t, d in card_days.items() if t in {c["ticker"] for c in cards}]
    data_as_of: date | None = max(days) if days else None

    totals = ownership.sec13f_totals()      # #16: the stored rows, not the 13F board's engine
    shares_out = ownership.shares_outstanding(c["ticker"] for c in cards)   # the 13F board's reader (#646)
    # #2399: the factor of both quarters a card reads (the newest and the one before it), one rule for every quarter.
    factor_periods = {}
    for c in cards:
        try:
            settled = _settled(totals.get(c["ticker"]) or {})
        except TypeError:
            settled = []
        if settled:
            factor_periods[c["ticker"]] = settled[-2:]
    factors = ownership.split_factors_13f(factor_periods)
    from revenuechaser.module_asymmetric_growth import freeze
    version = freeze.model_version()        # the rows say which rules scored them (old-rows view, #380 S2)
    for c in cards:
        so_row = shares_out.get(str(c["ticker"]).strip().upper()) or {}
        so = so_row.get("shares")
        so_source = "market_cap/price" if so_row.get("source") == "estimate" else "stored"
        inst = _institutional(c["ticker"], totals, so, so_source, factors.get(c["ticker"], {}))
        over = inst.pop("inst_over_100")
        if over is True:
            c.setdefault("flags", []).append("inst_pct_over_100")
        # The 13F quarters the card read are period ends it read: they ride in ``period_ends`` (a JSON column of
        # ``ticker_scores``), so a Refresh shows them too (AG review SF-3).
        c.setdefault("period_ends", {})["inst_13f"] = [inst.pop("inst_quarter"), inst.pop("inst_prev_quarter")]
        # #2252 M3: the provenance rides in period_ends too (None when no share), so a Refresh restores it.
        c["period_ends"]["inst_13f_source"] = inst["ownership"]
        c.update(inst)
        c["model_version"] = version

    _sort_cards(cards)

    from revenuechaser.core.index_registry import annotate_cards
    annotate_cards(cards)

    summary = _summary(cards, len(universe) - len(to_score), score_errors, drops.thin)

    result = {
        "asof": datetime.now(timezone.utc).isoformat(),
        "data_as_of": data_as_of.isoformat() if data_as_of else None,
        "universe_total": len(universe),
        "universe_generated_at": u_stats.get("universe_generated_at"),
        "universe_refreshed_by": u_stats.get("universe_refreshed_by"),
        "universe_partial": bool(u_stats.get("partial")),
        "funnel_steps": _funnel_steps(len(universe), summary["excluded_types"], drops, error_tickers, len(cards),
                                      summary["low_liquidity"], summary["unreadable_sec"], _momentum_unknown(cards),
                                      hygiene),
        "summary": summary,
        "cards": cards,
        "thresholds": THRESHOLDS,
    }
    if not universe:
        # The board says why it is empty (#145): a Refresh never loads the universe, a Fetch may find none.
        from revenuechaser.core.scan_quality import no_data_message
        reason = "no_universe_stored" if no_fetch else "no_universe"
        result["no_data_reason"] = reason
        result["no_data_message"] = no_data_message(reason)
    return result


# Varsayılan eşikler — JS slider'ları bununla başlatılır (client-side re-score).
THRESHOLDS = {
    "rev_growth": REV_GROWTH_MIN,
    "accelerating": True,
    "gross_margin": GROSS_MARGIN_MIN,
    "fcf": True,
    "net_debt_assets": NET_DEBT_ASSETS_MAX,
    "runway": RUNWAY_YEARS_MIN,
    "dist_52w": DIST_52W_MAX,
    "vol_ratio": VOL_RATIO_MIN,
    "above_sma50": True,
    "rd_intensity": RND_INTENSITY_MIN,
    "dilution": DILUTION_WARN,
}

# The C18 rules the scan applies (#380 S1): part of the model version, so a change in ``core/fiscal_year.py``
# moves the ledger's hash too.
RULES = {
    "stale_days": fiscal_year.STALE_DAYS,
    "suspicious_growth": fiscal_year.SUSPICIOUS_GROWTH,
    "tier_min_passes": TIER_MIN_PASSES,
    "not_comparable_sectors": sorted(sector_rules.NOT_COMPARABLE_SECTORS),   # #380 S6 (C17)
    # #380 S4: the momentum windows, read from the prices store (split basis) up to the scan's session. In RULES so a change moves
    # the ledger's hash like every other rule the board scores with.
    "momentum_windows": {"high_52w": BARS_52W, "high_52w_min": BARS_52W_MIN, "sma50": BARS_SMA, "vol_3m": BARS_3M, "vol_10d": BARS_10D},
}

# ── Forecast ledger (#128) ──
# Bump by hand when the scoring logic changes in a way THRESHOLDS and RULES do not show. The ledger stamps
# every frozen row with "<SELECTION_VERSION>+<hash of THRESHOLDS and RULES>"; a golden
# test (tests/test_ag_freeze_128.py) fails when a threshold changes without this bump.
# 4: #380 S1 honest signals (C18 growth / margin / share basis, stale anchors excluded).
# 5: #380 S2 tiers (sort by tier, ledger bucket tier + points).
# 6: #380 S4 momentum from D01 bars of the scored session (no per-name Yahoo technical fallback).
# 7: review SF-4 (G6, build plan PR 14): growth, margins and survival read three trailing years from the quarters
#    when 10-Qs follow the anchor year, else the fiscal years; the statements come from the fundamentals layer.
# 8: PR 11 (G3) the momentum bars come from the prices store (Alpaca, split basis) instead of D01. G3 and G6 each
#    bumped 6 to 7 on their own branches; the second to land takes 8.
# 9: board review of 17 Nov 2026 (#1001): B1 debt-free inference, C1 runway not needed with positive FCF, D1 52-week
#    high from 63 bars, F1 growth above +500 % scores unknown.
# 10: ``fiscal_year.prior`` finds the year before by period end when the key skips a year (52/53-week filers;
#     Fundamentals unknown-rules plan v2, E1).
# 11: quarters under an older tag fill the quarterly pick (sec_edgar._backfill_quarters, Fundamentals unknown-rules F).
# 12: capex components, IFRS lines and partnership equity fill missing years (Fundamentals unknown-rules E4).
# 13: C18 lane (RC-AG): accelerating unknown on suspicious growth (#2400), trailing year only when the quarters add up to the year (#2252 F1), zero FCF has no runway (F6), non-positive assets give no net-debt share (F7), ADRs leave as foreign (M1), 13F share above 100 % unknown and the QoQ change on one split basis (#2399), the unused market-cap range leaves the model identity (#2307).
# 14: cash read from two more SEC tags where the mapped ones report nothing (sec_edgar._fill_cash, #2063 T13).
# 15: no debt-free inference for Financial Services and Real Estate: net debt reads unknown there (#2994).
# 16: a trailing year is refused only when its quarters miss the year by more than 2 % of the line and 1 % of revenue
#     (C53, avo 26 Dec 2026, #2973); restated years are seen after the re-extract build.
#     A year with material interest paid, or a table of debt due, is not debt-free (#2994).
SELECTION_VERSION = "16"
# A run where more than this share of the tickers it attempted failed to score is not frozen:
# the board is missing too much to stand for the day (#202 counts the errors).
FREEZE_MAX_SCORE_ERROR_RATE = 0.01
