"""Turnaround mode of the Fundamentals board (#67): names whose newest fiscal year turned against the one before.

Design: claude-coordinator ``repos/revenuechaser/board_fundamentals/plans/archived/2026-12-06_2327_67-turnaround-mode-design.md``;
the rules are the measurement's (``store_fundamentals/logs/2026-12-06_2226_issue67-turnaround/m67.py``), unchanged.

``signals(annual, market_cap)`` is pure and runs on every scored row (``pipeline._compute_row``). ``build(results)``
adds the two flags that need the filing list (an 8-K 2.01 and a 10-KT in FY-1..FY0) and splits the names into the
selected list (frozen as ledger source ``fundamentals_turnaround``) and the pool (two signals or more, but flagged or
under the EBIT floor), each pool name with its reasons. Momentum is not read.
"""
from __future__ import annotations

from datetime import date

from revenuechaser.core import fiscal_year

from . import config

SIGNALS = ("fcf_turn", "margin_up3", "ro40_up10")


def _num(v) -> float | None:
    try:
        f = float(v) if v is not None else None
    except (TypeError, ValueError):
        return None
    return f if f is not None and f == f else None


def _fy(rec: dict) -> int | None:
    v = str(rec.get("fiscal_year", ""))
    return int(v) if v.isdigit() else None


def _end(rec: dict) -> date | None:
    """The record's period end: revenue's, else operating cash flow's, else the newest field's (as ``m67.py``)."""
    pe = rec.get("period_ends") or {}
    d = pe.get("revenue") or pe.get("operating_cash_flow") or max(pe.values(), default=None)
    try:
        return date.fromisoformat(str(d)[:10]) if d else None
    except ValueError:
        return None


def signals(annual: list[dict], market_cap) -> dict | None:
    """The three FY0-vs-FY-1 signals and the flags that need no filing list, or None when the name is outside the
    mode (cap band, three consecutive fiscal years, a skipped key read by period end, positive FY-1 and FY0 revenue) or no signal fires."""
    mc = _num(market_cap)
    if mc is None or not config.TURN_CAP_MIN <= mc <= config.TURN_CAP_MAX:
        return None
    years = sorted((r for r in annual or [] if _fy(r) is not None), key=_fy)
    if len(years) < 3:
        return None
    if _fy(years[-1]) - _fy(years[-3]) == 2:
        y2, y1, y0 = years[-3:]          # consecutive keys; a short or shifted year is flagged ``fyshift`` below
    else:
        # A 52/53-week filer's key can skip a year (KTB keyed 2023, 2024, 2026): ``fiscal_year.prior`` then finds
        # the year before by period end (unknown-rules plan v2, E1).
        i1 = fiscal_year.prior(years, len(years) - 1)
        i2 = fiscal_year.prior(years, i1)
        if i1 is None or i2 is None:
            return None
        y2, y1, y0 = years[i2], years[i1], years[-1]
    r = [_num(y.get("revenue")) for y in (y2, y1, y0)]
    o = [_num(y.get("operating_cash_flow")) for y in (y2, y1, y0)]
    c = [_num(y.get("capex")) for y in (y2, y1, y0)]
    eb = [_num(y.get("ebit")) for y in (y2, y1, y0)]
    if not (r[1] and r[2] and r[1] > 0 and r[2] > 0):
        return None
    # The board's rule (``pipeline._ttm_metrics``): FCF needs both figures, and a negative capex is an artefact.
    fcf = [o[i] - c[i] if o[i] is not None and c[i] is not None and c[i] >= 0 else None for i in range(3)]
    fcf_turn = fcf[1] is not None and fcf[2] is not None and fcf[1] < 0 < fcf[2]
    margin_up3 = eb[1] is not None and eb[2] is not None and eb[2] / r[2] - eb[1] / r[1] >= config.TURN_MARGIN_UP
    ro = [None, None, None]
    for i in (1, 2):
        if r[i - 1] and r[i - 1] > 0 and fcf[i] is not None:
            ro[i] = (r[i] / r[i - 1] - 1 + fcf[i] / r[i]) * 100
    ro_change = ro[2] - ro[1] if ro[1] is not None and ro[2] is not None else None
    ro40_up10 = ro_change is not None and ro_change >= config.TURN_RO40_UP
    n = fcf_turn + margin_up3 + ro40_up10
    if not n:
        return None
    growth = r[2] / r[1] - 1
    e0, e1 = _end(y0), _end(y1)
    flags = []
    if abs(growth) > config.TURN_BASE_GROWTH_MAX or r[1] < config.TURN_BASE_REV_MIN:
        flags.append("base")
    lo, hi = config.TURN_FY_DAYS
    if e0 and e1 and not lo <= (e0 - e1).days <= hi:
        flags.append("fyshift")
    ni0 = _num(y0.get("net_income")) or 0.0
    if (eb[2] is not None and eb[2] > 0 and ni0 > config.TURN_ONEOFF_NI_MULT * eb[2]) or \
            (margin_up3 and growth < config.TURN_ONEOFF_REV_DROP):
        flags.append("oneoff")
    return {
        "fy0": _fy(y0), "fy0_end": e0.isoformat() if e0 else None,
        # The filing window (event, 10-KT): from one year before FY-1's end, to FY0's end.
        "window": [date(e1.year - 1, e1.month, min(e1.day, 28)).isoformat(), e0.isoformat()] if e0 and e1 else None,
        "fcf_turn": fcf_turn, "margin_up3": margin_up3, "ro40_up10": ro40_up10, "signals": int(n),
        "ebit_margin_fy0": eb[2] / r[2] if eb[2] is not None else None,
        "ro40_change": ro_change, "rev_growth_fy0": growth, "flags": flags,
    }


def filing_flags(sig: dict, filings) -> list[str]:
    """The flags the filing list adds: ``event`` (an 8-K) and ``fyshift`` (a 10-KT) filed inside ``sig``'s window.
    ``filings`` is ``[(form, filing date)]``, already narrowed to 8-Ks with a ``TURN_EVENT_ITEMS`` item and 10-KTs."""
    if not sig.get("window"):
        return []
    lo, hi = (date.fromisoformat(d) for d in sig["window"])
    inside = [form for form, d in filings or () if lo < (d if isinstance(d, date) else date.fromisoformat(str(d)[:10])) <= hi]
    out = []
    if any(f == "8-K" for f in inside):
        out.append("event")
    if any(f.startswith("10-KT") for f in inside):
        out.append("fyshift")
    return out


def read_filings(tickers: list[str], since: str | None) -> dict[str, list[tuple[str, date]]]:
    """``{ticker: [(form, filing date)]}`` from the fundamentals layer: 8-Ks with a ``TURN_EVENT_ITEMS`` item and
    10-KTs, filed on or after ``since``. A ticker with no CIK or no such filing is absent (no flag)."""
    from revenuechaser.rcdata import read as rc_read
    from .events import _norm_cik, _slices
    names_of: dict[str, list[str]] = {}
    for chunk in _slices(list(tickers)):
        for row in rc_read.fundamental_companies(chunk):
            cik = _norm_cik(row.get("cik"))
            if cik and row.get("ticker"):
                names_of.setdefault(cik, []).append(row["ticker"])
    out: dict[str, list[tuple[str, date]]] = {}
    items = set(config.TURN_EVENT_ITEMS)
    for chunk in _slices(sorted(names_of)):
        rows = [r for r in rc_read.filing_items(chunk, "8-K", since) if str(r.get("item") or "") in items]
        rows += rc_read.filing_items(chunk, "10-KT", since) + rc_read.filing_items(chunk, "10-KT/A", since)
        for r in rows:
            d = r.get("filing_date")
            if not d:
                continue
            d = d if isinstance(d, date) else date.fromisoformat(str(d)[:10])
            for t in names_of.get(_norm_cik(r.get("cik")), ()):
                out.setdefault(t, []).append((str(r.get("form")), d))
    return out


def build(results: list[dict], filings_of=None) -> dict:
    """``{"turnaround": selected, "turnaround_pool": pool, "turnaround_summary": counts}`` from the scored rows.

    Selected: no flag, at least ``TURN_MIN_SIGNALS`` signals and an FY0 EBIT margin at or above ``TURN_EBIT_FLOOR``
    (none: not selected), ranked by signal count, then Rule-of-40 change. The pool is every other name with enough
    signals, each with its ``reasons``. ``filings_of(tickers, since)`` replaces the store read in a test."""
    rows = [r for r in results or [] if r.get("turnaround")]
    summary = {"with_signal": len(rows), "selected": 0, "pool": 0,
               "by_signal": {k: sum(bool(r["turnaround"][k]) for r in rows) for k in SIGNALS}}
    enough = [r for r in rows if r["turnaround"]["signals"] >= config.TURN_MIN_SIGNALS]
    summary["enough_signals"] = len(enough)
    windows = [r["turnaround"]["window"][0] for r in enough if r["turnaround"].get("window")]
    filings = (filings_of or read_filings)([r["ticker"] for r in enough], min(windows)) if windows else {}
    selected, pool = [], []
    for r in enough:
        sig = dict(r["turnaround"])
        sig["flags"] = list(dict.fromkeys(sig["flags"] + filing_flags(sig, filings.get(r["ticker"]))))
        margin = sig["ebit_margin_fy0"]
        reasons = list(sig["flags"])
        if margin is None:
            reasons.append("no_ebit")
        elif margin < config.TURN_EBIT_FLOOR:
            reasons.append("ebit_floor")
        item = {"ticker": r["ticker"], "name": r.get("name"), "price": r.get("price"),
                "market_cap": r.get("market_cap"), "sector": r.get("sector"), "industry": r.get("industry"),
                "commodity": r.get("sector") in config.TURN_COMMODITY_SECTORS,
                **{k: v for k, v in sig.items() if k != "window"}}
        if reasons:
            pool.append({**item, "reasons": reasons})
        else:
            selected.append(item)
    key = (lambda x: (-x["signals"], -x["ro40_change"] if x["ro40_change"] is not None else float("inf"),
                      x["ticker"]))
    selected.sort(key=key)
    pool.sort(key=key)
    summary["selected"], summary["pool"] = len(selected), len(pool)
    summary["by_reason"] = {k: sum(k in p["reasons"] for p in pool)
                            for k in ("base", "event", "fyshift", "oneoff", "ebit_floor", "no_ebit")}
    return {"turnaround": selected, "turnaround_pool": pool, "turnaround_summary": summary}
