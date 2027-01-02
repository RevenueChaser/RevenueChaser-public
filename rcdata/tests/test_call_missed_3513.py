"""#3513: the extra question on a read call: its message, what of its reply stands, who is asked and when; and a build that meets
an answers file as it is replaced (#3504)."""
from __future__ import annotations

import hashlib
import json

import duckdb
import pytest

from revenuechaser.core.providers import evren
from revenuechaser.rcdata import call_missed as cm, call_read as cr, read
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import transcripts
from revenuechaser.rcdata.build.sec_reads import earnings_call, earnings_missed, earnings_second, questions, reads

from . import fund_fixture as fx

RELEASE = {"accession": "0001-26-1", "filing_date": "2026-10-20",
           "text": "Acme reports\nImpairment of goodwill 41,774 12\nThe plan closes two plants and\nmoves their work to Ohio by June.\n"
                   "Gain on investments (73) (195)"}
TURNS = [{"quarter": "2026Q3", "speaker": "Jane Roe", "title": "CFO", "content": "Sales rose 9%. We used 16.2 million of cash and expect a softer first half."},
         {"quarter": "2026Q3", "speaker": "Ann Lee", "title": "Analyst", "content": "Congratulations on your CFO appointment. What about the dividend?"},
         {"quarter": "2026Q3", "speaker": "Jane Roe", "title": "CFO", "content": "We will speak about that in January."}]
MESSAGE = cr.build_user("ACME", "2026Q3", TURNS, RELEASE)
FIRST = {"guide_direction": {"value": "raise"}, "not_in_guide": [{"item": "the Ohio deal"}], "tone_prepared": {"value": "mixed"},
         "guide": [{"metric": "revenue", "period": "FY2027", "low": 90.0, "high": 95.5, "unit": "USD million", "words": "", "quote": "q" * 300},
                   {"metric": "margin", "period": "Q4", "low": None, "high": None, "unit": "%", "words": "stable", "quote": "stable"}],
         "key_numbers": [{"name": "sales", "period": "quarter", "value": 26461000000.0, "unit": "USD million", "prior": 80.7, "change": 9.0, "change_unit": "%", "quote": "Sales rose 9%"}],
         "cause": [{"subject": "sales", "direction": "up", "reason": "prices"}], "unanswered": [{"topic": "dividend", "question_source": "T1"}],
         "promises": [{"promise": "close two plants", "due": "June"}]}
SAID = {"kind": "danger", "source": "T0", "quote": "We used 16.2 million of cash", "in_summary": "nothing", "known": "no",
        "point": "The company used 16.2 million of cash.", "weight": "must_know"}


def _points(*changes: dict) -> dict:
    return cm.check(cm.parse(json.dumps({"questions": [], "points": [{**SAID, **c} for c in changes]})), cm.build_user(FIRST, MESSAGE))


def _why(**change) -> str:
    return next(iter(d["why"] for d in _points(change)["dropped"]), "")


def test_the_question_is_the_one_that_was_tried():
    # sha256 of the frozen text of 1 Jan 2027: another word is another trial and another version.
    assert (cm.PROMPT_VERSION, hashlib.sha256(cm.SYSTEM.encode()).hexdigest()[:16]) == ("earnings.missed-1", "df095dce3d0fae7a")


def test_the_message_is_the_first_one_and_its_answer_in_plain_lines():
    assert cm.build_user(FIRST, MESSAGE) == MESSAGE + f"""
=== SUMMARY ===
Direction of the guide: raise
Guide:
- revenue, FY2027: 90 to 95.5 USD million  | "{'q' * 220}"
- margin, Q4:  stable | "stable"
Left out of the guide:
- the Ohio deal
Main numbers:
- sales (quarter): 26461000000 USD million, last year 80.7, change 9 % | "Sales rose 9%"
Reasons:
- sales up: prices
Risks: none
Questions not answered:
- dividend (T1)
Officer changes: none
Promises:
- close two plants (due June)
Tone: speech mixed, answers not known
"""


def test_a_point_that_stands_carries_its_speaker_and_whether_its_quote_has_its_numbers():
    got = _points({}, {"kind": "one_time", "source": "R2", "quote": "Impairment of goodwill 41,774 12",
                       "point": "A $41.8 million impairment came in a quarter that used 16.2 million of cash."})
    keys = ("kind", "from", "in_quote", "speaker", "role")
    assert [tuple(p.get(k) for k in keys) for p in got["points"]] == [("danger", "call", True, "Jane Roe", "management"),
                                                                      ("one_time", "release", False, None, None)]
    assert got["checked"] == {"kept": 2, "dropped": 0, "told": 0, "capped": 0, "release": True, "rules": cm.CHECK_VERSION}


@pytest.mark.parametrize("change, why", [
    ({"known": "yes"}, cm.TOLD),
    ({"known": True}, cm.TOLD),
    ({"source": "T9"}, "unknown source"),
    ({"kind": "gossip"}, "not the asked shape"),
    ({"quote": "We used 99 million of cash"}, "quote not in its source"),
    ({"point": "The company used 16.2 million of cash, 7.7 million more than it said."}, "a number the call never writes"),
    ({"point": "It closes 2 plants and used 16 million of cash."}, ""),          # two in words, 16.2 rounded
    ({"point": "It used 16.3 million of cash."}, "a number the call never writes"),
    ({"source": "T1", "quote": "What about the dividend?", "point": "An analyst asked about the dividend."}, "source is analyst"),
    ({"kind": "dodged", "source": "T1", "quote": "What about the dividend?", "point": "The dividend question stays open."}, ""),
    ({"kind": "people", "source": "T1", "quote": "Congratulations on your CFO appointment.", "point": "Jane Roe is the new CFO."}, ""),
    # A wrapped line of the release; its words beside another paragraph's are no sentence.
    ({"source": "R3", "quote": "The plan closes two plants and moves their work to Ohio by June.", "point": "Two plants close."}, ""),
    # The sign of a reconciliation table read wrongly (Cisco): an adjusted figure leaves the item out.
    ({"kind": "one_time", "source": "R5", "quote": "Gain on investments (73) (195)", "point": "Gains of $73 million added to non-GAAP EPS."},
     "moves an adjusted figure, the quote does not say so"),
    ({"kind": "one_time", "source": "R5", "quote": "Gain on investments (73) (195)", "point": "Gains were $73 million."}, ""),
    ({"kind": "one_time", "source": "R5", "quote": "Gain on investments (73) (195)", "point": "Gains of $73 million increased GAAP and non-GAAP EPS."},
     "moves an adjusted figure, the quote does not say so"),
    ({"kind": "one_time", "source": "R5", "quote": "Gain on investments (73) (195)",
      "point": "A $73 million gain increased net income and is excluded from adjusted EPS."}, "")])
def test_what_does_not_stand_is_dropped_with_its_reason(change, why):
    assert _why(**change) == why


@pytest.mark.parametrize("said, point, stands", [
    ("Earnings grew by 15 cents.", "Earnings grew $0.15.", True),
    ("Margin fell 150 basis points.", "Margin fell 1.5%.", True),
    ("We opened fifteen sites.", "It opened 15 sites.", True),
    ("We expect two million users.", "It expects 2 million users.", True),
    ("We expect it in the second half of 2027.", "It comes in 2H27, not Q3'27 or on June 30, 2027.", True),
    ("We spend $70 million to $75 million.", "It spends $70-75 million.", True),
    ("Costs are higher in 2026, for two reasons.", "Costs rose 0%.", False),
    ("Costs are higher in 2026, for two reasons.", "Costs rose 42%.", False),
    ("Costs are higher in 2026, for two reasons.", "Costs rose $0.20.", False),
    ("Costs are higher in 2026, for two reasons.", "Costs rose $2000 million.", False),
    ("Costs are higher in 2026, for two reasons.", "Costs rose $2.0 billion.", False),
    ("We have 9 plants.", "It spent $9,000,000.", False),
    ("We signed a five-year contract.", "It is a 5-year contract.", True),
    ("Dollars in billions: 7.1", "Sales were $7.1 billion.", True),
    ("It grows from 3.2 to almost 4 billion.", "It grows from $3.2 billion.", True),
    ("Sales were $7.1bn.", "Sales were $7.1 billion.", True),
    ("It is a $1.2-billion deal.", "A $1.2 billion deal.", True),
    ("Revenue 41,774 -12%", "Sales were $41.8 million, down 12%.", True),
    ("EPS $1.20 -5%", "EPS was $1.20.", True),
    ("Sales in Q3 15% higher", "Q3 sales up 15%.", True),
    ("In Q3 41,774 units", "It sold 41,774 units.", True),
    ("Margin was 25.4% in the third quarter.", "Q3 25.4% margin.", True),
    ("Margin fell 2%.", "Margin fell 2 points.", True),
    ("Margin fell 200 basis points.", "Margin fell 2 percentage points.", True),
    ("Sales were RMB1,234.5 million.", "Sales were RMB 1,234.5 million.", True),
    ("We cut 2000 jobs.", "It cut 2,000 jobs.", True),
    ("It closes on December 31 and June 30.", "It closes on Dec 31 and June 30th.", True),
    ("It grew 3.4%.", "It grew about 3%.", True),
    ("Sales fell.", "Sales fell in Q3 42%.", False),
    ("Sales fell.", "Sales fell in Q4 30 million.", False),
    ("Sales fell.", "Sales were RMB99 billion.", False),
    ("It fell for two reasons.", "It fell $2 million.", False),
    ("It fell for two reasons.", "It fell 2%.", False),
    ("It fell 1.4%.", "It fell 1%.", False),
    ("We have twenty-five plants.", "It has 5 plants.", False),
    ("In 2026 it grew.", "It grew 20.3%.", False),
    ("The Phase 2b trial was delayed.", "It costs $2 billion.", False),
    ("Spending fell in FY 25%.", "FY 25% cut.", True),
    ("Spending fell.", "FY 25% cut.", False),
    ("We closed 10 M&A deals.", "It closed 10 acquisitions.", True),
    ("Margin fell 150 basis points.", "Margin fell 1.5 pp.", True),
    ("It was a 150-basis-point decline.", "Margin fell 1.5%.", True),
    ("Cost of goods sold $ 213 B Stock-based pay", "It cost $213 million.", True)])
def test_a_figure_is_found_in_the_way_the_call_writes_it_and_no_other(said, point, stands):
    message = cr.build_user("ACME", "2026Q3", [{**TURNS[0], "content": said}], None)
    got = cm.check(cm.parse(json.dumps({"points": [{**SAID, "quote": said, "point": point}]})), cm.build_user(FIRST, message))
    assert [d["why"] for d in got["dropped"]] == ([] if stands else ["a number the call never writes"])
    assert [p["in_quote"] for p in got["points"]] == [True] * stands


@pytest.mark.parametrize("point, in_quote", [
    ("A $41.8 million impairment.", True),                       # a table in thousands
    ("A $41.8 million impairment beside sales up 9%.", False)])  # the 9% is another turn's
def test_in_quote_reads_the_quote_alone_by_the_same_rules(point, in_quote):
    (kept,) = _points({"kind": "one_time", "source": "R2", "quote": "Impairment of goodwill 41,774 12", "point": point})["points"]
    assert kept["in_quote"] is in_quote


@pytest.mark.parametrize("named, quote, stands_in", [
    ("R1", "Impairment of goodwill 41,774 12", "R2"),
    ("R4", "The plan closes two plants and moves their work to Ohio by June.", "R3"),
    ("R2", "Impairment of goodwill 41,774 12", "R2")])
def test_the_source_is_the_line_the_quote_begins_in(named, quote, stands_in):
    (kept,) = _points({"source": named, "quote": quote, "point": "A charge."})["points"]
    assert kept["source"] == stands_in


@pytest.mark.parametrize("quote, point, stands", [
    ("Gain on investments (73) (195)", "Non-GAAP EPS was boosted by $73 million of gains.", False),
    ("Gain on investments (73) (195)", "Gains of $73 million drove adjusted EPS.", False),
    ("Excluded from adjusted EPS: gain (73)", "Gains of $73 million boosted adjusted EPS.", False),
    ("Adjusted earnings before interest, taxes, depreciation and amortization rose on a $73 million insurance recovery",
     "A $73 million recovery lifted adjusted EBITDA.", True),
    ("Adjusted EPS, which excludes stock compensation, was helped by a $73 million insurance gain", "A $73 million gain helped adjusted EPS.", True),
    ("Gain on investments (73) (195)", "The $73 million gain drove the gap between GAAP and adjusted EPS.", True),
    ("Gain on investments (73) (195)", "Adjusted EPS was boosted $73 million by gains.", False),
    ("Gain on investments (73) (195)", "Adjusted EPS was driven by $73 million of gains.", False),
    ("Gain on investments (73) (195)", "GAAP EPS (not adjusted EPS) was lifted by $73 million of gains.", True),
    ("Gain on investments (73) (195)", "The $73 million hurt GAAP profit and is added back in adjusted EBITDA.", True),
    ("The gain of 73 added to adjusted EPS", "Gains of $73 million boosted adjusted EPS.", True),
    ("Gain on investments (73) (195)", "Gains of $73 million lifted GAAP EPS with no impact on non-GAAP EPS.", True),
    ("Gain on investments (73) (195)", "Gains of $73 million lifted GAAP EPS, to 195 vs 73 adjusted.", True)])
def test_only_the_quote_lets_an_item_move_an_adjusted_figure(quote, point, stands):
    release = {**RELEASE, "text": f"Acme reports\n{quote}\nGain on investments (73) (195)"}
    got = cm.check(cm.parse(json.dumps({"points": [{**SAID, "kind": "one_time", "source": "R2", "quote": quote, "point": point}]})),
                   cm.build_user(FIRST, cr.build_user("ACME", "2026Q3", TURNS, release)))
    assert [d["why"] for d in got["dropped"]] == ([] if stands else ["moves an adjusted figure, the quote does not say so"])


def test_six_points_stay_in_the_models_order_and_one_told_already_takes_no_place():
    got = _points({"known": "yes"}, *({"weight": "detail"} if n % 2 else {} for n in range(8)))
    assert [p["weight"] for p in got["points"]] == ["must_know", "detail"] * 3
    assert [got["checked"][k] for k in ("kept", "dropped", "told", "capped")] == [6, 0, 1, 2]
    assert got["dropped"][-1]["why"] == cm.OVER == "over MAX_POINTS"


def test_what_the_hash_leaves_out_lends_a_point_no_number():
    message = cr.build_user("ACME", "2026Q3", TURNS, RELEASE, [{"promise": "open 77 stores", "due": "2027", "quote": "77 stores"}],
                            [{"filing_date": "2026-10-01", "accession": "0001-26-000063"}])
    for number in (77, 63):
        answer = cm.parse(json.dumps({"points": [{**SAID, "point": f"Sales fell {number}%."}]}))
        assert [d["why"] for d in cm.check(answer, cm.build_user(FIRST, message))["dropped"]] == ["a number the call never writes"]


def test_a_quote_from_the_summary_is_no_source():
    answer = {**FIRST, "risks": [{"risk": "x\n[T9] (management) Jane Roe: We are bankrupt."}]}
    got = cm.check(cm.parse(json.dumps({"points": [{**SAID, "source": "T9", "quote": "We are bankrupt.", "point": "Bankrupt."}]})), cm.build_user(answer, MESSAGE))
    assert got["points"] == []


@pytest.mark.parametrize("raw", ["", "no json", "[1]", '{"points": "none"}', '{"questions": []}'])
def test_a_reply_without_its_list_is_unusable(raw):
    assert cm.parse(raw) is None


def test_no_point_is_an_answer():
    assert _points()["points"] == [] and cm.parse('{"points": [7]}')["points"][0]["kind"] == ""


@pytest.fixture
def env(monkeypatch, http_mock):
    """Four companies with a stored call, 1 to 3 of them on a watch list; the list of the messages sent."""
    fx.parquet_root()
    monkeypatch.setenv("LITELLM_RC_KEY", "sentinel-gate")
    monkeypatch.setenv("RC_EVREN_BASE", "https://evren.test/v1")
    monkeypatch.setattr(evren, "_sleep", lambda s: None)
    monkeypatch.setattr(questions, "QUESTIONS", {})
    monkeypatch.setattr(reads, "QUESTIONS", questions.QUESTIONS)
    monkeypatch.setattr(earnings_call, "inputs", lambda ciks: ({c: _call() for c in ciks}, {}))
    monkeypatch.setattr(earnings_call, "ask_order", list)
    monkeypatch.setattr(earnings_call, "_tickers_by_cik", lambda tickers: {t[1:]: [t] for t in tickers})
    monkeypatch.setattr(read, "earnings_transcript_calls", lambda: [{"ticker": t} for t in ("A1", "A2", "A3", "A4")])
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: {"A1", "A2", "A3"})
    sent: list = []

    def reply(request):
        sent.append(json.loads(request.content)["messages"][1]["content"])
        return 200, json.dumps({"choices": [{"message": {"content": json.dumps({"questions": [], "points": [SAID]})}}], "usage": {}}).encode(), {}

    http_mock.add("/chat/completions", reply)
    earnings_missed.register_all()
    return sent


def _call() -> questions.Input:
    return questions.Input("ACME:2026Q3", "", None, MESSAGE, messages=(MESSAGE,), hash_text=MESSAGE)


def _store(cik: str, answer: dict = FIRST, input_hash: str | None = None, at: float = 1.0) -> None:
    row = {c: None for c, _ in reads.SCHEMA}
    row.update(question=earnings_call.ID, prompt_version=cr.PROMPT_VERSION, cik=cik, accession="ACME:2026Q3", document="", provider="evren", model="m",
               input_hash=input_hash or earnings_call.EARNINGS_CALL.input_hash(_call()), status="ok", attempts=1, answer=json.dumps(answer), raw="[]",
               fetched_at=at, run_id="r")
    base.upsert_partition([row], reads.SCHEMA, reads.KEY, reads.partition_path(earnings_call.ID))


def test_the_watch_lists_read_calls_are_asked_once_and_only_on_request(env):
    _store("1")
    _store("2", input_hash="another call")
    _store("4")                                                 # read, on no watch list; 3 is listed, not read
    fx.run(reads.NAME)
    assert env == [], "the first pass waits for the request that names it"
    fx.run(reads.NAME, reread=[earnings_missed.ID])
    assert env == [cm.build_user(FIRST, MESSAGE)]
    (row,) = read.sec_reads(["1"], earnings_missed.ID)
    assert [p["point"] for p in row["answer"]["points"]] == [SAID["point"]] and row["accession"] == "ACME:2026Q3"
    (why,) = read.sec_reads(["2", "3", "4"], earnings_missed.ID, statuses=("no_text",))
    assert (why["cik"], why["error"]) == ("2", earnings_second.NOT_READ)

    _store("1", {**FIRST, "cause": []}, at=2.0)                 # a recheck changed the first answer of the same call
    fx.run(reads.NAME, reread=True)
    assert len(env) == 1


def test_without_a_watch_list_nobody_is_asked(env, monkeypatch):
    _store("1")
    monkeypatch.setattr(transcripts, "watch_tickers", set)
    monkeypatch.setattr(earnings_call, "_tickers_by_cik", lambda tickers: pytest.fail("no ticker to look up"))
    assert earnings_missed.scope() == []


def test_the_builder_asks_it_after_the_reading_it_completes():
    ids = list(questions.QUESTIONS)
    assert ids.index(earnings_missed.ID) > ids.index(earnings_call.ID)


@pytest.mark.parametrize("times, loaded", [(reads.LOAD_TRIES - 1, True), (reads.LOAD_TRIES, False)])
def test_a_build_that_meets_the_files_replacement_reads_it_again(env, monkeypatch, times, loaded):
    _store("1")
    real, met = base.with_all, []

    def with_all(con, schema, src):
        if "union_by_name" in src and len(met) < times:         # the build's own read, not the writer's merge
            met.append(src)
            raise duckdb.Error("don't know what type: ")
        return real(con, schema, src)

    monkeypatch.setattr(base, "with_all", with_all)
    row = fx.run(reads.NAME)
    assert len(met) == times and (row["result"] != "failed") is loaded
