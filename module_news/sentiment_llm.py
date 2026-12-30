"""The News headline sentiment read by an LLM (avo 13 Dec 2026): positive, neutral or negative per non-X headline.

avo, 13 Dec 2026 12:02-12:03 Amsterdam: the board's sentiment runs on an LLM, the DeepSeek API is the writer for this
job alone, and the choice lives on Settings ("sadece bu is icin, o da settings de olsun"). It replaces the TF-IDF pass
of plan v5 as the hourly job (that scorer was removed, Muse review, avo 13 Dec 2026).

Why an LLM: the step-0 measurement on 300 hand-labelled headlines (claude-coordinator
``repos/revenuechaser/board_news/backtesting/2026-12-12_0504_NS00_news-sentiment-step0.md`` and its follow-ups): macro-F1
0.60 for the TF-IDF model, 0.85-0.88 for EVREN and the DeepSeek API with this prompt; the price check over 7,670
headlines put the LLM labels in line with the same day's move.

The writer is the job ``news.sentiment`` of :mod:`core.llm_jobs`: EVREN by default (no fee), the DeepSeek API or Claude when
avo picks one on Settings (that pick is his OK for the job, ``vault-memory/rules/llm-models.md``). The paid writer's
own gates hold: DeepSeek off-peak only, both the New York day cap ``RC_LLM_USD_DAY_CAP``; a gate that refuses ends the run with a
note and the headlines wait for the next hour. Every paid answer is recorded in the day's spend by the client
(:mod:`core.llm_spend`). A backup writer (Settings) reads the rows while the main one is busy or fails (:mod:`core.llm_backup`).

Each stored row's ``model_version`` is ``llm-<PROMPT_VERSION>/<model>``. A row from any model under this prompt
counts as scored, so moving the job between writers does not read the backlog again; a new prompt does.
``p_pos``/``p_neu``/``p_neg`` stay empty: a one-word answer has no probabilities.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from revenuechaser.core import llm_backup, llm_jobs, llm_spend, llm_writers, rawstore
from revenuechaser.module_news import store_reads

JOB = "news.sentiment"
#: Bumped when the prompt changes: every headline is then read again.
PROMPT_VERSION = "p1"
VERSION_PREFIX = f"llm-{PROMPT_VERSION}/"
LABELS = ("positive", "neutral", "negative")
#: The headlines one run reads, newest first. The run sits on the dashboard's short lane, so while it runs the
#: 5-minute headline pass waits behind it: it must end inside the timer's 10-minute wait. EVREN's account takes one
#: request at a time (HTTP 429 "en fazla 1 eşzamanlı istek", 13 Dec 2026); the 13:50 run labelled about 3 rows a
#: minute with two workers, so 200 held the short lane for about an hour (headlines queued 13:52 behind it). With one
#: worker the 17:50 run took 12 min 49 s for 25 rows (about 31 s a row, 0 HTTP 429), past the wait: 15 is about 8 min.
MAX_ROWS = 15
#: A paid writer answers in parallel (WORKERS below) and is not held to EVREN's one-at-a-time cap: 200 a run.
PAID_MAX_ROWS = 200
#: Parallel calls per writer, under the rule's ceilings (EVREN 4, the DeepSeek API 8; vault-memory/rules/llm-models.md
#: "Concurrency"). EVREN takes 1: the account behind the gate answers one request at a time, and the second worker of
#: the 13 Dec 13:50 run only drew HTTP 429 (6 in 14 minutes) and counted toward MAX_ERRORS.
#: Claude takes 3: the RC gate key allows 8 parallel requests for every caller (NS01, 13 Dec 2026: 8 at once drew 60
#: HTTP 429 "max_parallel_requests"; 3 ran 300 headlines in 80 s with none).
WORKERS = {"evren": 1, "deepseek": 8, "claude": 3}
#: Failed calls (timeouts, 429, 5xx) after which a run stops asking: a gate that is down fails every row alike.
MAX_ERRORS = 5
#: Room for the thinking tokens before the one-word answer (measured ~150 a row on the DeepSeek API).
MAX_TOKENS = 2048

#: The step-0 prompt (sha256 088f5a14 as one user message), split into the system part and the headline.
SYSTEM = ("Classify the financial sentiment of this news headline for the named company (or for the market, if no "
          "company is named).\n"
          "positive = the event is likely to raise the named company's (or the market's) value.\n"
          "negative = the event is likely to lower it.\n"
          "neutral = no clear direction, a schedule, or a fact without impact.\n\n"
          "Answer with one word: positive, neutral or negative.")


def user(headline: str) -> str:
    return f"Headline: {headline}"


def parse(reply: str) -> str | None:
    """The label in ``reply``, or ``None`` when it is not exactly one of :data:`LABELS`."""
    word = (reply or "").strip().lower().strip(".").strip()
    return word if word in LABELS else None


def max_rows_for(provider: str) -> int:
    """The headlines one run of ``provider`` reads: EVREN's short-lane cap, or a paid writer's."""
    return MAX_ROWS if provider == "evren" else PAID_MAX_ROWS


def run(*, run_id: str = "", now: float | None = None, max_rows: int | None = None, evren_busy: bool = False) -> dict:
    """Read the waiting headlines and store their labels.

    Returns ``{"scored", "asked", "unusable", "provider", "model", "moved", "stopped", "waiting_left", "spent_usd"}``.
    ``evren_busy``: the caller found the main writer busy, so a ready backup starts the run. ``moved`` is why the backup answered
    ("" when it did not); ``provider`` and ``model`` are then the backup's, and each row names the model that wrote it.
    ``stopped`` is the writer's refusal (peak hours, the day cap, a key or gate error) that ended the run; it raises
    nothing a timer must handle, like the hourly reading (:mod:`module_news.reading`).
    """
    at = time.time() if now is None else float(now)
    writer = llm_backup.Writer(JOB, evren_busy=evren_busy)

    def limit() -> int:
        return max_rows_for(writer.pair[0]) if max_rows is None else int(max_rows)

    out = {"scored": 0, "asked": 0, "unusable": 0, "stopped": None, "waiting_left": False, "spent_usd": None}
    rawstore.ensure_table(store_reads.SENTIMENT)
    cut = limit()
    most = max(cut, PAID_MAX_ROWS if max_rows is None and writer.backup is not None else 0)
    rows = store_reads.headlines_to_score(VERSION_PREFIX, most)
    stop: list[str] = []
    errors: list[str] = []
    slow: list[str] = []                     # the rows EVREN answered: a run that moves to it keeps to its short cap

    guard, flying = threading.Lock(), [0]    # the calls that are out count too: eight threads may move to EVREN at once

    def one(row: dict) -> dict | None:
        with guard:
            if stop or (writer.pair[0] == "evren" and len(slow) + flying[0] >= limit()):
                return None
            flying[0] += 1
        got = None
        try:
            got = label(row)
            return got
        finally:
            with guard:                      # in one step, or a thread that looks between the two counts this row twice
                flying[0] -= 1
                if got is not None and got.get("provider") == "evren":
                    slow.append(row["headline_id"])

    def label(row: dict) -> dict | None:
        try:
            reply, (provider, model) = writer.ask(SYSTEM, user(row["headline"]), thinking=True, max_tokens=MAX_TOKENS,
                                                   json_mode=False, use_cache=False, prompt_version=PROMPT_VERSION)
        except (llm_jobs.PeakHours, llm_jobs.BudgetSpent, llm_jobs.AuthError) as exc:
            stop.append(str(exc))            # every later call would be refused the same way
            return None
        except llm_jobs.Error as exc:
            errors.append(str(exc))
            if len(errors) >= MAX_ERRORS:
                stop.append(f"{len(errors)} calls failed, the last: {exc}")
            return {"headline_id": row["headline_id"], "label": None}
        return {"headline_id": row["headline_id"], "label": parse(reply), "provider": provider, "model": model}

    answers = []
    if rows:
        first = one(rows[0])                 # a refusing gate stops the run before any parallel call
        answers.append(first)
        cut = limit()                        # of the writer that answered it
        rows = rows[:cut]
        if not stop and len(rows) > 1:
            with ThreadPoolExecutor(WORKERS.get(writer.pair[0], 1)) as pool:
                answers.extend(pool.map(one, rows[1:]))
    done = [a for a in answers if a is not None]
    out["asked"] = len(done)
    good = [{"headline_id": a["headline_id"], "label": a["label"], "p_pos": None, "p_neu": None, "p_neg": None,
             "model_version": f"{VERSION_PREFIX}{a['model']}", "scored_at": at, "run_id": run_id} for a in done if a["label"]]
    out["unusable"] = len(done) - len(good)
    if good:
        rawstore.write_rows(store_reads.SENTIMENT, good)
    out["scored"] = len(good)
    out["provider"], out["model"] = writer.pair
    out["moved"] = writer.moved
    out["stopped"] = stop[0] if stop else None
    out["waiting_left"] = len(rows) >= cut or len(done) < len(rows) or bool(stop) or bool(out["unusable"])
    if llm_writers.get(out["provider"]).paid:
        out["spent_usd"] = llm_spend.spent_today_usd(out["provider"])
    return out
