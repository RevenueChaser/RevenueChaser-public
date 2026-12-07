"""The provider transcript's prepared / Q&A boundary and its management-only halves (#1214, #1868).

Shaped on the measured answer: `transcript` is a list of turns with `speaker`, `title`, `content`, `sentiment`; the
boundary is the first analyst turn or the operator's hand-over to the questions, and only management's words count.
"""
from revenuechaser.module_earnings_radar.rules import transcript_split


def turn(title, content, speaker="Someone", sentiment=0.0):
    return {"speaker": speaker, "title": title, "content": content, "sentiment": sentiment}


MEASURED_ORDER = [
    turn("Operator", "Good morning. After the remarks there will be a question-and-answer session."),
    turn("Vice President of Investor Relations", "This call contains forward-looking statements. Welcome."),
    turn("CEO", "We delivered a strong quarter."),
    turn("CFO", "Revenue grew and margins held. Our forward-looking statements are in the release."),
    turn("Operator", "We will now open the line for questions."),
    turn("Analyst", "Can you unpack the guidance assumption? It could be uncertain."),
    turn("CEO", "It assumes no change in pricing."),
]


def halves(turns):
    return transcript_split.management_halves(turns)


def test_only_management_words_are_kept_on_either_side():
    prepared, qa, meta = halves(MEASURED_ORDER)
    assert "We delivered a strong quarter." in prepared and "Revenue grew and margins held." in prepared
    assert qa == "It assumes no change in pricing."               # the analyst's "could be uncertain" is not management's
    assert "Welcome" not in prepared and "open the line" not in prepared
    assert meta == {"boundary": 5, "split": "analyst", "turns": 7}


def test_safe_harbor_sentences_are_dropped_and_the_rest_of_the_turn_kept():
    prepared, _, _ = halves(MEASURED_ORDER)
    assert "forward-looking" not in prepared


def test_the_operators_opening_agenda_is_not_the_hand_over():
    """AAP, 7 Dec 2026: the first operator turn names the Q&A session; only a hand-over after management spoke counts."""
    _, _, meta = halves(MEASURED_ORDER)
    assert meta["boundary"] == 5


def test_a_moderator_read_call_splits_at_the_hand_over():
    """ODC, 7 Dec 2026: no analyst title at all; the moderator reads the questions."""
    turns = [turn("Chairman and CEO", "A record year."), turn("Moderator", "Let us take our first question."),
             turn("Chairman and CEO", "Margins may soften.")]
    prepared, qa, meta = halves(turns)
    assert (prepared, qa) == ("A record year.", "Margins may soften.")
    assert meta["split"] == "cue" and meta["boundary"] == 2


def test_a_call_with_no_boundary_has_no_qa_half():
    turns = [t for t in MEASURED_ORDER if t["title"] not in ("Analyst", "Operator")]
    prepared, qa, meta = halves(turns)
    assert prepared is not None and qa is None and meta["split"] == "none"


def test_a_qa_only_call_has_no_prepared_half():
    """CPB, 7 Dec 2026: the prepared remarks were posted separately; the call opens on the questions."""
    turns = [turn("Operator", "Welcome."), turn("Analyst", "First question?"), turn("CFO", "Answer.")]
    prepared, qa, _ = halves(turns)
    assert prepared is None and qa == "Answer."


def test_no_transcript_at_all_leaves_both_halves_none():
    for empty in (None, [], [{"not": "a turn"}]):
        prepared, qa, _ = halves(empty)
        assert (prepared, qa) == (None, None)


def test_roles_are_read_off_the_title():
    assert transcript_split.role("Analyst (Evercore)") == "analyst"
    assert transcript_split.role("Operator") == transcript_split.role("Moderator") == "operator"
    assert transcript_split.role("Head of Investor Relations") == "ir"
    assert transcript_split.role("Executive Vice President & Chief Financial Officer") == "management"


def test_an_analyst_title_is_matched_however_the_provider_spells_it():
    for title in ("Analyst", "analyst", " Analysts ", "Analyst - Some Bank"):
        assert transcript_split.is_analyst(title) is True
    for title in ("CEO", "Operator", "Vice President of Investor Relations", "", None):
        assert transcript_split.is_analyst(title) is False
