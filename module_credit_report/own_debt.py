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
company with neither figure is a dash, never 0.

No provider is called; it reads through ``rcdata.needs`` and ``core.fundamentals_layer`` (the imports are inside the
functions, like ``ai_debt._rows``).
"""
from __future__ import annotations

import logging
from datetime import date

from revenuechaser.core.html_safe import esc
from revenuechaser.module_credit_report import ai_debt

logger = logging.getLogger(__name__)

TOP = 25   # rows shown
FAR_DAYS = 100   # one quarter and some slack: a balance sheet further from the holdings than this is marked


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
    return fundamentals_layer.records_many(tickers)


def total_debt(annual: list[dict], quarterly: list[dict], meta: dict, held_on: date) -> dict | None:
    """``{value, date, basis}`` (``filed`` or ``note``) of the company's total debt on the balance sheet nearest to
    ``held_on``, or None when no filed total and no usable debt note is held. On one date a filed total wins."""
    from revenuechaser.module_fundamentals import debt   # here: the package loads the Fundamentals pipeline
    found = []
    for rec in annual:
        end = (rec.get("period_ends") or {}).get("total_assets")
        if not end:
            continue
        if rec.get("total_debt") is not None:
            found.append((end, debt.FILED, rec["total_debt"]))
        elif (note := debt.note_debt(rec, meta.get("debt_note"))) is not None:
            found.append((end, debt.NOTE, note))
    found += [(rec["period"], debt.FILED, rec["total_debt"]) for rec in quarterly
              if rec.get("total_debt") is not None and "total_debt" not in (rec.get("preliminary") or [])]
    if not found:
        return None
    end, basis, value = min(found, key=lambda f: (abs((date.fromisoformat(f[0]) - held_on).days), f[1] != debt.FILED))
    return {"value": value, "date": date.fromisoformat(end), "basis": basis}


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
        return {"quarter": quarter, "rows": cur[:TOP], "more": max(0, len(cur) - TOP),
                "companies": len(cur),
                "total": sum(r.get("value_usd") or 0 for r in cur),
                "prev_total": sum(v or 0 for v in prev.values()) if prev is not None else None,
                "convertible": sum(r.get("convertible_usd") or 0 for r in cur),
                "via_parent": sum(r.get("via_parent_usd") or 0 for r in cur),
                "period_from": min(r["period_from"] for r in cur),
                "period_to": max(r["period_to"] for r in cur),
                "prev": prev, "debts": _debts(cur[:TOP])}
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


def _debt_cells(r: dict, d: dict | None) -> str:
    """The total debt and the funds' share of it; a dash for a company with no figure."""
    if d is None:
        return ('<td data-h="Total debt" title="no total in its filings or its debt note">—</td>'
                '<td data-h="Funds\' share">—</td>')
    note = " · note" if d["basis"] == "note" else ""
    total = (f'<td data-h="Total debt"><span>{esc(ai_debt.money(d["value"]))}'
             f'<span class="k ad-d">{esc(d["date"])}{note}</span></span></td>')
    if not d["value"] or r.get("value_usd") is None:
        return f'{total}<td data-h="Funds\' share">—</td>'
    pct = r["value_usd"] / d["value"] * 100
    text = "<1%" if 0 < pct < 0.5 else f"{pct:.0f}%"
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
            f'{_debt_cells(r, debts.get(ticker))}'
            f'<td data-h="Convertible (flagged)">{conv_txt}</td>'
            f'<td data-h="Via a parent">{via_txt}</td>'
            f'<td class="r" data-h="Funds">{esc(funds if funds is not None else "—")}</td></tr>')
    return ('<table class="ad-t"><thead><tr><th class="l">Ticker</th><th>Held · q/q</th>'
            "<th>Total debt</th><th>Funds' share</th>"
            '<th>Convertible (flagged)</th><th>Via a parent</th><th class="r">Funds</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>')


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
                'debt lines, or its debt note where marked "note"; "—" is no figure, not zero. The funds\' share sets '
                f'market value against book value and is marked when the two dates are over {FAR_DAYS} days apart.</div>')
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        logger.warning("credit report: own debt section not drawn: %r", exc)
        return (f'<section class="ad od">{head}<div class="cr-wait">The stored rows could not be drawn '
                f'({esc(type(exc).__name__)}).</div></section>')
    return f'<section class="ad od">{head}{body}</section>'
