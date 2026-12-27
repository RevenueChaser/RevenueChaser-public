"""Fundamental Analysis screeners — pure, auditable gate evaluations.

Each screener returns a ``GateResult``:

    {"name": str, "passed": bool, "score": str, "known": int, "total": int,
     "rules": [{id, label, unit, passed (True / False / None = unknown), actual, threshold}]}

Consumes a precomputed ``metrics`` dict from the pipeline. ``passed`` means the
method fully clears its threshold (Rule of 40 ≥ 40, Quality 3/3, Momentum 3/3).
"""
from __future__ import annotations

from revenuechaser.core import tristate as tri

from . import config
from . import debt


def defaults() -> dict:
    """The seven rule thresholds from ``config`` (what a caller that passes no ``t`` scores with)."""
    return {k: getattr(config, k) for k in ("RO40_MIN", "GROWTH_MIN", "ROIC_MIN", "GM_MIN", "ND_EBITDA_MAX",
                                            "DIST_52W_MAX", "RS_6M_MIN")}


def _pct(x: float) -> str:
    return f"{x * 100:g}%"


def _rule(id: str, label: str, unit: str, passed: bool | None, actual, threshold: str) -> dict:
    """``passed`` is True / False / None (unknown: an input is missing, #151); nothing is coerced."""
    return {"id": id, "label": label, "unit": unit, "passed": passed,
            "actual": actual, "threshold": threshold}


def _counted(name: str, rules: list[dict]) -> dict:
    """A gate that needs every rule: it passes only when every rule is known and passed (decision 8-A)."""
    passed, n_known, total = tri.tally(rules)
    return {"name": name, "passed": passed == total, "score": tri.score_text(passed, n_known, total),
            "known": n_known, "total": total, "rules": rules}


def _ro40_text(ro40, line: float) -> str:
    """One decimal, but never the line itself for a value under it: 39.96 shows 39.9, not 40 (DF86)."""
    if ro40 is None:
        return "N/A"
    shown = round(ro40, 1)
    if ro40 < line <= shown:
        shown = line - 0.1
    return f"{shown:g}"


def evaluate_rule_of_40(m: dict, t: dict | None = None) -> dict:
    """Rule of 40 = YoY TTM revenue growth + TTM FCF margin (≥ 40): one test, one rule row (#148 U12).

    The row is True / False against the line, or None (unknown) when either input is missing. The two inputs
    stay on the card and in ``fundamentals_scores``; they are not pass/fail tests of their own. ``t`` holds the
    thresholds the run scores with (live-funnel PR 4: a saved setting, else config); None is config's.
    """
    line = (t or defaults())["RO40_MIN"]
    ro40 = m.get("ro40")
    basis = m.get("ro40_basis")  # "TTM" (year + YTD - prior YTD) or "FY" (fiscal years): the row says which (#148)
    label = "Revenue growth + FCF margin" + (f" ({basis})" if basis else "")
    mark = data_mark(m)
    # #386 F2: an EBITDA basis means the free-cash-flow margin was unavailable and an EBITDA margin stood in. The
    # value is shown, but the rule is unknown and never decides (the gate cannot pass on it).
    passed = (None if basis and "EBITDA" in basis
              else tri.rule((ro40,), lambda r: r >= line))
    if ro40 is not None and abs(ro40) >= config.RO40_BARRIER:
        # Review N2: past the barrier the figure is a data problem: shown, unknown, never a pass (#386 F1). Both
        # ways since plan 2026-11-16 F (RLAY -1,483, ROIV -9,255 were plain fails).
        passed = None
        label += f" (beyond ±{config.RO40_BARRIER:g}: a data problem)"
    elif mark:
        passed = None                                   # avo C1 (17 Nov 2026): a marked input is unknown, not a pass
        label += f" ({mark})"
    rules = [_rule("ro40", label, "pts", passed, ro40, f"≥ {line:g}")]
    return {
        "name": "Rule of 40",
        "passed": rules[0]["passed"] is True,
        "score": _ro40_text(ro40, line),
        "known": sum(1 for r in rules if r["passed"] is not None), "total": len(rules),
        "rules": rules,
    }


# #737 (avo, 13 Nov 2026): the note a rule carries when its figure rests on an inferred zero rather than on a debt
# total the filer tagged. It is on the label, so it travels with the rule onto the Q modal, where the rules are
# rendered, and it says why -- a filed zero carries no note at all. It does NOT reach ``fundamentals_gates``, whose
# rows hold ``passed``, ``actual`` and ``unit`` only (``scores.gate_rows``); the payload carries ``debt_basis``
# instead (Fable review F3, 13 Nov 2026).
INFERRED_DEBT_NOTE = "debt not tagged, no interest: counted 0"
#: #737: the total came from the filing's debt note, read by the SEC service, not from a tagged figure.
NOTE_DEBT_NOTE = "debt read from the filing's note"
# Unknown-rules C1 (avo, 11 Dec 2026): the filer tags its cost of revenue only before D&A.
BEFORE_DA_NOTE = "cost before D&A: reads a little high"
EBIT_DERIVED_NOTE = "EBIT derived: pretax income + interest"
_BASIS_NOTE = {debt.INFERRED_NONE: INFERRED_DEBT_NOTE, debt.NOTE: NOTE_DEBT_NOTE}


# #737 (avo, 14 Nov 2026 11:06 Amsterdam, option "A: Kaldı say"): what the leverage rule says about a company
# that earns nothing and still owes money. The reason rides on the label, next to the threshold, so the Q modal
# shows why the rule failed with no figure beside it -- there is no ratio to show, which is the point.
LOSS_WITH_NET_DEBT_NOTE = "no EBITDA to service net debt"


def _leverage_rule(nde, net_cash, debt_basis=None, cap: float = config.ND_EBITDA_MAX) -> dict:
    """Net Debt / EBITDA < 3×, as three cases once the ratio itself is undefined (EBITDA known and ≤ 0).

    Review N1: more cash than debt **passes** even then (shown as "Net cash") -- a firm that owes nothing net is
    not over-levered, whatever it earns. #737, avo's "A: Kaldı say" (14 Nov 2026): net debt in a loss year now
    **fails**, where it used to stay unknown -- a company with no EBITDA to service its debt is levered, and
    leaving it unknown only kept it out of the count. EBITDA that is not reported at all is still a missing
    input and stays unknown.

    The three cases are read off ``net_cash``, which ``pipeline._quality_of`` sets only when total debt, liquid
    assets **and** EBITDA are all known: True = net cash, False = net debt, None = an input is missing. With the
    ratio undefined (``nde is None``) that is exactly "EBITDA known and ≤ 0", which is what this rule needs.

    ``debt_basis`` is #737's: ``inferred_none`` means the filer tagged no debt line and reported no interest, so
    the board read its total debt as 0 (``module_fundamentals.debt``). The label then says so. A filed total,
    zero included, is ``filed`` and reads exactly as it did before."""
    label = f"Net Debt / EBITDA < {cap:g}×"
    shown = f"< {cap:.1f}×"
    if debt_basis in _BASIS_NOTE:
        label += f" ({_BASIS_NOTE[debt_basis]})"
    if nde is None and net_cash is True:
        return _rule("net_debt_ebitda", label, "text", True, "Net cash", shown)
    if nde is None and net_cash is False:
        return _rule("net_debt_ebitda", f"{label} ({LOSS_WITH_NET_DEBT_NOTE})", "text", False, "Net debt",
                     shown)
    return _rule("net_debt_ebitda", label, "ratio",
                 tri.rule((nde,), lambda n: n < cap), nde, shown)


def evaluate_quality(m: dict, t: dict | None = None) -> dict:
    """Quality (x/3): growth≥20% or ROIC≥15% · gross margin≥30% · ND/EBITDA<3× (``t``'s lines; None = config's)."""
    t = t or defaults()
    growth = m.get("rev_growth_ttm")
    roic = m.get("roic")
    gm = m.get("gross_margin")
    nde = m.get("net_debt_ebitda")

    mark = data_mark(m)
    old = m.get("old_period")
    # avo C1 (17 Nov 2026): a DISTORTED growth (or revenue base) and an old period make the rules that read them
    # unknown, never a pass; the label says why.
    growth_ok = None if mark else tri.rule((growth,), lambda g: g >= t["GROWTH_MIN"])
    # Re-review G-b (18 Nov 2026): a margin on a revenue under the mark is as distorted as the growth beside it.
    rev = m.get("ttm_revenue")
    micro = rev is not None and rev < config.DISTORTED_REV_MIN
    roic_ok = None if old else tri.rule((roic,), lambda r: r >= t["ROIC_MIN"])
    # #737, Fable review F3: an inferred zero makes ROIC known as well as the leverage ratio, so when ROIC is in
    # play this rule rests on the same inference and says so. Growth alone never does.
    gor_label = f"Growth ≥{_pct(t['GROWTH_MIN'])} or ROIC ≥{_pct(t['ROIC_MIN'])}"
    if roic is not None and m.get("debt_basis") in _BASIS_NOTE:
        gor_label += f" ({_BASIS_NOTE[m['debt_basis']]})"
    rules = [
        # One missing half cannot fail the rule, and cannot decide it unless the other half already passed.
        _rule("growth_or_roic", gor_label, "pct",
              tri.either(growth_ok, roic_ok), growth if growth_ok else roic,
              f"≥{_pct(t['GROWTH_MIN'])} / ≥{_pct(t['ROIC_MIN'])}"),
        _rule("gross_margin", f"Gross margin ≥{_pct(t['GM_MIN'])}", "pct",
              None if micro else tri.rule((gm,), lambda g: g >= t["GM_MIN"]), gm, f"≥ {_pct(t['GM_MIN'])}"),
        _leverage_rule(nde, m.get("net_cash"), m.get("debt_basis"), t["ND_EBITDA_MAX"]),
    ]
    # Re-review G-c: an old period's note is added once, by the loop below.
    if mark and not old:
        rules[0]["label"] += f" ({mark})"
    if micro and not old:
        rules[1]["label"] += f" ({_micro_note()})"
    if m.get("gross_margin_before_da") and gm is not None and not old:     # beside the micro note too (Grok)
        rules[1]["label"] += f" ({BEFORE_DA_NOTE})"
    if m.get("ebit_derived"):        # T9 (#2063): only on the rules whose figure the derived EBIT made
        for at, known in ((0, roic is not None), (2, nde is not None or m.get("net_cash") is not None)):
            if known:
                rules[at]["label"] += f" ({EBIT_DERIVED_NOTE})"
    if old:
        for r in rules:
            r["passed"] = None
            r["label"] += f" ({OLD_PERIOD_NOTE})"
    return _counted("Quality", rules)


def evaluate_momentum(m: dict, t: dict | None = None) -> dict:
    """Momentum (x/3): near 52w high · 6-month RS vs SPY > 0 · above 200d MA (``t``'s lines; None = config's)."""
    t = t or defaults()
    dist_max, rs_min = t["DIST_52W_MAX"], t["RS_6M_MIN"]
    dist = m.get("dist_52w_pct")
    rs6 = m.get("rs_6m")
    above = m.get("above_200d")
    rules = [
        _rule("near_52w_high", f"Within {_pct(dist_max)} of 52-week high", "pct_high",
              tri.rule((dist,), lambda d: d >= (1 - dist_max)), dist, f"≥ {_pct(round(1 - dist_max, 6))} of high"),
        _rule("rs_6m", "6-month RS vs SPY positive" if rs_min == 0 else f"6-month RS vs SPY above {rs_min * 100:g} pp",
              "pp", tri.rule((rs6,), lambda r: r > rs_min), rs6, f"> {rs_min * 100:g} pp"),
        _rule("above_200d", "Price above 200-day MA", "bool",
              tri.rule((above,), lambda a: a is True), above, "> 200d MA"),
    ]
    return _counted("Momentum", rules)


OLD_PERIOD_NOTE = "the period read ended more than a year and a quarter ago: unknown"


def data_mark(m: dict) -> str | None:
    """Why the growth input of ``m`` cannot decide a rule (avo C1, 17 Nov 2026), or None: an old period, an absurd
    growth, or a micro revenue base (the DISTORTED cases other than the Rule of 40 barrier, which has its own)."""
    if m.get("old_period"):
        return OLD_PERIOD_NOTE
    growth, rev = m.get("rev_growth_ttm"), m.get("ttm_revenue")
    if growth is not None and abs(growth) > config.DISTORTED_GROWTH:
        return f"growth beyond ±{config.DISTORTED_GROWTH:.0%}: distorted, unknown"
    if rev is not None and rev < config.DISTORTED_REV_MIN:
        return _micro_note()
    return None


def _micro_note() -> str:
    return f"revenue under ${config.DISTORTED_REV_MIN / 1e6:g}M: distorted, unknown"


def is_distorted(m: dict) -> bool:
    """[DISTORTED] guardrail: absurd growth, a micro revenue base, or a Rule of 40 beyond the barrier either way
    (review N2; below it too since plan 2026-11-16 F)."""
    growth = m.get("rev_growth_ttm")
    rev = m.get("ttm_revenue")
    ro40 = m.get("ro40")
    if ro40 is not None and abs(ro40) >= config.RO40_BARRIER:
        return True
    if growth is not None and abs(growth) > config.DISTORTED_GROWTH:
        return True
    if rev is not None and rev < config.DISTORTED_REV_MIN:
        return True
    return False
