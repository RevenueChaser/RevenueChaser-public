"""#2146: ``checked.kept`` counts a kept ``call_format`` the way ``dropped`` counts a failed one.

The count says what the text supported (the call card's foot counts its own rows since #2790); a call format whose quote
checks out was left out of it while a failed one was counted in ``dropped``.
"""
from __future__ import annotations

import json

from revenuechaser.rcdata import call_read as cr

from .test_call_read_1915 import message


def _checked(call_format: dict) -> dict:
    body = {f: [] for f in cr.LIST_FIELDS}
    body.update(guide_direction={"value": "none"}, call_format=call_format)
    return cr.check(cr.parse(json.dumps(body)), message())["checked"]


def test_a_kept_call_format_is_counted_as_kept():
    got = _checked({"prepared_separately": False, "moderated": True, "source": "T0",
                    "quote": "Welcome to the call."})
    assert got == {**got, "kept": 1, "dropped": 0}


def test_a_failed_call_format_is_dropped_and_not_kept():
    got = _checked({"prepared_separately": True, "source": "T0", "quote": "Not said on the call."})
    assert got == {**got, "kept": 0, "dropped": 1}


def test_a_plain_call_format_counts_nowhere():
    got = _checked({"prepared_separately": False, "moderated": False})
    assert got == {**got, "kept": 0, "dropped": 0}
