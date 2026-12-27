"""#3001: a filed ``NetIncomeLoss`` gives way when the filer's own figures contradict it together.

The figures are the filers' own, in millions of USD (SEC companyfacts, read on 27 Dec 2026). No network.
"""
from __future__ import annotations

from revenuechaser.core.providers import sec_edgar as se
from revenuechaser.core.tests.test_sec_edgar_net_income_2894 import GROUP, OWN, PART, _annual, _quarter, _quarterly, _to_date, _year
from revenuechaser.core.tests.test_sec_edgar_quarters_158 import _facts, _q

LINE = "NetIncomeLossAvailableToCommonStockholdersBasic"
REDEEMABLE = "NetIncomeLossAttributableToRedeemableNoncontrollingInterest"
PREFERRED = "PreferredStockDividendsAndOtherAdjustments"
SHARES, EPS = "WeightedAverageNumberOfSharesOutstandingBasic", "EarningsPerShareBasic"


def _filer(per_share: dict | None = None, **money) -> dict:
    """Companyfacts of ``money`` (tag: facts) and ``per_share`` ({(year, quarter): (shares in millions, EPS)})."""
    facts = _facts(**money)
    for tag, unit, i in ((SHARES, "shares", 0), (EPS, "USD/shares", 1)):
        facts["facts"]["us-gaap"][tag] = {"units": {unit: [_quarter(y, q, v[i]) for (y, q), v in (per_share or {}).items()]}}
    return facts


def _quarters(year: int, *values: float) -> list[dict]:
    return [_quarter(year, q, v) for q, v in enumerate(values, 1) if v is not None]


def _fusemachines(per_share: dict | None = None, **changed) -> dict:
    """Its three 10-Qs of 2025 show the group's profit and the line the EPS stands on alike, and another own line."""
    filed = {OWN: [*_quarters(2025, -2.062, -0.204, -19.84), _to_date(2025, 3, -22.106), _year(2025, -0.928)],
             GROUP: [*_quarters(2025, -0.253, -3.786, -1.174), _to_date(2025, 3, -5.213), _year(2025, -0.928)],
             LINE: _quarters(2025, -0.253, -3.786, -1.174)}
    return _filer({(2025, 2): (7.713, -0.49), (2025, 3): (7.673, -0.15)} if per_share is None else per_share,
                  **{**filed, **changed})


def _rounded(figures: dict) -> dict:
    return {period: round(value, 3) for period, value in figures.items()}


def test_a_filed_line_that_eps_and_the_groups_profit_contradict_gives_way_with_the_fourth_quarter_behind_it():
    facts = _fusemachines()
    # March has no EPS of its own to prove it: the two proven quarters convict the tag.
    assert _rounded(_quarterly(facts)) == {"2025-03-31": -0.253, "2025-06-30": -3.786, "2025-09-30": -1.174,
                                           "2025-12-31": 4.285}
    assert {r["net_income_from"] for r in _q(facts).values()} == {se.GROUP_ALONE}
    assert _annual(facts) == {"2025": -0.928}
    # Without EPS there are two filed figures against one and no proof: the filed line stays.
    assert _quarterly(_fusemachines({}))["2025-06-30"] == -0.204


def test_a_share_count_in_thousands_proves_the_same():
    assert _quarterly(_fusemachines({(2025, 2): (0.007713, -0.49)}))["2025-06-30"] == -3.786


def test_less_the_minority_part_when_that_is_what_the_eps_stands_on():
    """NextDecade files the group's loss under both tags; its EPS stands on the loss less the minority part."""
    facts = _filer({(2026, 1): (264.908, -0.51)}, **{OWN: _quarters(2026, -195.04), GROUP: _quarters(2026, -195.04),
                                                     PART: _quarters(2026, -58.634), LINE: _quarters(2026, -136.406)})
    rec = _q(facts)["2026-03-31"]
    assert round(rec["net_income"], 3) == -136.406 and rec["net_income_from"] == se.LESS_MINORITY


def test_a_filed_line_the_filers_other_figures_explain_stands():
    """DMC Global: the filed 9.708 is 12.071 less the minority part 2.363, and its EPS counts a redemption value too.
    Evolent Health: the filed -20.864 less preferred dividends is what it files as the group's loss."""
    kept = {
        "DMC Global": _filer({(2026, 3): (20.252, 0.59)}, **{
            OWN: [_quarter(2026, 3, 9.708)], GROUP: [_quarter(2026, 3, 12.071)], PART: [_quarter(2026, 3, 2.363)],
            LINE: [_quarter(2026, 3, 12.071)]}),
        "Evolent Health": _filer({(2026, 3): (114.066, -0.24)}, **{
            OWN: [_quarter(2026, 3, -20.864)], GROUP: [_quarter(2026, 3, -26.93)], LINE: [_quarter(2026, 3, -26.93)],
            PREFERRED: [_quarter(2026, 3, 6.066)]})}
    shown = {name: _quarterly(facts)["2026-09-30"] for name, facts in kept.items()}
    # The third is the same picture with nothing that explains the filed line: it does give way.
    shown["neither"] = _quarterly(_filer({(2026, 3): (20.252, 0.59)}, **{
        OWN: [_quarter(2026, 3, 9.708)], GROUP: [_quarter(2026, 3, 12.071)], LINE: [_quarter(2026, 3, 12.071)]}))["2026-09-30"]
    assert shown == {"DMC Global": 9.708, "Evolent Health": -20.864, "neither": 12.071}


# ── the shareholders' line under the minority owners' tag ───────────────────

def _seat(**changed) -> dict:
    """Vivid Seats. Until 2022 the minority tag holds the minority part; since then it holds the shareholders' line."""
    filed = {
        OWN: [_quarter(2022, 2, 9.655), *_quarters(2025, -10.553, -335.411, -30.239), _to_date(2025, 3, -376.203),
              _year(2025, 806.054)],
        GROUP: [_quarter(2022, 2, 24.06), *_quarters(2025, -9.788, -263.327, -19.713), _to_date(2025, 3, -292.828),
                _year(2025, -721.49), *_quarters(2026, -14.631, -14.321, -17.384)],
        PART: [_quarter(2022, 2, 14.405), *_quarters(2025, -5.942, -139.675, -8.526), _year(2025, -429.301),
               *_quarters(2026, -14.631, -14.321, -17.384)],
        REDEEMABLE: [*_quarters(2025, -3.846, -123.652, -11.187), _to_date(2025, 3, -138.685), _year(2025, -292.189)]}
    return _filer({(2026, 1): (10.815704, -1.35)}, **{**filed, **changed})


def test_the_shareholders_line_under_the_minority_tag_is_the_shareholders_profit():
    facts = _seat()
    quarters = _rounded(_quarterly(facts))
    assert quarters == {"2022-06-30": 9.655,
                        "2025-03-31": -5.942, "2025-06-30": -139.675, "2025-09-30": -8.526, "2025-12-31": -275.158,
                        "2026-03-31": -14.631, "2026-06-30": -14.321, "2026-09-30": -17.384}
    # The annual report's own statement: net loss attributable to Class A common stockholders.
    assert _annual(facts) == {"2025": -429.301}
    assert round(sum(v for p, v in quarters.items() if p[:4] == "2025"), 3) == -429.301


def test_a_zero_before_the_listing_stays_a_zero():
    """TWFG, June 2024: the minority owners had the whole profit and the EPS was theirs. The quarters after the listing
    show the tag holds their part, which Vivid Seats' own quarters of 2026 do not."""
    def filer(after: float) -> dict:
        return _filer({(2024, 2): (34.59, 0.20)}, **{
            GROUP: [_quarter(2024, 2, 6.918), _quarter(2024, 3, 6.893)], PART: [_quarter(2024, 2, 6.918),
                                                                               _quarter(2024, 3, 5.739)],
            OWN: [_quarter(2024, 3, after)]})
    assert _quarterly(filer(1.154))["2024-06-30"] == 0.0           # 6.893 less 5.739: the tag is the minority owners'
    assert _quarterly(filer(5.739))["2024-06-30"] == 6.918         # the filed line is the tag itself: it is the shareholders'
