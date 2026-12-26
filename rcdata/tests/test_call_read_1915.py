"""The question ``earnings.call`` (#1915): the message, the parse, the check against the text, the pairing of the
release, the inputs, and the asker running the check.

No model is called: the parse and the check are fed replies, the inputs read monkeypatched rows, and the one run
through the asker answers from the HTTP mock.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from revenuechaser.core.providers import deepseek, evren
from revenuechaser.rcdata import call_read as cr, read, serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.sec_reads import earnings_call, questions, reads

from . import fund_fixture as fx

TURNS = [
    {"quarter": "2026Q2", "speaker": "Operator", "title": "Operator", "content": "Welcome to the call."},
    {"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO",
     "content": "We now expect Q3 EPS of $0.93 to $0.98. Recovery is not factored into our outlook."},
    {"quarter": "2026Q2", "speaker": "Bob Analyst", "title": "Analyst",
     "content": "You cut the dividend by 50%. What gives you confidence Q3 is the trough?"},
    {"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO", "content": "It is too early to share that."},
]
RELEASE = {"accession": "0001-26-9", "document": "ex991.htm", "filing_date": date(2026, 9, 4),
           "text": "ACME lowers full-year guidance.\n\nTariff refunds added 560 basis points to gross margin."}


def message(release=RELEASE) -> str:
    return cr.build_user("ACME", "2026Q2", TURNS, release)


def item(**over) -> dict:
    return {"metric": "EPS", "period": "Q3", "low": 0.93, "high": 0.98, "unit": "USD", "basis": "adjusted",
            "currency": "USD", "source": "T1", "quote": "Q3 EPS of $0.93 to $0.98", **over}


def answer(**fields) -> dict:
    body = {f: [] for f in cr.LIST_FIELDS}
    body.update(guide_direction={"value": "none"}, call_format={"prepared_separately": False})
    body.update(fields)
    return cr.check(cr.parse(json.dumps(body)), message())


# ── the message ────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_message_numbers_release_paragraphs_and_turns_with_their_roles():
    src = cr.sources(message())
    assert src["R1"] == ("release", "ACME lowers full-year guidance.")
    assert src["R2"][0] == "release" and "560 basis points" in src["R2"][1]
    assert [src[f"T{i}"][0] for i in range(4)] == ["operator", "management", "analyst", "management"]
    assert "Release: 0001-26-9" in message()


def test_a_call_without_a_release_says_so_and_has_no_release_sources():
    msg = message(release=None)
    assert "Release: none stored" in msg and not any(k.startswith("R") for k in cr.sources(msg))


def test_a_turn_with_no_title_is_unknown_never_management():
    assert cr.role_of("", "Someone") == "unknown"
    assert cr.role_of("Vice President of Investor Relations", "X") == "ir"


# ── the parse ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_reply_that_is_not_an_object_is_unusable():
    assert cr.parse("not json") is None and cr.parse("[1, 2]") is None and cr.parse('{"x": 1}') is None


def test_a_malformed_item_is_dropped_with_its_reason_not_the_whole_reply():
    got = cr.parse(json.dumps({"guide": [item(), item(low="0.93", high=None)], "guide_direction": {}}))
    assert len(got["guide"]) == 1
    assert got["dropped"] == [{"field": "guide", "index": 1, "why": "a number is not a number"}]


# ── the check ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_guide_quoted_from_its_turn_with_its_numbers_is_kept():
    got = answer(guide=[item()])
    assert got["guide"][0]["low"] == 0.93 and got["guide"][0]["from"] == "call"
    assert got["checked"]["kept"] == 1 and got["checked"]["dropped"] == 0


def test_a_quote_that_is_not_in_its_source_is_dropped():
    got = answer(guide=[item(quote="Q3 EPS of $1.10 to $1.20", low=1.10, high=1.20)])
    assert got["guide"] == [] and got["dropped"][0]["why"] == "quote not in its source"


def test_a_number_the_quote_does_not_write_is_dropped():
    got = answer(guide=[item(high=1.05)])
    assert got["guide"] == [] and got["dropped"][0]["why"] == "a number is not in the quote"


def test_a_quote_from_another_turn_is_dropped():
    got = answer(guide=[item(source="T3")])
    assert got["guide"] == [] and got["dropped"][0]["why"] == "quote not in its source"


def test_an_unanswered_question_is_asked_by_an_analyst_and_answered_by_management():
    q = {"topic": "trough", "question_source": "T2", "question_quote": "What gives you confidence Q3 is the trough?",
         "answer_source": "T3", "answer_quote": "too early to share"}
    assert len(answer(unanswered=[q])["unanswered"]) == 1
    swapped = {**q, "question_source": "T3", "answer_source": "T2"}
    assert answer(unanswered=[swapped])["unanswered"] == []


def test_a_release_item_is_marked_from_the_release_and_an_ellipsis_quote_is_read_in_parts():
    one = {"name": "tariff refunds", "value": 560, "unit": "bp", "source": "R2",
           "quote": "Tariff refunds ... 560 basis points"}
    got = answer(key_numbers=[one])
    assert got["key_numbers"][0]["from"] == "release" and got["checked"]["release"] is True
    assert "speaker" not in got["key_numbers"][0]


def test_the_guide_direction_needs_its_quote_unless_it_is_none():
    got = answer(guide_direction={"value": "cut", "source": "R1", "quote": "lowers full-year guidance"})
    assert got["guide_direction"]["value"] == "cut"
    got = answer(guide_direction={"value": "raise", "source": "R1", "quote": "raises full-year guidance"})
    assert got["guide_direction"]["value"] == "" and got["dropped"][0]["field"] == "guide_direction"
    assert answer()["guide_direction"] == {"value": "none", "source": "", "quote": ""}


def test_a_call_with_prepared_remarks_published_separately_takes_its_guide_from_the_release_only():
    fmt = {"prepared_separately": True, "source": "T0", "quote": "Welcome to the call."}
    got = answer(call_format=fmt, guide=[item()])
    assert got["call_format"]["prepared_separately"] is True
    assert got["guide"] == [] and "release only" in got["dropped"][0]["why"]


def test_an_unsupported_call_format_is_unknown_not_true():
    got = answer(call_format={"prepared_separately": True, "source": "T0", "quote": "Prepared remarks were posted"})
    assert got["call_format"]["prepared_separately"] is None


def test_a_promise_status_names_a_listed_promise_and_not_mentioned_needs_no_quote():
    msg = cr.build_user("ACME", "2026Q2", TURNS, RELEASE, previous=[{"promise": "Q3 trough", "due": "Q3"}])
    body = {f: [] for f in cr.LIST_FIELDS}
    body["promise_status"] = [{"ref": "P1", "status": "not_mentioned"},
                              {"ref": "P2", "status": "kept", "source": "T1", "quote": "Q3 EPS"},
                              {"ref": "P1", "status": "slipped", "source": "T3", "quote": "too early to share"}]
    got = cr.check(cr.parse(json.dumps(body)), msg)
    assert [(p["ref"], p["status"]) for p in got["promise_status"]] == [("P1", "not_mentioned"), ("P1", "slipped")]
    assert got["dropped"] == [{"field": "promise_status", "index": 1, "why": "unknown promise"}]


def test_a_guide_said_only_on_the_call_and_one_the_release_contradicts_are_marked():
    rel = {**RELEASE, "text": RELEASE["text"] + "\n\nQ3 EPS guidance is $0.90 to $0.95."}
    msg = cr.build_user("ACME", "2026Q2", TURNS, rel)
    body = {f: [] for f in cr.LIST_FIELDS}
    body["guide"] = [item(), item(source="R3", quote="Q3 EPS guidance is $0.90 to $0.95", low=0.90, high=0.95)]
    got = cr.check(cr.parse(json.dumps(body)), msg)
    call = next(g for g in got["guide"] if g["from"] == "call")
    assert call["in_release"] is False and call["release_conflict"] is True
    assert got["checked"]["call_only_guide"] == 1
    assert answer(guide=[item()])["guide"][0]["in_release"] is False    # no 0.93/0.98 in the release text


@pytest.mark.parametrize("release, guide, marks", [
    ("Q3 EPS guidance is $0.931 to $0.98.", {}, (True, False)),                                       # a rounding
    ("Buybacks were 0.93 million shares.\n\nx\n\ny\n\nTax was 0.98 million.", {}, (False, False)),    # not the metric's
    ("We had a good quarter.", {"low": None, "high": None, "words": "$0.93 to $0.98"}, (False, False)),  # words alone
])
def test_a_guide_said_on_the_call_is_looked_up_at_its_metric(release, guide, marks):
    rows = [item(**guide)]
    if "guidance" in release:
        rows.append(item(source="R1", quote="Q3 EPS guidance is $0.931 to $0.98", low=0.931))
    msg = cr.build_user("ACME", "2026Q2", TURNS, {**RELEASE, "text": release})
    got = cr.check(cr.parse(json.dumps({f: [] for f in cr.LIST_FIELDS} | {"guide": rows})), msg)["guide"][0]
    assert (got["in_release"], got["release_conflict"]) == marks


def test_a_result_of_the_same_size_is_no_guide_in_the_release():
    row = item(metric="free cash flow", low=300, high=300, unit="USD million", source="T0",
               quote="we expect free cash flow of $300 million")
    def marked(release):
        msg = cr.build_user("ACME", "2026Q2", [{**TURNS[1], "content": row["quote"]}], {**RELEASE, "text": release})
        return cr.check(cr.parse(json.dumps({"guide": [row]})), msg)["guide"][0]["in_release"]
    assert marked("Free cash flow was $300 million.") is False
    assert marked("Outlook\n\nFree cash flow\n\n$300 million") is True                      # a table's cells


@pytest.mark.parametrize("low, high, marks", [(4.0, 4.2, (True, False)), (4.1, 4.3, (False, True)), (4.1, 4.2, (False, True))])
def test_a_guide_is_held_against_the_release_in_one_scale_and_one_name_of_the_year(low, high, marks):
    release, call = "We expect fiscal 2026 revenue of $4,000 to $4,200 million", f"we see revenue of ${low} to ${high} billion"
    rows = [item(metric="revenue", period="fiscal 2026", low=4000, high=4200, unit="USD million", source="R1", quote=release),
            item(metric="revenue", period="FY26", low=low, high=high, unit="USD billion", source="T0", quote=call)]
    msg = cr.build_user("ACME", "2026Q2", [{**TURNS[1], "content": call}], {**RELEASE, "text": release})
    got = cr.check(cr.parse(json.dumps({"guide": rows})), msg)["guide"][1]
    assert (got["in_release"], got["release_conflict"]) == marks


def test_a_guide_in_millions_may_be_told_in_billions():
    turns = [{**TURNS[1], "content": "We expect revenue of $975 million to $1.025 billion"}]
    row = item(metric="revenue", low=975, high=1025, unit="USD million", source="T0", quote=turns[0]["content"])
    got = cr.check(cr.parse(json.dumps({f: [] for f in cr.LIST_FIELDS} | {"guide": [row, {**row, "unit": "USD"}]})),
                   cr.build_user("ACME", "2026Q2", turns, None))
    assert [g["unit"] for g in got["guide"]] == ["USD million"]
    got = cr.check(cr.parse(json.dumps({"guide": [{**row, "high": 1.025}]})), cr.build_user("ACME", "2026Q2", turns, None))
    assert (got["guide"][0]["low"], got["guide"][0]["high"]) == (975, 1025)
    turns = [{**TURNS[1], "content": "We expect revenue of $0.9 to $1.1 billion"}]              # the scale said once
    row = {**row, "low": 0.9, "high": 1.1, "quote": turns[0]["content"]}
    got = cr.check(cr.parse(json.dumps({"guide": [row]})), cr.build_user("ACME", "2026Q2", turns, None))
    assert (got["guide"][0]["low"], got["guide"][0]["high"]) == (900, 1100)


def test_the_two_ends_of_a_plus_or_minus_become_its_middle_and_spread():
    def stored(low, high, unit, quote):
        turns = [{**TURNS[1], "content": quote}]
        answer = cr.parse(json.dumps({"guide": [item(low=low, high=high, unit=unit, source="T0", quote=quote)]}))
        return [(g["low"], g["high"], g["spread"]) for g in cr.check(answer, cr.build_user("ACME", "2026Q2", turns, None))["guide"]]
    assert stored(4.7, 4.9, "USD billion", "Revenue of $4.8 billion, plus or minus $100 million") == [(4.8, 4.8, 0.1)]
    assert stored(9.0, 9.4, "USD", "EPS of $9.20, plus or minus $0.20") == [(9.2, 9.2, 0.2)]
    assert stored(9.0, 9.6, "USD", "EPS of $9.20, plus or minus $0.20") == []                       # not what was said


def test_an_answer_with_the_number_asked_for_is_no_number_missing():
    turns = [{**TURNS[1], "title": "Analyst", "content": "What is the capital plan for 2028?"},
             {**TURNS[1], "content": "It would be around $4 billion. We will see for 2029."}]
    row = {"topic": "capital plan", "label": "no_number", "question_source": "T0", "question_quote": "What is the capital plan",
           "answer_source": "T1", "answer_quote": "We will see for 2029"}
    answer = cr.parse(json.dumps({"unanswered": [row, {**row, "answer_quote": "around $4 billion"}]}))
    got = cr.check(answer, cr.build_user("ACME", "2026Q2", turns, None))
    assert len(got["unanswered"]) == 1 and got["dropped"][0]["why"] == "the answer gives a number"


def test_another_period_or_another_unit_in_the_release_is_not_the_calls_guide():
    def marked(release, **fields):
        row = item(**{"metric": "free cash flow", "period": "2028", "low": 3, "high": 3, "unit": "USD billion", "source": "T0",
                      "quote": "we expect free cash flow of $3 billion or 3%", **fields})
        msg = cr.build_user("ACME", "2026Q2", [{**TURNS[1], "content": row["quote"]}], {**RELEASE, "text": release})
        return cr.check(cr.parse(json.dumps({"guide": [row]})), msg)["guide"][0]["in_release"]
    assert marked("We expect 2028 free cash flow of $3 billion.") is True
    assert marked("We expect free cash flow of $3 billion.") is False                               # this year's
    assert marked("We expect 2028 free cash flow to grow by 3%.") is False                          # another unit
    assert marked("2028 Outlook\n\n(in millions)\n\nFree cash flow $ 3,000") is True                 # a table's scale
    assert marked("Third quarter free cash flow is expected at $3 billion.", period="Q4 2026") is False


def test_an_unanswered_question_keeps_its_label():
    q = {"topic": "trough", "label": "follow_up", "question_source": "T2", "question_quote": "trough",
         "answer_source": "T3", "answer_quote": "too early"}
    assert answer(unanswered=[q])["unanswered"][0]["label"] == "follow_up"


def test_a_management_change_carries_the_listed_officer_filings():
    msg = cr.build_user("ACME", "2026Q2", TURNS, None,
                        officer_filings=[{"filing_date": date(2026, 8, 1), "accession": "0001-26-7"}])
    body = {f: [] for f in cr.LIST_FIELDS}
    body["management_change"] = [{"role": "CFO", "change": "interim", "person": "Jane", "source": "T1",
                                  "quote": "We now expect"}]
    got = cr.check(cr.parse(json.dumps(body)), msg)
    assert got["management_change"][0]["item_502"] == ["filed 2026-08-01 accession 0001-26-7"]


# ── prompt -3: the 30-call audit's findings ────────────────────────────────────────────────────────────────────

AUDIT_TURNS = TURNS + [
    {"quarter": "2026Q2", "speaker": "Ann IR", "title": "Vice President of Investor Relations",
     "content": "We expect revenue of approximately $12.2 million plus or minus 5% and a margin in the mid- to high-6% "
                "range. Segment revenue was $40 million, up 8% year-over-year, and backlog was $9 million."},
    {"quarter": "2026Q2", "speaker": "Bob Analyst", "title": "Analyst", "content": "So 29% to 30% share, right?"},
]


def audit_answer(**fields) -> dict:
    body = {f: [] for f in cr.LIST_FIELDS}
    body.update(fields)
    return cr.check(cr.parse(json.dumps(body)), cr.build_user("ACME", "2026Q2", AUDIT_TURNS, None))


def test_a_plus_or_minus_guide_keeps_its_spread_and_an_ir_turn_may_carry_it():
    g = {"metric": "revenue", "period": "Q3", "low": 12.2, "high": 12.2, "spread": 5, "spread_unit": "%",
         "unit": "USD million", "source": "T4", "quote": "revenue of approximately $12.2 million plus or minus 5%"}
    got = audit_answer(guide=[g])["guide"][0]
    assert got["spread"] == 5 and "range_in_quote" not in got    # read when shown, not stored (#2363)
    assert cr.a_range(got["quote"])                              # without its spread the page shows the quote


def test_a_worded_range_has_no_number_and_its_words_must_be_in_the_quote():
    g = {"metric": "margin", "period": "Q3", "low": None, "high": None, "words": "mid- to high-6%", "unit": "%",
         "source": "T4", "quote": "a margin in the mid- to high-6% range"}
    assert audit_answer(guide=[g])["guide"][0]["words"] == "mid- to high-6%"
    got = audit_answer(guide=[{**g, "words": "high-7%"}])
    assert got["guide"] == [] and got["dropped"][0]["why"] == "words not in the quote"


def test_the_prompt_says_ranges_stay_whole_and_names_every_field():
    text = cr.system_prompt()
    assert cr.PROMPT_VERSION in text and "Never keep one end of a range" in text
    assert [f for f in (*cr.LIST_FIELDS, "guide_direction", "call_format", *cr.TONE_FIELDS)
            if f not in text] == []


# ── the release pairing and the inputs ─────────────────────────────────────────────────────────────────────────

CAL = {"latest_label": "2026Q2", "latest_report_date": date(2026, 9, 3)}


def test_the_release_is_paired_only_for_the_calls_own_quarter_and_report():
    assert earnings_call.pair_release("2026Q2", CAL, RELEASE) is RELEASE
    assert earnings_call.pair_release("2026Q1", CAL, RELEASE) is None            # an older call
    assert earnings_call.pair_release("2026Q2", CAL, {**RELEASE, "filing_date": date(2026, 12, 3)}) is None
    assert earnings_call.pair_release("2026Q2", None, RELEASE) is None           # no calendar: call alone


def test_inputs_carry_the_call_and_its_release_and_name_why_a_company_has_none(monkeypatch):
    monkeypatch.setattr(earnings_call, "_ready", lambda: None)
    monkeypatch.setattr(read, "earnings_transcript_calls", lambda: [{"ticker": "ACME", "quarter": "2026Q2"}])
    monkeypatch.setattr(read, "fundamental_companies", lambda t: [{"cik": "0000000042", "ticker": "ACME"}])
    monkeypatch.setattr(read, "earnings_transcript", lambda t: [{**x, "ticker": "ACME"} for x in TURNS])
    monkeypatch.setattr(read, "fiscal_calendar", lambda t: [{**CAL, "ticker": "ACME"}])
    monkeypatch.setattr(read, "form_release", lambda c: [{**RELEASE, "cik": "42"}])
    previous = {"cik": "42", "accession": "ACME:2026Q1+0001-26-5", "answer": {"promises": [
        {"promise": "Plant online", "due": "by year-end", "quote": "the plant will be online by year-end"}]}}
    monkeypatch.setattr(read, "sec_reads", lambda c, q: [previous])
    monkeypatch.setattr(read, "filing_items", lambda c, form: [{**x, "cik": "42"} for x in (
        {"accession": "0001-26-7", "filing_date": date(2026, 8, 1), "item": "5.02"},
        {"accession": "0001-25-1", "filing_date": date(2025, 1, 1), "item": "5.02"},   # outside the window
        {"accession": "0001-26-8", "filing_date": date(2026, 8, 2), "item": "8.01"})])
    got, whys = earnings_call.inputs(["42", "77"])
    inp = got["42"]
    assert inp.accession == "ACME:2026Q2+0001-26-9" and inp.kind == "call+release"
    assert inp.report_date == date(2026, 9, 3)
    src = cr.sources(inp.messages[0])
    assert src["P1"][0] == "promise" and "Plant online" in src["P1"][1]
    assert src["F1"] == ("filing", "filed 2026-08-01 accession 0001-26-7") and "F2" not in src
    assert inp.hash_text == message()                          # the context lists are outside the hash
    assert whys == {"77": earnings_call.NO_CALL}


def test_inputs_read_the_stores_once_a_batch_and_give_each_company_its_own_rows_2761(monkeypatch):
    """The plan of 3,399 companies opened a store five times for each. Read together, every company still gets the
    very input it gets when it is asked for alone."""
    companies = {"1": ["AA"], "2": ["BB", "BB-B"], "3": ["CC"], "4": ["DD"], "5": ["EE"], "6": ["FF"], "7": ["GG"]}
    cik_of = {t: c for c, ts in companies.items() for t in ts}
    turns = {t: [{**x, "ticker": t, "content": f"{t} {x['content']}"} for x in TURNS]
             for t in cik_of if t not in ("BB", "FF")}                               # BB and FF: no turns stored
    turns["GG"][0]["content"] = "x" * cr.MAX_CHARS                              # GG: too long for one message
    opens: list[str] = []

    def rows(name, make):
        def reader(keys, *args):
            opens.append(name)
            return [row for k in sorted(keys) for row in make(k)]
        monkeypatch.setattr(read, name, reader)

    ready: list[str | None] = ["no transcripts yet"]
    monkeypatch.setattr(read, "missing", lambda kind, dataset: ready[0])
    monkeypatch.setattr(read, "earnings_transcript_calls", lambda: [{"ticker": t} for t in cik_of])
    monkeypatch.setattr(read, "fundamental_companies", lambda ts: [{"cik": cik_of[t], "ticker": t} for t in ts])
    rows("earnings_transcript", lambda t: turns.get(t, []))
    calendar = {**{t: CAL for t in cik_of}, "DD": {**CAL, "latest_label": "2026Q1"}}   # DD: its calendar is behind
    rows("fiscal_calendar", lambda t: [{**calendar[t], "ticker": t}] if t != "CC" else [])    # CC: no calendar
    rows("form_release", lambda c: [{**RELEASE, "cik": c, "accession": f"rel-{c}"}] if c != "4" else [])
    rows("sec_reads", lambda c: [{"cik": c, "accession": f"{companies[c][-1]}:2026Q1", "answer": {
        "promises": [{"promise": f"Plant {c}", "due": "2026", "quote": "q"}]}}] if c != "5" else [])
    rows("filing_items", lambda c: [{"cik": c, "accession": f"off-{c}", "filing_date": date(2026, 8, 1),
                                     "item": "5.02"}])
    with pytest.raises(base.SourceError, match="no transcripts yet"):
        earnings_call.inputs(list(companies))
    assert opens == [], "a store that is not ready is not read"
    ready[0] = None
    got, whys = earnings_call.inputs([*companies, "77"])
    assert sorted(opens) == ["earnings_transcript", "filing_items", "fiscal_calendar", "form_release", "sec_reads"]
    assert whys == {"77": earnings_call.NO_CALL, "6": earnings_call.NO_CALL, "7": earnings_call.TOO_LONG}
    assert {c: i.accession for c, i in got.items()} == {
        "1": "AA:2026Q2+rel-1", "2": "BB-B:2026Q2+rel-2", "3": "CC:2026Q2", "4": "DD:2026Q2", "5": "EE:2026Q2+rel-5"}
    assert "Plant 2" in got["2"].messages[0] and "off-2" in got["2"].messages[0]
    assert [c for c in got if f"off-{c}" in got[c].messages[0]] == ["1", "2", "5"], "CC and DD have no report day"
    assert "Plant" not in got["5"].messages[0]
    for cik in companies:
        assert earnings_call.inputs([cik]) == ({cik: got[cik]} if cik in got else {},
                                               {cik: whys[cik]} if cik in whys else {})
    monkeypatch.setattr(earnings_call, "BATCH", 2)
    assert earnings_call.inputs([*companies, "77"]) == (got, whys)


def test_the_watch_lists_are_asked_first_then_the_next_report_day_2719(monkeypatch):
    cik_of = {"AA": "1", "BB": "2", "CC": "3", "DD": "4", "EE": "5"}
    today = date.today()
    monkeypatch.setattr(read, "earnings_transcript_calls", lambda: [{"ticker": t} for t in cik_of])
    monkeypatch.setattr(read, "fundamental_companies", lambda ts: [{"cik": cik_of[t], "ticker": t} for t in ts])
    monkeypatch.setattr(earnings_call.transcripts, "watch_tickers", lambda: {"BB", "EE"})
    monkeypatch.setattr(read, "earnings_events", lambda start, end: [
        {"cik": "4", "report_date": today + timedelta(days=5)}, {"cik": "5", "report_date": today + timedelta(days=9)},
        {"cik": "1", "report_date": today + timedelta(days=20)}, {"cik": "4", "report_date": today + timedelta(days=95)}])
    assert earnings_call.EARNINGS_CALL.order(["1", "2", "3", "4", "5"]) == ["5", "2", "4", "1", "3"]

    def broken(start, end):
        raise RuntimeError("no calendar")
    monkeypatch.setattr(read, "earnings_events", broken)
    assert earnings_call.ask_order(["1", "2", "3"]) == ["1", "2", "3"]


def test_the_previous_promises_are_only_those_of_a_call_of_the_year_before():
    stored = {"accession": "ACME:2026Q2+0001-26-9", "answer": {"promises": [{"promise": "x", "due": "y"}]}}
    assert earnings_call.previous_promises("2026Q2", stored) == []
    assert earnings_call.previous_promises("2026Q3", stored) == [{"promise": "x", "due": "y"}]
    assert earnings_call.previous_promises("2027Q2", stored) == [{"promise": "x", "due": "y"}]
    # #2618: an old call read by mistake is no "last call", and neither is a later one.
    assert earnings_call.previous_promises("2027Q3", stored) == []
    assert earnings_call.previous_promises("2026Q1", stored) == []
    assert earnings_call.previous_promises("2026Q3", None) == []


def test_a_call_too_long_for_one_message_is_not_sent(monkeypatch):
    monkeypatch.setattr(cr, "MAX_CHARS", 100)
    assert earnings_call._input("ACME", TURNS, CAL, RELEASE) == earnings_call.TOO_LONG


# ── the asker runs the check ───────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def asker_env(monkeypatch):
    monkeypatch.setenv("LITELLM_RC_KEY", "sentinel-gate")
    monkeypatch.setenv("RC_EVREN_BASE", "https://evren.test/v1")
    monkeypatch.setattr(evren, "_sleep", lambda s: None)
    monkeypatch.setattr(deepseek, "peak_blocked", lambda now=None: False)
    monkeypatch.setattr(questions, "QUESTIONS", {})
    monkeypatch.setattr(reads, "QUESTIONS", questions.QUESTIONS)


def test_the_asker_stores_the_checked_answer_not_the_raw_claims(asker_env, http_mock):
    body = {f: [] for f in cr.LIST_FIELDS}
    body["guide"] = [item(), item(source="T3")]                                   # the second is not in T3
    http_mock.add("/chat/completions", {"choices": [{"message": {"content": json.dumps(body)}}],
                                        "usage": {"total_tokens": 3}})
    questions.register(questions.Question(
        id="test.call", owner="test", system=cr.system_prompt(), prompt_version="t1", scope=lambda: ["42"],
        inputs=lambda ciks: {"42": questions.Input("ACME:2026Q2", "", None, message(), messages=(message(),))},
        parse=cr.parse, check=cr.check, chunk_chars=cr.MAX_CHARS))
    fx.run(reads.NAME, reread=True)
    con = serving.open_read("sec_reads")
    try:
        status, stored = con.execute("SELECT status, answer FROM read_answer WHERE question = 'test.call'").fetchone()
    finally:
        con.close()
    stored = json.loads(stored)
    assert status == "ok" and len(stored["guide"]) == 1
    assert stored["dropped"] == [{"field": "guide", "index": 1, "why": "quote not in its source"}]
