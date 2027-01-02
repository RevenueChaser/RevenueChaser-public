"""The earnings call card under "News for one stock" (#1915): audited prompts only, every item cited, ranges whole."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.core.gics_map import GicsPath
from revenuechaser.module_news import call_card


def _answer(**fields):
    base = {"guide": [], "guide_direction": {"value": "", "source": "", "quote": ""}, "not_in_guide": [],
            "one_offs": [], "segment_kpis": [], "unanswered": [], "analyst_figures": [], "management_change": [],
            "capital_actions": [], "reported": [], "reconciliation": [], "promises": [], "promise_status": [],
            "checked": {"kept": 3, "dropped": 1, "release": True}}
    return {**base, **fields}


@pytest.fixture
def store(monkeypatch):
    """A fake store: ``reads[cik]`` is the newest read row, ``calls`` the stored calls, ``spine`` the industries."""
    from revenuechaser.core import universe
    from revenuechaser.rcdata import read
    s = {"ciks": {"ACME": "1", "PEER": "2", "OTHR": "3"}, "reads": {}, "second": {}, "calls": ["ACME", "PEER", "OTHR"],
         "spine": {"ACME": GicsPath("Technology", "Software"), "PEER": GicsPath("Technology", "Software"),
                   "OTHR": GicsPath("Energy", "Oil")}}
    monkeypatch.setattr(read, "fundamental_companies",
                        lambda ts: [{"ticker": t, "cik": s["ciks"][t]} for t in ts if t in s["ciks"]])
    monkeypatch.setattr(read, "sec_reads", lambda ciks, q: [rows[c] for c in ciks if c in rows] if
                        (rows := {"earnings.call": s["reads"], "earnings.call_second": s["second"]}.get(q)) else [])
    monkeypatch.setattr(read, "earnings_transcript_calls", lambda: [{"ticker": t} for t in s["calls"]])
    monkeypatch.setattr(read, "fiscal_calendar", lambda ts: [s["calendar"]] if "calendar" in s else [])
    monkeypatch.setattr(read, "earnings_report_history", lambda cik: s.get("reported", []))
    monkeypatch.setattr(read, "earnings_transcript", lambda ts, quarter=None: s.get("turns", []))
    monkeypatch.setattr(read, "form_release", lambda ciks: s.get("release", []))
    monkeypatch.setattr(universe, "spine_gics", lambda ts: {t: s["spine"][t] for t in ts if t in s["spine"]})
    return s


def _flat(b) -> str:
    """Every text of the card's blocks, joined (what the page would draw)."""
    if isinstance(b, dict):
        return " ".join(_flat(v) for v in b.values())
    if isinstance(b, list):
        return " ".join(_flat(v) for v in b)
    return str(b)


def _page(ticker="ACME"):
    return _flat(call_card.blocks(call_card.card(ticker)))


def _row(cik, answer, version="earnings.call-2", acc="ACME:2026Q3+0000000001-26-000001"):
    return {"cik": cik, "accession": acc, "prompt_version": version, "answer": answer}


def test_a_name_with_no_read_shows_no_card(store):
    c = call_card.card("acme")
    assert c == {"ticker": "ACME", "state": "none"} and call_card.blocks(c) is None


def test_a_read_under_an_unaudited_prompt_shows_only_a_note(store):
    store["reads"]["1"] = _row("1", _answer(guide=[{"metric": "Revenue", "period": "FY2026", "low": 1, "high": 2,
                                                     "unit": "USD billion", "source": "R1", "quote": "1 to 2"}]),
                               version="earnings.call-9")
    c = call_card.card("ACME")
    page = _flat(call_card.blocks(c))
    assert c["state"] == "not_audited" and "waiting for its audit" in page and "Revenue" not in page


def test_the_parts_whose_labels_failed_the_audit_are_not_shown(store):
    """#2273 item 4: call-4 is shown without its analyst figures, capital actions and one-offs, and says so."""
    answer = _answer(
        segment_kpis=[{"name": "Cloud revenue", "value": 5, "unit": "USD billion", "source": "R1", "quote": "5"}],
        analyst_figures=[{"figure": "Street margin", "value": 9, "unit": "%", "source": "T7", "quote": "9%"}],
        capital_actions=[{"item": "Credit facility", "kind": "debt", "amount": 1, "source": "T2", "quote": "1"}],
        one_offs=[{"item": "Tariff refund", "amount": 12, "source": "T4", "quote": "12"}],
        dropped=[{"field": "one_offs", "index": 1, "why": "quote"}, {"field": "guide", "index": 0, "why": "quote"},
                 {"field": "one_offs", "index": 12, "why": "over MAX_ITEMS"}],      # cut, not unsupported (#2780)
        checked={"kept": 4, "dropped": 2, "release": True})
    for version, hidden in (("earnings.call-4", True), ("earnings.call-2", False)):
        store["reads"]["1"] = _row("1", answer, version=version)
        page = _page()
        assert "Cloud revenue" in page
        for text in ("Street margin", "Credit facility", "Tariff refund"):
            assert (text not in page) is hidden
        assert ("one-offs of this read are not shown" in page) is hidden
        assert f"{1 if hidden else 4} items, each checked" in page
        assert f"{1 if hidden else 2} the text did not support" in page


def test_the_foot_counts_only_the_rows_the_card_draws(store):
    """#2790 point 4: the reported figures and the reconciliation are stored, but no section draws them."""
    store["reads"]["1"] = _row("1", _answer(
        segment_kpis=[{"name": "Cloud revenue", "value": 5, "unit": "USD billion", "source": "R1", "quote": "5"}],
        reported=[{"item": "revenue", "value": 7, "source": "R1", "quote": "7"}],
        reconciliation=[{"item": "tax", "value": 2, "source": "R9", "quote": "2"}],
        dropped=[{"field": "reconciliation", "index": 1, "why": "quote"}, {"field": "guide", "index": 0, "why": "quote"}],
        checked={"kept": 3, "dropped": 2, "release": True}))
    assert "1 items, each checked against its source; 1 the text did not support" in _page()


def test_the_questions_stand_on_the_card_with_the_speaker(store, monkeypatch):
    """#2719: ``-5``; a read of its own shape, and what no page shows stays out (every part shown, whatever the audit hides)."""
    monkeypatch.setattr(call_card, "SECOND_LOOK", {})
    monkeypatch.setattr(call_card, "NEW_MARK_HIDDEN", frozenset())
    monkeypatch.setattr(call_card, "AUDITED", frozenset({"earnings.call-5"}))
    row = {"source": "T3", "quote": "words", "speaker": "Ann Lee", "role": "management"}
    answer = {"guide": [], "guide_direction": {"value": "none"}, "checked": {"kept": 9, "dropped": 0},
              "key_numbers": [{**row, "name": "Revenue", "value": 40, "unit": "USD million", "change": -8,
                               "change_unit": "%", "period": "full_year"},
                              {**row, "name": "Orders", "value": None, "unit": "", "change": 5, "change_unit": "%",
                               "period": "quarter"},
                              {**row, "name": "EPS", "value": 0.77, "unit": "USD", "change": None, "prior": 0.68,
                               "period": "quarter"}],
              "cause": [{**row, "subject": "Demand", "direction": "down", "reason": "fewer stores"}],
              "risks": [{**row, "risk": "A tariff", "new": True}],
              "tone_prepared": {"value": "stronger", "quotes": [{**row, "quote": "Tonewords"}]}}
    store["reads"]["1"] = _row("1", answer, version="earnings.call-5")
    b = call_card.blocks(call_card.card("ACME"))
    shown = {s["title"]: [([p["t"] for p in r["parts"]], [t["t"] for t in r["tags"]]) for r in s["rows"]]
             for s in b["sections"]}
    assert shown == {
        "Main numbers": [(["Revenue", "40 USD million", "−8 % vs last year"], ["full year"]),
                         (["Orders", "+5 % vs last year"], []), (["EPS", "0.77 USD", "0.68 USD a year ago"], [])],
        "Why": [(["Demand", "fewer stores"], ["down"])], "Risks": [(["A tariff"], ["new"])]}
    assert b["sections"][0]["rows"][0]["cites"][0]["quote"] == "Ann Lee: “words”"
    assert "Tonewords" not in _flat(b) and b["foot"].startswith("5 items, each checked")


def test_what_missed_its_line_in_the_audit_of_a_5_read_is_not_shown(store):
    """#2719: the direction, the reasons, half-answered questions and the "new" mark (audits of 26 and 27 Dec 2026): the card
    and the note on peers leave them out and the foot says so."""
    asked = {"label": "no_number", "question_source": "T7", "question_quote": "How much?", "answer_source": "T8", "answer_quote": "Later."}
    answer = _answer(guide_direction={"value": "cut", "source": "R1", "quote": "lowers"},
                     cause=[{"subject": "Demand", "reason": "fewer stores", "direction": "down", "source": "T3", "quote": "fewer stores"}],
                     risks=[{"risk": "A tariff", "new": True, "source": "T3", "quote": "a tariff"}],
                     unanswered=[{**asked, "topic": "Open one", "settled": "no"}, {**asked, "topic": "Half one", "settled": "partly"},
                                 {**asked, "topic": "Unmarked one"}])
    for version, hidden in (("earnings.call-5", True), ("earnings.call-2", False)):
        store["reads"] = {"1": _row("1", answer, version=version), "2": _row("2", answer, version=version, acc="PEER:2026Q3")}
        c = call_card.card("ACME")
        page = _flat(call_card.blocks(c))
        assert "Open one" in page and "A tariff" in page
        assert [t in page for t in ("Half one", "Unmarked one", "Cut", "Demand", " new ")] == [not hidden] * 5
        assert (c["peers"] == []) is hidden
        assert ("The guide's direction, reasons, half-answered questions and the \"new\" mark of a risk of this read are not shown" in page) is hidden


def test_a_reason_and_the_direction_of_a_5_read_stand_as_the_second_look_left_them(store, monkeypatch):
    """#2719: only a confirmed reason and an agreed direction are shown, on the card and in the note on peers."""
    monkeypatch.setattr(call_card, "AUDITED_SECOND", frozenset({("second-1", "m")}))
    causes = [{"subject": s, "reason": f"{s} why", "direction": "up", "source": "T3", "quote": f"{s} said"} for s in ("Sales", "Costs")]
    answer = _answer(guide_direction={"value": "cut", "source": "R1", "quote": "lowers"}, cause=causes,
                     checked={"kept": 3, "dropped": 1, "release": True})
    acc = "ACME:2026Q3+0000000001-26-000001"
    look = {"cik": "1", "accession": acc, "prompt_version": "second-1", "model": "m", "answer": {"direction": "cut", "reasons": [
        {"subject": "Sales up", "reason": "Sales why", "quote": "Sales said", "verdict": "says_why"},
        {"subject": "Costs up", "reason": "Costs why", "quote": "Costs said", "verdict": "split"}]}}
    store["reads"] = {"1": _row("1", answer, version="earnings.call-5"), "2": _row("2", answer, version="earnings.call-5", acc="PEER:2026Q3")}
    store["second"] = {"1": look, "2": {**look, "cik": "2", "accession": "PEER:2026Q3"}}
    c = call_card.card("ACME")
    page = _flat(call_card.blocks(c))
    assert ("Sales why" in page, "Costs why" in page, "Cut" in page) == (True, False, True)
    assert "2 the text did not support" in page and "reasons" not in page and [p["direction"] for p in c["peers"]] == ["cut"]
    # another direction in either reading: none is shown; a look at another call or by a model not tried counts as none
    store["second"] = {"1": {**look, "answer": {**look["answer"], "direction": "raise"}}}
    page = _page()
    assert "Sales why" in page and "Cut" not in page and "Raised" not in page and "The guide's direction, half" in page
    for other in ({"accession": "ACME:2026Q2"}, {"model": "n"}, {"prompt_version": "second-0"}):
        store["second"] = {"1": {**look, **other}}
        page = _page()
        assert "Sales why" not in page and "Cut" not in page and "The guide's direction, reasons" in page


def test_items_on_another_role_can_be_hidden(store, monkeypatch):
    monkeypatch.setattr(call_card, "AUDITED", frozenset({"earnings.call-5"}))
    row = {"source": "T3", "quote": "words", "speaker": "Ann Lee", "role": "analyst"}
    store["reads"]["1"] = _row("1", {"guide": [], "risks": [{**row, "risk": "Own words"},
                                                             {**row, "risk": "Other role", "role_read": "management"}]},
                               version="earnings.call-5")
    for show, risks in ((True, ["Own words", "Other role"]), (False, ["Own words"])):
        monkeypatch.setattr(call_card, "SHOW_ROLE_DIFFERS", show)
        b = call_card.blocks(call_card.card("ACME"))
        assert [p["t"] for s in b["sections"] for r in s["rows"] for p in r["parts"]] == risks


def test_an_audited_read_shows_its_items_with_their_quotes(store):
    store["reads"]["1"] = _row("1", _answer(
        guide=[{"metric": "Revenue", "period": "FY2026", "low": 4.1, "high": 4.3, "unit": "USD billion",
                "basis": "gaap", "source": "R2", "quote": "revenue of $4.1 billion to $4.3 billion",
                "in_release": True}],
        guide_direction={"value": "raise", "source": "R1", "quote": "raises its full-year outlook"}))
    c = call_card.card("ACME")
    b = call_card.blocks(c)
    assert c["state"] == "shown" and c["quarter"] == "2026Q3" and b["title"] == "Earnings call 2026Q3"
    assert b["tags"] == [{"t": "Raised", "c": "dir"}]
    row = b["sections"][0]["rows"][0]
    assert [p["t"] for p in row["parts"]] == ["Revenue", "FY2026", "4.1–4.3 USD billion"]
    assert row["cites"] == [{"src": "R2", "quote": "revenue of $4.1 billion to $4.3 billion", "kind": "release"}]


@pytest.mark.parametrize("newest, day, title, tags", [
    ("2026Q3", date(2026, 11, 5), "Earnings call 2026Q3 · 5 Nov 2026", ["Raised"]),
    ("2026Q4", date(2027, 2, 4), "Earnings call 2026Q3 · 4 Nov 2026", ["Raised"]),
    ("2027Q1", date(2027, 5, 6), "Earnings call 2026Q3 · 4 Nov 2026", ["older call", "Raised"]),
    ("2027Q3", date(2027, 11, 4), "Earnings call 2026Q3 · 4 Nov 2026", ["older call", "Raised"]),
])
def test_the_title_dates_the_call_and_an_old_one_says_so(store, newest, day, title, tags):
    """#3007: OXM's call of four quarters before stood as the current one, with no date."""
    store["calendar"] = {"fiscal_year_end_month": 12, "latest_report_date": day, "latest_label": newest}
    store["reported"] = [{"period_end": date(2026, 6, 30), "report_date": date(2026, 8, 5)},
                         {"period_end": date(2026, 9, 30), "report_date": date(2026, 11, 4)}]
    store["reads"]["1"] = _row("1", _answer(guide_direction={"value": "raise", "source": "R1", "quote": "raises"}))
    b = call_card.blocks(call_card.card("ACME"))
    assert (b["title"], [g["t"] for g in b["tags"]]) == (title, tags)


def test_a_year_end_in_the_first_days_of_february_still_dates_the_call_3198(store):
    """OXM and VNCE: the calendar's month is 2, the stored quarters end on 31 October and 31 July, and the card had no date."""
    store["calendar"] = {"fiscal_year_end_month": 2, "latest_report_date": date(2026, 12, 9), "latest_label": "2027Q3"}
    store["reported"] = [{"period_end": None, "report_date": date(2026, 3, 1)},
                         {"period_end": date(2026, 4, 30), "report_date": date(2026, 6, 10)},
                         {"period_end": date(2026, 7, 31), "report_date": date(2026, 9, 9)}]
    store["reads"]["1"] = _row("1", _answer(guide_direction={"value": "raise", "source": "R1", "quote": "raises"}),
                               acc="ACME:2027Q2")
    assert call_card.blocks(call_card.card("ACME"))["title"] == "Earnings call 2027Q2 · 9 Sep 2026"


def test_the_newest_call_stored_under_the_companys_own_quarter_is_not_an_older_one_2719(store):
    """LULU's call of 8 Dec 2026 is stored as 2026Q3 and the calendar calls that quarter 2027Q3; AEO's 2026Q3 is a year old."""
    store["calendar"] = {"fiscal_year_end_month": 1, "latest_report_date": date(2026, 12, 8), "latest_label": "2027Q3"}
    store["reported"] = [{"period_end": date(2025, 10, 31), "report_date": date(2025, 12, 3)}]
    store["release"] = [{"filing_date": date(2026, 12, 8), "text": "ACME Reports Third Quarter Fiscal 2026 Results"}]
    store["reads"]["1"] = _row("1", _answer(guide_direction={"value": "raise", "source": "R1", "quote": "raises"}))
    for opening, title, tags in (
            ("Welcome to our third quarter fiscal 2026 call.", "Earnings call 2026Q3 · 8 Dec 2026", ["Raised"]),
            ("Welcome to our third quarter 2025 call.", "Earnings call 2026Q3 · 3 Dec 2025", ["older call", "Raised"]),
            ("We open stores in the first quarter 2027.", "Earnings call 2026Q3", ["Raised"])):          # it cannot be told: no date
        store["turns"] = [{"quarter": "2026Q3", "content": opening}]
        b = call_card.blocks(call_card.card("ACME"))
        assert (b["title"], [g["t"] for g in b["tags"]]) == (title, tags)


def test_a_call_of_one_of_two_older_quarters_is_an_older_call_without_a_date_2719(store):
    store["calendar"] = {"fiscal_year_end_month": 9, "latest_report_date": date(2026, 11, 5), "latest_label": "2026Q4",
                         "latest_period_end": date(2026, 9, 30)}
    store["reported"] = [{"period_end": date(2025, 9, 30), "report_date": date(2025, 11, 6)}]
    store["turns"] = [{"quarter": "2025Q4", "content": "We look to the first quarter 2026."}]
    store["release"] = [{"filing_date": date(2026, 11, 5), "text": "ACME Reports Third Quarter 2026 Results"}]
    store["reads"]["1"] = _row("1", _answer(), acc="ACME:2025Q4")
    b = call_card.blocks(call_card.card("ACME"))
    assert b["title"] == "Earnings call 2025Q4" and [g["t"] for g in b["tags"]][:1] == ["older call"]


def test_stored_text_reaches_the_page_as_plain_text(store):
    """The card is text runs the page draws with textContent: nothing in it is HTML to parse."""
    store["reads"]["1"] = _row("1", _answer(not_in_guide=[{"item": "<script>x</script>", "source": "T3",
                                                          "quote": "a <b> quote"}]))
    row = call_card.blocks(call_card.card("ACME"))["sections"][0]["rows"][0]
    assert row["parts"][0]["t"] == "<script>x</script>" and row["cites"][0]["quote"] == "a <b> quote"
    assert "innerHTML" not in call_card.JS and "textContent" in call_card.JS


@pytest.mark.parametrize("item, shown, worded", [
    ({"low": 4.1, "high": 4.3, "unit": "USD billion"}, "4.1–4.3 USD billion", False),
    ({"low": 5, "high": 5, "unit": "%", "quote": "about 5%"}, "5 %", False),
    # one end of a range kept as the whole: the quote's words, never the one number (the audit's wrong numbers)
    ({"low": 5, "high": 5, "unit": "%", "quote": "5% to 7%"}, "5% to 7%", True),
    # a mark stored before #2363 is not read: the quote decides, so an old answer follows today's rule
    ({"low": 18, "high": 18, "unit": "USD billion", "range_in_quote": True, "quote": "grow 77% to $18 billion"},
     "18 USD billion", False),
    ({"low": 1, "high": 1, "unit": "USD billion", "spread": 5, "spread_unit": "%"}, "1 USD billion ± 5 %", False),
    ({"low": None, "high": None, "words": "mid- to high-6%", "quote": "mid- to high-6% growth"},
     "mid- to high-6%", True),
    ({"low": 5, "high": None, "unit": "%", "quote": "at least 5% growth"}, "at least 5 %", False),
    ({"low": None, "high": 500, "unit": "USD million", "quote": "below $500 million"}, "up to 500 USD million", False),
    # a figure the words leave open to one side is no plain figure
    ({"low": 2, "high": 2, "unit": "GW", "quote": "provide up to 2 gigawatts of capacity"}, "provide up to 2 gigawatts of capacity", True),
    ({"low": -20, "high": -20, "unit": "%", "quote": "a decline of greater than 20%"}, "a decline of greater than 20%", True),
    # a denied bound: only the words know which side is open
    ({"low": 2, "high": None, "unit": "USD billion", "quote": "will not exceed $2 billion"}, "will not exceed $2 billion", True),
])
def test_a_guide_range_stays_whole(item, shown, worded):
    assert call_card.guide_value(item) == (shown, worded)


def test_a_kpi_change_shows_its_sign_and_a_level_does_not(store):
    """The audit of 25 Dec 2026: a decline stood on the card as a bare figure, and "rose by $5.6 million" as the level."""
    cases = [
        (26, "%", "In Asia, revenue declined 26% for the quarter.", "−26 %"),
        (50, "%", "we reduced revenue from the old line by nearly 50% in the quarter", "−50 %"),
        (5.6, "USD million", "our service gross loss rose by $5.6 million due to demand", "+5.6 USD million"),
        (0.55, "USD", "Tangible book value growth of $0.55 per share to $45.65", "+0.55 USD"),
        # levels, and wordings that may be one
        (1466, "USD million", "EBITDA increased 11.2% to $1,466 million", "1,466 USD million"),
        (22.1, "USD million", "interest was lower at $22.1 million", "22.1 USD million"),
        (20, "%", "a lower margin of 20%", "20 %"),
        (6.6, "USD million", "growth driven by $6.6 million of new revenue", "6.6 USD million"),
        (5, "%", "sales rose 15% on 5% more stores", "5 %"),
        (-5.7, "%", "comparable sales were down 5.7%", "-5.7 %"),
    ]
    store["reads"]["1"] = _row("1", _answer(segment_kpis=[
        {"name": "KPI", "value": value, "unit": unit, "direction": "stated", "source": "T2", "quote": quote}
        for value, unit, quote, _ in cases]))
    rows = call_card.blocks(call_card.card("ACME"))["sections"][0]["rows"]
    assert [row["parts"][1]["t"] for row in rows] == [shown for *_, shown in cases]


def test_a_kpi_change_is_seen_in_every_wording_of_it():
    """#2889: "a 68% increase in" stood on the card without its sign, and "made up 77%" stood with one."""
    for value, quote, sign in (
            (68, "driven by a nearly 68% increase in our cloud business", "+"), (7.1, "7.1% net sales growth", "+"),
            (12, "12% higher than last year", "+"), (9, "prices were 9% lower versus the prior year", "−"),
            (17.4, "a 17.4% decrease in comparable sales", "−"), (100.4, "income climbed 100.4% to $43 million", "+"),
            (2.5, "an increase in same-store sales of 2.5%", "+"), (14, "a reduction in cash costs of 14%", "−"),
            (5, "a decline of 4% on a reported basis and 5% on a currency-neutral basis", "−"),
            (9, "Industry and Aviation, which grew 24% and 9%, respectively", "+"),
            # levels
            (77, "own brands made up 77% of deliveries", ""), (36, "they make up approximately 36% of the total", ""),
            (15.3, "a 15.3% operating margin, a 20 basis point increase", ""), (20, "20% margin on lower sales", ""),
            (34, "sales grew 8% and 34% of them came from new stores", ""), (10, "stayed at 10% with higher sales", ""),
            (26.7, "gross margin of 26.7%, improving 60 basis points", ""),
            # #3512: two moves that differ before the figure
            (5, "Revenue rose and then fell by 5%.", ""), (100, "the decline improved by 100 basis points", ""),
            (5, "sales grew and volumes rose by 5%", "+"), (5, "sales rose and then contracted sharply by 5%", ""),
            (5, "the growth rate declined by 5%", ""),
            # a word of a move that only names what moved
            (15, "We grew contracted revenue by 15%.", "+"), (10, "We reduced start-up costs by 10%.", "−"),
            (20, "We reduced growth CapEx by 20%.", "−"), (20, "We reduced our growth CapEx by 20%.", "−"),
            (15, "an increase in contracted revenue of 15%", "+"),
            # the same words as a second move
            (5, "sales rose and then contracted again by 5%", ""), (5, "Orders rose but sales contracted this quarter by 5%", ""),
            (5, "Revenue grew while backlog contracted year over year by 5%", ""), (5, "Costs fell and growth accelerated by 5%", ""),
            # #3158: the word after the figure is not its move, or turns it round
            (12, "a 12% recovery after a decline", ""), (12, "a 12% recovery despite a decline", ""),
            (12, "a 12% recovery following a decline", ""), (5, "5% negative growth", ""), (5, "5% slower growth", ""),
            (5, "5% weaker growth", ""), (5, "5% less growth", ""), (5, "5% no growth", ""), (5, "5% not growth", ""),
            *((5, f"5% growth {word} in the quarter", "") for word in ("slowed", "slowing", "fell", "declined", "dropped")),
            *((34, f"sales grew 8% and 34% {word} from new stores", "") for word in ("came", "coming", "was", "were")),
            (5, "sales fell 8% and 5% growth slowed", ""), (5, "sales fell 8% and 5% slower growth abroad", ""),
            (5, "sales fell 8% and 5% core net sales growth slowed", ""), (5, "sales fell 8% and 5% no increase", ""),
            (5, "sales fell 8% and 5% less-than-truckload freight", "−"), (5, "sales fell 8% in the US and 5% for growth brands", "−"),
            (10, "a 10% after-tax earnings increase", "+"), (5, "sales fell 8% and 5% in growth markets", "−")):
        assert call_card.change_sign({"value": value, "quote": quote}) == sign, quote


def test_a_kpi_direction_needs_its_comparison():
    assert call_card.kpi_direction({"direction": "beat", "compared": True}) == "beat"
    assert call_card.kpi_direction({"direction": "beat", "compared": False}) == ""
    assert call_card.kpi_direction({"direction": "up"}) == ""              # an older answer: no comparison known


def test_call_only_and_conflict_guides_are_flagged(store):
    store["reads"]["1"] = _row("1", _answer(guide=[
        {"metric": "EPS", "period": "Q4", "low": 1.1, "high": 1.2, "unit": "USD", "source": "T5",
         "quote": "1.10 to 1.20", "in_release": False, "release_conflict": True}]))
    page = _page()
    assert "call only" in page and "release says otherwise" in page


def test_unanswered_questions_carry_their_label_and_both_quotes(store):
    store["reads"]["1"] = _row("1", _answer(unanswered=[
        {"topic": "Margin in 2027", "label": "deflected", "question_source": "T8", "question_quote": "what margin",
         "answer_source": "T9", "answer_quote": "we will not guide"}]))
    page = _page()
    assert "deflected" in page and "what margin" in page and "we will not guide" in page


def test_a_promise_names_its_date_once_and_with_one_preposition():
    def shown(due: str, promise: str = "Open") -> list[str]:
        return [p["t"] for p in call_card._promise_rows({"promises": [{"promise": promise, "due": due}]})[0]["parts"]][1:]
    assert [shown(due) for due in ("June 2027", "by the end of 2028", "in the next few months", "next year", "soon", "from Q2")] == [
        ["by June 2027"], ["by the end of 2028"], ["in the next few months"], ["by next year"], ["soon"], ["from Q2"]]
    assert shown("next year", "We will add 2 million seats next year.") == []
    assert shown("May", "We may open it.") == ["by May"]


def test_the_second_look_that_passed_is_the_one_the_store_asks():
    from revenuechaser.core import llm_jobs
    from revenuechaser.rcdata import call_second
    assert {(call_second.PROMPT_VERSION, llm_jobs.JOBS["sec_reads.earnings.call"].model)} == call_card.AUDITED_SECOND


def test_a_text_cut_at_the_limit_ends_after_a_whole_word():
    full = "word " * 39 + "words"
    assert len(full) == 200
    rows = call_card._cause_rows({"cause": [{"subject": "Sales", "reason": full}, {"subject": "Costs", "reason": "a plant"}]})
    assert rows[0]["parts"][1]["t"].endswith("word …") and rows[1]["parts"][1]["t"] == "a plant"


def test_what_the_guide_leaves_out_is_cut_after_a_whole_word_too():
    full = "word " * 39 + "words"
    left, short = call_card._simple({"not_in_guide": [{"item": full}, {"item": "a merger"}]}, "not_in_guide", "item")
    assert left["parts"][0]["t"].endswith("word …") and short["parts"][0]["t"] == "a merger"


def test_peers_are_a_note_of_the_same_industry_only(store):
    store["reads"]["1"] = _row("1", _answer())
    store["reads"]["2"] = _row("2", _answer(guide_direction={"value": "cut", "source": "R1", "quote": "lowers"}),
                               acc="PEER:2026Q3")
    store["reads"]["3"] = _row("3", _answer(guide_direction={"value": "raise", "source": "R1", "quote": "raises"}),
                               acc="OTHR:2026Q3")
    c = call_card.card("ACME")
    assert c["peers"] == [{"ticker": "PEER", "quarter": "2026Q3", "direction": "cut"}]
    assert "a note only: PEER cut (2026Q3)" in call_card.blocks(c)["peer"]


def test_no_guide_is_not_said_of_a_company_with_a_guide(store):
    """#2816: LEN's card said "No guide" above its guide rows, and a peer's card would have repeated it."""
    guide = [{"metric": "Gross margin", "period": "Q1 2027", "low": 17, "high": 17, "unit": "%", "source": "T2",
              "quote": "about 17%"}]
    none = {"value": "none", "source": "", "quote": ""}
    store["reads"]["1"] = _row("1", _answer(guide=guide, guide_direction=none))
    store["reads"]["2"] = _row("2", _answer(guide=guide, guide_direction=none), acc="PEER:2026Q3")
    c = call_card.card("ACME")
    assert c["peers"] == [] and "Gross margin" in _page() and "No guide" not in _page()
    store["reads"]["1"] = _row("1", _answer(guide_direction=none))
    assert "No guide" in _page(), "a company without a guide still says so"


def test_no_guide_is_not_said_when_the_check_dropped_the_guide(store):
    """A guide the model read and the check dropped leaves it unknown whether there is one (PR 2820's review)."""
    none = {"value": "none", "source": "", "quote": ""}
    dropped = [{"field": "guide", "index": 0, "why": "quote not in its source"}]
    store["reads"]["1"] = _row("1", _answer(guide_direction=none, dropped=dropped))
    store["reads"]["2"] = _row("2", _answer(guide_direction=none, dropped=dropped), acc="PEER:2026Q3")
    assert call_card.card("ACME")["peers"] == [] and "No guide" not in _page()


def test_a_peer_read_under_an_unaudited_prompt_is_left_out(store):
    store["reads"]["1"] = _row("1", _answer())
    store["reads"]["2"] = _row("2", _answer(guide_direction={"value": "cut", "source": "R1", "quote": "lowers"}),
                               version="earnings.call-9", acc="PEER:2026Q3")
    assert call_card.card("ACME")["peers"] == []


def test_the_route_answers_the_card(store):
    from revenuechaser.app import dashboard
    from revenuechaser.core.tests.panel_client import panel_test_client
    dashboard.app.config["TESTING"] = True
    store["reads"]["1"] = _row("1", _answer(one_offs=[{"item": "Tariff refund", "amount": 12, "unit": "USD million",
                                                       "source": "T4", "quote": "a $12 million tariff refund"}]))
    client = panel_test_client(dashboard.app)
    got = client.get("/api/news/call/acme").get_json()
    assert got["ok"] and got["state"] == "shown" and "Tariff refund" in _flat(got["card"])
    assert client.get("/api/news/call/a$b").status_code == 400


def test_the_page_loads_the_card_under_the_ticker_box():
    from revenuechaser.module_news import report
    assert 'id="tq-call"' in report._ticker_box()
    assert "fetch('/api/news/call/'" in report._TQ_JS and "ccDraw(box, d.card)" in report._TQ_JS
    assert "function ccDraw" in report.render_html.__globals__["call_card"].JS
