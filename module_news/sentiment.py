"""The sentiment of every News headline: positive, neutral or negative, with three probabilities (avo, 12 Dec 2026).

avo asked whether the NOSIBLE financial-sentiment dataset (Hugging Face ``NOSIBLE/financial-sentiment``, ODC-By, 100,000
LLM-labelled news snippets) could sort the headlines **without a model call** ("bu dataseti kullanip llm cagrisi
yapmadan ayiklama yapabiliyoruz ?"). It can: a TF-IDF and logistic-regression classifier trained once on that
dataset scores a headline in microseconds, on the dashboard's own CPU, with no fee, no network and no new
dependency (scikit-learn is already in ``requirements.txt``). The plan, reviewed by Fable and in three Grok rounds:
claude-coordinator ``repos/revenuechaser/board_news/plans/2026-12-12_0325_news-sentiment-plan-v5.md``.

The model file
--------------
Trained once, by hand, on the server (plan step 0); never in a job, never in this repository (its vocabulary comes
from third-party text). :func:`export` writes a fitted scikit-learn pair as two plain files in one folder:

- ``model.npz``: ``idf`` (one float per term), ``coef`` (classes x terms) and ``intercept`` (one per class);
- ``model.json``: the vocabulary, the class order, the analyser settings, the scikit-learn version it was trained
  under and the training record (dataset revision, ``C``, holdout scores).

No pickle: a pickle runs code when it is loaded. :func:`load` reads the two files back and refuses a folder that is
missing, incomplete, or trained under another scikit-learn ``major.minor`` than the one installed. The scorer here
is plain numpy, and the step-0 check compares it with scikit-learn's own ``predict_proba`` to 1e-9 on the holdout
rows (a test does the same on made-up text), so the shipped code is the code that was checked.

The job
-------
:func:`run` scores the non-X headlines that have no score or a score from another model (``model_version``), newest
first, at most :data:`MAX_ROWS` a run, and upserts them into ``news_sentiment``. A missing or unusable model is a
**failed** job (:class:`ModelUnusable`), so the Jobs board turns red rather than staying green on a note. It is queued
hourly at :50 by ``RC-News-Sentiment-Hourly`` through the dashboard (``POST /run/news_sentiment``, the one writer).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

import numpy as np

from revenuechaser.core import rawstore
from revenuechaser.module_news import store_reads

#: The variable that names the model folder (two files, :data:`NPZ` and :data:`JSON`). Read by the dashboard,
#: which runs the job; no default, because the folder is a server path.
MODEL_ENV = "RC_SENTIMENT_MODEL"
NPZ, JSON = "model.npz", "model.json"
#: The three labels, the only values ``news_sentiment.label`` may hold; a model with other classes is refused.
LABELS = ("negative", "neutral", "positive")
#: The most headlines one run scores, so a first run or a model change ends inside the timer's wait (Grok R2-2).
MAX_ROWS = 5000
#: The analyser settings this scorer reproduces. A model trained with any other value is refused at load.
_SUPPORTED = {"lowercase": True, "token_pattern": r"(?u)\b\w\w+\b", "norm": "l2", "analyzer": "word"}
FORMAT = 1


class ModelUnusable(RuntimeError):
    """The model folder is missing, incomplete or from another scikit-learn version: the job fails, loudly."""


def _sklearn_version() -> str:
    try:
        return metadata.version("scikit-learn")
    except metadata.PackageNotFoundError:
        return ""


def _major_minor(version: str) -> str:
    return ".".join(str(version).split(".")[:2])


# ── export: a fitted scikit-learn pair to two plain files ────────────────────────────────────────────────────────
def export(vectorizer, classifier, folder: str | os.PathLike, *, record: dict | None = None) -> Path:
    """Write a fitted ``TfidfVectorizer`` and ``LogisticRegression`` to ``folder`` as :data:`NPZ` and :data:`JSON`.

    Refuses settings :func:`load` could not reproduce, and a classifier whose classes are not :data:`LABELS`.
    ``record`` is the training record (dataset revision, ``C``, holdout scores); it is stored, never read back.
    """
    params = vectorizer.get_params()
    for key, want in _SUPPORTED.items():
        if params.get(key) != want:
            raise ValueError(f"vectorizer {key}={params.get(key)!r}; this scorer reproduces only {want!r}")
    if params.get("strip_accents") is not None or params.get("stop_words") is not None \
            or params.get("preprocessor") is not None or params.get("tokenizer") is not None:
        raise ValueError("strip_accents, stop_words, a preprocessor or a tokenizer cannot be reproduced here")
    if params.get("binary") or not params.get("use_idf", True):
        raise ValueError("binary=True or use_idf=False cannot be reproduced here")
    classes = [str(c) for c in classifier.classes_]
    if sorted(classes) != sorted(LABELS):
        raise ValueError(f"classes {classes}; a sentiment model has exactly {list(LABELS)}")
    coef = np.asarray(classifier.coef_, dtype=np.float64)
    if coef.shape[0] != len(classes):
        raise ValueError(f"coef has {coef.shape[0]} rows for {len(classes)} classes: a one-vs-rest binary layout "
                         "is not supported")
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    vocab = {str(term): int(i) for term, i in vectorizer.vocabulary_.items()}
    meta = {"format": FORMAT, "classes": classes, "vocabulary": vocab,
            "ngram_range": [int(n) for n in params["ngram_range"]], "sublinear_tf": bool(params["sublinear_tf"]),
            **{k: params[k] for k in _SUPPORTED}, "sklearn_version": _sklearn_version(), "record": record or {}}
    # Both files are written beside their final names first and moved in last, so a failure on either (a record
    # value JSON cannot hold, a full disk) leaves the folder as it was, never one new file beside one old one.
    text = json.dumps(meta, ensure_ascii=False, sort_keys=True, default=_plain)
    tmp_json, tmp_npz = out / (JSON + ".tmp"), out / (NPZ + ".tmp")
    try:
        tmp_json.write_text(text, encoding="utf-8")
        with open(tmp_npz, "wb") as fh:
            np.savez(fh, idf=np.asarray(vectorizer.idf_, dtype=np.float64), coef=coef,
                     intercept=np.asarray(classifier.intercept_, dtype=np.float64))
        os.replace(tmp_npz, out / NPZ)
        os.replace(tmp_json, out / JSON)
    finally:
        for tmp in (tmp_json, tmp_npz):
            tmp.unlink(missing_ok=True)
    return out


def _plain(value):
    """A numpy scalar or array in the training record, as JSON can hold it."""
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    raise TypeError(f"{type(value).__name__} cannot be stored in the model record")


# ── load and score ───────────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Model:
    vocabulary: dict[str, int]
    idf: np.ndarray
    coef: np.ndarray
    intercept: np.ndarray
    classes: tuple[str, ...]
    ngram_range: tuple[int, int]
    sublinear_tf: bool
    version: str

    def _terms(self, text: str) -> list[str]:
        tokens = re.findall(_SUPPORTED["token_pattern"], str(text or "").lower())
        lo, hi = self.ngram_range
        terms: list[str] = []
        for n in range(lo, hi + 1):
            terms += [" ".join(tokens[i:i + n]) for i in range(len(tokens) - n + 1)]
        return terms

    def _sparse(self, text: str) -> tuple[np.ndarray, np.ndarray]:
        """The text's TF-IDF row as ``(term indices, weights)``, as ``TfidfVectorizer.transform`` makes it.

        Sparse on purpose: a headline holds a dozen of the vocabulary's terms, so a dense row of every term would
        cost the full vocabulary per headline (5,000 headlines a run)."""
        counts: dict[int, float] = {}
        for term in self._terms(text):
            j = self.vocabulary.get(term)
            if j is not None:
                counts[j] = counts.get(j, 0.0) + 1.0
        idx = np.fromiter(counts, dtype=np.int64, count=len(counts))
        tf = np.fromiter(counts.values(), dtype=np.float64, count=len(counts))
        if self.sublinear_tf:
            tf = np.log(tf) + 1.0
        w = tf * self.idf[idx]
        norm = math.sqrt(float(w @ w))
        return idx, (w / norm if norm > 0 else w)

    def vector(self, text: str) -> np.ndarray:
        """The same row, dense (one float per vocabulary term); for checks, not for scoring."""
        row = np.zeros(len(self.idf), dtype=np.float64)
        idx, w = self._sparse(text)
        row[idx] = w
        return row

    def proba(self, text: str) -> dict[str, float]:
        """``{class: probability}``, the softmax of the decision values, as multinomial ``predict_proba`` gives."""
        idx, w = self._sparse(text)
        z = self.coef[:, idx] @ w + self.intercept
        z = np.exp(z - z.max())
        p = z / z.sum()
        return {c: float(v) for c, v in zip(self.classes, p)}

    def score(self, text: str) -> dict:
        p = self.proba(text)
        label = max(LABELS, key=lambda c: (p[c], c))
        return {"label": label, "p_pos": p["positive"], "p_neu": p["neutral"], "p_neg": p["negative"]}


def load(folder: str | os.PathLike | None = None) -> Model:
    """The model in ``folder`` (default: :data:`MODEL_ENV`), or :class:`ModelUnusable` saying why not."""
    where = folder if folder is not None else os.getenv(MODEL_ENV, "").strip()
    if not where:
        raise ModelUnusable(f"{MODEL_ENV} is not set: no sentiment model on this server")
    path = Path(where)
    if not (path / NPZ).is_file() or not (path / JSON).is_file():
        raise ModelUnusable(f"{path} does not hold {NPZ} and {JSON}")
    try:
        meta = json.loads((path / JSON).read_text(encoding="utf-8"))
        with np.load(path / NPZ, allow_pickle=False) as arrays:
            idf, coef, intercept = (np.asarray(arrays[k], dtype=np.float64) for k in ("idf", "coef", "intercept"))
    except (OSError, ValueError, KeyError) as exc:
        raise ModelUnusable(f"{path}: the model files cannot be read ({exc})") from exc
    if meta.get("format") != FORMAT:
        raise ModelUnusable(f"{path}: model format {meta.get('format')!r}, this code reads {FORMAT}")
    for key, want in _SUPPORTED.items():
        if meta.get(key) != want:
            raise ModelUnusable(f"{path}: {key}={meta.get(key)!r}, this scorer reproduces only {want!r}")
    trained, here = _major_minor(meta.get("sklearn_version") or ""), _major_minor(_sklearn_version())
    if not trained or trained != here:
        raise ModelUnusable(f"{path}: trained under scikit-learn {trained or '?'}, this server has {here or 'none'}")
    classes = tuple(str(c) for c in meta.get("classes") or ())
    try:
        vocab = {str(k): int(v) for k, v in (meta.get("vocabulary") or {}).items()}
        lo, hi = (int(n) for n in meta["ngram_range"])
    except (TypeError, ValueError, KeyError) as exc:
        raise ModelUnusable(f"{path}: the vocabulary or ngram_range cannot be read ({exc})") from exc
    if sorted(classes) != sorted(LABELS) or coef.shape != (len(classes), len(idf)) \
            or intercept.shape != (len(classes),) or len(vocab) != len(idf):
        raise ModelUnusable(f"{path}: the model's shapes or classes do not agree")
    # Every column named exactly once: a negative or repeated index would read another term's weight in silence.
    if sorted(vocab.values()) != list(range(len(idf))):
        raise ModelUnusable(f"{path}: the vocabulary's indices are not 0..{len(idf) - 1}, each once")
    if not (1 <= lo <= hi) or not isinstance(meta.get("sublinear_tf"), bool):
        raise ModelUnusable(f"{path}: ngram_range ({lo}, {hi}) or sublinear_tf {meta.get('sublinear_tf')!r} is not valid")
    if not (np.isfinite(idf).all() and np.isfinite(coef).all() and np.isfinite(intercept).all()):
        raise ModelUnusable(f"{path}: the model holds a weight that is not a finite number")
    digest = hashlib.sha256((path / NPZ).read_bytes() + (path / JSON).read_bytes()).hexdigest()[:12]
    return Model(vocabulary=vocab, idf=idf, coef=coef, intercept=intercept, classes=classes,
                 ngram_range=(lo, hi), sublinear_tf=meta["sublinear_tf"], version=digest)


# ── the job ──────────────────────────────────────────────────────────────────────────────────────────────────────
def run(*, run_id: str = "", now: float | None = None, model: Model | None = None) -> dict:
    """Score the waiting headlines and store them; ``{"scored", "model_version", "waiting_left"}``.

    Raises :class:`ModelUnusable` when there is no usable model: a failed job, never a quiet note (Grok R2-4).
    """
    m = model if model is not None else load()
    at = time.time() if now is None else float(now)
    # The join below reads news_sentiment; on a store that has never had a score the table does not exist yet, and a
    # read of a missing table answers no rows (rawstore.query), which would score nothing for ever.
    rawstore.ensure_table(store_reads.SENTIMENT)
    rows = store_reads.headlines_to_score(m.version, MAX_ROWS)
    out = [{"headline_id": r["headline_id"], **m.score(r["headline"]), "model_version": m.version,
            "scored_at": at, "run_id": run_id} for r in rows]
    if out:
        rawstore.write_rows(store_reads.SENTIMENT, out)
    left = len(store_reads.headlines_to_score(m.version, 1)) if len(rows) >= MAX_ROWS else 0
    return {"scored": len(out), "model_version": m.version, "waiting_left": bool(left)}
