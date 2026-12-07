"""#1916: the hourly News reading stored "0 of 7 fields" on the Dell (7 Dec 2026, 13:20 and 14:20) and the job note
could not say why.

``reading.parse`` skipped every top-level key that is not a field of the form, silently, so a reply that wrapped
the form in a key of its own and a reply that left every field out both read as "0 of 7 fields stored" with
nothing dropped. When no field of the form comes back, the pass now says what did: the reply's own keys, or that
the model left every field out. Nothing is stored either way: the invariant of #1234 is unchanged.
"""
from __future__ import annotations

import json

from revenuechaser.module_news import reading
from revenuechaser.module_news.tests.test_reading_1234 import NOW, _store_headlines, _stored_fields, _writer


def test_a_reply_that_names_none_of_the_form_s_fields_says_which_keys_it_had(monkeypatch):
    _store_headlines()
    _writer(monkeypatch, json.dumps({"answer": {"mood": "calm"}, "notes": "nothing"}))
    out = reading.run(now=NOW)
    assert out["stored"] == 0
    assert any("answer" in u and "notes" in u for u in out["unsourced"]), out["unsourced"]
    assert _stored_fields() == []


def test_an_empty_reply_object_says_the_model_left_every_field_out(monkeypatch):
    _store_headlines()
    _writer(monkeypatch, json.dumps({}))
    out = reading.run(now=NOW)
    assert out["stored"] == 0
    assert out["unsourced"] == ["the model left every field out"]
