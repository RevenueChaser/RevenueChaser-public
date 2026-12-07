"""AI infrastructure debt held by US registered funds (#1753): TickerInside's file, stored and drawn on Credit Report.

TickerInside publishes, from SEC Form N-PORT, the loans, notes and asset-backed securities of the companies that
build or rent AI compute and data centers, as US registered funds hold them: ``ai-infrastructure-debt.json`` (the
newest data set, per borrower) and ``ai-infrastructure-debt/history.json`` (every data set since 2019, per kind and
per borrower). Both are CC BY 4.0; the page links them. The owner's rule F34 (7 Dec 2026) keeps what is read from
TickerInside internal: this public repository holds the code only, and its tests invented numbers.

The board's Fetch reads the two files once a pass and keeps them as received, one row per TickerInside data set in
``credit_report_ai_debt``: the same data set read again replaces its row, a new one adds a row, so a quarter seen
stays. The page reads the newest row on load, and the market's high-yield and investment-grade spreads from the
market store (``market.series``); no provider is called while it renders.

Straight and convertible debt are TickerInside's split (``convertible_share``), not our own N-PORT flags: ours are
NULL on 99.5 % of debt rows (issue 1753, 6 Dec 2026), so they cannot say "straight".
"""
from __future__ import annotations

import json
import logging
import time
from datetime import date, timedelta

from revenuechaser.core import rawstore
from revenuechaser.core.html_safe import esc
from revenuechaser.core.providers import spend
from revenuechaser.core.providers import tickerinside as ti

logger = logging.getLogger(__name__)

DB = "credit_report"
TABLE = "credit_report_ai_debt"
PAGE = "https://tickerinside.com/ai-infrastructure-debt/"
#: The kinds TickerInside sorts the borrowers into, in the order the page draws them, with their chart colour.
KINDS = {"gpu": ("GPU cloud", "var(--c1)"), "campus": ("Campus", "var(--c4)"),
         "miner": ("Ex-miner", "var(--c2)"), "dc": ("Data center", "var(--c6)")}
SPREADS = (("BAMLH0A0HYM2", "HY OAS"), ("BAMLC0A0CM", "IG OAS"))
BARS = 12        # data sets in the trend chart
YEAR_DAYS = 366  # the spread's range window


def snapshot_url() -> str:
    return ti.BASE + "/ai-infrastructure-debt.json"


def history_url() -> str:
    return ti.BASE + "/ai-infrastructure-debt/history.json"


def parse(snapshot: bytes, history: bytes) -> tuple[dict, dict]:
    """Both files as objects, or ``ValueError`` when either lacks what the page reads: a file of another shape is
    refused whole, never half drawn."""
    snap, hist = json.loads(snapshot), json.loads(history)
    if not (isinstance(snap, dict) and isinstance(hist, dict)):
        raise ValueError("ai-infrastructure-debt: not an object")
    if not isinstance(snap.get("dataset"), str) or not isinstance(snap.get("value_usd"), (int, float)):
        raise ValueError("ai-infrastructure-debt.json: no dataset or value_usd")
    borrowers = snap.get("borrowers")
    if not isinstance(borrowers, list) or not borrowers:
        raise ValueError("ai-infrastructure-debt.json: no borrowers")
    for b in borrowers:
        if not isinstance(b, dict) or not isinstance(b.get("value_usd"), (int, float)) or not b.get("slug"):
            raise ValueError("ai-infrastructure-debt.json: a borrower without slug or value_usd")
    sets = hist.get("data_sets")
    if not isinstance(sets, list) or not sets or not all(isinstance(s, dict) and s.get("dataset") for s in sets):
        raise ValueError("history.json: no data_sets")
    return snap, hist


def fetch(get=None) -> str:
    """Read both files and keep them under their data set; returns the ledger note. Never raises: a failed read
    keeps the row already held."""
    import httpx

    def _get(url: str) -> bytes:
        spend.count(ti.PROVIDER, calls=1)
        try:
            r = httpx.get(url, timeout=30, follow_redirects=True, headers={"Accept": "application/json"})
            r.raise_for_status()
        except httpx.HTTPStatusError as exc:
            s = exc.response.status_code
            spend.count(ti.PROVIDER, failures=1 if s in (403, 429) or s >= 500 else 0, http_429=int(s == 429))
            raise
        except httpx.TransportError:
            spend.count(ti.PROVIDER, failures=1)
            raise
        return r.content

    get = get or _get
    try:
        snap_raw, hist_raw = get(snapshot_url()), get(history_url())
        snap, _ = parse(snap_raw, hist_raw)
    except Exception as exc:  # noqa: BLE001 - the inbox pass and the row held go on
        return f"AI debt: not read ({type(exc).__name__}: {exc})"[:200]
    rawstore.write_rows(TABLE, [{"dataset": snap["dataset"], "fetched_at": time.time(),
                                 "snapshot": snap_raw.decode("utf-8"), "history": hist_raw.decode("utf-8"),
                                 "run_id": rawstore.writer_run_id()}])
    return f"AI debt: data set {snap['dataset']}, {len(snap['borrowers'])} borrowers"


def _spread(series_id: str, today: date) -> dict | None:
    """Newest close and its one-year low and high, from the market store; None when it holds none."""
    from revenuechaser.rcdata import needs
    try:
        ans = needs.ask("market.series", as_of=today, series_ids=[series_id],
                        start=today - timedelta(days=YEAR_DAYS), end=today)
    except Exception as exc:  # noqa: BLE001 - a spread that cannot be read is a dash, never the page
        logger.warning("credit report: %s unread: %s", series_id, exc)
        return None
    obs = {}
    for r in ans.rows:
        v = r.get("value") if r.get("value") is not None else r.get("close")
        if r.get("series_id") == series_id and v is not None:
            obs[r["obs_date"]] = float(v)
    if not obs:
        return None
    last = max(obs)
    return {"value": obs[last], "date": last, "low": min(obs.values()), "high": max(obs.values())}


def payload(today: date | None = None) -> dict | None:
    """The newest data set held, its previous data set's per-borrower values, and the two spreads; None when no
    file was ever read."""
    rows = rawstore.query(f"SELECT dataset, fetched_at, snapshot, history FROM {TABLE} "
                          "ORDER BY dataset DESC LIMIT 1", db=DB)
    if not rows:
        return None
    try:
        snap, hist = json.loads(rows[0]["snapshot"]), json.loads(rows[0]["history"])
        by_label = {s["dataset"]: s for s in hist["data_sets"]}
    except (ValueError, KeyError, TypeError) as exc:   # a broken row is the section's message, never the page's
        logger.warning("credit report: stored AI debt row unreadable: %r", exc)
        return {}
    prev_set, year_set = by_label.get(shift(snap["dataset"], 1)), by_label.get(shift(snap["dataset"], 4))
    today = today or date.today()
    return {"snapshot": snap, "fetched_at": rows[0]["fetched_at"],
            "sets": [by_label[k] for k in sorted(by_label) if k <= snap["dataset"]][-BARS:],
            "history_lags": snap["dataset"] not in by_label,
            # None (no data set a quarter back) is "—" on every row; a slug missing from a held set is "new"
            "prev": {b["slug"]: b.get("value_usd") for b in prev_set.get("by_borrower") or []} if prev_set else None,
            "prev_total": (prev_set or {}).get("value_usd"), "year_total": (year_set or {}).get("value_usd"),
            "spreads": {sid: _spread(sid, today) for sid, _ in SPREADS}}


def shift(dataset: str, quarters: int) -> str | None:
    """The data set ``quarters`` before ``dataset`` (``2026q3`` -> ``2025q3`` for 4); None for another label."""
    try:
        year, q = int(dataset[:4]), int(dataset[5:])
    except (ValueError, TypeError):
        return None
    n = year * 4 + q - 1 - quarters
    return f"{n // 4}q{n % 4 + 1}"


def money(v: float | None) -> str:
    if v is None:
        return "—"
    return f"${v / 1e9:.2f}B" if abs(v) >= 1e9 else f"${v / 1e6:.0f}M"


def change(cur: float | None, before: float | None) -> tuple[str, str]:
    """``(text, class)`` of the change from ``before``: "new" with no earlier value, "0%" under half a percent."""
    if cur is None or not before:
        return "new", "k"
    r = round((cur / before - 1) * 100)
    return ("0%", "k") if r == 0 else (f"{r:+d}%", "pos" if r > 0 else "neg")


def _tiles(p: dict) -> str:
    snap = p["snapshot"]
    total, conv = snap["value_usd"], sum(b["value_usd"] * (b.get("convertible_share") or 0) for b in snap["borrowers"])
    q = change(total, p["prev_total"])[0] if p["prev_total"] else "—"
    y = change(total, p["year_total"])[0] if p["year_total"] else "—"
    sp = []
    for sid, _label in SPREADS:
        s = p["spreads"].get(sid)
        sp.append(f'{s["value"]:.2f}%' if s else "—")
    hy = p["spreads"].get(SPREADS[0][0])
    hy_note = f'{hy["date"]} · 1y {hy["low"]:.2f}–{hy["high"]:.2f}%' if hy else "not in the market store"
    tiles = [("Held by US funds", money(total), f"{q} q/q · {y} y/y"),
             ("Funds · borrowers", f'{snap.get("funds") or 0:,} · {len(snap["borrowers"])}', f'data set {snap["dataset"]}'),
             ("Convertible", money(conv), f"{conv / total * 100:.1f}% of held" if total else "—"),
             ("HY OAS · IG OAS", " · ".join(sp), hy_note)]
    return '<div class="ad-tiles">' + "".join(
        f'<div class="ad-tile"><div class="k">{esc(a)}</div><div class="ad-v">{esc(b)}</div><div class="k">{esc(c)}</div></div>'
        for a, b, c in tiles) + "</div>"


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
        by_kind = {k.get("borrower_kind_key"): k.get("value_usd") or 0 for k in s.get("borrower_kinds") or []}
        for key in ("dc", "miner", "campus", "gpu"):   # the largest, oldest kind at the base
            bar = by_kind.get(key, 0) / peak * (h - top)
            if bar > 0:
                out.append(f'<rect x="{i * bw + 4:.1f}" y="{y - bar:.1f}" width="{bw - 8:.1f}" height="{bar:.1f}" '
                           f'style="fill:{KINDS[key][1]}"/>')
                y -= bar
        label = str(s["dataset"])[2:]
        out.append(f'<text x="{i * bw + bw / 2:.1f}" y="{h + 14}" text-anchor="middle">{esc(label)}</text>')
        if i in (0, len(sets) - 1):
            out.append(f'<text x="{i * bw + bw / 2:.1f}" y="{y - 4:.1f}" text-anchor="middle">'
                       f'{esc(money(s.get("value_usd")))}</text>')
    legend = "".join(f'<span><i style="background:{c}"></i>{esc(n)}</span>' for n, c in KINDS.values())
    return (f'<div class="ad-leg">{legend}</div><svg class="ad-chart" viewBox="0 -4 {w} {h + 22}" '
            f'role="img" aria-label="Held by data set and kind">{"".join(out)}</svg>')


def _kinds(snap: dict) -> str:
    by = {k.get("borrower_kind_key"): k for k in snap.get("borrower_kinds") or []}
    cells = []
    for key, (name, _c) in KINDS.items():
        k = by.get(key) or {}
        rate = f'{k["typical_rate"]:.1f}%' if k.get("typical_rate") is not None else "—"
        conv = f'{(k.get("convertible_share") or 0) * 100:.0f}%' if k else "—"
        cells.append(f'<div class="ad-kind"><div class="k">{esc(name)} · {esc(k.get("borrowers", "—"))}</div>'
                     f'<div class="ad-v2">{esc(money(k.get("value_usd")))}</div>'
                     f'<div class="k">conv {conv} · rate {rate}</div></div>')
    return '<div class="ad-kinds">' + "".join(cells) + "</div>"


def _table(p: dict) -> str:
    rows = []
    for b in sorted(p["snapshot"]["borrowers"], key=lambda b: -b["value_usd"]):
        v = b["value_usd"]
        conv = v * (b.get("convertible_share") or 0)
        delta, cls = change(v, p["prev"].get(b["slug"])) if p["prev"] is not None else ("—", "k")
        full = str(b.get("borrower") or b["slug"])
        name, _, rest = full.partition(" (")
        rate = f'{b["typical_rate"]:.2f}%' if b.get("typical_rate") is not None else "—"
        kind = KINDS.get(b.get("borrower_kind_key"), (str(b.get("borrower_kind") or "—"),))[0]
        rows.append(
            f'<tr><td class="l" data-h="Borrower"><b>{esc(name)}</b><div class="k">{esc(rest.rstrip(")")) or "&nbsp;"}</div></td>'
            f'<td data-h="Kind">{esc(kind)}</td>'
            f'<td data-h="Held · q/q"><span>{esc(money(v))}<span class="{cls} ad-d">{esc(delta)}</span></span></td>'
            f'<td data-h="Straight">{esc(money(v - conv)) if v - conv >= 0.5e6 else "—"}</td>'
            f'<td data-h="Convertible">{esc(money(conv)) if conv >= 0.5e6 else "—"}</td>'
            f'<td data-h="Funds">{esc(b.get("funds", "—"))}</td>'
            f'<td class="r" data-h="Typical rate">{esc(rate)}</td></tr>')
    return ('<table class="ad-t"><thead><tr><th class="l">Borrower</th><th>Kind</th><th>Held · q/q</th>'
            '<th>Straight</th><th>Convertible</th><th>Funds</th><th class="r">Typical rate</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>')


def render(p: dict | None) -> str:
    """The section's HTML; an explicit empty state before the first Fetch has read the file."""
    head = '<h2>AI infrastructure debt</h2>'
    if p is None:
        return f'<section class="ad">{head}<div class="cr-wait">Not read yet: Fetch reads TickerInside\'s file.</div></section>'
    try:
        snap = p["snapshot"]
        periods = " – ".join(str(d) for d in (snap.get("periods_ended") or [])[:2])
        lag = (f'<div class="cr-wait">The history file ends before data set {esc(snap["dataset"])}; the chart '
               'stops at its last set.</div>') if p.get("history_lags") else ""
        body = (f'<div class="k">What US registered funds hold · data set {esc(snap["dataset"])}'
                f'{" · holdings " + esc(periods) if periods else ""}</div>'
                f'{_tiles(p)}{_chart(p["sets"])}{lag}{_kinds(snap)}{_table(p)}')
    except (KeyError, TypeError, ValueError, AttributeError, ZeroDivisionError) as exc:
        # a file of an unforeseen shape costs this section, never the weekly report above it
        logger.warning("credit report: AI debt section not drawn: %r", exc)
        return f'<section class="ad">{head}<div class="cr-wait">The stored file could not be drawn ({esc(type(exc).__name__)}).</div></section>'
    return (f'<section class="ad">{head}{body}'
            '<div class="k ad-src">Registered funds only (SEC N-PORT); business development companies, banks, insurers '
            f'and private funds are not in it. Borrower list and values: <a href="{PAGE}">TickerInside</a>, '
            f'{esc(ti.LICENCE)}. q/q compares two N-PORT data sets.</div></section>')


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
@media (max-width:760px){.ad .ad-tiles,.ad .ad-kinds{grid-template-columns:1fr 1fr}
.ad-tile:nth-child(2n),.ad-kind:nth-child(2n){text-align:right}.ad-tile:nth-child(2n+1),.ad-kind:nth-child(2n+1){text-align:left}
.ad-t thead{display:none}.ad-t tr{display:block;border:1px solid var(--border);border-radius:10px;padding:8px;margin-top:8px}
.ad-t td{display:flex;justify-content:space-between;gap:8px;border:0;padding:2px 0;text-align:right;white-space:normal}
.ad-t td.l{display:block;text-align:left}.ad-t td:not(.l)::before{content:attr(data-h);color:var(--muted);font-size:11px}
.ad-t td .ad-d{display:inline;margin-left:6px}}
"""
