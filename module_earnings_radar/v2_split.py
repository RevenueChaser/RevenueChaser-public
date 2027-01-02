"""What v2's Earnings Radar screen reads (claude-coordinator ``repos/revenuechaser/_V2plan/plans/
2026-12-24_0750_claude-a_v2-earnings-radar-plan.md``): the page v1's last Fetch wrote, as data.

Every value of this board exists only inside v1's written page (``report.export_html``), so v2 reads that page back: its
sections, its rows, its cells in v1's words with their tooltips, the gates box, the folds and the blocks the drawer is
drawn from. Nothing is scored, fetched or written here.

What v1's page *script* works out in the browser (the chips, the drawer's cards, the figures under its charts) is ported
here once, for the web and the phone. ``v2/web/src/earnings/v1.test.ts`` runs v1's own script beside it.
"""
from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from html.parser import HTMLParser
from pathlib import Path

from revenuechaser.core.calendar import NY

NONE = ("No Earnings Radar page is written yet.", "A Fetch scores the reporters of the days it is given and writes it.")
OLD = ("The stored Earnings Radar page was written by another version of the board, so it cannot be read here.",
       "The next Fetch writes a new one.")
#: v1's help ends with what its Fetch and Refresh do; v2 says it of its own two presses.
FETCH_WORDS = " Fetch reads the earnings calendar"
REFRESH_WORDS = (" Fetch reads the stored calendar for the picked days (Finnhub, or Alpha Vantage where Finnhub has no "
                 "day), scores the names from the stored data and writes this board; the page says when. REFRESH reads the "
                 "last written board again; it scores nothing.")

#: The one place where a colour or a class of v1's page meets a tone of v2; '' is plain ink.
TONES = {
    "tone-bull": "pos", "tone-bear": "neg", "tone-neutral": "amber", "tone-info": "sky", "tone-muted": "muted",
    "bull": "pos", "bear": "neg", "muted": "muted", "tw-na": "muted",
    "up": "pos", "dn": "neg", "na": "muted", "bm-b": "pos", "bm-m": "neg", "bm-f": "muted", "bm-x": "muted",
    "excl-tag": "neg",
    "#3fb950": "pos", "#f85149": "neg", "#d2991d": "amber", "#8b949e": "muted", "#6e7681": "muted", "#484f58": "muted",
    "#c9d1d9": "", "#a5d6ff": "",
}
#: Classes that say what an element is, not how it is meant.
SHAPES = {"badge", "bd-A", "bd-B", "bd-C", "bd-I", "bd-L", "bd-W", "bd-LG", "bd-IM", "bd-bull", "bd-bear", "bd-neutral", "ticker", "num",
          "tw-pct", "score-meter", "pips", "on", "hi", "mid", "lo", "spark", "spark-col", "spark-track", "spark-pct", "bm", "bmw", "bm-cut", "bm-nf", "bm-run",
          "bm-tag", "gex-track-wrap", "gex-cap", "gex-track", "gex-labels", "gex-lbl", "k", "strike", "m", "put", "magnet", "spot", "flip",
          "call"}


class Unread(ValueError):
    """The page is not one this reader knows."""


# ── v1's page as a tree ──────────────────────────────────────────────────────

class Node:
    __slots__ = ("tag", "attrs", "kids")

    def __init__(self, tag: str, attrs=()):
        self.tag, self.kids = tag, []
        self.attrs: dict[str, str] = {}
        for k, v in attrs:
            self.attrs.setdefault(k, v or "")            # a browser keeps an attribute's first value

    def get(self, name: str) -> str:
        return self.attrs.get(name, "")

    @property
    def classes(self) -> list[str]:
        return self.get("class").split()

    def walk(self):
        for kid in self.kids:
            if isinstance(kid, Node):
                yield kid
                yield from kid.walk()

    def all(self, tag: str = "", cls: str = "", has: str = "") -> list[Node]:
        return [n for n in self.walk() if (not tag or n.tag == tag) and (not cls or cls in n.classes) and (not has or has in n.attrs)]

    def one(self, tag: str = "", cls: str = "", has: str = "") -> Node | None:
        return next((n for n in self.walk() if (not tag or n.tag == tag) and (not cls or cls in n.classes) and (not has or has in n.attrs)), None)

    def by_id(self, name: str) -> Node | None:
        return next((n for n in self.walk() if n.get("id") == name), None)

    def raw(self, skip: str = "") -> str:
        return "".join(k if isinstance(k, str) else "" if skip and skip in k.classes else "\n" if k.tag == "br" else k.raw(skip) for k in self.kids)

    def text(self, skip: str = "") -> str:
        return " ".join(self.raw(skip).split())

    def lines(self) -> list[str]:
        return [line for line in (" ".join(part.split()) for part in self.raw().split("\n")) if line]


class _Tree(HTMLParser):
    VOID = {"meta", "br", "input", "col", "hr", "img", "link"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("")
        self._open = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs)
        self._open[-1].kids.append(node)
        if tag not in self.VOID:
            self._open.append(node)

    def handle_startendtag(self, tag, attrs):
        self._open[-1].kids.append(Node(tag, attrs))

    def handle_endtag(self, tag):
        at = next((i for i in range(len(self._open) - 1, 0, -1) if self._open[i].tag == tag), None)
        if at is not None:
            del self._open[at:]

    def handle_data(self, data):
        self._open[-1].kids.append(data)


def tree(html: str) -> Node:
    parser = _Tree()
    parser.feed(html)
    parser.close()
    return parser.root


_COLOUR = re.compile(r"(?:^|;)\s*color:\s*(#[0-9a-fA-F]{6})")


def names_of(node: Node) -> list[str]:
    """The classes and the ink colour of an element, as ``TONES`` names them."""
    return node.classes + _COLOUR.findall(node.get("style"))


def tone_of(node: Node | None) -> str:
    """The tone of an element: its own, or that of the first element in it that has one."""
    for n in ([node, *node.walk()] if node is not None else []):
        for name in names_of(n):
            if name in TONES:
                return TONES[name]
    return ""


def _block(html: str, marker: str):
    """The JSON value v1 embeds after ``marker``."""
    at = html.find(marker)
    if at < 0:
        raise Unread(marker)
    # v1's page is a script, where NaN is a number; a JSON answer that holds one cannot be read at all.
    return json.JSONDecoder(parse_constant=lambda _: None).raw_decode(html, at + len(marker))[0]


# ── the cells, in v1's words ─────────────────────────────────────────────────

def _said(node: Node, **more) -> dict:
    """``t`` the words, ``tone`` and ``tip``, each only where v1 has one."""
    tip = node.get("title") or next((n.get("title") for n in node.walk() if n.get("title")), "")
    return {k: v for k, v in {"t": node.text("tw-pct"), "tone": tone_of(node), "tip": tip, **more}.items() if k == "t" or not (v is None or v is False or v == "" or v == [])}


def _percent(style: str, name: str) -> float:
    found = re.search(rf"{name}:\s*([0-9.]+)", style)
    return float(found.group(1)) if found else 0.0


def _simple(td: Node) -> dict:
    parts = [k for k in td.kids if isinstance(k, Node)]
    if not parts:
        return {"t": td.text()}
    sub = td.one(cls="tw-pct")
    marks = [_said(k) for k in parts[1:] if "tw-pct" not in k.classes]
    return _said(parts[0], sub=sub.text() if sub else "", marks=marks, badge="badge" in parts[0].classes)


def _cov(td: Node) -> dict:
    bar = next((n for n in td.walk() if "width:" in n.get("style").replace("min-width:", "")), None)
    return _said(td, fill=_percent(bar.get("style").replace("min-width:", ""), "width") if bar else None)


def _score(td: Node) -> dict:
    pips = td.one(cls="pips")
    if pips is None:
        return _simple(td)
    lit = [n for n in pips.all("i") if "on" in n.classes]
    level = {"hi": "pos", "mid": "amber", "lo": "muted"}
    return _said(td, pips=len(lit), of=len(pips.all("i")), lit=level[lit[0].classes[1]] if lit else "")


def _prints(td: Node) -> dict:
    box = td.one(cls="spark")
    if box is None:
        return _simple(td)
    bars = []
    for col in box.all(cls="spark-col"):
        bar, label = col.one(cls="spark-track").one("span"), col.one(cls="spark-pct")
        bars.append({"t": label.text(), "tone": tone_of(label), "tip": bar.get("title"), "h": _percent(bar.get("style"), "height")})
    day = td.one(cls="tw-pct")
    return {"t": " ".join(b["t"] for b in bars), "tip": box.get("title"), "bars": bars, **({"sub": day.text()} if day else {})}


def _beats(td: Node) -> dict:
    box = td.one(cls="bmw")
    if box is None:
        return _simple(td)
    run, tag = td.one(cls="bm-run"), td.one(cls="bm-tag")
    chips = [_said(n, cut="bm-cut" in n.classes, nofile="bm-nf" in n.classes) for n in box.all(cls="bm")]
    return {"t": " ".join(c["t"] for c in chips), "tip": box.get("title"), "chips": chips, "sub": run.text() if run else "", "tag": tag.text()}


def _since(td: Node) -> dict:
    line = td.one("polyline")
    if line is None:
        return _simple(td)
    words = [n.text() for n in td.all("text")]
    tone = TONES[line.get("stroke")]
    tip = td.one("div").get("title")
    return {"t": words[2], "tone": tone, **({"tip": tip} if tip else {}), "line": {
        "points": [[float(v) for v in p.split(",")] for p in line.get("points").split()], "base": float(td.one("line").get("y1")),
        "from": words[0], "now": words[1], "at": words[3], "to": words[4] if len(words) > 4 else ""}}


def _gex(td: Node) -> dict:
    wrap = td.one(cls="gex-track-wrap")
    if wrap is None:
        return _simple(td)
    cap = wrap.one(cls="gex-cap")
    ticks = {b.classes[0]: _percent(b.get("style"), "left") for b in wrap.one(cls="gex-track").all("b")}
    levels = []
    for label in wrap.all(cls="gex-lbl"):
        kind = next(c for c in label.classes if c in ticks)
        levels.append({"key": label.one(cls="k").text(), "kind": kind, "name": label.one(cls="m").text(), "strike": label.one(cls="strike").text(),
                       "tip": label.get("title"), "tick": ticks[kind], "at": _percent(label.get("style"), "left")})
    return {"t": cap.text(), "tone": tone_of(cap), "tip": wrap.get("title"), "levels": levels}


_DRAWN = {"cov": _cov, "score": _score, "surprises": _prints, "beatMiss": _beats, "sinceEr": _since, "gex": _gex}


# ── the rows and their sections ──────────────────────────────────────────────

#: v1's five chips (``applyFilters`` of its page script), by the facts v1 writes on a row.
_CHIPS = {
    "score6": lambda row: row.get("data-score").isdigit() and int(row.get("data-score")) >= 6,
    "accel": lambda row: row.get("data-accel") == "1",
    "bull": lambda row: row.get("data-bias").startswith("BULL"),
    "liq": lambda row: row.get("data-liq") == "1",
    "wl": lambda row: row.get("data-wl") == "1",
}


def _number(text: str) -> float | str | None:
    try:
        value = float(text)
    except ValueError:
        return text
    return value if math.isfinite(value) else None


def _row(tr: Node) -> dict:
    cells = {td.get("data-col"): _DRAWN.get(td.get("data-col"), _simple)(td) for td in tr.all("td", has="data-col")}
    return {"ticker": tr.get("data-ticker"), "name": tr.get("data-name"), "session": tr.get("data-am-pm"),
            "passes": [key for key, holds in _CHIPS.items() if holds(tr)],
            "sort": {k.removeprefix("data-sort-"): _number(v) for k, v in tr.attrs.items() if k.startswith("data-sort-")}, "cells": cells}


def _section(box: Node) -> dict:
    head = box.one(cls="section-title")
    count = head.one(cls="n").text()
    title = head.text("n")
    # v1 marks the session with a coloured square before the title; the title says it in words.
    return {"title": title if title[0].isalnum() else title.split(" ", 1)[1], "count": count.strip("()"),
            "rows": [_row(tr) for tr in box.all("tr", has="data-ticker")], **({"closed": True} if box.tag == "details" else {})}


def _columns(head: Node | None) -> tuple[list[dict], dict[str, str]]:
    if head is None:
        return [], {}
    columns = [{"id": th.get("data-col"), "label": th.text(), "group": th.get("data-group"), "sort": th.get("data-sort-key"), "tip": th.get("title")}
               for th in head.all("th", has="data-col")]
    return columns, {th.get("data-group"): th.text() for th in head.all("th", cls="group")}


# ── the boxes above and below the table ──────────────────────────────────────

def _toned_lines(box: Node) -> list[list[dict]]:
    """A box's lines, each as parts with their own tone; ``b`` is a name."""
    lines: list[list[dict]] = [[]]

    def read(node: Node, tone: str, strong: bool):
        for kid in node.kids:
            if isinstance(kid, str):
                text = re.sub(r"\s+", " ", kid)
                if text.strip():
                    lines[-1].append({"t": text, **({"tone": tone} if tone else {}), **({"strong": True} if strong else {})})
            elif kid.tag == "br":
                lines.append([])
            else:
                own = next((TONES[n] for n in names_of(kid) if n in TONES), tone)
                read(kid, own, strong or kid.tag == "b")
    read(box, "", False)
    return [line for line in lines if line]


def _fold(box: Node) -> dict:
    """A closed part of the page: its title and its blocks in order, ``head``, ``note`` (lines) and ``table``."""
    blocks = []
    for kid in box.kids:
        if not isinstance(kid, Node) or kid.tag == "summary":
            continue
        if kid.tag == "h3":
            blocks.append({"kind": "head", "text": kid.text()})
        elif kid.tag == "table":
            rows = kid.all("tr")
            blocks.append({"kind": "table", "head": [th.text() for th in rows[0].all("th")], "rows": [[td.text() for td in tr.all("td")] for tr in rows[1:]]})
        else:
            blocks.append({"kind": "note", "lines": kid.lines()})
    return {"title": box.one("summary").text(), "blocks": blocks}


# ── the drawer: what v1's page script works out ──────────────────────────────

def _fixed(v: float, digits: int) -> str:
    """JavaScript's ``toFixed``: half goes away from zero, on the number as it is stored."""
    return str(Decimal(v).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


def _signed(v) -> str:
    return "—" if v is None else ("+" if v >= 0 else "") + _fixed(v, 0)


def _pct(v) -> str:
    return "N/A" if v is None else ("+" if v >= 0 else "") + _fixed(v, 1) + "%"


def _money(v: float) -> str:
    a, sign = abs(v), "+" if v >= 0 else "-"
    if a >= 1e6:
        return f"{sign}${_fixed(a / 1e6, 2)}M"
    return f"{sign}${_fixed(a / 1e3, 0)}K" if a >= 1e3 else f"{sign}${_fixed(a, 0)}"


def _revenue(v) -> str:
    if v is None:
        return "N/A"
    for size, unit, digits in ((1e9, "B", 2), (1e6, "M", 1), (1e3, "K", 1)):
        if abs(v) >= size:
            return f"${_fixed(v / size, digits)}{unit}"
    return f"${_fixed(v, 0)}"


def _tiles(d: dict) -> list[dict]:
    """``renderDecision``: the three cards."""
    act, bias, conf = d["action"] or "—", d["bias"] or "—", d["confidence"]
    act_tone = ("pos" if act.startswith("TRADE_BULL") else "neg" if act.startswith("TRADE_BEAR")
                else "amber" if act.startswith("WATCH") else "muted")
    bias_tone = "pos" if bias.startswith("BULL") else "neg" if bias.startswith("BEAR") else "muted"
    grade = {"value": "N/A", "tone": "muted", "note": "—"}
    if conf is not None:
        reach = "Enough rules fired" if conf >= 50 else "Partial coverage" if conf >= 25 else "Thin coverage"
        grade = {"value": f"{math.floor(conf + 0.5)}%", "tone": "pos" if conf >= 50 else "amber" if conf >= 25 else "neg", "note": f"{reach} — not a hit rate"}
    return [{"label": "Action", "value": act, "tone": act_tone, "note": d["trade_read_reason"] or d["trade_read"] or "—"},
            {"label": "Direction", "value": bias, "tone": bias_tone, "note": f"score {_signed(d['direction'])}"},
            {"label": "Confidence", **grade}]


def _structure(d: dict) -> list[dict]:
    """``renderDecision``: the rows under "Market structure"."""
    rows = []
    if d["structure"]:
        rows.append({"k": "Regime", "v": d["structure"] + (f" — {d['structure_tip']}" if d["structure_tip"] else "")})
    if d["flow_source"] == "failed":
        rows.append({"k": "Flow", "v": d["inst_flow_label"] or "Flow unavailable (provider failure)", "tone": "amber"})
    elif d["inst_flow_label"]:
        span = d["inst_flow_span"]
        parts = [d["inst_flow_label"], f"{_money(d['inst_flow_net'])} net" if d["inst_flow_net"] else "",
                 f"{d['inst_flow_prints']} prints" if d["inst_flow_prints"] else "", "" if span is None else f"{_js(span)}h"]
        rows.append({"k": "Flow", "v": " · ".join(p for p in parts if p)})
    moves = [f"{name} {d[key]}" for name, key in (("1D", "past_1d"), ("1W", "past_1w"), ("2W", "past_2w"), ("4W", "return_4w")) if d[key]]
    if moves:
        rows.append({"k": "Price", "v": " · ".join(moves)})
    if d["last_er_label"]:
        rows.append({"k": "Last ER", "v": d["last_er_label"]})
    return rows


def _js(v: float) -> str:
    """A number as JavaScript prints it: a whole one without its point."""
    return str(int(v)) if float(v).is_integer() else str(v)


def _rules(d: dict) -> list[dict]:
    """``renderRuleList``: each rule's name, role, vote and first reason."""
    rows = []
    for r in d["rules"]:
        score = r["score"]
        rows.append({"rule": r["r"], "role": r["role"] or "", "tone": "" if not score else "pos" if score > 0 else "neg",
                     "why": r["reasons"][0] if r["reasons"] else "—"})
    return rows


def _radar(d: dict) -> list[dict]:
    """``renderRuleWeb``: an axis per rule that returned data, -1 to +1. R5 is a tag and R6 a warning: they stand at 0. R4 has no score."""
    by = {r["r"]: r for r in d["rules"] if not r["no_data"]}
    axes = []
    for key in ("R2", "R3", "R5", "R6", "R7", "R8"):
        if key in by:
            score = by[key]["score"] or 0
            axes.append({"label": f"{key} {'tag' if key == 'R5' else _signed(score)}", "v": 0 if key in ("R5", "R6") else max(-1, min(1, score / 100))})
    return axes


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


#: v1's word beside a past move over both days a report can move, where its time of day is not stored (#2819).
TWO_DAY = " (two-day)"


def _quarter_before(quarters: list[dict], latest: dict) -> dict | None:
    """``quarterBefore``: the quarter just before ``latest``, or None where it is not in the list (#2852)."""
    place = next(i for i, q in enumerate(quarters) if q is latest)
    if place == 0:
        return None
    before = quarters[place - 1]
    labels = [re.fullmatch(r"Q([1-4]) ([0-9]+)", q["q"]) for q in (before, latest)]
    if all(labels):
        first, last = (int(m[2]) * 4 + int(m[1]) for m in labels)
        days = (date.fromisoformat(latest["date"]) - date.fromisoformat(before["date"])).days
        if last - first > 1 and days > 120:
            return None
    return before


def _figures(quarters: list[dict]) -> dict[str, list[list[str]]]:
    """``renderPriceMetrics``, ``renderEpsMetrics`` and ``renderRevenueMetrics``: three figures under each chart."""
    both = [q for q in quarters if q["actual"] is not None and q["implied"] is not None]
    moved = _mean([abs(q["actual"]) for q in quarters if q["actual"] is not None])
    implied = _mean([q["implied"] for q in quarters if q["implied"] is not None])
    over = sum(abs(q["actual"]) > abs(q["implied"]) for q in both)
    known = [q for q in quarters if q["eps_actual"] is not None and q["eps_est"] is not None]
    beats = sum(q["eps_actual"] > q["eps_est"] for q in known)
    surprise = _mean([q["surprise_pct"] for q in quarters if q["surprise_pct"] is not None])
    other = sum(q.get("eps_basis") != quarters[-1].get("eps_basis") for q in quarters)
    consensus = next((q["eps_est"] for q in reversed(quarters) if q["eps_est"] is not None), None)
    out = {
        "move": [["Avg actual move", "N/A" if moved is None else f"{_fixed(moved, 1)}%" + (TWO_DAY if any(q.get("two_day") for q in quarters) else "")],
                 ["Avg implied move", "not stored" if implied is None else f"{_fixed(implied, 1)}%"],
                 ["Over-implied rate", f"{_fixed(over / len(both) * 100, 0)}%" if len(both) >= 2 else "Insufficient history"]],
        "eps": [["EPS beat rate", f"{_fixed(beats / len(known) * 100, 0)}%" if known else "N/A"],
                ["Avg EPS surprise", _pct(surprise)],
                ["Latest consensus", "N/A" if consensus is None else f"${_fixed(consensus, 2)}"],
                *([["EPS basis", f"{other} of {len(quarters)} quarters are on another basis than the newest"]] if other else []),
                *([["Newest quarter", f"report of {quarters[-1]['date']}, not of {quarters[-1]['not_this']}"]] if quarters and quarters[-1].get("not_this") else [])],
        "revenue": [],
    }
    sold = [q for q in quarters if q["revenue_actual"] is not None or q["revenue_est"] is not None]
    if sold:
        last = sold[-1]
        before = (_quarter_before(quarters, last) or {}).get("revenue_actual")
        any_est = any(q["revenue_est"] is not None for q in sold)
        # v1 reads a quarter without revenue as 0 and prints -100.0%; no revenue is no growth figure (ledger ER8).
        growth = (last["revenue_actual"] / before - 1) * 100 if before and last["revenue_actual"] is not None else None
        est = _revenue(last["revenue_est"]) if last["revenue_est"] is not None else "some quarters" if any_est else "N/A"
        older = "" if last is quarters[-1] else f" (report of {last['date']})"
        out["revenue"] = [["Latest revenue", _revenue(last["revenue_actual"]) + older], ["Growth vs prev Q", _pct(growth)],
                          ["Consensus", est + ("" if any_est else " (Advanced+ feeds est)")]]
    return out


def _dollar(v) -> str:
    return "N/A" if v is None else ("+$" if v >= 0 else "-$") + _fixed(abs(v), 2)


def _quarter(q: dict) -> dict:
    """A quarter with the words v1's charts show under the pointer."""
    surprise = "N/A" if q["eps_est"] is None else _dollar(q["surprise_dollar"]) + (f" ({_pct(q['surprise_pct'])})" if q["surprise_pct"] is not None else "")
    return {**q, "words": {"eps": "N/A" if q["eps_actual"] is None else f"${_fixed(q['eps_actual'], 2)}",
                           "est": "N/A" if q["eps_est"] is None else f"${_fixed(q['eps_est'], 2)}", "surprise": surprise,
                           "actual": _pct(q["actual"]) + (TWO_DAY if q.get("two_day") else ""), "implied": "N/A" if q["implied"] is None else f"±{_fixed(q['implied'], 1)}%",
                           "revenue": _revenue(q["revenue_actual"])}}


#: v2's Scan shows these where v1's has the other two, which stay in Full (#2382, 28 Dec 2026). v1's own view keeps its columns.
REACTIONS = "reactions"
_IN_SCAN = {"liquidity": "expMove", "rotation": REACTIONS}
_REACTIONS_COLUMN = {"id": REACTIONS, "label": "Last 4 reactions", "group": "earnings", "sort": "reaction",
                     "tip": "How far the stock moved on each of its last four reports, the oldest left: the move itself, not the return since. "
                            "Under the pointer stands the move the options implied before it. It sorts by the average size of the four."}
BAR = 20        # the height of the largest bar, as v1's ``_er_spark_cell`` draws its four


def _reactions(quarters: list[dict]) -> tuple[dict, float | None]:
    """The moves of the last four reports as bars of one scale, from the same quarters as the drawer's move chart, and their average size."""
    last = quarters[-4:]
    size = _mean([abs(q["actual"]) for q in last if q["actual"] is not None])
    if size is None:
        return {"t": "—", "tone": "muted", "tip": "No move on a past report is stored."}, None
    top = max([abs(q["actual"]) for q in last if q["actual"] is not None] + [0.01])
    bars = []
    for q in last:
        v, words = q["actual"], q["words"]
        tip = f"Report of {q['date']}: " + ("no move is stored" if v is None else f"{words['actual']}, options implied {words['implied'] if q['implied'] is not None else 'not stored'}")
        bars.append({"t": "—" if v is None else "0%" if v == 0 else f"{_signed(v)}%", "tone": "muted" if not v else "pos" if v > 0 else "neg", "tip": tip,
                     "h": 3.0 if v is None else float(max(2, round(abs(v) / top * BAR)))})
    return {"t": " ".join(b["t"] for b in bars), "bars": bars}, round(size, 4)


def _with_reactions(columns: list[dict]) -> list[dict]:
    at = next((i for i, c in enumerate(columns) if c["id"] == "expMove"), len(columns) - 1) + 1
    return [*columns[:at], _REACTIONS_COLUMN, *columns[at:]] if columns else []


def _view(key: str, columns: list[str]) -> list[str]:
    """v2's columns of one of v1's views. Full has no room for the reactions: an open name lists them there."""
    return [_IN_SCAN.get(c, c) for c in columns] if key == "scan" else columns


def _card(d: dict, quarters: list[dict]) -> dict:
    quarters = [_quarter(q) for q in quarters[-8:]]
    return {"tiles": _tiles(d), "rules": _rules(d), "radar": _radar(d), "structure": _structure(d), "quarters": quarters,
            "figures": {"4": _figures(quarters[-4:]), "8": _figures(quarters)}, **({"noRevenue": d["no_revenue"]} if d.get("no_revenue") else {})}


# ── the page ─────────────────────────────────────────────────────────────────

def _asof(stamp: str) -> str | None:
    """When the page was written, as an ISO time; None where its stamp says nothing this reader knows."""
    said = stamp.split(": ", 1)[-1].removeprefix("Generated ")
    try:
        return datetime.fromisoformat(said).isoformat()
    except ValueError:
        pass
    try:
        return datetime.strptime(said, "%A, %B %d, %Y %H:%M ET").replace(tzinfo=NY).astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def _words(root: Node, cls: str) -> list[str]:
    return [n.text() for n in root.all(cls=cls)]


def read_page(html: str) -> dict:
    """v1's written page as data; ``Unread`` for a page this reader does not know."""
    root = tree(html)
    empty = root.one("main", cls="empty")
    if empty is not None:
        stamp = " ".join(_words(empty, "stamp"))
        return {"state": "empty", "message": " ".join(_words(empty, "msg")), "hint": " ".join(_words(empty, "hint")), "last_sync": stamp, "asof": _asof(stamp)}
    board, head, helped = root.by_id("board"), root.one(cls="header"), root.one("details", cls="help")
    if board is None or head is None or helped is None:
        raise Unread("no board")
    try:
        decision, detail = _block(html, "const DECISION_DATA = "), _block(html, "const DETAIL_DATA = ")
        columns, groups = _columns(board.one("thead"))
        sections = [_section(box) for box in board.all(cls="section") if box.one("table", cls="data-table") is not None]
        for section in sections:
            for row in section["rows"]:
                row["card"] = _card(decision[row["ticker"]], detail.get(row["ticker"]) or [])
                row["cells"][REACTIONS], row["sort"]["reaction"] = _reactions(row["card"]["quarters"])
        about = helped.one(cls="body").text()
        no_card, sync = board.by_id("er-empty"), head.one(cls="sync")
        views = _block(html, "const VIEWS = ")
        folds = [_fold(box) for box in board.kids if isinstance(box, Node) and box.tag == "details" and "names-closed" not in box.classes]
        return {
            "state": "page" if sections else "empty", "message": no_card.text() if no_card else "", "hint": "",
            "sub": head.one(cls="sub").text(), "last_sync": sync.text(), "asof": sync.get("data-asof") or _asof(sync.text()),
            "notices": _notices(root),
            "help": about.split(FETCH_WORDS)[0] + REFRESH_WORDS,
            "gates": next((_toned_lines(box) for box in board.kids if isinstance(box, Node) and "formula" in box.classes and box is not no_card), []),
            "columns": _with_reactions(columns), "groups": groups,
            "views": [{"key": b.get("data-view"), "name": b.text(), "columns": _view(b.get("data-view"), views[b.get("data-view")])} for b in root.by_id("views").all("button")],
            "chips": [{"key": b.get("data-f"), "label": b.text()} for b in root.by_id("chips").all("button")],
            "sections": sections, "folds": folds, "kit": {"rows": _block(html, "var DATA = "), "meta": _block(html, "var META = ")},
        }
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, ArithmeticError, StopIteration) as exc:
        raise Unread(f"{type(exc).__name__}: {exc}") from exc


def _notices(root: Node) -> list[str]:
    main = root.one(cls="main")
    return [n.text() for n in main.kids if isinstance(n, Node) and n.get("role") in ("status", "alert")]


def answer(path: Path) -> dict:
    """What v1's last Fetch wrote to ``path``. ``state``: ``page``, ``empty`` (no events, or no card), ``none`` or ``old``."""
    try:
        html = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"ok": True, "state": "none", "message": NONE[0], "hint": NONE[1], "last_sync": "", "asof": None}
    try:
        return {"ok": True, **read_page(html)}
    except Unread:
        return {"ok": True, "state": "old", "message": OLD[0], "hint": OLD[1], "last_sync": "", "asof": None}
