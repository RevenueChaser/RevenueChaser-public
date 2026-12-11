"""#246: a filer's tag switch must not drop the old tag's history (annual series only).

The rule under test: the primary series is exactly today's pick (newest year, then longest, list
order on ties) and keeps every year it holds, value and end date. Other tags may only add a year
the primary lacks: a hole inside the primary's span, or a contiguous run directly below its
earliest year. Each added year must end 350-380 days from its adjacent year (52/53-week filers
included), so a key one year apart that is two fiscal years apart is never chained. The chain stops
at the first year that is missing or fails. Quarterly series follow the same rule on quarters (unknown-rules F).

Synthetic companyfacts only, no network. ``CONCEPTS["revenue"]`` lists, in order:
``Revenues``, ``RevenueFromContractWithCustomerExcludingAssessedTax``, ``SalesRevenueNet``, and
last ``RevenueFromContractWithCustomerIncludingAssessedTax``, which never competes for the pick: it
only adds the years those three lack (#435).
"""
from __future__ import annotations

import random
from datetime import date, timedelta

import pytest

from revenuechaser.core.providers import sec_edgar as se

REV = "Revenues"
RFC = "RevenueFromContractWithCustomerExcludingAssessedTax"
SALES = "SalesRevenueNet"
_LT = "LongTermDebtNoncurrent"
_LTC_FIRST = "LongTermDebtCurrent"
_LTC_SECOND = "LongTermDebtAndCapitalLeaseObligationsCurrent"
_COST = "CostOfRevenue"


def _flow(end: str, val: float) -> dict:
    start = (date.fromisoformat(end) - timedelta(days=364)).isoformat()
    return {"start": start, "end": end, "val": val, "form": "10-K", "fp": "FY",
            "filed": f"{int(end[:4]) + 1}-03-01"}


def _instant(end: str, val: float) -> dict:
    return {"end": end, "val": val, "form": "10-K", "fp": "FY", "filed": f"{int(end[:4]) + 1}-03-01"}


def _facts(flow: dict | None = None, inst: dict | None = None) -> dict:
    """``{concept: {end: val}}`` -> companyfacts (flow facts carry a ``start``, instants do not)."""
    gaap = {name: {"units": {"USD": [_flow(e, v) for e, v in series.items()]}}
            for name, series in (flow or {}).items()}
    gaap.update({name: {"units": {"USD": [_instant(e, v) for e, v in series.items()]}}
                 for name, series in (inst or {}).items()})
    return {"entityName": "Synthetic Co", "facts": {"us-gaap": gaap}}


def _s(years, base: float) -> dict:
    """December year ends -> ``base + year``, so a value names the tag that supplied it."""
    return {f"{y}-12-31": float(base + y) for y in years}


def _recs(facts: dict) -> dict:
    return {r["fiscal_year"]: r for r in se.extract_annual(facts)}


def _rev(facts: dict) -> dict:
    return {fy: r["revenue"] for fy, r in _recs(facts).items() if r["revenue"] is not None}


def _expect(**by_base) -> dict:
    """``_expect(**{"10000": range(2017, 2025), "20000": [2025]})`` -> {year: base + year}."""
    return {str(y): float(int(base) + y) for base, years in by_base.items() for y in years}


# ── the tag switch keeps the old tag's contiguous history ───────────────────

def test_a_contiguous_history_below_the_new_tag_is_restored():
    facts = _facts(flow={SALES: _s(range(2017, 2025), 10000), REV: _s([2025, 2026], 20000)})
    assert _rev(facts) == _expect(**{"10000": range(2017, 2025), "20000": [2025, 2026]})


def test_a_one_year_new_tag_gets_the_whole_old_history_below_it():
    facts = _facts(flow={SALES: _s(range(2017, 2026), 10000), REV: _s([2026], 20000)})
    assert _rev(facts) == _expect(**{"10000": range(2017, 2026), "20000": [2026]})


def test_a_missing_year_below_the_primary_is_never_bridged():
    # KTCC shape: the old tag stops at 2024, the new tag starts at 2026. 2025 is in neither.
    facts = _facts(flow={SALES: _s(range(2017, 2025), 10000), REV: _s([2026], 20000)})
    assert _rev(facts) == _expect(**{"20000": [2026]})


def test_the_chain_crosses_two_old_tags():
    facts = _facts(flow={REV: _s([2025, 2026], 10000), RFC: _s([2023, 2024], 20000),
                         SALES: _s([2021, 2022], 30000)})
    assert _rev(facts) == _expect(**{"30000": [2021, 2022], "20000": [2023, 2024],
                                     "10000": [2025, 2026]})


# ── holes inside the primary's span ─────────────────────────────────────────

def test_a_hole_inside_the_primary_span_is_filled_and_the_primary_keeps_its_own_years():
    facts = _facts(flow={REV: _s([2019, 2021, 2022], 20000), SALES: _s([2018, 2020, 2021], 10000)})
    assert _rev(facts) == _expect(**{"10000": [2018, 2020], "20000": [2019, 2021, 2022]})


@pytest.mark.parametrize("old_years, filled", [([2019], False), ([2019, 2020], True)])
def test_a_two_year_hole_is_filled_only_when_the_whole_run_closes(old_years, filled):
    facts = _facts(flow={REV: _s([2018, 2021, 2022], 20000), SALES: _s(old_years, 10000)})
    expected = {"20000": [2018, 2021, 2022]}
    if filled:
        expected["10000"] = old_years
    assert _rev(facts) == _expect(**expected)


def test_a_hole_candidate_must_be_adjacent_to_the_older_neighbour():
    # 2020 ends one year before the 2021 year end but 549 days after the 2019 one (a June year end).
    facts = _facts(flow={REV: {"2019-06-30": 1.0, "2021-12-31": 2.0}, SALES: {"2020-12-31": 5.0}})
    assert _rev(facts) == {"2019": 1.0, "2021": 2.0}


def test_a_hole_candidate_must_be_adjacent_to_the_newer_neighbour():
    facts = _facts(flow={REV: {"2019-12-31": 1.0, "2021-06-30": 2.0}, SALES: {"2020-12-31": 5.0}})
    assert _rev(facts) == {"2019": 1.0, "2021": 2.0}


# ── conflicts ───────────────────────────────────────────────────────────────

def test_on_a_conflict_the_primary_wins_even_when_the_other_tag_is_earlier_in_the_list():
    facts = _facts(flow={REV: _s([2023, 2024], 10000), RFC: _s([2023, 2024, 2025], 20000)})
    assert _rev(facts) == _expect(**{"20000": [2023, 2024, 2025]})


def test_two_backfill_tags_on_one_year_resolve_in_list_order():
    facts = _facts(flow={SALES: _s([2024, 2025], 30000), REV: _s([2022, 2023], 10000),
                         RFC: _s([2022, 2023], 20000)})
    assert _rev(facts) == _expect(**{"10000": [2022, 2023], "30000": [2024, 2025]})


def test_a_candidate_whose_end_fails_is_skipped_for_the_next_tag():
    facts = _facts(flow={RFC: _s([2024, 2025], 20000), REV: {"2023-06-30": 1.0},
                         SALES: {"2023-12-31": 3.0}})
    rec = _recs(facts)["2023"]
    assert rec["revenue"] == 3.0
    assert rec["period_ends"]["revenue"] == "2023-12-31"


# ── the end-date guard (52/53-week and fiscal-year-end changes) ─────────────

def test_a_52_53_week_boundary_collision_is_not_chained():
    # The old tag's year ending 2015-01-03 is the FY2014 of a 52/53-week filer (``_year_key``), 728 days
    # before the primary's earliest year end: no FY2015 lies between, so nothing is chained.
    facts = _facts(flow={REV: {"2016-12-31": 1.0, "2017-12-30": 2.0, "2018-12-29": 3.0},
                         SALES: {"2015-01-03": 9.0}})
    assert _rev(facts) == {"2016": 1.0, "2017": 2.0, "2018": 3.0}


def test_a_52_53_week_chain_with_364_and_371_day_steps_is_added():
    facts = _facts(flow={REV: {"2024-12-28": 4.0},
                         SALES: {"2023-12-30": 3.0, "2022-12-24": 2.0, "2021-12-25": 1.0}})
    assert _rev(facts) == {"2021": 1.0, "2022": 2.0, "2023": 3.0, "2024": 4.0}


def test_a_fiscal_year_end_change_at_the_boundary_stops_the_chain():
    # December year ends, then June: 182 days between 2019-12-31 and 2020-06-30.
    facts = _facts(flow={REV: {"2020-06-30": 4.0, "2021-06-30": 5.0},
                         SALES: _s([2017, 2018, 2019], 10000)})
    assert _rev(facts) == {"2020": 4.0, "2021": 5.0}


@pytest.mark.parametrize("days, added", [(349, False), (350, True), (380, True), (381, False)])
def test_the_adjacency_window_is_350_to_380_days(days, added):
    older = date(2022, 6, 15)
    newer = older + timedelta(days=days)
    facts = _facts(flow={REV: {newer.isoformat(): 2.0}, SALES: {older.isoformat(): 1.0}})
    assert _rev(facts) == ({"2022": 1.0, "2023": 2.0} if added else {"2023": 2.0})


def test_an_unparseable_end_is_never_added():
    bad = {"units": {"USD": [{"start": "2022-01-01", "end": "2023-99-99", "val": 3.0, "form": "10-K",
                              "fp": "FY", "filed": "2024-03-01"}]}}
    facts = _facts(flow={REV: {"2024-12-31": 4.0}})
    facts["facts"]["us-gaap"][SALES] = bad
    assert _rev(facts) == {"2024": 4.0}


def test_a_backfilled_value_carries_the_end_of_the_fact_that_supplied_it():
    facts = _facts(flow={REV: {"2024-12-28": 4.0}, SALES: {"2023-12-30": 3.0}})
    recs = _recs(facts)
    assert recs["2023"]["period_ends"]["revenue"] == "2023-12-30"
    assert recs["2024"]["period_ends"]["revenue"] == "2024-12-28"


# ── what must not change ────────────────────────────────────────────────────

def test_one_concept_is_never_filled_from_itself():
    facts = _facts(flow={REV: _s([2017, 2019, 2020], 10000)})
    assert _rev(facts) == _expect(**{"10000": [2017, 2019, 2020]})


def test_one_concept_covering_all_years_is_unchanged():
    facts = _facts(flow={REV: _s(range(2017, 2027), 10000)})
    assert _rev(facts) == _expect(**{"10000": range(2017, 2027)})


def _q3m(end: str, val: float) -> dict:
    start = (date.fromisoformat(end) - timedelta(days=90)).isoformat()
    return {"start": start, "end": end, "val": val, "form": "10-Q", "fp": "Q2", "filed": f"{end[:4]}-08-01"}


def _quarters(**tags: dict) -> dict:
    facts = {"entityName": "Synthetic Co", "facts": {"us-gaap": {
        name: {"units": {"USD": [_q3m(e, v) for e, v in series.items()]}} for name, series in tags.items()}}}
    return {r["period"]: r["revenue"] for r in se.extract_quarterly(facts) if r["revenue"] is not None}


# ── unknown-rules F (avo, 11 Dec 2026): quarters under an older tag fill the quarterly pick ──

def test_quarters_below_the_new_tag_are_restored():
    # the new tag restates the year-ago quarter (2022-09-30), so the two tags are seen to be one quantity
    got = _quarters(**{SALES: {"2022-03-31": 1.0, "2022-06-30": 2.0, "2022-09-30": 3.0},
                       REV: {"2022-09-30": 3.0, "2022-12-31": 4.0}})
    assert got == {"2022-03-31": 1.0, "2022-06-30": 2.0, "2022-09-30": 3.0, "2022-12-31": 4.0}
    # a tag that shares no quarter with the pick, or disagrees on one, never fills
    assert _quarters(**{SALES: {"2022-03-31": 1.0, "2022-06-30": 2.0},
                        REV: {"2022-09-30": 3.0, "2022-12-31": 4.0}}) == {"2022-09-30": 3.0, "2022-12-31": 4.0}
    assert _quarters(**{SALES: {"2022-06-30": 2.0, "2022-09-30": 3.1},          # 3.3 % apart: another quantity
                        REV: {"2022-09-30": 3.0, "2022-12-31": 4.0}}) == {"2022-09-30": 3.0, "2022-12-31": 4.0}
    # a missing quarter below the pick is never bridged
    got = _quarters(**{SALES: {"2021-12-31": 1.0, "2022-03-31": 2.0, "2022-09-30": 3.0},
                       REV: {"2022-09-30": 3.0, "2022-12-31": 4.0}})
    assert got == {"2022-09-30": 3.0, "2022-12-31": 4.0}
    # the pick keeps every quarter it holds
    got = _quarters(**{REV: {"2022-03-31": 1.0, "2022-06-30": 2.0},
                       SALES: {"2022-03-31": 7.0, "2022-06-30": 8.0, "2022-09-30": 9.0}})
    assert got == {"2022-03-31": 7.0, "2022-06-30": 8.0, "2022-09-30": 9.0}      # SALES is newest: the pick
    got = _quarters(**{RFC: {"2022-03-31": 1.0, "2022-06-30": 2.0}, REV: {"2022-06-30": 5.0}})
    assert got == {"2022-03-31": 1.0, "2022-06-30": 2.0}
    # a tag that agrees within the tolerance fills, and the pick still keeps its own value
    got = _quarters(**{RFC: {"2022-06-30": 2.00, "2022-09-30": 3.0}, REV: {"2022-03-31": 1.0, "2022-06-30": 2.01}})
    assert got == {"2022-03-31": 1.0, "2022-06-30": 2.00, "2022-09-30": 3.0}
    # two zeros on the shared quarter prove nothing (Gemini review 5)
    got = _quarters(**{RFC: {"2022-06-30": 0.0, "2022-09-30": 3.0}, REV: {"2022-03-31": 500.0, "2022-06-30": 0.0}})
    assert got == {"2022-06-30": 0.0, "2022-09-30": 3.0}


def test_a_hole_inside_the_pick_is_filled_only_when_the_run_closes_it():
    # CRMD's shape: the new tag restates the older quarters but not the Q4 the old tag derived from its 10-K
    pick = {"2025-03-31": 30.0, "2025-06-30": 31.0, "2025-09-30": 32.0, "2026-03-31": 40.0}
    assert _quarters(**{RFC: pick, REV: {"2025-12-31": 9.0, "2025-09-30": 32.0}}) == {**pick, "2025-12-31": 9.0}
    # a two-quarter hole with one other-tag quarter stays a hole
    hole = {"2025-03-31": 30.0, "2026-03-31": 40.0}
    assert _quarters(**{RFC: hole, REV: {"2025-03-31": 30.0, "2025-06-30": 9.0}}) == hole


def test_a_filled_quarter_keeps_its_own_tags_year_to_date():
    # ``ytd_incomplete_prior2`` on CRMD: the 9M fact two years back lived under the old tag only
    def f(start, end, val, filed):
        return {"start": start, "end": end, "val": val, "form": "10-Q", "fp": "Q3", "filed": filed}
    facts = {"entityName": "Synthetic Co", "facts": {"us-gaap": {
        REV: {"units": {"USD": [f("2024-01-01", "2024-09-30", 12.0, "2024-10-30"),
                                f("2024-07-01", "2024-09-30", 11.0, "2024-10-30"),
                                {**f("2024-01-01", "2024-12-31", 43.0, "2025-03-25"), "form": "10-K", "fp": "FY"},
                                f("2025-01-01", "2025-03-31", 39.0, "2025-05-06")]}},   # restated under RFC
        RFC: {"units": {"USD": [f("2025-01-01", "2025-03-31", 39.0, "2026-05-14"),
                                f("2025-04-01", "2025-06-30", 40.0, "2026-08-13"),
                                f("2025-07-01", "2025-09-30", 104.0, "2026-11-12")]}}}}}
    rec = {r["period"]: r for r in se.extract_quarterly(facts)}
    assert (rec["2024-09-30"]["revenue"], rec["2024-12-31"]["revenue"]) == (11.0, 31.0)    # Q4 = FY - 9M, one tag
    q = se._quarterly_facts(facts, se.CONCEPTS["revenue"][0], "USD")
    assert q["2024-09-30"].info["ytd"] == {"months": 9, "start": "2024-01-01", "val": 12.0}


def test_the_newest_record_never_changes_when_an_older_tag_is_added():
    base = {REV: _s([2025, 2026], 20000)}
    with_old = {**base, SALES: _s(range(2017, 2025), 10000)}
    assert se.extract_annual(_facts(flow=with_old))[-1] == se.extract_annual(_facts(flow=base))[-1]


def test_total_debt_gains_a_backfilled_current_portion_in_existing_records_too():
    # 2021 and 2022 are existing records (the long-term debt is there already): the derived total_debt of
    # such a record moves by exactly the backfilled current portion. The newest record (2024) is the pick's
    # own and is never touched: it is the one the readers take.
    inst = {_LT: {f"{y}-12-31": 100.0 for y in range(2021, 2025)},
            _LTC_FIRST: {"2021-12-31": 5.0, "2022-12-31": 6.0},
            _LTC_SECOND: {"2023-12-31": 7.0, "2024-12-31": 8.0}}
    recs = _recs(_facts(inst=inst))
    assert {y: recs[y]["lt_debt"] for y in ("2021", "2022", "2023", "2024")} == dict.fromkeys(
        ("2021", "2022", "2023", "2024"), 100.0)
    assert {y: recs[y]["total_debt"] for y in ("2021", "2022", "2023", "2024")} == {
        "2021": 105.0, "2022": 106.0, "2023": 107.0, "2024": 108.0}


def test_the_gross_margin_pairing_still_needs_the_same_end():
    flow = {REV: {"2024-12-31": 100.0}, SALES: {"2022-12-31": 80.0, "2023-12-31": 90.0},
            _COST: {"2022-12-30": 40.0, "2023-12-31": 45.0, "2024-12-31": 50.0}}
    recs = _recs(_facts(flow=flow))
    assert recs["2023"]["gross_profit"] == 45.0 and recs["2023"]["gross_profit_derived"] is True
    assert recs["2024"]["gross_profit"] == 50.0
    assert recs["2022"]["gross_profit"] is None  # cost ends 2022-12-30, restored revenue 2022-12-31


# ── property: today's pick is only ever extended ────────────────────────────

_REVENUE_TAGS = se.CONCEPTS["revenue"][0]
_INCLUDING_TAX = "RevenueFromContractWithCustomerIncludingAssessedTax"
# The add-only tags (#435, and the utility total of #105): they may only ADD years, whatever their number.
_ADD_ONLY_TAGS = [t for t in _REVENUE_TAGS if t in se._ADD_ONLY_CONCEPTS]
_OLD_REVENUE_TAGS = tuple(t for t in _REVENUE_TAGS if t not in se._ADD_ONLY_CONCEPTS)


def _pick_parts(facts: dict) -> tuple[dict, dict]:
    """``(primary, backfilled)`` of today's pick over the THREE older revenue tags, as at 6250a89.

    One series wins: the newest year, then the longest, then list order; ``_backfill_history``
    extends it with the other OLD tags' holes and contiguous runs. The including-tax tag (#435) is
    left out on purpose: it may only ADD years to this result, never change one it holds, which is
    the regression this oracle has to catch.
    """
    best: dict = {}
    found: list = []
    for concept in _OLD_REVENUE_TAGS:
        series = se._annual_facts(facts, [concept], "USD")
        if not series:
            continue
        found.append(series)
        if not best or max(series) > max(best) or (max(series) == max(best) and len(series) > len(best)):
            best = series
    return best, (se._backfill_history(best, found) if best else best)


def _today_pick(facts: dict) -> dict:
    """The 6250a89 pick: the primary series plus the years ``_backfill_history`` added."""
    return _pick_parts(facts)[1]


def _days(newer_end: str, older_end: str) -> int:
    return (date.fromisoformat(newer_end) - date.fromisoformat(older_end)).days


def _random_facts(rng: random.Random) -> dict:
    flow = {}
    for tag in _REVENUE_TAGS:
        if rng.random() < 0.3:
            continue
        first = rng.randint(2012, 2020)
        years = [y for y in range(first, first + rng.randint(1, 10)) if rng.random() > 0.15]
        series = {}
        for y in years:
            roll = rng.random()
            end = (f"{y}-06-30" if roll < 0.08 else f"{y}-01-03" if roll < 0.14
                   else f"{y}-12-27" if roll < 0.30 else f"{y}-12-31")
            series[end] = float(rng.randint(1, 10 ** 6))
        if series:
            flow[tag] = series
    return _facts(flow=flow)


@pytest.mark.parametrize("seed", range(600))
def test_property_todays_pick_is_only_ever_extended(seed):
    facts = _random_facts(random.Random(seed))
    primary, old = _pick_parts(facts)  # the three old tags only: the 6250a89 pick
    inc = se._annual_facts(facts, _ADD_ONLY_TAGS, "USD")  # what the add-only tags report
    new = se._annual_facts(facts, _REVENUE_TAGS, "USD")
    assert {y: new[y] for y in old} == old  # no year the old tags hold changes, value or end
    if not old:  # the target class: no old tag, so the including-tax series IS the primary
        assert new == inc
        return
    assert set(new) == set(old) | set(inc)  # the new tag only ADDS years ...
    assert all(new[y] == inc[y] for y in set(new) - set(old))  # ... with its own values
    # #246 still governs the years _backfill_history added (neither the primary's nor the #435 tag's):
    # they sit below or inside the primary's span, and no gap is bridged.
    added = set(old) - set(primary)
    assert all(y < min(primary) or min(primary) < y < max(primary) for y in added)  # nothing above, only holes and below
    primary_pairs = set(zip(sorted(primary), sorted(primary)[1:]))
    merged = sorted(old)
    assert all((a, b) in primary_pairs for a, b in zip(merged, merged[1:]) if int(b) - int(a) > 1)  # no new gap
    for y in added:  # every added year ends one fiscal year from each neighbour that exists
        for neighbour in (str(int(y) - 1), str(int(y) + 1)):
            if neighbour in old:
                older, newer = sorted((y, neighbour))
                assert 350 <= _days(old[newer][1], old[older][1]) <= 380


def test_the_property_run_adds_something():
    # Guards the property above against a generator that never exercises the merge.
    grown = backfilled = 0
    for seed in range(600):
        facts = _random_facts(random.Random(seed))
        primary, old = _pick_parts(facts)
        grown += len(se._annual_facts(facts, _REVENUE_TAGS, "USD")) > len(old)
        backfilled += bool(set(old) - set(primary))
    assert grown >= 50
    # ... and against one where the restored #246 assertions would hold vacuously (no added year)
    assert backfilled >= 50



# ── unknown-rules E4 (avo G1, 11 Dec 2026): capex components and partnership equity are add-only ──

_CAPEX = "PaymentsToAcquirePropertyPlantAndEquipment"
_OIL_GAS = "PaymentsToAcquireOilAndGasProperty"
_MACHINES = "PaymentsToAcquireMachineryAndEquipment"


def _capex(flow: dict) -> dict:
    return {fy: r["capex"] for fy, r in _recs(_facts(flow={REV: _s(range(2022, 2026), 1000), **flow})).items()}


def test_a_capex_component_never_replaces_the_total_and_fills_a_year_without_one():
    got = _capex({_CAPEX: {"2023-12-31": 50.0, "2024-12-31": 60.0},
                  _OIL_GAS: {"2023-12-31": 40.0, "2024-12-31": 45.0, "2025-12-31": 528.0}})
    assert (got["2023"], got["2024"], got["2025"]) == (50.0, 60.0, 528.0)    # GPOR: the newest year from the component


def test_capex_components_are_never_summed_the_largest_positive_wins():
    got = _capex({_OIL_GAS: {"2025-12-31": 0.0}, _MACHINES: {"2025-12-31": 30.0},
                  "PaymentsForCapitalImprovements": {"2024-12-31": 0.0}})
    assert got["2025"] == 30.0                                               # a 0 gives way to a positive component
    assert got["2024"] == 0.0                                                # a lone 0 stays 0
    assert _capex({_OIL_GAS: {"2025-12-31": 20.0}, _MACHINES: {"2025-12-31": 30.0}})["2025"] == 30.0
    assert _capex({"PaymentsForCapitalImprovements": {"2025-12-31": -10.0}, _MACHINES: {"2025-12-31": 0.0}})["2025"] == 0.0


def test_partnership_equity_fills_a_year_without_stockholders_equity():
    facts = _facts(flow={REV: _s([2024, 2025], 1000)},
                   inst={"StockholdersEquity": {"2024-12-31": 100.0},
                         "PartnersCapital": {"2024-12-31": 90.0, "2025-12-31": 568.3}})
    got = {fy: r["total_equity"] for fy, r in _recs(facts).items()}
    assert (got["2024"], got["2025"]) == (100.0, 568.3)                      # HESM: the partners' capital, add-only


def test_capex_components_are_never_read_on_quarters():
    def q(end, val):
        start = (date.fromisoformat(end) - timedelta(days=90)).isoformat()
        return {"start": start, "end": end, "val": val, "form": "10-Q", "fp": "Q1", "filed": f"{end[:4]}-05-01"}
    facts = {"entityName": "Synthetic Co", "facts": {"us-gaap": {
        _CAPEX: {"units": {"USD": [q("2025-03-31", 5.0)]}},
        _OIL_GAS: {"units": {"USD": [q("2025-03-31", 4.0), q("2025-06-30", 6.0)]}}}}}
    got = se._quarterly_facts(facts, se.CONCEPTS["capex"][0], "USD")
    assert {e: v[0] for e, v in got.items()} == {"2025-03-31": 5.0}           # newer and longer, still never picked
    del facts["facts"]["us-gaap"][_CAPEX]
    # without a total, no component is read on quarters: the Rule of 40 reads the year (Gemini review 3)
    assert se._quarterly_facts(facts, se.CONCEPTS["capex"][0], "USD") == {}


# ── unknown-rules E4, case B: the year key of a 52/53-week year that ends in early January ──

def test_a_year_ending_in_the_first_week_of_january_is_keyed_to_the_year_before():
    # CAKE's shape: FY2022 ended 2023-01-03 and FY2023 2023-01-02 + 362 days; KTB's FY2025 ended 2026-01-03
    facts = _facts(flow={REV: {"2022-01-04": 1.0, "2023-01-03": 2.0, "2023-12-30": 3.0, "2024-12-28": 4.0,
                               "2026-01-03": 5.0}})
    assert _rev(facts) == {"2021": 1.0, "2022": 2.0, "2023": 3.0, "2024": 4.0, "2025": 5.0}
    assert {fy: r["period_ends"]["revenue"] for fy, r in _recs(facts).items()}["2025"] == "2026-01-03"


def test_the_key_rule_leaves_other_ends_alone():
    assert [se._year_key(e) for e in ("2025-01-04", "2025-01-31", "2024-12-31", "2025-06-30", "2025-01-03")] == [
        "2025", "2025", "2024", "2025", "2024"]
    # a fiscal-year change from June to early January keeps the January year on its own key (Grok review)
    facts = _facts(flow={REV: {"2023-06-30": 900.0, "2024-06-30": 1_000.0, "2025-01-03": 400.0}})
    assert _rev(facts) == {"2023": 900.0, "2024": 1_000.0, "2025": 400.0}
    # a 52-week year anchored near 7 January keeps its calendar keys (Gemini review 6)
    facts = _facts(flow={REV: {"2021-01-09": 1.0, "2022-01-08": 2.0, "2023-01-07": 3.0, "2024-01-06": 4.0}})
    assert _rev(facts) == {"2021": 1.0, "2022": 2.0, "2023": 3.0, "2024": 4.0}


def test_an_opening_balance_on_a_spill_day_never_replaces_the_year_end_balance():
    # Gemini review 2: an instant dated 2025-01-02 in the FY2025 10-K (keyed 2024) against the FY2024 balance
    def inst(end, val, filed):
        return {"end": end, "val": val, "form": "10-K", "fp": "FY", "filed": filed}
    facts = {"entityName": "Synthetic Co", "facts": {"us-gaap": {
        REV: {"units": {"USD": [_flow("2024-12-31", 100.0), _flow("2025-12-31", 110.0)]}},
        "Assets": {"units": {"USD": [inst("2024-12-31", 1_000.0, "2025-02-20"), inst("2025-01-02", 50.0, "2026-02-20"),
                                     inst("2025-12-31", 1_100.0, "2026-02-20")]}}}}}
    got = {fy: (r["total_assets"], r["period_ends"]["total_assets"]) for fy, r in _recs(facts).items()}
    assert got["2024"] == (1_000.0, "2024-12-31") and got["2025"] == (1_100.0, "2025-12-31")
    # one filing, two ends under one key: the later end
    facts = _facts(flow={REV: {"2023-01-03": 2.0}})
    facts["facts"]["us-gaap"][REV]["units"]["USD"].append({**_flow("2022-12-27", 1.0), "filed": "2024-03-01"})
    assert _rev(facts) == {"2022": 2.0}
