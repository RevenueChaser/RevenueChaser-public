"""``yfinance/fx`` (#535): daily exchange rates for the fundamentals layer's non-USD filers, one Yahoo history
request per currency (``<CUR>USD=X``, the yfinance library faked at its ``Ticker``, never Yahoo); every raw day typed
into one Parquet file and staged as ``stg_yf_fx``."""
from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from revenuechaser.core.providers import spend
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build.fundamentals import common, fx_rates

from . import fund_fixture as fx


def _history(days: dict[str, float]) -> pd.DataFrame:
    """A ``Ticker.history`` frame: a tz-aware day index and a ``Close`` column."""
    idx = pd.DatetimeIndex([pd.Timestamp(d, tz="Europe/London") for d in days])
    return pd.DataFrame({"Close": list(days.values())}, index=idx)


@pytest.fixture
def yf(monkeypatch):
    import yfinance
    asked: list[tuple[str, object]] = []
    answers: dict[str, object] = {}

    class Ticker:
        def __init__(self, symbol):
            self.symbol = symbol

        def history(self, start=None, period=None, auto_adjust=False, **_):
            asked.append((self.symbol, start or period))
            answer = answers.get(self.symbol, _history({"2026-11-04": 0.5, "2026-11-05": 0.51}))
            if isinstance(answer, Exception):
                raise answer
            return answer

    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    monkeypatch.setattr(fx_rates, "CURRENCIES", ("ARS", "CAD"))
    fx.spine()
    return asked, answers


def _parquet() -> list[tuple]:
    import duckdb
    path = common.parquet_dir(fx_rates.NAME) / "part-0.parquet"
    return duckdb.sql(f"SELECT currency, day, usd_per_unit FROM read_parquet('{path}') ORDER BY 1, 2").fetchall()


def test_one_request_per_currency_whole_history_first_then_from_the_newest_day(yf):
    asked, answers = yf
    answers["ARSUSD=X"] = _history({"2001-07-13": 1.0, "2025-12-31": 0.000689})
    check = fx.run(fx_rates.NAME, "2026-11-06")
    assert check["result"] == "changed", check["note"]
    assert asked == [("ARSUSD=X", "max"), ("CADUSD=X", "max")]
    assert ops.calls_today("yfinance") == 2
    assert _parquet() == [("ARS", date(2001, 7, 13), 1.0), ("ARS", date(2025, 12, 31), 0.000689),
                          ("CAD", date(2026, 11, 4), 0.5), ("CAD", date(2026, 11, 5), 0.51)]
    assert "2 of 2 currencies" in check["note"]

    answers["CADUSD=X"] = _history({"2026-11-05": 0.52, "2026-11-06": 0.53})
    fx.run(fx_rates.NAME, "2026-11-07")
    # From a week before the newest stored day, so a late correction by Yahoo is read again.
    assert asked[2:] == [("ARSUSD=X", "2025-12-24"), ("CADUSD=X", "2026-10-29")]
    assert _parquet()[-3:] == [("CAD", date(2026, 11, 4), 0.5), ("CAD", date(2026, 11, 5), 0.52),  # newer answer
                               ("CAD", date(2026, 11, 6), 0.53)]


def test_a_failed_or_empty_currency_is_an_issue_and_every_failure_fails_the_run(yf):
    asked, answers = yf
    answers["ARSUSD=X"] = RuntimeError("429 Too Many Requests")
    answers["CADUSD=X"] = _history({})
    check = fx.run(fx_rates.NAME, "2026-11-06")
    assert check["result"] == "failed", check["note"]
    answers.clear()
    answers["ARSUSD=X"] = _history({})
    check = fx.run(fx_rates.NAME, "2026-11-07")
    assert check["result"] == "changed" and "1 empty" in check["note"]
    assert {c for c, _, _ in _parquet()} == {"CAD"}


def test_a_nan_close_is_left_out_never_zero(yf):
    asked, answers = yf
    answers["CADUSD=X"] = _history({"2026-11-04": float("nan"), "2026-11-05": 0.51})
    fx.run(fx_rates.NAME, "2026-11-06")
    assert [r for r in _parquet() if r[0] == "CAD"] == [("CAD", date(2026, 11, 5), 0.51)]


def test_a_second_run_on_the_same_day_keeps_the_whole_history(yf):
    # Review of PR 536: the second run asks only the last week and wrote over the same <as_of>/<CUR>.json.gz,
    # so the raw file and the Parquet lost every older day.
    asked, answers = yf
    answers["CADUSD=X"] = _history({"2001-01-02": 0.65, "2026-11-04": 0.5, "2026-11-05": 0.51})
    fx.run(fx_rates.NAME, "2026-11-06")
    answers["CADUSD=X"] = _history({"2026-11-05": 0.52})
    fx.run(fx_rates.NAME, "2026-11-06")
    assert asked[-1] == ("CADUSD=X", "2026-10-29")
    assert [r for r in _parquet() if r[0] == "CAD"] == [("CAD", date(2001, 1, 2), 0.65), ("CAD", date(2026, 11, 4), 0.5),
                                                        ("CAD", date(2026, 11, 5), 0.52)]


def test_a_one_day_spike_is_left_out_of_the_index_but_a_lasting_move_stays():
    days = [f"2025-01-{d:02d}" for d in range(1, 10)]
    spike = fx_rates.index_rates([("TRY", d, 100.0 if d == "2025-01-05" else 0.03) for d in days])
    assert "2025-01-05" not in spike["TRY"][0] and len(spike["TRY"][1]) == 8
    step = [0.03] * 4 + [0.015] * 5                                  # a devaluation: the neighbours move too
    moved = fx_rates.index_rates([("TRY", d, r) for d, r in zip(days, step)])
    assert moved["TRY"][1] == step


@pytest.fixture
def clean_spend(monkeypatch):
    """This test measures only its own run's spend counts.

    ``core/providers/spend.py``'s buffer is a module global shared by every test in the xdist worker, so counts an
    earlier test left pending would make ``pending()`` non-empty on their own and the assertion would depend on
    the order the shard happened to run -- #1267's shape exactly, and what mutation round 2 of #1277 surfaced.
    """
    monkeypatch.setattr(spend, "_pending", {})
    monkeypatch.setattr(spend, "_since", {})
    monkeypatch.setattr(spend, "_ledger", None)
    monkeypatch.setattr(spend, "_dropped", {})


def test_the_provider_module_does_not_count_the_run_a_second_time(yf, clean_spend):
    """#1277: the dataset counts each currency with ``ctx.count``, and ``core/providers/yfinance`` used to count
    the same read again on the spend ledger. Both land in the one ``provider_calls_daily`` row the day caps read,
    so a cap tripped at half the reads it should allow. The provider's half is buffered
    (``spend.FLUSH_EVERY``), which is why the assertion above misses it: this one forces the write."""
    fx.run(fx_rates.NAME, "2026-11-06")
    assert "yfinance" not in spend.pending()
    spend.flush()
    assert ops.calls_today("yfinance") == 2                        # two currencies, two counts, not four


def test_a_currency_that_answers_again_closes_its_issue(yf):
    """#1423 G-13: ``ctx.issue`` only adds rows, so an issue of this dataset never closed (``yfinance/fx``: 28 open
    from one empty answer on 13 Nov 2026). A run that asked every currency resolves what it did not report again;
    a run that failed outright resolves nothing."""
    def open_rows():
        return sorted((r["kind"], r["key"]) for r in ops.rows("build_issues")
                      if r["dataset"] == fx_rates.NAME and r["resolved_on"] is None)

    asked, answers = yf
    answers["ARSUSD=X"] = RuntimeError("429 Too Many Requests")
    answers["CADUSD=X"] = _history({})
    assert fx.run(fx_rates.NAME, "2026-11-06")["result"] == "failed"
    assert open_rows() == [("fetch_failed", "ARS"), ("no_rows", "CAD")]          # a failed run closes nothing

    answers.clear()
    answers["ARSUSD=X"] = _history({})
    fx.run(fx_rates.NAME, "2026-11-07")
    assert open_rows() == [("no_rows", "ARS")]                                    # CAD answered, ARS changed kind

    answers.clear()
    fx.run(fx_rates.NAME, "2026-11-08")
    assert open_rows() == []
