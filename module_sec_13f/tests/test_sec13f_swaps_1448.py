"""avo, 4 Dec 2026, on the mock of #1448: the registered funds' single-name swaps on a stock go on the 13F board as a
card per stock, levered funds (swap notional of 50 % of net assets and over) apart from the others."""
from __future__ import annotations

from revenuechaser.module_sec_13f import report


def _line(series, notional, net, kind="total_return", day="2026-07-31"):
    return {"series_id": series, "series_name": f"Fund {series}", "net_assets": net, "notional_usd": notional,
            "share_of_net_assets": abs(notional) / net, "swap_kind": kind, "report_date": day, "quarter": "2026q3"}


def test_levered_funds_are_split_from_the_others_at_half_of_net_assets():
    rows = [_line("S1", 3.9e9, 4.05e9), _line("S2", -1.0e8, 1.5e8), _line("S3", 2.0e8, 2.3e12),
            _line("S4", 4.9e8, 1.0e9)]                         # 49 %: stays with the others
    v = report.swaps_view(rows)
    assert v["levered"] == {"long": 3.9e9, "short": 1.0e8, "funds": 2}
    assert v["other"] == {"long": 2.0e8 + 4.9e8, "short": 0, "funds": 2}
    assert [r["levered"] for r in v["rows"]] == [True, False, False, True]       # biggest absolute notional first
    assert v["rows"][3]["notional"] == -1.0e8


def test_only_total_return_swaps_count_and_the_newest_report_date_is_given():
    rows = [_line("S1", 5.0e8, 6.0e8, day="2026-06-30"), _line("S2", 9.0e9, 1.0e10, kind="credit_or_rate"),
            _line("S3", 1.0e7, 1.0e9, day="2026-07-31")]
    v = report.swaps_view(rows)
    assert v["lines"] == 2 and v["levered"]["long"] == 5.0e8
    assert v["report_date"] == "2026-07-31"
    assert report.swaps_view([])["lines"] == 0


def test_a_funds_swaps_with_several_counterparties_are_one_line_and_levered_by_their_sum():
    """avo, 6 Dec 2026 ("fon toplamına göre"): GraniteShares 2x Long TSLA showed as four swaps of 44 %, 43 %, 29 % and
    7 % of its net assets, none of them levered on its own, while together they are 123 %."""
    rows = [_line("L2", 4.7e7, 1.07e8), _line("L2", 4.6e7, 1.07e8), _line("L2", 3.2e7, 1.07e8),
            _line("L2", 7.0e6, 1.07e8), _line("S2", -4.9e7, 3.9e7, day="2026-06-30"),
            _line("S2", -3.6e7, 3.9e7), _line("IX", 5.8e5, 2.53e8)]
    v = report.swaps_view(rows)
    assert v["lines"] == 7
    assert [(r["fund"], r["levered"]) for r in v["rows"]] == [("Fund L2", True), ("Fund S2", True), ("Fund IX", False)]
    assert v["rows"][0]["notional"] == 1.32e8 and round(v["rows"][0]["share"], 3) == round(1.32e8 / 1.07e8, 3)
    assert v["rows"][1]["notional"] == -8.5e7 and v["rows"][1]["report_date"] == "2026-07-31"
    assert v["levered"] == {"long": 1.32e8, "short": 8.5e7, "funds": 2}
    assert v["other"] == {"long": 5.8e5, "short": 0, "funds": 1}


def test_on_a_phone_the_share_of_net_assets_stays_right_aligned():
    """The 6 Dec screenshots at 411 px: the percent stood under the middle of the notional (rules/ui-design, cell
    grid: align by position)."""
    phone = report.EXTRAS_CSS[report.EXTRAS_CSS.index("@media (max-width:720px){.dx{"):]
    assert ".dx-row.prn .n{text-align:right}" in phone
