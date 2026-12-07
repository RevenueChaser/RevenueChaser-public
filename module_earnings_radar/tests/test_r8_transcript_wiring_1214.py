"""R8 reads the stored earnings call into shadow figures; the text does not vote (#1214, #1868)."""
from __future__ import annotations

from revenuechaser.module_earnings_radar import pipeline, store_reads


def turn(seq, title, content, ticker="MSFT", quarter="2025Q1"):
    return {"ticker": ticker, "quarter": quarter, "seq": seq, "speaker": "Someone", "title": title,
            "content": content, "provider_sentiment": 0.0}


CALL = [turn(0, "Vice President of Investor Relations", "Welcome to the call."),
        turn(1, "CEO", "We delivered a strong quarter and we are confident."),
        turn(2, "Operator", "We will now open the line for questions."),
        turn(3, "Analyst", "How uncertain is the guidance?"),
        turn(4, "CFO", "It is uncertain, it may vary, it could depend on several factors, and the risk may change.")]

FLOW = {"retail_call": 10_000.0, "inst_call": 90_000.0}          # a share well under the fade threshold


def test_the_halves_come_out_of_the_store_as_management_words(monkeypatch):
    from revenuechaser.rcdata import read

    monkeypatch.setattr(read, "earnings_transcript", lambda names, **kw: list(CALL))
    rows, note = store_reads.transcript_halves(["MSFT"])
    assert rows["MSFT"]["prepared"] == "We delivered a strong quarter and we are confident."
    assert "How uncertain is the guidance?" not in rows["MSFT"]["qa"] and "It is uncertain" in rows["MSFT"]["qa"]
    assert rows["MSFT"]["quarter"] == "2025Q1" and rows["MSFT"]["turns"] == 5
    assert rows["MSFT"]["split"] == "analyst" and rows["MSFT"]["boundary"] == 3
    assert note["stored"] is True and "1 of 1 names" in note["label"]


def test_a_call_with_no_analyst_turn_has_no_qa_half_and_says_so(monkeypatch):
    from revenuechaser.rcdata import read

    monkeypatch.setattr(read, "earnings_transcript",
                        lambda names, **kw: [t for t in CALL if t["title"] not in ("Analyst", "Operator")])
    rows, note = store_reads.transcript_halves(["MSFT"])
    assert rows["MSFT"]["qa"] is None
    assert "no Q&A half" in note["label"]


def test_a_store_error_is_not_stored_rather_than_an_exception(monkeypatch):
    from revenuechaser.rcdata import read

    def boom(names, **kw):
        raise RuntimeError("no file")

    monkeypatch.setattr(read, "earnings_transcript", boom)
    rows, note = store_reads.transcript_halves(["MSFT"])
    assert rows == {} and note["stored"] is False
    assert "read failed" in note["label"]


def _halves(monkeypatch):
    from revenuechaser.rcdata import read

    monkeypatch.setattr(read, "earnings_transcript", lambda names, **kw: list(CALL))
    return store_reads.transcript_halves(["MSFT"])[0]["MSFT"]


def test_the_text_does_not_vote_but_is_kept_in_shadow(monkeypatch, lm_lists):
    """#1868: the score is the retail share's alone; the call's rates ride along for the test (#1873, #1874)."""
    halves = _halves(monkeypatch)
    without = pipeline._score_sentiment(FLOW)
    with_text = pipeline._score_sentiment(FLOW, halves)
    assert with_text.score == without.score == 0.0 and with_text.reasons == without.reasons
    shadow = with_text.raw_metrics["text_shadow"]
    assert shadow["tone_delta"] > 0                                # management is the more uncertain in the Q&A
    assert shadow["quarter"] == "2025Q1" and shadow["split"] == "analyst"


def test_no_retail_share_leaves_r8_unavailable_even_with_a_call(monkeypatch, lm_lists):
    r = pipeline._score_sentiment({}, _halves(monkeypatch))
    assert r.available is False and r.score is None
    assert "text_shadow" in r.raw_metrics


def test_without_the_master_dictionary_there_is_no_shadow(monkeypatch):
    r = pipeline._score_sentiment(FLOW, _halves(monkeypatch))
    assert "text_shadow" not in r.raw_metrics and r.score == 0.0


def test_a_name_with_no_stored_call_scores_exactly_as_before():
    assert pipeline._score_sentiment(FLOW, None).score == pipeline._score_sentiment(FLOW).score == 0.0
    hot = {"retail_call": 90_000.0, "inst_call": 10_000.0}        # share over the fade threshold
    assert pipeline._score_sentiment(hot, None).score == 20.0


# ── #1872: the call must be the last reported quarter's; the one before gives the QoQ figure ──────────────────

PREV = [turn(0, "CEO", "A strong quarter, we are confident.", quarter="2024Q4"),
        turn(1, "Analyst", "Any risk?", quarter="2024Q4"),
        turn(2, "CFO", "Very little; demand is strong.", quarter="2024Q4")]


def _calls(monkeypatch, latest, previous=None):
    from revenuechaser.rcdata import read

    def transcripts(names, quarter=None, **kw):
        return list(PREV) if quarter == "2024Q4" else list(CALL)
    monkeypatch.setattr(read, "earnings_transcript", transcripts)
    monkeypatch.setattr(read, "fiscal_calendar", lambda names, **kw: [
        {"ticker": "MSFT", "latest_label": latest, "previous_label": previous}])


def test_a_stored_call_that_is_not_the_last_reported_quarter_is_left_out_and_counted(monkeypatch):
    """avo, 7 Dec 2026 11:00 Amsterdam: "dogru quarteri sectigimizden nasil emin oluyoruz ?" -- Alpha Vantage's
    own label of the last reported quarter (``fiscal_calendar``) must be the stored call's."""
    _calls(monkeypatch, latest="2025Q2")
    rows, note = store_reads.transcript_halves(["MSFT"])
    assert rows == {} and "1 not the last reported quarter" in note["label"]


def test_the_right_quarter_is_served_checked_and_the_call_before_comes_along(monkeypatch):
    _calls(monkeypatch, latest="2025Q1", previous="2024Q4")
    rows, note = store_reads.transcript_halves(["MSFT"])
    assert rows["MSFT"]["checked"] is True and rows["MSFT"]["prev"]["quarter"] == "2024Q4"
    assert rows["MSFT"]["prev"]["prepared"] == "A strong quarter, we are confident."


def test_without_a_fiscal_calendar_row_the_call_is_served_unchecked(monkeypatch):
    from revenuechaser.rcdata import read
    monkeypatch.setattr(read, "earnings_transcript", lambda names, **kw: list(CALL))
    monkeypatch.setattr(read, "fiscal_calendar", lambda names, **kw: [])
    rows, note = store_reads.transcript_halves(["MSFT"])
    assert rows["MSFT"]["checked"] is False and "1 not checked" in note["label"]


def test_the_shadow_carries_the_quarter_on_quarter_change_of_the_tone_delta(monkeypatch, lm_lists):
    _calls(monkeypatch, latest="2025Q1", previous="2024Q4")
    halves = store_reads.transcript_halves(["MSFT"])[0]["MSFT"]
    shadow = pipeline._score_sentiment(FLOW, halves).raw_metrics["text_shadow"]
    assert shadow["prev_quarter"] == "2024Q4" and shadow["checked"] is True
    assert shadow["tone_delta_qoq"] == round(shadow["tone_delta"] - shadow["prev_tone_delta"], 4)
    assert pipeline._score_sentiment(FLOW, halves).score == 0.0          # still shadow: the text does not vote
