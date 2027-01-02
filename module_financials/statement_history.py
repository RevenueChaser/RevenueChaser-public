"""The stored statements of one company as charts (#3543): eight fiscal years and sixteen quarters, as the SEC filings have
them, for v2's Financials. Everything is cut from ``core/fundamentals_layer.records``; nothing is modelled, fetched or written.

``history`` gives ``{annual, quarterly}``, each None or ``{labels, lead, charts, bridge, notes}``:

* ``charts``: ``{key, title, unit: usd | pct, mark: bars | line, series: [{name, values}], method}``. A period that is not
  stored is a gap, never a zero, and a line no period has is left out and named in ``notes``.
* ``bridge``: the newest period from its revenue down to its net income, ``{title, zero, rows: [{label, text, share, from, to,
  whole}]}``; ``from``, ``to`` and ``zero`` are places between 0 and 1 on one scale.
"""
from __future__ import annotations

from datetime import date

from revenuechaser.core import fiscal_year, fundamentals_layer
from revenuechaser.core.config import to_float

from .reporting.html_builder import _fmt_pct, _fmt_usd

FIGURES = ("revenue", "gross_profit", "ebit", "net_income", "operating_cash_flow", "capex", "share_repurchases")
#: A bank tags its top line with a tag of its own (#450).
BANK_REVENUE = "revenue_net_of_interest_expense"
QUARTER_DAYS = 91.3


def _figures(rec: dict) -> dict:
    return {f: to_float(rec.get(f)) for f in FIGURES}


def _annual(records: list[dict]) -> list[tuple[str, dict]]:
    """``(label, figures)`` of each fiscal year up to the newest with a revenue; a missing year keeps its place."""
    newest = fiscal_year.anchor(records)
    out = []
    for i, rec in enumerate(records[:0 if newest is None else newest + 1]):
        # A year of 52 weeks can end in the next calendar year, so two keys two apart can be one year apart (#247).
        if i and fiscal_year.prior(records, i) != i - 1 and None not in (years := (fiscal_year.fy(records[i - 1]), fiscal_year.fy(rec))):
            out += [("—", {})] * max(0, years[1] - years[0] - 1)
        out.append((f"FY{rec.get('fiscal_year')}", _figures(rec)))
    return out


def _quarterly(records: list[dict]) -> tuple[list[tuple[str, dict]], list[str]]:
    """The same of each quarter, by the month it ended in, and the labels of those not yet in a 10-Q."""
    out, early, before = [], [], None
    for rec in records:
        held = _figures(rec)
        if all(v is None for v in held.values()):
            continue
        end = date.fromisoformat(rec["period"])
        if before is not None:
            out += [("—", {})] * max(0, round((end - before).days / QUARTER_DAYS) - 1)
        label = f"{end:%b %Y}"
        out.append((label, held))
        if set(rec.get("preliminary") or ()) & set(FIGURES):
            early.append(label)
        before = end
    return out, early


def _ratio(over, under):
    return None if over is None or under is None or under <= 0 else round(100 * over / under, 2)


def _charts(figures: list[dict], of: str) -> tuple[list[dict], list[str]]:
    """The four charts, and the names of the lines no period has."""
    def line(f):
        return [p.get(f) for p in figures]

    free = [None if p.get("operating_cash_flow") is None or p.get("capex") is None else p["operating_cash_flow"] - p["capex"] for p in figures]
    gross = [None if (m := fiscal_year.gross_margin(p)[0]) is None else round(100 * m, 2) for p in figures]
    drawn = [
        ("income", "Revenue and net income", "usd", "bars", (("Revenue", line("revenue")), ("Net income", line("net_income"))),
         f"Revenue and net income of each {of}, as filed."),
        ("margins", "Margins", "pct", "line", (("Gross margin", gross), ("Operating margin", [_ratio(p.get("ebit"), p.get("revenue")) for p in figures]),
                                               ("Net margin", [_ratio(p.get("net_income"), p.get("revenue")) for p in figures])),
         "Gross profit, operating income and net income, each as a share of revenue."),
        ("cash", "Cash made", "usd", "bars", (("Operating cash flow", line("operating_cash_flow")), ("Free cash flow", free)),
         "Free cash flow is the operating cash flow less capital spending."),
        ("spent", "Cash spent", "usd", "bars", (("Capital spending", line("capex")), ("Share buybacks", line("share_repurchases"))),
         "Dividends are not in the store, so they are not here."),
    ]
    charts, missing = [], []
    for key, title, unit, mark, series, method in drawn:
        held = [{"name": name, "values": values} for name, values in series if any(v is not None for v in values)]
        missing += [name.lower() for name, values in series if all(v is None for v in values)]
        if held:
            charts.append({"key": key, "title": title, "unit": unit, "mark": mark, "series": held, "method": method})
    return charts, missing


#: What stands between two stored lines of the income statement.
BETWEEN = {("revenue", "gross_profit"): "Cost of revenue", ("gross_profit", "ebit"): "Operating expenses", ("revenue", "ebit"): "All operating costs",
           ("ebit", "net_income"): "Interest, tax and other", ("gross_profit", "net_income"): "All other costs", ("revenue", "net_income"): "All costs"}
TOTALS = {"revenue": "Revenue", "gross_profit": "Gross profit", "ebit": "Operating income", "net_income": "Net income"}


def _bridge(periods: list[tuple[str, dict]]) -> dict | None:
    label, p = next(((name, p) for name, p in reversed(periods) if p.get("revenue") is not None and p.get("net_income") is not None), ("", {}))
    if not p or p["revenue"] <= 0:
        return None
    stops = [f for f in TOTALS if p[f] is not None]
    low, high = min(0.0, *(p[f] for f in stops)), max(p[f] for f in stops)

    def at(v):
        return round((v - low) / (high - low), 4)

    def row(name, value, start, end, whole):
        return {"label": name, "text": _fmt_usd(value), "share": _fmt_pct(value / p["revenue"]), "from": at(start), "to": at(end), "whole": whole}

    rows = []
    for before, f in zip((None, *stops), stops):
        if before is not None:
            rows.append(row(BETWEEN[before, f], p[f] - p[before], p[before], p[f], False))
        rows.append(row(TOTALS[f], p[f], 0.0, p[f], True))
    return {"title": f"From revenue to net income, {label}", "zero": at(0.0), "rows": rows}


def _lead(periods: list[tuple[str, dict]], back: int, than: str) -> str | None:
    """The newest revenue in a sentence, against the one ``back`` places before it."""
    i = next((i for i in range(len(periods) - 1, -1, -1) if periods[i][1].get("revenue") is not None), None)
    if i is None:
        return None
    label, p = periods[i]
    said = f"{label}: revenue {_fmt_usd(p['revenue'])}"
    grown = fiscal_year.growth(p["revenue"], periods[i - back][1].get("revenue"))[0] if i >= back else None
    if grown is not None:
        said += f", {'down' if grown < 0 else 'up'} {_fmt_pct(abs(grown))} on {than}"
    if p.get("net_income") is not None:
        said += f"; net {'loss' if p['net_income'] < 0 else 'income'} {_fmt_usd(abs(p['net_income']))}"
    return said + "."


def _view(periods: list[tuple[str, dict]], of: str, back: int, than: str, notes: list[str]) -> dict | None:
    if not periods:
        return None
    charts, missing = _charts([p for _, p in periods], of)
    if not charts:
        return None
    if missing:
        notes = [*notes, f"Not in the stored filings: {', '.join(missing)}."]
    return {"labels": [label for label, _ in periods], "lead": _lead(periods, back, than), "charts": charts, "bridge": _bridge(periods), "notes": notes}


def history(ticker: str) -> dict:
    annual, quarterly, _meta = fundamentals_layer.records(ticker)
    bank = any(r.get(BANK_REVENUE) is not None for r in annual) and not any(r.get("revenue") is not None for r in annual)
    if bank:
        annual, quarterly = ([{**r, "revenue": r.get(BANK_REVENUE)} for r in records] for records in (annual, quarterly))
    quarters, early = _quarterly(quarterly)
    line = ["Revenue is the bank's own line: revenue net of interest expense."] if bank else []
    release = [f"{' and '.join(early)}: from the earnings release, ahead of the 10-Q."] if early else []
    return {"annual": _view(_annual(annual), "fiscal year", 1, "the year before", line),
            "quarterly": _view(quarters, "quarter", 4, "the same quarter a year before", line + release)}
