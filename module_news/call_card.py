"""The earnings call card under "News for one stock" (#1915): the newest call read of one name, every item cited.

Store-only: it reads the ``earnings.call`` answers (``read.sec_reads``) and the spine's industry, and never asks a
model. What it shows follows the first audit (7 Dec 2026, 30 calls, seed 1915) and the rules of the issue:

* **Audited prompts only.** An answer is shown only when its prompt version passed the audit (more than 5 % wrong
  numbers and no board shows it). A newer read under a prompt still waiting for its audit shows a short note instead.
* **Weak parts stay hidden.** A part of an audited read whose labels failed is left out and the foot says so
  (:data:`HIDDEN_PARTS`).
* **Every item carries its source** (``R3`` a release paragraph, ``T12`` a call turn) and its quote, behind a tap.
* **A range stays whole.** A guide with one number whose quote holds a range (``call_read.a_range``, read here
  and not stored) shows the quote's words, never the one end.
* **A KPI direction needs its comparison.** ``beat`` or ``up`` is shown only when the quote says what it is compared
  with (``compared``); otherwise the value stands alone.
* **A change carries its sign.** A KPI figure its quote calls a move ("declined 26%", "rose by $5.6 million") shows as
  ``−26 %`` or ``+5.6 USD million`` (:func:`change_sign`), never as if it were the level.
* **A figure its quote gives for a longer span says so** (#2889): "full year" or "year to date".
* **Prompt ``-5`` answers avo's questions** (#2719, 25 Dec 2026): the guide, the three main numbers against last year,
  the reason, the risks and what stayed unanswered, each quote with its speaker. A reason and the guide's direction stand
  only as a second look left them (:data:`SECOND_LOOK`); the half-answered questions missed their line and are not shown.
  An older read keeps its own sections until its company is read again.
* **The analysts' hard questions are their own read** (``earnings.hard``, #2889): the questions that name something weak,
  each as the analyst's own sentence, only for the same call; never a score. They replaced the ``pushback`` rows of
  ``earnings.against`` (#1932), half of which were plain questions (avo, 26 Dec 2026).
* **Peers are a note, never a score:** the guide direction of other names of the same industry, read the same way.
"""
from __future__ import annotations

import re
from datetime import timedelta

from revenuechaser.rcdata import call_quarter, call_read, call_second, hard_questions

QUESTION = "earnings.call"
#: Prompt versions whose audit passed (wrong numbers at most 5 %). ``-2``: 1.6 % wrong numbers (7 Dec 2026),
#: ``-4``: 0.6 % (8 Dec 2026), ``-5``: 2.1 % (8 of 384 guides and main numbers of 30 calls nobody had read, 27 Dec 2026).
AUDITED = frozenset({"earnings.call-2", "earnings.call-4", "earnings.call-5"})
#: The parts of an audited read whose labels were too often wrong, not shown (avo, 23 Dec 2026; ``-4``: at least
#: 23 of the 98 items of these three wrong, at most 24 of the other 382).
HIDDEN_PARTS = {"earnings.call-4": ("analyst_figures", "capital_actions", "one_offs")}
#: Reads whose direction and reasons need the second look (``earnings.call_second``): alone the direction was wrong in 5 of 30
#: calls and 9 of 64 reasons were none or another number's (27 Dec 2026). Without an audited one both are hidden.
SECOND_LOOK = {"earnings.call-5": ("guide_direction", "cause")}
SECOND = "earnings.call_second"
#: The second looks that passed on calls nobody had read, by prompt version and model: 2 of 53 reasons wrong, 27 Dec 2026.
AUDITED_SECOND = frozenset({("earnings.call_second-1", "evren-deepseek-v4.1-flash-nothink")})
#: Reads whose half-answered questions are not shown: 8 of 32 were in fact answered, 1 of the 25 not answered at all (26 Dec 2026).
HALF_ANSWERED_HIDDEN = frozenset({"earnings.call-5"})
#: Reads whose risks stand without their "new" mark: wrong on 6 of the 45 a reader could judge (27 Dec 2026).
NEW_MARK_HIDDEN = frozenset({"earnings.call-5"})
#: Where ``call_read`` cuts a reason, a risk, a topic and a promise.
TEXT_LIMIT = 200
#: What the foot calls a hidden part.
_PART = {"analyst_figures": "analyst figures", "capital_actions": "capital actions", "one_offs": "one-offs",
         "cause": "reasons", "risks": "risks", "unanswered": "unanswered questions",
         "key_numbers": "main numbers", "guide_direction": "the guide's direction", "half_answered": "half-answered questions",
         "new_mark": 'the "new" mark of a risk'}
#: Whether an item is shown whose turn the provider gives another role than the model read; the sample decides (#2719).
SHOW_ROLE_DIFFERS = True
#: Fields no section draws, under any prompt: the foot counts none of them (#2790 point 4).
UNDRAWN = ("reported", "reconciliation", "call_format", "tone_prepared", "tone_answers", "roles_differ")
#: The analysts' hard questions (#2889), shown only for a prompt version and model that were tried on unused calls:
#: ``-1`` showed 78 turns of 29 calls, 8 of them plain questions (25 Dec 2026); avo chose it for the cards on 26 Dec 2026.
HARD = "earnings.hard"
AUDITED_HARD = frozenset({("earnings.hard-1", "evren-deepseek-v4.1-flash-nothink")})
#: The most peers the note names.
PEER_LIMIT = 6

_DIRECTION_WORD = {"raise": "Raised", "cut": "Cut", "reaffirm": "Reaffirmed", "withdraw": "Withdrawn",
                   "mixed": "Mixed", "initiate": "First guide", "none": "No guide"}
_KPI_WORD = {"beat": "beat", "miss": "miss", "above_plan": "above plan", "below_plan": "below plan", "up": "up",
             "down": "down", "flat": "flat"}
#: The span a KPI's quote names when it is longer than the quarter (#2889).
_PERIOD_WORD = {"full_year": "full year", "year_to_date": "year to date"}
_UNANSWERED_WORD = {"no_number": "no number given", "range_only": "range only", "follow_up": "offered a follow-up",
                    "deflected": "deflected", "unclear": "no clear answer"}
_CAPITAL_WORD = {"dividend": "Dividend", "buyback": "Buyback", "debt": "Debt", "m_and_a": "M&A", "other": "Other"}
_PROMISE_WORD = {"kept": "kept", "slipped": "slipped", "dropped": "dropped"}


def _num(v) -> str:
    if v is None:
        return ""
    f = float(v)
    return f"{f:,.0f}" if f.is_integer() and abs(f) >= 1000 else f"{f:g}"


def _amount(value, unit: str = "", high=None) -> str:
    """``value`` (to ``high`` when that is a different number) with its unit, as the quote wrote them; from ``high``
    when only that end is present, as :func:`guide_value` does (BC-NEWS-F9)."""
    if value is None:
        value, high = high, None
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
    # A range, or a figure that the words leave open to one side ("up to 2 gigawatts"), is never shown as a plain number.
    if point and not g.get("spread") and (call_read.a_range(g.get("quote") or "")
                                          or low is not None and high is not None and call_read.one_end(low, g.get("quote") or "", g.get("unit") or "")):
        return g.get("quote") or "", True
    text = _amount(low if low is not None else high, g.get("unit") or "", high)
    if (low is None) != (high is None):
        side = call_read.one_end(high if low is None else low, g.get("quote") or "", g.get("unit") or "")
        if side == call_read.NEGATED:                       # "will not exceed $2 billion": the words know which side it is
            return g["quote"], True
        text = f"{side} {text}" if side == ("at least" if high is None else "up to") else text
    if g.get("spread"):
        text += f" ± {_num(g['spread'])} {g.get('spread_unit') or ''}".rstrip()
    return text, False


def kpi_direction(k: dict) -> str:
    """The KPI's direction word, or ``""`` when the quote does not say what it is compared with."""
    return _KPI_WORD.get(k.get("direction") or "", "") if k.get("compared") is True else ""


_UP = (r"increas(?:ed?|es|ing)|grew|grow(?:th|n|s|ing)?|r[oi]sen?|rises|gain(?:ed|s)?|improv(?:ed|ement|es|ing)"
       r"|(?<!made )(?<!make )(?<!makes )(?<!making )up|expan(?:ded|sion)|climb(?:ed|s|ing)?|surg(?:ed|es|ing)"
       r"|jump(?:ed|s|ing)?")
_DOWN = r"decreas(?:ed?|es|ing)|declin(?:ed?|es|ing)|down|fell|dropp?(?:ed)?|contract(?:ed|ion)|reduc(?:ed|tion)"
_MOVE_WORD = re.compile(rf"\b(?:(?P<up>{_UP})|(?P<down>{_DOWN}))\b", re.I)
#: Words of a move that only name what moved: a part of a compound ("reduced start-up costs"), or the one right after the
#: move's own word ("grew contracted revenue", "a reduction in our growth CapEx"). Further on they are a move of their own
#: ("rose and then contracted again by 5%").
_COMPOUND = re.compile(r"(?<=-)\w+|\w+-\w+")
_NAMES_IT = re.compile(rf"\b(?:{_UP}|{_DOWN})\s+(?:in\s+)?(?:(?:our|the|its)\s+)?(?P<name>growth|contracted)"
                       rf"\s+(?!(?:by|of|in|and|or|but|then|\w+ly|{_UP}|{_DOWN})\b)[a-z]", re.I)
_ABOUT = r"(?:approximately|about|around|nearly|almost|roughly|over|more than|slightly|another|(?:US)?\$|RMB|BRL|\s)*"
#: The move's word right before the figure ("declined 26%", "growth of $0.55"), or a few words and then "by" ("reduced
#: revenue from X by nearly 50%"). "Lower margin of 20%" and "down at 74%" may be levels, so they get no sign.
_MOVED = re.compile(rf"\b(?:(?P<up>{_UP})|(?P<down>{_DOWN}))\b(?:\s+(?:by|of)\b"
                    rf"|(?:(?!\b(?:to|driven|led|offset|helped|supported|impacted|fueled)\b)[^\d,;.$]){{1,50}}?\bby\b)?"
                    rf"\s*{_ABOUT}$", re.I)


#: "an increase in same-store sales of 2.5%".
_MOVE_IN = re.compile(rf"\b(?:an?|the)\s+(?:(?P<up>increase|improvement)|(?P<down>decrease|decline|reduction))\s+in\b"
                      rf"(?:(?!\bto\b)[^\d,;.$]){{1,50}}?\bof\s*{_ABOUT}$", re.I)
#: The words that end the search between a figure and its move word.
_LITTLE = r"of|to|and|or|on|in|with|from|as|by|due|for|versus|vs|than|margins?"
#: A percentage named as a move after it ("a 68% increase in", "7.1% net sales growth", "12% higher"). A little word,
#: a margin or a word that turns the move round ends the search: "20% margin on lower sales" is a level, and "5%
#: slower growth" or "5% growth slowed" has no sign to show (#3158).
_MOVE_AFTER = re.compile(
    r"\s*(?:%|percent)(?:\s+(?:(?P<up>higher)|(?P<down>lower))\b"
    rf"|(?:\s+(?!(?:{_LITTLE}"
    r"|(?:after|despite|following|negative|slower|weaker|less|no|not)(?!-))\b)[a-z][\w-]*){0,3}?"
    r"\s+(?:(?P<up2>increase|growth(?!\s+(?:slowed|slowing|fell|declined|dropped)\b))|(?P<down2>decrease|decline|reduction))s?\b)", re.I)
#: The figure before an "and N%": "a decline of 4% on a reported basis and 5%" names two moves with one word.
_SECOND = re.compile(rf"\d[\d.,]*\s*(?:%|percent)[^\d.,;$]{{0,40}}\band\s*{_ABOUT}$", re.I)
#: The second figure is a level, or has a move word of its own ("fell 8% and 5% growth slowed", #3158).
_LEVEL_AFTER = re.compile(r"\s*(?:%|percent)(?:\s+(?:of|margins?|came|coming|was|were)"
                          rf"|(?:\s+(?!(?:{_LITTLE})\b)[a-z][\w-]*){{0,3}}?\s+(?:growth|negative|slower|weaker|less|no|not)(?!-))\b", re.I)


def change_sign(k: dict) -> str:
    """``"+"`` or ``"−"`` when the quote names the KPI's figure as a move, not a level; else ``""``."""
    value, quote = k.get("value"), k.get("quote") or ""
    if value is None or value <= 0:
        return ""
    at = re.search(rf"(?<![\d.,]){re.escape(f'{value:,.10g}')}(?:\.0+)?(?![\d]|[.,]\d)", quote.replace("‑", "-"))
    if at is None:
        return ""
    before, after = quote[:at.start()], quote[at.end():]
    m = _MOVED.search(before) or _MOVE_IN.search(before)
    if m is None and (n := _MOVE_AFTER.match(after)):
        return "+" if n["up"] or n["up2"] else "−"
    if m is None and (first := _SECOND.search(before)) and not _LEVEL_AFTER.match(after):
        m = _MOVED.search(before[:first.start()])
    # "rose and then fell by 5%", "the decline improved by 100 basis points": two moves that differ give no sign (#3512).
    if m is None:
        return ""
    names = {n.start("name") for n in _NAMES_IT.finditer(m[0])}
    moves = (w for w in _MOVE_WORD.finditer(m[0]) if not w.start() or not (w.start() in names or _COMPOUND.match(m[0], w.start())))
    if len({bool(w["up"]) for w in moves}) > 1:
        return ""
    return "+" if m["up"] else "−"


def _quarter(accession: str) -> str:
    """``AAPL:2026Q3+0000320193-26-000101`` -> ``2026Q3``."""
    head = str(accession or "").split("+", 1)[0]
    return head.split(":", 1)[1] if ":" in head else ""


def _when(ticker: str, cik: str, quarter: str) -> dict:
    """``date``: the day the call's quarter was reported, None when the store or the call's words cannot say; ``older``: the company has
    reported two or more quarters since (#3007; avo, 27 Dec 2026: show it, with its date and "older call")."""
    from revenuechaser.rcdata import read
    from revenuechaser.rcdata.build.fundamentals.av_earnings import label_of
    calendar = next(iter(read.fiscal_calendar([ticker])), None) or {}
    ours, last = call_quarter.number(quarter), call_quarter.number(calendar.get("latest_label"))
    if ours is None or last is None:
        return {"date": None, "older": False}
    labels = [quarter]
    if ours < last:
        # Alpha Vantage can store the newest call under the company's own name for the quarter, a year lower (#3242).
        labels = call_quarter.readings(quarter, calendar, read.earnings_transcript([ticker], quarter),
                                       next(iter(read.form_release([cik])), None))
    behind = min(last - call_quarter.number(label) for label in labels)
    if len(labels) > 1:
        return {"date": None, "older": behind >= 2}
    month = calendar.get("fiscal_year_end_month")

    def label(end) -> str | None:
        # A year that ends in the first days of February is month 2 in the calendar, while its quarters are stored a month
        # earlier, as 31 October (OXM, VNCE: #3198). Only an end without a label of its own is read that way.
        return label_of(end, month) or (label_of(end + timedelta(days=28), month) if end else None)
    day = calendar.get("latest_report_date") if behind == 0 else next(
        (r["report_date"] for r in read.earnings_report_history(cik) if label(r["period_end"]) == labels[0]), None)
    return {"date": day, "older": behind >= 2}


def _cik_of(ticker: str) -> str | None:
    from revenuechaser.rcdata import read
    rows = read.fundamental_companies([ticker])
    return str(rows[0]["cik"]) if rows and rows[0].get("cik") else None


def _direction(answer: dict) -> str:
    """The guide's direction, or "". ``none`` beside guide rows is no "No guide": the model also writes it for a guide
    that is not compared with the last one (#2816). A guide row the check dropped counts too: it was read, so whether
    there is a guide is unknown."""
    value = (answer.get("guide_direction") or {}).get("value") or ""
    read = answer.get("guide") or any(d.get("field") == "guide" for d in answer.get("dropped") or [])
    return "" if value == "none" and read else value


def _second_looks(rows: list[dict]) -> dict[str, dict]:
    """The second look at each of these ``earnings.call`` rows that needs one and has an audited one of the same call, by CIK.
    A look from before the call was read again still counts: it judged that call's own lines and was never told the first direction."""
    from revenuechaser.rcdata import read
    calls = {str(r["cik"]): r.get("accession") for r in rows if r.get("prompt_version") in SECOND_LOOK}
    return {str(r["cik"]): r["answer"] for r in (read.sec_reads(list(calls), SECOND) if calls else [])
            if r.get("answer") and (r.get("prompt_version"), r.get("model")) in AUDITED_SECOND
            and r.get("accession") == calls.get(str(r["cik"]))}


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
    rows = [r for r in read.sec_reads(list(ciks), QUESTION) if r.get("prompt_version") in AUDITED and r.get("answer")]
    looks = _second_looks(rows)
    for row in rows:
        answer = row["answer"]
        if row["prompt_version"] in SECOND_LOOK:
            answer = call_second.settle(answer, looks.get(str(row["cik"])))
        d = _direction(answer)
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
    quarter = _quarter(row.get("accession"))
    base = {"ticker": ticker, "quarter": quarter, "prompt_version": row.get("prompt_version"),
            **_when(ticker, cik, quarter)}
    if row.get("prompt_version") not in AUDITED:
        return {**base, "state": "not_audited"}
    hidden, whole, unconfirmed = HIDDEN_PARTS.get(row["prompt_version"], ()), row["answer"], 0
    if row["prompt_version"] in SECOND_LOOK:
        look = _second_looks([row]).get(str(row["cik"]))
        if look is None and (whole.get("cause") or (whole.get("guide_direction") or {}).get("value")):
            hidden = (*hidden, *SECOND_LOOK[row["prompt_version"]])
        elif look is not None:
            whole = call_second.settle(whole, look)
            unconfirmed = len(row["answer"].get("cause") or []) - len(whole["cause"])
            if (row["answer"].get("guide_direction") or {}).get("value") and not whole["guide_direction"]["value"]:
                hidden = (*hidden, "guide_direction")               # the two readings differ: the foot says it is not shown
    answer = {k: v for k, v in whole.items() if k not in hidden}
    if row["prompt_version"] in HALF_ANSWERED_HIDDEN:
        answer["unanswered"] = [u for u in answer.get("unanswered") or [] if u.get("settled") == "no"]
    if row["prompt_version"] in NEW_MARK_HIDDEN:
        answer["risks"] = [{**r, "new": False} for r in answer.get("risks") or []]
    if not SHOW_ROLE_DIFFERS:
        answer = {k: [i for i in v if not (isinstance(i, dict) and call_read.role_differs(i))] if isinstance(v, list) else v
                  for k, v in answer.items()}
    if answer.get("checked"):
        # an item cut by its list's cap is not in the count of dropped ones (``call_read.OVER``)
        dropped = [d for d in answer.get("dropped") or [] if d.get("field") in (*hidden, *UNDRAWN)
                   and d.get("why") != "over MAX_ITEMS"]
        answer["checked"] = {**answer["checked"],
                             "dropped": int(answer["checked"].get("dropped") or 0) - len(dropped) + unconfirmed}
    return {**base, "state": "shown", "answer": answer,
            "hidden": [*hidden, *(part for part, versions in (("half_answered", HALF_ANSWERED_HIDDEN), ("new_mark", NEW_MARK_HIDDEN))
                                  if row["prompt_version"] in versions)],
            "peers": peers(ticker),
            "hard": hard(cik, row.get("accession"))}


def hard(cik: str, accession) -> list[dict]:
    """The hard questions of the same call (``accession`` without its release), [] when it has no complete read."""
    from revenuechaser.rcdata import read
    rows = read.sec_reads([cik], HARD)
    row = rows[0] if rows else None
    if (row is None or row.get("status") != "ok" or (row.get("prompt_version"), row.get("model")) not in AUDITED_HARD
            or row.get("accession") != str(accession or "").split("+")[0]):
        return []
    return hard_questions.shown(row["document"], row["answer"])


# ── The card's blocks ───────────────────────────────────────────────────────────────────────────────────────────
# The page builds the card from these with ``textContent`` only: stored text is never parsed as HTML on the board
# (the News page's rule, ``test_report``). A row is ``parts`` (text runs with a style), ``tags`` and ``cites``.
def _t(text, cls: str = "") -> dict:
    return {"t": str(text or ""), "c": cls}


def _cite(item: dict, source_key: str = "source", quote_key: str = "quote") -> list[dict]:
    src = item.get(source_key) or ""
    if not src:
        return []
    quote, who = item.get(quote_key) or "", item.get(quote_key.replace("quote", "speaker"))
    return [{"src": src, "quote": f"{who}: “{quote}”" if who else quote, "kind": "release" if src.startswith("R") else "call"}]


def _tags(*pairs) -> list[dict]:
    return [_t(text, cls) for text, cls in pairs if text]


def _row(parts: list[dict], tags: list[dict] | None = None, cites: list[dict] | None = None) -> dict:
    return {"parts": [p for p in parts if p["t"]], "tags": tags or [], "cites": cites or []}


def _guide_rows(a: dict) -> list[dict]:
    out = []
    for g in a.get("guide") or []:
        value, worded = guide_value(g)
        basis = {"gaap": "GAAP", "adjusted": "adjusted"}.get(g.get("basis") or "", "")
        out.append(_row([_t(g.get("metric"), "b"), _t(g.get("period"), "muted"),
                         _t(value, "said" if worded else "val")],
                        _tags((basis, ""), ("call only" if g.get("in_release") is False else "", "warn"),
                              ("release says otherwise" if g.get("release_conflict") else "", "bad")),
                        _cite(g)))
    return out


def _kpi_rows(a: dict) -> list[dict]:
    out = []
    for k in a.get("segment_kpis") or []:
        d = kpi_direction(k)
        cls = "good" if d in ("beat", "above plan", "up") else "bad" if d in ("miss", "below plan", "down") else ""
        value = change_sign(k) + _amount(k.get("value"), k.get("unit") or "", k.get("value_high"))
        span = _PERIOD_WORD.get(call_read.quote_period(k.get("quote") or ""), "")
        out.append(_row([_t(k.get("name"), "b"), _t(value, "val")], _tags((span, "warn"), (d, cls)), _cite(k)))
    return out


def _number_rows(a: dict) -> list[dict]:
    """The main numbers: the level, its change against last year or last year's figure, and the span when it is not the quarter."""
    out = []
    for k in a.get("key_numbers") or []:
        change = k.get("change")
        side = "" if change is None else "−" if change < 0 else "+"
        vs = [f"{side}{_amount(abs(change), k.get('change_unit') or '')} vs last year"] if side else []
        vs += [f"{_amount(k['prior'], k.get('unit') or '')} a year ago"] if k.get("prior") is not None else []
        span = _PERIOD_WORD.get(k.get("period") or "", "period not stated" if k.get("period") == "unclear" else "")
        out.append(_row([_t(k.get("name"), "b"), _t(_amount(k.get("value"), k.get("unit") or "", k.get("value_high")), "val"),
                         _t(", ".join(vs), "muted")], _tags((span, "warn")),
                        _cite(k) + (_cite(k, "compared_at", "compared_quote") if k.get("compared_quote") else [])))
    return out


def _whole(text) -> str:
    """A text that the read cut at its length limit ends after a whole word, with a mark."""
    text = str(text or "")
    return text if len(text) < TEXT_LIMIT else text[:TEXT_LIMIT].rsplit(None, 1)[0].rstrip(",;:") + " …"


def _cause_rows(a: dict) -> list[dict]:
    return [_row([_t(c.get("subject"), "b"), _t(_whole(c.get("reason")))],
                 _tags((c.get("direction") or "", "good" if c.get("direction") == "up" else "bad")), _cite(c))
            for c in a.get("cause") or []]


def _risk_rows(a: dict) -> list[dict]:
    return [_row([_t(_whole(x.get("risk")))], _tags(("new" if x.get("new") else "", "bad")), _cite(x)) for x in a.get("risks") or []]


def _simple(a: dict, field: str, text_key: str, amount_key: str | None = None) -> list[dict]:
    return [_row([_t(_whole(it.get(text_key))), _t(_amount(it.get(amount_key), it.get("unit") or "") if amount_key else "",
                                           "val")], [], _cite(it))
            for it in a.get(field) or []]


def _unanswered_rows(a: dict) -> list[dict]:
    return [_row([_t(_whole(u.get("topic")))], _tags((_UNANSWERED_WORD.get(u.get("label") or "", ""), "warn")),
                 _cite(u, "question_source", "question_quote") + _cite(u, "answer_source", "answer_quote"))
            for u in a.get("unanswered") or []]


def _analyst_rows(a: dict) -> list[dict]:
    return [_row([_t(f.get("figure")), _t(_amount(f.get("value"), f.get("unit") or "", f.get("value_high")), "val")],
                 _tags(("analyst", "")), _cite(f))
            for f in a.get("analyst_figures") or []]


def _capital_rows(a: dict) -> list[dict]:
    return [_row([_t(c.get("item")), _t(_amount(c.get("amount"), c.get("unit") or ""), "val")],
                 _tags((_CAPITAL_WORD.get(c.get("kind") or "", ""), "")), _cite(c))
            for c in a.get("capital_actions") or []]


def _management_rows(a: dict) -> list[dict]:
    return [_row([_t(" ".join(x for x in (m.get("person"), m.get("role")) if x)), _t(m.get("effective"), "muted")],
                 _tags((m.get("change") or "", ""), ("8-K 5.02" if m.get("item_502") else "", "good")), _cite(m))
            for m in a.get("management_change") or []]


#: A due date that reads with "by" in front: a year, a quarter, a month, a half or an end. Any other stands as it was said.
_TAKES_BY = re.compile(r"(?:\d|'\d|the\b|q[1-4]|h[12]|[12]h|fy|fiscal|calendar|year|end\b|mid|early|late\b|next|this|first|second|third|fourth"
                       r"|spring|summer|fall\b|autumn|winter|january|february|march|april|may\b|june|july|august|september|october|november|december"
                       r"|(?:jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b)", re.I)


def _due(promise: str, due: str) -> str:
    """The date beside a promise, once: nothing when the promise's own words name it."""
    if re.search(rf"(?<!\w){re.escape(due)}(?!\w)", promise):
        return ""
    return f"by {due}" if _TAKES_BY.match(due) else due


def _promise_rows(a: dict) -> list[dict]:
    rows = [_row([_t(_whole(p.get("promise"))), _t(_due(p.get("promise") or "", p.get("due") or ""), "muted")], [], _cite(p))
            for p in a.get("promises") or []]
    for s in a.get("promise_status") or []:
        word = _PROMISE_WORD.get(s.get("status") or "")
        if word:
            rows.append(_row([_t(f"Last call's promise {s.get('ref')}")], _tags((word, "good" if word == "kept" else
                                                                                   "bad")), _cite(s)))
    return rows


def _hard_rows(questions: list[dict] | None) -> list[dict]:
    """The analyst's sentence; its words for the weak point stand behind the chip."""
    return [_row([_t(q["sentence"] or q["words"], "said")], [], _cite({**q, "quote": q["words"]})) for q in questions or []]


def blocks(c: dict) -> dict | None:
    """What the page draws for the card, as plain text runs; None when there is no read of the name."""
    if c.get("state") == "none":
        return None
    title = f"Earnings call {c.get('quarter') or ''}".strip()
    if day := c.get("date"):
        title += f" · {day.day} {day:%b %Y}"
    older = ("older call" if c.get("older") else "", "warn")
    if c["state"] == "not_audited":
        return {"title": title, "tags": _tags(older), "cites": [], "sections": [], "peer": "",
                "note": f"Read under {c['prompt_version']}, which is waiting for its audit, so nothing is shown yet.",
                "foot": ""}
    a = c["answer"]
    d = a.get("guide_direction") or {}
    sections = [{"title": t, "rows": rows} for t, rows in (
        ("Guide", _guide_rows(a)), ("Left out of the guide", _simple(a, "not_in_guide", "item")),
        ("Main numbers", _number_rows(a)), ("Why", _cause_rows(a)), ("Risks", _risk_rows(a)),
        ("One-offs", _simple(a, "one_offs", "item", "amount")), ("Segments and KPIs", _kpi_rows(a)),
        ("Not answered", _unanswered_rows(a)), ("Analyst figures", _analyst_rows(a)),
        ("Capital actions", _capital_rows(a)), ("Management", _management_rows(a)), ("Promises", _promise_rows(a)),
        ("Hard questions", _hard_rows(c.get("hard"))))
        if rows]
    checked = a.get("checked") or {}
    parts = [_PART.get(p, p) for p in c.get("hidden") or ()]
    names = " and ".join(x for x in (", ".join(parts[:-1]), *parts[-1:]) if x)
    left = f"{names[0].upper()}{names[1:]} of this read are not shown. " if names else ""
    peer = ""
    if c.get("peers"):
        peer = "Same industry, a note only: " + ", ".join(
            f"{p['ticker']} {_DIRECTION_WORD.get(p['direction'], p['direction']).lower()} ({p['quarter']})"
            for p in c["peers"]) + "."
    return {"title": title, "tags": _tags(older, (_DIRECTION_WORD.get(_direction(a), ""), "dir")),
            "cites": _cite(d) if d.get("source") else [], "sections": sections, "peer": peer,
            "note": "" if sections else ("Nothing to show from this read." if left else
                                        "The read found nothing the text supports."),
            "foot": (f"{sum(1 for s in sections for x in s['rows'] if x['cites'])} items, each checked against its source; "
                     f"{int(checked.get('dropped') or 0)} the text did not support were left out. {left}"
                     f"Tap a source chip for its quote. "
                     f"{'R = release, ' if checked.get('release') else ''}T = call turn.")}


#: Draws :func:`blocks` into ``#tq-call`` with ``textContent`` only (the page's rule: stored text is never HTML).
JS = r"""
function ccEl(tag, cls, text){ var e = document.createElement(tag); if(cls) e.className = cls;
  if(text != null) e.textContent = text; return e; }
function ccTags(box, tags){ (tags || []).forEach(function(g){ box.appendChild(ccEl('span', 'cc-tag ' + (g.c || ''), g.t)); }); }
function ccCites(box, cites){ (cites || []).forEach(function(q){
  var d = ccEl('details', 'cc-q'), s = ccEl('summary', 'cc-src ' + q.kind, q.src);
  s.setAttribute('aria-label', 'Source ' + q.src); d.appendChild(s); d.appendChild(ccEl('blockquote', null, q.quote));
  box.appendChild(d); }); }
function ccDraw(box, b){
  box.textContent = ''; if(!b) return;
  var sec = ccEl('section', 'cc'); sec.setAttribute('aria-label', 'Earnings call');
  var top = ccEl('div', 'cc-top'); top.appendChild(ccEl('h3', 'cc-h', b.title)); ccTags(top, b.tags); ccCites(top, b.cites);
  sec.appendChild(top);
  (b.sections || []).forEach(function(s){
    sec.appendChild(ccEl('h3', 'cc-h', s.title)); var ul = ccEl('ul', 'cc-list');
    s.rows.forEach(function(r){
      var li = ccEl('li', 'cc-row'), m = ccEl('div', 'cc-main');
      r.parts.forEach(function(p){ m.appendChild(ccEl(p.c === 'said' ? 'q' : p.c === 'b' ? 'b' : 'span',
        p.c === 'val' ? 'cc-val' : p.c === 'said' ? 'cc-said' : p.c === 'muted' ? 'muted' : null, p.t));
        m.appendChild(document.createTextNode(' ')); });
      ccTags(m, r.tags); li.appendChild(m); ccCites(li, r.cites); ul.appendChild(li);
    });
    sec.appendChild(ul);
  });
  if(b.note) sec.appendChild(ccEl('p', 'muted', b.note));
  if(b.peer) sec.appendChild(ccEl('p', 'muted cc-peer', b.peer));
  if(b.foot) sec.appendChild(ccEl('p', 'muted cc-foot', b.foot));
  box.appendChild(sec);
}
"""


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
