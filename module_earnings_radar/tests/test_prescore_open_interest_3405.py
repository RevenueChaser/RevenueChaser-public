"""An unknown open interest is not 0 in the pre-score (#3405): the name keeps its place by what is known of it. Offline, made-up rows."""
import pytest

from revenuechaser.module_earnings_radar import pipeline
from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline

ROW = {"call_volume": 1500, "put_volume": 500, "call_premium": 600_000, "put_premium": 400_000}


def _pipe(**open_interest) -> EarningsPipeline:
    p = EarningsPipeline(list(open_interest), cal_meta={t: {"expected_move_perc": 0.05} for t in open_interest})
    p._screener_cache = {t: {**ROW, "total_open_interest": oi} for t, oi in open_interest.items()}
    return p


def test_an_unknown_open_interest_is_left_out_of_the_pre_score():
    p = _pipe(ZQKNOWN=100_000, ZQNONE=None)
    p.preselect(set())
    assert p._pre_scores == {"ZQKNOWN": 9.47, "ZQNONE": 8.59}          # the second counted as 0: 6.01


def test_a_zero_open_interest_is_known_and_still_fails_the_gate():
    p = _pipe(ZQZERO=0)
    assert p.preselect(set()) == [] and p._filter_outcome["ZQZERO"] == ("excluded", ["OI"])


@pytest.mark.parametrize("known, first", [(600, "ZQNONE"), (100_000, "ZQKNOWN")])
def test_past_the_cap_the_name_is_not_dropped_for_what_nobody_knows(monkeypatch, known, first):
    monkeypatch.setattr(pipeline, "MAX_DEEP_CHECKS_PER_DAY", 1)
    p = _pipe(ZQKNOWN=known, ZQNONE=None)
    assert p.preselect(set()) == [first]
