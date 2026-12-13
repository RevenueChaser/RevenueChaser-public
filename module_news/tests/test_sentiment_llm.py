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
                     "more wait for the next run (at most 25 a run)"]


def test_the_job_offers_a_paid_writer_and_defaults_to_evren():
    job = llm_jobs.JOBS[sentiment_llm.JOB]
    assert job.paid_ok and job.where == "module_news/sentiment_llm.py" and not job.env
    assert llm_jobs.default_provider(sentiment_llm.JOB) == "evren"


@pytest.mark.parametrize("reply,label", [("positive", "positive"), (" Neutral. ", "neutral"), ("NEGATIVE", "negative"),
                                         ("", None), ("positive news", None), (None, None)])
def test_parse_takes_one_label_word_only(reply, label):
    assert sentiment_llm.parse(reply) == label
