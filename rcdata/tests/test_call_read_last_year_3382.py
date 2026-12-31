"""What the check took off or read wrongly in the first 119 EVREN answers (#3382), each with the shape of its own text."""
from __future__ import annotations

import json

import pytest

from revenuechaser.rcdata import call_read as cr


def check(release: str, call: str = "2026Q3", **fields) -> dict:
    message = cr.build_user("ACME", call, [], {"text": release})
    return cr.check(cr.parse(json.dumps({"guide": [], **fields})), message)


def number(quote: str, call: str = "2026Q3", release: str = "", source: str = "R1", **item) -> dict | None:
    row = {"name": "revenue", "unit": "USD million", "period": "quarter", "change_unit": "%", "source": source, "quote": quote, **item}
    got = check(release or quote, call, key_numbers=[row])["key_numbers"]
    return got[0] if got else None


@pytest.mark.parametrize(("quote", "item", "prior"), [
    # the period stands before last year's figure
    ("Third-quarter 2026 profit per share was $7.13, compared with third-quarter 2025 profit per share of $4.88.",
     {"name": "profit per share", "unit": "USD", "value": 7.13, "prior": 4.88}, 4.88),
    ("Net income was $73.8 million, or $0.93 per share, compared to net income for the second quarter of fiscal 2026 of $56.2 million, or $0.71 per share, "
     "and net income for the third quarter of fiscal 2025 of $15.7 million, or $0.20 per share.", {"name": "EPS", "unit": "USD", "value": 0.93, "prior": 0.2}, 0.2),
    ("Net income was $73.8 million, or $0.93 per share, compared to net income for the second quarter of fiscal 2026 of $56.2 million, or $0.71 per share.",
     {"name": "EPS", "unit": "USD", "value": 0.93, "prior": 0.71}, None),
    ("Revenue was $40 million, compared with third-quarter 2025 operating income of $4.88 million.", {"value": 40, "prior": 4.88}, None),
    ("Adjusted profit was $40 million, compared with third-quarter 2025 profit of $38 million.", {"name": "adjusted profit", "value": 40, "prior": 38}, None),
    ("Revenue was $40 million, compared with third-quarter 2023 revenue of $38 million.", {"value": 40, "prior": 38}, None),
    # what stands between last year's figure and its period
    ("Net income was $44.75 a share, as compared to $8.42 a share, for the third quarter of 2025.", {"name": "EPS", "unit": "USD", "value": 44.75, "prior": 8.42}, 8.42),
    ("Operating income was $20.91 billion, compared to $3.89 billion of operating income for the third quarter of 2025.",
     {"name": "operating income", "unit": "USD billion", "value": 20.91, "prior": 3.89}, 3.89),
    ("Net income of $82 million, or $2.23 per diluted share (1) , increased 59% compared to $51 million, or $1.41 per diluted share (1) , in the prior year",
     {"name": "diluted EPS", "unit": "USD", "value": 2.23, "prior": 1.41}, 1.41),
    ("Earnings per share quadrupled from $0.03 per share in the fiscal third quarter of 2025 to $0.12.", {"name": "EPS", "unit": "USD", "value": 0.12, "prior": 0.03}, 0.03),
    ("Margin was 2.8% for the year and (5.0)% for the third quarter, compared to 13.1% and 13.7% for the same periods in fiscal 2025.",
     {"name": "gross profit margin", "unit": "%", "value": -5.0, "prior": 13.7}, 13.7),
    # the model's figure has more digits than the quote's
    ("Revenue was $2.715 billion, compared to $3.09 billion for the third quarter 2025.", {"unit": "USD billion", "value": 2.715, "prior": 3.087}, 3.09),
    ("Revenue was $2.715 billion, compared to $3.09 billion for the third quarter 2025.", {"unit": "USD billion", "value": 2.715, "prior": 3.187}, None),
])
def test_last_years_figure_stays_where_the_sentence_names_it(quote, item, prior):
    got = number(quote, **item)
    assert got is not None and got["prior"] == prior


@pytest.mark.parametrize(("quote", "change", "unit", "stored"), [
    ("Revenue increased 8% to $40 million in comparison to the third quarter of 2025.", 8, "%", 8),
    ("Revenue surged 109% year-over-year to $40 million", 109, "%", 109),
    ("Revenue was $40 million, up 27% year- over-year", 27, "%", 27),
    ("Q3 REVENUE OF $40 MILLION, INCREASED 50% Y/Y", 50, "%", 50),
    ("Q3 REVENUE OF $40 MILLION, INCREASED 50% Q/Q", 50, "%", None),
    ("Net income was $90 million and revenue $40 million, an increase of 18% and 22%, respectively, over prior year's results.", 22, "%", 22),
    ("Revenue was $40 million, up five percent from the prior quarter and up six percent from the third quarter of 2025.", 6, "%", 6),
    ("Revenue was $40 million, up five percent from the prior quarter and up six percent from the third quarter of 2025.", 5, "%", None),
    ("Revenue was $40 million, up 7% sequentially and in line with our guidance. Year-over-year, revenue was up 24%", 24, "%", 24),
    ("Revenue was $40 million, up 7% sequentially and in line with our guidance. Year-over-year, revenue was up 24%", 7, "%", None),
    ("Revenue was $40 million, an increase of 8.6% compared to $36.8 million in the second quarter of 2026, and an increase of 38.4% from $28.9 million "
     "in the third quarter of 2025.", 38.4, "%", 38.4),
    ("Revenue was $40 million, an increase of 8.6% compared to $36.8 million in the second quarter of 2026, and an increase of 38.4% from $28.9 million "
     "in the third quarter of 2025.", 8.6, "%", None),
    ("Revenue was $40 million, which was up 22% sequentially and up 54% from the same period in 2025.", 54, "%", 54),
    ("Revenue of $40 million, with growth accelerating to 30% year-over-year", 30, "%", 30),
    ("Margin was 40%, up 170 basis points from the prior quarter and better than the same quarter a year ago by 350 basis points.", 350, "bp", 350),
    ("Margin was 40%, up 170 basis points from the prior quarter and better than the same quarter a year ago by 350 basis points.", 170, "bp", None),
    ("Margin of 40% was a 20-basis-point expansion from the year-ago quarter.", 20, "bp", 20),
    ("Revenue increased 25% to $40 million", 25, "%", None),                                        # names no period
])
def test_a_change_stays_where_the_sentence_measures_it_from_last_year(quote, change, unit, stored):
    got = number(quote, value=40, change=change, change_unit=unit, unit="%" if unit == "bp" else "USD million")
    assert got is not None and got["change"] == stored


def test_a_plus_sign_takes_the_comparison_of_the_lists_note():
    release = "(All comparisons against the third quarter of fiscal 2025 unless otherwise noted)\n\n• Achieved Gross Margin (GM) of 29.9%, +80 bps"
    got = number("Achieved Gross Margin (GM) of 29.9%, +80 bps", release=release, source="R2", name="Gross Margin", unit="%", value=29.9, change=80, change_unit="bp")
    assert got is not None and got["change"] == 80


@pytest.mark.parametrize(("heads", "row", "value", "prior", "stored"), [
    (["Sep 30 2026 Sep 30 2025", "Change"], "Net income $1,317 $1,074 23%", 1317, 1074, 1074),
    (["9/30/2026 9/30/2025 Change (1)", "6/30/2026 Change (1)"], "Net revenues $ 2,004.9 $ 1,893.5 5.9 % $ 1,907.4 5.1 %", 2004.9, 1893.5, 1893.5),
    (["9/30/2026 9/30/2025 Change (1)", "6/30/2026 Change (1)"], "Net revenues $ 2,004.9 $ 1,893.5 5.9 % $ 1,907.4 5.1 %", 2004.9, 1907.4, None),
    (["September 27,", "2026 June 28,", "2026 September 28,", "2025"], "Diluted $ 2.19 $ 1.81 $ 1.24", 2.19, 1.24, 1.24),
    (["September 27,", "2026 June 28,", "2026 September 28,", "2025"], "Diluted $ 2.19 $ 1.81 $ 1.24", 2.19, 1.81, None),
    (["October 3, 2026 September 27, 2025"], "Net sales $ 50 $ 40", 50, 40, 40),                    # a year of 53 weeks
    (["Q4 Fiscal 2026 Q4 Fiscal 2025 Change Q4 Fiscal 2026 Q4 Fiscal 2025 Change"], "Revenues $10,322 $11,270 (8%) $10,442 $11,270 (7%)", 10322, 11270, 11270),
    (["Q3 2026 Financial Summary", "Q3'26 Q2'26 Q3'25 QoQ Change YoY Change"], "Revenue ($M) $ 1,202.4 $ 980.6 $ 737.2 22.6 % 63.1 %", 1202.4, 737.2, 737.2),
    (["Q3 2026 Financial Summary", "Q3'26 Q2'26 Q3'25 QoQ Change YoY Change"], "Revenue ($M) $ 1,202.4 $ 980.6 $ 737.2 22.6 % 63.1 %", 1202.4, 980.6, None),
    (["2026 2025 Change 2026 2025 Change"], "Combined ratio 90.0 100.4 (10.4) pts. 88.7 89.5 (0.8) pts.", 88.7, 89.5, 89.5),
    (["2026 2025 % Change"], "Adjusted Diluted EPS 0.87 0.87 —", 0.87, 0.87, 0.87),
    (["2026 2025"], "Diluted net income/(loss) per unit $ (0.06) $ 0.55", -0.06, 0.55, 0.55),
])
def test_a_row_takes_last_years_column_by_its_heads(heads, row, value, prior, stored):
    got = number(row, release="\n\n".join([*heads, row]), source=f"R{len(heads) + 1}", name="net income", value=value, prior=prior, unit="USD")
    assert got is not None and (got["value"], got["prior"]) == (value, stored)


def test_a_table_in_one_paragraph_has_its_heads_before_the_row():
    text = ("Summary ($ in millions) Q3-2025 Q4-2025 Q1-2026 Q2-2026 Q3-2026 YoY Total revenues 28,095 24,901 22,387 28,236 28,046 "
            "Operating income 1,624 1,409 492 923 1,010")
    row = "Total revenues 28,095 24,901 22,387 28,236 28,046"
    assert [number(row, release=text, value=28046, prior=p)["prior"] for p in (28095, 28236)] == [28095, None]


def test_a_row_with_a_paragraph_for_every_sign_is_read_whole():
    cells = ["Net Sales", "$", "11,249", "$", "10,397", "8", "%", "$", "8,521", "32", "%", "Tons", "$", "1,493", "$", "1,367", "9", "%", "$", "1,258", "19", "%"]
    got = number("Net Sales $ 11,249 $ 10,397 8 % $ 8,521 32 %", release="\n\n".join(["2026", "Data", *cells]), source="R3", value=11249, prior=None)
    assert got is not None and got["value"] == 11249


def test_a_row_of_a_rate_and_its_basis_points_is_one_row():
    release = "2026 2025 Change 2026 2025 Change\n\nSegment operating margin rate 1\n\n12.1 % 12.3 % (20) bps 11.2 % 10.1 % 110 bps\n\nOther 15 67 (78) %"
    got = number("Segment operating margin rate 1 12.1 % 12.3 % (20) bps 11.2 % 10.1 % 110 bps", release=release, source="R3",
                 name="Segment operating margin", unit="%", value=12.1, prior=12.3, change=-20, change_unit="bp")
    assert got is not None and (got["prior"], got["change"]) == (12.3, -20)


def test_a_bullets_lines_are_one_text():
    release = "•\n\nQ3 GAAP EPS OF $1.90, INCREASED $0.71 Y/Y; Q3 NON-GAAP EPS OF $2.09,\n\nINCREASED $0.93 Y/Y\n\nTOWN, Pa."
    quote = "Q3 GAAP EPS OF $1.90, INCREASED $0.71 Y/Y; Q3 NON-GAAP EPS OF $2.09, INCREASED $0.93 Y/Y"
    got = number(quote, release=release, source="R2", name="non-GAAP EPS", unit="USD", value=2.09, change=0.93, change_unit="USD")
    assert got is not None and (got["value"], got["change"]) == (2.09, 0.93)


@pytest.mark.parametrize(("quote", "unit", "value", "stored"), [
    ("We delivered a record $6.7 billion in adjusted funds from operations.", "USD", 6_700_000_000, (6.7, "USD billion")),
    ("Adjusted EBITDA $ 345,356 $ 181,811", "USD million", 345.4, (345356, "USD thousand")),
    ("Adjusted EBITDA $ 345,356 $ 345,411", "USD million", 345.4, None),                              # which of the two?
])
def test_a_value_in_another_scale_is_put_back_as_written(quote, unit, value, stored):
    got = number(quote, name="adjusted figure", unit=unit, value=value)
    assert (got and (got["value"], got["unit"])) == stored


def guided(quote: str, **item) -> dict:
    row = {"metric": "revenue", "period": "Q4", "unit": "%", "basis": "unspecified", "source": "R1", "quote": quote, "words": "", "low": None, "high": None, **item}
    (got,) = check(quote, guide=[row])["guide"]
    return got


@pytest.mark.parametrize(("quote", "metric", "words", "stored"), [
    ("Server licensing revenue should decline in the mid-to-high single digits", "licensing: revenue growth", "mid-to-high single digits",
     "decline in the mid-to-high single digits"),
    ("We forecast handset revenues to decline by a mid-single-digit percentage sequentially.", "handset revenues", "mid-single-digit percentage sequentially",
     "decline by a mid-single-digit percentage sequentially"),
    ("We are on track to reduce our cost per terabyte approximately 10% year-over-year", "cost per terabyte", "approximately 10% year-over-year",
     "reduce our cost per terabyte approximately 10% year-over-year"),
    ("We expect a sequential demand decline in the low- to mid-teens.", "sequential demand decline", "low- to mid-teens", "low- to mid-teens"),
    ("Cloud revenue should grow in the low teens, down sequentially.", "revenue growth", "low teens", "low teens"),
])
def test_a_fall_told_in_words_keeps_its_word(quote, metric, words, stored):
    assert guided(quote, metric=metric, words=words)["words"] == stored


def test_a_place_inside_a_percent_is_no_figure():
    got = guided("think about the group being in that mid-7% range as a baseline", metric="operating margin", low=7, high=7, words="mid-7% range")
    assert (got["low"], got["high"], got["words"]) == (None, None, "mid-7% range")
    assert guided("We expect a margin of 7%, at the high end", metric="operating margin", low=7, high=7)["low"] == 7


@pytest.mark.parametrize(("quote", "metric", "stored"), [
    ("We expect cash operating expense to increase approximately $50 million to $60 million sequentially.", "cash operating expense", "cash operating expense, increase"),
    ("We expect cash operating expense to increase to $50 million to $60 million.", "cash operating expense", "cash operating expense"),
    ("We expect a cost reduction of $50 million to $60 million.", "cost reduction", "cost reduction"),
])
def test_an_increase_in_money_is_not_stored_as_the_level(quote, metric, stored):
    assert guided(quote, metric=metric, unit="USD million", low=50, high=60)["metric"] == stored
