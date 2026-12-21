"""#2273 item 8: one business row cut off the forms pin skips that company, not the whole ``company.profile`` run.

The survey refused the run when any company in scope had a business row cut with another rule version (39 CIKs on
16 Dec held an ``ours-2`` row), and the refusal came from the locator's scope, the first question planned, so the
night's other questions failed with it. A pin move half done (more than ``OFF_PIN_STOP`` rows) still stops the run.
"""
from __future__ import annotations

import pytest

from revenuechaser.rcdata import read
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.sec_reads import company_profile as cp

OFF = "ours-0"   # never the pin: CI may run with the header cutter, whose pin is ours-2
TEXT = "We design, make and sell devices to consumers and businesses in many countries. " * 40


def _row(cik: str, version: str) -> dict:
    return {"cik": cik, "rules_version": version, "accession": f"acc-{cik}", "document": f"{cik}.htm",
            "filing_date": None, "report_date": None, "form": "10-K", "quality": None, "text": TEXT}


@pytest.fixture
def business(monkeypatch):
    rows: dict[str, dict] = {}

    def form_business(ciks, text=True):
        return [dict(rows[c]) for c in ciks if c in rows]

    monkeypatch.setattr(read, "form_business", form_business)
    return rows


def _comp(ciks) -> dict[str, dict]:
    return {c: {"ticker": f"T{c}", "name": f"Co {c}"} for c in ciks}


def test_an_off_pin_company_is_skipped_and_named_not_the_run(business):
    pin = cp.FORMS_RULES_VERSION
    business.update({"1": _row("1", pin), "2": _row("2", OFF), "3": _row("3", pin)})
    skipped: dict[str, str] = {}
    got = [cik for cik, _got in cp.survey(["1", "2", "3"], _comp("123"), located=False, skipped=skipped)]
    assert got == ["1", "3"]
    assert set(skipped) == {"2"} and OFF in skipped["2"] and pin in skipped["2"]


def test_a_pin_move_half_done_still_stops_the_run(business):
    ciks = [str(100 + i) for i in range(cp.OFF_PIN_STOP + 1)]
    business.update({c: _row(c, OFF) for c in ciks})
    with pytest.raises(base.SourceError, match="nothing is asked"):
        list(cp.survey(ciks, _comp(ciks), located=False))


def test_the_profile_inputs_carry_the_reason_for_the_skipped_company(business, monkeypatch):
    pin = cp.FORMS_RULES_VERSION
    business.update({"1": _row("1", pin), "2": _row("2", OFF)})
    monkeypatch.setattr(cp, "_ready", lambda: None)
    monkeypatch.setattr(cp, "companies", lambda: _comp("12"))
    monkeypatch.setattr(cp, "_locate_answers", lambda: {})
    inputs, whys = cp.PROFILE.read_inputs(["1", "2"])
    assert set(inputs) == {"1"}
    assert OFF in whys["2"]
