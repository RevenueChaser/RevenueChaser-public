"""The Dashboard widgets' parts (#1788): each board job writes the slice its widget draws, so the browser never
fetches a whole board for twelve rows (plan 1151 rule R2; budget 50 kB gzip a part, ``v2_envelope.part_verdict``).

One function per board, keyed by the widget id the web app uses (``v2/web/src/hub/widgets.ts``). A part's ``data``
has the board's own shape cut to the rows the widget ranks first, so the widget's ``select`` reads a part and a whole
board the same way; Relatedness is the one exception, because its widget counts companies per theme: its part holds
the counted themes, and its runner passes the run's payload, since the board's default view (#1760) no longer
carries each company's theme. The ranking here is the widget's ranking: highest first, a missing figure sinks.

Cache only (Brain, 6 Dec 2026 18:46): these functions read the payload the job already holds and nothing else.
"""
from __future__ import annotations

TOP = 12


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value else None


def _top(items, key, n=TOP):
    """Highest first; an item whose figure is missing sinks, never read as zero (contract §11). Stable on ties."""
    present = [i for i in items if _num(key(i)) is not None]
    missing = [i for i in items if _num(key(i)) is None]
    return (sorted(present, key=lambda i: -key(i)) + missing)[:n]


def _dicts(value):
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def asymmetric_growth(payload) -> dict:
    cards = _dicts((payload or {}).get("cards"))
    return {"ag-top": {"cards": _top(cards, lambda c: c.get("total_points"))}}


def swing(payload) -> dict:
    rows = _dicts((payload or {}).get("rows"))
    return {"swing-top": {"rows": _top(rows, lambda r: r.get("rs_rating"))}}


def fundamentals(payload) -> dict:
    rows = _dicts((payload or {}).get("rows"))
    return {"fund-top": {"rows": _top(rows, lambda r: r.get("ro40"))}}


def relatedness(payload) -> dict:
    themes: dict[str, list] = {}
    for company in _dicts((payload or {}).get("companies")):
        theme = company.get("theme_coarse")
        if not isinstance(theme, str) or not theme:
            continue
        entry = themes.setdefault(theme, [0, 0.0])
        entry[0] += 1
        entry[1] += _num(company.get("market_cap")) or 0
    counted = [{"theme": t, "count": c, "mcap": m} for t, (c, m) in themes.items()]
    return {"rel-themes": {"themes": _top(counted, lambda t: t["count"])}}


def comovement(payload) -> dict:
    """A cluster that holds the same companies at two levels is one row, at the coarser one, and ``cut_word`` is the
    board's own word for the level (#3074)."""
    from ..module_comovement.report import cut_words
    groups = (payload or {}).get("groups")
    groups = groups if isinstance(groups, dict) else {}
    held: dict[str, set] = {}
    for group, name, *_ in (payload or {}).get("members") or []:
        held.setdefault(group, set()).add(name)
    keep = [(k, g) for k, g in groups.items()
            if isinstance(g, dict) and g.get("significant") is True and g.get("catchall") is not True]
    cuts = sorted({str(g.get("cut")) for g in groups.values() if isinstance(g, dict)}, key=lambda c: (len(c), c))
    words = dict(zip(cuts, cut_words(cuts)))
    keep.sort(key=lambda kg: cuts.index(str(kg[1].get("cut"))))
    seen: list[set] = []
    once = []
    for k, g in keep:
        who = held.get(k)
        if who in seen:
            continue
        if who:
            seen.append(who)
        once.append((k, {**g, "cut_word": words[str(g.get("cut"))]}))
    return {"comove-top": {"groups": dict(_top(once, lambda kg: kg[1].get("mean_corr")))}}


def sec_13f(payload) -> dict:
    """A row is ``[ticker, name, sector, cells, history, flag]``; the part keeps the first four (no history)."""
    payload = payload or {}
    cols = [str(c) for c in payload.get("cols") or []]
    if "value" not in cols:
        return {"13f-value": {"cols": cols, "rows": []}}
    at = cols.index("value")

    def value(row):
        cells = row[3] if isinstance(row, list) and len(row) > 3 and isinstance(row[3], list) else []
        cell = cells[at] if len(cells) > at and isinstance(cells[at], list) and len(cells[at]) > 1 else None
        return cell[1] if cell else None

    rows = [r for r in payload.get("rows") or [] if isinstance(r, list)]
    return {"13f-value": {"cols": cols, "rows": [r[:4] for r in _top(rows, value)]}}
