"""The News headline sentiment (plan v5, avo 12 Dec 2026): a TF-IDF classifier, no model call.

The invariants:

- the plain numpy scorer that ships gives scikit-learn's own ``predict_proba`` to 1e-9, with bigrams and
  ``sublinear_tf`` both on and off (the plan's step-0 check, here on made-up text);
- a model folder that is missing, incomplete, from another scikit-learn version or with other classes is refused,
  and the job then **fails** (Grok R2-4), never stores a quiet nothing;
- the job scores only non-X headlines without a score or with a score from another model, newest first, at most
  ``MAX_ROWS`` a run (Grok R2-2);
- the hourly row, the board_fetch route and the dashboard route are wired as the plan says (Grok R2-3, R3-3).

All text is invented. No network, no file outside the test's own folders.
"""
from __future__ import annotations

import json

import pytest

sklearn_text = pytest.importorskip("sklearn.feature_extraction.text")
sklearn_linear = pytest.importorskip("sklearn.linear_model")

from revenuechaser.core import automations, datasets, rawstore  # noqa: E402
from revenuechaser.module_news import sentiment, store_reads, x_lane  # noqa: E402

TRAIN = [
    ("profit rose sharply and the company raised its outlook", "positive"),
    ("record revenue beats estimates as demand grows", "positive"),
    ("shares jump after strong quarterly results and upgrade", "positive"),
    ("the firm wins a large contract and expands margins", "positive"),
    ("net loss widens as sales fall short of forecasts", "negative"),
    ("company cuts guidance and announces layoffs", "negative"),
    ("shares plunge after weak results and a downgrade", "negative"),
    ("regulator fines the bank over compliance failures", "negative"),
    ("the board meets on tuesday to discuss the agenda", "neutral"),
    ("the company will publish its report next week", "neutral"),
    ("the annual meeting is held in the city hall", "neutral"),
    ("the firm names a new chief financial officer", "neutral"),
]
PROBES = ["profit rose and outlook raised raised", "sales fall short, layoffs announced",
          "the meeting is on tuesday", "unseen words only here", "", "Profit ROSE sharply!! Outlook raised"]


def _fit(tmp_path, *, ngram=(1, 2), sublinear=True):
    vec = sklearn_text.TfidfVectorizer(lowercase=True, ngram_range=ngram, min_df=1, sublinear_tf=sublinear)
    texts, labels = zip(*TRAIN)
    x = vec.fit_transform(texts)
    clf = sklearn_linear.LogisticRegression(C=4.0, max_iter=2000, class_weight="balanced").fit(x, labels)
    folder = sentiment.export(vec, clf, tmp_path / "model", record={"dataset_revision": "made-up"})
    return vec, clf, folder


# ── the scorer equals scikit-learn ───────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("ngram,sublinear", [((1, 2), True), ((1, 2), False), ((1, 1), True)])
def test_the_numpy_scorer_gives_sklearns_probabilities_to_1e_9(tmp_path, ngram, sublinear):
    vec, clf, folder = _fit(tmp_path, ngram=ngram, sublinear=sublinear)
    model = sentiment.load(folder)
    want = clf.predict_proba(vec.transform(PROBES))
    for text, row in zip(PROBES, want):
        got = model.proba(text)
        for cls, p in zip(clf.classes_, row):
            assert abs(got[str(cls)] - float(p)) < 1e-9, (text, cls, got[str(cls)], p)
        assert model.score(text)["label"] == str(clf.classes_[row.argmax()]) or text == ""
    dense = vec.transform(PROBES).toarray()
    for text, row in zip(PROBES, dense):
        assert abs(model.vector(text) - row).max() < 1e-12, text


def test_the_score_is_one_of_three_labels_with_probabilities_that_sum_to_one(tmp_path):
    _, _, folder = _fit(tmp_path)
    s = sentiment.load(folder).score("record revenue beats estimates")
    assert s["label"] in sentiment.LABELS == ("negative", "neutral", "positive")
    assert abs(s["p_pos"] + s["p_neu"] + s["p_neg"] - 1.0) < 1e-12
    assert s["label"] == "positive"


# ── a model that cannot be used is refused ───────────────────────────────────────────────────────────────────────
def test_no_folder_no_files_and_an_unset_variable_are_refused(tmp_path, monkeypatch):
    monkeypatch.delenv(sentiment.MODEL_ENV, raising=False)
    with pytest.raises(sentiment.ModelUnusable, match="not set"):
        sentiment.load()
    with pytest.raises(sentiment.ModelUnusable, match="does not hold"):
        sentiment.load(tmp_path)


def test_a_model_from_another_sklearn_version_is_refused(tmp_path):
    _, _, folder = _fit(tmp_path)
    meta = json.loads((folder / sentiment.JSON).read_text(encoding="utf-8"))
    meta["sklearn_version"] = "0.1.0"
    (folder / sentiment.JSON).write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(sentiment.ModelUnusable, match="scikit-learn"):
        sentiment.load(folder)


def test_a_model_with_other_classes_is_refused(tmp_path):
    _, _, folder = _fit(tmp_path)
    meta = json.loads((folder / sentiment.JSON).read_text(encoding="utf-8"))
    meta["classes"] = ["bad", "good", "meh"]
    (folder / sentiment.JSON).write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(sentiment.ModelUnusable):
        sentiment.load(folder)


def _export_refused(tmp_path, kwargs):
    vec = sklearn_text.TfidfVectorizer(**kwargs)
    texts, labels = zip(*TRAIN)
    clf = sklearn_linear.LogisticRegression(max_iter=2000).fit(vec.fit_transform(texts), labels)
    folder = tmp_path / "m"
    with pytest.raises(ValueError):
        sentiment.export(vec, clf, folder)
    assert not (folder / sentiment.NPZ).exists()


def test_export_refuses_settings_the_scorer_cannot_reproduce(tmp_path):
    for i, kwargs in enumerate([{"stop_words": "english"}, {"strip_accents": "ascii"}, {"lowercase": False},
                                {"norm": "l1"}, {"tokenizer": str.split, "token_pattern": None}]):
        _export_refused(tmp_path / str(i), kwargs)


@pytest.mark.parametrize("kwargs", [{"binary": True}, {"use_idf": False}])
def test_export_refuses_binary_counts_and_no_idf(tmp_path, kwargs):
    """The scorer always applies idf to raw counts (review finding 5)."""
    _export_refused(tmp_path, kwargs)


def test_export_writes_both_files_or_neither(tmp_path):
    """A record JSON cannot hold leaves no half-written folder behind (review finding 2)."""
    vec, clf, folder = _fit(tmp_path)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    with pytest.raises(TypeError):
        sentiment.export(vec, clf, folder, record={"bad": object()})
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
    import numpy as np
    sentiment.export(vec, clf, folder, record={"c": np.float32(4.0), "n": np.int64(9)})
    assert json.loads((folder / sentiment.JSON).read_text(encoding="utf-8"))["record"] == {"c": 4.0, "n": 9}


def _broken(folder, change) -> None:
    meta = json.loads((folder / sentiment.JSON).read_text(encoding="utf-8"))
    change(meta)
    (folder / sentiment.JSON).write_text(json.dumps(meta), encoding="utf-8")


@pytest.mark.parametrize("change", [
    lambda m: m["vocabulary"].update({next(iter(m["vocabulary"])): -1}),
    lambda m: m["vocabulary"].update({max(m["vocabulary"], key=m["vocabulary"].get): 0}),
    lambda m: m.pop("sublinear_tf"),
    lambda m: m.update({"ngram_range": [2, 1]}),
])
def test_load_refuses_a_broken_model_file(tmp_path, change):
    """Review finding 1: a negative or repeated index, a missing sublinear_tf or a bad ngram range."""
    _, _, folder = _fit(tmp_path)
    _broken(folder, change)
    with pytest.raises(sentiment.ModelUnusable):
        sentiment.load(folder)


def test_load_refuses_a_weight_that_is_not_finite(tmp_path):
    import numpy as np
    _, _, folder = _fit(tmp_path)
    with np.load(folder / sentiment.NPZ) as a:
        arrays = {k: a[k].copy() for k in a.files}
    arrays["coef"][0, 0] = np.nan
    with open(folder / sentiment.NPZ, "wb") as fh:
        np.savez(fh, **arrays)
    with pytest.raises(sentiment.ModelUnusable, match="finite"):
        sentiment.load(folder)


# ── the job ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _headlines(rows) -> None:
    rawstore.write_rows(store_reads.HEADLINES, [
        {"headline_id": hid, "provider": provider, "published_at": at, "headline": text, "source": "Dow Jones",
         "tickers": "[]", "url": None, "fetched_at": at, "run_id": "r", "run_at": at}
        for hid, provider, text, at in rows])


def _stored() -> dict[str, dict]:
    return {r["headline_id"]: r for r in rawstore.query(f"SELECT * FROM {store_reads.SENTIMENT}", db="news")}


ROWS = [("a", "ibkr", "record revenue beats estimates as demand grows", 1_000.0),
        ("b", "ibkr", "company cuts guidance and announces layoffs", 2_000.0),
        ("x1", x_lane.PROVIDER, "profit rose sharply and outlook raised", 3_000.0)]


def test_a_run_scores_the_waiting_non_x_headlines_and_stores_them(tmp_path):
    _, _, folder = _fit(tmp_path)
    model = sentiment.load(folder)
    _headlines(ROWS)
    out = sentiment.run(run_id="job-1", now=5_000.0, model=model)
    assert out == {"scored": 2, "model_version": model.version, "waiting_left": False}
    got = _stored()
    assert set(got) == {"a", "b"}                         # the X post is not scored
    assert got["a"]["label"] == "positive" and got["b"]["label"] == "negative"
    assert got["a"]["model_version"] == model.version and got["a"]["run_id"] == "job-1"
    assert got["a"]["scored_at"] == 5_000.0
    assert sentiment.run(run_id="job-2", model=model)["scored"] == 0     # nothing waits any more
    got = store_reads.sentiment_of(["a", "x1", "missing", ""])
    assert set(got) == {"a"} and got["a"]["label"] == "positive"
    assert store_reads.sentiment_of([]) == {}


def test_a_new_model_scores_every_headline_again_in_place(tmp_path):
    _, _, first = _fit(tmp_path / "one")
    _headlines(ROWS)
    sentiment.run(model=sentiment.load(first))
    _, _, second = _fit(tmp_path / "two", sublinear=False)
    newer = sentiment.load(second)
    assert newer.version != sentiment.load(first).version
    assert sentiment.run(model=newer)["scored"] == 2
    assert {r["model_version"] for r in _stored().values()} == {newer.version}


def test_a_run_scores_at_most_max_rows_newest_first(tmp_path, monkeypatch):
    _, _, folder = _fit(tmp_path)
    _headlines(ROWS)
    monkeypatch.setattr(sentiment, "MAX_ROWS", 1)
    out = sentiment.run(model=sentiment.load(folder))
    assert out["scored"] == 1 and out["waiting_left"] is True
    assert set(_stored()) == {"b"}                        # the newer of the two non-X rows


def test_the_job_fails_when_there_is_no_model(monkeypatch):
    """Grok R2-4: a missing model is a failed job (red on the Jobs board), not a green run that scored nothing."""
    from revenuechaser.app import runners
    monkeypatch.delenv(sentiment.MODEL_ENV, raising=False)
    _headlines(ROWS)
    with pytest.raises(sentiment.ModelUnusable):
        runners.run_news_sentiment()
    assert _stored() == {}


# ── the wiring ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_registry_row_runs_hourly_at_fifty_through_the_dashboard():
    e = automations.entry("RC-News-Sentiment-Hourly")
    assert e.hourly and e.time == "00:50" and e.days == () and e.after is None
    assert e.args == ("-m", "revenuechaser.scripts.board_fetch", "news-sentiment")
    assert e.tables_written == ("news_sentiment",) and e.unit == "life-rc-fetch-news-sentiment"
    assert e.settings.limit_minutes == 15
    minutes = [int(x.time[-2:]) for x in automations.REGISTRY if x.hourly and x.name != e.name]
    assert 50 not in minutes


def test_board_fetch_queues_the_job_waits_for_no_session_and_gives_up_inside_the_limit():
    from revenuechaser.scripts import board_fetch
    assert board_fetch.ROUTES["news-sentiment"] == "news_sentiment"
    assert "news-sentiment" not in board_fetch.NEEDS_SESSION
    limit = automations.entry("RC-News-Sentiment-Hourly").settings.limit_minutes
    assert board_fetch._BOARD_WAIT_S["news-sentiment"] <= (limit - 5) * 60


def test_the_dataset_row_names_the_hourly_writer():
    (spec,) = [s for s in datasets.REGISTRY if s.key == "news_sentiment"]
    assert spec.tables == ("news_sentiment",) and spec.db == "news"
    assert spec.source is datasets.Source.derived and spec.writer == "RC-News-Sentiment-Hourly"
    assert spec.freshness == ("news_sentiment", "scored_at")


def test_the_route_queues_the_pass_once(monkeypatch):
    from revenuechaser.app import dashboard
    from revenuechaser.core.tests.panel_client import panel_test_client
    dashboard.app.config["TESTING"] = True
    client = panel_test_client(dashboard.app)
    captured = []
    monkeypatch.setattr(dashboard.jobs, "submit", lambda module, params: captured.append((module, params)) or "j1")
    monkeypatch.setattr(dashboard.jobs, "active_id", lambda modules: None)
    assert client.post("/run/news_sentiment").status_code == 202
    assert captured == [("news_sentiment", {})]
    monkeypatch.setattr(dashboard.jobs, "active_id", lambda modules: "busy")
    assert client.post("/run/news_sentiment").status_code == 409 and len(captured) == 1
