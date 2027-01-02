"""#3369: a loss per share filed without its minus gets it back where the report's own net income and shares prove it.

The figures are the filers' own (SEC companyfacts, read on 30 Dec 2026). No network.
"""
from __future__ import annotations

from revenuechaser.rcdata.build.fundamentals import facts

from . import fund_fixture as fx

DILUTED = "WeightedAverageNumberOfDilutedSharesOutstanding"
COMMON = "NetIncomeLossAvailableToCommonStockholdersBasic"
YEAR, Q1, Q2 = ("2025-01-01", "2025-12-31"), ("2026-01-01", "2026-03-31"), ("2026-04-01", "2026-06-30")


def _eps(*reports: tuple, side: str = "us-gaap", eps: str = "EarningsPerShareDiluted") -> dict[str, tuple]:
    """``{period end: (diluted EPS, derived)}`` of ``((start, end), {tag: value})``, one filing each; a third element
    is the day of the report that gives the period beside its own."""
    body: dict = {}
    for (start, end), filed, *by in reports:
        year = start[5:] == "01-01" and end[5:] == "12-31"
        form, fp = ("10-K", "FY") if year else ("10-Q", f"Q{int(end[5:7]) // 3}")
        for tag, value in filed.items():
            unit = "USD/shares" if tag == eps else "shares" if "Shares" in tag and "Loss" not in tag else "USD"
            day = by[0] if by else f"{int(end[:4]) + year}-{'02' if year else f'{int(end[5:7]) + 1:02d}'}-20"
            body.setdefault(tag, {"units": {unit: []}})["units"][unit].append(
                fx._fact(value, end, "0000000001-26-" + day[2:].replace("-", ""), day, form, fp, int(end[:4]), start))
    rows, _company, _counts = facts.fact_rows({"cik": 1, "entityName": "X", "facts": {side: body}}, "1")
    return {str(r["period_end"]): (r["value"], r["derived"]) for r in rows if r["field"] == "eps_diluted"}


def _report(span: tuple[str, str], eps: float, profit: float, shares: float, **more: float) -> tuple:
    return span, {"EarningsPerShareDiluted": eps, "NetIncomeLoss": profit, DILUTED: shares, **more}


TMC = _report(YEAR, 0.83, -319_844_000, 384_512_470)


def test_a_loss_per_share_filed_as_a_profit_gets_its_minus_and_is_derived():
    assert _eps(TMC) == {"2025-12-31": (-0.83, True)}
    assert _eps(_report(YEAR, -0.83, -319_844_000, 384_512_470)) == {"2025-12-31": (-0.83, False)}


def test_the_profit_of_the_per_share_table_that_lost_its_minus_too_is_no_second_voice():
    """Profound Medical, March 2026: the profit available to common is the net income with the other sign."""
    assert _eps(_report(Q1, 0.19, -7_053_000, 36_297_684, **{COMMON: 7_053_000})) == {"2026-03-31": (-0.19, True)}


def test_a_figure_the_report_does_not_prove_stays():
    # Inseego, March 2026: a gain on its preferred shares makes a profit for the common ones out of a loss.
    assert _eps(_report(Q1, 0.65, -4_536_000, 16_356_246, **{COMMON: 10_631_560})) == {"2026-03-31": (0.65, False)}
    # Palmer Square Capital BDC, 2025: the investment income per share, not the net income.
    assert _eps(_report(YEAR, 1.66, -3_169_730, 32_133_879)) == {"2025-12-31": (1.66, False)}


def test_a_negative_figure_on_a_profit_is_turned_only_for_a_filer_that_turns_its_losses():
    """Ivanhoe Electric's year 2025 and March 2026 are both turned. Flag Ship's -0.09 on a profit stands alone."""
    ivanhoe = _report(YEAR, 0.79, -105_874_000, 133_583_203), _report(Q1, -0.26, 41_736_000, 158_480_740)
    assert _eps(*ivanhoe) == {"2025-12-31": (-0.79, True), "2026-03-31": (0.26, True)}
    assert _eps(_report(Q2, -0.09, 184_954, 1_963_000)) == {"2026-06-30": (-0.09, False)}
    # One right loss is enough to doubt: the profit can be the wrong one of the two (Kustom, March 2012).
    right = _report(Q2, -0.19, -30_814_000, 158_480_740)
    assert _eps(*ivanhoe, right)["2026-03-31"] == (-0.26, False)


def test_an_ifrs_filer_proves_it_with_its_own_share_count():
    """Brazil Potash, 2025, under the IFRS tags."""
    potash = YEAR, {"DilutedEarningsLossPerShare": 1.23, "ProfitLoss": -52_159_120,
                    "AdjustedWeightedAverageShares": 42_491_573}
    assert _eps(potash, side="ifrs-full", eps="DilutedEarningsLossPerShare") == {"2025-12-31": (-1.23, True)}


def test_a_report_that_turns_one_loss_turns_the_ones_it_does_not_prove_too():
    """DarioHealth's 10-Q of November 2026: a preferred dividend keeps the quarter a year before from being proved, and
    a year with half of its quarters turned adds up to nothing. Alone it would stay."""
    before = _report(("2025-07-01", "2025-09-30"), 2.96, -10_466_000, 3_138_106)
    own = _report(("2026-07-01", "2026-09-30"), 0.73, -8_849_000, 12_060_332)
    assert _eps(own, (*before, "2026-10-20")) == {"2025-09-30": (-2.96, True), "2026-09-30": (-0.73, True)}
    assert _eps(before) == {"2025-09-30": (2.96, False)}


def test_an_investment_companys_signs_are_left_alone():
    """Steele Creek, March 2026: 0.15 is its investment income per share, beside a net loss of 0.15 a share."""
    fund = _report(Q1, 0.15, -881_000, 5_991_000)
    assert _eps(fund)["2026-03-31"] == (-0.15, True)
    fund[1]["InvestmentCompanyInvestmentIncomeLossPerShare"] = 0.15
    assert _eps(fund)["2026-03-31"] == (0.15, False)


def test_the_share_count_under_the_tag_of_a_figure_per_share_is_left_out():
    # #3324: Cheniere's 10-Q of March 2013. A real figure above 1,000 per share stays.
    assert _eps(_report(Q1, 215_634_000, -117_093_000, 215_634_000)) == {}
    assert _eps(_report(Q1, 1_200, 117_000_000, 97_500)) == {"2026-03-31": (1_200, False)}
