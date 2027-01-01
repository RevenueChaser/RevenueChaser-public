"""The hourly reading of the headline flow (#1234, avo 21 Nov 2026 decision A).

avo's decision, in his own terms: the EVREN model — no quota, no fee — reads the news stream hourly, and its
reading is stored as fixed-schema fields **where every field carries the sentence it came from**. So the tests
here are mostly one invariant, from several sides:

- a stored field carries a ``quote`` that really occurs in the headline its ``headline_id`` names;
- a field the model wrote a sentence of its own for, or cited a headline outside the window for, is **not
  stored** at all;
- the store itself refuses a field without its sentence, so no later code path can quietly drop the rule.

Plus the pass's cost rules: one call an hour, no call in an hour with no headline, and nothing at all on a paid
writer unless the run was started with avo's word.

No model is called: the writer is a fake module with the one ``complete`` the job uses (``core.llm_jobs.client``).
"""
from __future__ import annotations

import json

import pytest

from revenuechaser.core import automations, llm_jobs, rawstore
from revenuechaser.module_news import reading, store_reads

HOUR = 1_794_999_600.0                      # an exact hour boundary (498_611 * 3600); the window is the hour before
NOW = HOUR + 1200.0                         # :20, the timer's own minute

HEADLINES = [
    ("h1", "Fed's Williams says policy is still modestly restrictive", "Dow Jones", HOUR - 600, []),
    ("h2", "NVDA guides fourth quarter above consensus on data centre demand", "Dow Jones", HOUR - 1200, ["NVDA"]),
    ("h3", "Oil slips as OPEC+ signals no change to output", "Briefing", HOUR - 2400, []),
]


def _store_headlines(rows=HEADLINES) -> None:
    rawstore.write_rows(store_reads.HEADLINES, [
        {"headline_id": hid, "provider": "ibkr", "published_at": at, "headline": text, "source": source,
         "tickers": json.dumps(tickers), "url": None, "fetched_at": at, "run_id": "r", "run_at": at}
        for hid, text, source, at, tickers in rows])


def _reply(fields: dict) -> str:
    return json.dumps(fields)


def _stored_fields() -> list[str]:
    """The fields in the store, by name. A ``SELECT`` and not a ``count(*)``: a table nothing has written yet
    reads as no rows at all (``rawstore.query`` swallows DuckDB's ``CatalogException`` on a read), so a count
    would answer with an empty list and not with a zero."""
    return [r["field"] for r in rawstore.query(f"SELECT field FROM {store_reads.READING}", db="news")]


def _writer(monkeypatch, reply, *, calls=None):
    """Stand the job's writer in with one that answers ``reply`` and records each call's user message."""
    class Fake:
        MODEL = "evren-deepseek-v4.1-flash"

        @staticmethod
        def complete(system, user, **kw):
            if calls is not None:
                calls.append({"system": system, "user": user, **kw})
            return reply(user) if callable(reply) else reply

    monkeypatch.setattr(llm_jobs, "client", lambda job_id: Fake)
    return Fake


# ── the invariant: every stored field carries the sentence it came from ───────────────────────────────────────────
def test_a_pass_stores_one_row_a_field_each_with_the_sentence_it_came_from(monkeypatch):
    _store_headlines()
    calls = []
    _writer(monkeypatch, _reply({
        "tone": {"value": "risk_off", "headline_id": "h3",
                 "quote": "Oil slips as OPEC+ signals no change to output"},
        "driver": {"value": "NVDA's guidance", "headline_id": "h2",
                   "quote": "NVDA guides fourth quarter above consensus"},
        "rates": {"value": "still restrictive", "headline_id": "h1",
                  "quote": "policy is still modestly restrictive"},
    }), calls=calls)

    out = reading.run(run_id="rid", now=NOW)

    assert (out["window_start"], out["window_end"]) == (HOUR - 3600, HOUR)
    assert (out["headlines"], out["stored"], out["unsourced"]) == (3, 3, [])
    assert out["provider"] == "evren" and not out["skipped"] and not out["error"]
    assert len(calls) == 1                                          # one call an hour, whatever the hour holds

    rows = {r["field"]: r for r in rawstore.query(f"SELECT * FROM {store_reads.READING}", db="news")}
    assert set(rows) == {"tone", "driver", "rates"}
    headline_of = {hid: text for hid, text, *_ in HEADLINES}
    for field, row in rows.items():
        assert row["quote"].strip(), f"{field} was stored without its sentence"
        assert row["headline_id"] in headline_of
        assert row["quote"] in headline_of[row["headline_id"]], f"{field}'s quote is not that headline's words"
        assert (row["window_end"], row["window_start"]) == (HOUR, HOUR - 3600)
        assert (row["provider"], row["model"], row["headlines"], row["run_id"]) == (
            "evren", "evren-deepseek-v4.1-flash", 3, "rid")
        assert row["prompt_version"] == reading.PROMPT_VERSION
    assert rows["rates"]["source"] == "Dow Jones" and rows["tone"]["source"] == "Briefing"


@pytest.mark.parametrize("field_said, why", [
    ({"value": "risk_on", "headline_id": "h1", "quote": "traders turned decisively optimistic"},
     "a sentence of the model's own"),
    ({"value": "risk_on", "headline_id": "h9", "quote": "Oil slips as OPEC+ signals no change to output"},
     "a headline the window did not hold"),
    ({"value": "risk_on", "headline_id": "h1", "quote": ""}, "no quote at all"),
    ({"value": "risk_on", "headline_id": "", "quote": "policy is still modestly restrictive"}, "no headline id"),
    ({"value": "", "headline_id": "h1", "quote": "policy is still modestly restrictive"}, "no value"),
    ({"value": "cheerful", "headline_id": "h1", "quote": "policy is still modestly restrictive"},
     "a value outside the field's set"),
])
def test_a_field_that_cannot_be_traced_to_a_headline_is_not_stored(monkeypatch, field_said, why):
    _store_headlines()
    _writer(monkeypatch, _reply({"tone": field_said,
                                 "rates": {"value": "still restrictive", "headline_id": "h1",
                                           "quote": "policy is still modestly restrictive"}}))

    out = reading.run(now=NOW)

    assert out["stored"] == 1 and len(out["unsourced"]) == 1 and "tone" in out["unsourced"][0], why
    assert _stored_fields() == ["rates"], f"{why} was stored anyway"


def test_the_store_itself_refuses_a_field_without_its_sentence():
    """``parse`` drops an unsourced field; the store refuses one too, so no other caller can bypass the rule."""
    for bad in ({"field": "tone", "value": "risk_on", "quote": "", "headline_id": "h1"},
                {"field": "tone", "value": "risk_on", "quote": "a sentence", "headline_id": ""}):
        with pytest.raises(ValueError, match="sentence it came from"):
            reading.store([bad], start=HOUR - 3600, end=HOUR, provider="evren", model="m", headlines=1)
    assert _stored_fields() == []


def test_a_reply_that_is_not_json_or_not_an_object_stores_nothing(monkeypatch):
    _store_headlines()
    for reply in ("not json at all", json.dumps(["tone"])):
        _writer(monkeypatch, reply)
        out = reading.run(now=NOW)
        assert out["stored"] == 0 and out["unsourced"]
    assert _stored_fields() == []


def test_an_unknown_field_name_is_never_stored(monkeypatch):
    """The schema is fixed: a key the form does not name is not a column, not a row and not an error."""
    _store_headlines()
    _writer(monkeypatch, _reply({"mood": {"value": "x", "headline_id": "h1", "quote": "policy is still"},
                                 "tone": {"value": "quiet", "headline_id": "h3",
                                          "quote": "OPEC+ signals no change to output"}}))
    assert reading.run(now=NOW)["stored"] == 1
    assert _stored_fields() == ["tone"]


# ── the window ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_window_is_the_clock_hour_that_has_just_finished_and_a_rerun_upserts_it(monkeypatch):
    _store_headlines()
    # A headline of the current, unfinished hour is not in the window the pass reads.
    _store_headlines([("h4", "Late print after the hour", "Dow Jones", HOUR + 60, [])])
    calls = []
    _writer(monkeypatch, _reply({"tone": {"value": "quiet", "headline_id": "h3",
                                          "quote": "Oil slips as OPEC+ signals no change to output"}}),
            calls=calls)

    assert reading.run(now=NOW)["headlines"] == 3                   # not the four stored
    assert "Late print after the hour" not in calls[0]["user"]

    _writer(monkeypatch, _reply({"tone": {"value": "risk_off", "headline_id": "h3",
                                          "quote": "Oil slips as OPEC+ signals no change to output"}}))
    reading.run(now=NOW + 300)                                      # the same hour, a second pass
    rows = rawstore.query(f"SELECT field, value FROM {store_reads.READING}", db="news")
    assert rows == [{"field": "tone", "value": "risk_off"}]         # one row an hour, upserted


def test_a_pass_also_reads_the_hours_an_earlier_pass_missed(monkeypatch):
    """#1969: four passes in a row ended "store busy" on 8 Dec 2026 and those hours were never read."""
    assert reading.pending(now=NOW) == [(HOUR - k * 3600, HOUR - (k - 1) * 3600)      # nothing stored: the bound
                                        for k in range(reading.CATCH_UP_HOURS, 0, -1)]
    quote = {"value": "quiet", "headline_id": "h3", "quote": "Oil slips as OPEC+ signals no change to output"}
    _store_headlines()
    _writer(monkeypatch, _reply({"tone": quote}))
    reading.run(now=NOW)                                             # the hour ending at HOUR is read
    assert reading.pending(now=NOW) == [(HOUR - 3600, HOUR)]         # a re-run reads its own hour only
    three_later = NOW + 3 * 3600                                     # two passes missed, the third runs
    assert [end for _, end in reading.pending(now=three_later)] == [HOUR + 3600, HOUR + 7200, HOUR + 10800]

    _store_headlines([("m1", "Missed hour headline about yields", "Dow Jones", HOUR + 600, [])])
    _writer(monkeypatch, _reply({"tone": {"value": "quiet", "headline_id": "m1",
                                          "quote": "Missed hour headline about yields"}}))
    out = reading.run(now=three_later, window_end=HOUR + 3600)       # the missed hour, read late
    assert (out["window_start"], out["window_end"], out["stored"]) == (HOUR, HOUR + 3600, 1)


def test_the_runner_reads_each_missed_hour_and_stays_quiet_about_an_empty_one(monkeypatch):
    from revenuechaser.app import runners
    notes, asked = [], []
    monkeypatch.setattr(runners.ledger, "add_note", notes.append)
    monkeypatch.setattr(reading, "pending", lambda: [(HOUR - 7200, HOUR - 3600), (HOUR - 3600, HOUR),
                                                     (HOUR, HOUR + 3600)])

    def fake(**kw):
        asked.append(kw["window_end"])
        empty = kw["window_end"] == HOUR
        return {"window_start": kw["window_end"] - 3600, "window_end": kw["window_end"],
                "headlines": 0 if empty else 5, "stored": 0 if empty else 1, "unsourced": [], "provider": "evren",
                "model": "m", "skipped": "no headline was stored in this hour" if empty else None, "error": None}
    monkeypatch.setattr(reading, "run", fake)
    runners.run_news_reading()
    assert asked == [HOUR - 3600, HOUR, HOUR + 3600]                 # oldest first, every hour asked once
    assert len(notes) == 2 and "missed hour" in notes[0] and "missed hour" not in notes[1]

    notes.clear(), asked.clear()                                     # a writer that is down is asked once, said once
    monkeypatch.setattr(reading, "run", lambda **kw: asked.append(kw["window_end"]) or dict(
        fake(**kw), skipped=None, error="evren: timed out"))
    runners.run_news_reading()
    assert len(asked) == 2 and len(notes) == 1 and "did not answer" in notes[0]


def test_an_hour_too_long_for_one_reply_does_not_keep_the_hours_after_it_unread(monkeypatch):
    """A pass starts with the oldest hour, so a reply cut in its thinking would stop every pass there for six hours (#3377)."""
    from revenuechaser.app import runners
    asked, notes, cut = [], [], {1}
    _store_headlines()
    _store_headlines([("m1", "Missed hour headline about yields", "Dow Jones", HOUR + 600, [])])

    class Fake:
        @staticmethod
        def complete(system, user, **kw):
            asked.append(user)
            if len(asked) in cut:
                raise llm_jobs.Error("cut the reply at max_tokens")
            return _reply({"tone": {"value": "quiet", "headline_id": "m1", "quote": "Missed hour headline about yields"}})
    monkeypatch.setattr(llm_jobs, "client", lambda job_id: Fake)
    monkeypatch.setattr(reading, "pending", lambda: [(HOUR - 3600, HOUR), (HOUR, HOUR + 3600)])
    monkeypatch.setattr(reading, "second_pending", lambda: [])
    monkeypatch.setattr(runners.ledger, "add_note", notes.append)
    runners.run_news_reading()
    assert len(asked) == 2 and _stored_fields() == ["tone"] and "did not answer" in notes[0]

    asked.clear(), cut.update({1, 2, 3})                             # two in one pass are the writer's fault: it stops
    monkeypatch.setattr(reading, "pending", lambda: [(HOUR - 3600, HOUR), (HOUR, HOUR + 3600), (HOUR - 3600, HOUR)])
    runners.run_news_reading()
    assert len(asked) == 2


class _Short:
    """A writer whose reply is cut at the token limit when it is asked with more than ``most`` headlines, before any answer or,
    with ``half``, in the middle of it. Otherwise it answers with ``reply(the ids it was asked with)``."""

    def __init__(self, monkeypatch, most, reply=None, *, half=False):
        self.most, self.reply, self.half, self.asked = most, reply, half, []
        monkeypatch.setattr(llm_jobs, "client", lambda job_id: self)

    def complete(self, system, user, **kw):
        ids = [line[1:line.index("]")] for line in user.splitlines() if line.startswith("[")]
        self.asked.append(ids)
        kw.get("usage", {})["finish_reason"] = "stop" if len(ids) <= self.most else "length"
        if len(ids) <= self.most:
            return _reply(self.reply(ids))
        if self.half:
            assert kw["validate"]('{"tone": {"val') is False, "half an answer may not be kept in the cache"
            return '{"tone": {"val'
        raise llm_jobs.Error("cut the reply at max_tokens (finish_reason length)")


def _one_word(hid, value):
    return {"value": value, "headline_id": hid, "quote": hid}


def _hour_of(*texts) -> None:
    """The hour's headlines ``h0``, ``h1``..., newest first; each begins with its own id, so that is its quote."""
    _store_headlines([(f"h{i}", f"h{i} {text}", "Dow Jones", HOUR - 60 * (i + 1), []) for i, text in enumerate(texts)])


@pytest.mark.parametrize("half", [False, True])
def test_an_hour_too_long_for_one_reply_is_asked_in_halves_and_stored_as_one_reading_3389(monkeypatch, half):
    _hour_of("AMD rises", "NVDA falls", "quiet talk", "NVDA again")
    said = {("h0", "h1"): {"tone": _one_word("h0", "risk_on"), "most_named": _one_word("h0", "amd"), "driver": _one_word("h1", "new")},
            ("h2", "h3"): {"tone": _one_word("h3", "risk_off"), "most_named": _one_word("h3", "$NVDA"), "driver": _one_word("h2", "old"),
                           "macro": _one_word("h2", "only here"), "rates": {"value": "x", "headline_id": "h0", "quote": "h0"}}}
    writer = _Short(monkeypatch, 2, lambda ids: said[tuple(ids)], half=half)
    out = reading.run(now=NOW)
    assert [len(ids) for ids in writer.asked] == [4, 2, 2] and (out["parts"], out["error"]) == (2, None)
    (window,) = reading.api_rows(hours=24, now=NOW)
    got = {name: (f["value"], f["headline_id"]) for name, f in window["fields"].items()}
    assert got == {"tone": ("mixed", "h0"),             # the halves disagree
                   "most_named": ("$NVDA", "h3"),        # two of the hour's headlines name it, one names AMD
                   "driver": ("new", "h1"), "macro": ("only here", "h2")}
    assert window["headlines"] == 4
    assert out["unsourced"] == ["rates: headline_id 'h0' was not in the window"], "a half answers from its own headlines"


@pytest.mark.parametrize("newer, older, tone", [("quiet", "risk_off", "risk_off"), ("risk_on", "quiet", "risk_on"),
                                                ("quiet", "quiet", "quiet")])
def test_a_quiet_half_does_not_hide_the_tone_of_the_other_3389(monkeypatch, newer, older, tone):
    _hour_of("one", "two")
    _Short(monkeypatch, 1, lambda ids: {"tone": _one_word(ids[0], newer if ids == ["h0"] else older)})
    out = reading.run(now=NOW)
    assert (out["stored"], out["unsourced"]) == (1, [])
    assert [r["value"] for r in store_reads.reading_window(HOUR)] == [tone]


def test_an_hour_cut_in_every_part_is_given_up_after_three_calls_and_its_second_reading_is_not_asked_again_3389(monkeypatch):
    from revenuechaser.app import runners
    notes = []
    monkeypatch.setattr(runners.ledger, "add_note", notes.append)
    _hour_of(*["word"] * 8)
    writer = _Short(monkeypatch, 0)
    later, pending = NOW + 4 * 3600, reading.second_pending
    monkeypatch.setattr(reading, "pending", lambda: [])
    monkeypatch.setattr(reading, "second_pending", lambda: pending(now=later))
    assert pending(now=later) == [(HOUR - 3600, HOUR)]
    runners.run_news_reading()
    runners.run_news_reading()
    assert [len(ids) for ids in writer.asked] == [8, 4, 2], "nothing is stored of half an hour, so the other parts cost no call"
    assert pending(now=later) == [] and _stored_fields() == []
    assert len(notes) == 1 and "cut the reply" in notes[0] and "2 headlines" in notes[0]

    writer.asked.clear()                                             # avo's word for a paid main writer is for one call
    monkeypatch.setattr(llm_jobs, "pair", lambda job_id: ("deepseek", "deepseek-v4-flash"))
    assert reading.run(now=NOW, allow_paid=True)["cut"] and [len(ids) for ids in writer.asked] == [8]


def test_a_writer_that_fails_in_the_second_half_stores_nothing_and_the_hour_is_asked_again_3389(monkeypatch):
    _hour_of("one", "two", "three")                                 # three are enough for a second reading

    def reply(ids):
        if ids == ["h1"]:
            raise llm_jobs.TransientError("the gate answered 503")
        return {"tone": _one_word("h0", "quiet")}
    _Short(monkeypatch, 1, reply)
    later = NOW + 4 * 3600
    due = reading.second_pending(now=later)
    out = reading.run(now=later, window_end=HOUR, second=True)
    assert "503" in out["error"] and not out["cut"] and out["stored"] == 0
    assert due and reading.second_pending(now=later) == due


@pytest.mark.parametrize("answer, why", [(["h1"], "not a JSON object"), ({}, "left every field out"),
                                         ({"tone": _one_word("h0", "risk_on")}, "was not in the window")])
def test_a_half_that_gives_nothing_to_store_is_no_reading_of_the_hour_3389(monkeypatch, answer, why):
    _hour_of("one", "two")
    _Short(monkeypatch, 1, lambda ids: {"tone": _one_word("h0", "quiet")} if ids == ["h0"] else answer)
    out = reading.run(now=NOW)
    assert (out["stored"], out["cut"]) == (0, True) and why in out["error"] and _stored_fields() == []


def test_a_cut_first_reading_does_not_stop_the_second_ones_3389(monkeypatch):
    from revenuechaser.app import runners
    ends = []

    def run(*, window_end, second=False, **kw):
        ends.append((window_end, second))
        return {"error": "cut", "cut": True, "skipped": None}
    monkeypatch.setattr(reading, "run", run)
    monkeypatch.setattr(reading, "pending", lambda: [(0.0, 1.0)])
    monkeypatch.setattr(reading, "second_pending", lambda: [(1.0, 2.0), (2.0, 3.0), (3.0, 4.0)])
    monkeypatch.setattr(runners.ledger, "add_note", lambda note: None)
    runners.run_news_reading()
    assert ends == [(1.0, False), (2.0, True), (3.0, True)], "each list goes on once"


def test_an_hour_with_no_stored_headline_asks_nothing(monkeypatch):
    calls = []
    _writer(monkeypatch, _reply({}), calls=calls)
    out = reading.run(now=NOW)
    assert out["headlines"] == 0 and out["stored"] == 0 and "no headline" in out["skipped"]
    assert calls == []                                              # a quiet hour costs no call


# ── the writer and what it costs ─────────────────────────────────────────────────────────────────────────────────
def test_the_job_is_registered_and_defaults_to_the_free_writer():
    job = llm_jobs.get(reading.JOB)
    assert job.id == "news.reading" and not job.env
    assert llm_jobs.default_provider(reading.JOB) == "evren"
    assert llm_jobs.pair(reading.JOB)[0] == "evren"                 # no fee by default (avo, #1234 decision A)


def test_a_paid_writer_asks_nothing_unless_the_run_carries_avos_word(monkeypatch):
    _store_headlines()
    calls = []
    _writer(monkeypatch, _reply({"tone": {"value": "quiet", "headline_id": "h3",
                                          "quote": "Oil slips as OPEC+ signals no change to output"}}),
            calls=calls)
    monkeypatch.setattr(llm_jobs, "pair", lambda job_id: ("deepseek", "deepseek-v4-flash"))

    out = reading.run(now=NOW)
    assert out["stored"] == 0 and calls == [] and "paid" in out["skipped"]

    out = reading.run(now=NOW, allow_paid=True)                     # avo's word on the request
    assert out["stored"] == 1 and len(calls) == 1 and out["provider"] == "deepseek"


def test_a_writer_that_does_not_answer_is_a_note_and_not_a_failed_pass(monkeypatch):
    _store_headlines()

    class Down:
        @staticmethod
        def complete(system, user, **kw):
            raise llm_jobs.TransientError("the gate answered 503")

    monkeypatch.setattr(llm_jobs, "client", lambda job_id: Down)
    out = reading.run(now=NOW)
    assert out["stored"] == 0 and "503" in out["error"]              # no exception reaches the hourly timer


def test_the_prompt_carries_the_form_and_every_headline_with_its_id(monkeypatch):
    _store_headlines()
    calls = []
    _writer(monkeypatch, _reply({}), calls=calls)
    reading.run(now=NOW)
    user = calls[0]["user"]
    for name in reading.FIELDS:
        assert name in user
    for hid, text, *_ in HEADLINES:
        assert f"[{hid}]" in user and text in user
    assert "risk_on" in user and "risk_off" in user                 # the closed value set is in the form
    assert calls[0]["json_mode"] and calls[0]["model"] == "evren-deepseek-v4.1-flash"


# ── reading it back ──────────────────────────────────────────────────────────────────────────────────────────────
def test_the_stored_reading_reads_back_by_hour_with_its_sentences(monkeypatch):
    _store_headlines()
    _writer(monkeypatch, _reply({"tone": {"value": "risk_off", "headline_id": "h3",
                                          "quote": "Oil slips as OPEC+ signals no change to output"},
                                 "rates": {"value": "still restrictive", "headline_id": "h1",
                                           "quote": "policy is still modestly restrictive"}}))
    reading.run(now=NOW)

    windows = reading.api_rows(hours=24, now=NOW)
    assert len(windows) == 1 and windows[0]["window_end"] == HOUR and windows[0]["headlines"] == 3
    fields = windows[0]["fields"]
    assert set(fields) == {"tone", "rates"}
    assert fields["tone"]["value"] == "risk_off"
    assert fields["tone"]["quote"] == "Oil slips as OPEC+ signals no change to output"
    assert fields["tone"]["headline_id"] == "h3" and fields["rates"]["source"] == "Dow Jones"
    assert store_reads.newest_reading_window() == HOUR
    assert [r["field"] for r in store_reads.reading_window(HOUR)] == ["rates", "tone"]
    assert reading.api_rows(hours=1, now=NOW + 4 * 3600) == []       # an hour long past the window


def test_an_hour_with_late_headlines_is_read_a_second_time_and_the_first_reading_stays_3044(monkeypatch):
    """The hour ending 26 Dec 2026 18:00: 3 headlines read, "quiet", and 6 X posts stored 220 minutes later."""
    from revenuechaser.app import runners
    calls, notes = [], []
    monkeypatch.setattr(runners.ledger, "add_note", notes.append)

    def tone(value):
        _writer(monkeypatch, _reply({"tone": {"value": value, "headline_id": "h3", "quote": "Oil slips as OPEC+"}}), calls=calls)

    tone("quiet")
    _store_headlines()
    reading.run(now=NOW)
    later = NOW + 4 * 3600
    assert reading.second_pending(now=later) == [], "an hour without new headlines costs no second call"
    late = [(f"x{i}", f"Late post {i}", "X", HOUR - 60 * i, []) for i in range(1, 7)]
    _store_headlines(late[:2])
    assert reading.second_pending(now=later) == [], "two more are too few"
    _store_headlines(late)
    assert reading.second_pending(now=later - 3600) == [], "three hours after its end"
    assert reading.second_pending(now=later) == reading.second_pending(now=later + 5 * 3600) == [(HOUR - 3600, HOUR)]
    assert reading.second_pending(now=later + 6 * 3600) == []

    tone("risk_off")
    pending = reading.second_pending
    monkeypatch.setattr(reading, "pending", lambda: [])
    monkeypatch.setattr(reading, "second_pending", lambda: pending(now=later))
    runners.run_news_reading()
    runners.run_news_reading()
    assert len(calls) == 2 and "Late post 6" in calls[1]["user"], "one second reading, and only one"
    assert len(notes) == 1 and "second" in notes[0] and "from 9 headlines" in notes[0]
    (window,) = reading.api_rows(hours=24, now=later)
    assert (window["fields"]["tone"]["value"], window["headlines"], window["headlines_now"]) == ("risk_off", 9, 9)
    assert (window["first"]["fields"]["tone"]["value"], window["first"]["headlines"]) == ("quiet", 3)
    assert [r["value"] for r in store_reads.reading_window(HOUR)] == ["quiet"], "a backtest finds what was known then"


def test_a_second_reading_that_stores_nothing_is_asked_once_and_says_so_3198(monkeypatch):
    """28 Dec 2026, the hour to 08:00 UTC: due in two runs, no second reading and no line in the job notes."""
    from revenuechaser.app import runners
    calls, notes = [], []
    monkeypatch.setattr(runners.ledger, "add_note", notes.append)
    _store_headlines()
    _writer(monkeypatch, _reply({"tone": {"value": "quiet", "headline_id": "h3", "quote": "not in the headline"}}), calls=calls)
    later, pending = NOW + 4 * 3600, reading.second_pending
    monkeypatch.setattr(reading, "pending", lambda: [])
    monkeypatch.setattr(reading, "second_pending", lambda: pending(now=later))
    runners.run_news_reading()
    runners.run_news_reading()
    assert len(calls) == 1 and pending(now=later) == []
    assert len(notes) == 1 and "second" in notes[0] and "0 of" in notes[0] and "from 3 headlines" in notes[0]
    assert "tone: the quote is not that headline's own words" in notes[0]


def test_the_answer_says_how_many_headlines_the_hour_holds_now_3044(monkeypatch):
    _store_headlines()
    _writer(monkeypatch, _reply({"tone": {"value": "quiet", "headline_id": "h3", "quote": "Oil slips as OPEC+"}}))
    reading.run(now=NOW)
    _store_headlines([("x1", "A late post", "X", HOUR - 60, [])])
    (window,) = reading.api_rows(hours=24, now=NOW)
    assert (window["headlines"], window["headlines_now"], window["first"]) == (3, 4, None)


def test_an_hour_that_had_no_headline_in_time_is_read_later_and_never_by_a_paid_writer_3044(monkeypatch):
    calls = []
    _writer(monkeypatch, _reply({"tone": {"value": "quiet", "headline_id": "h3", "quote": "Oil slips as OPEC+"}}), calls=calls)
    _store_headlines()
    later = NOW + 4 * 3600
    assert reading.second_pending(now=later) == [(HOUR - 3600, HOUR)]
    out = reading.run(now=later, window_end=HOUR, second=True)
    (window,) = reading.api_rows(hours=24, now=later)
    assert out["stored"] == 1 and window["headlines"] == 3 and window["first"] is None
    monkeypatch.setattr(llm_jobs, "pair", lambda job_id: ("deepseek", "deepseek-v4-flash"))
    assert "paid" in reading.run(now=later, window_end=HOUR, second=True)["skipped"] and len(calls) == 1


def test_a_backup_writer_reads_the_hours_an_evren_that_is_down_could_not(monkeypatch):
    """avo, 28 Dec 2026: "eger evren deepseek mesgul ise, news okumalari deepseek API kullanabilir"."""
    from revenuechaser.app import runners
    from revenuechaser.core import llm_writers
    from revenuechaser.core.providers import deepseek
    _store_headlines()
    notes, calls, down = [], [], []
    reply = _reply({"tone": {"value": "quiet", "headline_id": "h3", "quote": "Oil slips as OPEC+ signals no change to output"}})

    class Down:
        @staticmethod
        def complete(system, user, **kw):
            down.append(kw)
            raise llm_jobs.TransientError("the gate answered 503")

    class Second:
        @staticmethod
        def complete(system, user, **kw):
            calls.append((kw["model"], kw.get("thinking")))
            return reply

    monkeypatch.setenv("LITELLM_RC_KEY", "sentinel")
    monkeypatch.setattr(llm_jobs, "client", lambda job_id: Down)
    monkeypatch.setattr(llm_jobs, "backup", lambda job_id: ("deepseek", "deepseek-v4-flash"))       # the menu's first
    monkeypatch.setattr(llm_writers, "client", lambda slug: Second)
    monkeypatch.setattr(deepseek, "peak_blocked", lambda now=None: False)
    monkeypatch.setattr(reading, "pending", lambda now=None: [(HOUR - 3600, HOUR), (HOUR - 3600, HOUR)])
    monkeypatch.setattr(reading, "second_pending", lambda now=None: [])
    monkeypatch.setattr(runners.ledger, "add_note", notes.append)
    runners.run_news_reading()
    assert calls == [("deepseek-v4-flash", True)] * 2       # without thinking half its fields came in a form nobody can store
    assert len(down) == 1                                   # the second hour does not ask EVREN again
    assert "written by deepseek deepseek-v4-flash; the backup writer, because the gate answered 503" in notes[-1]
    (window,) = reading.api_rows(hours=24, now=NOW)
    assert (window["provider"], window["model"]) == ("deepseek", "deepseek-v4-flash")


# ── the hourly timer ─────────────────────────────────────────────────────────────────────────────────────────────
def test_the_registry_row_runs_hourly_through_the_dashboard():
    e = automations.entry("RC-News-Reading-Hourly")
    assert e.hourly and e.time.endswith(":20") and e.days == () and e.after is None
    assert e.schedule == "hourly at :20 (local)"
    assert e.args == ("-m", "revenuechaser.scripts.board_fetch", "news-reading")
    assert e.tables_written == ("news_reading", "news_reading_second") and e.unit == "life-rc-fetch-news-reading"
    assert not e.default_install and not e.offpeak_gated


def test_the_task_queues_the_dashboard_job_and_waits_for_no_session():
    from revenuechaser.scripts import board_fetch
    assert board_fetch.ROUTES["news-reading"] == "news_reading"
    # The hour that has just finished is not a trading session: the pass must not wait for SPY's bar.
    assert "news-reading" not in board_fetch.NEEDS_SESSION


# ── the dashboard: the one writer ────────────────────────────────────────────────────────────────────────────────
def _client():
    from revenuechaser.app import dashboard
    from revenuechaser.core.tests.panel_client import panel_test_client
    dashboard.app.config["TESTING"] = True
    return dashboard, panel_test_client(dashboard.app)


def test_the_route_queues_the_pass_in_the_dashboard_and_paid_is_never_the_default(monkeypatch):
    """The dashboard holds the DuckDB writer (CLAUDE.md), so the hourly task queues it here and writes nothing
    itself. ``paid`` has to be said on the request: it is avo's word, never a default."""
    dashboard, client = _client()
    captured = []
    monkeypatch.setattr(dashboard.jobs, "submit", lambda module, params: captured.append((module, params)) or "j1")
    monkeypatch.setattr(dashboard.jobs, "active_id", lambda modules: None)

    assert client.post("/run/news_reading").status_code == 202
    assert captured == [("news_reading", {"allow_paid": False, "evren_busy": False})]

    assert client.post("/run/news_reading", json={"paid": "1"}).status_code == 202
    assert captured[-1] == ("news_reading", {"allow_paid": True, "evren_busy": False})

    monkeypatch.setattr(dashboard.jobs, "active_id", lambda modules: "busy")
    r = client.post("/run/news_reading")
    assert r.status_code == 409 and r.get_json()["job_id"] == "busy" and len(captured) == 2


def test_the_read_route_serves_the_stored_windows(monkeypatch):
    """The route reads the real clock, so this one stores the hour that has really just finished.

    A fixed past ``HOUR`` cannot be used here: ``hours`` is counted back from now, so a reading of a day the
    test chose would fall outside the route's default window and the route would correctly answer nothing.
    """
    start, end = reading.window()
    _store_headlines([("r1", "Oil slips as OPEC+ signals no change to output", "Briefing", end - 600, [])])
    _writer(monkeypatch, _reply({"tone": {"value": "risk_off", "headline_id": "r1",
                                          "quote": "Oil slips as OPEC+ signals no change to output"}}))
    assert reading.run()["stored"] == 1
    _dashboard, client = _client()
    body = client.get("/api/news/reading").get_json()
    assert body["ok"] and body["fields"] == list(reading.FIELDS)
    window = next(w for w in body["windows"] if w["window_end"] == end)
    assert window["window_start"] == start
    assert window["fields"]["tone"]["quote"] == "Oil slips as OPEC+ signals no change to output"
    assert client.get("/api/news/reading", query_string={"hours": "x"}).status_code == 400
    assert client.get("/api/news/reading", query_string={"hours": "0"}).status_code == 400


def test_the_job_is_wired_and_the_runner_notes_what_it_stored(monkeypatch):
    from revenuechaser.app import jobs, runners
    assert jobs._PRODUCES["news_reading"] == []            # it writes no page; the shell reloads nothing
    notes = []
    monkeypatch.setattr(runners.ledger, "add_note", notes.append)
    monkeypatch.setattr(reading, "pending", lambda: [(HOUR - 3600, HOUR)])
    monkeypatch.setattr(reading, "run", lambda **kw: {
        "window_start": HOUR - 3600, "window_end": HOUR, "headlines": 12, "stored": 2,
        "unsourced": ["tone: no quote"], "provider": "evren", "model": "m", "skipped": None, "error": None})
    assert runners.run_news_reading() is None
    assert "2 of 7 fields stored from 12 headlines" in notes[0] and "tone: no quote" in notes[0]

    monkeypatch.setattr(reading, "run", lambda **kw: dict(
        window_start=0, window_end=0, headlines=0, stored=0, unsourced=[], provider=None, model=None,
        skipped="no headline was stored in this hour", error=None))
    runners.run_news_reading()
    assert "no headline" in notes[1]
