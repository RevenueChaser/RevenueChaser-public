"""The main writer of an LLM job and its backup, for one run (avo, 28 Dec 2026 23:14: "eger evren deepseek mesgul ise, news
okumalari deepseek API kullanabilir").

Both pairs are chosen on Settings (:func:`core.llm_jobs.pair`, :func:`core.llm_jobs.backup`); a job without a backup runs as it
did. :class:`Writer` asks the main one and moves to the backup when that is busy or fails: a 429 or 503 after the client's own
waits, a 5xx, a timeout, a 402 (no credits), peak hours, the day cap. It does not move on a refused key, which somebody has to
see, nor on a reply the job cannot use. A run that moved stays on the backup; the next run starts with the main one again.

A paid backup keeps its own gates. While they refuse (:func:`closed`) there is no backup, and the job waits for its main writer.
A run started because EVREN is busy (``evren_busy``) asks nobody when its backup turns out to refuse, or to have no key: it
stops with that reason, and its work waits for the next run.

The rule is here, per job, and not a fallback of the LiteLLM gate: EVREN takes one request at a time, so there every second
caller would move to the paid API, past the off-peak gate, the day cap and the ledger, which live in this application.
"""
from __future__ import annotations

import contextlib
import threading

from revenuechaser.core import llm_jobs, llm_spend, llm_writers

#: How often a full EVREN is waited out (5 to 120 s each, ``evren.CAPACITY_ATTEMPTS`` without a backup) before a ready backup is
#: asked.
CAPACITY_ATTEMPTS = 1


def closed(provider: str, model: str) -> str | None:
    """Why this writer may not be asked now, its peak hours or the day cap, or None."""
    if provider == "deepseek":
        from revenuechaser.core import offpeak
        from revenuechaser.core.providers import deepseek
        if deepseek.peak_blocked():
            return f"the DeepSeek API is off-peak only, next {offpeak.next_off_peak():%Y-%m-%d %H:%M} UTC"
    return llm_spend.refusal(model) if llm_writers.get(provider).paid else None


def may_ask_evren(job_id: str) -> bool:
    """Whether EVREN is the job's writer or its backup, so that a run of it needs EVREN's turn."""
    return "evren" in (llm_jobs.pair(job_id)[0], (llm_jobs.backup(job_id) or ("",))[0])


def instead_of_evren(job_id: str) -> bool:
    """Whether the job runs on EVREN and has a backup that may be asked now. The key is not looked at: the timer's process, which
    asks this, need not have it."""
    second = llm_jobs.backup(job_id)
    return second is not None and llm_jobs.pair(job_id)[0] == "evren" and not closed(*second)


class Writer:
    """The writers of ``job_id`` for one run. Threads may share it."""

    def __init__(self, job_id: str, *, evren_busy: bool = False):
        self.main = llm_jobs.pair(job_id)
        self.backup = llm_jobs.backup(job_id)
        self.moved = ""                 #: why the run is on its backup, "" while it is not
        self.last_model = ""            #: the model of the newest answer
        self._client = llm_jobs.client(job_id)
        self._lock = threading.Lock()
        from revenuechaser.core.providers import evren
        self._evren = threading.BoundedSemaphore(evren.MAX_WORKERS)    # a run of eight threads may move to EVREN
        self._evren_taken = evren_busy  # another run has EVREN's turn, so this one may not move to it either
        self.held = ""                  #: why this run asks nobody, "" while it may ask
        if evren_busy and self.main[0] == "evren" and not self._move("EVREN is busy with another run"):
            why = ("no backup is chosen" if self.backup is None
                   else f"the key of its backup {self.backup[0]} is missing" if llm_writers.missing(self.backup[0])
                   else closed(*self.backup) or "its backup may not be asked")
            self.held = f"EVREN is busy with another run and {why}"

    @property
    def pair(self) -> tuple[str, str]:
        """``(provider, model)`` the next call goes to."""
        return self.backup if self.moved else self.main

    def _move(self, why: str) -> bool:
        with self._lock:
            if self.backup is not None and self.backup[0] == "evren" and self._evren_taken:
                return False
            if not self.moved and self.backup is not None and not llm_writers.missing(self.backup[0]) \
                    and not closed(*self.backup):
                self.moved = why
            return bool(self.moved)

    def ask(self, system: str, user: str, **kw) -> tuple[str, tuple[str, str]]:
        """One answer and the ``(provider, model)`` that wrote it. ``kw`` is the chat clients' own, without ``model``."""
        kw.pop("model", None)
        if self.held:                   # the caller has no turn for EVREN: a call now would run beside the reader that has it
            raise llm_jobs.Held(self.held)
        if not self.moved:
            patience = {"capacity_attempts": CAPACITY_ATTEMPTS} \
                if self.main[0] == "evren" and self.backup is not None and not closed(*self.backup) else {}
            try:
                return self._answer(self._client, self.main, system, user, {**kw, **patience})
            except (llm_jobs.TransientError, llm_jobs.PeakHours, llm_jobs.BudgetSpent) as exc:
                if not self._move(str(exc)[:200]):
                    raise
        return self._answer(llm_writers.client(self.backup[0]), self.backup, system, user, kw)

    def _answer(self, client, pair: tuple[str, str], system: str, user: str, kw: dict) -> tuple[str, tuple[str, str]]:
        with self._evren if pair[0] == "evren" else contextlib.nullcontext():
            text = client.complete(system, user, model=pair[1], **kw)
        self.last_model = pair[1]
        return text, pair

    def complete(self, system: str, user: str, **kw) -> str:
        """:meth:`ask` with the chat clients' own signature, for a job that takes a ``complete``."""
        return self.ask(system, user, **kw)[0]


__all__ = ["Writer", "closed", "instead_of_evren", "CAPACITY_ATTEMPTS"]
