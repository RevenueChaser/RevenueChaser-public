"""An unknown open interest or expected move is not 0 in the pre-score (#3405): a name keeps its place by what is known of it.
Offline, made-up rows."""
import pytest

from revenuechaser.module_earnings_radar import pipeline
from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline

ROW = {"call_volume": 1500, "put_volume": 500, "call_premium": 600_000, "put_premium": 400_000}
#: The least the gates let through, where the move weighs most against the other three.
LEAST = {"call_volume": 300, "put_volume": 200, "call_premium": 30_000, "put_premium": 20_000}


def _pipe(row=ROW, **names) -> EarningsPipeline:
    """``NAME=(open interest, move as a ratio)``; None is unknown, and an unknown move is that of a report that is out."""
    p = EarningsPipeline(list(names), cal_meta={})
    p._screener_cache = {t: {**row, "total_open_interest": oi, **({"report_out": True} if move is None else {"expected_move_perc": move})}
                         for t, (oi, move) in names.items()}
    return p


def _scores(row=ROW, **names) -> dict:
    p = _pipe(row, **names)
    p.preselect(set())
    assert {o for o, _ in p._filter_outcome.values()} == {"passed"}
    return p._pre_scores


def test_an_unknown_open_interest_is_left_out_of_the_pre_score():
    assert _scores(ZQKNOWN=(100_000, 0.05), ZQNONE=(None, 0.05)) == {"ZQKNOWN": 9.47, "ZQNONE": 8.59}   # as 0: 6.01


def test_an_unknown_move_counts_as_the_days_median_known_move():
    got = _scores(ZQOUT=(100_000, None), ZQLOW=(100_000, 0.02), ZQMID=(100_000, 0.05), ZQHIGH=(100_000, 0.20))
    assert got["ZQOUT"] == got["ZQMID"] == 9.47                         # as 0: 8.88
    assert got["ZQLOW"] < got["ZQOUT"] < got["ZQHIGH"]


@pytest.mark.parametrize("row, oi", [(ROW, 100_000), (LEAST, 200)])
def test_an_unknown_move_stands_between_the_smallest_and_the_largest_the_gates_let_through(row, oi):
    got = _scores(row, ZQOUT=(oi, None), ZQLOW=(oi, 0.016), ZQMID=(oi, 0.08), ZQHIGH=(oi, 0.25))
    assert got["ZQLOW"] < got["ZQOUT"] < got["ZQHIGH"]


def test_both_unknown_takes_the_median_move_and_leaves_the_open_interest_out():
    got = _scores(ZQBOTH=(None, None), ZQMID=(100_000, 0.05), ZQNONE=(None, 0.05))
    assert got["ZQBOTH"] == got["ZQNONE"] == 8.59


def test_with_no_known_move_that_day_the_names_still_rank_by_the_rest():
    assert _scores(ZQAA=(100_000, None), ZQBB=(None, None)) == {"ZQAA": 8.88, "ZQBB": 7.75}


def test_only_the_unknown_is_spared_a_zero_open_interest_and_a_small_move_still_fail_the_gate():
    p = _pipe(ZQZERO=(0, 0.05), ZQSMALL=(600, 0.01), ZQNONE=(None, 0.05))
    assert p.preselect(set()) == ["ZQNONE"]
    assert p._filter_outcome["ZQZERO"] == ("excluded", ["OI"]) and p._filter_outcome["ZQSMALL"] == ("excluded", ["EM<1.5%"])
    assert p._pre_scores == {"ZQZERO": 0.0, "ZQSMALL": 0.0, "ZQNONE": 8.59}


def test_past_the_cap_the_name_is_not_dropped_for_what_nobody_knows(monkeypatch):
    monkeypatch.setattr(pipeline, "MAX_DEEP_CHECKS_PER_DAY", 1)
    picked = [_pipe(ZQKNOWN=(known, 0.05), ZQNONE=(None, 0.05)).preselect(set()) for known in (600, 100_000)]
    assert picked == [["ZQNONE"], ["ZQKNOWN"]]
