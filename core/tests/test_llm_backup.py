"""The backup writer of an LLM job (avo, 28 Dec 2026 23:14 and 23:44: "Ikincil model secilebilsin", "Tum model cagrilari icin").

Three things are held here: what may be chosen and saved, when a run moves to its backup and when it must not, and that a paid
backup keeps the off-peak gate, the day cap and the ledger. The chat clients are fakes or answer over ``mock_httpx``'s boundary.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from revenuechaser.core import board_settings, llm_backup, llm_jobs, llm_prices, llm_spend, llm_writers, settings_store
from revenuechaser.core.providers import deepseek, evren
from revenuechaser.core.tests.panel_client import panel_test_client
from revenuechaser.rcdata import ops

KEY = "LITELLM_RC_KEY"
NEWS = llm_jobs.JOBS["news.sentiment"]
CREDIT = llm_jobs.JOBS["credit_report.reading"]
THINK = "deepseek-v4-flash-think"
EVREN = ("evren", "evren-deepseek-v4.1-flash")
PICK = {NEWS.backup_writer_key: "deepseek", NEWS.backup_model_key: THINK}
#: The jobs that take none, with the reason their Settings row shows.
WITHOUT = {"relatedness.profiles", "sec_reads.earnings.special", "sec_reads.earnings.hard"}


@pytest.fixture(autouse=True)
def _box(monkeypatch):
    monkeypatch.setenv(KEY, "sentinel-backup-key")
    for name in (llm_spend.ENV, llm_spend.CAP_ENV, llm_prices.PRICES_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(deepseek, "peak_blocked", lambda now=None: False)


@pytest.fixture
def chosen(monkeypatch):
    monkeypatch.setattr(settings_store, "overrides", lambda board: dict(PICK))


class Fake:
    """A chat client that raises or answers its script, the last step again and again."""

    def __init__(self, *script):
        self.script, self.asked = list(script), []

    def complete(self, system, user, **kw):
        self.asked.append(kw)
        step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(step, BaseException):
            raise step
        return step


@pytest.fixture
def clients(monkeypatch):
    def put(main: Fake, backup: Fake) -> None:
        monkeypatch.setattr(llm_writers, "client", lambda slug: main if slug == "evren" else backup)
    return put


# ── what may be chosen ──────────────────────────────────────────────────────────────────────────────────────────

def test_every_job_starts_without_a_backup_and_only_three_take_none():
    assert {j.id for j in llm_jobs.JOBS.values() if j.no_backup} == WITHOUT
    for row in llm_jobs.options():
        assert llm_jobs.backup(row["job"]) is None
        assert (row["backup_provider"], row["backup_model"], row["backup_paid"]) == ("none", "none", False)
        assert bool(row["backup_writers"]) == (row["job"] not in WITHOUT) == (row["no_backup"] == "")


def test_a_job_that_refuses_a_paid_main_writer_takes_a_paid_backup():
    for job in (CREDIT, llm_jobs.JOBS["news.reading"]):
        assert board_settings.validate(llm_jobs.BOARD, {job.backup_writer_key: "deepseek", job.backup_model_key: THINK}) == []
        assert board_settings.validate(llm_jobs.BOARD, {job.writer_key: "deepseek", job.model_key: THINK}) != []


@pytest.mark.parametrize("changes, word", [
    ({NEWS.backup_writer_key: "evren", NEWS.backup_model_key: EVREN[1]}, "main provider"),
    ({NEWS.backup_writer_key: "deepseek", NEWS.backup_model_key: EVREN[1]}, "deepseek's models"),
    ({NEWS.backup_writer_key: "deepseek"}, "deepseek's models"),
    ({NEWS.backup_model_key: THINK}, "needs a"),
    ({CREDIT.backup_writer_key: "claude", CREDIT.backup_model_key: "claude-sonnet-5-5-high-a"}, "cannot be chosen"),
    ({"SEC_READS_EARNINGS_HARD_BACKUP_WRITER": "deepseek"}, "unknown setting")])
def test_a_backup_that_does_not_fit_is_refused_in_words(changes, word):
    assert any(word in m for m in board_settings.validate(llm_jobs.BOARD, changes))


def test_a_backup_without_its_key_on_this_box_is_refused(monkeypatch):
    monkeypatch.delenv(KEY, raising=False)
    assert any(KEY in m for m in board_settings.validate(llm_jobs.BOARD, PICK))


def test_a_stored_backup_on_the_main_provider_or_with_another_writers_model_reads_as_none(monkeypatch):
    for stored in ({**PICK, NEWS.writer_key: "deepseek", NEWS.model_key: THINK}, {**PICK, NEWS.backup_model_key: EVREN[1]}):
        monkeypatch.setattr(settings_store, "overrides", lambda board, stored=stored: stored)
        assert llm_jobs.backup(NEWS.id) is None


def test_a_stored_backup_that_no_longer_fits_blocks_no_other_jobs_save(monkeypatch):
    """The page shows it as none, so it sends nothing for it."""
    monkeypatch.setattr(settings_store, "overrides", lambda board: {
        CREDIT.backup_writer_key: "claude", CREDIT.backup_model_key: "claude-sonnet-5-5-high-a"})
    assert llm_jobs.backup(CREDIT.id) is None
    assert board_settings.validate(llm_jobs.BOARD, PICK) == []
    assert board_settings.validate(llm_jobs.BOARD, {CREDIT.backup_model_key: THINK}) != []


@pytest.mark.parametrize("stored, changes", [
    # its model is retired: the row reads "none", and a save of the model alone would bring it back
    ({NEWS.backup_writer_key: "deepseek", NEWS.backup_model_key: "deepseek-retired"}, {NEWS.backup_model_key: THINK}),
    # the main writer was on its provider and moves away: no backup key is in the save at all
    ({**PICK, NEWS.writer_key: "deepseek", NEWS.model_key: THINK}, {NEWS.writer_key: "evren", NEWS.model_key: EVREN[1]})])
def test_a_stored_paid_backup_that_counts_again_is_confirmed_like_a_new_one(monkeypatch, stored, changes):
    monkeypatch.setattr(settings_store, "overrides", lambda board: dict(stored))
    assert llm_jobs.backup(NEWS.id) is None
    assert llm_jobs.paid_backups(changes) == [(NEWS, "deepseek", THINK)]
    assert llm_jobs.paid_backups({CREDIT.model_key: EVREN[1]}) == []


def test_the_confirm_gives_the_calculated_cost_for_the_deepseek_api_alone():
    assert "under $10 a month" in llm_jobs.paid_backup_text([(NEWS, "deepseek", THINK)])
    assert "when its main model is busy or fails" in llm_jobs.paid_backup_text([(NEWS, "deepseek", THINK)])
    sec = llm_jobs.paid_backup_text([(llm_jobs.get("sec_reads.earnings.call"), "deepseek", THINK)])
    assert "when its main model fails" in sec and "busy" not in sec        # a SEC read waits while EVREN is busy
    claude = llm_jobs.paid_backup_text([(NEWS, "claude", "claude-sonnet-5-5-high-a")])
    assert "$10" not in claude and "not calculated" in claude


# ── the save ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_paid_backup_is_saved_only_with_the_login_and_the_confirm(rawstore_tmp_db):
    from revenuechaser.app import dashboard
    dashboard.app.config["TESTING"] = True
    client, login = panel_test_client(dashboard.app), {"Tailscale-User-Login": "avo@tailnet.invalid"}
    url = "/api/settings/llm-writers/save"
    asked = client.post(url, json={"changes": PICK}, headers=login)
    body = asked.get_json()
    assert asked.status_code == 400 and [e.startswith("confirm the paid writer first") for e in body["errors"]] == [True]
    assert "News · headline sentiment may use DeepSeek API" in body["paid"] and "$25 day cap" in body["paid"]
    assert "under $10 a month" in body["paid"]
    refused = client.post(url, json={"changes": PICK, "confirm_paid": True})
    assert refused.status_code == 400 and "Tailscale login" in " ".join(refused.get_json()["errors"])
    assert ops.setting_changes(llm_jobs.BOARD) == []

    saved = client.post(url, json={"changes": PICK, "confirm_paid": True}, headers=login)
    row = {j["job"]: j for j in saved.get_json()["jobs"]}[NEWS.id]
    assert (row["provider"], row["backup_provider"], row["backup_model"], row["backup_paid"]) == ("evren", "deepseek", THINK, True)
    assert llm_jobs.backup(NEWS.id) == ("deepseek", THINK) and llm_jobs.pair(NEWS.id) == EVREN
    assert client.post(url, json={"changes": PICK}, headers=login).status_code == 200      # nothing new to confirm
    client.post("/api/settings/llm-writers/reset")
    assert llm_jobs.backup(NEWS.id) is None


# ── when a run moves ────────────────────────────────────────────────────────────────────────────────────────────

def test_a_failing_main_writer_hands_the_rest_of_the_run_to_the_backup(chosen, clients):
    main, backup = Fake("one", llm_jobs.TransientError("EVREN HTTP 503"), "never"), Fake("two")
    clients(main, backup)
    writer = llm_backup.Writer(NEWS.id)
    assert writer.ask("s", "u") == ("one", EVREN) and writer.moved == ""
    assert writer.ask("s", "u", model="ignored") == ("two", ("deepseek", THINK))
    assert writer.complete("s", "u") == "two" and writer.last_model == THINK
    assert (len(main.asked), len(backup.asked)) == (2, 2) and "503" in writer.moved
    assert main.asked[0]["capacity_attempts"] == llm_backup.CAPACITY_ATTEMPTS and "capacity_attempts" not in backup.asked[0]
    assert llm_backup.Writer(NEWS.id).pair == EVREN                # the next run starts with the main one again


@pytest.mark.parametrize("error", [llm_jobs.AuthError("key refused"), llm_jobs.Error("no content")])
def test_a_refused_key_or_an_unusable_reply_does_not_move_the_run(chosen, clients, error):
    backup = Fake("two")
    clients(Fake(error), backup)
    writer = llm_backup.Writer(NEWS.id)
    with pytest.raises(type(error)):
        writer.ask("s", "u")
    assert writer.moved == "" and backup.asked == []


def test_without_a_backup_the_job_runs_as_it_did(clients):
    main = Fake(llm_jobs.TransientError("EVREN HTTP 503"))
    clients(main, Fake("two"))
    writer = llm_backup.Writer(NEWS.id)
    assert writer.pair == EVREN and not llm_backup.instead_of_evren(NEWS.id)
    with pytest.raises(llm_jobs.TransientError):
        writer.ask("s", "u")
    assert "capacity_attempts" not in main.asked[0]                # EVREN is waited out in full


def test_a_closed_backup_leaves_the_job_with_its_main_writer(chosen, clients, monkeypatch, rawstore_tmp_db):
    main, backup = Fake(llm_jobs.TransientError("EVREN HTTP 503")), Fake("two")
    clients(main, backup)
    assert llm_backup.instead_of_evren(NEWS.id)
    for shut in (lambda m: m.setattr(deepseek, "peak_blocked", lambda now=None: True), lambda m: m.setenv(llm_spend.CAP_ENV, "0")):
        with monkeypatch.context() as m:
            shut(m)
            assert not llm_backup.instead_of_evren(NEWS.id)
            writer = llm_backup.Writer(NEWS.id)
            with pytest.raises(llm_jobs.TransientError, match="503"):
                writer.ask("s", "u")
            assert writer.moved == "" and "capacity_attempts" not in main.asked[-1]
    assert backup.asked == []


def test_a_run_started_for_a_busy_evren_asks_nobody_when_its_backup_refuses(chosen, clients, monkeypatch, rawstore_tmp_db):
    """The timer has no turn for EVREN then: a call would run beside the reader that holds it (RC-public #3253)."""
    main, backup = Fake("one"), Fake("two")
    clients(main, backup)
    for shut, why in ((lambda m: m.setenv(llm_spend.CAP_ENV, "0"), "cap"),
                      (lambda m: m.setattr(deepseek, "peak_blocked", lambda now=None: True), "off-peak"),
                      (lambda m: m.setattr(llm_writers, "missing", lambda slug: KEY), "key of its backup deepseek is missing"),
                      (lambda m: m.setattr(settings_store, "overrides", lambda board: {}), "no backup is chosen")):
        with monkeypatch.context() as m:
            shut(m)
            with pytest.raises(llm_jobs.BudgetSpent, match=f"^EVREN is busy with another run and .*{why}"):
                llm_backup.Writer(NEWS.id, evren_busy=True).ask("s", "u")
    assert main.asked == backup.asked == []


def test_a_busy_evren_starts_the_run_on_the_backup_but_never_moves_a_run_to_evren(chosen, clients, monkeypatch):
    main, backup = Fake("one"), Fake("two")
    clients(main, backup)
    assert llm_backup.Writer(NEWS.id, evren_busy=True).ask("s", "u")[1] == ("deepseek", THINK) and main.asked == []
    monkeypatch.setattr(settings_store, "overrides", lambda board: {
        NEWS.writer_key: "deepseek", NEWS.model_key: THINK, NEWS.backup_writer_key: "evren", NEWS.backup_model_key: EVREN[1]})
    assert not llm_backup.instead_of_evren(NEWS.id)
    writer = llm_backup.Writer(NEWS.id, evren_busy=True)
    assert writer.pair == ("deepseek", THINK)
    clients(main, Fake(llm_jobs.TransientError("DeepSeek HTTP 503")))
    writer = llm_backup.Writer(NEWS.id, evren_busy=True)
    with pytest.raises(llm_jobs.TransientError):        # another run has EVREN's turn (#3377)
        writer.ask("s", "u")
    assert main.asked == [] and llm_backup.Writer(NEWS.id).ask("s", "u")[1] == EVREN


def test_a_run_of_many_threads_asks_evren_as_many_at_a_time_as_it_takes(chosen, monkeypatch):
    monkeypatch.setattr(settings_store, "overrides", lambda board: {
        NEWS.writer_key: "deepseek", NEWS.model_key: THINK, NEWS.backup_writer_key: "evren", NEWS.backup_model_key: EVREN[1]})
    now, most = [], []

    class Evren:
        @staticmethod
        def complete(system, user, **kw):
            now.append(1)
            most.append(len(now))
            time.sleep(0.02)
            now.pop()
            return "two"

    monkeypatch.setattr(llm_writers, "client", lambda slug: Evren if slug == "evren" else Fake(llm_jobs.TransientError("503")))
    writer = llm_backup.Writer(NEWS.id)
    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(lambda _: writer.complete("s", "u"), range(8))) == ["two"] * 8
    assert max(most) == evren.MAX_WORKERS


# ── the clients under it ────────────────────────────────────────────────────────────────────────────────────────

class _Http:
    def __init__(self, status, payload, text=""):
        self.status_code, self._payload, self.text, self.headers, self.sent = status, payload, text, {}, []

    def json(self):
        return self._payload

    def post(self, url, json=None, headers=None):
        self.sent.append(json)
        return self


def test_evren_waits_less_often_for_a_job_that_has_a_backup(monkeypatch):
    slept = []
    monkeypatch.setattr(evren, "_sleep", slept.append)
    full = _Http(503, {}, '{"error": {"code": "model_capacity_exhausted"}}')
    with pytest.raises(evren.EvrenTransientError):
        evren.complete("s", "u", client=full, use_cache=False, capacity_attempts=1)
    assert (len(full.sent), len(slept)) == (2, 1)


@pytest.mark.parametrize("model, asked, room", [(THINK, False, deepseek.THINK_MIN_TOKENS), ("deepseek-v4-flash-nothink", True, 200)])
def test_the_picked_name_decides_the_thinking_not_the_jobs_code(rawstore_tmp_db, model, asked, room):
    http = _Http(200, {"choices": [{"message": {"content": "{}"}}]})
    deepseek.complete("s", "u", client=http, use_cache=False, model=model, thinking=asked, max_tokens=200)
    (body,) = http.sent
    assert (body["model"], body["max_tokens"], "temperature" in body) == (model, room, model.endswith("-nothink"))


@pytest.mark.parametrize("off_peak, usd_micros", [(True, 750_000), (False, 1_500_000)])
def test_deepseek_is_booked_by_its_tokens_and_twice_in_its_peak_hours(rawstore_tmp_db, monkeypatch, off_peak, usd_micros):
    monkeypatch.setattr(deepseek.offpeak, "is_off_peak", lambda now=None: off_peak)
    usage = {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000}
    deepseek.complete("s", "u", client=_Http(200, {"choices": [{"message": {"content": "{}"}}], "usage": usage}),
                      use_cache=False, model=THINK)
    assert ops.spend_micros_today("deepseek") == usd_micros
