"""AI infrastructure debt held by US registered funds (#1753): TickerInside's file, drawn on Credit Report.

TickerInside publishes, from SEC Form N-PORT, the loans, notes and asset-backed securities of the companies that
build or rent AI compute and data centers, as US registered funds hold them. The builder fetches its two files
(``tickerinside/ai_debt``, ``rcdata/build/tickerinside_ai_debt.py``) and serves them as the market store's
``ai_debt``; this board only reads them, through ``market.ai_debt`` (avo, 7 Dec 2026: "Builder fetches, board only
reads"), with the market's high-yield and investment-grade spreads (``market.series``). No provider is called here.
The owner's rule F34 (7 Dec 2026) keeps what is read from TickerInside internal: this public repository holds the
code only, and its tests invented numbers.

Straight and convertible debt are TickerInside's split (``convertible_share``), not our own N-PORT flags: ours are
NULL on 99.5 % of debt rows (issue 1753, 6 Dec 2026), so they cannot say "straight".
"""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta

from revenuechaser.core.html_safe import esc

logger = logging.getLogger(__name__)

PAGE = "https://tickerinside.com/ai-infrastructure-debt/"
#: The kinds TickerInside sorts the borrowers into, in the order the page draws them, with their chart colour.
KINDS = {"gpu": ("GPU cloud", "var(--c1)"), "campus": ("Campus", "var(--c4)"),
         "miner": ("Ex-miner", "var(--c2)"), "dc": ("Data center", "var(--c6)")}
SPREADS = (("BAMLH0A0HYM2", "HY OAS"), ("BAMLC0A0CM", "IG OAS"))
BARS = 12        # data sets in the trend chart
YEAR_DAYS = 366  # the spread's range window


def _rows(today: date) -> list[dict]:
    from revenuechaser.rcdata import needs
    return needs.ask("market.ai_debt", as_of=today).rows


def sets_of(rows: list[dict]) -> dict[str, dict]:
    """The served rows as one object a data set, in the shape the page draws: ``value_usd``, ``funds``,
    ``periods_ended``, ``borrower_kinds``, ``borrowers`` (and ``source``, ``snapshot`` or ``history``)."""
    out: dict[str, dict] = {}
    for r in rows:
        s = out.setdefault(r["dataset"], {"dataset": r["dataset"], "borrower_kinds": [], "borrowers": []})
        # a set is read whole when any of its rows is a snapshot row, not only its total row (#2254 BC-CRED-M2)
        if r.get("source") is not None and s.get("source") != "snapshot":
            s["source"] = r["source"]
        if r["row_kind"] == "total":
            s.update(value_usd=r["value_usd"], funds=r["funds"],
                     periods_ended=[p for p in (r["periods_ended"] or "").split(",") if p])
        elif r["row_kind"] == "kind":
            s["borrower_kinds"].append({"borrower_kind_key": r["kind_key"], "borrowers": r["borrowers"],
                                        "value_usd": r["value_usd"], "convertible_share": r["convertible_share"],
                                        "typical_rate": r["typical_rate"]})
        elif r["row_kind"] == "borrower":
            s["borrowers"].append({"borrower": r["name"], "slug": r["row_key"], "borrower_kind_key": r["kind_key"],
                                   "value_usd": r["value_usd"], "convertible_share": r["convertible_share"],
                                   "funds": r["funds"], "typical_rate": r["typical_rate"]})
    return out


def _spread(series_id: str, today: date) -> dict | None:
    """Newest close and its one-year low and high, from the market store; None when it holds none."""
    from revenuechaser.rcdata import needs
    try:
        ans = needs.ask("market.series", as_of=today, series_ids=[series_id],
                        start=today - timedelta(days=YEAR_DAYS), end=today)
        obs = {}
        for r in ans.rows:
            v = r.get("value") if r.get("value") is not None else r.get("close")
            if r.get("series_id") == series_id and v is not None and r.get("obs_date") is not None:
                obs[r["obs_date"]] = float(v)
    except Exception as exc:  # noqa: BLE001 - a spread that cannot be read is a dash, never the page
        logger.warning("credit report: %s unread: %s", series_id, exc)
        return None
    if not obs:
        return None
    last = max(obs)
    return {"value": obs[last], "date": last, "low": min(obs.values()), "high": max(obs.values())}


def payload(today: date | None = None) -> dict | None:
    """The newest data set read whole, the earlier sets for the trend and the q/q and y/y, and the two spreads;
    None when the builder serves no data set yet, ``{}`` when what it serves cannot be read."""
    today = today or date.today()
    try:
        by_label = sets_of(_rows(today))
        whole = [k for k, s in by_label.items() if s.get("source") == "snapshot"]
        if not whole:
            return None
        snap = by_label[max(whole)]
    except Exception as exc:  # noqa: BLE001 - an unreadable answer is the section's message, never the page's
        logger.warning("credit report: AI debt rows unreadable: %r", exc)
        return {}
    prev_set, year_set = by_label.get(shift(snap["dataset"], 1)), by_label.get(shift(snap["dataset"], 4))
    return {"snapshot": snap,
            "sets": [by_label[k] for k in sorted(by_label) if k <= snap["dataset"]][-BARS:],
            # None (no data set a quarter back) is "—" on every row; a slug missing from a held set is "new"
            "prev": {b["slug"]: b["value_usd"] for b in prev_set["borrowers"]} if prev_set else None,
            "prev_total": (prev_set or {}).get("value_usd"), "year_total": (year_set or {}).get("value_usd"),
            "spreads": {sid: _spread(sid, today) for sid, _ in SPREADS}}


def shift(dataset: str, quarters: int) -> str | None:
    """The data set ``quarters`` before ``dataset`` (``2026q3`` -> ``2025q3`` for 4); None for another label."""
    m = re.fullmatch(r"(\d{4})q([1-4])", dataset) if isinstance(dataset, str) else None
    if m is None:            # "2026q5" or "2026-q3" is not a label: never arithmetic on it (#2254 F2)
        return None
    year, q = int(m[1]), int(m[2])
    n = year * 4 + q - 1 - quarters
    return f"{n // 4}q{n % 4 + 1}"


def money(v: float | None) -> str:
    if v is None:
        return "—"
    if v == 0:
        return "$0"                      # none at all is not "<$1M" (outside review of PR #2478)
    if abs(v) < 0.5e6:
        return "<$1M"                    # never "$0M" for a holding that is there
    # the branch is read on the rounded millions: 999.6M is "$1.00B", never "$1000M" (#2254 F1)
    return f"${v / 1e9:.2f}B" if abs(round(v / 1e6)) >= 1000 else f"${v / 1e6:.0f}M"


def change(cur: float | None, before: float | None) -> tuple[str, str]:
    """``(text, class)`` of the change from ``before``: "new" with no earlier value, "0%" under half a percent."""
    if cur is None or not before:
        return "new", "k"
    r = round((cur / before - 1) * 100)
    return ("0%", "k") if r == 0 else (f"{r:+d}%", "pos" if r > 0 else "neg")


def tiles_of(p: dict) -> list[tuple[str, str, str]]:
    """The four tiles as words: label, value, line under it. v1 draws them below, v2 reads them (``v2.py``)."""
    snap = p["snapshot"]
    total = snap["value_usd"]
    # a borrower with no convertible share is left out of the convertible total and its base, never counted as 0 (F8)
    known = [b for b in snap["borrowers"] if b.get("convertible_share") is not None]
    conv, base = sum(b["value_usd"] * b["convertible_share"] for b in known), sum(b["value_usd"] for b in known)
    q = change(total, p["prev_total"])[0] if p["prev_total"] else "—"
    y = change(total, p["year_total"])[0] if p["year_total"] else "—"
    sp = []
    for sid, _label in SPREADS:
        s = p["spreads"].get(sid)
        sp.append(f'{s["value"]:.2f}%' if s else "—")
    hy = p["spreads"].get(SPREADS[0][0])
    hy_note = f'{hy["date"]} · 1y {hy["low"]:.2f}–{hy["high"]:.2f}%' if hy else "not in the market store"
    return [("Held by US funds", money(total), f"{q} q/q · {y} y/y"),
            ("Funds · borrowers", f'{snap.get("funds") or 0:,} · {len(snap["borrowers"])}', f'data set {snap["dataset"]}'),
            # no share known is a dash, not "<$1M"; a partial base says how many borrowers it covers (F8)
            ("Convertible", money(conv) if known else "—",
             (f"{conv / base * 100:.1f}% of held" + ("" if len(known) == len(snap["borrowers"]) else
                                                    f" ({len(known)} with a split)")) if base else "—"),
            ("HY OAS · IG OAS", " · ".join(sp), hy_note)]


def _tiles(p: dict) -> str:
    return '<div class="ad-tiles">' + "".join(
        f'<div class="ad-tile"><div class="k">{esc(a)}</div><div class="ad-v">{esc(b)}</div><div class="k">{esc(c)}</div></div>'
        for a, b, c in tiles_of(p)) + "</div>"


#: The kinds from the base of a bar up: the largest, oldest kind first.
STACK = ("dc", "miner", "campus", "gpu")


def bar_of(s: dict) -> dict:
    """One data set's bar: its label, the value of each kind in :data:`STACK`'s order, and its total."""
    by_kind = {k.get("borrower_kind_key"): k.get("value_usd") or 0 for k in s.get("borrower_kinds") or []}
    return {"label": str(s["dataset"])[2:], "values": [by_kind.get(key, 0) for key in STACK],
            "total": s.get("value_usd")}


def _chart(sets: list[dict]) -> str:
    """Stacked bars, one per data set, by kind; one y axis, the first and last totals written on the bars."""
    if not sets:
        return ""
    w, h, top = 900, 160, 22   # wide box: the chart stays short at desktop widths
    peak = max(s.get("value_usd") or 0 for s in sets) or 1
    bw = w / len(sets)
    out = []
    for i, s in enumerate(sets):
        y = float(h)
        words = bar_of(s)
        for key, value in zip(STACK, words["values"]):
            bar = value / peak * (h - top)
            if bar > 0:
                out.append(f'<rect x="{i * bw + 4:.1f}" y="{y - bar:.1f}" width="{bw - 8:.1f}" height="{bar:.1f}" '
                           f'style="fill:{KINDS[key][1]}"/>')
                y -= bar
        out.append(f'<text x="{i * bw + bw / 2:.1f}" y="{h + 14}" text-anchor="middle">{esc(words["label"])}</text>')
        if i in (0, len(sets) - 1):
            out.append(f'<text x="{i * bw + bw / 2:.1f}" y="{y - 4:.1f}" text-anchor="middle">'
                       f'{esc(money(words["total"]))}</text>')
    legend = "".join(f'<span><i style="background:{c}"></i>{esc(n)}</span>' for n, c in KINDS.values())
    return (f'<div class="ad-leg">{legend}</div><svg class="ad-chart" viewBox="0 -4 {w} {h + 22}" '
            f'role="img" aria-label="Held by data set and kind">{"".join(out)}</svg>')


def kinds_of(snap: dict) -> list[tuple[str, str, str]]:
    """The four kind cards as words: name and borrowers, value, line under it."""
    by = {k.get("borrower_kind_key"): k for k in snap.get("borrower_kinds") or []}
    out = []
    for key, (name, _c) in KINDS.items():
        k = by.get(key) or {}
        rate = f'{k["typical_rate"]:.1f}%' if k.get("typical_rate") is not None else "—"
        conv = f'{k["convertible_share"] * 100:.0f}%' if k.get("convertible_share") is not None else "—"
        count = k.get("borrowers", "—")   # a kind with no count says nothing, a missing kind is a dash
        out.append((f'{name} · {"" if count is None else count}', money(k.get("value_usd")), f"conv {conv} · rate {rate}"))
    return out


def _kinds(snap: dict) -> str:
    return '<div class="ad-kinds">' + "".join(
        f'<div class="ad-kind"><div class="k">{esc(a)}</div><div class="ad-v2">{esc(b)}</div>'
        f'<div class="k">{esc(c)}</div></div>' for a, b, c in kinds_of(snap)) + "</div>"


def rows_of(p: dict) -> list[dict]:
    """The borrowers as words, the largest first; ``tone`` is the colour class of the change."""
    rows = []
    for b in sorted(p["snapshot"]["borrowers"], key=lambda b: -b["value_usd"]):
        v, share = b["value_usd"], b.get("convertible_share")
        conv = None if share is None else v * share   # no share: the split is unknown, "—" on both sides (F8)
        delta, cls = change(v, p["prev"].get(b["slug"])) if p["prev"] is not None else ("—", "k")
        full = str(b.get("borrower") or b["slug"])
        name, _, rest = full.partition(" (")
        rate = f'{b["typical_rate"]:.2f}%' if b.get("typical_rate") is not None else "—"
        kind = KINDS.get(b.get("borrower_kind_key"), (str(b.get("borrower_kind") or "—"),))[0]
        rows.append({"name": name, "of": rest.rstrip(")"), "kind": kind, "held": money(v), "change": delta, "tone": cls,
                     "straight": money(v - conv) if conv is not None and v - conv >= 0.5e6 else "—",
                     "convertible": money(conv) if conv is not None and conv >= 0.5e6 else "—",
                     "funds": str(b["funds"]) if b.get("funds") is not None else "—", "rate": rate})
    return rows


def _table(p: dict) -> str:
    rows = [
        f'<tr><td class="l" data-h="Borrower"><b>{esc(r["name"])}</b><div class="k">{esc(r["of"]) or "&nbsp;"}</div></td>'
        f'<td data-h="Kind">{esc(r["kind"])}</td>'
        f'<td data-h="Held · q/q"><span>{esc(r["held"])}<span class="{r["tone"]} ad-d">{esc(r["change"])}</span></span></td>'
        f'<td data-h="Straight">{esc(r["straight"])}</td>'
        f'<td data-h="Convertible">{esc(r["convertible"])}</td>'
        f'<td data-h="Funds">{esc(r["funds"])}</td>'
        f'<td class="r" data-h="Typical rate">{esc(r["rate"])}</td></tr>' for r in rows_of(p)]
    return ('<table class="ad-t"><thead><tr><th class="l">Borrower</th><th>Kind</th><th>Held · q/q</th>'
            '<th>Straight</th><th>Convertible</th><th>Funds</th><th class="r">Typical rate</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>')


TITLE = "AI infrastructure debt"
NOT_BUILT = "Not built yet: the builder's tickerinside/ai_debt has served no data set."
#: The words round the link to TickerInside, whose licence asks for both the link and its own name.
SOURCE = ("Registered funds only (SEC N-PORT); business development companies, banks, insurers and private funds are "
          "not in it. Borrower list and values: ", ", CC BY 4.0. q/q compares two N-PORT data sets.")


def not_drawn(exc: Exception) -> str:
    return f"The stored file could not be drawn ({type(exc).__name__})."


def line_of(snap: dict) -> str:
    """The line under the section's title."""
    periods = " – ".join(str(d) for d in (snap.get("periods_ended") or [])[:2])
    return (f'What US registered funds hold · data set {snap["dataset"]}'
            f'{" · holdings " + periods if periods else ""}')


def render(p: dict | None) -> str:
    """The section's HTML; an explicit empty state before the first Fetch has read the file."""
    head = f'<h2>{TITLE}</h2>'
    if p is None:
        return f'<section class="ad">{head}<div class="cr-wait">{NOT_BUILT}</div></section>'
    try:
        snap = p["snapshot"]
        body = (f'<div class="k">{esc(line_of(snap))}</div>'
                f'{_tiles(p)}{_chart(p["sets"])}{_kinds(snap)}{_table(p)}')
    except (KeyError, TypeError, ValueError, AttributeError, ZeroDivisionError) as exc:
        # a file of an unforeseen shape costs this section, never the weekly report above it
        logger.warning("credit report: AI debt section not drawn: %r", exc)
        return f'<section class="ad">{head}<div class="cr-wait">{esc(not_drawn(exc))}</div></section>'
    return (f'<section class="ad">{head}{body}'
            f'<div class="k ad-src">{SOURCE[0]}<a href="{PAGE}">TickerInside</a>{SOURCE[1]}</div></section>')


CSS = """
.ad .ad-tiles,.ad .ad-kinds{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:10px 0}
.ad-tile{border:1px solid var(--border);border-radius:10px;padding:8px;text-align:center}
.ad-tile:first-child,.ad-kind:first-child{text-align:left}.ad-tile:last-child,.ad-kind:last-child{text-align:right}
.ad-kind{border-top:1px solid var(--border);padding-top:6px;text-align:center}
.ad-v{font-size:20px;font-weight:600;font-variant-numeric:tabular-nums}.ad-v2{font-size:14px;font-weight:600}
.ad-leg{display:flex;gap:12px;font-size:11px;color:var(--muted);flex-wrap:wrap}
.ad-leg i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px;vertical-align:-1px}
.ad-chart{width:100%;height:auto}.ad-chart text{fill:var(--muted);font-size:10px}
.ad-t{width:100%;border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}
.ad-t th,.ad-t td{padding:5px 6px;border-bottom:1px solid var(--border);text-align:center;vertical-align:top;white-space:nowrap}
.ad-t th{font-size:11px;color:var(--muted);font-weight:500}.ad-t .l{text-align:left}.ad-t .r{text-align:right}
.ad-d{display:block;font-size:11px}.ad .pos{color:var(--pos)}.ad .neg{color:var(--neg)}.ad-src{margin-top:8px}
.ad-part{border-bottom:1px dotted var(--amber)}.ad-warn{color:var(--amber)}
.od .ad-t{table-layout:fixed}.ad-more summary{min-height:28px;display:flex;align-items:center;font-size:13px;cursor:pointer}
@media (max-width:760px){.ad .ad-tiles,.ad .ad-kinds{grid-template-columns:1fr 1fr}
.ad-tile:nth-child(2n),.ad-kind:nth-child(2n){text-align:right}.ad-tile:nth-child(2n+1),.ad-kind:nth-child(2n+1){text-align:left}
.ad-t thead{display:none}.ad-t tr{display:block;border:1px solid var(--border);border-radius:10px;padding:8px;margin-top:8px}
.ad-t td{display:flex;justify-content:space-between;gap:8px;border:0;padding:2px 0;text-align:right;white-space:normal}
.ad-t td.l{display:block;text-align:left}.ad-t td:not(.l)::before{content:attr(data-h);color:var(--muted);font-size:11px}
.ad-t td .ad-d{display:inline;margin-left:6px}}
"""
