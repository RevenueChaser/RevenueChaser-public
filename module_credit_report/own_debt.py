"""Our own count of the debt US registered funds hold, per listed company of avo's list (#1753).

From SEC N-PORT (the ownership serving table ``fund_debt_holding``, #1925, GLEIF parents since ownership 13),
drawn under TickerInside's AI-debt list on the Credit Report (#1753). The two are not joined row by row:
TickerInside's list names private financing vehicles, ours names listed companies (a vehicle counts when a GLEIF
parent names the company: the via-parent column).

Convertible is what a filer flagged Y (mandatory or contingent); NULL flags are "not flagged", never "straight".
Beside it stand the company's **total debt** and the funds' share of it. The total is the Fundamentals board's
reading, by the same precedence: the total the filing's own debt lines give, else the one its debt note states
(``debt.note``, asked only for a filer without the first). The two figures have two dates, so the balance sheet
nearest to the holdings is taken, its date is shown, and a share across more than :data:`FAR_DAYS` is marked. A
company with neither figure is a dash, never 0, and so is a total that its own balance sheet shows to be only a part
of the debt (:data:`LARGER_LINES`).

No provider is called; it reads through ``rcdata.needs`` and ``core.fundamentals_layer`` (the imports are inside the
functions, like ``ai_debt._rows``).
"""
from __future__ import annotations

import logging
from datetime import date

from revenuechaser.core.html_safe import esc
from revenuechaser.module_credit_report import ai_debt

logger = logging.getLogger(__name__)

TOP = 25   # rows open
ROWS = 100   # rows on the page; those after TOP are behind a click
FAR_DAYS = 100   # one quarter and some slack: a balance sheet further from the holdings than this is marked
MAX_DAYS = 400   # and one further than this (over a year) is no figure for these holdings
STATEMENTS = (3, 6)   # fiscal years and quarters read: enough to reach the holdings, not the boards' long history
#: Debt lines the fundamentals layer can leave out of its total. One of them above the total proves the total is a part:
#: GS's total is its secured long-term debt, beside all its borrowings under the first of these; DE's is its secured
#: debt, beside a larger ``debt_current`` (#2658).
#: ``debt_instrument_carrying_amount`` is left out: it is often the principal, a little above the same debt's book value.
LARGER_LINES = ("debt_combined_total", "notes_and_loans_payable", "unsecured_debt", "debt_current")
PARTIAL = "partial"


def _tickers(today: date) -> list[str]:
    from revenuechaser.rcdata import needs
    rows = needs.ask("identity.my_universe", as_of=today).rows
    return sorted({str(r.get("ticker") or "").strip().upper() for r in rows} - {""})


def _rows(today: date, tickers: list[str]) -> list[dict]:
    if not tickers:
        return []
    from revenuechaser.rcdata import needs
    return needs.ask("ownership.fund_debt", as_of=today, tickers=tickers).rows


def _records(tickers: list[str]) -> dict[str, tuple[list[dict], list[dict], dict]]:
    from revenuechaser.core import fundamentals_layer
    return fundamentals_layer.records_many(tickers, *STATEMENTS)


def _larger(rec: dict, total: float | None) -> float | None:
    """The largest debt line over 10 % above ``total`` on the same balance sheet (less is the notes' discount); any
    line above zero when the sheet has no total."""
    ends = rec.get("period_ends") or {}   # an annual record's fields can end on two days; a quarter's are one day's
    early = rec.get("preliminary") or []
    return max((rec[f] for f in LARGER_LINES if rec.get(f) is not None and ends.get(f) == ends.get("total_assets")
                and f not in early and rec[f] > (total or 0) * 1.1), default=None)


def total_debt(annual: list[dict], quarterly: list[dict], meta: dict, held_on: date) -> dict | None:
    """``{value, date, basis}`` (``filed`` or ``note``) of the company's total debt on the balance sheet nearest to
    ``held_on``, or None when no filed total and no usable debt note is held. On one date a filed total wins. A total
    that is only a part (:func:`_larger`) is passed over, and so is one of another sheet that a larger line shows to be
    a part as well: a sheet at least as far from the holdings when it is below that line, a nearer one only when it is
    closer to the partial total than to the line, for debt can be paid down (#2688). When none is left, ``value`` is
    None and ``basis`` is ``partial``."""
    from revenuechaser.module_fundamentals import debt   # here: the package loads the Fundamentals pipeline
    found = []
    for rec in annual:
        end = (rec.get("period_ends") or {}).get("total_assets")
        if not end:
            continue
        basis, value = debt.FILED, rec.get("total_debt")
        if value is None and (note := debt.note_debt(rec, meta.get("debt_note"))) is not None:
            basis, value = debt.NOTE, note
        found.append((end, basis, value, _larger(rec, value)))
    for rec in quarterly:
        value = None if "total_debt" in (rec.get("preliminary") or []) else rec.get("total_debt")
        found.append((rec["period"], debt.FILED, value, _larger(rec, value)))
    near = [(abs((date.fromisoformat(end) - held_on).days), basis != debt.FILED, end, basis, value, larger)
            for end, basis, value, larger in found]
    near = [f for f in near if f[0] <= MAX_DAYS and (f[4] is None or f[4] >= 0)]   # below zero is a filing fault
    if all(f[4] is None for f in near):
        return None
    parts = [f for f in near if f[5] is not None]

    def is_part(days: int, value: float) -> bool:
        return any(value * 1.1 < p[5] if p[0] <= days else p[4] is not None and value ** 2 <= p[4] * p[5]
                   for p in parts)
    whole = [f for f in near if f[4] is not None and f[5] is None and not is_part(f[0], f[4])]
    _, _, end, basis, value, _ = min(whole or parts, key=lambda f: f[:3])
    return {"value": value if whole else None, "date": date.fromisoformat(end), "basis": basis if whole else PARTIAL}


def _debts(rows: list[dict]) -> dict[str, dict | None] | None:
    """``{ticker: total_debt(...)}`` of the shown rows; None when the statements cannot be read."""
    try:
        held = _records([r["ticker"] for r in rows])
        return {r["ticker"]: total_debt(*held[r["ticker"]], r["period_to"]) if r["ticker"] in held else None
                for r in rows}
    except Exception as exc:  # noqa: BLE001 - unreadable statements cost the two columns, never the section
        logger.warning("credit report: total debt unreadable: %r", exc)
        return None


def payload(today: date | None = None) -> dict | None:
    """The newest N-PORT quarter of fund-held debt for the list, or None when the store serves no row; {} on failure."""
    today = today or date.today()
    try:
        tickers = _tickers(today)
        rows = _rows(today, tickers)
        if not rows:
            return None
        quarter = max(r["quarter"] for r in rows)
        prev_q = ai_debt.shift(quarter, 1)
        cur = sorted((r for r in rows if r["quarter"] == quarter),
                     key=lambda r: (-(r.get("value_usd") or 0), str(r.get("ticker") or "")))
        prev_rows = [r for r in rows if prev_q is not None and r.get("quarter") == prev_q]
        prev = {r["ticker"]: r.get("value_usd") for r in prev_rows} if prev_rows else None
        return {"quarter": quarter, "rows": cur[:ROWS], "more": max(0, len(cur) - ROWS),
                "companies": len(cur),
                "total": sum(r.get("value_usd") or 0 for r in cur),
                "prev_total": sum(v or 0 for v in prev.values()) if prev is not None else None,
                "convertible": sum(r.get("convertible_usd") or 0 for r in cur),
                "via_parent": sum(r.get("via_parent_usd") or 0 for r in cur),
                "period_from": min(r["period_from"] for r in cur),
                "period_to": max(r["period_to"] for r in cur),
                "prev": prev, "debts": _debts(cur[:ROWS])}
    except Exception as exc:  # noqa: BLE001 - an unreadable answer is the section's message, never the page's
        logger.warning("credit report: own debt rows unreadable: %r", exc)
        return {}


def _tiles(p: dict) -> str:
    total = p["total"]
    q = ai_debt.change(total, p["prev_total"])[0] if p["prev_total"] else "—"
    tiles = [("Held by US funds", ai_debt.money(total), f"{q} q/q"),
             ("Convertible (flagged)", ai_debt.money(p["convertible"]), ""),
             ("Via a parent", ai_debt.money(p["via_parent"]), ""),
             ("Companies", str(p["companies"]), "")]
    return '<div class="ad-tiles">' + "".join(
        f'<div class="ad-tile"><div class="k">{esc(a)}</div><div class="ad-v">{esc(b)}</div>'
        f'<div class="k">{esc(c)}</div></div>'
        for a, b, c in tiles) + "</div>"


def _debt_cells(r: dict, d: dict | None, read: bool) -> str:
    """The total debt and the funds' share of it; a dash for a company with no figure. ``read`` is False when the
    statements could not be read, so the dash does not blame the filings."""
    if d is None:
        why = "no total in its filings or its debt note" if read else "the statements could not be read"
        return (f'<td data-h="Total debt" title="{why}">—</td>'
                '<td data-h="Funds\' share">—</td>')
    if d["value"] is None:
        return ('<td data-h="Total debt" title="its filing shows a larger debt line than the total we read"><span>—'
                f'<span class="ad-d ad-warn">{esc(d["date"])} · only a part</span></span></td>'
                '<td data-h="Funds\' share">—</td>')
    note = " · note" if d["basis"] == "note" else ""
    total = (f'<td data-h="Total debt"><span>{esc(ai_debt.money(d["value"]))}'
             f'<span class="k ad-d">{esc(d["date"])}{note}</span></span></td>')
    if not d["value"] or r.get("value_usd") is None:
        return f'{total}<td data-h="Funds\' share">—</td>'
    pct = r["value_usd"] / d["value"] * 100
    text = "<1%" if 0 < abs(pct) <= 0.5 else ">100%" if 100 < pct <= 100.5 else f"{pct:.0f}%"
    days = abs((r["period_to"] - d["date"]).days)
    why = [f"{days} days apart"] if days > FAR_DAYS else []
    if pct > 100:
        why.append("above the total")
    if not why:
        return f'{total}<td data-h="Funds\' share">{esc(text)}</td>'
    return (f'{total}<td data-h="Funds\' share"><span><span class="ad-part">{esc(text)}</span>'
            f'<span class="ad-d ad-warn">{esc(" · ".join(why))}</span></span></td>')


def _table(p: dict) -> str:
    rows = []
    debts = p.get("debts") or {}
    for r in p["rows"]:
        ticker, v = r["ticker"], r.get("value_usd")
        if p["prev"] is not None:
            delta, cls = ai_debt.change(v, p["prev"].get(ticker))
        else:
            delta, cls = "—", "k"
        conv, via = r.get("convertible_usd"), r.get("via_parent_usd")
        conv_txt = esc(ai_debt.money(conv)) if conv is not None and conv >= 0.5e6 else "—"
        via_txt = esc(ai_debt.money(via)) if via is not None and via >= 0.5e6 else "—"
        funds = r.get("funds")
        rows.append(
            f'<tr><td class="l" data-h="Ticker"><b>{esc(ticker)}</b></td>'
            f'<td data-h="Held · q/q"><span>{esc(ai_debt.money(v))}'
            f'<span class="{cls} ad-d">{esc(delta)}</span></span></td>'
            f'{_debt_cells(r, debts.get(ticker), p.get("debts") is not None)}'
            f'<td data-h="Convertible (flagged)">{conv_txt}</td>'
            f'<td data-h="Via a parent">{via_txt}</td>'
            f'<td class="r" data-h="Funds">{esc(funds if funds is not None else "—")}</td></tr>')
    head = ('<table class="ad-t"><thead><tr><th class="l">Ticker</th><th>Held · q/q</th>'
            "<th>Total debt</th><th>Funds' share</th>"
            '<th>Convertible (flagged)</th><th>Via a parent</th><th class="r">Funds</th></tr></thead>')
    html = f'{head}<tbody>{"".join(rows[:TOP])}</tbody></table>'
    if len(rows) > TOP:
        html += (f'<details class="ad-more"><summary>Show {len(rows) - TOP} more, by value held</summary>'
                 f'{head}<tbody>{"".join(rows[TOP:])}</tbody></table></details>')
    return html


def render(p: dict | None) -> str:
    """The section's HTML; an explicit empty state when the ownership store serves no row for the list."""
    head = "<h2>Fund-held debt of listed companies</h2>"
    if p is None:
        return (f'<section class="ad od">{head}<div class="cr-wait">Not built yet: the ownership store serves '
                'no fund_debt_holding row for the list.</div></section>')
    try:
        if p == {}:
            raise KeyError("quarter")
        body = (f'<div class="k">Our own count from SEC N-PORT · quarter {esc(p["quarter"])} · holdings '
                f'{esc(p["period_from"])} – {esc(p["period_to"])} · {esc(p["companies"])} companies of the list</div>'
                f'{_tiles(p)}{_table(p)}'
                + ('<div class="cr-wait">Total debt could not be read from the fundamentals store.</div>'
                   if p.get("debts") is None else "")
                + (f'<div class="k">and {esc(p["more"])} more companies of the list with fund-held debt</div>'
                   if p["more"] > 0 else "")
                + '<div class="k ad-src">Registered funds only (SEC N-PORT), each fund\'s newest report of the '
                'quarter; a company counts its own issues and, through GLEIF, its subsidiaries\' (via a parent). '
                '"Convertible" is what the filer flagged; unflagged debt is not called straight. '
                'Total debt is the company\'s own, on the balance sheet nearest to the holdings: the sum of its filed '
                'debt lines, or its debt note where marked "note"; "—" is no figure, not zero; "only a part" is a filing whose '
                'larger debt line shows that the total we read is not the whole. The funds\' share sets '
                'market value against book value, so it can pass 100% (a convertible can trade far above its book value), '
                f'and is marked when the two dates are over {FAR_DAYS} days apart.</div>')
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        logger.warning("credit report: own debt section not drawn: %r", exc)
        return (f'<section class="ad od">{head}<div class="cr-wait">The stored rows could not be drawn '
                f'({esc(type(exc).__name__)}).</div></section>')
    return f'<section class="ad od">{head}{body}</section>'
