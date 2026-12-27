"""#2928: ``company.customers`` from the filing's text to the board's reader: what is sent, what is stored beside the reply, and
which shares ``read.confirmed_customer_shares`` gives. The model answers from the HTTP mock; the company is made up."""
from __future__ import annotations

import gzip
import importlib
import json
from datetime import date

import duckdb
import pytest

from revenuechaser.core import llm_jobs
from revenuechaser.core.providers import evren
from revenuechaser.rcdata import customer_shares as cs, read
from revenuechaser.rcdata.build.fundamentals import filings, tables as fund_tables
from revenuechaser.rcdata.build.sec_reads import company_profile as cp, customers, questions, reads

from . import fund_fixture as fx

ACC, END = "0000000001-26-000001", date(2025, 12, 31)
TEXT = ("We make pumps for ships and sell them in many countries through our own offices and people. " * 30
        + "Acme accounted for 20% of our revenue in 2025 and Bolt accounted for 15% of our revenue in 2025. ")
REPLY = {"statements": [
    {"quote": "Acme accounted for 20% of our revenue in 2025", "heading": "", "percent": 20, "party": "Acme",
     "party_is": "one customer", "of": "total revenue", "of_words": "our revenue", "period": "full year", "year": 2025},
    {"quote": "Bolt accounted for 15% of our revenue in 2025", "heading": "", "percent": 15, "party": "Bolt",
     "party_is": "one customer", "of": "total revenue", "of_words": "our revenue", "period": "full year", "year": 2025}]}


@pytest.fixture
def env(monkeypatch, http_mock):
    fx.parquet_root()
    monkeypatch.setenv("LITELLM_RC_KEY", "sentinel-gate")
    monkeypatch.setenv("RC_EVREN_BASE", "https://evren.test/v1")
    monkeypatch.setattr(evren, "_sleep", lambda s: None)
    monkeypatch.setattr(questions, "QUESTIONS", {})
    monkeypatch.setattr(reads, "QUESTIONS", questions.QUESTIONS)
    row = {"cik": "1", "rules_version": cp.FORMS_RULES_VERSION, "accession": ACC, "document": "a.htm", "filing_date":
           date(2026, 2, 1), "report_date": END, "form": "10-K", "quality": None, "text": TEXT}
    monkeypatch.setattr(read, "form_business", lambda ciks, text=True: [dict(row) for c in ciks if c == "1"])
    monkeypatch.setattr(read, "form_whole", lambda ciks: [])
    monkeypatch.setattr(read, "form_notes", lambda ciks, local_name=None: [])
    monkeypatch.setattr(read, "segments", lambda cik, source=None: [])
    monkeypatch.setattr(read, "customers", lambda cik: [
        {"customer": "Tagged Name", "share": 0.2, "benchmark": "revenue", "period_end": END}])
    monkeypatch.setattr(cp, "_ready", lambda: None)
    monkeypatch.setattr(cp, "companies", lambda: {"1": {"ticker": "PUMP", "name": "Pump Co", "sic": "3561"}})
    path = filings._doc_path("1", ACC)
    path.parent.mkdir(parents=True, exist_ok=True)
    dims = {"srt:MajorCustomersAxis": "x:CustomerAMember", "us-gaap:ConcentrationRiskByBenchmarkAxis": "us-gaap:SalesRevenueNetMember"}
    path.write_bytes(gzip.compress((
        "<html><body><ix:header><ix:resources>" + fx._ctx("a", "2025-01-01", "2025-12-31", dims) + "</ix:resources></ix:header>"
        + fx._ix("us-gaap:ConcentrationRiskPercentage1", "a", "20", unit="pure", scale="-2") + "</body></html>").encode()))
    http_mock.add("/chat/completions", lambda request: (
        200, json.dumps({"choices": [{"message": {"content": json.dumps(REPLY)}}], "usage": {}}).encode(), {}))
    customers.register_all()
    return row


def _answer() -> dict:
    (row,) = reads.held(customers.ID).values()
    return json.loads(row["answer"])


def test_nothing_is_asked_until_the_owner_orders_the_first_read(env, http_mock):
    fx.run(reads.NAME)
    assert not http_mock.requests and not reads.held(customers.ID)


def test_the_model_sees_the_text_and_no_tagged_customer_and_the_tags_are_stored_beside_its_reply(env, http_mock):
    fx.run(reads.NAME, reread=True)
    (request,) = http_mock.requests
    system, user = (m["content"] for m in json.loads(request.content)["messages"])
    assert system == cs.SYSTEM
    assert user.startswith("Company: Pump Co\nNewest fiscal year: the one that ended 2025-12-31\n\nExcerpts:\n")
    assert "Acme accounted for 20%" in user and "Tagged Name" not in user
    answer = _answer()
    assert answer["statements"] == REPLY["statements"] and answer["sic"] == "3561"
    assert [(t["customer"], t["share"], t["benchmark"]) for t in answer["tags"]] == [("Customer A", pytest.approx(0.2), "revenue")]
    fx.run(reads.NAME, reread=True)
    assert len(http_mock.requests) == 1                         # the same text is asked once


def test_a_filing_without_a_percentage_states_nothing_and_an_unreadable_document_keeps_the_paid_reply(env, http_mock):
    env["text"] = "We make pumps for ships and sell them in many countries through our own offices and people. " * 30
    filings._doc_path("1", ACC).write_bytes(b"not gzip")
    fx.run(reads.NAME, reread=True)
    assert _answer() == {"statements": [], "tags": None, "sic": "3561"}


def test_the_profiles_survey_makes_this_questions_inputs_once(env, monkeypatch):
    alone, _why = customers.CUSTOMERS.read_inputs(["1"])
    surveys, survey = [], cp.survey
    monkeypatch.setattr(cp, "survey", lambda *a, **kw: surveys.append(1) or survey(*a, **kw))
    cp.PROFILE.read_inputs(["1"])
    assert customers.CUSTOMERS.read_inputs(["1"])[0] == alone and len(surveys) == 1
    customers.CUSTOMERS.read_inputs(["1"])                      # taken once: a later run reads the text again
    assert len(surveys) == 2


def test_a_document_stored_under_the_companys_former_cik_gives_its_tags(env, monkeypatch):
    path = filings._doc_path("77", ACC)
    path.parent.mkdir(parents=True, exist_ok=True)
    filings._doc_path("1", ACC).rename(path)
    monkeypatch.setattr(customers.common, "predecessor_ciks", lambda: {"1": ["77"]})
    assert [t["customer"] for t in customers._Customers()._tags("1", ACC)] == ["Customer A"]
    monkeypatch.setattr(customers.common, "predecessor_ciks", lambda: {})
    assert customers._Customers()._tags("1", ACC) is None


def test_the_question_has_its_own_hash_writer_and_cap(env, monkeypatch):
    inputs, _why = customers.CUSTOMERS.read_inputs(["1"])
    profile, _why = cp.PROFILE.read_inputs(["1"])
    assert inputs["1"].hash != profile["1"].hash                # a new profile prompt asks no customers again
    assert "sec_reads.company.customers" in llm_jobs.JOBS
    monkeypatch.setattr(questions, "writer_for", lambda qid: ("deepseek", "deepseek-v4-flash"))
    try:
        paid = importlib.reload(customers).CUSTOMERS
    finally:
        monkeypatch.undo()
        importlib.reload(customers)
    assert (paid.provider, paid.max_calls) == ("deepseek", customers.MAX_CALLS)


def test_the_biggest_companies_are_asked_first(env, monkeypatch):
    monkeypatch.setattr(cp, "companies", lambda: dict.fromkeys(["9", "3", "7"], {}))
    assert customers._Customers().order(["3", "7", "9"]) == ["9", "3", "7"]


def test_the_reader_gives_the_shares_a_second_source_repeats(monkeypatch):
    tag = {"customer": "Customer A", "share": 0.2, "end": "2025-12-31", "year_long": True, "type": None, "benchmark": "revenue",
           "benchmark_member": "us-gaap:SalesRevenueNetMember", "other": {}}
    asked = []

    def sec_reads(ciks, question):
        asked.append(question)
        return [{"cik": "1", "answer": {**REPLY, "tags": [tag], "sic": "3561"}, "accession": ACC, "report_date": END},
                {"cik": "2", "answer": {"statements": [], "tags": None, "sic": ""}, "accession": "b", "report_date": END}]

    con = duckdb.connect()
    fund_tables.create(con, "customer_share")

    def rows(_table, sql, params):
        cur = con.execute(sql, params)
        return [dict(zip([d[0] for d in cur.description], r)) for r in cur.fetchall()]

    monkeypatch.setattr(read, "sec_reads", sec_reads)
    monkeypatch.setattr(read, "_rows", rows)
    acme = {"name": "Acme", "share": 0.2, "source": "text and tag", "quote": REPLY["statements"][0]["quote"], "accession": ACC,
            "report_date": END}
    assert read.confirmed_customer_shares(["1", "2", "3"]) == {"1": [acme], "2": []}      # 3 has no answer
    assert asked == ["company.customers"]

    con.execute("INSERT INTO customer_share (cik, period_end, customer, benchmark, share, source) "
                "VALUES ('1', '2025-12-31', 'Bolt Corp', 'revenue', 0.15, 'wrds/segments')")
    got = read.confirmed_customer_shares(["1"])["1"]            # the vendor's row came later: no new question
    assert [(r["name"], r["source"]) for r in got] == [("Acme", "text and tag"), ("Bolt", "text and vendor")]
