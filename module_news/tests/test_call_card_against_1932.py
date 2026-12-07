"""#1932: the call card shows the separate ``earnings.against`` read only for an audited prompt and the same call."""
from __future__ import annotations

import pytest

from revenuechaser.module_news import call_card

ACC = "ACME:2026Q3+0000000001-26-000001"
CALL = {"guide": [], "guide_direction": {"value": "", "source": "", "quote": ""}, "checked": {"kept": 0}}
AGAINST = {"against": [{"kind": "miss", "point": "North America down", "source": "T1",
                        "quote": "North America revenue fell 12%", "value": 12, "unit": "%"}]}


@pytest.fixture
def store(monkeypatch):
    from revenuechaser.rcdata import read
    s = {"against": {"cik": "1", "accession": ACC, "prompt_version": "earnings.against-1", "answer": AGAINST}}
    monkeypatch.setattr(read, "fundamental_companies", lambda ts: [{"ticker": "ACME", "cik": "1"}])
    monkeypatch.setattr(read, "earnings_transcript_calls", lambda: [])
    monkeypatch.setattr(read, "sec_reads", lambda ciks, q: (
        [{"cik": "1", "accession": ACC, "prompt_version": "earnings.call-2", "answer": CALL}] if q == "earnings.call"
        else [s["against"]] if q == "earnings.against" else []))
    return s


def _titles(c):
    return [s["title"] for s in call_card.blocks(c)["sections"]]


def test_only_the_audited_prompt_and_kinds_are_shown():
    # -3 audit (7 Dec 2026, seed 1915, 237 items): pushback 0 of 34 wrong; miss 17 %, risk 38 %.
    assert call_card.AUDITED_AGAINST == frozenset({"earnings.against-3"})
    assert call_card.AUDITED_AGAINST_KINDS == frozenset({"pushback"})


def test_an_audited_read_shows_only_its_audited_kinds(store, monkeypatch):
    monkeypatch.setattr(call_card, "AUDITED_AGAINST", frozenset({"earnings.against-1"}))
    push = {"kind": "pushback", "point": "Margins stretched", "source": "T2", "quote": "Margins look stretched."}
    store["against"] = {**store["against"], "answer": {"against": [AGAINST["against"][0], push]}}
    sec = [s for s in call_card.blocks(call_card.card("ACME"))["sections"] if s["title"] == "Against the quarter"][0]
    assert [r["parts"][0]["t"] for r in sec["rows"]] == ["Margins stretched"]


def test_an_unaudited_against_read_is_not_shown(store):
    c = call_card.card("ACME")
    assert c["against"] is None and "Against the quarter" not in _titles(c)


def test_an_audited_against_read_of_the_same_call_is_shown_with_its_quote(store, monkeypatch):
    monkeypatch.setattr(call_card, "AUDITED_AGAINST", frozenset({"earnings.against-1"}))
    monkeypatch.setattr(call_card, "AUDITED_AGAINST_KINDS", frozenset({"miss"}))
    b = call_card.blocks(call_card.card("ACME"))
    sec = [s for s in b["sections"] if s["title"] == "Against the quarter"][0]
    row = sec["rows"][0]
    assert [p["t"] for p in row["parts"]] == ["North America down", "12 %"]
    assert row["tags"] == [{"t": "miss", "c": "bad"}]
    assert row["cites"] == [{"src": "T1", "quote": "North America revenue fell 12%", "kind": "call"}]


def test_an_against_read_of_another_call_is_not_shown(store, monkeypatch):
    monkeypatch.setattr(call_card, "AUDITED_AGAINST", frozenset({"earnings.against-1"}))
    store["against"] = {**store["against"], "accession": "ACME:2026Q2+0000000001-26-000000"}
    assert "Against the quarter" not in _titles(call_card.card("ACME"))


def test_an_against_range_shows_both_ends(store, monkeypatch):
    monkeypatch.setattr(call_card, "AUDITED_AGAINST", frozenset({"earnings.against-1"}))
    monkeypatch.setattr(call_card, "AUDITED_AGAINST_KINDS", frozenset({"guide_cut"}))
    item = {"kind": "guide_cut", "point": "Softer guide", "source": "T1", "quote": "$20 to $24 million",
            "value": 20, "value_high": 24, "unit": "$M"}
    store["against"] = {**store["against"], "answer": {"against": [item]}}
    sec = [s for s in call_card.blocks(call_card.card("ACME"))["sections"] if s["title"] == "Against the quarter"][0]
    assert [p["t"] for p in sec["rows"][0]["parts"]] == ["Softer guide", "20–24 $M"]
