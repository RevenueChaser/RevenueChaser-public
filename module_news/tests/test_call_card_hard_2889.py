"""#2889: the call card shows the analysts' hard questions of the same call, never the old ``earnings.against`` rows."""
from __future__ import annotations

import pytest

from revenuechaser.module_news import call_card

ACC = "ACME:2026Q3+0000000001-26-000001"
CALL = {"guide": [], "guide_direction": {"value": "", "source": "", "quote": ""}, "checked": {"kept": 0}}
OLD = {"against": [{"kind": "pushback", "point": "Asks about margins", "source": "T2", "quote": "How about margins?"}]}
SENTENCE = "Orders slowed in the quarter, why?"
ASKED = {"asked": [{"label": "hard", "words": "Orders slowed", "sentence": SENTENCE},
                   {"label": "plain", "words": ""},
                   {"label": "objection", "words": "that seems light", "sentence": ""}]}


@pytest.fixture
def store(monkeypatch):
    from revenuechaser.rcdata import read
    s = {"earnings.call": {"accession": ACC, "prompt_version": "earnings.call-4", "answer": CALL},
         "earnings.against": {"accession": ACC, "prompt_version": "earnings.against-3", "answer": OLD},
         "earnings.hard": {"status": "ok", "accession": "ACME:2026Q3", "document": "T9,T12,T30", "prompt_version": "earnings.hard-1",
                           "model": "evren-deepseek-v4.1-flash-nothink",
                           "answer": ASKED}}
    monkeypatch.setattr(read, "fundamental_companies", lambda ts: [{"ticker": "ACME", "cik": "1"}])
    monkeypatch.setattr(read, "earnings_transcript_calls", lambda: [])
    monkeypatch.setattr(read, "sec_reads", lambda ciks, q: [{"cik": "1", **s[q]}] if q in s else [])
    return s


def _sections():
    return {s["title"]: s["rows"] for s in call_card.blocks(call_card.card("ACME"))["sections"]}


def test_a_hard_question_shows_the_analysts_sentence_and_its_weak_point_behind_the_chip(store):
    got = _sections()
    assert "Against the quarter" not in got
    assert [[(p["t"], p["c"]) for p in r["parts"]] for r in got["Hard questions"]] == [
        [(SENTENCE, "said")], [("that seems light", "said")]]           # no sentence kept: the words themselves
    assert [r["cites"] for r in got["Hard questions"]] == [
        [{"src": "T9", "quote": "Orders slowed", "kind": "call"}],
        [{"src": "T30", "quote": "that seems light", "kind": "call"}]]
    assert all(r["tags"] == [] for r in got["Hard questions"])


@pytest.mark.parametrize("change", [{"accession": "ACME:2026Q2"}, {"prompt_version": "earnings.hard-0"},
                                    {"model": "evren-deepseek-v4.1-flash"}, {"status": "partial"}, None])
def test_another_call_an_untried_prompt_or_model_or_no_complete_read_shows_no_section(store, change):
    assert "Hard questions" in _sections()
    if change is None:
        del store["earnings.hard"]
    else:
        store["earnings.hard"].update(change)
    assert _sections() == {}
