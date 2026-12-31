"""The News headline sentiment read by an LLM (avo 13 Dec 2026): the job ``news.sentiment``.

The invariants:

- the pass labels only non-X headlines without a label under the current prompt, newest first, at most ``MAX_ROWS``
  a run, and stores ``llm-<prompt>/<model>`` with no probabilities;
- an answer that is not one of the three labels is not stored, so the headline is asked again next hour;
- moving the job to another writer does not read the backlog again (a row under the same prompt counts);
- a writer that refuses (peak hours, the day cap) stops the run before any parallel call and is a note, not a
  failed job;
- the job is on the registry with a paid writer offered, EVREN by default.

All text is invented. The writer is a fake: no network.
"""
from __future__ import annotations

import time

import pytest

from revenuechaser.core import llm_jobs, rawstore
from revenuechaser.module_news import sentiment_llm, store_reads, x_lane

ROWS = [("a", "ibkr", "record revenue beats estimates", 1_000.0),
        ("b", "ibkr", "company cuts guidance and announces layoffs", 2_000.0),
        ("c", "ibkr", "the board meets on tuesday", 3_000.0),
        ("x1", x_lane.PROVIDER, "profit rose sharply", 4_000.0)]
ANSWERS = {"record revenue beats estimates": "Positive.", "company cuts guidance and announces layoffs": "negative",
           "the board meets on tuesday": "I think it is neutral"}


def _headlines(rows) -> None:
    rawstore.write_rows(store_reads.HEADLINES, [
        {"headline_id": hid, "provider": provider, "published_at": at, "headline": text, "source": "Dow Jones",
         "tickers": "[]", "url": None, "fetched_at": at, "run_id": "r", "run_at": at}
        for hid, provider, text, at in rows])


def _stored() -> dict[str, dict]:
    return {r["headline_id"]: r for r in rawstore.query(f"SELECT * FROM {store_reads.SENTIMENT}", db="news")}


class FakeWriter:
    def __init__(self, refuse=None):
        self.asked, self.refuse = [], refuse

    def complete(self, system, user, **kw):
        assert system == sentiment_llm.SYSTEM and kw["json_mode"] is False and kw["use_cache"] is False
        self.calls = getattr(self, "calls", 0) + 1
        if self.refuse is not None:
            raise self.refuse
        text = user.removeprefix("Headline: ")
        self.asked.append((text, kw["model"]))
        return ANSWERS[text]


@pytest.fixture
def writer(monkeypatch):
    w = FakeWriter()
    monkeypatch.setattr(llm_jobs, "client", lambda job: w)
    monkeypatch.setattr(llm_jobs, "pair", lambda job: ("evren", "evren-deepseek-v4.1-flash"))
    return w


def test_a_run_labels_the_waiting_non_x_headlines(writer):
    _headlines(ROWS)
    out = sentiment_llm.run(run_id="job-1", now=5_000.0)
    assert {t for t, _ in writer.asked} == {r[2] for r in ROWS[:3]}         # the X post is not asked
    assert (out["scored"], out["asked"], out["unusable"], out["stopped"]) == (2, 3, 1, None)
    got = _stored()
    assert set(got) == {"a", "b"}                         # "I think it is neutral" is not a label: asked again
    assert got["a"]["label"] == "positive" and got["b"]["label"] == "negative"
    assert got["a"]["model_version"] == "llm-p1/evren-deepseek-v4.1-flash" and got["a"]["run_id"] == "job-1"
    assert got["a"]["p_pos"] is None and got["a"]["scored_at"] == 5_000.0
    read = store_reads.sentiment_of(["a", "x1", "missing", ""])     # the reader, pinned when the TF-IDF test went
    assert set(read) == {"a"} and read["a"]["label"] == "positive"
    assert store_reads.sentiment_of([]) == {}
    writer.asked.clear()
    sentiment_llm.run()
    assert [t for t, _ in writer.asked] == ["the board meets on tuesday"]


def test_another_writer_does_not_read_the_backlog_again(writer, monkeypatch):
    _headlines(ROWS)
    sentiment_llm.run()
    monkeypatch.setattr(llm_jobs, "pair", lambda job: ("deepseek", "deepseek-v4-flash"))
    writer.asked.clear()
    sentiment_llm.run()
    assert writer.asked == [("the board meets on tuesday", "deepseek-v4-flash")]


def test_an_older_tfidf_score_is_read_again(writer):
    _headlines(ROWS[:1])
    rawstore.write_rows(store_reads.SENTIMENT, [{"headline_id": "a", "label": "neutral", "p_pos": 0.3, "p_neu": 0.4,
                                                 "p_neg": 0.3, "model_version": "0943f4b022d6", "scored_at": 1.0,
                                                 "run_id": "old"}])
    assert sentiment_llm.run()["scored"] == 1 and _stored()["a"]["label"] == "positive"


def test_a_run_reads_at_most_max_rows_newest_first(writer):
    _headlines(ROWS)
    out = sentiment_llm.run(max_rows=1)
    assert writer.asked == [("the board meets on tuesday", "evren-deepseek-v4.1-flash")]
    assert out["waiting_left"] is True


@pytest.mark.parametrize("error", ["PeakHours", "BudgetSpent"])
def test_a_refusing_gate_stops_the_run_and_stores_nothing(writer, error):
    from datetime import datetime, timezone
    exc = getattr(llm_jobs, error)
    writer.refuse = exc(datetime(2026, 12, 14, 10, tzinfo=timezone.utc)) if error == "PeakHours" else exc("day cap")
    _headlines(ROWS)
    out = sentiment_llm.run()
    assert out["scored"] == 0 and out["asked"] == 0 and out["stopped"] and out["waiting_left"] is True
    assert writer.calls == 1                              # no parallel call after the first refusal
    assert _stored() == {}


def test_failing_calls_stop_the_run_after_max_errors(writer, monkeypatch):
    from revenuechaser.core.providers import deepseek
    monkeypatch.setattr(sentiment_llm, "MAX_ERRORS", 2)
    monkeypatch.setitem(sentiment_llm.WORKERS, "evren", 1)
    writer.refuse = deepseek.DeepSeekTransientError("HTTP 503")
    _headlines(ROWS)
    out = sentiment_llm.run()
    assert writer.calls == 2 and out["asked"] == 2 and out["unusable"] == 2 and "2 calls failed" in out["stopped"]
    assert _stored() == {}


def test_the_runner_writes_a_note_and_never_fails(writer, monkeypatch):
    from revenuechaser.app import runners
    notes = []
    monkeypatch.setattr(runners.ledger, "add_note", notes.append)
    monkeypatch.setattr(runners, "run_id", lambda: "job-9")
    _headlines(ROWS)
    assert runners.run_news_sentiment() is None
    assert notes == ["News sentiment: 2 headlines labelled by evren evren-deepseek-v4.1-flash (3 asked, 1 unusable); "
                     "more wait for the next run (at most 15 a run)"]


def test_the_job_offers_a_paid_writer_and_defaults_to_evren():
    job = llm_jobs.JOBS[sentiment_llm.JOB]
    assert job.paid_ok and job.where == "module_news/sentiment_llm.py" and not job.env
    assert llm_jobs.default_provider(sentiment_llm.JOB) == "evren"


@pytest.mark.parametrize("reply,label", [("positive", "positive"), (" Neutral. ", "neutral"), ("NEGATIVE", "negative"),
                                         ("", None), ("positive news", None), (None, None)])
def test_parse_takes_one_label_word_only(reply, label):
    assert sentiment_llm.parse(reply) == label


# ── the backup writer (avo, 28 Dec 2026) ─────────────────────────────────────────────────────────────────────────

@pytest.fixture
def backup(writer, monkeypatch):
    from revenuechaser.core import llm_writers
    from revenuechaser.core.providers import deepseek
    second = FakeWriter()
    monkeypatch.setenv("LITELLM_RC_KEY", "sentinel")
    monkeypatch.setattr(llm_jobs, "backup", lambda job: ("deepseek", "deepseek-v4-flash-think"))
    monkeypatch.setattr(llm_writers, "client", lambda slug: second)
    monkeypatch.setattr(deepseek, "peak_blocked", lambda now=None: False)
    monkeypatch.setitem(sentiment_llm.WORKERS, "deepseek", 1)
    return second


def test_a_busy_evren_sends_the_run_to_the_backup_with_the_backups_own_limit(writer, backup, monkeypatch):
    from revenuechaser.app import runners
    notes = []
    monkeypatch.setattr(runners.ledger, "add_note", notes.append)
    monkeypatch.setattr(sentiment_llm, "MAX_ROWS", 1)
    _headlines(ROWS)
    runners.run_news_sentiment(evren_busy=True)
    assert writer.asked == [] and len(backup.asked) == 3               # not EVREN's one row a run
    assert {r["model_version"] for r in _stored().values()} == {"llm-p1/deepseek-v4-flash-think"}
    assert "labelled by deepseek deepseek-v4-flash-think" in notes[0] and "the backup writer, because EVREN is busy" in notes[0]


def test_a_busy_evren_and_a_refusing_backup_leave_the_headlines_with_a_note(writer, backup, monkeypatch):
    from revenuechaser.app import runners
    from revenuechaser.core.providers import deepseek
    notes = []
    monkeypatch.setattr(runners.ledger, "add_note", notes.append)
    monkeypatch.setattr(deepseek, "peak_blocked", lambda now=None: True)
    _headlines(ROWS)
    runners.run_news_sentiment(evren_busy=True)
    assert writer.asked == backup.asked == [] and _stored() == {}
    assert "stopped: EVREN is busy with another run and the DeepSeek API is off-peak only" in notes[0]


def test_a_failing_evren_is_not_counted_against_the_run_and_each_row_names_its_model(writer, backup):
    asked = writer.complete

    def once(system, user, **kw):
        if writer.asked:
            raise llm_jobs.TransientError("EVREN HTTP 503")
        return asked(system, user, **kw)
    writer.complete = once
    _headlines([ROWS[0], ROWS[1]])
    out = sentiment_llm.run()
    assert (out["scored"], out["unusable"], out["stopped"], out["provider"]) == (2, 0, None, "deepseek")
    assert "503" in out["moved"] and out["spent_usd"] is not None
    assert {r["headline_id"]: r["model_version"].split("/")[1] for r in _stored().values()} == {
        "b": "evren-deepseek-v4.1-flash", "a": "deepseek-v4-flash-think"}


def test_an_idle_evren_reads_its_own_few_rows_though_a_backup_is_chosen(writer, backup, monkeypatch):
    monkeypatch.setattr(sentiment_llm, "MAX_ROWS", 1)
    _headlines(ROWS)
    out = sentiment_llm.run()
    assert (out["asked"], out["moved"], out["waiting_left"]) == (1, "", True) and backup.asked == []


def test_a_run_that_moves_to_evren_keeps_to_evrens_short_cap(writer, backup, monkeypatch):
    """Main DeepSeek, backup EVREN: one failed call may not send a paid writer's 200 rows to a writer that takes 31 s a row."""
    monkeypatch.setattr(llm_jobs, "pair", lambda job: ("deepseek", "deepseek-v4-flash-think"))
    monkeypatch.setattr(llm_jobs, "backup", lambda job: ("evren", "evren-deepseek-v4.1-flash"))
    monkeypatch.setattr(sentiment_llm, "MAX_ROWS", 1)
    asked = writer.complete

    def once(system, user, **kw):
        if writer.asked:
            raise llm_jobs.TransientError("DeepSeek HTTP 503")
        return asked(system, user, **kw)
    writer.complete = once
    _headlines(ROWS)
    out = sentiment_llm.run()
    assert (out["asked"], out["provider"], out["waiting_left"], out["stopped"]) == (2, "evren", True, None)
    assert len(backup.asked) == 1


def test_eight_threads_that_move_to_evren_together_keep_to_its_short_cap(writer, backup, monkeypatch):
    """The calls that wait for EVREN count too, or a run asks up to seven rows past the cap and outlasts its turn (#3377)."""
    monkeypatch.setattr(llm_jobs, "pair", lambda job: ("deepseek", "deepseek-v4-flash-think"))
    monkeypatch.setattr(llm_jobs, "backup", lambda job: ("evren", "evren-deepseek-v4.1-flash"))
    monkeypatch.setitem(sentiment_llm.WORKERS, "deepseek", 8)
    monkeypatch.setattr(sentiment_llm, "MAX_ROWS", 12)                 # more than the threads: a call that is back frees its place
    asked = []

    def main(system, user, **kw):
        asked.append(user)
        if len(asked) > 1:
            raise llm_jobs.TransientError("DeepSeek HTTP 503")
        return "neutral"

    def evren(system, user, **kw):
        time.sleep(0.01)
        backup.asked.append(user)
        return "neutral"
    writer.complete, backup.complete = main, evren
    _headlines([(f"h{i}", "ibkr", f"headline {i}", 1_000.0 + i) for i in range(40)])
    out = sentiment_llm.run()
    assert len(backup.asked) == 12 and (out["scored"], out["waiting_left"]) == (13, True)


# ── EVREN's turn, held by the job itself ────────────────────────────────────────────────────────────────────────

@pytest.fixture
def notes(monkeypatch):
    from revenuechaser.app import runners
    said = []
    monkeypatch.setattr(runners.ledger, "add_note", said.append)
    monkeypatch.setattr(runners, "NEWS_TURN_S", 0.0)
    return said


def _locks_while_asked(writer, monkeypatch) -> list[set[str]]:
    from revenuechaser.core import job_lock
    seen, asked = [], writer.complete
    monkeypatch.setattr(writer, "complete", lambda *a, **kw: seen.append({n for n, _ in job_lock.holders()}) or asked(*a, **kw))
    return seen


def test_a_news_job_holds_evren_for_itself_with_or_without_its_timer(writer, notes, monkeypatch):
    """A timer that ends early, and a job a person starts, left the job at EVREN beside the SEC reader."""
    from revenuechaser.app import runners
    from revenuechaser.core import job_lock
    seen = _locks_while_asked(writer, monkeypatch)
    _headlines(ROWS[:1])
    runners.run_news_sentiment()
    assert seen == [{"evren_news", "evren_turn"}]
    _headlines(ROWS[1:2])
    with job_lock.acquire("evren_turn") as timer:
        assert timer
        runners.run_news_sentiment()
    assert seen[1:] == [{"evren_news", "evren_turn"}] and len(_stored()) == 2
    assert job_lock.holders() == []


def test_a_timer_that_ends_in_the_middle_of_the_job_leaves_evren_held(writer, notes, monkeypatch):
    from revenuechaser.app import runners
    from revenuechaser.core import job_lock
    timer, asked, seen = job_lock.acquire("evren_turn"), writer.complete, []

    def complete(*a, **kw):
        timer.__exit__(None, None, None)
        seen.append({name for name, _ in job_lock.holders()})
        return asked(*a, **kw)
    monkeypatch.setattr(writer, "complete", complete)
    _headlines(ROWS[:1])
    assert timer.__enter__()
    runners.run_news_sentiment()
    assert seen == [{"evren_news"}] and job_lock.holders() == []


def test_a_news_job_does_not_ask_evren_beside_the_reader(writer, notes):
    from revenuechaser.app import runners
    from revenuechaser.core import job_lock
    _headlines(ROWS)
    with job_lock.acquire("sec_reads_ask"), job_lock.acquire("evren_turn"):
        runners.run_news_sentiment()
    assert writer.asked == [] and _stored() == {} and "EVREN is busy with another run" in notes[0]


def test_a_run_without_evren_leaves_it_to_the_reader(writer, backup, notes, monkeypatch):
    """By the timer's word, because the turn did not come, and when neither writer is EVREN."""
    from revenuechaser.app import runners
    from revenuechaser.core import job_lock
    seen = _locks_while_asked(backup, monkeypatch)
    reader = {"sec_reads_ask", "evren_turn"}
    with job_lock.acquire("sec_reads_ask"), job_lock.acquire("evren_turn"):
        _headlines(ROWS[:1])
        runners.run_news_sentiment(evren_busy=True)
        _headlines(ROWS[1:2])
        runners.run_news_sentiment()
        assert seen == [reader, reader] and writer.asked == []
        monkeypatch.setattr(runners, "NEWS_TURN_S", 3600.0)
        monkeypatch.setattr(llm_jobs, "pair", lambda job: ("deepseek", "deepseek-v4-flash-think"))
        monkeypatch.setattr(llm_jobs, "backup", lambda job: None)
        with runners._news_at_evren(sentiment_llm.JOB, False) as busy:
            assert busy is False and {n for n, _ in job_lock.holders()} == reader


@pytest.mark.parametrize("busy", [False, True])
def test_the_reading_job_holds_evren_in_the_same_way(notes, monkeypatch, busy):
    from revenuechaser.app import runners
    from revenuechaser.core import job_lock
    monkeypatch.setattr(llm_jobs, "pair", lambda job: ("evren", "evren-deepseek-v4.1-flash"))
    seen = []
    monkeypatch.setattr(runners, "_read_the_news", lambda paid, taken: seen.append((paid, taken, {n for n, _ in job_lock.holders()})))
    runners.run_news_reading(allow_paid=True, evren_busy=busy)
    assert seen == [(True, busy, set() if busy else {"evren_news", "evren_turn"})]
