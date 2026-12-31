"""#63: the Turkish number tokens of the weekly credit report (formats from step 0b). Invented values."""
from __future__ import annotations

import pytest

from revenuechaser.module_credit_report import extract
from revenuechaser.module_credit_report.numbers import SHOW, parse, show


@pytest.mark.parametrize("token, value", [
    ("123", 123.0),
    ("301", 301.0),                    # a plain number: the sign class once held every digit (+ to U+2212)
    ("1.234", 1234.0),                 # dot thousands: an integer, not 1.234
    ("1.234,5", 1234.5),
    ("123,456", 123.456),              # three decimals after a comma are decimals, never an English thousands group
    ("%1,75", 1.75),
    ("-%0,25", -0.25),                 # the sign stands before the percent sign
    ("+%1,4", 1.4),
    ("%-3", -3.0),                     # the one token seen with the sign after the percent
    ("-12", -12.0),
    ("−12", -12.0),               # U+2212 minus
    ("+7", 7.0),
    ("0", 0.0),
    ("%1,75'e", 1.75),                 # a Turkish case suffix after an apostrophe
    ("123'den", 123.0),
    ("0,62", 0.62),
])
def test_a_printed_token_reads_as_its_value(token, value):
    assert parse(token) == value


@pytest.mark.parametrize("token", ["", "bp", "12 bp", "1,234.5", "1.23", "+-5", "--5", "12,", ",5", "3.5,1", "X9",
                                   "0.350", "0.125", "-0.500"])     # a thousands group never follows a lone zero
def test_anything_else_is_refused_not_guessed(token):
    with pytest.raises(ValueError):
        parse(token)


@pytest.mark.parametrize("printed, unit, shown", [
    ("+11", "bp", "+11 bp"),
    ("-%0,25", "pct", "−0.25%"),
    ("%4,125", "pct", "4.125%"),          # never fewer decimals than printed: nothing is rounded
    ("%1,75'e", "pct", "1.75%"),
    ("1.234,5", "usd_bn", "$1,234.50B"),
    ("1,4", "usd_tn", "$1.40T"),
    ("−450", "usd_mn", "−$450M"),  # the sign stands before the dollar
    ("215", "thousand", "215K"),
    ("4.512", "index", "4,512"),
    ("0,85", "ratio", "0.85"),
    ("12", "count", "12"),
    ("-%0,00", "pct", "\u22120.00%"),      # a printed minus stays on a zero
])
def test_show_writes_the_value_in_its_units_rule(printed, unit, shown):
    # #2412
    assert show(parse(printed), unit, printed) == shown


def test_every_unit_the_reading_may_name_has_a_rule():
    assert set(SHOW) == set(extract.UNITS)
