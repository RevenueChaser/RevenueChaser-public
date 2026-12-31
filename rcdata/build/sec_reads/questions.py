"""The question registry: a question is declared once, here, and the tool runs it for whoever asked.

"Kim neresinin okunmasini istiyorsa o araca soyler" (avo, 15 Nov 2026 11:14). The service owns its questions and
names them by content (plan 2026-11-15_1722 §4.1): one :class:`Question` is added with :func:`register`, and a
board only reads the answers through ``rcdata.read.sec_reads``. ``rcdata.build`` registers ``business.locate``, ``company.profile`` and ``debt.note``, in run order.
"""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Callable, Iterable

#: The providers the asker has a pool for (``asker.POOLS``). The Grok and Claude subscription writers are being
#: removed (RevenueChaser PR 876), so the tool does not build on them.
PROVIDERS = ("evren", "deepseek")
#: Each provider's model when a question names none. DeepSeek is always its Flash model, never Pro (avo, 15 Nov
#: 2026 12:01).
DEFAULT_MODEL = {"evren": "evren-deepseek-v4.1-flash", "deepseek": "deepseek-v4-flash"}  # config.yaml names
#: The environment switch's writer: EVREN, the owner's own gate with no fee (avo, 19 Nov 2026: "Fundamentals
#: icinde evren deepseek olmali"), or DeepSeek Flash for a process started with ``RC_SEC_READS_PROVIDER=deepseek``
#: (avo, 16 Nov 2026). Since #404 it is only the **default**: each question's writer is its own choice on the
#: Settings page (``core.llm_jobs``, jobs ``sec_reads.*``), read once per process so one run asks every question
#: through one writer. A stored ``ok`` answer is current whoever wrote it (``reads._text_key``), so changing the
#: pair asks nothing again.
PROVIDER = os.environ.get("RC_SEC_READS_PROVIDER", "").strip().lower() or "evren"


def job_id(question_id: str) -> str:
    """The LLM-job id of a question: ``company.profile`` -> ``sec_reads.company.profile`` (#404)."""
    return f"sec_reads.{question_id}"


def writer_for(question_id: str) -> tuple[str, str]:
    """``(provider, model)`` chosen for this question, from the one LLM-job registry (#404)."""
    from ....core import llm_jobs
    return llm_jobs.pair(job_id(question_id))


CHUNK_CHARS = 60_000
MAX_TOKENS = 8_000


@dataclass(frozen=True)
class Input:
    """The text one company's question is asked about, and the filing it came from."""

    accession: str
    document: str
    filing_date: date | None
    text: str
    #: The cutter version of the text (``filing_section.rules_version``), so a re-cut shows on the answer.
    rules_version: str = ""
    #: What decides staleness when it is not ``text`` itself: the text without its context lines, so a reclassified
    #: sector or a re-extracted customer list does not pay for the answer again (the Relatedness rule,
    #: ``rcdata.sec_profile_input``).
    hash_text: str | None = None
    #: What was read (``section:business``, ``whole:120000``, ``note:DebtDisclosureTextBlock``) and the filing's form,
    #: so a fallback is visible on the answer.
    kind: str = ""
    form: str = ""
    #: The user messages, ready to send, when the question's own cut of ``text`` is not what goes out: a prompt
    #: whose every part carries the company, its context and a part label, split on headings (the Relatedness
    #: profile). Empty: ``text`` is sent in ``Question.chunk_chars`` slices.
    messages: tuple[str, ...] = ()
    #: The staleness hash, when the question computed it itself and kept no text (``Question.fill``): a run then
    #: holds one company's text at a time instead of every company's (a whole document runs to 1.4M characters).
    hash: str = ""
    #: The period the filing reports on (``filing_section.report_date``), kept on the answer.
    report_date: date | None = None


def _one(parts: list[tuple[dict, int]]) -> dict:
    """The default merge: the one answer, or the chunks' answers in order (their lengths are not kept)."""
    answers = [answer for answer, _chars in parts]
    return answers[0] if len(answers) == 1 else {"chunks": answers}


@dataclass(frozen=True)
class Question:
    """One question. ``scope`` names the companies, ``inputs`` their text, ``parse`` turns a reply into an answer.

    ``parse`` returns None for an unusable reply (counted as an attempt, never stored over a good answer). A text
    longer than ``chunk_chars`` is asked in chunks; ``merge`` joins the chunks' answers, each given with the length
    of the message it answered (the profile weights a segment's share by it, ``sec_profile.merge_chunks``).

    ``max_calls`` is the most calls one run sends for this question; the companies past it wait for the next run.
    A DeepSeek question must name one: a paid call is capped in its own code (``CLAUDE.md``, Keys).

    ``check(answer, message)`` is for a question whose answer is checked against the message it answered (the
    quotes of ``earnings.call``, #1915): it returns the answer with what the text does not support taken out.

    ``fill(cik, input)`` is for a question whose ``inputs`` returns inputs with a ``hash`` and no text: it returns
    that company's input with its text and messages, and is called just before the company is asked.

    ``finish(cik, input, answer)`` is for such a question whose answer also keeps something of the filing that the model
    is not shown (the tagged customers of ``company.customers``, #2928): it returns the answer to store. It is called with
    the filled input and must not raise, because the reply is paid for by then.

    ``order(ciks)`` puts the companies in the order they are asked, for a question whose backlog takes days (#2719);
    None asks them by CIK. It returns the same companies: one it leaves out is asked last (``reads._plan``).

    ``stamp_reading`` writes when, by which run and by which model the answer was read into the answer itself, as
    ``read``; a recheck keeps it, unlike ``fetched_at`` and ``run_id`` (``reads.row_of``).

    ``by_request``: asked only in a run whose ``reread`` names this question. A question only a paid writer may answer has
    it, because a Fetch, a timer and a build never call the paid API (avo, 20 Nov 2026); the word for every question is not enough.
    """

    id: str
    owner: str
    system: str
    prompt_version: str
    scope: Callable[[], Iterable[str]]
    #: ``inputs(ciks)`` gives each company's text. A question that knows why a company has none returns
    #: ``(inputs, {cik: why})`` instead, and the reason is stored on that company's ``no_text`` row
    #: (#1419); the mapping alone keeps the old behaviour. Read through :meth:`read_inputs`, never directly.
    inputs: Callable[[list[str]], dict[str, Input] | tuple[dict[str, Input], dict[str, str]]]
    parse: Callable[[str], dict | None]
    provider: str = PROVIDER
    model: str = ""
    merge: Callable[[list[tuple[dict, int]]], dict] = field(default=_one)
    chunk_chars: int = CHUNK_CHARS
    max_tokens: int = MAX_TOKENS
    max_calls: int | None = None
    fill: Callable[[str, Input], Input] | None = None
    finish: Callable[[str, Input, dict], dict] | None = None
    check: Callable[[dict, str], dict | None] | None = None
    #: The check reads nothing outside the hashed message (or ``same_context`` vouches for the rest), so a stored raw can
    #: be parsed and checked again offline.
    recheck_ok: bool = False
    #: ``same_context(stored answer, message)``: for a question whose check also reads lines its hash leaves out
    #: (:attr:`Input.hash_text`), whether those this answer was checked against stand in ``message`` unchanged. A
    #: recheck leaves the row alone when they do not.
    same_context: Callable[[dict, str], bool] | None = None
    order: Callable[[list[str]], list[str]] | None = None
    stamp_reading: bool = False
    by_request: bool = False
    #: The most calls one run may send to this question's backup writer (:func:`backup_of`); None: it takes none.
    backup_calls: int | None = None

    @property
    def writer_model(self) -> str:
        return self.model or DEFAULT_MODEL[self.provider]

    def chunks(self, text: str) -> list[str]:
        """The user messages the text is sent as: the exact bytes, so the input hash is theirs."""
        n = max(1, self.chunk_chars)
        return [text[i:i + n] for i in range(0, len(text), n)] or [""]

    def read_inputs(self, ciks: list[str]) -> tuple[dict[str, Input], dict[str, str]]:
        """``(each company's input, why a named company has none)``.

        The reasons are the question's own words (``sec_debt_note.why_skipped``), computed while the inputs were
        read, so nothing is read twice to find them. A question that returns the mapping alone names no reason and
        gives an empty one (#1419).
        """
        out = self.inputs(ciks)
        if isinstance(out, tuple):
            inputs, whys = out
            return inputs, {c: w for c, w in whys.items() if w}
        return out, {}

    def messages(self, inp: Input) -> list[str]:
        """The user messages sent for ``inp``: its own ready ones, else the chunks of its text."""
        return list(inp.messages) or self.chunks(inp.text)

    def input_hash(self, inp: Input) -> str:
        """The staleness hash: the system prompt and every chunk of ``inp.hash_text`` (of what is sent, when it
        names none), or the input's own ``hash``. The same hash, no new call."""
        if inp.hash:
            return inp.hash
        h = hashlib.sha256(self.system.encode("utf-8"))
        for chunk in self.messages(inp) if inp.hash_text is None else self.chunks(inp.hash_text):
            h.update(b"\x00" + chunk.encode("utf-8"))
        return h.hexdigest()[:32]


QUESTIONS: dict[str, Question] = {}


def backup_of(q: Question) -> tuple[Question | None, str | None]:
    """``(q on its backup writer, None)`` when one is chosen on Settings and may be asked now, else ``(None, why)``; the why is
    None when there is no backup. The same prompt and the same check; each answer is stored under the model that wrote it."""
    from ....core import llm_backup, llm_jobs
    if not q.backup_calls or job_id(q.id) not in llm_jobs.JOBS:
        return None, None
    pair = llm_jobs.backup(job_id(q.id))
    if pair is None or pair[0] not in PROVIDERS or pair[0] == q.provider:
        return None, None
    why = llm_backup.closed(*pair)
    if why:
        return None, why
    return replace(q, provider=pair[0], model=pair[1],
                   max_calls=q.backup_calls if pair[0] == "deepseek" else None), None


def register(q: Question) -> Question:
    """Add ``q`` to the registry; refused in words for an unknown provider, a Pro model or a second ``id``."""
    if q.provider not in PROVIDERS:
        raise ValueError(f"{q.id}: provider {q.provider!r} has no pool; one of {', '.join(PROVIDERS)}")
    if q.provider == "deepseek" and re.search(r"(^|[^a-z])pro($|[^a-z])", q.writer_model.lower()):
        raise ValueError(f"{q.id}: DeepSeek is always Flash, never Pro (avo, 15 Nov 2026)")
    if q.provider == "deepseek" and not q.max_calls:
        raise ValueError(f"{q.id}: a DeepSeek question needs max_calls, the most calls one run may send")
    if q.id in QUESTIONS and QUESTIONS[q.id] is not q:
        raise ValueError(f"question {q.id!r} is already registered by {QUESTIONS[q.id].owner}")
    QUESTIONS[q.id] = q
    return q
