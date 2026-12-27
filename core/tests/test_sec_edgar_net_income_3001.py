"""#3001: a filed ``NetIncomeLoss`` gives way when the filer's own figures contradict it together.

The figures are the filers' own, in millions of USD (SEC companyfacts, read on 27 Dec 2026). No network.
"""
from __future__ import annotations

from revenuechaser.core.providers import sec_edgar as se
from revenuechaser.core.tests.test_sec_edgar_net_income_2894 import GROUP, OWN, PART, _annual, _quarter, _quarterly, _to_date, _year
from revenuechaser.core.tests.test_sec_edgar_quarters_158 import _facts, _q

LINE = "NetIncomeLossAvailableToCommonStockholdersBasic"
REDEEMABLE = "NetIncomeLossAttributableToRedeemableNoncontrollingInterest"
PRETAX = "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"
TAX = "IncomeTaxExpenseBenefit"
PREFERRED = "PreferredStockDividendsAndOtherAdjustments"
SHARES, EPS = "WeightedAverageNumberOfSharesOutstandingBasic", "EarningsPerShareBasic"
SEAT = 1856031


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
    assert {r["net_income_from"] for p, r in _q(facts).items() if p < "2025-12"} == {se.GROUP_ALONE}
    assert _annual(facts) == {"2025": -0.928}
    # Without EPS there are two filed figures against one and no proof: the filed line stays.
    assert _quarterly(_fusemachines({}))["2025-06-30"] == -0.204


def test_a_share_count_in_thousands_proves_the_same():
    assert _quarterly(_fusemachines({(2025, 2): (0.007713, -0.49)}))["2025-06-30"] == -3.786


def test_of_two_figures_a_thousand_times_apart_the_eps_proves_the_one_it_gives_as_it_stands():
    """Day One's year 2022 has a net loss filed as -142,181 m beside a group's loss of -142.181 m. The other way round the
    filed line is the right one."""
    def shown(filed: float, group: float) -> float:
        return _quarterly(_filer({(2026, 3): (65.466, -2.17)}, **{
            OWN: [_quarter(2026, 3, filed)], GROUP: [_quarter(2026, 3, group)], LINE: [_quarter(2026, 3, group)]}))["2026-09-30"]
    assert (shown(-142_181.0, -142.181), shown(-142.181, -142_181.0)) == (-142.181, -142.181)


def test_less_the_minority_part_when_that_is_what_the_eps_stands_on():
    """NextDecade files the group's loss under both tags; its EPS stands on the loss less the minority part."""
    facts = _filer({(2026, 1): (264.908, -0.51)}, **{OWN: _quarters(2026, -195.04), GROUP: _quarters(2026, -195.04),
                                                     PART: _quarters(2026, -58.634), LINE: _quarters(2026, -136.406)})
    rec = _q(facts)["2026-03-31"]
    assert round(rec["net_income"], 3) == -136.406 and rec["net_income_from"] == se.LESS_MINORITY
    assert "net_income" in rec["derived"]      # its filing shows -195.04


def test_a_filed_line_the_filers_other_figures_explain_stands():
    """DMC Global: the filed 9.708 is 12.071 less the minority part 2.363, and its EPS counts a redemption value too.
    Evolent Health: the filed -20.864 less preferred dividends is what it files as the group's loss. FF EAI: the filed
    -16.966 is the loss before tax less the tax, which its ``ProfitLoss`` is not; PTC files no tax at all. Avalanche
    Treasury: its second 10-Q restated the shell's first quarter, which the EPS line does not show."""
    kept = {
        "DMC Global": _filer({(2026, 3): (20.252, 0.59)}, **{
            OWN: [_quarter(2026, 3, 9.708)], GROUP: [_quarter(2026, 3, 12.071)], PART: [_quarter(2026, 3, 2.363)],
            LINE: [_quarter(2026, 3, 12.071)]}),
        "Evolent Health": _filer({(2026, 3): (114.066, -0.24)}, **{
            OWN: [_quarter(2026, 3, -20.864)], GROUP: [_quarter(2026, 3, -26.93)], LINE: [_quarter(2026, 3, -26.93)],
            PREFERRED: [_quarter(2026, 3, 6.066)]}),
        "FF EAI": _filer({(2026, 3): (20.0, -0.976)}, **{
            OWN: [_quarter(2026, 3, -16.966)], GROUP: [_quarter(2026, 3, -19.529)], LINE: [_quarter(2026, 3, -19.529)],
            PRETAX: [_quarter(2026, 3, -16.966)], TAX: [_quarter(2026, 3, 0.0)]}),
        "PTC": _filer({(2026, 3): (20.0, -3.3216)}, **{
            OWN: [_quarter(2026, 3, -51.574)], GROUP: [_quarter(2026, 3, -66.432)], LINE: [_quarter(2026, 3, -66.432)],
            PRETAX: [_quarter(2026, 3, -51.574)]}),
        "Avalanche Treasury": _filer({(2026, 3): (0.001, -139.64)}, **{
            OWN: [_quarter(2026, 3, -0.13964), _quarter(2026, 3, -26.780, "2026-12-19", "later")],
            GROUP: [_quarter(2026, 3, -0.13964)], LINE: [_quarter(2026, 3, -0.13964)]})}
    shown = {name: _quarterly(facts)["2026-09-30"] for name, facts in kept.items()}
    # The last is the same picture with nothing that explains the filed line: it does give way.
    shown["neither"] = _quarterly(_filer({(2026, 3): (20.252, 0.59)}, **{
        OWN: [_quarter(2026, 3, 9.708)], GROUP: [_quarter(2026, 3, 12.071)], LINE: [_quarter(2026, 3, 12.071)]}))["2026-09-30"]
    assert shown == {"DMC Global": 9.708, "Evolent Health": -20.864, "FF EAI": -16.966, "PTC": -51.574,
                     "Avalanche Treasury": -26.780, "neither": 12.071}


def test_a_period_whose_own_eps_gives_the_filed_line_stands_beside_one_that_is_put_right():
    """Herc Holdings files the profit of the group it left as ``ProfitLoss``, and its EPS gives the filed line. A period
    in which EPS times shares gives both figures says nothing and follows (Equity LifeStyle, March 2026)."""
    facts = _filer({(2025, 1): (194.4, 0.56), (2025, 2): (194.4, 0.43), (2025, 3): (194.4, 0.558)}, **{
        OWN: _quarters(2025, 114.393, 83.493, 111.491), GROUP: _quarters(2025, 114.393, 237.0, 111.491),
        PART: _quarters(2025, 5.201, None, 3.587), LINE: _quarters(2025, 109.192, 237.0, 107.904)})
    assert _rounded(_quarterly(facts)) == {"2025-03-31": 109.192, "2025-06-30": 83.493, "2025-09-30": 107.904}


def test_a_year_put_right_takes_its_fourth_quarter_along_or_keeps_what_it_filed():
    """Newmark's 10-K of 2024 files the group's 85.491 for the year, its 10-Qs the shareholders' part: the fourth quarter
    is the year's part less theirs. WEX 2016 files the profit of all its shareholders all year; the redemption value its
    EPS takes off the year fits no quarter, so nothing moves. Nor does it where the year holds a fifth period end."""
    def filer() -> dict:
        own, group = (-16.254, 14.28, 17.794), (-26.316, 23.415, 24.341)
        facts = _facts(**{
            OWN: [*_quarters(2024, *own), _to_date(2024, 3, 15.82), _year(2024, 85.491)],
            GROUP: [*_quarters(2024, *group), _to_date(2024, 3, 21.44), _year(2024, 85.491)],
            PART: [*_quarters(2024, -10.062, 9.135, 6.547), _to_date(2024, 3, 5.62), _year(2024, 24.257)],
            LINE: [*_quarters(2024, *own), _to_date(2024, 3, 15.82), _year(2024, 61.234)]})
        for tag, unit, value in ((SHARES, "shares", 170.0), (EPS, "USD/shares", 0.36)):
            facts["facts"]["us-gaap"][tag] = {"units": {unit: [_year(2024, value)]}}
        return facts
    newmark = filer()
    assert _rounded(_annual(newmark)) == {"2024": 61.234}
    assert _rounded(_quarterly(newmark)) == {"2024-03-31": -16.254, "2024-06-30": 14.28, "2024-09-30": 17.794,
                                             "2024-12-31": 45.414}
    wex = filer()
    for tag in (GROUP, PART, LINE):      # only the year shows the other line
        wex["facts"]["us-gaap"][tag]["units"]["USD"] = [
            f for f in wex["facts"]["us-gaap"][tag]["units"]["USD"] if f["fp"] == "FY"]
    five = filer()
    five["facts"]["us-gaap"][OWN]["units"]["USD"].append(
        {**_quarter(2024, 3, 1.0, "2024-12-20", "other"), "start": "2024-09-01", "end": "2024-11-30"})
    for facts in (wex, five):
        assert (_annual(facts)["2024"], round(_quarterly(facts)["2024-12-31"], 3)) == (85.491, 69.671)


# ── the shareholders' line under the minority owners' tag ───────────────────

def _seat(cik: int = SEAT) -> dict:
    """Vivid Seats. Until September 2022 the minority tag holds the minority part; since then the shareholders' line."""
    facts = _filer({(2022, 3): (76.45, 0.0965), (2026, 1): (10.815704, -1.35)}, **{
        OWN: [*_quarters(2022, 1.259, 9.655, 7.663), _to_date(2022, 3, 18.577), _year(2022, 70.794),
              *_quarters(2025, -10.553, -335.411, -30.239), _to_date(2025, 3, -376.203), _year(2025, 806.054)],
        GROUP: [*_quarters(2022, 3.138, 24.06, 18.761), _to_date(2022, 3, 45.959), _year(2022, 28.662),
                *_quarters(2025, -9.788, -263.327, -19.713), _to_date(2025, 3, -292.828), _year(2025, -721.49),
                *_quarters(2026, -14.631, -14.321, -17.384)],
        PART: [*_quarters(2022, 1.879, 14.405, 11.084), _to_date(2022, 3, 27.368), _year(2022, 28.662),
               *_quarters(2025, -5.942, -139.675, -8.526), _year(2025, -429.301),
               *_quarters(2026, -14.631, -14.321, -17.384)],
        REDEEMABLE: [*_quarters(2025, -3.846, -123.652, -11.187), _to_date(2025, 3, -138.685), _year(2025, -292.189)]})
    return {**facts, "cik": cik}


def test_the_shareholders_line_vivid_seats_files_under_the_minority_tag_is_its_profit():
    quarters = _rounded(_quarterly(_seat()))
    assert quarters == {"2022-03-31": 1.259, "2022-06-30": 9.655, "2022-09-30": 7.663, "2022-12-31": 10.085,
                        "2025-03-31": -5.942, "2025-06-30": -139.675, "2025-09-30": -8.526, "2025-12-31": -275.158,
                        "2026-03-31": -14.631, "2026-06-30": -14.321, "2026-09-30": -17.384}
    # The annual reports' own statement: net income (loss) attributable to Class A common stockholders.
    assert _annual(_seat()) == {"2022": 28.662, "2025": -429.301}
    assert round(sum(v for p, v in quarters.items() if p[:4] == "2025"), 3) == -429.301
    # The filer is named, never inferred: the same figures of another one are read as they are tagged.
    assert _annual(_seat(cik=1))["2025"] == 806.054


def test_a_figure_read_from_another_tag_was_first_reported_by_no_filing():
    """``first_value`` is held against Compustat's: the filed line's first value is not this figure's."""
    from revenuechaser.rcdata.build.fundamentals import facts as build
    rows = build.fact_rows(_seat(), str(SEAT))[0]
    year = next(r for r in rows if r["field"] == "net_income" and r["fiscal_year"] == 2025)
    assert year["value"] == -429.301 and year.get("first_value") is None
