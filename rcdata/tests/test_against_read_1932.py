"""#1932: ``earnings.against``, a separate read that lists only the evidence against the quarter, each item quoted
from its source and checked like ``earnings.call``; never a vote."""
from __future__ import annotations

import json

from revenuechaser.rcdata import against_read as ar, call_read as cr
from revenuechaser.rcdata.build.sec_reads import earnings_against, earnings_call, questions

TURNS = [
    {"quarter": "2026Q2", "speaker": "Operator", "title": "Operator", "content": "Welcome to the call."},
    {"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO",
     "content": "North America revenue fell 12% and we now expect a softer second half."},
    {"quarter": "2026Q2", "speaker": "Bob Analyst", "title": "Analyst",
     "content": "Margins look stretched. When do tariffs hit?"},
    {"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO", "content": "It is too early to say."},
]
MSG = cr.build_user("ACME", "2026Q2", TURNS, None)


def _read(items):
    return ar.check(ar.parse(json.dumps({"against": items})), MSG)


def test_an_item_quoted_from_its_turn_is_kept_with_its_kind():
    out = _read([{"kind": "guide_cut", "point": "Softer second half", "source": "T1",
                  "quote": "we now expect a softer second half"}])
    assert [i["kind"] for i in out["against"]] == ["guide_cut"] and out["checked"]["kept"] == 1


def test_a_quote_not_in_its_source_or_an_unknown_source_is_dropped():
    out = _read([{"kind": "risk", "point": "x", "source": "T1", "quote": "revenue collapsed"},
                 {"kind": "risk", "point": "y", "source": "T9", "quote": "Welcome"}])
    assert out["against"] == [] and {d["why"] for d in out["dropped"]} == {"quote not in its source",
                                                                           "unknown source"}


def test_a_number_the_quote_does_not_write_is_dropped():
    out = _read([{"kind": "miss", "point": "down 15%", "source": "T1", "quote": "North America revenue fell 12%",
                  "value": 15}])
    assert out["against"] == [] and out["dropped"][0]["why"] == "a number is not in the quote"


def test_an_operator_turn_is_not_evidence_and_an_analyst_challenge_is():
    out = _read([{"kind": "other", "point": "w", "source": "T0", "quote": "Welcome to the call."},
                 {"kind": "pushback", "point": "margins", "source": "T2", "quote": "Margins look stretched.",
                  "challenge": "Margins look stretched"}])
    assert [i["kind"] for i in out["against"]] == ["pushback"]
    assert out["dropped"][0]["why"] == "source is operator"


def test_an_unknown_kind_is_dropped_by_the_parse_and_a_bad_reply_is_unusable():
    assert ar.parse("not json") is None
    out = ar.parse(json.dumps({"against": [{"kind": "bullish", "point": "p", "source": "T1", "quote": "q"}]}))
    assert out["against"] == [] and out["dropped"][0]["why"] == "unknown kind"


def test_the_prompt_asks_for_the_case_against_only_and_never_a_score():
    s = ar.SYSTEM.lower()
    assert "against" in s and "never" in s and "score" in s
    assert ar.PROMPT_VERSION.startswith("earnings.against-")


def test_the_question_reads_the_same_calls_as_earnings_call_and_is_registered_after_it():
    q = earnings_against.EARNINGS_AGAINST
    assert q.id == "earnings.against" and q.check is ar.check and q.parse is ar.parse
    assert q.scope is earnings_call.scope and q.inputs is earnings_call.inputs
    ids = list(questions.QUESTIONS)
    assert ids.index("earnings.against") == ids.index("earnings.call") + 1


def test_a_deepseek_writer_caps_its_calls_like_earnings_call(monkeypatch):
    """The provider is fixed at import (evren in a test store), so the module is re-read with a deepseek writer."""
    import importlib
    monkeypatch.setattr(questions, "writer_for", lambda qid: ("deepseek", "deepseek-v4-flash"))
    try:
        q = importlib.reload(earnings_against).EARNINGS_AGAINST
    finally:
        monkeypatch.undo()
        importlib.reload(earnings_against)
    assert q.provider == "deepseek" and q.max_calls == earnings_call.MAX_CALLS


def test_its_writer_is_its_own_settings_job():
    from revenuechaser.core import llm_jobs
    assert "sec_reads.earnings.against" in llm_jobs.JOBS
