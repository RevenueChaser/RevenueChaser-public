"""The offline recheck of stored SEC reads answers (#2327, #2328)."""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import date

import pytest

from revenuechaser.rcdata import against_read, call_read, ops, sec_debt_note
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.sec_reads import earnings_call, questions, reads
from . import fund_fixture as fx


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setattr(questions, "QUESTIONS", {})
    monkeypatch.setattr(reads, "QUESTIONS", questions.QUESTIONS)


def store(q: questions.Question, cik: str, inp: questions.Input, answer: dict, raws: list[str]) -> None:
    row = {c: None for c, _ in reads.SCHEMA}
    row.update({"question": q.id, "prompt_version": q.prompt_version, "cik": cik, "accession": inp.accession,
                "document": inp.document, "filing_date": inp.filing_date.isoformat() if inp.filing_date else None,
                "input_hash": q.input_hash(inp), "provider": q.provider, "model": q.writer_model, "status": "ok",
                "attempts": 1, "answer": json.dumps(answer, sort_keys=True), "raw": json.dumps(raws),
                "missing_chunks": "", "rules_version": inp.rules_version, "fetched_at": 1.0, "run_id": "run-1",
                "form": inp.form, "input_kind": inp.kind, "calls": 1, "tokens_in": 0, "tokens_out": 0})
    base.upsert_partition([row], reads.SCHEMA, reads.KEY, reads.partition_path(q.id))


def test_a_stored_against_answer_is_rechecked_offline_and_rewritten_only_with_apply():
    fx.parquet_root()
    msg = "=== CALL ===\n[T0] (management) CEO: Revenue was low.\n"
    q = questions.register(questions.Question(
        id="earnings.against", owner="test", system="s", prompt_version="v1", scope=lambda: ["789019"],
        inputs=lambda wanted: {"789019": questions.Input("acc", "d.htm", date(2026, 2, 1), msg, messages=(msg,))},
        parse=against_read.parse, check=against_read.check, recheck_ok=True))
    inp = q.inputs(["789019"])["789019"]
    reply = json.dumps({"against": [{"kind": "miss", "point": "Revenue was low", "source": "T0",
                                     "quote": "Revenue was low.", "value": None, "value_high": None, "unit": ""}]})
    store(q, "789019", inp, against_read.parse(reply), [reply])
    path = reads.partition_path(q.id)
    before = path.read_bytes()

    dry = reads.recheck("earnings.against")
    assert dry["changed"] == 1 and dry["applied"] is False
    assert dry["why_before"] == {} and dry["why_after"]["miss with no comparison in the quote"] == 1
    assert path.read_bytes() == before

    old_row = next(iter(reads.held(q.id).items()))
    done = reads.recheck("earnings.against", apply=True)
    assert done["changed"] == 1 and done["applied"] is True
    got = reads.held(q.id)
    assert len(got) == 1
    key, row = next(iter(got.items()))
    assert (key, row["status"], row["attempts"]) == (old_row[0], "ok", 1)
    assert any(d["why"] == "miss with no comparison in the quote" for d in json.loads(row["answer"])["dropped"])
    assert row["run_id"].startswith("recheck-")


def test_a_paused_dataset_is_not_rewritten_by_a_recheck():
    """A pause stops everything that writes the answers: refused at the start, and before the write when it came during the check."""
    fx.parquet_root()

    def look(answer, message):
        if during:
            ops.schedule_pause(reads.NAME, by="test")
        return {"x": answer["x"] + 1}
    during = False
    q = questions.register(questions.Question(
        id="test.paused", owner="test", system="s", prompt_version="v1", scope=lambda: ["789019"],
        inputs=lambda wanted: {"789019": questions.Input("acc", "d.htm", date(2026, 2, 1), "text")},
        parse=lambda raw: json.loads(raw), check=look, recheck_ok=True))
    store(q, "789019", q.inputs(["789019"])["789019"], {"x": 1}, ['{"x": 1}'])
    path = reads.partition_path(q.id)
    before = path.read_bytes()
    during = True
    with pytest.raises(SystemExit, match="paused by test .*nothing applied"):
        reads.recheck(q.id, apply=True)
    during = False
    with pytest.raises(SystemExit, match="paused by test .*nothing applied"):
        reads.recheck(q.id, apply=True)
    assert path.read_bytes() == before
    assert reads.recheck(q.id)["changed"] == 1             # a dry run writes nothing
    ops.schedule_resume(reads.NAME)
    assert reads.recheck(q.id, apply=True)["applied"] is True


def test_a_recheck_keeps_the_time_the_answer_was_read_2719():
    fx.parquet_root()
    said = {"at": "2026-12-28T10:00:00+00:00", "run_id": "run-1", "model": "evren-real"}
    q = questions.register(questions.Question(
        id="test.read", owner="test", system="s", prompt_version="v1", scope=lambda: ["789019"],
        inputs=lambda wanted: {"789019": questions.Input("acc", "d.htm", date(2026, 2, 1), "text")},
        parse=lambda raw: json.loads(raw), check=lambda answer, message: {"x": answer["x"] + 1}, recheck_ok=True,
        stamp_reading=True))
    inp = q.inputs(["789019"])["789019"]
    store(q, "789019", inp, {"x": 1, "read": said}, ['{"x": 1}'])
    assert reads.recheck("test.read", apply=True)["changed"] == 1
    row = next(iter(reads.held(q.id).values()))
    assert json.loads(row["answer"]) == {"x": 2, "read": said} and row["run_id"].startswith("recheck-")
    assert reads.recheck("test.read")["changed"] == 0


def test_a_row_whose_input_moved_is_left_alone_and_counted_text_moved():
    fx.parquet_root()
    q = questions.register(questions.Question(
        id="test.moved", owner="test", system="s", prompt_version="v1", scope=lambda: ["789019"],
        inputs=lambda wanted: {"789019": questions.Input("acc", "d.htm", date(2026, 2, 1), "new text")},
        parse=lambda raw: json.loads(raw), check=lambda answer, message: answer, recheck_ok=True))
    old = questions.Input("acc", "d.htm", date(2026, 2, 1), "old text")
    store(q, "789019", old, {"x": 1}, ['{"x": 1}'])
    path = reads.partition_path(q.id)
    before = path.read_bytes()
    result = reads.recheck("test.moved")
    assert result["text_moved"] == 1 and result["changed"] == 0 and result["rows"] == 1
    assert path.read_bytes() == before


def test_a_question_without_recheck_ok_is_refused():
    questions.register(questions.Question(
        id="test.unmarked", owner="test", system="s", prompt_version="v1", scope=lambda: [],
        inputs=lambda wanted: {}, parse=lambda raw: json.loads(raw), check=lambda answer, message: answer))
    with pytest.raises(SystemExit):
        reads.recheck("test.unmarked")


TURNS_OF_Q4 = [{"quarter": "2026Q4", "speaker": "Ann Lee", "title": "CEO", "content": "We opened the plant. Bob Ray retires as CFO in March."}]
FILED = {"filing_date": "2026-02-01", "accession": "a-1"}
PROMISE = {"promise": "open the plant", "due": "Q4", "quote": "the plant opens in the fourth quarter"}


@pytest.mark.parametrize(("sent", "now", "outcome"), [
    ({}, {}, "changed"),
    ({"filings": [FILED]}, {"filings": [FILED]}, "changed"),
    ({}, {"filings": [FILED]}, "text_moved"),                  # an 8-K the answer was not checked against
    ({"filings": [FILED]}, {}, "text_moved"),
    ({"previous": [PROMISE]}, {}, "text_moved"),               # a call read is the newest: its message names no promise now
])
def test_a_call_is_rechecked_only_beside_the_promises_and_officer_filings_it_was_read_with_3340(sent, now, outcome):
    fx.parquet_root()
    q = questions.register(replace(earnings_call.EARNINGS_CALL, inputs=lambda wanted: {
        "789019": earnings_call._input("ACME", TURNS_OF_Q4, None, None, **now)}))
    inp = earnings_call._input("ACME", TURNS_OF_Q4, None, None, **sent)
    reply = json.dumps({
        "management_change": [{"role": "CFO", "change": "departure", "person": "Bob Ray", "effective": "March", "source": "T0",
                               "quote": "Bob Ray retires as CFO in March"}],
        "promise_status": [{"ref": "P1", "status": "kept", "source": "T0", "quote": "We opened the plant"}] if "previous" in sent else []})
    answer = call_read.check(call_read.parse(reply), inp.text)
    assert len(answer["management_change"]) == 1 and len(answer["promise_status"]) == ("previous" in sent)
    store(q, "789019", inp, {**answer, "qa_start": "an older check's"}, [reply])
    before = json.loads(next(iter(reads.held(q.id).values()))["answer"])
    result = reads.recheck(q.id, apply=True)
    assert {k: result[k] for k in ("rows", "changed", "text_moved")} == {
        "rows": 1, "changed": int(outcome == "changed"), "text_moved": int(outcome == "text_moved")}
    after = json.loads(next(iter(reads.held(q.id).values()))["answer"])
    assert after == (answer if outcome == "changed" else before)


def test_a_debt_note_total_not_in_its_quote_is_lost_and_reported():
    fx.parquet_root()
    msg = "Total borrowings: $100\n"
    q = questions.register(questions.Question(
        id="debt.note", owner="test", system="s", prompt_version="v1", scope=lambda: ["789019"],
        inputs=lambda wanted: {"789019": questions.Input("acc", "d.htm", date(2026, 2, 1), msg, messages=(msg,))},
        parse=sec_debt_note.parse, check=sec_debt_note.check, recheck_ok=True))
    inp = q.inputs(["789019"])["789019"]
    reply = json.dumps({"status": "stated", "balance_date": "2025-12-31", "currency": "USD", "scale": 1,
                        "total_debt": 200, "long_term": None, "current": None, "finance_leases": None,
                        "basis": "carrying", "quote": "Total borrowings: $100"})
    store(q, "789019", inp, sec_debt_note.parse(reply), [reply])
    result = reads.recheck("debt.note", apply=True)
    assert result["lost_total_usd"] == ["789019"] and result["changed"] == 1
    assert json.loads(next(iter(reads.held(q.id).values()))["answer"])["total_usd"] is None
