"""Our own count of the debt US registered funds hold, per listed company of avo's list (#1753).

From SEC N-PORT (the ownership serving table ``fund_debt_holding``, #1925, GLEIF parents since ownership 13),
drawn under TickerInside's AI-debt list on the Credit Report (#1753). The two are not joined row by row:
TickerInside's list names private financing vehicles, ours names listed companies (a vehicle counts when a GLEIF
parent names the company: the via-parent column).

Convertible is what a filer flagged Y (mandatory or contingent); NULL flags are "not flagged", never "straight".
No provider is called; it reads through ``rcdata.needs`` only (the import is inside the functions, like
``ai_debt._rows``).
"""
from __future__ import annotations

import logging
from datetime import date

from revenuechaser.core.html_safe import esc
from revenuechaser.module_credit_report import ai_debt

logger = logging.getLogger(__name__)

TOP = 25   # rows shown


def _tickers(today: date) -> list[str]:
    from revenuechaser.rcdata import needs
    rows = needs.ask("identity.my_universe", as_of=today).rows
    return sorted({str(r.get("ticker") or "").strip().upper() for r in rows} - {""})


def _rows(today: date, tickers: list[str]) -> list[dict]:
    if not tickers:
        return []
    from revenuechaser.rcdata import needs
    return needs.ask("ownership.fund_debt", as_of=today, tickers=tickers).rows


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
                "prev": prev}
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


def _table(p: dict) -> str:
    rows = []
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
            f'<td data-h="Convertible (flagged)">{conv_txt}</td>'
            f'<td data-h="Via a parent">{via_txt}</td>'
            f'<td class="r" data-h="Funds">{esc(funds if funds is not None else "—")}</td></tr>')
    return ('<table class="ad-t"><thead><tr><th class="l">Ticker</th><th>Held · q/q</th>'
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
                + (f'<div class="k">and {esc(p["more"])} more companies of the list with fund-held debt</div>'
                   if p["more"] > 0 else "")
                + '<div class="k ad-src">Registered funds only (SEC N-PORT), each fund\'s newest report of the '
                'quarter; a company counts its own issues and, through GLEIF, its subsidiaries\' (via a parent). '
                '"Convertible" is what the filer flagged; unflagged debt is not called straight.</div>')
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        logger.warning("credit report: own debt section not drawn: %r", exc)
        return (f'<section class="ad od">{head}<div class="cr-wait">The stored rows could not be drawn '
                f'({esc(type(exc).__name__)}).</div></section>')
    return f'<section class="ad od">{head}{body}</section>'
