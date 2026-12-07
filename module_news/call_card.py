"""The earnings call card under "News for one stock" (#1915): the newest call read of one name, every item cited.

Store-only: it reads the ``earnings.call`` answers (``read.sec_reads``) and the spine's industry, and never asks a
model. What it shows follows the first audit (7 Dec 2026, 30 calls, seed 1915) and the rules of the issue:

* **Audited prompts only.** An answer is shown only when its prompt version passed the audit (more than 5 % wrong
  numbers and no board shows it). A newer read under a prompt still waiting for its audit shows a short note instead.
* **Every item carries its source** (``R3`` a release paragraph, ``T12`` a call turn) and its quote, behind a tap.
* **A range stays whole.** A guide with one number whose quote holds a range (``range_in_quote``, or an answer older
  than that mark) shows the quote's words, never the one end.
* **A KPI direction needs its comparison.** ``beat`` or ``up`` is shown only when the quote says what it is compared
  with (``compared``); otherwise the value stands alone.
* **Peers are a note, never a score:** the guide direction of other names of the same industry, read the same way.
"""
from __future__ import annotations

from revenuechaser.core.html_safe import esc

QUESTION = "earnings.call"
#: Prompt versions whose audit passed (wrong numbers at most 5 %). ``-2``: 1.6 % wrong numbers (7 Dec 2026).
AUDITED = frozenset({"earnings.call-2"})
#: The most peers the note names.
PEER_LIMIT = 6

_DIRECTION_WORD = {"raise": "Raised", "cut": "Cut", "reaffirm": "Reaffirmed", "withdraw": "Withdrawn",
                   "mixed": "Mixed", "initiate": "First guide", "none": "No guide"}
_KPI_WORD = {"beat": "beat", "miss": "miss", "above_plan": "above plan", "below_plan": "below plan", "up": "up",
             "down": "down", "flat": "flat"}
_UNANSWERED_WORD = {"no_number": "no number given", "range_only": "range only", "follow_up": "offered a follow-up",
                    "deflected": "deflected"}
_CAPITAL_WORD = {"dividend": "Dividend", "buyback": "Buyback", "debt": "Debt", "m_and_a": "M&A", "other": "Other"}
_PROMISE_WORD = {"kept": "kept", "slipped": "slipped", "dropped": "dropped"}


def _num(v) -> str:
    if v is None:
        return ""
    f = float(v)
    return f"{f:,.0f}" if f.is_integer() and abs(f) >= 1000 else f"{f:g}"


def _amount(value, unit: str = "", high=None) -> str:
    """``value`` (to ``high`` when that is a different number) with its unit, as the quote wrote them."""
    if value is None:
        return ""
    text = _num(value) if high in (None, value) else f"{_num(value)}–{_num(high)}"
    return f"{text} {unit}".strip()


def guide_value(g: dict) -> tuple[str, bool]:
    """What a guide item shows and whether it is the quote's own words (a range kept as one number, or worded)."""
    low, high = g.get("low"), g.get("high")
    if g.get("words") and low is None and high is None:
        return g["words"], True
    point = low is not None and high in (None, low) or high is not None and low is None
    if point and not g.get("spread") and g.get("range_in_quote") is not False:
        return g.get("quote") or "", True
    text = _amount(low if low is not None else high, g.get("unit") or "", high)
    if g.get("spread"):
        text += f" ± {_num(g['spread'])} {g.get('spread_unit') or ''}".rstrip()
    return text, False


def kpi_direction(k: dict) -> str:
    """The KPI's direction word, or ``""`` when the quote does not say what it is compared with."""
    return _KPI_WORD.get(k.get("direction") or "", "") if k.get("compared") is True else ""


def _quarter(accession: str) -> str:
    """``AAPL:2026Q3+0000320193-26-000101`` -> ``2026Q3``."""
    head = str(accession or "").split("+", 1)[0]
    return head.split(":", 1)[1] if ":" in head else ""


def _cik_of(ticker: str) -> str | None:
    from revenuechaser.rcdata import read
    rows = read.fundamental_companies([ticker])
    return str(rows[0]["cik"]) if rows and rows[0].get("cik") else None


def peers(ticker: str) -> list[dict]:
    """Other names of ``ticker``'s industry with a read call: their guide direction (a note, never a score)."""
    from revenuechaser.core import universe
    from revenuechaser.core.gics_map import is_unclassified
    from revenuechaser.rcdata import read
    called = sorted({r["ticker"] for r in read.earnings_transcript_calls()} - {ticker})
    if not called:
        return []
    spine = universe.spine_gics([ticker, *called])
    own = spine.get(ticker)
    if own is None or is_unclassified(own.industry):
        return []
    same = [t for t in called if (p := spine.get(t)) is not None and p.industry == own.industry]
    if not same:
        return []
    ciks = {str(r["cik"]): r["ticker"] for r in read.fundamental_companies(same) if r.get("cik")}
    out = []
    for row in read.sec_reads(list(ciks), QUESTION):
        if row.get("prompt_version") not in AUDITED or not row.get("answer"):
            continue
        d = (row["answer"].get("guide_direction") or {}).get("value") or ""
        if d:
            out.append({"ticker": ciks.get(str(row["cik"]), ""), "quarter": _quarter(row.get("accession")),
                        "direction": d})
    out.sort(key=lambda p: (p["quarter"], p["ticker"]), reverse=True)
    return out[:PEER_LIMIT]


def card(ticker: str) -> dict:
    """The card's data for ``ticker``: ``state`` is ``shown``, ``none`` (no read, or no CIK) or ``not_audited``."""
    from revenuechaser.rcdata import read
    ticker = str(ticker).strip().upper()
    cik = _cik_of(ticker)
    rows = read.sec_reads([cik], QUESTION) if cik else []
    row = rows[0] if rows else None
    if row is None or not row.get("answer"):
        return {"ticker": ticker, "state": "none"}
    base = {"ticker": ticker, "quarter": _quarter(row.get("accession")), "prompt_version": row.get("prompt_version")}
    if row.get("prompt_version") not in AUDITED:
        return {**base, "state": "not_audited"}
    return {**base, "state": "shown", "answer": row["answer"], "peers": peers(ticker)}


# ── HTML ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _cite(item: dict, source_key: str = "source", quote_key: str = "quote") -> str:
    src, quote = item.get(source_key) or "", item.get(quote_key) or ""
    if not src:
        return ""
    kind = "release" if src.startswith("R") else "call"
    return (f'<details class="cc-q"><summary class="cc-src {kind}" aria-label="Source {esc(src)}">{esc(src)}</summary>'
            f'<blockquote>{esc(quote)}</blockquote></details>')


def _tag(text: str, cls: str = "") -> str:
    return f'<span class="cc-tag {cls}">{esc(text)}</span>' if text else ""


def _section(title: str, rows: list[str]) -> str:
    if not rows:
        return ""
    return f'<h3 class="cc-h">{esc(title)}</h3><ul class="cc-list">{"".join(rows)}</ul>'


def _row(main: str, tags: str = "", cite: str = "") -> str:
    return f'<li class="cc-row"><div class="cc-main">{main}{tags}</div>{cite}</li>'


def _guide_rows(a: dict) -> list[str]:
    out = []
    for g in a.get("guide") or []:
        value, worded = guide_value(g)
        basis = g.get("basis") if g.get("basis") in ("gaap", "adjusted") else ""
        head = f'<b>{esc(g.get("metric"))}</b> <span class="muted">{esc(g.get("period"))}</span> '
        val = f'<q class="cc-said">{esc(value)}</q>' if worded else f'<span class="cc-val">{esc(value)}</span>'
        tags = (_tag(basis.upper() if basis == "gaap" else "adjusted" if basis else "")
                + (_tag("call only", "warn") if g.get("in_release") is False else "")
                + (_tag("release says otherwise", "bad") if g.get("release_conflict") else ""))
        out.append(_row(head + val, tags, _cite(g)))
    return out


def _kpi_rows(a: dict) -> list[str]:
    out = []
    for k in a.get("segment_kpis") or []:
        d = kpi_direction(k)
        cls = "good" if d in ("beat", "above plan", "up") else "bad" if d in ("miss", "below plan", "down") else ""
        val = _amount(k.get("value"), k.get("unit") or "", k.get("value_high"))
        out.append(_row(f'<b>{esc(k.get("name"))}</b> <span class="cc-val">{esc(val)}</span>', _tag(d, cls),
                        _cite(k)))
    return out


def _simple(a: dict, field: str, text_key: str, amount_key: str | None = None) -> list[str]:
    out = []
    for it in a.get(field) or []:
        amount = _amount(it.get(amount_key), it.get("unit") or "") if amount_key else ""
        main = esc(it.get(text_key)) + (f' <span class="cc-val">{esc(amount)}</span>' if amount else "")
        out.append(_row(main, "", _cite(it)))
    return out


def _unanswered_rows(a: dict) -> list[str]:
    out = []
    for u in a.get("unanswered") or []:
        cites = _cite(u, "question_source", "question_quote") + _cite(u, "answer_source", "answer_quote")
        out.append(_row(esc(u.get("topic")), _tag(_UNANSWERED_WORD.get(u.get("label") or "", ""), "warn"), cites))
    return out


def _analyst_rows(a: dict) -> list[str]:
    out = []
    for f in a.get("analyst_figures") or []:
        val = _amount(f.get("value"), f.get("unit") or "", f.get("value_high"))
        out.append(_row(f'{esc(f.get("figure"))} <span class="cc-val">{esc(val)}</span>', _tag("analyst"), _cite(f)))
    return out


def _capital_rows(a: dict) -> list[str]:
    return [_row(f'{esc(c.get("item"))} <span class="cc-val">{esc(_amount(c.get("amount"), c.get("unit") or ""))}'
                 f'</span>', _tag(_CAPITAL_WORD.get(c.get("kind") or "", "")), _cite(c))
            for c in a.get("capital_actions") or []]


def _management_rows(a: dict) -> list[str]:
    out = []
    for m in a.get("management_change") or []:
        who = " ".join(x for x in (m.get("person"), m.get("role")) if x)
        tags = _tag(m.get("change") or "") + (_tag("8-K 5.02", "good") if m.get("item_502") else "")
        out.append(_row(f'{esc(who)} <span class="muted">{esc(m.get("effective"))}</span>', tags, _cite(m)))
    return out


def _promise_rows(a: dict) -> list[str]:
    rows = [_row(f'{esc(p.get("promise"))} <span class="muted">by {esc(p.get("due"))}</span>', "", _cite(p))
            for p in a.get("promises") or []]
    for s in a.get("promise_status") or []:
        word = _PROMISE_WORD.get(s.get("status") or "")
        if word:
            cls = "good" if word == "kept" else "bad"
            rows.append(_row(f'Last call\'s promise {esc(s.get("ref"))}', _tag(word, cls), _cite(s)))
    return rows


def html(c: dict) -> str:
    """The card's HTML (every value escaped); an empty string when there is no read of the name."""
    if c.get("state") == "none":
        return ""
    if c["state"] == "not_audited":
        return (f'<section class="cc" aria-label="Earnings call"><h3 class="cc-h">Earnings call {esc(c["quarter"])}'
                f'</h3><p class="muted">Read under {esc(c["prompt_version"])}, which is waiting for its audit, so '
                f'nothing is shown yet.</p></section>')
    a = c["answer"]
    d = (a.get("guide_direction") or {})
    dword = _DIRECTION_WORD.get(d.get("value") or "", "")
    head = (f'<div class="cc-top"><h3 class="cc-h">Earnings call {esc(c["quarter"])}</h3>'
            f'{_tag(dword, "dir") if dword else ""}{_cite(d) if d.get("source") else ""}</div>')
    checked = a.get("checked") or {}
    foot = (f'<p class="muted cc-foot">{int(checked.get("kept") or 0)} items, each checked against its source; '
            f'{int(checked.get("dropped") or 0)} the text did not support were left out. '
            f'Tap a source chip for its quote. {"R = release, " if checked.get("release") else ""}T = call turn.</p>')
    peer = ""
    if c.get("peers"):
        names = ", ".join(f'{esc(p["ticker"])} {esc(_DIRECTION_WORD.get(p["direction"], p["direction"]).lower())}'
                          f' ({esc(p["quarter"])})' for p in c["peers"])
        peer = f'<p class="muted cc-peer">Same industry, a note only: {names}.</p>'
    body = "".join((_section("Guide", _guide_rows(a)),
                    _section("Left out of the guide", _simple(a, "not_in_guide", "item")),
                    _section("One-offs", _simple(a, "one_offs", "item", "amount")),
                    _section("Segments and KPIs", _kpi_rows(a)),
                    _section("Not answered", _unanswered_rows(a)),
                    _section("Analyst figures", _analyst_rows(a)),
                    _section("Capital actions", _capital_rows(a)),
                    _section("Management", _management_rows(a)),
                    _section("Promises", _promise_rows(a))))
    if not body:
        body = '<p class="muted">The read found nothing the text supports.</p>'
    return f'<section class="cc" aria-label="Earnings call">{head}{body}{peer}{foot}</section>'


CSS = """
.cc{margin-top:14px;padding-top:12px;border-top:1px solid var(--border)}
.cc-top{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.cc-h{margin:10px 0 6px;font-size:12px;letter-spacing:.04em;text-transform:uppercase;color:var(--muted);font-weight:600}
.cc-top .cc-h{margin:0;color:var(--bright);font-size:13px}
.cc-list{list-style:none;margin:0;padding:0}
.cc-row{display:flex;flex-wrap:wrap;gap:4px 8px;align-items:flex-start;padding:6px 0;border-bottom:1px solid var(--border)}
.cc-main{flex:1 1 240px;min-width:0}
.cc-val{font-variant-numeric:tabular-nums;color:var(--bright);margin-left:4px}
.cc-said{font-style:italic;margin-left:4px}
.cc-tag{display:inline-block;margin-left:6px;padding:1px 8px;border-radius:999px;font-size:11.5px;
  border:1px solid var(--border);color:var(--muted)}
.cc-tag.warn{border-color:var(--amber);color:var(--amber)}
.cc-tag.good{border-color:#2e9e5b;color:#2e9e5b}
.cc-tag.bad{border-color:#d04a4a;color:#d04a4a}
.cc-tag.dir{color:var(--bright);border-color:var(--bright)}
.cc-q{display:inline-block}
.cc-q summary{list-style:none;cursor:pointer;min-height:28px;min-width:28px;padding:3px 8px;border-radius:8px;
  font-size:11.5px;border:1px solid var(--border);background:var(--input-bg);text-align:center}
.cc-q summary::-webkit-details-marker{display:none}
.cc-q[open]{display:block;flex-basis:100%}
.cc-q blockquote{margin:6px 0 2px;padding:6px 10px;border-left:3px solid var(--amber);color:var(--fg);font-size:13px}
.cc-foot,.cc-peer{margin:8px 0 0}
"""
