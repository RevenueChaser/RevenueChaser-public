"""#63: the Turkish number tokens of the weekly credit report (formats from step 0b, R29-R33). Invented values."""
from __future__ import annotations

import pytest

from revenuechaser.module_credit_report.numbers import parse


@pytest.mark.parametrize("token, value", [
    ("312", 312.0),
    ("1.234", 1234.0),                 # dot thousands: an integer, not 1.234
    ("1.234,5", 1234.5),
    ("412,375", 412.375),              # three decimals after a comma are decimals, never an English thousands group
    ("%4,25", 4.25),
    ("-%0,25", -0.25),                 # the sign stands before the percent sign
    ("+%1,4", 1.4),
    ("%-3", -3.0),                     # the one token seen with the sign after the percent
    ("-12", -12.0),
    ("−12", -12.0),               # U+2212 minus
    ("+7", 7.0),
    ("0", 0.0),
    ("%4,25'e", 4.25),                 # a Turkish case suffix after an apostrophe
    ("312'den", 312.0),
    ("0,62", 0.62),
])
def test_a_printed_token_reads_as_its_value(token, value):
    assert parse(token) == value


@pytest.mark.parametrize("token", ["", "bp", "12 bp", "1,234.5", "1.23", "+-5", "--5", "12,", ",5", "3.5,1", "R33"])
def test_anything_else_is_refused_not_guessed(token):
    with pytest.raises(ValueError):
        parse(token)
