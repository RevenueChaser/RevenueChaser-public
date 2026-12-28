"""The cross-asset derivatives stress block (#64): both rule versions on real CFTC rows, DEGRADED, the wiring."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from revenuechaser.module_welcome import stress, widgets
from revenuechaser.rcdata import needs

FIXTURE = Path(__file__).parent / "fixtures" / "cot_stress_k6_2026-08-11.json"
SAMPLE = json.loads(FIXTURE.read_text(encoding="utf-8"))
#: The Friday CFTC published the positions of Tuesday 11 Aug 2026.
PUBLISHED = date(2026, 8, 14)
#: v1's benchmark week holds v1's four contracts only, so the tests on it name the rules they are about.
V1 = stress.rules("v1")
WIDE = json.loads((FIXTURE.parent / "cot_stress_v2_2026-12-01.json").read_text(encoding="utf-8"))
WIDE_PUBLISHED = date(2026, 12, 4)


def _rows(shift_energy_weeks: int = 0, sample: dict = SAMPLE) -> list[dict]:
    out = []
    for sid, values in sample["series"].items():
        shift = timedelta(weeks=shift_energy_weeks if ":disagg:" in sid else 0)
        out += [{"series_id": sid, "obs_date": date.fromisoformat(d) - shift, "value": float(v), "source": "cftc",
                 "fetched_at": 1.0} for d, v in zip(sample["dates"], values)]
    return out


def test_the_real_rows_of_the_k6_week_give_the_benchmark_composite():
    """Slice 1 measured 0.393 (rates 0.628, energy 0.158) for the report the K6 sheet scored 0.40, Low."""
    part = stress.stress_part(_rows(), PUBLISHED, V1)
    rates, energy = part["legs"]
    assert (rates["leg"], energy["leg"]) == ("rates", "energy")
    assert rates["z"] == pytest.approx(0.6283, abs=1e-4) and energy["z"] == pytest.approx(0.1585, abs=1e-4)
    assert part["composite"] == pytest.approx(0.3934, abs=1e-4)
    assert part["regime"] == "Low" and part["degraded_reasons"] == []
    assert rates["as_of"] == energy["as_of"] == part["as_of"] == "2026-08-11"
    assert {c["code"]: c["z"] for c in rates["contracts"]} == pytest.approx(
        {"042601": 2.749, "043602": -0.628, "020601": 0.548}, abs=1e-3)
    assert part["rules_version"] == "v1" and part["window_weeks"] == 104


def test_the_wider_rules_score_every_named_contract_and_v1_keeps_its_four():
    """Positions of 1 Dec 2026, the example avo was shown on 23 Dec 2026: v1 1.66 Extreme, v2 1.26 High."""
    rows = _rows(sample=WIDE)
    new, old = stress.stress_part(rows, WIDE_PUBLISHED), stress.stress_part(rows, WIDE_PUBLISHED, V1)
    assert (new["rules_version"], new["regime"]) == ("v2", "High")
    assert new["composite"] == pytest.approx(1.257, abs=1e-3)
    assert [len(leg["contracts"]) for leg in new["legs"]] == [6, 3]
    assert (old["rules_version"], old["regime"]) == ("v1", "Extreme")
    assert old["composite"] == pytest.approx(1.665, abs=1e-3)
    assert [len(leg["contracts"]) for leg in old["legs"]] == [3, 1]


def test_a_week_with_two_reports_counts_once_in_the_window():
    """#3020: the CFTC reports twice a week since 14 Dec 2026. The window is 104 weeks, so an extra report earlier in a
    week changes nothing: the week is its newest one."""
    rows = _rows(sample=WIDE)
    extra = [{**r, "obs_date": r["obs_date"] - timedelta(days=1), "value": r["value"] * 3} for r in rows
             if r["obs_date"].weekday() == 1 and r["obs_date"] > date(2026, 6, 1)]
    assert extra
    assert stress.stress_part(rows + extra, WIDE_PUBLISHED) == stress.stress_part(rows, WIDE_PUBLISHED)


def test_a_week_whose_newest_report_lacks_a_contract_keeps_its_complete_one():
    rows = _rows(sample=WIDE)
    later = [{**r, "obs_date": date(2026, 12, 3)} for r in rows
             if r["obs_date"] == date(2026, 12, 1) and ":023651:" not in r["series_id"]]
    energy = stress.stress_part(rows + later, WIDE_PUBLISHED)["legs"][1]
    assert energy == stress.stress_part(rows, WIDE_PUBLISHED)["legs"][1]


def test_a_named_contract_with_no_row_degrades_its_leg_instead_of_shrinking_it():
    part = stress.stress_part([r for r in _rows(sample=WIDE) if ":023651:" not in r["series_id"]], WIDE_PUBLISHED)
    rates, energy = part["legs"]
    assert part["regime"] == stress.DEGRADED and part["composite"] is None
    assert energy["z"] is None and rates["z"] is not None
    assert part["degraded_reasons"] == ["Energy: 023651 missing or with fewer than 104 weeks"]
    assert [c["z"] is None for c in energy["contracts"]] == [False, True, False]


def test_a_stale_leg_is_degraded_with_no_number_and_each_leg_keeps_its_own_date():
    part = stress.stress_part(_rows(shift_energy_weeks=3), PUBLISHED, V1)
    rates, energy = part["legs"]
    assert part["regime"] == stress.DEGRADED and part["composite"] is None
    assert (rates["as_of"], rates["stale"]) == ("2026-08-11", False)
    assert (energy["as_of"], energy["stale"]) == ("2026-07-21", True)
    assert energy["z"] is not None, "the leg's own z is still shown; only the composite is withheld"
    assert len(part["degraded_reasons"]) == 1 and part["degraded_reasons"][0].startswith("Energy")


def test_both_legs_old_against_a_later_day_is_degraded():
    part = stress.stress_part(_rows(), PUBLISHED + timedelta(weeks=3), V1)
    assert part["regime"] == stress.DEGRADED and part["composite"] is None
    assert all(leg["stale"] for leg in part["legs"])


def test_a_leg_short_of_the_window_or_missing_is_degraded():
    short = [r for r in _rows() if r["obs_date"] > date(2024, 9, 1) or ":tff:" in r["series_id"]]
    part = stress.stress_part(short, PUBLISHED, V1)
    assert part["regime"] == stress.DEGRADED and part["legs"][1]["z"] is None
    assert part["legs"][1]["as_of"] == "2026-08-11"
    gone = stress.stress_part([r for r in _rows() if ":tff:" in r["series_id"]], PUBLISHED, V1)
    assert gone["regime"] == stress.DEGRADED and gone["legs"][1]["as_of"] is None


def test_a_leg_with_one_side_of_every_contract_is_degraded_not_an_error():
    """#2262 F4: no net week at all is a leg with no date, not an IndexError."""
    one_sided = [r for r in _rows() if ":disagg:" not in r["series_id"] or "_long" in r["series_id"].split(":")[3]]
    part = stress.stress_part(one_sided, PUBLISHED, V1)
    assert part["regime"] == stress.DEGRADED and part["composite"] is None
    assert part["legs"][1]["as_of"] is None and part["legs"][0]["as_of"] == "2026-08-11"


def test_no_stored_row_is_no_part():
    assert stress.stress_part([], PUBLISHED) is None


@pytest.mark.parametrize("value, word", [(0.0, "Low"), (0.4999, "Low"), (0.5, "Medium"), (1.0, "High"),
                                         (1.4999, "High"), (1.5, "Extreme"), (9.0, "Extreme"), (None, "DEGRADED")])
def test_the_regime_words_follow_the_versioned_thresholds(value, word):
    assert stress.regime(value, stress.rules()) == word


def test_the_need_names_exactly_the_series_the_legs_read():
    rule = stress.rules()
    ids = needs.NEEDS[stress.NEED].filter_values
    assert set(WIDE["series"]) == set(ids)
    assert {(sid.split(":")[1], sid.split(":")[2]) for sid in ids} == {
        (leg["report"], code) for leg in rule["legs"] for code in stress.contracts(leg)}
    assert {sid.split(":")[1] for sid in ids} == {leg["report"] for leg in rule["legs"]}
    assert sum(leg["weight"] for leg in rule["legs"]) == pytest.approx(1.0)


def test_the_welcome_parts_carry_the_block_read_through_the_need():
    import duckdb

    from revenuechaser.rcdata import scaffold, serving
    scaffold.create_empty("market")
    con = duckdb.connect(str(serving.live_path("market")))
    con.executemany("INSERT INTO market_series (series_id, obs_date, source, value) VALUES (?, ?, ?, ?)",
                    [(r["series_id"], r["obs_date"], "cftc", r["value"]) for r in _rows(sample=WIDE)]
                    + [("cftc:tff:13874A:lev_money_positions_long", date(2026, 12, 1), "cftc", 1.0)])
    con.close()
    now = datetime(2026, 12, 4, 22, 0, tzinfo=timezone.utc).timestamp()
    part = widgets.parts(now)[widgets.STRESS]
    assert part["regime"] == "High" and part["composite"] == pytest.approx(1.257, abs=1e-3)
    assert widgets.payload(widgets.parts(now), "t")["parts"][widgets.STRESS] == "2026-12-01"
