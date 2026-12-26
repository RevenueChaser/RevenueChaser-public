"""The Long-term list of the Fundamentals board (#61): every scanned name ranked on three parts of 0 to 100.

Plan: claude-coordinator ``repos/revenuechaser/board_fundamentals/plans/2026-12-25_1337_claude-b_long-term-tab-plan.md``.
Untested: no measurement says the score has anything to do with later returns, and the page says so.

A part is a percentile among all scanned names that have the input. The inputs are the scan's own states
(``matrix.states``), so a figure the screens set aside is missing here too. Score = the mean of the three parts; a part
with no reading counts ``LT_NEUTRAL`` and the row says "2/3".
The LEAPS part is the far calls opened minus the far puts opened, by company size, on a scale anchored at zero, so
"no reading" and "nothing net opened" both stand at 50. Who opened a contract, and why, is not known.
"""
from __future__ import annotations

import logging
import re
from bisect import bisect_left, bisect_right
from datetime import date

from revenuechaser.core import merger_filings

from . import config, matrix

F_INPUTS = ("ro40", "roic", "gross_margin", "leverage")
M_INPUTS = ("near_52w_high", "rs_6m")

logger = logging.getLogger(__name__)


def inputs(metrics: dict) -> dict[str, float]:
    """One name's usable inputs, each turned so that higher is better; a missing or set-aside one is left out."""
    st = matrix.states(metrics)
    out = {k: st[k][1] for k in ("ro40", "roic", "gross_margin", *M_INPUTS) if st[k][0] == "v"}
    state = st["net_debt_ebitda"][0]
    ratio = metrics.get("net_debt_ebitda")      # the raw figure: the shown one rounds a small debt down to zero
    if state == "P" or (state == "v" and ratio <= 0):
        out["leverage"] = 0.0                   # net cash: all equal, below zero the ratio's size says nothing
    elif state == "F":
        out["leverage"] = float("-inf")         # debt and no positive EBITDA: worst
    elif state == "v":
        out["leverage"] = -ratio
    return out


def percentile(ordered: list[float], x: float) -> float:
    """The mid-rank percentile (0 to 100) of ``x``, a member of the sorted ``ordered``."""
    return 50.0 * (bisect_left(ordered, x) + bisect_right(ordered, x)) / len(ordered)


def read_leaps() -> list[dict]:
    """``rcdata.read.far_opened`` over the window; a failed read leaves the part out, never the Fetch."""
    from revenuechaser.rcdata import read as rc_read
    try:
        return rc_read.far_opened(config.LT_SESSIONS)
    except Exception as exc:
        logger.warning("long-term list: LEAPS not read, every score is of two parts: %s", exc)
        return []


def read_mergers(results: list[dict], as_of: str | None) -> dict[str, date]:
    """``core.merger_filings.newest`` of the scanned names on the scan's day; a failed read marks nothing, never stops the Fetch."""
    try:
        return merger_filings.newest([r["ticker"] for r in results], date.fromisoformat(as_of) if as_of else date.today())
    except Exception as exc:
        logger.warning("long-term list: merger filings not read, no name is marked: %s", exc)
        return {}


def read_tied(results: list[dict], as_of: str | None) -> set[str] | None:
    """``core.merger_filings.tied`` of the scanned names on the scan's day; None when it failed: nothing is left out, the
    footer says so and the list is not frozen (``freeze.freeze_long_term``)."""
    try:
        return merger_filings.tied([r["ticker"] for r in results], date.fromisoformat(as_of) if as_of else date.today())
    except Exception as exc:
        logger.warning("long-term list: offers not read, no name is left out: %s", exc)
        return None


def leaps_reading(rec: dict | None, market_cap, price, adr=False) -> float | None:
    """The one rule for what counts as a LEAPS reading: the net opened contracts as a share of the company, or None.

    None for an ADR (its market cap ignores the depositary ratio, ``pipeline.compute_metrics``), for a name with few
    sessions or few contracts behind it, and where one contract holds most of what was opened: that can be one buyer.
    The two limits are choices, not fitted to returns (plan section 5)."""
    if not rec or adr or rec["sessions"] < config.LT_MIN_SESSIONS or not (market_cap and market_cap > 0 and price and price > 0):
        return None
    if rec["gross"] * 100 * price < config.LT_MIN_NOTIONAL or rec["largest"] > config.LT_MAX_ONE_CONTRACT * rec["gross"]:
        return None
    return float(rec["net"]) * 100 * price / market_cap


def leaps_scores(readings: dict[str, float]) -> dict[str, float]:
    """0 to 100 around 50: above it by rank among the names with net calls opened, below it among those with net puts."""
    up = sorted(x for x in readings.values() if x > 0)
    down = sorted(-x for x in readings.values() if x < 0)
    return {t: 50.0 + percentile(up, x) / 2 if x > 0 else 50.0 - percentile(down, -x) / 2 if x < 0 else 50.0
            for t, x in readings.items()}


def build(results: list[dict], opened: list[dict] | None = None, mergers: dict[str, date] | None = None,
          tied: set[str] | None = None) -> dict:
    """``{"long_term": every ranked name, best first, "long_term_summary": counts}`` from the scored rows;
    ``opened`` is ``read_leaps``, ``mergers`` is ``read_mergers`` (a marked name stays in the list),
    ``tied`` is ``read_tied``: those names get no rank, and still count among the names a part is measured against.

    A name needs ``LT_F_MIN_INPUTS`` of the four fundamentals inputs and both momentum inputs to be ranked."""
    read = [(r, inputs(r["metrics"])) for r in results or []]
    ordered = {k: sorted(x[k] for _, x in read if k in x) for k in (*F_INPUTS, *M_INPUTS)}
    far = {o["ticker"]: o for o in opened or []}
    readings = {r["ticker"]: v for r, _ in read
                if (v := leaps_reading(far.get(r["ticker"]), r.get("market_cap"), r.get("price"), r.get("adr"))) is not None}
    scores = leaps_scores(readings)
    rows = []
    for r, x in read:
        have = [k for k in F_INPUTS if k in x]
        if len(have) < config.LT_F_MIN_INPUTS or any(k not in x for k in M_INPUTS):
            continue
        f = sum(percentile(ordered[k], x[k]) for k in have) / len(have)
        m = sum(percentile(ordered[k], x[k]) for k in M_INPUTS) / len(M_INPUTS)
        leaps = scores.get(r["ticker"])
        rec = far[r["ticker"]] if leaps is not None else {}
        score = (f + m + (config.LT_NEUTRAL if leaps is None else leaps)) / 3
        row = {
            "ticker": r["ticker"], "name": r.get("name"), "score": round(score, 1),
            "parts": "2/3" if leaps is None else None, "lt_partial": leaps is None,
            "f": round(f, 1), "f_parts": None if len(have) == len(F_INPUTS) else f"{len(have)}/{len(F_INPUTS)}",
            "m": round(m, 1), "l": None if leaps is None else round(leaps, 1),
            "l_net": int(rec["net"]) if rec else None, "l_sessions": rec.get("sessions"),
            "price": r.get("price"), **{k: round(r[k], 4) for k in ("d1", "w1") if r.get(k) is not None},
            "market_cap": r.get("market_cap"), "adr": bool(r.get("adr")), "sector": r.get("sector"),
            "merger_filed": d.isoformat() if (d := (mergers or {}).get(r["ticker"])) else None}
        rows.append((score, {k: v for k, v in row.items() if v is not None and v is not False}))
    rows.sort(key=lambda s: (-s[0], s[1]["ticker"]))
    out = [(place, row["ticker"]) for place, (_, row) in enumerate(rows, 1) if row["ticker"] in (tied or ())]
    ranked = [{**row, "rank": i} for i, row in enumerate((row for _, row in rows if row["ticker"] not in (tied or ())), 1)]
    window = {f"leaps_{k}": str(v) if k != "days" else v for k, v in (opened or [{}])[0].items() if k in ("first", "last", "days")}
    # The names left out; those that would have been on the page are named.
    offers = {} if tied is None else {"left_out": len(out), "left_out_top": [t for place, t in out if place <= config.LT_SHOWN]}
    return {"long_term": ranked,
            "long_term_summary": {"scanned": len(read), "ranked": len(ranked),
                                  "three_parts": sum("lt_partial" not in r for r in ranked), **window, **offers}}


def _day(iso) -> str:
    m = re.match(r"(\d{4})-?(\d{2})-?(\d{2})", str(iso or ""))
    if not m:
        return "unknown"
    d = date(*map(int, m.groups()))
    return f"{d.day} {d:%b %Y}"


def dates_line(payload: dict) -> str:
    """The sources' own days, for the tab's footer; a build that went live mid-scan is the newer one (#2372)."""
    build_id = str(payload.get("facts_build") or "").split(" > ")[-1]
    s = payload.get("long_term_summary") or {}
    leaps = (f"LEAPS {_day(s['leaps_first'])} to {_day(s['leaps_last'])} ({s['leaps_days']} of {config.LT_SESSIONS} sessions)"
             if s.get("leaps_days") else "LEAPS not read")
    top = s.get("left_out_top")
    offers = ("offers not read" if s.get("left_out") is None else
              f"{s['left_out']} left out, price tied to an offer" + (f" ({', '.join(top)})" if top else ""))
    return f"Statements build {_day(build_id)} · Prices {_day(payload.get('data_as_of'))} · {leaps} · {offers}"
