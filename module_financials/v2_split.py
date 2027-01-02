"""What v2's Financials screens read (claude-coordinator ``repos/revenuechaser/_V2plan/plans/
2026-12-24_0545_claude-a_v2-financials-plan.md``): v1's own result for one company, with every figure and sentence as v1's
page prints it, so that the web and the phone format nothing. No provider call, no write, no file.

An answer's ``sections`` are v1's five, in its order, each a list of ``blocks``:

* ``pairs``: ``{title, rows: [{label, value, strong?, note?, grade?}], foot?}``
* ``table``: ``{title, head, rows}``, a row a year
* ``check``: ``{ok, word, items}``, the balance check's line
* ``peers``: ``{head, rows: [{ticker, marks: [{text, title}], cells, values}]}``; ``values`` are what a sort reads
* ``grid``: ``{wacc, growth, cells: [[{text, step}]], base, rule}``; ``step`` is the tint, 1 to 4 above the base and -1 to -4 below
* ``text``: ``{text}``

``history`` holds the stored statements as charts (#3543, ``statement_history``), beside v1's sections and not in them.

A section with a ``note`` has none: the model does not describe a bank, or could not run.
"""
from __future__ import annotations

import html
import math
import re

from revenuechaser.core.html_safe import plain

from . import run as model
from . import statement_history
from .config import RISK_FREE_MAX_AGE_DAYS
from .engines.sensitivity_engine import GROWTH_DELTAS, WACC_DELTAS
from .peers import LEVEL_LABEL, OWN_LEVEL
from .reporting.html_builder import _fmt_day, _fmt_num, _fmt_pct, _fmt_price, _fmt_tax_rate, _fmt_usd, _or_default
from .reporting.quick_remarks_html import _fmt_value, _score, _scored

MODULES = ("dcf", "3stmt", "comps", "credit", "sensitivity")
DEFAULT_TICKER = "AAPL"          # what v1 opens with while no report was made
DISCLAIMER = ("This report is for informational purposes only and does not constitute financial advice. Model assumptions "
              "(growth, margin, WACC) are estimates with no guarantee of accuracy. Valuation results are not investment "
              "recommendations.")
#: v1's help, without what its Fetch and Refresh do: v2 has one press.
HELP = (
    "One company at a time: Quick Remarks (the stored scores for the ticker) on top, then the financial model: DCF, "
    "three-statement view, comparables, credit and sensitivity. The price, market cap, shares and beta are the prices "
    f"store's (its newest close, at most {RISK_FREE_MAX_AGE_DAYS} days old); nothing stands in for one it does not hold, and "
    "the Source line names it as not stored. The models read the annual statements the company filed with the SEC (the "
    "fundamentals layer, re-read on each filing day) and nothing else, so a name whose company facts hold no annual year gets "
    "no model and the Source line says so; a line the facts do not carry shows the engines' labelled default, which the Source "
    "line also names. The filters only narrow which names the Ticker picker offers — they never slice the statements below. "
    "REFRESH computes the models again from what is stored; the board calls no provider.")


def _pairs(title: str, *rows, foot: str | None = None) -> dict:
    out = {"kind": "pairs", "title": title, "rows": [{"label": r[0], "value": r[1], **(r[2] if len(r) > 2 else {})} for r in rows]}
    return {**out, "foot": foot} if foot else out


def _table(title: str, columns, projection) -> dict:
    return {"kind": "table", "title": title, "head": ["Year", *(label for label, _ in columns)],
            "rows": [[str(p["year"]), *(_fmt_usd(p.get(key)) for _, key in columns)] for p in projection]}


STRONG = {"strong": True}


def _risk_free(w: dict) -> str:
    rate = _fmt_pct(w.get("risk_free"), 2)
    if w.get("risk_free_source") == "stored":
        return f"{rate} (10-year Treasury, FRED, {w.get('risk_free_as_of')})"
    return _or_default(rate, w.get("risk_free_source") == "default")


def _country(w: dict) -> str:
    source = w.get("country_risk_source")
    if source == "assumption":
        why = "assumption"
    elif not w.get("country"):
        why = "no country"
    else:
        why = (str(w["country"]) + (f", Finnhub, {w['country_risk_as_of']}" if w.get("country_risk_as_of") else "")
               + ("" if source == "country" else f", {source}") + "; home country, not weighted by where the sales are")
    return f"{_fmt_pct(w.get('country_risk_premium'), 2)} ({why})"


def _dcf(d: dict, session: str | None) -> list[dict]:
    w, base, tv, val, a = d["wacc"], d["base_year"], d["terminal_value"], d["valuation"], d["assumptions"]
    weights, defaults = w.get("weights_source") == "default", base.get("defaults") or []

    def rate(key, source=None):
        return _or_default(_fmt_pct(w.get(key)), source is not None and w.get(source) == "default")

    def of_revenue(key):
        return _or_default(_fmt_pct(base.get(key)), key in defaults)

    year = val.get("net_debt_fy")
    implied = tv.get("implied_exit_multiple")
    return [
        _pairs("WACC Components",
               ("Risk-free rate", _risk_free(w)), ("Equity Risk Premium", rate("equity_risk_premium", "equity_risk_premium_source")),
               ("Country premium", _country(w)), ("Beta", _or_default(_fmt_num(w.get("beta")), w.get("beta_source") == "default")),
               ("Cost of Equity (Ke)", rate("cost_of_equity")), ("Cost of Debt (Kd, before tax)", rate("cost_of_debt", "cost_of_debt_source")),
               ("Cost of Debt (Kd, after tax)", rate("cost_of_debt_after_tax")),
               ("Equity Weight", _or_default(_fmt_pct(w.get("equity_weight")), weights)),
               ("Debt Weight", _or_default(_fmt_pct(w.get("debt_weight")), weights)),
               ("Tax Rate", _fmt_tax_rate(a)), ("WACC", rate("wacc"), STRONG)),
        _pairs(f"Base Year ({base.get('fiscal_year')})",
               ("Revenue", _fmt_usd(base.get("revenue"))), ("EBITDA Margin", of_revenue("ebitda_margin")),
               ("D&A / Revenue", of_revenue("dep_pct_rev")), ("Capex / Revenue", of_revenue("capex_pct_rev")),
               ("NWC / Revenue", of_revenue("nwc_pct_rev"))),
        _table("Projection", (("Revenue", "revenue"), ("EBITDA", "ebitda"), ("EBIT", "ebit"), ("NOPAT", "nopat"), ("D&A", "dna"),
                              ("Capex", "capex"), ("ΔNWC", "dnwc"), ("FCFF", "fcff"), ("PV", "pv_fcff")), d["projection"]),
        _pairs("Terminal Value",
               ("Terminal (Gordon)", _fmt_usd(tv.get("gordon")) + (" (g ≥ WACC)" if tv.get("gordon_note") else ""),
                {"note": tv["gordon_note"]} if tv.get("gordon_note") else {}),
               (f"Terminal (Exit {_fmt_num(a.get('exit_multiple'))}x)", _fmt_usd(tv.get("exit_multiple"))),
               ("PV FCF", _fmt_usd(val.get("pv_fcff"))), ("EV (Gordon)", _fmt_usd(val.get("ev_gordon"))),
               ("EV (Exit)", _fmt_usd(val.get("ev_exit"))),
               ("Net Debt" + (f" (FY{year})" if year else ""), _fmt_usd(val.get("net_debt"))),
               ("Terminal share of EV (Gordon / Exit)", f"{_fmt_pct(tv.get('share_of_ev_gordon'))} / {_fmt_pct(tv.get('share_of_ev_exit'))}"),
               ("Exit multiple Gordon implies", "N/A" if implied is None else f"{_fmt_num(implied, 1)}x"),
               ("Growth the exit multiple implies", _fmt_pct(tv.get("implied_growth")))),
        _pairs("Result",
               ("Equity (Gordon)", _fmt_usd(val.get("equity_gordon"))), ("Equity (Exit)", _fmt_usd(val.get("equity_exit"))),
               ("Shares Outstanding", _fmt_num(val.get("shares_outstanding"))),
               ("Per Share (Gordon)", _fmt_price(val.get("per_share_gordon")), STRONG),
               ("Per Share (Exit)", _fmt_price(val.get("per_share_exit")), STRONG),
               # v1 dates the shares with the day its report was made; they are the price session's.
               foot="Bridge: enterprise value − net debt" + (f" as of FY{year}" if year else "") + ", divided by the shares"
                    + (f" as of {session}" if session else "") + ". Minority interest and preferred stock are not subtracted — the "
                    "statements the models read carry no such line, so a company with either is worth less per share than this."),
    ]


def _three(t: dict) -> list[dict]:
    check, a = t["balance_check"], t["assumptions"]
    interest = _or_default(_fmt_pct(a.get("interest_rate")), a.get("interest_rate_source") == "default")
    return [
        {"kind": "check", "ok": bool(check.get("balanced")), "word": "Balanced" if check.get("balanced") else "UNBALANCED",
         "items": [f"Max deviation: {_fmt_num(check.get('max_residual'))}", f"Tax rate: {_fmt_tax_rate(a)}", f"Interest rate: {interest}"]},
        _table("Projection", (("Revenue", "revenue"), ("EBITDA", "ebitda"), ("EBIT", "ebit"), ("Interest", "interest"),
                              ("Net Income", "net_income"), ("CFO", "cfo"), ("Capex", "capex"), ("Cash", "cash"),
                              ("Debt", "total_debt"), ("Equity", "equity"), ("Assets", "total_assets")), t["projection"]),
    ]


def _comps(c: dict) -> list[dict]:
    out, bank, implied = [], c.get("pe_only"), c["implied"]
    if basis := c.get("basis"):
        shares = basis.get("target_shares") or "not stored"
        fy = implied.get("net_debt_fy")
        out.append({"kind": "text", "text": (
            f"Basis: peer multiples are {basis['peers']} ({basis.get('peers_source') or 'the store'}); the target's EBITDA, revenue "
            f"and net income are from fiscal year {basis.get('target_fiscal_year') or 'unknown'}; per share divides by the target's "
            f"shares from {'' if shares == 'not stored' else 'the '}{shares}."
            + (f" Net debt is as of FY{fy}; minority interest and preferred stock are not subtracted." if fy else ""))})
    if bank:
        out.append({"kind": "text", "text": "A Financial Services target is valued on P/E only: EV/EBITDA and EV/Revenue do not "
                                            "describe a bank."})
    if c.get("ev_left_out"):
        out.append({"kind": "text", "text": c["ev_left_out"]})
    columns = [("Market Cap", "market_cap", _fmt_usd)] + ([] if bank else [("EV/EBITDA", "ev_ebitda", _fmt_num), ("EV/Revenue", "ev_revenue", _fmt_num)]) \
        + [("P/E", "pe", _fmt_num)]
    out.append({"kind": "peers", "title": "Peers", "head": ["Ticker", *(label for label, _, _ in columns)], "rows": [
        {"ticker": p["ticker"], "marks": _marks(p), "cells": [fmt(p.get(key)) for _, key, fmt in columns],
         "values": [p[key] if isinstance(p.get(key), (int, float)) else None for _, key, _ in columns]} for p in c["peers"]]})
    multiples = [m for m in (("EV/EBITDA", "ev_ebitda"), ("EV/Revenue", "ev_revenue"), ("P/E", "pe")) if not bank or m[1] == "pe"]
    out.append(_pairs("Percentiles", *(_percentile(label, c["multiples"][key]) for label, key in multiples)))
    lines = [("EV (EV/EBITDA)", "ev_ebitda", _fmt_usd), ("EV (EV/Revenue)", "ev_revenue", _fmt_usd), ("Equity (P/E)", "equity_pe", _fmt_usd),
             ("Per Share (EV/EBITDA)", "per_share_ev_ebitda", _fmt_price), ("Per Share (EV/Revenue)", "per_share_ev_revenue", _fmt_price),
             ("Per Share (P/E)", "per_share_pe", _fmt_price)]
    out.append(_pairs("Implied Value", *((label, fmt(implied.get(key))) for label, key, fmt in lines if not bank or key.endswith("pe"))))
    return out


def _marks(p: dict) -> list[dict]:
    out = []
    if p.get("rung") and p["rung"] != OWN_LEVEL:
        out.append({"text": LEVEL_LABEL.get(p["rung"], p["rung"]), "title": "from a wider GICS level than the target's sub-industry"})
    if "stored" in p and not p["stored"]:
        out.append({"text": "not stored", "title": "nothing stored for this company, so it is in no percentile"})
    return out


def _percentile(label: str, m: dict) -> tuple[str, str]:
    n = m.get("count") or 0
    return f"{label} (25/50/75 of {n} peer{'' if n == 1 else 's'})", " / ".join(_fmt_num(m.get(k)) for k in ("p25", "p50", "p75"))


def _credit(c: dict) -> list[dict]:
    m, grades, limits = c["metrics"], c["grades"], c["thresholds"]

    def ratio(label, key, grade):
        value = "n/m (negative EBITDA)" if m.get(f"{key}_state") == "n/m" else "N/A" if m.get(key) is None else f"{_fmt_num(m[key])}x"
        return label, value, {"grade": grades[grade]}

    return [
        _pairs("Debt and cash", ("EBITDA", _fmt_usd(m.get("ebitda"))), ("Total Debt", _fmt_usd(m.get("total_debt"))),
               ("Cash", _fmt_usd(m.get("cash"))), ("Net Debt", _fmt_usd(m.get("net_debt")))),
        _pairs("Ratios", ratio("Gross Debt/EBITDA", "gross_debt_to_ebitda", "gross_leverage"),
               ratio("Net Debt/EBITDA", "net_debt_to_ebitda", "net_leverage"),
               ratio(f"Interest Coverage ({m.get('interest_coverage_base')})", "interest_coverage", "interest_coverage"),
               foot=f"Debt/EBITDA: healthy below {limits['debt_ebitda_safe']:g}x, moderate below {limits['debt_ebitda_stressed']:g}x, else "
                    f"stressed. Interest coverage: healthy above {limits['interest_coverage_safe']:g}x, moderate above "
                    f"{limits['interest_coverage_stressed']:g}x, else stressed."),
    ]


def _grid(s: dict, price: str) -> list[dict]:
    base, rows = s.get("base_per_share"), s["matrix"]

    def axis(v):
        return f"{round(v * 100, 1)}%"

    gaps = [abs(v - base) for r in rows for v in r["values"] if v is not None] if base is not None else []
    widest = max(gaps, default=0)

    def cell(v):
        if v is None or base is None:           # v1 colours a cell without a value red
            return {"text": _fmt_price(v), "step": 0}
        step = max(1, math.ceil(4 * abs(v - base) / widest)) if widest else 1
        return {"text": _fmt_price(v), "step": step if v >= base else -step}

    rule = "No base value, so no colours." if base is None else (
        f"Green: at or above the base value of {_fmt_price(base)} (WACC {axis(s['base_wacc'])}, growth {axis(s['base_terminal_growth'])}). "
        f"Red: below it. A stronger colour is further from it. The share closed at {price}.")
    return [{"kind": "grid", "title": "Value per share (Gordon) by WACC and terminal growth", "wacc": [axis(w) for w in s["wacc_axis"]],
             "growth": [axis(r["terminal_growth"]) for r in rows], "cells": [[cell(v) for v in r["values"]] for r in rows],
             "base": [GROWTH_DELTAS.index(0.0), WACC_DELTAS.index(0.0)], "rule": rule}]


def _section(key: str, title: str, result: dict | None, blocks) -> dict | None:
    """v1 leaves a model that could not run out and says why in its warnings; here it keeps its place and says it there too."""
    if result is None:
        return None
    if result.get("not_applicable"):
        return {"key": key, "title": title, "note": result["note"], "blocks": []}
    if result.get("error"):
        return {"key": key, "title": title, "note": f"This model could not run: {result['error']}.", "blocks": []}
    return {"key": key, "title": title, "note": None, "blocks": blocks(result)}


def _remarks(r: dict) -> dict:
    score, most = r.get("score"), r.get("max", 9)
    tags = []
    if r.get("dilution_warning"):
        grown = r.get("dilution_yoy")
        tags.append({"text": f"High dilution ({'' if grown is None else f'{grown * 100:,.0f}%'} shares)", "tone": "neg"})
    if r.get("tech_breakthrough"):
        tags.append({"text": "Technological Breakthrough", "tone": "pos"})
    if r.get("rd_intensity") is not None:
        tags.append({"text": f"R&D / Revenue {r['rd_intensity'] * 100:,.1f}%", "tone": ""})
    return {
        "name": f"Momentum-Growth Screener · {r.get('company') or r.get('ticker')}", "score": "N/A" if score is None else str(score),
        "max": str(most), "share": 0 if score is None else round(score / most, 3),
        "facts": [f"Price: {_fmt_price(r.get('price'))}", f"Sector: {r.get('sector') or 'N/A'}", f"Source: {r.get('source')}", html.unescape(_scored(r))],
        "scored": score is not None, "tags": tags,
        "signals": [{"name": s["name"], "score": _score(s), "lines": [
            {"passed": sub["passed"], "label": sub["label"], "value": _fmt_value(sub), "threshold": str(sub["threshold"])}
            for sub in s.get("subs", [])]} for s in r.get("signals", [])],
    }


def _dashed(v):
    """A missing value is "—" in v2, where v1 prints N/A."""
    if isinstance(v, str):
        return re.sub(r"\bN/A\b", "—", v)
    if isinstance(v, dict):
        return {k: _dashed(x) for k, x in v.items()}
    return [_dashed(x) for x in v] if isinstance(v, list) else v


def answer(ticker: str) -> dict:
    results = model.run(ticker, modules=MODULES, output="none", picker=False)["results"]
    f, modules = results["financials"], results["modules"]
    session = (f.get("market_meta") or {}).get("price_session")
    price, value = _fmt_price(f.get("current_price")), _fmt_usd(f.get("enterprise_value"))
    warnings = list(results["warnings"])
    if units := (f.get("statements_meta") or {}).get("non_usd_units"):
        warnings.append(f"This filer also tagged figures in {', '.join(units)}; only those served in dollars are used here.")
    sections = [
        _section("dcf", "DCF Valuation", modules.get("dcf"), lambda d: _dcf(d, session and _fmt_day(session))),
        _section("three_statement", "Three Statement Model", modules.get("three_statement"), _three),
        _section("comps", "Comps Analysis", modules.get("comps"), _comps),
        _section("credit", "Credit Capacity", modules.get("credit"), _credit),
        _section("sensitivity", "Sensitivity — WACC × Growth (Per Share)", modules.get("sensitivity"), lambda s: _grid(s, price)),
    ]
    return _dashed({
        "ok": True, "ticker": results["ticker"], "company": f.get("name") or results["ticker"],
        "sub": "Fin Research — Quick Remarks + Financial Model",
        "facts": [
            {"label": "Sector", "value": f.get("sector") or "N/A", "note": ""},
            {"label": "Price", "value": price, "note": f"close {_fmt_day(session)}" if session else ""},
            {"label": "Market Cap", "value": _fmt_usd(f.get("market_cap")), "note": ""},
            {"label": "EV", "value": value, "note": "cap + debt − cash, newest FY" if f.get("enterprise_value") is not None else ""}],
        "source": f["source"], "priced": f.get("current_price") is not None, "as_of": _fmt_day(session) if session else None,
        "filed": (f.get("statements_meta") or {}).get("newest_filed"),
        "warnings": warnings, "remarks": _remarks(results["quick_remarks"]), "sections": [s for s in sections if s is not None],
        "history": statement_history.history(results["ticker"]),
        "help": plain(HELP), "disclaimer": DISCLAIMER,
    })


def names() -> dict:
    """The names the Ticker box offers (v1 writes them into its page), with only the fields its filters read: the sector and
    industry stand in ``gics``, and a theme is its place in ``meta["themes"]``. Whole, 5,321 names were 2.6 MB (24 Dec 2026)."""
    picked = model.picker_payload("")
    themes = list(picked["meta"]["themes"])
    place = {theme: i for i, theme in enumerate(themes)}
    rows = [{"ticker": r["ticker"], "name": r["name"], "market_cap": r["market_cap"], "earnings_date": r["earnings_date"],
             "index": r["index"], "gics": r["gics"], "themes": [place[t] for t in r["theme_ids"]]} for r in picked["rows"]]
    return {"ok": True, "rows": rows, "themes": themes, "meta": picked["meta"]}
