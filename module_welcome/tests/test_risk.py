"""The risk-on / risk-off score (#1820 step 6): the rule on invented series, the withheld score, the log, the wiring."""
from __future__ import annotations

import gzip
import hashlib
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from revenuechaser.core import calendar as mcal
from revenuechaser.core import rawstore
from revenuechaser.core import v2_envelope as env
from revenuechaser.module_welcome import build, risk, widgets
from revenuechaser.rcdata import needs

END = date(2026, 12, 21)
SERIES = needs.NEEDS[risk.NEED].filter_values


def _sessions(n: int, end: date = END) -> list[date]:
    out, day = [], end
    while len(out) < n:
        if mcal.is_trading_day(day):
            out.append(day)
        day -= timedelta(days=1)
    return out[::-1]


def _rows(n: int = 480, end: date = END, **shape) -> list[dict]:
    """Flat but for a slow rise, every series alike; ``shape`` gives a series its own ``close(i, n)``."""
    return [{"series_id": s, "obs_date": d, "value": shape.get(s, lambda i, n: 100 + i * 0.01)(i, n), "source": "t",
             "fetched_at": 1.0} for s in SERIES for i, d in enumerate(_sessions(n, end))]


def _jump(i, n):
    """Flat with a small wave, then a jump on the last session: its reading is the highest of the window."""
    return 150.0 if i == n - 1 else 100 + (i % 7) * 0.1


def _drop(i, n):
    return 50.0 if i == n - 1 else 100 + (i % 7) * 0.1


ALL_ON = {"SPX": _jump, "VIX": _drop, "BAMLH0A0HYM2": _drop, "AUDJPY": _jump, "COPPERF": _jump}
ALL_OFF = {"SPX": _drop, "VIX": _jump, "BAMLH0A0HYM2": _jump, "AUDJPY": _drop, "COPPERF": _drop}


def _values(part):
    return {i["input"]: i["value"] for i in part["inputs"]}


def test_every_input_at_its_risk_on_end_is_the_top_and_at_its_risk_off_end_the_bottom():
    on, off = risk.risk_part(_rows(**ALL_ON), END), risk.risk_part(_rows(**ALL_OFF), END)
    # A low is rank 1 of 252 (0.4), turned round for the VIX and the spread to 99.6.
    assert _values(on) == {"trend": 100.0, "vix": 99.6, "credit": 99.6, "audjpy": 100.0, "copper_gold": 100.0}
    assert _values(off) == {"trend": 0.4, "vix": 0.0, "credit": 0.0, "audjpy": 0.4, "copper_gold": 0.4}
    assert (on["composite"], on["regime"]) == (100, "Risk-on") and (off["composite"], off["regime"]) == (0, "Risk-off")
    assert on["degraded_reasons"] == [] and len(on["line"]) == risk.LINE_DAYS and on["as_of"] == END.isoformat()


def test_the_score_is_the_equal_weight_mean_and_the_words_name_the_reading():
    part = risk.risk_part(_rows(**{**ALL_ON, "AUDJPY": _drop, "COPPERF": _drop}), END)
    assert part["composite"] == 60 == round((100 + 99.6 + 99.6 + 0.4 + 0.4) / 5) and part["regime"] == "Risk-on"
    what = {i["input"]: i["what"] for i in part["inputs"]}
    assert what["vix"] == "50.0" and what["credit"] == "50.00%"
    assert what["trend"].startswith("+") and what["trend"].endswith("% vs 200-day average")
    assert what["audjpy"].startswith("−") and what["audjpy"].endswith("% over 20 sessions")


def test_an_input_a_day_behind_sets_one_day_for_all_five():
    rows = [r for r in _rows(**ALL_ON) if not (r["series_id"] == "BAMLH0A0HYM2" and r["obs_date"] == END)]
    part = risk.risk_part(rows, END)
    assert {i["as_of"] for i in part["inputs"]} == {part["as_of"]} == {"2026-12-18"}
    assert part["composite"] is not None and _values(part)["vix"] != 99.6, "the VIX of the later day is not mixed in"


def test_a_weekend_or_holiday_row_does_not_move_a_reading():
    rows = _rows(**ALL_ON)
    extra = [{**rows[0], "series_id": s, "obs_date": d, "value": 9.0} for s in ("AUDJPY", "BAMLH0A0HYM2")
             for d in (date(2026, 12, 20), date(2026, 11, 26))]                 # a Sunday, Thanksgiving
    assert risk.risk_part(rows + extra, END) == risk.risk_part(rows, END)


@pytest.mark.parametrize("keep, why", [
    (lambda r, days: False, "no rows"),
    (lambda r, days: r["obs_date"] in days[-251:], "fewer than 252"),
    (lambda r, days: r["obs_date"] <= date(2026, 12, 11), "newest value 2026-12-11"),
])
def test_a_missing_short_or_stale_input_withholds_the_score_and_is_named(keep, why):
    days = _sessions(480)
    rows = [r for r in _rows(**ALL_ON) if r["series_id"] != "VIX" or keep(r, days)]
    part = risk.risk_part(rows, END)
    assert part["composite"] is None and part["regime"] == "DEGRADED" and part["line"] == []
    assert len(part["degraded_reasons"]) == 1 and part["degraded_reasons"][0].startswith(f"VIX: {why}")
    assert [i["input"] for i in part["inputs"] if i["stale"]] == ["vix"] and len(part["inputs"]) == 5
    trend = part["inputs"][0]
    assert (trend["value"], trend["as_of"]) == (100.0, END.isoformat()), "a held input shows its own newest value"


def test_a_window_with_a_hole_in_it_is_not_ranked():
    days = _sessions(480)
    hole = set(days[-60:-45])
    part = risk.risk_part([r for r in _rows(**ALL_ON) if r["series_id"] != "VIX" or r["obs_date"] not in hole], END)
    assert part["composite"] is None and part["degraded_reasons"] == ["VIX: sessions missing in its 252-session window"]


def test_no_stored_row_is_no_part():
    assert risk.risk_part([], END) is None


@pytest.mark.parametrize("value, word", [(0, "Risk-off"), (39, "Risk-off"), (40, "Mixed"), (59, "Mixed"),
                                         (60, "Risk-on"), (100, "Risk-on"), (None, "DEGRADED")])
def test_the_words_follow_the_versioned_thresholds(value, word):
    assert risk.stress.regime(value, risk.rules()) == word


def test_the_need_names_exactly_the_series_the_rule_reads():
    rule = risk.rules()
    assert {s for i in rule["inputs"] for s in i["series"]} == set(SERIES)
    assert sum(i["weight"] for i in rule["inputs"]) == pytest.approx(1.0)


def test_the_logged_version_is_one_fixed_rule():
    """The log's series name carries the version: a changed rule is a new file (``v2``), never an edit of this one."""
    assert risk.rules()["version"] == "v1"
    assert hashlib.sha256(risk.RULES_FILE.read_bytes()).hexdigest() == (
        "7974b450857efcc56da9bca87d0bec748a7f836ca895c40940108fbb42e3eae2")


def _store(rows):
    import duckdb

    from revenuechaser.rcdata import scaffold, serving
    scaffold.create_empty("market")
    con = duckdb.connect(str(serving.live_path("market")))
    con.executemany("INSERT INTO market_series (series_id, obs_date, source, value) VALUES (?, ?, ?, ?)",
                    [(r["series_id"], r["obs_date"], r["source"], r["value"]) for r in rows])
    con.close()


NOW = datetime(2026, 12, 21, 23, 0, tzinfo=timezone.utc).timestamp()


def test_the_part_is_served_through_the_need_and_is_small():
    _store(_rows(**ALL_ON))
    part = widgets.parts(NOW)[widgets.RISK]
    assert part["composite"] == 100
    assert env.part_verdict(widgets.RISK, len(gzip.compress(json.dumps(part).encode()))) == env.OK


def test_a_failed_calculation_leaves_the_other_parts_and_logs_nothing(monkeypatch):
    _store(_rows(**ALL_ON))

    def broken(*_):
        raise ValueError("the holiday table does not cover the year")
    monkeypatch.setattr(risk, "risk_part", broken)
    assert risk.part(END) is None and widgets.RISK not in widgets.parts(NOW) and build._risk(NOW, "r") == 0


def _logged():
    return {(r["series"], str(r["session_date"])): r["close"]
            for r in rawstore.query(f"SELECT * FROM {build.SNAPSHOT} WHERE series LIKE 'RISK%'", db="welcome")}


def test_the_log_keeps_the_first_score_of_a_day_and_nothing_for_a_withheld_one(monkeypatch):
    day = {"rows": _rows(**ALL_ON)}
    monkeypatch.setattr(risk, "part", lambda d: risk.risk_part(day["rows"], END))
    assert build._risk(NOW, "r1") == 6
    first = _logged()
    assert first[("RISK_V1", "2026-12-21")] == 100 and first[("RISK_V1:vix", "2026-12-21")] == 99.6
    day["rows"] = _rows(**ALL_OFF)                                              # a correction of the same day
    assert build._risk(NOW, "r2") == 0 and _logged() == first
    day["rows"] = [r for r in _rows(end=END + timedelta(days=1)) if r["series_id"] != "VIX"]
    assert build._risk(NOW, "r3") == 0 and _logged() == first
