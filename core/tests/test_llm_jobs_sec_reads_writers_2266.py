"""#2266 LA1-F1, LA5-F1, LA5-M1-r: the SEC reading service runs on EVREN or DeepSeek only.

``rcdata.build.sec_reads.questions.register`` refuses any other provider at import, so a ``claude`` pick for a
``sec_reads.*`` job on Settings broke the importer instead of skipping one question. The registry now neither offers
nor saves it, and a stored or exported one reads the job's default.

Offline: only the registry is read.
"""
from __future__ import annotations

from revenuechaser.core import board_settings, llm_jobs, settings_store
from revenuechaser.rcdata.build.sec_reads import questions

KEY = "LITELLM_RC_KEY"
#: Every SEC job but the one DeepSeek alone may write (``earnings.special``, #2719).
SEC = [j for j in llm_jobs.JOBS.values() if j.id.startswith("sec_reads.") and j.id != "sec_reads.earnings.special"]


def test_the_sec_reads_writers_are_the_services_pools():
    assert llm_jobs.SEC_READS_WRITERS == questions.PROVIDERS
    assert SEC and all(j.writers == questions.PROVIDERS for j in SEC)


def test_claude_cannot_be_saved_for_a_sec_reads_job(monkeypatch):
    monkeypatch.setenv(KEY, "sentinel-2266-key")
    for job in SEC:
        msgs = board_settings.validate(llm_jobs.BOARD, {job.writer_key: "claude",
                                                        job.model_key: "claude-sonnet-5-5-high-a"})
        assert any(job.writer_key in m and "evren, deepseek only" in m for m in msgs), job.id


def test_claude_stays_savable_where_the_job_can_run_it(monkeypatch):
    monkeypatch.setenv(KEY, "sentinel-2266-key")
    job = llm_jobs.JOBS["news.sentiment"]
    assert board_settings.validate(llm_jobs.BOARD, {job.writer_key: "claude",
                                                    job.model_key: "claude-sonnet-5-5-high-a"}) == []


def test_the_card_does_not_offer_claude_for_a_sec_reads_job(monkeypatch):
    monkeypatch.setenv(KEY, "sentinel-2266-key")
    rows = {r["job"]: r for r in llm_jobs.options()}
    for job in SEC:
        writers = {w["provider"]: w for w in rows[job.id]["writers"]}
        assert writers["claude"]["selectable"] is False
        assert writers["evren"]["selectable"] is True and writers["deepseek"]["selectable"] is True
    sentiment = {w["provider"]: w for w in rows["news.sentiment"]["writers"]}
    assert sentiment["claude"]["selectable"] is True


def test_a_stored_claude_pick_reads_the_default_so_the_importer_never_breaks(monkeypatch):
    monkeypatch.delenv("RC_SEC_READS_PROVIDER", raising=False)
    monkeypatch.setattr(settings_store, "overrides", lambda board: {
        "SEC_READS_EARNINGS_CALL_WRITER": "claude", "SEC_READS_EARNINGS_CALL_MODEL": "claude-sonnet-5-5-high-a"})
    provider, model = llm_jobs.pair("sec_reads.earnings.call")
    assert (provider, model) == ("evren", "evren-deepseek-v4.1-flash-nothink")
    assert provider in questions.PROVIDERS


def test_an_exported_claude_switch_leaves_the_sec_jobs_on_evren(monkeypatch):
    monkeypatch.setenv("RC_SEC_READS_PROVIDER", "claude")
    assert {llm_jobs.default_provider(j.id) for j in SEC} == {"evren"}


def test_a_job_evren_may_not_write_stays_on_its_own_writer_and_every_such_question_waits_to_be_named(monkeypatch):
    """#2719: EVREN failed the trial of ``earnings.special``; the paid writer never answers it in a Fetch, a timer or a build."""
    monkeypatch.setenv(KEY, "sentinel-2266-key")
    job = llm_jobs.JOBS["sec_reads.earnings.special"]
    monkeypatch.setattr(settings_store, "overrides", lambda board: {job.writer_key: "evren", job.model_key: "evren-deepseek-v4.1-flash"})
    assert llm_jobs.pair(job.id) == ("deepseek", "deepseek-v4-flash")
    (row,) = [r for r in llm_jobs.options() if r["job"] == job.id]
    assert [w["provider"] for w in row["writers"] if w["selectable"]] == ["deepseek"]
    from revenuechaser.rcdata.build.sec_reads import earnings_special
    for q in (earnings_special.CALL_THIRD, earnings_special.CALL_SPECIAL):
        assert (q.provider, q.by_request) == ("deepseek", True)
