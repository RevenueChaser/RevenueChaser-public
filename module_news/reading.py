"""The hourly reading of the headline flow (#1234): EVREN reads the stored tape, and its reading is stored.

avo, 21 Nov 2026 (decision A on #1234): the EVREN model — no quota, no fee — reads the news stream hourly, and
**its reading is stored as fixed-schema fields where every field carries the sentence it came from**. Not a paid
model, and not free-text prose: a paragraph nobody can check is the thing this shape refuses.

The shape, and why it is this shape
-----------------------------------
One row per ``(window_end, field)`` of :data:`FIELDS` in ``boards/news.duckdb`` (``news_reading``). A field is a
**row, not a column**, so its sentence cannot be optional: every row carries ``quote`` (the sentence) and
``headline_id`` (the headline it was copied from): :func:`parse` drops a field whose quote does not occur in that
headline, and :func:`store` refuses a row whose quote or headline id is empty (BC-NEWS-F10). A model answer that names a headline the window did not hold, or writes a sentence of
its own, stores **nothing for that field** — it is counted in ``unsourced`` and said in the job's note. So a
stored reading is always traceable to the tape, and a reading that could not be traced is absent rather than
pretty.

The window is one clock hour, the hour that has just finished (``window_end`` is the hour boundary). A second
pass over the same hour upserts the same rows rather than writing a second reading, so the hourly timer, the
board's Fetch and a manual run cannot triple-count an hour.

A pass that could not start ("store busy") leaves its hour unread, so each pass also reads the finished hours
after the newest stored reading, at most :data:`CATCH_UP_HOURS` back (:func:`pending`, #1969).

A second reading (#3044)
------------------------
About a third of an hour's headlines are stored after its reading: X posts and Finnhub's come hours later. So an hour is
read once more, :data:`SECOND_AFTER_HOURS` after it ended, when enough new ones came in (:func:`second_pending`; avo,
27 Dec 2026). The first reading stays as it was, for a backtest that asks what was known then; the second has its own
table (``news_reading_second``), and :func:`api_rows` serves it as the hour's reading with the first one inside it.

An hour too long for one reply (#3389)
--------------------------------------
The writer thinks inside :data:`MAX_TOKENS`, so a long hour can end with no answer, or with half of one. Its headlines are then
asked in two halves, and a half that is cut too in two again (:data:`HALVINGS`), and :func:`_merge` makes one reading of the
answers. The hour is stored whole or not at all. One that is still cut is left: its second reading is not asked again.

What it costs
-------------
One call an hour (one for each missed hour a pass catches up, at most :data:`CATCH_UP_HOURS`, and one for a second reading; an
hour that is halved takes up to seven), to the writer :mod:`core.llm_jobs` holds for the job ``news.reading`` — EVREN by default, which
has no fee and no call cap. An hour with no stored headline asks nothing at all. A paid writer is refused here
even when the Settings page names one: a scheduled pass is a standing cost, and a paid run needs avo's own word
each time (``CLAUDE.md``, Keys), so the pass stores nothing and says so unless it is started with
``allow_paid``.

Nothing here fetches a headline: the window is read from the board's own store
(:mod:`module_news.store_reads`), which the News passes fill.
"""
from __future__ import annotations

import json
import re
import time

from revenuechaser.core import llm_backup, llm_jobs, llm_writers, rawstore
from revenuechaser.module_news import store_reads

#: The LLM job id; its ``(provider, model)`` pair is the Settings choice (``core.llm_jobs``), EVREN by default.
JOB = "news.reading"
PROMPT_VERSION = "news.reading.v2"
#: The window: the clock hour that has just finished.
WINDOW_S = 3600
#: A pass also reads the finished hours an earlier pass did not reach, at most this many back (#1969): a pass that
#: ended "store busy" leaves its hour unread, and the next pass reads only its own hour.
CATCH_UP_HOURS = 6
#: An hour is read again this long after it ended, when at least this many headlines, and this part of the number read, are
#: new (#3044). Measured 27 Dec 2026 on 429 hours: 94 % of the headlines are stored by then, and 153 hours qualify.
SECOND_AFTER_HOURS = 4
SECOND_MIN_NEW = 3
SECOND_MIN_PART = 0.25
#: ``news_meta``'s list of the hours (their ends) whose second answer held nothing to store (#3198) or was cut (#3389).
ASKED_KEY = "reading_second_empty"
#: At most this many headlines go into one call, newest first (an hour of the broad tape runs to a few hundred).
MAX_HEADLINES = 200
#: EVREN thinks inside ``max_tokens`` (its floor is 4096, ``core.providers.evren``). Measured 7 Dec 2026 18:20: a
#: 61-headline hour spent 3669 of 4096 on thinking and the JSON was cut mid-quote, so nothing was stored (#1950).
MAX_TOKENS = 8_192
#: How often an hour whose reply is cut at :data:`MAX_TOKENS` is halved: at most four parts, so 200 headlines go 50 at a time.
HALVINGS = 2
#: The longest a stored value may be; a field is a short answer, never a paragraph.
MAX_VALUE = 240
MAX_QUOTE = 400

#: The fixed schema: the field name, what it asks, and its closed value set (empty: short free text).
FIELDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "tone": ("the tape's tone in this hour", ("risk_on", "risk_off", "mixed", "quiet")),
    "driver": ("the one thing moving the tape, in a few words", ()),
    "macro": ("what the macro, data or central-bank headlines said", ()),
    "rates": ("what the headlines say about yields or rate expectations", ()),
    "most_named": ("the ticker the hour named most, as a symbol", ()),
    "surprise": ("the headline of the hour that was not expected", ()),
    "watch": ("what to watch in the next hours, from these headlines alone", ()),
}

#: Fields the form asks for whenever the window holds a headline (#1916): the tape's tone ("quiet" when little moves)
#: and the name it mentions most can be read from one headline. Measured 7 Dec 2026: with "an omitted field is a
#: correct answer" alone, EVREN answered ``{}`` for windows of 3 and 1 headlines, and nothing was stored.
REQUIRED = ("tone", "most_named")

SYSTEM = (
    "You read a market news tape and fill a fixed form. You never add a field, never write a sentence of your "
    "own as evidence, and never guess. Answer with one JSON object whose keys are the form's field names. Each "
    "value is an object with three keys: \"value\" (your short answer), \"headline_id\" (the id of the one "
    "headline that shows it) and \"quote\" (that headline's own words, copied exactly, nothing added and nothing "
    "paraphrased). Always answer the fields marked (always answer) when the list holds at least one headline: "
    "tone is \"quiet\" when little moves, and most_named is the ticker the headlines name most, as a symbol, quoted "
    "from a headline that names it. Leave any other field out entirely when no headline in the list supports it — "
    "an omitted field is a correct answer there, an unsupported one is not."
)


def window(now: float | None = None) -> tuple[float, float]:
    """``(start, end)`` of the hour that has just finished: both on the hour, so a re-run upserts its own rows."""
    end = float(int((time.time() if now is None else float(now)) // WINDOW_S) * WINDOW_S)
    return end - WINDOW_S, end


def pending(now: float | None = None) -> list[tuple[float, float]]:
    """The hours this pass reads, oldest first: every finished hour after the newest stored reading (#1969).

    Bounded by :data:`CATCH_UP_HOURS`, so a long outage costs at most that many calls in one pass. The hour that
    has just finished is always in the list, so a second pass over a read hour still upserts it. An hour that
    stored nothing (no headline, or nothing the model could source) before a later read hour is not retried.
    """
    _, end = window(now)
    floor = end - CATCH_UP_HOURS * WINDOW_S
    stored = store_reads.readings_since(floor + WINDOW_S)
    newest = max((float(r["window_end"]) for r in stored if float(r["window_end"]) <= end), default=floor)
    hours = max(1, int(round((end - newest) / WINDOW_S)))
    return [(end - k * WINDOW_S, end - (k - 1) * WINDOW_S) for k in range(hours, 0, -1)]


def _asked() -> set[float]:
    return {float(e) for e in json.loads(store_reads.meta_value(ASKED_KEY) or "[]")}


def second_pending(now: float | None = None) -> list[tuple[float, float]]:
    """The hours this pass reads a second time, oldest first (#3044): ended :data:`SECOND_AFTER_HOURS` ago, or up to
    :data:`CATCH_UP_HOURS` passes earlier, not read a second time yet, and with enough headlines the first reading did not
    have. An hour that has no first reading counts as one that read none. An hour whose second answer held nothing to store,
    or was cut, was asked too, and is not asked again (:data:`ASKED_KEY`, #3198, #3389)."""
    _, end = window(now)
    ends = [end - k * WINDOW_S for k in range(SECOND_AFTER_HOURS + CATCH_UP_HOURS - 1, SECOND_AFTER_HOURS - 1, -1)]
    read = {float(r["window_end"]): int(r["headlines"] or 0) for r in store_reads.readings_since(ends[0])}
    done = {float(r["window_end"]) for r in store_reads.readings_since(ends[0], store_reads.READING_SECOND)} | _asked()
    held = store_reads.headlines_held(ends, WINDOW_S)

    def enough(e: float) -> bool:
        had = read.get(e, 0)
        return min(held.get(e, 0), MAX_HEADLINES) - had >= max(SECOND_MIN_NEW, SECOND_MIN_PART * had)
    return [(e - WINDOW_S, e) for e in ends if e not in done and enough(e)]


def _form() -> str:
    lines = []
    for name, (asks, choices) in FIELDS.items():
        mark = " (always answer)" if name in REQUIRED else ""
        lines.append(f"- {name}{mark}: {asks}" + (f"; value is one of {', '.join(choices)}" if choices else ""))
    return "\n".join(lines)


def prompt(rows: list[dict], start: float, end: float) -> str:
    """The one user message: the form, then the window's headlines as ``[id] (source) headline``."""
    listed = "\n".join(
        f"[{r['headline_id']}] ({r.get('source') or r.get('provider') or '?'}) {r.get('headline') or ''}"
        for r in rows)
    return (f"The form:\n{_form()}\n\n"
            f"The headlines of {int(start)}-{int(end)} (epoch seconds), newest first, "
            f"{len(rows)} of them:\n{listed}\n")


def _norm(text: str) -> str:
    """Lower case with runs of non-word characters collapsed: a quote is matched on words, not on punctuation."""
    return re.sub(r"[^0-9a-z]+", " ", str(text or "").lower()).strip()


def parse(reply: str, rows: list[dict]) -> tuple[list[dict], list[str]]:
    """``(fields, unsourced)`` from the model's reply, against the headlines it was given.

    A field is kept only when it is one of :data:`FIELDS`, its value is non-empty (and in the field's value set
    when it has one), its ``headline_id`` is one of ``rows`` and its ``quote`` really occurs in that headline.
    Everything else is named in ``unsourced`` and kept out of the store: an answer whose sentence cannot be found
    in the tape is not a reading, it is the model's own prose.
    """
    try:
        body = json.loads(reply or "")
    except ValueError:
        return [], ["the reply was not JSON"]
    if not isinstance(body, dict):
        return [], ["the reply was not a JSON object"]
    known = {str(r["headline_id"]): r for r in rows}
    # An id given without its ``provider:`` prefix names the one window id that ends with it (#1950, measured
    # 8 Dec 2026: ``91efd62c44df2194`` for ``ibkr:91efd62c44df2194``); two candidates name none.
    bare: dict[str, list[str]] = {}
    for key in known:
        if ":" in key:
            bare.setdefault(key.split(":", 1)[1], []).append(key)
    out: list[dict] = []
    unsourced: list[str] = []
    for name, (_asks, choices) in FIELDS.items():
        said = body.get(name)
        if said is None:
            continue                                     # an omitted field is a correct answer
        if not isinstance(said, dict):
            unsourced.append(f"{name}: not an object")
            continue
        value = str(said.get("value") or "").strip()
        quote = str(said.get("quote") or "").strip()
        hid = str(said.get("headline_id") or "").strip()
        if hid not in known and len(bare.get(hid, ())) == 1:
            hid = bare[hid][0]
        if not value:
            unsourced.append(f"{name}: no value")
            continue
        if choices and value not in choices:
            unsourced.append(f"{name}: {value!r} is not one of {', '.join(choices)}")
            continue
        headline = known.get(hid)
        if headline is None:
            unsourced.append(f"{name}: headline_id {hid!r} was not in the window")
            continue
        if not quote:
            unsourced.append(f"{name}: no quote")
            continue
        if _norm(quote) not in _norm(headline.get("headline") or ""):
            unsourced.append(f"{name}: the quote is not that headline's own words")
            continue
        out.append({"field": name, "value": value[:MAX_VALUE], "quote": quote[:MAX_QUOTE], "headline_id": hid,
                    "source": headline.get("source") or headline.get("provider"),
                    "published_at": headline.get("published_at")})
    if not out and not unsourced:
        # Nothing kept and nothing dropped: say what came back, or the note reads "0 of 7" with no reason (#1916).
        other = sorted(str(k) for k in body if k not in FIELDS)
        unsourced.append(f"the reply named none of the form's fields; its keys: {', '.join(other)[:200]}" if other
                         else "the model left every field out")
    return out, unsourced


class Unread(RuntimeError):
    """The hour has no whole answer: a reply was cut at :data:`MAX_TOKENS` with few headlines too, or one part gave no field.
    The hour's own fault, not the writer's."""


def _is_object(reply: str) -> bool:
    """Whether the reply is a JSON object; one that is not is not kept in ``llm_cache`` either."""
    try:
        return isinstance(json.loads(reply or ""), dict)
    except ValueError:
        return False


def _ask(writer: llm_backup.Writer, rows: list[dict], start: float, end: float,
         halvings: int, part: bool = False) -> list[tuple[list[dict], str, tuple[str, str]]]:
    """``(headlines, reply, (provider, model))`` of each call it took, newest headlines first. Raises the writer's error, or
    :class:`Unread` as soon as one part is cut that may not be halved, or gave no field to store: half an hour is no reading of
    it. An hour asked whole may give none; :func:`parse` says so."""
    usage: dict = {}
    try:
        # The DeepSeek API thinks only when asked, and without it half the fields came in a form that cannot be stored (30 Dec
        # 2026, ten hours: 20 kept and 22 dropped; with it 47 and 1, at most 21 s). EVREN's model thinks by itself.
        reply, pair = writer.ask(SYSTEM, prompt(rows, start, end), thinking=True, max_tokens=MAX_TOKENS, json_mode=True,
                                 prompt_version=PROMPT_VERSION, validate=_is_object, usage=usage)
        if usage.get("finish_reason") != "length" or _is_object(reply):
            fields, why = parse(reply, rows)
            if part and not fields:
                raise Unread(f"one part of the hour, {len(rows)} headlines, gave nothing to store: {'; '.join(why)}")
            return [(rows, reply, pair)]
        why = "the reply was cut at max_tokens (finish_reason length) in the middle"
    except llm_jobs.Error as exc:
        if usage.get("finish_reason") != "length":
            raise
        why = str(exc)
    if halvings < 1 or len(rows) < 2:
        raise Unread(f"{why}; asked with {len(rows)} headlines")
    half = (len(rows) + 1) // 2
    return (_ask(writer, rows[:half], start, end, halvings - 1, part=True)
            + _ask(writer, rows[half:], start, end, halvings - 1, part=True))


def _named(symbol: str, rows: list[dict]) -> int:
    """How many of the headlines name ``symbol``, in their tickers or, unless it is one letter ("A"), in their words."""
    name = symbol.split(":")[-1].strip().lstrip("$").upper()
    word = re.compile(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])")
    return sum(bool(word.search(f"{(r.get('headline') or '') if len(name) > 1 else ''} {r.get('tickers') or ''}")) for r in rows)


def _merge(parts: list[tuple[list[dict], list[str]]], rows: list[dict]) -> tuple[list[dict], list[str]]:
    """One reading of the ``(fields, unsourced)`` of an hour's parts, newest part first.

    A field is the newest part's that answered it, except two that speak of the whole hour. The tone is the one of the parts
    that were not quiet, and "mixed" when those disagree; ``most_named`` is the answer that the most of all the hour's
    headlines name. A field keeps the sentence and the writer of the part it came from."""
    if len(parts) == 1:
        return parts[0]
    out: list[dict] = []
    for name in FIELDS:
        said = [f for fields, _ in parts for f in fields if f["field"] == name]
        if not said:
            continue
        kept = said[0]
        if name == "tone":
            loud = [f for f in said if f["value"] != "quiet"]
            kept = (loud or said)[0]
            if len({f["value"] for f in loud}) > 1:
                kept = {**kept, "value": "mixed"}
        elif name == "most_named":
            kept = max(said, key=lambda f: _named(f["value"], rows))        # the first of equals: the newest part's
        out.append(kept)
    have = {f["field"] for f in out}
    dropped = dict.fromkeys(u for _, unsourced in parts for u in unsourced)
    # What a part left out is no loss when another part gave it, and "no field at all" is said only when that is the hour's.
    return out, [u for u in dropped if not have or (u.split(":")[0] in FIELDS and u.split(":")[0] not in have)]


def store(fields: list[dict], *, start: float, end: float, provider: str, model: str, headlines: int,
          run_id: str = "", now: float | None = None, second: bool = False) -> int:
    """Write the hour's fields, and refuse one without its sentence. ``second`` writes them beside the first reading.

    The refusal is a ``ValueError`` and not a dropped row on purpose: :func:`parse` is where an unsourced field is
    dropped, so a field that reaches here without a quote is a **code** mistake, and a store that quietly accepted
    it would be the end of the invariant this table exists for.
    """
    at = time.time() if now is None else float(now)
    rows = []
    for f in fields:
        if not str(f.get("quote") or "").strip() or not str(f.get("headline_id") or "").strip():
            raise ValueError(f"news_reading {f.get('field')!r}: every stored field carries the sentence it came "
                             f"from and the headline id it was copied from (#1234)")
        rows.append({"window_end": end, "field": f["field"], "window_start": start, "value": f["value"],
                     "quote": f["quote"], "headline_id": f["headline_id"], "source": f.get("source"),
                     "published_at": f.get("published_at"),
                     "provider": f.get("provider") or provider, "model": f.get("model") or model,
                     "prompt_version": PROMPT_VERSION, "headlines": int(headlines),
                     "run_id": run_id, "run_at": at})
    if rows:
        rawstore.write_rows(store_reads.READING_SECOND if second else store_reads.READING, rows)
    return len(rows)


def run(*, run_id: str = "", now: float | None = None, allow_paid: bool = False,
        window_end: float | None = None, second: bool = False, writer: llm_backup.Writer | None = None) -> dict:
    """One hourly pass: read the finished hour's stored headlines, ask the writer, store what it sourced.

    ``window_end`` names an earlier finished hour to read instead (one of :func:`pending`, or of :func:`second_pending`
    with ``second``). ``writer`` is the pass's own, so an hour that found the main writer busy moves the hours after it to the
    backup too. ``allow_paid`` is about a paid **main** writer; a paid backup is avo's own pick on Settings.

    Returns the pass's own account: ``window_start``, ``window_end``, ``headlines``, ``stored``, ``unsourced``
    (the fields that were dropped, in words), ``provider``, ``model``, ``parts`` (the calls its headlines were split over),
    ``skipped``, ``error`` and ``cut`` (the error is this hour's own, such as a reply cut in its thinking, and the writer is
    not down). It raises
    nothing a timer must handle: an hour with no headline, a paid writer and a writer that could not be reached
    are each a note, never a failed job — the pass runs 24 times a day and one bad hour is not an outage.
    """
    start, end = window(now) if window_end is None else (float(window_end) - WINDOW_S, float(window_end))
    out: dict = {"window_start": start, "window_end": end, "headlines": 0, "stored": 0, "unsourced": [],
                 "provider": None, "model": None, "parts": 1, "skipped": None, "error": None, "cut": False}
    rows = store_reads.headlines_in_window(start, end, MAX_HEADLINES)
    out["headlines"] = len(rows)
    if not rows:
        out["skipped"] = "no headline was stored in this hour"
        return out
    writer = writer or llm_backup.Writer(JOB)
    provider, model = writer.main
    out["provider"], out["model"] = provider, model
    if llm_writers.get(provider).paid and not allow_paid:
        out["skipped"] = (f"{provider} is a paid writer: an hourly pass is a standing cost, so it needs avo's own "
                          f"word (CLAUDE.md, Keys). Nothing was asked and nothing was stored.")
        return out
    try:
        # avo's word for a paid main writer is for one call, so its hour is not halved.
        asked = _ask(writer, rows, start, end, 0 if llm_writers.get(provider).paid else HALVINGS)
    except (Unread, llm_jobs.Error, llm_jobs.PeakHours) as exc:
        out["error"] = str(exc)
        out["cut"] = not isinstance(exc, (llm_jobs.TransientError, llm_jobs.AuthError, llm_jobs.PeakHours, llm_jobs.BudgetSpent))
        if second and isinstance(exc, Unread):
            _remember_asked(end, now)
        return out
    out["provider"], out["model"] = provider, model = asked[-1][2]
    out["parts"] = len(asked)
    parts = []
    for part, reply, (by, its_model) in asked:
        fields, unsourced = parse(reply, part)
        parts.append(([{**f, "provider": by, "model": its_model} for f in fields], unsourced))
    fields, out["unsourced"] = _merge(parts, rows)
    out["stored"] = store(fields, start=start, end=end, provider=provider, model=model, headlines=len(rows),
                          run_id=run_id, now=now, second=second)
    if second and not out["stored"]:
        _remember_asked(end, now)
    return out


def _remember_asked(end: float, now: float | None) -> None:
    """Note that the hour's second reading was asked and left nothing in the store, so no later pass asks it again."""
    asked = sorted({e for e in _asked() if e > end - 24 * WINDOW_S} | {end})
    rawstore.write_rows(store_reads.META, [{"key": ASKED_KEY, "value": json.dumps(asked),
                                            "run_at": time.time() if now is None else float(now)}])


def latest_rows(limit_hours: int = 24, now: float | None = None, table: str = store_reads.READING) -> list[dict]:
    """The stored readings of the last ``limit_hours`` hours, newest hour first: what a reader asks for."""
    at = time.time() if now is None else float(now)
    return store_reads.readings_since(at - max(1, int(limit_hours)) * WINDOW_S, table)


def _windows(rows: list[dict]) -> dict[float, dict]:
    windows: dict[float, dict] = {}
    for row in rows:
        end = float(row["window_end"])
        win = windows.setdefault(end, {"window_start": float(row["window_start"]), "window_end": end,
                                       "provider": row.get("provider"), "model": row.get("model"),
                                       "headlines": row.get("headlines"), "run_at": row.get("run_at"),
                                       "fields": {}})
        win["fields"][str(row["field"])] = {"value": row.get("value"), "quote": row.get("quote"),
                                            "headline_id": row.get("headline_id"), "source": row.get("source"),
                                            "published_at": row.get("published_at")}
    return windows


def api_rows(hours: int = 24, now: float | None = None) -> list[dict]:
    """One object per hour, its fields inside it: the shape ``GET /api/news/reading`` and the MCP tool serve.

    Each field keeps its ``quote`` and ``headline_id``, because a reading without its sentences is the thing
    #1234 decided against. ``headlines`` is the number read and ``headlines_now`` the number the hour holds now. An hour
    that was read twice is its second reading, with the first one whole in ``first`` (None otherwise) (#3044).
    """
    first = _windows(latest_rows(hours, now))
    second = _windows(latest_rows(hours, now, store_reads.READING_SECOND))
    ends = sorted({*first, *second}, reverse=True)
    held = store_reads.headlines_held(ends, WINDOW_S)
    return [{**(second.get(end) or first[end]), "headlines_now": held.get(end, 0),
             "first": first.get(end) if end in second else None} for end in ends]


__all__ = ["JOB", "FIELDS", "PROMPT_VERSION", "WINDOW_S", "SYSTEM", "CATCH_UP_HOURS", "window", "pending", "second_pending", "prompt", "parse", "store", "run",
           "latest_rows", "api_rows"]
