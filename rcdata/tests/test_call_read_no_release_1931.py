"""#1931: a call read with no paired release says so in the message and the prompt, so no figure comes from memory."""
from __future__ import annotations

from revenuechaser.rcdata import call_read as cr

TURNS = [{"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO", "content": "Revenue grew 4%."}]
RELEASE = {"accession": "0001-26-9", "filing_date": "2026-09-04", "text": "ACME reports revenue of $2.1 billion."}


def test_a_call_with_no_release_tells_the_model_to_leave_release_fields_empty():
    msg = cr.build_user("ACME", "2026Q2", TURNS, None)
    assert cr.NO_RELEASE_NOTE in msg
    assert "never" in cr.NO_RELEASE_NOTE and "memory" in cr.NO_RELEASE_NOTE
    assert "reported" in cr.NO_RELEASE_NOTE and "reconciliation" in cr.NO_RELEASE_NOTE
    # the note is not a source the model may cite
    assert not any(k.startswith("R") for k in cr.sources(msg))


def test_a_call_with_its_release_carries_no_such_note():
    assert cr.NO_RELEASE_NOTE not in cr.build_user("ACME", "2026Q2", TURNS, RELEASE)


def test_the_system_prompt_names_the_no_release_rule_and_the_version_moved():
    assert "no release is given" in cr.SYSTEM.lower()
    assert cr.PROMPT_VERSION == "earnings.call-4"
