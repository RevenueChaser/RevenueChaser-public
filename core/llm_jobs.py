"""One registry of the LLM jobs (#404): which provider and model runs each of them.

**Decision (b), one writer per job** (avo, 4 Nov 2026 19:45): every job that calls a model has its own
``(provider, model)`` pair, chosen on the Settings page. The pair can change at any time; the next run of that
job uses the new pair and a running job is not affected.

The writers themselves are :mod:`core.llm_writers` — that stays the one registry of providers, models,
credential names and the paid flag. This module adds the second half: the list of jobs and, per job, the two
settings that name its pair.

A job's default is EVREN, the owner's own gate, with no fee (avo: "Varsayılan her işte EVREN kalır"). A move to a
paid writer is only ever avo's own choice on the Settings page; nothing here picks one. A job may name an
``env`` switch that still sets its default on a box (the SEC reading service's ``RC_SEC_READS_PROVIDER``,
avo 16 Nov 2026); an unknown value there is ignored and the job stays on EVREN.

**A second pair, the backup** (avo, 28 Dec 2026 23:14-23:44: "Ikincil model secilebilsin"): a job may also name a backup
writer of another provider, none by default. :mod:`core.llm_backup` holds when it steps in. A paid backup may be chosen where
a paid main writer may not (``paid_ok``), because it is asked only while the main one is busy or fails; it needs the same
login and confirm.

The exceptions a job's code catches are re-exported here, so a job module names no provider: EVREN's errors
subclass DeepSeek's (``core.providers.evren``), so one ``except`` covers both writers.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from revenuechaser.core import llm_spend, llm_writers, settings_store

#: The shared exception surface of a writer call. EVREN's classes subclass these, so a job catches these names
#: and names no provider. ``Held`` is a ``BudgetSpent``: the run may ask no writer now. ``PeakHours`` is raised by the paid writer's off-peak gate only, and
#: ``BudgetSpent`` by its money gate (``core.llm_spend``, #166); both mean nothing was sent. They are resolved on
#: first use (PEP 562), so reading the registry — the Settings card does, on every page — never imports a chat
#: client and its HTTP stack.
_ERRORS = {"Error": "DeepSeekError", "AuthError": "DeepSeekAuthError",
           "TransientError": "DeepSeekTransientError", "PeakHours": "PeakHoursError",
           "BudgetSpent": "BudgetSpentError", "Held": "WriterHeldError"}


def __getattr__(name: str):
    if name in _ERRORS:
        from revenuechaser.core.providers import deepseek
        return getattr(deepseek, _ERRORS[name])
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

#: The settings board the pairs live on.
BOARD = "llm_writers"
#: What a job without a backup has as its backup writer and as its backup model.
NO_BACKUP = "none"


@dataclass(frozen=True)
class Job:
    """One job that calls a model."""

    id: str                 #: ``relatedness.profiles``; the settings keys are built from it
    label: str              #: what the Settings card calls it
    where: str              #: the module that makes the call, for the card's second line
    env: str = ""           #: an environment switch that still sets this job's default provider
    paid_ok: bool = True    #: False: a paid writer is never offered nor saved for this job (#1318)
    #: The writers this job's code can call; empty = every writer. The SEC reading service has pools for EVREN and
    #: DeepSeek only (``rcdata.build.sec_reads.questions.PROVIDERS``), so a ``claude`` pick there broke its import
    #: (#2266 LA1-F1, LA5-F1, LA5-M1-r): it is neither offered nor saved, and a stored one reads the default.
    writers: tuple[str, ...] = ()
    model: str = ""         #: the default model when it is not the writer's first: the one the job was tried on
    no_backup: str = ""     #: why this job takes no backup writer, in the Settings card's words; "" = it takes one
    backup_writers: tuple[str, ...] = ()    #: the writers its backup may be, when they are not those of ``writers``
    backup_cost: str = ""   #: what the DeepSeek API as this job's backup was calculated to cost, for the confirm

    def allows(self, slug: str) -> bool:
        return not self.writers or slug in self.writers

    def allows_backup(self, slug: str) -> bool:
        if self.no_backup or slug not in llm_writers.WRITERS:
            return False
        return slug in self.backup_writers if self.backup_writers else self.allows(slug)

    @property
    def key(self) -> str:
        """The settings key prefix: ``relatedness.profiles`` -> ``RELATEDNESS_PROFILES``."""
        return self.id.replace(".", "_").upper()

    @property
    def writer_key(self) -> str:
        return f"{self.key}_WRITER"

    @property
    def model_key(self) -> str:
        return f"{self.key}_MODEL"

    @property
    def backup_writer_key(self) -> str:
        return f"{self.key}_BACKUP_WRITER"

    @property
    def backup_model_key(self) -> str:
        return f"{self.key}_BACKUP_MODEL"


#: The SEC reading service's pools (``rcdata.build.sec_reads.questions.PROVIDERS``, not imported: reading the
#: registry must not load the builder). ``test_llm_jobs_sec_reads_writers_2266`` holds the two lists equal.
SEC_READS_WRITERS = ("evren", "deepseek")
#: Calculated on 28 Dec 2026 from the stored headlines of a month and DeepSeek's off-peak token price.
_NEWS_COST = "Estimate: under $10 a month for the two News jobs together, even if EVREN is busy every hour"

JOBS: dict[str, Job] = {
    j.id: j for j in (
        # The Relatedness board called this writer itself until #1520; the SEC reading service owns the profile
        # now (#894 step 3b), so the picker only sets what the board's CLI banner and its Fetch report. Taking the
        # card off the Settings screen is a Settings-board change of its own, so the job stays.
        Job("relatedness.profiles", "Relatedness · company profiles", "module_relatedness/settings.py",
            no_backup="written by the SEC job"),
        # Theme naming had no picker and a fixed paid import until #404 (``module_relatedness/naming.py``).
        Job("relatedness.naming", "Relatedness · theme naming", "module_relatedness/naming.py"),
        # The SEC reading service's three questions. One switch set all three before #404; it still sets their
        # default, so a box that exports it keeps running the way it did.
        Job("sec_reads.business.locate", "SEC reads · business.locate",
            "rcdata/build/sec_reads/company_profile.py", env="RC_SEC_READS_PROVIDER",
            writers=SEC_READS_WRITERS),
        Job("sec_reads.company.profile", "SEC reads · company.profile",
            "rcdata/build/sec_reads/company_profile.py", env="RC_SEC_READS_PROVIDER",
            writers=SEC_READS_WRITERS),
        Job("sec_reads.company.customers", "SEC reads · company.customers",
            "rcdata/build/sec_reads/customers.py", env="RC_SEC_READS_PROVIDER",
            writers=SEC_READS_WRITERS),
        Job("sec_reads.debt.note", "SEC reads · debt.note",
            "rcdata/build/sec_reads/debt_note.py", env="RC_SEC_READS_PROVIDER",
            writers=SEC_READS_WRITERS),
        # The call's six questions and their second looks (#2719): thinking off, the model their trial of 27 Dec 2026 holds for.
        Job("sec_reads.earnings.call", "SEC reads · earnings.call",
            "rcdata/build/sec_reads/earnings_call.py", env="RC_SEC_READS_PROVIDER",
            writers=SEC_READS_WRITERS, model="evren-deepseek-v4.1-flash-nothink",
            backup_cost="Estimate: about $28 to read every company's newest call once"),
        # What does not repeat in a quarter (#2719), DeepSeek only: on 30 calls nobody had read 3 of its 40 items were wrong, 5 of
        # EVREN's 45, over the line of 10 % (avo's pick, 27 Dec 2026: "DeepSeek okusun"). Paid, so it is asked only when a
        # request names it (``questions.Question.by_request``): no Fetch, timer or build pays for it.
        Job("sec_reads.earnings.special", "SEC reads · earnings.special",
            "rcdata/build/sec_reads/earnings_special.py", writers=("deepseek",),
            no_backup="EVREN was wrong too often"),
        Job("sec_reads.earnings.against", "SEC reads · earnings.against",
            "rcdata/build/sec_reads/earnings_against.py", env="RC_SEC_READS_PROVIDER",
            writers=SEC_READS_WRITERS),
        # The analysts' hard questions (#2889): three short questions with one writer, about 11 requests a call. Thinking
        # off, because its trial (25 Dec 2026) holds for that model alone, so no environment switch moves it either.
        Job("sec_reads.earnings.hard", "SEC reads · earnings.hard", "rcdata/build/sec_reads/earnings_hard.py",
            writers=SEC_READS_WRITERS, model="evren-deepseek-v4.1-flash-nothink",
            # the News card shows this model's answers only (``call_card.AUDITED_HARD``), and a stored answer is not asked again
            no_backup="shown for this model only"),
        # The News board's hourly reading of the headline flow (#1234, avo 21 Nov 2026). EVREN by default like
        # every job here; the pass itself refuses to run on a paid writer unless it is started with
        # ``allow_paid``, because an hourly pass is a standing cost and a paid run needs avo's own word.
        # So a paid writer is not offered for it on Settings, nor saved (#1318): the pass would skip every hour.
        Job("news.reading", "News · hourly headline reading", "module_news/reading.py", paid_ok=False,
            backup_cost=_NEWS_COST),
        # The News headline sentiment (avo 13 Dec 2026 12:03, "sadece bu is icin, o da settings de olsun"): the one
        # job a paid writer is offered for on an hourly pass. EVREN by default; avo's pick of the DeepSeek API on
        # Settings is his OK for it, and the paid client's off-peak gate and day cap still hold.
        Job("news.sentiment", "News · headline sentiment", "module_news/sentiment_llm.py",
            backup_cost=_NEWS_COST),
        # avo 17 Dec 2026 02:54 "A: EVREN ile çıkar" (#2346): EVREN (free LLM) reads the weekly credit report PDFs.
        # EVREN only; a paid writer is never offered as its main one. Its backup may be the DeepSeek API (avo 28 Dec 2026
        # 23:44, "Tum model cagrilari icin kuruyorsun degil mi ?").
        Job("credit_report.reading", "Credit Report · weekly report reading", "module_credit_report/reader.py",
            paid_ok=False, writers=("evren",), backup_writers=("deepseek",)),
    )
}


def get(job_id: str) -> Job:
    if job_id not in JOBS:
        raise ValueError(f"unknown LLM job {job_id!r}; one of {', '.join(JOBS)}")
    return JOBS[job_id]


def default_provider(job_id: str) -> str:
    """EVREN, or the job's own environment switch when it names a writer the registry knows; a job that EVREN may not
    write has its own first writer."""
    job = get(job_id)
    if job.env:
        chosen = os.environ.get(job.env, "").strip().lower()
        if chosen in llm_writers.WRITERS and job.allows(chosen):
            return chosen
    return llm_writers.DEFAULT if job.allows(llm_writers.DEFAULT) else job.writers[0]


def default_model(job_id: str, slug: str = "") -> str:
    """The model the job was tried on where the writer has it, else the writer's first."""
    model, models = get(job_id).model, llm_writers.get(slug or default_provider(job_id)).models
    return model if model in models else models[0]


def setting_fields() -> list[dict]:
    """The settings each job needs, its pair and (where it takes one) its backup pair, as plain data: ``key``, ``kind``, ``default``, ``choices``, ``label``.

    The Settings page (:mod:`core.board_settings`) turns these into its own ``Setting`` objects. This module
    names that one not at all, not even inside a call: it reaches every board module to collect that board's
    specs, and a job module on that path would make CI run the whole suite for any board change, because the
    root conftest imports the SEC reading service (``scripts/select_tests.py``).
    """
    out: list[dict] = []
    for job in JOBS.values():
        out.append({"key": job.writer_key, "kind": "text",
                    "default": (lambda j=job.id: default_provider(j)),
                    "choices": (lambda: tuple(llm_writers.WRITERS)),
                    "label": f"{job.label} — provider"})
        out.append({"key": job.model_key, "kind": "text",
                    "default": (lambda j=job.id: default_model(j)),
                    "choices": llm_writers.all_models,
                    "label": f"{job.label} — model"})
        if job.no_backup:
            continue
        out.append({"key": job.backup_writer_key, "kind": "text", "default": (lambda: NO_BACKUP),
                    "choices": (lambda: (NO_BACKUP, *llm_writers.WRITERS)),
                    "label": f"{job.label} — backup provider"})
        out.append({"key": job.backup_model_key, "kind": "text", "default": (lambda: NO_BACKUP),
                    "choices": (lambda: (NO_BACKUP, *llm_writers.all_models())),
                    "label": f"{job.label} — backup model"})
    return out


def rules(v: dict) -> list[str]:
    """Per job: the model belongs to the chosen provider, and a provider with no credential cannot be chosen.

    The rules run over the merged values of every job (the Settings page's own ``validate``), so the credential check is
    on a provider a job was **moved to**, not on the default it was left at: a box without the key would
    otherwise refuse a save that does not touch that job at all.
    """
    out = []
    for job in JOBS.values():
        slug, model = v.get(job.writer_key), v.get(job.model_key)
        writer = llm_writers.WRITERS.get(slug)
        if writer is None:
            continue
        if not job.allows(slug):
            out.append(f"{job.writer_key} {slug} cannot be chosen: {job.label} runs on {', '.join(job.writers)} only")
            continue
        if model not in writer.models:
            out.append(f"{job.model_key} must be one of {slug}'s models: {', '.join(writer.models)}; got {model}")
        absent = llm_writers.missing_text(slug)
        if absent and slug != default_provider(job.id):
            out.append(f"{job.writer_key} {slug} cannot be chosen: {absent}")
        if writer.paid and not job.paid_ok and slug != default_provider(job.id):
            out.append(f"{job.writer_key} {slug} cannot be chosen: {job.label} does not run on a paid writer")
    return out + [m for job in JOBS.values() for m in _backup_rules(job, v)]


def _stored_backup(job: Job) -> tuple[str, str, str]:
    """The backup pair as it is stored, fitting or not, and the provider the job runs on now."""
    values = settings_store.overrides(BOARD)
    return (values.get(job.backup_writer_key) or NO_BACKUP, values.get(job.backup_model_key) or NO_BACKUP, pair(job.id)[0])


def _backup_rules(job: Job, v: dict) -> list[str]:
    """The backup is a writer of another provider that the job can call, with one of its models and its credential here."""
    slug, model = v.get(job.backup_writer_key) or NO_BACKUP, v.get(job.backup_model_key) or NO_BACKUP
    if (slug, model, v.get(job.writer_key)) == _stored_backup(job):
        return []       # not touched by this save: one that no longer fits reads as none (:func:`backup`) and blocks no other job
    if slug == NO_BACKUP:
        return [] if model == NO_BACKUP else [f"{job.backup_model_key} {model} needs a {job.backup_writer_key}"]
    writer = llm_writers.WRITERS.get(slug)
    if writer is None:
        return []
    if not job.allows_backup(slug):
        return [f"{job.backup_writer_key} {slug} cannot be chosen for {job.label}"]
    out = []
    if slug == v.get(job.writer_key):
        out.append(f"{job.backup_writer_key} {slug} is the main provider of {job.label}: a backup needs another one")
    if model not in writer.models:
        out.append(f"{job.backup_model_key} must be one of {slug}'s models: {', '.join(writer.models)}; got {model}")
    absent = llm_writers.missing_text(slug)
    if absent:
        out.append(f"{job.backup_writer_key} {slug} cannot be chosen: {absent}")
    return out


def paid_moves(changes: dict) -> list[tuple[Job, str, str]]:
    """``(job, provider, model)`` of every job ``changes`` would put on a paid writer with a pair other than the one
    it runs with now (#1318, avo 12 Dec 2026 decision D2). The Settings save asks avo to confirm these first."""
    out = []
    for job in JOBS.values():
        if job.writer_key not in changes and job.model_key not in changes:
            continue
        now = pair(job.id)
        slug = str(changes.get(job.writer_key, now[0])).strip()     # as the save stores it
        model = str(changes.get(job.model_key, now[1])).strip()
        writer = llm_writers.WRITERS.get(slug)
        if writer is not None and writer.paid and (slug, model) != now:
            out.append((job, slug, model))
    return out


def paid_backups(changes: dict) -> list[tuple[Job, str, str]]:
    """``(job, provider, model)`` of every job ``changes`` would give a paid backup it does not have now; confirmed like a
    paid move. Read on the settings before and after the save, so a stored backup that did not count (its model is retired,
    or the main writer was on its provider) and counts again is confirmed too (#3377)."""
    before = settings_store.overrides(BOARD)
    after = {**before, **{k: str(v).strip() for k, v in changes.items()}}
    out = []
    for job in JOBS.values():
        then = _backup_in(job, after)
        if then is not None and llm_writers.get(then[0]).paid and then != _backup_in(job, before):
            out.append((job, *then))
    return out


def paid_backup_text(moves: list[tuple[Job, str, str]]) -> str:
    """The confirm a paid backup asks for: who may be asked and when, then what it was calculated to cost."""
    # the SEC reading service waits for a busy main model and moves only when it fails (``rcdata.build.sec_reads``)
    jobs = "; ".join(f"{job.label} may use {llm_writers.get(slug).label} ({model}) when its main model "
                     + ("fails" if job.id.startswith("sec_reads.") else "is busy or fails")
                     for job, slug, model in moves)
    said = [job.backup_cost if slug == "deepseek" else f"What {llm_writers.get(slug).label} would cost here was not calculated"
            for job, slug, _ in moves]
    costs = "".join(f"{c}. " for c in dict.fromkeys(said) if c)
    cap = llm_spend.day_cap_usd()
    stops = f"stops at the ${cap:g} day cap" if cap is not None else "has no day cap on this box (RC_LLM_USD_DAY_CAP)"
    return (f"{jobs}. {costs}Every paid writer together {stops}. The DeepSeek API runs off-peak only; Claude runs at any "
            "hour. While a paid backup may not run, the job waits for its main model.")


def paid_text(moves: list[tuple[Job, str, str]]) -> str:
    """The confirm a paid move asks for: every job and its writer, then that it stands until changed back."""
    jobs = "; ".join(f"{job.label} on {llm_writers.get(slug).label} ({model})" for job, slug, model in moves)
    return (f"{jobs}. From the next time it starts, every run is paid, until you change it back. The DeepSeek "
            "API runs off-peak only; Claude runs at any hour. Every paid writer stops at the day cap "
            "(RC_LLM_USD_DAY_CAP).")


def pair(job_id: str) -> tuple[str, str]:
    """``(provider, model)`` the job runs with.

    A stored pair that does not fit — an unknown provider, or a model saved for another provider — reads the
    job's own default rather than an invalid pair (#360 review S2). The saved values come from
    :mod:`core.settings_store`, the same place the Settings page reads them from.
    """
    return _pair_in(get(job_id), settings_store.overrides(BOARD))


def _pair_in(job: Job, values: dict) -> tuple[str, str]:
    slug = values.get(job.writer_key)
    if slug not in llm_writers.WRITERS or not job.allows(slug):
        slug = default_provider(job.id)
    models = llm_writers.get(slug).models
    model = values.get(job.model_key)
    if model not in models:
        model = default_model(job.id, slug)
    return slug, model


def backup(job_id: str) -> tuple[str, str] | None:
    """``(provider, model)`` of the job's backup writer, or None: none chosen, or a stored pair that does not fit (another
    provider's model, or the provider the main writer is on now)."""
    return _backup_in(get(job_id), settings_store.overrides(BOARD))


def _backup_in(job: Job, values: dict) -> tuple[str, str] | None:
    slug, model = values.get(job.backup_writer_key), values.get(job.backup_model_key)
    if not job.allows_backup(slug) or slug == _pair_in(job, values)[0] or model not in llm_writers.get(slug).models:
        return None
    return slug, model


def client(job_id: str):
    """The chat module the job calls: ``complete(system, user, ...)`` and ``MODEL``."""
    return llm_writers.client(pair(job_id)[0])


def options() -> list[dict]:
    """One row per job for the Settings card: the job, its chosen pair, and every writer it could run on.

    ``paid`` marks a fee; ``available``/``missing`` grey a writer whose credential is absent, by variable NAME
    only, never a value.
    """
    writers = llm_writers.options()
    out = []
    for job in JOBS.values():
        slug, model = pair(job.id)
        second = backup(job.id)
        out.append({
            "job": job.id, "label": job.label, "where": job.where,
            "provider": slug, "model": model,
            "paid": llm_writers.get(slug).paid,
            # ``selectable``: what the Settings card may offer this job (a credential here, and no paid writer
            # where the job refuses one); the save checks the same through ``rules``
            "writers": [{**w, "selectable": w["available"] and (job.paid_ok or not w["paid"])
                         and job.allows(w["provider"])} for w in writers],
            "writer_key": job.writer_key, "model_key": job.model_key,
            "backup_provider": second[0] if second else NO_BACKUP, "backup_model": second[1] if second else NO_BACKUP,
            "backup_paid": bool(second) and llm_writers.get(second[0]).paid,
            "backup_writers": [w["provider"] for w in writers if w["available"] and job.allows_backup(w["provider"])],
            "no_backup": job.no_backup,
            "backup_writer_key": job.backup_writer_key, "backup_model_key": job.backup_model_key,
        })
    return out
