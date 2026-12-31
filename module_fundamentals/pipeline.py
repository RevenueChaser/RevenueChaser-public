"""Fundamental Analysis pipeline — universe -> EDGAR fundamentals + price -> screen -> payload.

Two-phase:
  1. Reuse the Asymmetric Growth Hunter's universe (the SEC exchange file's
     Nasdaq / NYSE / CBOE rows with Yahoo screener quotes joined on), then the
     7-A prefilter (price and dollar volume on D04's quotes, ``core.screen_common.prefilter``).
  2. D01 bars (levels nominal, returns adjusted, ``screen_common.load_bars``) + SEC EDGAR
     (annual 10-K + quarterly 10-Q) per kept ticker -> 3 screeners (Rule of 40 / Quality /
     Momentum) -> the rules each candidate passed (ranked by count, then Rule of 40) -> every
     candidate in the payload. No shortlist cap and no top-N cut (#383 R3 C12, card C).

Market-cap filtering is applied client-side (universal filters).
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import date as _date
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from revenuechaser.core.config import to_float as _to_float
from revenuechaser.core.index_registry import annotate_cards
from revenuechaser.core.liquidity import liquid_assets
from revenuechaser.core.providers import sec_edgar
from revenuechaser.core.providers.result import ProviderHealth
from revenuechaser.core.reporting_common import write_artifact
from revenuechaser.core import funnel
from revenuechaser.module_swing_potential import config as swing_config
from revenuechaser.module_swing_potential.indicators import compute_indicators
from revenuechaser.core import fiscal_year, trailing_year
from revenuechaser.core import screen_common
from revenuechaser.core import universe as _universe
from revenuechaser.core.taxonomy import assign_themes

from revenuechaser.core.scan_quality import ohlc_drop_reason

from . import config
from . import countries
from . import debt as _debt
from . import events
from . import long_term
from . import matrix
from . import screeners
from . import turnaround
from .screeners import evaluate_momentum, evaluate_quality, evaluate_rule_of_40, is_distorted

logger = logging.getLogger(__name__)

# This Fetch's EDGAR reads (Common K3, #80). A Refresh does not reset it: it serves the stored payload.
_EDGAR_HEALTH = ProviderHealth("SEC EDGAR")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _today():
    """The run's calendar date (a seam: tests monkeypatch it for the stale-filer gate, #386 F1)."""
    return _date.today()


def _ret(close, n: int) -> float | None:
    if close is None or len(close) < n + 1 or n <= 0:
        return None
    base = _to_float(close.iloc[-1 - n])
    last = _to_float(close.iloc[-1])
    if not base or not last:
        return None
    return last / base - 1.0


def _rs_vs_spy(own_close, spy_close, n: int = 126) -> float | None:
    """``n``-session return vs SPY on their shared sessions (#2485), or None when either has too few."""
    if own_close is None or spy_close is None:
        return None
    joined = own_close.to_frame("r").join(spy_close.rename("s"), how="inner").dropna()
    own_ret, spy_ret = _ret(joined["r"], n), _ret(joined["s"], n)
    return own_ret - spy_ret if own_ret is not None and spy_ret is not None else None


# Consecutive fiscal quarters end ~91 days apart; a few days either way is calendar slack (#148 U3).
_QUARTER_GAP_DAYS = (80, 102)


def _is_preliminary(rec: dict, field: str) -> bool:
    """A figure the fundamentals layer filled from UW's press release ahead of the 10-Q (``preliminary``, G6) is not
    a reported quarter either, so it never forms a TTM run: the card names the SEC statements it scored (Opus review
    S4). Default chosen, change if avo prefers UW's quarter in the TTM with a label on the card."""
    return field in (rec.get("preliminary") or [])


def _quarter_run(quarterly: list[dict], field: str, n: int) -> tuple[list[float], list[str]] | None:
    """The newest ``n`` quarters that have a ``field`` figure, as ``(values, period ends)``, only when those
    quarters are consecutive (period ends ~91 days apart). ``None`` otherwise: a gap (no Q4 on a 10-Q only run, a
    missing quarter) is never summed as if it were a trailing year (#148 U3). A derived quarter (Q4 as the fiscal year
    minus the first three, marked in ``derived``) counts: it is the difference of two filed figures (#832, avo 15 Nov
    2026 "A"), so the trailing year is the last twelve months and not the fiscal year."""
    ordered = sorted(quarterly, key=lambda q: str(q.get("period")))   # a run is the newest n, whatever the list order
    have = [(q.get("period"), _to_float(q.get(field))) for q in ordered
            if _to_float(q.get(field)) is not None and not _is_preliminary(q, field)]
    if len(have) < n:
        return None
    tail = have[-n:]
    try:
        ends = [_date.fromisoformat(str(p)[:10]) for p, _v in tail]
    except (ValueError, TypeError):
        return None
    lo, hi = _QUARTER_GAP_DAYS
    if any(not lo <= (b - a).days <= hi for a, b in zip(ends, ends[1:])):
        return None
    return [v for _p, v in tail], [str(p)[:10] for p, _v in tail]


def _ttm_sum(quarterly: list[dict], field: str, end: str) -> float | None:
    """Sum of the newest four consecutive ``field`` quarters, only when they end on ``end``."""
    run = _quarter_run(quarterly, field, 4)
    return sum(run[0]) if run and run[1][-1] == end else None


# The Rule of 40 inputs (the TTM is built for these three together) and the ones that cannot be negative
# (``sec_edgar._NON_NEGATIVE_FLOWS``: a negative revenue or capex is an extraction or restatement artefact, D1).
_RO40_FIELDS = ("revenue", "operating_cash_flow", "capex")
_NON_NEGATIVE = frozenset({"revenue", "capex"})
_NEXT_START_DAYS = (1, 7)    # a fiscal year starts 1-7 days after the last one ended (sec_edgar.py:501-503)
_YEAR_DAYS = (350, 380)      # sec_edgar._YEAR_DAYS: the same period one fiscal year earlier


def _iso_date(s):
    try:
        return _date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def _days(a, b) -> int | None:
    da, db = _iso_date(a), _iso_date(b)
    return None if da is None or db is None else (db - da).days


def _fy_inputs(rec: dict, fields) -> tuple[dict, str, str] | None:
    """``({field: value}, start, end)`` of one annual record when every field has a value, a ``period_starts`` and a
    ``period_ends`` entry and all fields share one start and one end; else None."""
    starts, ends, vals = rec.get("period_starts") or {}, rec.get("period_ends") or {}, {}
    s_set, e_set = set(), set()
    for f in fields:
        v = _to_float(rec.get(f))
        if v is None or not starts.get(f) or not ends.get(f):
            return None
        vals[f] = v
        s_set.add(starts[f])
        e_set.add(ends[f])
    if len(s_set) != 1 or len(e_set) != 1:
        return None
    return vals, s_set.pop(), e_set.pop()


def _ytd(rec: dict, field: str):
    """``(start, months, value)`` of the cumulative fact the extractor stored for ``field`` on this record."""
    e = (rec.get("ytd") or {}).get(field)
    if not e:
        return None
    v = _to_float(e.get("val"))
    return None if v is None else (e.get("start"), e.get("months"), v)


def _ytd_point(quarterly: list[dict], fields, start: str, months: int, near_end: str):
    """``(end, {field: value})`` of the record that ends one fiscal year before ``near_end`` and whose ``ytd`` holds,
    for every field, the ``months`` fact that starts on ``start``; else None."""
    for q in reversed(quarterly):
        end = str(q.get("period"))[:10]
        gap = _days(end, near_end)
        if gap is None or not _YEAR_DAYS[0] <= gap <= _YEAR_DAYS[1]:
            continue
        vals = {}
        for f in fields:
            y = _ytd(q, f)
            if not y or y[0] != start or y[1] != months:
                break
            vals[f] = y[2]
        else:
            return end, vals
    return None


def _ro40_fields(year: dict) -> tuple[str, ...]:
    """What the Rule of 40 reads on ``year``: the free cash flow, or the EBITDA that stands in for it when the filer has
    no capex or no operating cash flow line (#386 F2, #3365)."""
    has = {f for f in (*_RO40_FIELDS, "ebit", "depreciation") if _to_float(year.get(f)) is not None}
    if has.issuperset(_RO40_FIELDS) or "ebit" not in has:
        return _RO40_FIELDS
    return ("revenue", "ebit", "depreciation") if "depreciation" in has else ("revenue", "ebit")


def _ttm_point(annual: list[dict], quarterly: list[dict], i: int):
    """The Rule of 40 inputs on ``annual[i]`` plus the newest YTD after it, minus the same YTD a year earlier.

    ``(point, reason)``: ``point`` is a dict (current end, prior-year end, months, the pieces, ``ttm``) or None, with
    the reason it is None. ``latest_is_fy``: no 10-Q after the 10-K, the normal case right after a filing."""
    fields = _ro40_fields(annual[i])
    fy0 = _fy_inputs(annual[i], fields)
    if fy0 is None:
        return None, "fy_incomplete"
    vals0, s0, e0 = fy0
    cur_end = cur_start = None
    for q in reversed(quarterly):
        end = str(q.get("period"))[:10]
        if end <= e0:
            break
        for f in fields:
            y = _ytd(q, f)
            gap = _days(e0, y[0]) if y else None
            if gap is not None and _NEXT_START_DAYS[0] <= gap <= _NEXT_START_DAYS[1]:
                cur_end, cur_start = end, y[0]
                break
        if cur_end:
            break
    if cur_end is None:
        later = any(str(q.get("period"))[:10] > e0 for q in quarterly)
        return None, ("ytd_incomplete_current" if later else "latest_is_fy")
    rec = next(q for q in quarterly if str(q.get("period"))[:10] == cur_end)
    cur, months = {}, set()
    for f in fields:
        y = _ytd(rec, f)
        if not y or y[0] != cur_start:
            return None, "ytd_incomplete_current"
        cur[f] = y[2]
        months.add(y[1])
    if len(months) != 1 or next(iter(months)) not in (3, 6, 9):
        return None, "ytd_incomplete_current"
    m = months.pop()
    prior = _ytd_point(quarterly, fields, s0, m, cur_end)
    if prior is None:
        return None, "ytd_incomplete_prior"
    p_end, prev = prior
    return {"end": cur_end, "prior_end": p_end, "months": m, "fy": vals0, "fy_start": s0, "fy_end": e0,
            "ytd": cur, "ytd_prior": prev, "ttm": {f: vals0[f] + cur[f] - prev[f] for f in fields}}, None


def _negative_fields(p: dict) -> list[str]:
    """Non-negative fields whose FY, YTD, prior YTD or FY - prior YTD (the rest of last year) is below zero."""
    return [f for f in p["ttm"] if f in _NON_NEGATIVE
            and (min(p["fy"][f], p["ytd"][f], p["ytd_prior"][f]) < 0 or p["fy"][f] - p["ytd_prior"][f] < 0)]


def _ro40_point(quarterly: list[dict], annual: list[dict]):
    """``(point, growth, reason)`` for the TTM Rule of 40, or ``(None, None, reason)`` and the basis is the year's.

    Growth is the TTM revenue against the TTM revenue one year earlier (D3): the prior fiscal year plus last year's
    YTD minus the YTD two years back, on the same months."""
    quarterly = sorted(quarterly, key=lambda q: str(q.get("period")))
    i = fiscal_year.anchor(annual)
    if i is None:
        return None, None, "no_annual"
    p, why = _ttm_point(annual, quarterly, i)
    if p is None:
        return None, None, why
    bad = _negative_fields(p)
    if bad:
        return None, None, "negative:" + "+".join(bad)
    if p["ttm"]["revenue"] <= 0:
        return None, None, "nonpositive_revenue"
    j = fiscal_year.prior(annual, i)
    if j is None:
        return None, None, "prior_fy_missing"
    fy1 = _fy_inputs(annual[j], ("revenue",))
    if fy1 is None:
        return None, None, "prior_fy_incomplete"
    v1, s1, e1 = fy1
    gap = _days(e1, p["fy_start"])
    if gap is None or not _NEXT_START_DAYS[0] <= gap <= _NEXT_START_DAYS[1]:
        return None, None, "prior_fy_not_adjacent"

    p2 = _ytd_point(quarterly, ("revenue",), s1, p["months"], p["prior_end"])
    if p2 is None:
        return None, None, "ytd_incomplete_prior2"
    y2 = p2[1]["revenue"]
    if min(v1["revenue"], y2) < 0 or v1["revenue"] - y2 < 0:
        return None, None, "negative_prior:revenue"
    prev_ttm = v1["revenue"] + p["ytd_prior"]["revenue"] - y2
    if prev_ttm <= 0:
        return None, None, "nonpositive_prior_ttm"
    # C15 (avo 12 Dec 2026 "A", code review H1), after every other reason: a year whose figure does not agree with the
    # quarters and the year to date the trailing year reads was restated beside quarters as first filed, so the trailing
    # year would mix two bases; the card reads the fiscal years.
    if any(trailing_year.year_adds_up(annual[i], quarterly, f, (p["prior_end"], p["months"], p["ytd_prior"][f]))
           is False for f in p["ttm"]):
        return None, None, "year_inconsistent"
    if trailing_year.year_adds_up(annual[j], quarterly, "revenue", (p2[0], p["months"], y2)) is False:
        return None, None, "prior_year_inconsistent"          # FTV: FY2024 restated, Q1-Q2 2024 not
    p = {**p, "ttm_prior_revenue": prev_ttm}
    return p, (p["ttm"]["revenue"] - prev_ttm) / prev_ttm, None


def _ttm_metrics(quarterly: list[dict], annual: list[dict]) -> dict:
    out = {"ttm_revenue": None, "rev_growth_ttm": None, "fcf_margin": None,
           "ttm_net_income": None, "ro40": None, "ro40_basis": None}

    # ttm_revenue (the DISTORTED base) and ttm_net_income (P/E) keep their own rule: four consecutive quarters, a
    # derived Q4 included (#832), else the year (avo, D2 B 2026-10-08). Only the Rule of 40 and its growth move to the TTM point.
    rev4 = _quarter_run(quarterly, "revenue", 4)
    ttm_rev = sum(rev4[0]) if rev4 else None
    if ttm_rev:
        out["ttm_revenue"] = ttm_rev
        out["ttm_net_income"] = _ttm_sum(quarterly, "net_income", rev4[1][-1])

    i = fiscal_year.anchor(annual)
    a = annual[i] if i is not None else {}
    point, growth, why = _ro40_point(quarterly, annual)
    out["ro40_ttm_why"] = why             # why the Rule of 40 reads the fiscal year (#2171's card line), or None
    if point:
        t = point["ttm"]
        out["rev_growth_ttm"] = growth
        if "ebit" in t:                 # #3365: the EBITDA that stands in reads the trailing year too, as growth does
            out["ro40_basis"] = "TTM EBITDA"
            out["fcf_margin"] = (t["ebit"] + t.get("depreciation", 0.0)) / t["revenue"]
        else:
            out["ro40_basis"] = "TTM"
            out["fcf_margin"] = (t["operating_cash_flow"] - t["capex"]) / t["revenue"]
    elif annual:
        # One basis for the whole Rule of 40: the newest year with revenue and the year exactly before it (#148).
        out["ro40_basis"] = "FY"
        j = fiscal_year.prior(annual, i)
        r0 = _to_float(a.get("revenue"))
        r1 = _to_float(annual[j].get("revenue")) if j is not None else None
        # Fundamentals review 17 Nov (Grok): the year gets the TTM point's guards (``_negative_fields``,
        # ``nonpositive_revenue``, ``nonpositive_prior_ttm``): a negative revenue or capex is an artefact, not a figure.
        if r0 is not None and r0 > 0 and r1 is not None and r1 > 0:
            out["rev_growth_ttm"] = (r0 - r1) / r1
        o0, c0 = _to_float(a.get("operating_cash_flow")), _to_float(a.get("capex"))
        if r0 is not None and r0 > 0 and o0 is not None and c0 is not None:
            if c0 >= 0:                                 # a negative capex leaves the margin, and the rule, unknown
                out["fcf_margin"] = (o0 - c0) / r0
        elif r0 is not None and r0 > 0:
            # #386 F2: the free-cash-flow margin needs operating cash flow and capex; without either the Rule of 40
            # reads the anchor year's EBITDA margin instead (review: a capex backfill alone must not turn a shown
            # EBITDA Rule of 40 into nothing when cash flow is still missing, scripts/tests/test_reextract_dryrun_246.py) ((ebit + depreciation) / revenue, ebit / revenue without depreciation). The
            # basis says so and the Rule-of-40 rule is unknown: the value is shown, never decides (screeners.py).
            ebit, dep = _to_float(a.get("ebit")), _to_float(a.get("depreciation"))
            ebitda = (ebit + dep) if (ebit is not None and dep is not None) else ebit
            if ebitda is not None:
                out["ro40_basis"] = "FY EBITDA"
                out["fcf_margin"] = ebitda / r0

    if out["ttm_revenue"] is None or str(out["ro40_basis"] or "").startswith("FY"):
        # avo D1 (one period per card): on a fiscal-year basis the $10M mark reads that year's revenue, not the
        # newest four quarters (AGPU: year 125k, quarters 10.6M; plan v2, E2).
        out["ttm_revenue"] = _to_float(a.get("revenue"))
    if out["ttm_net_income"] is None:
        out["ttm_net_income"] = _to_float(a.get("net_income"))

    if out["rev_growth_ttm"] is not None and out["fcf_margin"] is not None:
        out["ro40"] = (out["rev_growth_ttm"] + out["fcf_margin"]) * 100.0
    return out


# Quality's inputs (G6, build plan PR 13): the flows a trailing year is built for and the balance-sheet fields read on
# the newest quarter. ``cost_of_revenue`` only stands in for a gross profit the filer did not tag (the extraction's
# ``gross_profit_derived``: revenue minus cost of revenue).
_QUALITY_FLOWS = ("revenue", "gross_profit", "cost_of_revenue", "ebit", "depreciation", "cost_of_revenue_ex_da")
# C16 (avo 12 Dec 2026 22:45 "A", #2171): short-term investments are not required on the quarter. A filer that leaves
# the line out at the quarter keeps its trailing year; the quarter's own figure is taken when it filed one, and a
# missing or UW preliminary one counts as 0 beside the cash (``core.liquidity``), as for any record.
_QUALITY_BALANCE = ("total_debt", "cash", "total_equity")
# C15: the flows whose quarters must add up to the anchor year for a trailing Quality year. Depreciation is left out:
# its annual concept is narrower than the quarterly one for some filers (code review H2, RC-public #2172), so a
# check on it would refuse 53 trailing years and still leave the narrow annual figure on the card.
_QUALITY_WHOLE_YEARS = ("revenue", "gross_profit", "cost_of_revenue", "cost_of_revenue_ex_da", "ebit")


def _quality_of(a: dict, debt_free: bool = False, note: float | None = None) -> dict:
    """ROIC, gross margin and net debt / EBITDA of one record (a fiscal year, or a trailing year).

    ``debt_free`` is the caller's answer to #737 (``module_fundamentals.debt``): this record tags no debt line at
    all and reports no positive interest expense, so the total debt the facts leave NULL is read as 0 here. The
    reading is kept apart from a filed figure in ``debt_basis`` (``filed`` / ``inferred_none`` / None). The rules
    that rest on it carry a note on their label, which the Q modal shows, and the basis itself rides in the board
    payload, so an inferred zero is never presented as the filer's own.

    ``note`` is the total the filing's debt note states for this record (``debt.note_debt``), used when the facts
    give none: basis ``note``, ahead of the inference (filed > note > inferred).
    """
    out = {"gross_margin": None, "roic": None, "net_debt_ebitda": None, "net_cash": None,
           "net_income": None, "total_equity": None, "debt_basis": None, "gross_margin_before_da": False,
           "ebit_derived": bool(a.get("ebit_derived"))}
    ebit = _to_float(a.get("ebit"))
    dep = _to_float(a.get("depreciation"))
    debt = _to_float(a.get("total_debt"))
    if debt is not None:
        out["debt_basis"] = _debt.FILED
    elif note is not None:
        debt, out["debt_basis"] = note, _debt.NOTE
    elif debt_free:
        debt, out["debt_basis"] = 0.0, _debt.INFERRED_NONE
    cash = _to_float(a.get("cash"))
    eq = _to_float(a.get("total_equity"))

    out["net_income"] = _to_float(a.get("net_income"))
    out["total_equity"] = eq

    # Review N4: the C18 comparability rule every board uses (revenue <= 0 or gross profit > revenue is unknown).
    out["gross_margin"] = fiscal_year.gross_margin(a)[0]
    rev, ex_da = _to_float(a.get("revenue")), _to_float(a.get("cost_of_revenue_ex_da"))
    if a.get("gross_profit") is None and a.get("cost_of_revenue") is None and rev is not None and ex_da is not None:
        # Unknown-rules C1 (avo, 11 Dec 2026): only a cost tagged before D&A; the margin reads a little high, and the
        # card says so (``screeners.BEFORE_DA_NOTE``). The same C18 rule as a full-cost margin.
        out["gross_margin"] = fiscal_year.gross_margin({"revenue": rev, "gross_profit": rev - ex_da})[0]
        out["gross_margin_before_da"] = out["gross_margin"] is not None

    ebitda = (ebit + dep) if (ebit is not None and dep is not None) else ebit
    liquid, _basis = liquid_assets(a)  # cash + short-term investments of this record (#187)
    if debt is not None and liquid is not None and ebitda is not None:
        # Review N1: more cash than debt is no leverage in a loss year (EBITDA known and <= 0); the ratio itself
        # needs EBITDA > 0. No EBITDA figure at all is a missing input and stays unknown (Opus review S5).
        out["net_cash"] = debt - liquid <= 0
        if ebitda > 0:
            out["net_debt_ebitda"] = (debt - liquid) / ebitda

    if ebit is not None and debt is not None and eq is not None and cash is not None:
        nopat = ebit * (1 - config.TAX_RATE)
        ic = debt + eq - cash
        # #831: a sliver of invested capital makes the ratio meaningless (MANH 17,044%), so it is unknown.
        assets = _to_float(a.get("total_assets"))
        floor = config.ROIC_IC_MIN_SHARE * assets if assets is not None and assets > 0 else 0.0
        out["roic"] = nopat / ic if ic > 0 and ic >= floor else None
    return out


def _quality_ttm(annual: list[dict], quarterly: list[dict], i: int, why: list | None = None) -> dict | None:
    """A trailing-year record for Quality on the anchor year ``annual[i]`` (``core.trailing_year``: the Rule of 40's
    TTM rule per flow, the balance sheet of the quarter it ends on), or None; ``why`` gets the reason for a None."""
    rec = trailing_year.trailing_year(annual, quarterly, i, _QUALITY_FLOWS, _QUALITY_BALANCE,
                                      whole_years=_QUALITY_WHOLE_YEARS, why=why)
    if rec is not None:
        cur = _quarter_at(quarterly or [], rec["period"]) or {}
        # C16: the quarter's own short-term investments, never a UW preliminary one; None counts as 0 beside cash.
        rec["short_term_investments"] = (None if "short_term_investments" in (cur.get("preliminary") or [])
                                         else _to_float(cur.get("short_term_investments")))
        rec["net_income"] = _to_float(annual[i].get("net_income"))
        # #831: total assets of the quarter the record ends on, for the ROIC floor; not required, so no TTM is lost.
        q = next((q for q in quarterly or [] if str(q.get("period"))[:10] == rec["period"]), None)
        rec["total_assets"] = _to_float(q.get("total_assets")) if q else None
    return rec


def _quarter_at(quarterly: list[dict], end: str | None) -> dict | None:
    """The quarterly record whose period ends on ``end`` (the trailing year's balance-sheet quarter), or None."""
    if not end:
        return None
    return next((q for q in quarterly if str(q.get("period"))[:10] == str(end)[:10]), None)


def _quarters_after(quarterly: list[dict], year_end, upto=None) -> list[dict]:
    """Every quarterly record ending after the anchor year end, up to and including ``upto`` (#737's guard).

    **Every** one, not the newest: a filer that tagged a borrowing in Q1 and did not repeat it in Q2 has not said
    it repaid, and after a press release the newest record is the preliminary one UW filled, which tags nothing at
    all and would otherwise hide the 10-Q behind it (Fable review F2, 13 Nov 2026).
    """
    if not year_end:
        return []
    e0 = year_end.isoformat() if hasattr(year_end, "isoformat") else str(year_end)[:10]
    out = [q for q in quarterly if str(q.get("period"))[:10] > e0]
    if upto:
        out = [q for q in out if str(q.get("period"))[:10] <= str(upto)[:10]]
    return out


def _quality_metrics(annual: list[dict], quarterly: list[dict] | None = None, *, infer_debt_free: bool = True,
                     debt_note: dict | None = None, trailing: bool = True, derive_ebit: bool = False) -> dict:
    """Quality's three figures and their basis (G6, build plan PR 13: Quality reads the quarter store).

    ``quality_basis`` ``TTM`` when a 10-Q follows the anchor year and the quarters give every figure the year gives
    (``_quality_ttm``); else ``FY``, the anchor year (#386 F2: never ``annual[-1]``). ``quality_period_end`` is the
    day the figures are read to. One basis for all three, never a mix. Default chosen (plan): TTM whenever the
    quarters give it, change if avo prefers the year."""
    i = fiscal_year.anchor(annual)
    if i is None:
        return {**_quality_of({}), "quality_basis": None, "quality_period_end": None}
    a = annual[i]
    # T9 (#2063, avo D1 of 11 Dec 2026): a US-GAAP filer that tags no operating-income subtotal gets EBIT = pretax
    # income + interest expense, labelled derived. Built before ``trailing_year`` runs so a year with derived EBIT
    # and no EBIT year to date on the quarter refuses the trailing year (the card reads the fiscal year). IFRS stays
    # unknown (``derive_ebit`` False). Never mutates the caller's list or record.
    if derive_ebit and _to_float(a.get("ebit")) is None:
        pretax = _to_float(a.get("pretax_income"))
        interest = _to_float(a.get("interest_expense"))
        # the two lines must be revenue's own span where the record says theirs (Fable T9 review 3)
        same_span = all((a.get(k) or {}).get(f, (a.get(k) or {}).get("revenue")) == (a.get(k) or {}).get("revenue")
                        for k in ("period_starts", "period_ends") for f in ("pretax_income", "interest_expense"))
        if pretax is not None and interest is not None and interest >= 0 and same_span:
            a2 = {**a, "ebit": pretax + interest, "ebit_derived": True}
            for key in ("period_starts", "period_ends"):
                if isinstance(a.get(key), dict):
                    span = dict(a[key])
                    if "revenue" in span:
                        span["ebit"] = span["revenue"]
                    a2[key] = span
            annual = list(annual)
            annual[i] = a2
            a = a2
    end = fiscal_year.period_end(a)
    # ``infer_debt_free`` False: an IFRS filer, whose debt and finance-cost tags the facts do not map yet
    # (``rcdata/build/fundamentals/facts.py`` ``IFRS_AS_GAAP``), so "no tag" says nothing; its debt stays unknown
    # (avo, 16 Nov 2026: BP, UL, RELX, WPP were read debt-free).
    # #737. The year is counted debt-free only when its own balance sheet tags nothing and it paid no interest AND
    # no quarter after it does either: the board shows one leverage figure per name, and a name whose later balance
    # sheets carry notes is not debt-free on them, whatever the older year end said.
    # ``debt_note`` (#737): the filing's note gives the anchor year's total when the facts do not. The year only: the
    # trailing record's balance sheet is a later quarter's, so its debt stays unknown and the basis falls to FY below.
    fy = _quality_of(a, debt_free=infer_debt_free and _debt.debt_free(a)
                     and all(_debt.debt_free(q, quarterly=True)
                             for q in _quarters_after(quarterly or [], end)),
                     note=_debt.note_debt(a, debt_note))
    out = {**fy, "quality_basis": "FY", "quality_period_end": end.isoformat() if end else None}
    # avo D1 (17 Nov 2026): one period per card. ``trailing`` False when the Rule of 40 reads the fiscal year, so
    # Quality reads it too (``_compute_row``).
    ttm_why: list = []
    # T9: a derived EBIT year never mixes with the quarters' filed EBIT year to date: the card reads the year.
    if trailing and a.get("ebit_derived"):
        ttm_why.append("ebit_derived")
    ttm_rec = _quality_ttm(annual, quarterly or [], i, why=ttm_why) if trailing and not ttm_why else None
    out["quality_ttm_why"] = ttm_why[0] if ttm_why else None
    if ttm_rec is not None:
        # The same rule on the trailing year, read on the quarter its balance sheet comes from: the debt tags are a
        # balance sheet's, so they are that quarter's and never the year's. The anchor year has to clear the rule
        # too, and so does every quarter between the two. Measured 13 Nov 2026 on the real store: 7 of the 300
        # inferred names tag debt on the annual record and nothing on the later quarter, EXPD
        # (``ShortTermBankLoansAndNotesPayable`` 30.3 m) and IOVA (``NotesPayableCurrent`` 1.0 m) with a real
        # borrowing. A filer that tagged debt at its year end is not a filer that tagged nothing, and a quarter
        # that simply did not repeat the tag does not say it repaid.
        q = _quarter_at(quarterly or [], ttm_rec["period"])
        ttm = _quality_of(ttm_rec, debt_free=infer_debt_free
                          and _debt.debt_free(q, quarterly=True) and _debt.debt_free(a)
                          and all(_debt.debt_free(x, quarterly=True)
                                  for x in _quarters_after(quarterly or [], end, ttm_rec["period"])))
        # The year's net income stays (P/E reads its own TTM, ``_ttm_metrics``); P/B reads the newest equity.
        # avo D1 (17 Nov 2026): the trailing year stands even where it is worse: a loss with net debt fails the
        # leverage rule on it, never on the older profitable year (review N1). The one exception is a debt total
        # only the 10-K's note gives (#737): the trailing balance sheet cannot carry it, so the card reads the year.
        if not (ttm["debt_basis"] is None and fy["debt_basis"] == _debt.NOTE):
            out = {**ttm, "net_income": fy["net_income"], "quality_basis": "TTM",
                   "quality_period_end": ttm_rec["period"], "quality_ttm_why": None}
        else:
            out["quality_ttm_why"] = "debt_from_10k_note"
    return out


def _q_label(iso: str) -> str:
    try:
        d = _date.fromisoformat(iso[:10])
        if d.day <= 7:      # #2176 L2: a 52/53-week end in a month's first week closes the month before
            d -= timedelta(days=d.day)
        q = (d.month - 1) // 3 + 1
        return f"Q{q}/{d.year}"
    except (ValueError, TypeError):
        return iso


def _period_label(quarterly: list[dict], annual: list[dict]) -> str:
    """The periods the Rule of 40 compares, on the basis ``_ttm_metrics`` used."""
    point, _g, _why = _ro40_point(quarterly, annual)
    if point:
        return f"{_q_label(point['end'])} vs {_q_label(point['prior_end'])}"
    i = fiscal_year.anchor(annual)
    year = fiscal_year.fy(annual[i]) if i is not None else None
    if year is None:
        return "latest"
    j = fiscal_year.prior(annual, i)
    # The prior record's own key: a 52/53-week year before key 2026 can be keyed 2024 (plan v2, E1).
    return f"FY{year} vs FY{fiscal_year.fy(annual[j])}" if j is not None else f"FY{year}"


def data_as_of() -> str | None:
    """The D01 date of the names this board last scored (the chip, ``core/provenance.py``; K7, #383 R3)."""
    from revenuechaser.core import provenance
    return provenance.data_as_of("module_fundamentals")


def fetch_universe_stats(refreshed_by: str | None = None,
                         refresh: bool = False,
                         no_fetch: bool = False):
    return _universe.universe_with_stats(board="fundamentals")


def prefilter(rows: list[dict], eff=None) -> screen_common.Prefiltered:
    """The 7-A prefilter with this board's thresholds (``core.screen_common.prefilter``): the effective settings
    since PR 2 (a saved override, else the config default read at call time)."""
    from . import settings as fund_settings
    e = eff or fund_settings.effective()
    return screen_common.prefilter(rows, e.prefilter_cfg())


# #46, #64 checkbox 6: the names whose money facts are tagged in a currency other than USD. The builder converts an
# IFRS filer's values at the period's rates (#105); a value it holds no rate for yields no series, so this board cannot
# score it. The line says what was
# measured — the currency on the fact — and never "IFRS": a non-USD filer is usually an IFRS filer, but an IFRS filer
# may still tag USD, so the standard is not what this counts. Display only: no score, bucket or selection reads it.
NON_USD_DROP = "non_usd_currency"
NON_USD_LABEL = "Report in a currency other than USD and could not be scored"


class _LayerChunks:
    """The fundamentals layer's records of the names a Fetch kept, read one scan chunk at a time (Opus review S5).

    ``run_screen`` scores ``screen_common.BARS_CHUNK`` names at a time, in the kept order, and finishes a chunk
    before the next, so one ``records_many`` read per chunk serves every name of it and only that chunk is held. A
    name read one by one opens the served file twice (57 ms a name against 11 ms batched, the 29 Oct 2026 sample).
    ``get`` answers None for a name that was not kept, which then reads its own row. A chunk whose batch read fails
    is read name by name, once (``screen_common.load_bars_many``'s rule; delta review D2)."""

    def __init__(self, tickers: list[str]):
        self._tickers = tickers
        self._pos = {t: i for i, t in enumerate(tickers)}
        self._lock = threading.Lock()
        self._start: int | None = None
        self._rows: dict = {}

    def get(self, ticker: str):
        from revenuechaser.core import fundamentals_layer
        ticker = str(ticker).strip().upper()
        i = self._pos.get(ticker)
        if i is None:
            return None
        size = screen_common.BARS_CHUNK
        start = i // size * size
        with self._lock:
            if self._start != start:
                self._rows, self._start = {}, None
                chunk = self._tickers[start:start + size]
                try:
                    self._rows = fundamentals_layer.records_many(chunk)
                except Exception as exc:  # noqa: BLE001 - each name then reads its own row (delta review D2)
                    logger.warning("fundamentals: the layer records of %d names could not be read in one go (%s); "
                                   "reading per name", len(chunk), exc)
                    self._rows = None
                self._start = start
            rows = self._rows
        if rows is None:
            return fundamentals_layer.records(ticker)
        return rows.get(ticker) or ([], [], fundamentals_layer._unavailable())


def _old_period(end) -> bool:
    days = _days(str(end)[:10], _today().isoformat()) if end else None
    return days is not None and days > fiscal_year.STALE_DAYS


def _compute_row(row: dict, spy_df, no_fetch: bool = False, spine: dict | None = None,
                 drops: list | None = None, non_usd: set[str] | None = None,
                 non_usd_seen: list | None = None, layer: _LayerChunks | None = None,
                 excluded_sectors=None) -> dict | None:
    """One ticker's row, or None. ``drops`` (a list) collects the reason for each None (#205). ``layer`` (a Fetch on
    the fundamentals layer) serves the statements of the run's kept names in chunks (``_LayerChunks``).

    ``non_usd`` (the scan's, one per run) collects the currencies of the names that end on the currency check below
    (#46): they are dropped for that reason, so the count in ``dropped`` and this set are the same names.
    ``non_usd_seen`` collects the names whose stored row carries the measure at all, so a count of 0 can say
    whether it measured nothing or nothing was measured (#102 review). It stays empty on a Refresh, which scores
    nothing.
    """
    def _drop(reason: str):
        if drops is not None:
            drops.append(reason)
        return None

    ticker = row["ticker"]
    # D01 first (store only, C12): a name with no usable bars costs no EDGAR read.
    df, adjusted = screen_common.load_bars(ticker)
    if df.empty:
        return _drop("no_bars")
    reason = ohlc_drop_reason(df)
    # avo E1 (17 Nov 2026): under 252 bars the name is still scored, with every Momentum input unknown (a young
    # listing is judged on its filings; its year high, 6-month RS and 200-day line are not a year's).
    short = reason == "short_bars"
    if reason and not short:
        return _drop(reason)
    # avo A (21 Dec 2026, #2431 BD-P10-D9): Momentum reads the newest bars by position, so a long gap inside them
    # makes its "year" span more than a year. When the first of the newest 253 bars is more than BAR_SPAN_MAX_DAYS
    # before the newest, the name drops as a data gap instead of being judged on it.
    year = swing_config.YEAR_SESSIONS
    if len(df) > year and (df.index[-1] - df.index[-(year + 1)]).days > config.BAR_SPAN_MAX_DAYS:
        return _drop("bar_gap")

    # #386 F1: the spine sector, read before EDGAR so an excluded name costs no EDGAR read (card 4 (b), Common C17).
    gics = _universe.gics_of(ticker, _universe.spine_gics([ticker]) if spine is None else spine)
    if gics.sector in (config.EXCLUDED_SECTORS if excluded_sectors is None else excluded_sectors):
        return _drop("sector_excluded")

    try:
        found = layer.get(ticker) if layer is not None else None
        annual, quarterly, emeta = found if found is not None else sec_edgar.get_fundamentals(ticker,
                                                                                              no_fetch=no_fetch)
    except Exception as exc:  # pragma: no cover - network
        logger.debug("fundamental edgar %s: %s", ticker, exc)
        if not no_fetch:
            _EDGAR_HEALTH.call(error=str(exc) or type(exc).__name__, endpoint=f"{ticker}.companyfacts")
        return _drop("edgar_fetch_failed")     # the call failed: a data gap, not "EDGAR has nothing" (#386 F1)
    if not no_fetch and (emeta or {}).get("downloaded"):
        _EDGAR_HEALTH.call(endpoint=f"{ticker}.companyfacts")     # review N5: a download that worked is a call too
    # #46: whether this row was extracted since the currency measure landed at all. An absent key is "not
    # measured"; the layer measures it on every facts read (``fundamentals_layer._meta``).
    if non_usd_seen is not None and "non_usd_units" in (emeta or {}):
        non_usd_seen.append(ticker)
    if not annual:
        # sec_edgar swallows a failed download and answers empty; its meta says so (#386 review).
        if (emeta or {}).get("fetch_failed"):
            if not no_fetch:
                _EDGAR_HEALTH.call(error="fetch failed", endpoint=f"{ticker}.companyfacts")
            return _drop("edgar_fetch_failed")
        # #46: the filer tagged its money facts in another currency, so the extraction read nothing. It is not a
        # filer without data, so it gets its own reason — and a row stored before that measure carries no key, which
        # means "not measured" (never "USD") and stays ``no_edgar_annual``.
        units = list((emeta or {}).get("non_usd_units") or [])
        if units:
            if non_usd is not None:
                non_usd.update(units)
            return _drop(NON_USD_DROP)
        return _drop("no_edgar_annual")
    # A filer whose newest annual report ended longer ago than fiscal_year.STALE_DAYS is stale. Staleness reads the
    # NEWEST record, never the revenue anchor (an anchor can be old only because a newer year has no revenue figure;
    # core/fiscal_year.py:15-17, the #380 measurement: 341 of 384 anchor-"stale" names were fresh filers, #386 F1).
    if fiscal_year.latest_is_stale(annual, _today()):
        filed = _annual_filed_since((emeta or {}).get("cik"), (emeta or {}).get("newest_filed"))
        return _drop(FILED_NOT_IN_DATA_DROP if filed else "stale_annual")

    ind = compute_indicators(df, spy_df, returns_df=adjusted)
    price = ind.get("price")
    if price is None:
        return _drop("no_price")

    ttm = _ttm_metrics(quarterly, annual)
    # #386 F1: an absurd Rule of 40 is a data problem, not a pick. Review N2 (default chosen, avo may prefer the
    # old drop): the name is no longer dropped, so Quality and Momentum still read it; the screener makes that Rule
    # of 40 unknown and the card DISTORTED (screeners.evaluate_rule_of_40, is_distorted).
    trailing = str(ttm["ro40_basis"] or "").startswith("TTM")
    qual = _quality_metrics(annual, quarterly, infer_debt_free=(emeta or {}).get("us_gaap") is not False,
                            debt_note=(emeta or {}).get("debt_note"), trailing=trailing,
                            derive_ebit=(emeta or {}).get("us_gaap") is not False)
    if trailing and qual["quality_basis"] != "TTM":
        # avo D1: Quality could not read the trailing year, so the Rule of 40 reads the fiscal year with it.
        ttm = {**ttm, **{k: v for k, v in _ttm_metrics([], annual).items()
                         if k in ("rev_growth_ttm", "fcf_margin", "ro40", "ro40_basis", "ttm_revenue")}}
    # #645 (avo 10 Nov, option A): the cap and the name are the universe (spine) row's, never Yahoo's ``.info``.
    market_cap = _to_float(row.get("market_cap"))

    # Plan 2026-11-16 decision B (avo, 17 Nov): an ADR's cap is the issuer's, which ignores the depositary ratio
    # (BP: $718B, P/E 13,050), so its P/E and P/B are unknown until the WRDS ADR ratio arrives; the card marks it.
    adr = row.get("security_type") == "adr"
    pe = None if adr else (market_cap / ttm["ttm_net_income"]) if (market_cap and ttm["ttm_net_income"] and ttm["ttm_net_income"] > 0) else None
    pb = None if adr else (market_cap / qual["total_equity"]) if (market_cap and qual["total_equity"] and qual["total_equity"] > 0) else None

    rs_6m = None
    if spy_df is not None and not spy_df.empty and not short:
        # A return: the dividend-adjusted closes (D3), against SPY's adjusted ones on the same sessions (#2485).
        # A series under 127 shared bars has no 126-bar return: no value, never a TypeError (#147 U5).
        rs_6m = _rs_vs_spy(adjusted["Close"], spy_df["Close"], 126)

    metrics = {
        "rev_growth_ttm": ttm["rev_growth_ttm"],
        "fcf_margin": ttm["fcf_margin"],
        "ro40": ttm["ro40"],
        "ro40_basis": ttm["ro40_basis"],
        "ttm_revenue": ttm["ttm_revenue"],
        "gross_margin": qual["gross_margin"],
        "gross_margin_before_da": qual.get("gross_margin_before_da", False),
        "ebit_derived": qual.get("ebit_derived", False),
        "roic": qual["roic"],
        "net_debt_ebitda": qual["net_debt_ebitda"],
        "net_cash": qual.get("net_cash"),
        # #737: "filed" (the facts gave a total), "note" (the filing's debt note, read by the SEC service),
        # "inferred_none" (no debt tag and no interest: read as 0) or None.
        "debt_basis": qual.get("debt_basis"),
        # avo C1 (17 Nov 2026): the card's one period ended longer ago than fiscal_year.STALE_DAYS: its rules are
        # unknown (screeners.data_mark).
        "old_period": _old_period(qual.get("quality_period_end")),
        "pe": pe,
        "pb": pb,
        "dist_52w_pct": None if short else ind.get("within_52w_high_pct"),
        "rs_6m": rs_6m,
        "above_200d": (price > ind["sma200"]) if (not short and price is not None and ind.get("sma200") is not None)
        else None,
    }

    # R5 (#88), #266: the sector and industry are the spine's (UW's two levels). ``gics`` is read above, before EDGAR (#386 F1: the sector gate). The theme labels
    # are the pinned NMF medium run (C21, #383).
    name = row.get("name") or ""
    themes = assign_themes(ticker)

    # #386 F1: the anchor year's period end, the date the Quality/Quality-growth figures are read from.
    ai = fiscal_year.anchor(annual)
    anchor_end = fiscal_year.period_end(annual[ai]) if ai is not None else None
    latest_q = _latest_quarter_end(quarterly)
    newer_quarter = bool(latest_q and anchor_end and latest_q > anchor_end.isoformat())

    return {
        "ticker": ticker, "name": name, "price": price, "market_cap": market_cap, "adr": adr,
        # D2 (avo, 10 Dec 2026): the price's 1-day and 1-week change, already computed by the indicators.
        "d1": ind.get("change_pct"), "w1": ind.get("change_1w"),
        "sector": gics.sector, "industry": gics.industry,
        "themes": themes,
        "earnings_date": _to_float((row.get("quote") or {}).get("earningsTimestampStart")),
        # Re-review F4 (18 Nov 2026): on a fiscal-year basis (D1's fallback included) the label names the years.
        "period": _period_label([] if str(ttm["ro40_basis"] or "").startswith("FY") else quarterly, annual),
        "anchor_period_end": anchor_end.isoformat() if anchor_end else None,
        # avo 11 Dec 2026: the newest quarter filed, so a card left on an older period says so (display only).
        "latest_quarter_end": latest_q,
        # #2171 (C16 review M4): why a card reads the fiscal year while a newer quarter is filed: the Rule of 40 point's
        # reason, else Quality's (avo D1 sends both to the year). Only then; display only.
        "fy_reason": _fy_reason(ttm, qual) if newer_quarter else None,
        # G6 (build plan PR 13): Quality's basis and the day it reads to (TTM on the quarters, else the anchor year).
        "quality_basis": qual.get("quality_basis"), "quality_period_end": qual.get("quality_period_end"),
        "metrics": metrics,
        "ohlc_stale": bool(df.attrs.get("stale")),
        "edgar_extract_version": (emeta or {}).get("extract_version"),     # the result history checks it (#278)
        "us_gaap": (emeta or {}).get("us_gaap"),        # False: read from ifrs-full (avo K1, 18 Nov 2026)
        # Review F3 (G6): where the statements came from, the day the newest one was filed and the day the facts
        # were last read. On the layer the facts are read again on each filing day, so the stale gate above measures
        # the filer; the old store has neither date (its row was never read again).
        "statements": {"source": "layer" if (emeta or {}).get("layer") else "store",
                       "filed": (emeta or {}).get("newest_filed"), "read": (emeta or {}).get("facts_as_of")},
        # #67: the turnaround mode's FY0-vs-FY-1 signals (None outside the mode); ``build_payload`` lists them.
        "turnaround": turnaround.signals(annual, market_cap),
    }


def _latest_quarter_end(quarterly) -> str | None:
    """The newest quarter a filer reported (avo 11 Dec 2026, display only). A record UW filled ahead of the 10-Q,
    every figure of it preliminary, is no SEC quarter (#2176 L11): a real 10-Q with one UW-filled field still counts."""
    ends = []
    for q in quarterly or []:
        figures = {k for k, v in q.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        if q.get("period") and not (figures and figures <= set(q.get("preliminary") or [])):
            ends.append(str(q.get("period"))[:10])
    return max(ends, default=None)


# A fiscal-year card with no trailing year to refuse: nothing to explain.
_NO_REASON = frozenset({"latest_is_fy", "no_annual", "no_year", "no_revenue"})


def _fy_reason(ttm: dict, qual: dict) -> str | None:
    """Why a card reads the fiscal year (#2171): the Rule of 40 point's reason, else Quality's (avo D1 sends both to
    the year); None on a trailing-year card and where there was no trailing year to refuse."""
    if not str(ttm.get("ro40_basis") or "").startswith("FY"):
        return None
    reason = next((w for w in (ttm.get("ro40_ttm_why"), qual.get("quality_ttm_why")) if w and w not in _NO_REASON),
                  None)
    return reason


def card_order(c: dict) -> tuple:
    """The board's order: rules passed desc, DISTORTED last at an equal count, then Rule of 40 desc, then ticker. An
    EBITDA Rule of 40 is the one the rule calls unknown (``screeners.evaluate_rule_of_40``), so it sorts as None
    does, last (#2175 M6); the card still shows the number."""
    ro40 = None if "EBITDA" in str(c.get("ro40_basis") or "") else c.get("ro40")
    return -c["passed_count"], c["distorted"], -ro40 if ro40 is not None else float("inf"), c["ticker"]


# #2174 (K2, avo 14 Dec 2026): a stale name whose filing list holds a newer annual report than its newest stored fact
# is not a filer that stopped: the report is filed and its figures are not in the SEC data (no `ifrs-full` fact of
# any 20-F after 3 Apr 2026). Its own drop, a data gap, not the by-design stale rule.
FILED_NOT_IN_DATA_DROP = "annual_not_in_sec_data"
ANNUAL_FORMS = ("10-K", "20-F", "40-F")


def _annual_filed_since(cik, newest_filed) -> bool:
    """Whether ``cik``'s filing list holds an original annual report filed after ``newest_filed`` (the newest stored
    fact's filing day) and inside the stale window: one filed longer ago could not lift the stale rule even with its
    figures, so that name stays stale (Fable review of PR 2231). False when it cannot tell: no CIK, no day, or no
    filing list in the store."""
    if not cik or not newest_filed:
        return False
    from revenuechaser.rcdata import read as rc_read
    since = max(_date.fromisoformat(str(newest_filed)[:10]) + timedelta(days=1),
                _today() - timedelta(days=fiscal_year.STALE_DAYS))
    try:
        return any(rc_read.filing_items([cik], form, since) for form in ANNUAL_FORMS)
    except Exception as exc:  # noqa: BLE001 - a store without the filing list keeps the plain stale label
        logger.debug("fundamental filing list %s: %s", cik, exc)
        return False


# The F1 data-health drops (#386): ``run_screen`` counts every unscored name as ``data_short`` ("data<252d"), so the
# summary takes these out and names them (#386 review).
HEALTH_DROPS = ("sector_excluded", "edgar_fetch_failed", "stale_annual", FILED_NOT_IN_DATA_DROP, "ro40_barrier")


def _health_drops(run_stats: dict) -> dict:
    dropped = run_stats.get("dropped") or {}
    return {k: int(dropped.get(k) or 0) for k in HEALTH_DROPS}


def _non_usd_count(run_stats: dict) -> int:
    """The names whose scan ended on the #46 currency check (0 when none, and for a payload stored before it)."""
    return int((run_stats.get("dropped") or {}).get(NON_USD_DROP) or 0)


def _data_short(run_stats: dict):
    short = run_stats.get("data_short")
    if short is None:
        return None
    # A non-USD filer is unscored for its currency, not for a short price history, and the summary now names it on
    # its own line, so it leaves "data<252d" for the same reason the HEALTH_DROPS and ``no_edgar`` do (the latter one
    # layer earlier, in ``core.screen_common``): a name reported under its own reason must not be reported twice.
    return max(0, short - sum(_health_drops(run_stats).values()) - _non_usd_count(run_stats))


FUNDAMENTAL_GATES = frozenset({"rule_of_40", "quality"})


def build_payload(results: list[dict], top_n: int | None = None, run_stats: dict = None,
                  t: dict | None = None) -> dict:
    """The board payload. Every candidate is kept (card 6/7, #383 R3 C12); ``top_n`` cuts only when given. ``t``: the
    seven thresholds the run scores with (live-funnel PR 4: saved settings, else config; None = config's)."""
    t = t or screeners.defaults()
    run_stats = {} if run_stats is None else run_stats      # an empty dict the caller passed is the one it reads
    results = results or []

    passing = {"rule_of_40": 0, "quality": 0, "momentum": 0}
    distorted_count = 0
    momentum_only: list[str] = []
    unjudged: list[str] = []
    ifrs_unjudged = 0
    candidates = []
    for r in results:
        m = r["metrics"]
        gates = {
            "rule_of_40": evaluate_rule_of_40(m, t),
            "quality": evaluate_quality(m, t),
            "momentum": evaluate_momentum(m, t),
        }
        # #386 F2: a candidate passes at least one rule; each carries the rules it passed (fixed order) rather than
        # an opaque 3x/2x/1x multiplier.
        rules_passed = [k for k in passing if gates[k]["passed"]]
        # avo K1 (18 Nov 2026): an IFRS filer whose Quality is left unknown (its debt is not read yet) is counted.
        if r.get("us_gaap") is False and not gates["quality"]["passed"] and \
                not any(x["passed"] is False for x in gates["quality"]["rules"]):
            ifrs_unjudged += 1
        if not rules_passed:
            # avo O1 (18 Nov 2026): a name whose Rule of 40 or Quality is unknown (no rule failed) was not judged,
            # which is not the same as failing.
            if any(not any(x["passed"] is False for x in gates[k]["rules"]) for k in FUNDAMENTAL_GATES):
                unjudged.append(r["ticker"])
            continue
        # avo B1 (17 Nov 2026): a card needs the Rule of 40 or Quality; Momentum confirms, it never admits alone
        # (Swing owns pure trend; 678 of 1,245 cards on 16 Nov were momentum-only).
        if not FUNDAMENTAL_GATES & set(rules_passed):
            momentum_only.append(r["ticker"])
            continue
        passed_count = len(rules_passed)
        for k in rules_passed:
            passing[k] += 1
        distorted = is_distorted(m)
        if distorted:
            distorted_count += 1
        candidates.append({
            "ticker": r["ticker"], "name": r["name"], "price": r["price"],
            "d1": r.get("d1"), "w1": r.get("w1"),
            "market_cap": r["market_cap"], "adr": bool(r.get("adr")), "sector": r["sector"], "industry": r["industry"],
            "themes": r["themes"], "earnings_date": r["earnings_date"], "period": r["period"],
            "rules_passed": rules_passed,
            "passed_count": passed_count,
            "bucket": "+".join(rules_passed),
            "quality_score": gates["quality"]["score"],
            "momentum_score": gates["momentum"]["score"],
            "ro40": m.get("ro40"), "ro40_basis": m.get("ro40_basis"),
            "rev_growth_ttm": m.get("rev_growth_ttm"), "fcf_margin": m.get("fcf_margin"),
            "anchor_period_end": r.get("anchor_period_end"), "latest_quarter_end": r.get("latest_quarter_end"),
            "quality_basis": r.get("quality_basis"), "quality_period_end": r.get("quality_period_end"),
            "statements": r.get("statements"),
            # avo F1 (17 Nov 2026): the card shows ROIC; P/E and P/B left the card (they stay in the metrics).
            "roic": m.get("roic"), "old_period": bool(m.get("old_period")),
            # #737 (Fable review F3): the payload carries ``roic``, which an inferred zero can make known, so it
            # carries the basis of that zero beside it.
            "debt_basis": m.get("debt_basis"),
            "distorted": distorted,
            # #2171: present only when the card reads the fiscal year for a reason (the payload keeps its shape)
            **({"fy_reason": r["fy_reason"]} if r.get("fy_reason") else {}),
            "gates": gates,
        })

    # #386 F2: rules passed desc, then DISTORTED last at an equal count, then Rule of 40 desc (None last), then ticker.
    candidates.sort(key=card_order)
    run_stats["passed_screens"] = len(candidates)       # before any top_n cut (the C16 funnel)
    # Live-funnel plan PR 1: every scanned name's rule inputs and the scan's own verdict, before any top_n cut.
    exits = {**{t: "j" for t in unjudged}, **{t: "m" for t in momentum_only}, **{c["ticker"]: "k" for c in candidates}}
    # By ticker: ``results`` comes in the worker pool's completion order, which differs run to run.
    fund_matrix = matrix.build([(r["ticker"], r["metrics"], exits.get(r["ticker"], "n"))
                                for r in sorted(results, key=lambda r: r["ticker"])])
    # Re-review F9 (18 Nov 2026): momentum-only names are their own funnel step, not "passed none of the three".
    run_stats["screen_drops"] = [("momentum_only", "Passed Momentum only (a card needs the Rule of 40 or Quality)",
                                  momentum_only),
                                 ("not_judged", "Passed no screen; the Rule of 40 or Quality could not be judged "
                                  "(an input missing or marked)", unjudged)]
    if top_n:
        candidates = candidates[:top_n]
    annotate_cards(candidates)
    # #386 F5: the corporate-event flag, display only — no rule, bucket, count or sort key reads it. Only a card
    # with an event gets ``corporate_event``: a ticker the store cannot answer for stays unknown, never "no event".
    # The blind spots are counted, in ``data_quality``: ``no_submissions`` is a candidate whose CIK has no filing
    # row, ``no_cik`` one the store cannot map to a CIK at all — counted apart, because a card that says nothing
    # because it has no CIK is not the same blind spot as one whose filer has never filed.
    event_stats: dict = {}
    found = events.corporate_events([c["ticker"] for c in candidates], stats=event_stats)
    run_stats["no_submissions"] = int(event_stats.get("no_submissions") or 0)
    run_stats["no_cik"] = int(event_stats.get("no_cik") or 0)
    run_stats["stale_submissions"] = int(event_stats.get("stale_submissions") or 0)    # review F2
    for c in candidates:
        ev = found.get(c["ticker"])
        if ev:
            c["corporate_event"] = ev
    # Audit Analytics badges (avo, 2 Dec 2026): display only, like the corporate-event flag.
    audit = events.audit_badges([c["ticker"] for c in candidates])
    for c in candidates:
        if audit.get(c["ticker"]):
            c["audit"] = audit[c["ticker"]]
    # #1351: revenue by country, ours beside Compustat's (avo's mock of 26 Nov 2026). Display only, like the badges.
    geo = countries.country_revenue([c["ticker"] for c in candidates])
    for c in candidates:
        if geo.get(c["ticker"]):
            c["countries"] = geo[c["ticker"]]

    regime = run_stats.get("regime")
    return {
        "generated_at": _now(),
        "data_as_of": run_stats.get("data_as_of"),
        "regime": regime,
        "universe_total": run_stats.get("raw_universe", len(results)),
        "universe_generated_at": run_stats.get("universe_generated_at"),
        "universe_refreshed_by": run_stats.get("universe_refreshed_by"),
        "universe_partial": bool(run_stats.get("universe_partial")),
        "passing": passing,
        "selection_version": config.SELECTION_VERSION,
        "distorted_count": distorted_count,
        "no_data": False,
        "data_quality": {"stale_ohlc": run_stats.get("stale_ohlc", 0),
                         "no_submissions": run_stats.get("no_submissions", 0),
                         "no_cik": run_stats.get("no_cik", 0),
                         "stale_submissions": run_stats.get("stale_submissions", 0),
                         "dropped": run_stats.get("dropped") or {}},
        "summary": {
            "stale_ohlc": run_stats.get("stale_ohlc", 0),
            "spy_missing": bool(run_stats.get("spy_missing")),
            "spy_behind": run_stats.get("spy_behind"),
            "regime": regime,
            "spy_price": run_stats.get("spy_price"),
            "spy_sma200": run_stats.get("spy_sma200"),
            "spy_3m_return": run_stats.get("spy_3m_return"),
            "filtered_universe": run_stats.get("filtered_universe"),
            "out_of_universe": run_stats.get("out_of_universe"),
            "hygiene": run_stats.get("hygiene"),
            "excluded_types": run_stats.get("excluded_types", 0),
            "no_spine_gics": run_stats.get("no_spine_gics", 0),
            "data_short": _data_short(run_stats),
            "no_edgar": run_stats.get("no_edgar"),
            "health_drops": _health_drops(run_stats),
            "passing": passing,
            "distorted_count": distorted_count,
            "momentum_only": len(momentum_only),
            "ifrs_quality_unjudged": ifrs_unjudged,
            "top_n": len(candidates),
        },
        "candidates": candidates,
        "thresholds": matrix.thresholds(t),
        "fund_matrix": fund_matrix,
        # #1351: present only when some card has a country block (a store without segments adds no key).
        **({"country_summary": countries.board_summary(geo)} if geo else {}),
        # #67: the turnaround mode (``turnaround``: selected, frozen as its own ledger source; the pool; counts).
        **turnaround.build(results),
        # #61: every scanned name ranked on three parts; the page gets the first ``LT_SHOWN``.
        **long_term.build(results, *((long_term.read_leaps(), long_term.read_mergers(results, run_stats.get("data_as_of")),
                                       long_term.read_tied(results, run_stats.get("data_as_of"))) if results else ())),
    }


def _note_non_usd(payload: dict, units: set[str], measured: list | None = None) -> None:
    """The board's own framing of the #46 count: the currencies seen, and the funnel row in the board's words.

    The post-process exists for the LABEL, not the count: ``core.screen_common.funnel_steps`` labels an unlisted
    reason with ``DROP_LABELS.get(key, key).capitalize()``, which would render this one as "...other than usd",
    so a one-line ``DROP_LABELS`` entry cannot carry it. The count and the listed names
    stay exactly as the funnel built them, so the steps still add up (``core.funnel.validate``). The row is rebuilt
    through ``core.funnel.step``: still a ``drop``, because these names left the scan, and not ``by_design`` — a
    filer's reporting currency is a data gap that needs a look, not a rule of the board.
    """
    if units:
        payload.setdefault("data_quality", {})["non_usd_units"] = sorted(units)
    if measured:
        # Only a run that measured something writes the key, exactly as ``non_usd_units`` above: a Fetch that
        # measured nothing leaves it absent (the board reads an absent key as 0 and says so in words), and a
        # Refresh - which returns the stored payload and collects nothing - leaves the Fetch's number alone
        # instead of overwriting it with 0 and claiming an unmeasured store (#102 review, K4 Fetch/Refresh).
        payload.setdefault("data_quality", {})["non_usd_measured"] = len(measured)
    steps = payload.get("funnel_steps") or []
    for i, step in enumerate(steps):
        if step.get("key") == NON_USD_DROP:
            steps[i] = funnel.step(NON_USD_DROP, NON_USD_LABEL, step["count"], "drop", by_design=False,
                                   tickers=step.get("tickers"))


def run_scan(uw=None, top_n: int = None, refresh_universe: bool = False,
             no_fetch: bool = False, rows_sink: dict | None = None) -> dict:
    """End-to-end scan; returns the JSON payload. The shared body is ``core.screen_common.run_screen``.

    ``rows_sink`` (a dict) receives the rows a Fetch persisted (``scores.persist``), for the result history; a
    Refresh persists nothing and leaves it empty. ``no_fetch=True`` (a Refresh) scores nothing: it returns the payload
    the last Fetch recorded (K4, ``screen_common.stored_payload``)."""
    from revenuechaser.rcdata import serving

    from . import scores
    from . import settings as fund_settings
    eff = fund_settings.effective()     # the run's type filter, thresholds and sector cut; ``prefilter`` reads the floors
    non_usd: set[str] = set()      # #46: the currencies of the names that drop on the currency check
    non_usd_seen: list[str] = []   # #46: the names whose stored row carries the measure at all
    if not no_fetch:
        _EDGAR_HEALTH.reset()

    # Opus review S5: a Fetch on the layer reads the kept names per chunk; the newest prefilter's names serve.
    chunks: list[_LayerChunks] = []

    def prefilter_and_chunk(rows: list[dict]) -> screen_common.Prefiltered:
        from revenuechaser.core import fundamentals_layer
        pf = prefilter(rows, eff)
        # Batched only when the file is there: without it every name reads as unavailable anyway.
        if not no_fetch and fundamentals_layer.reads_layer():
            chunks.append(_LayerChunks([str(r.get("ticker") or "").strip().upper() for r in pf.kept]))
        return pf

    def compute_row(row, spy_df, no_fetch: bool = False, spine: dict | None = None, drops: list | None = None):
        return _compute_row(row, spy_df, no_fetch=no_fetch, spine=spine, drops=drops, non_usd=non_usd,
                            non_usd_seen=non_usd_seen, layer=chunks[-1] if chunks else None,
                            excluded_sectors=eff.excluded_sectors)

    def build(results, top_n=None, run_stats=None):
        p = build_payload(results, top_n=top_n, run_stats=run_stats, t=eff.thresholds)
        if isinstance(p.get("summary"), dict):     # the sector drop's line names the run's own cut
            p["summary"]["excluded_sectors"] = list(eff.excluded_sectors)
        return p

    def live_build() -> str | None:
        return (serving.live_stamp("fundamentals") or {}).get("build_id")

    read = {"facts_build": None if no_fetch else live_build()}      # #2372: the build this scan's figures came from

    def persist(results):
        now = live_build()
        if now != read["facts_build"]:                 # a new build went live while the scan ran: name both
            read["facts_build"] = f"{read['facts_build']} > {now}"
        return scores.persist(results, sink=rows_sink, t=eff.thresholds, **read)

    payload = screen_common.run_screen(
        # The sector line of the drop panel names the run's cut, not config's.
        board="fundamental", refreshed_by="Fundamentals",
        cfg=SimpleNamespace(**{**{k: getattr(config, k) for k in dir(config) if k.isupper()},
                               "EXCLUDED_SECTORS": list(eff.excluded_sectors)}),
        load_universe=fetch_universe_stats, prefilter=prefilter_and_chunk,
        load_spy=screen_common.load_spy_newest,          # avo L1 (18 Nov 2026)
        compute_row=compute_row, build_payload=build, persist=persist,
        top_n=top_n, refresh_universe=refresh_universe, no_fetch=no_fetch,
        history_board="module_fundamentals", saved=config.FUNDAMENTALS_JSON,
        operating_only=eff.operating_only)
    _note_non_usd(payload, non_usd, non_usd_seen)
    # The banner reads this key (#80). A Refresh serves the stored payload, which already carries it.
    if not no_fetch:
        if eff.settings_unreadable:
            # #2176 L12: only a Fetch says the saved settings could not be read; other payloads keep their shape.
            payload.setdefault("data_quality", {})["settings_unreadable"] = True
        payload["provider_health"] = _EDGAR_HEALTH.health()
        # Review F3 (G6): the store this Fetch read its statements from (the page says so; a Refresh keeps it).
        from revenuechaser.core import fundamentals_layer
        payload["statements_source"] = fundamentals_layer.source_state()["effective"]
        payload["facts_build"] = read["facts_build"]
        # The saved values this run scored with, which the freeze hashes (Grok correction 2).
        payload["setting_overrides"] = dict(eff.override_values)
    return payload


def save_payload(payload: dict) -> str:
    write_artifact(config.FUNDAMENTALS_JSON, json.dumps(payload, ensure_ascii=False))
    return str(config.FUNDAMENTALS_JSON)
