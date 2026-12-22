"""``uw/iv_history``: UW's interpolated IV of past sessions, seeded from the ``uw_parallel`` archive, resumable."""
from __future__ import annotations

import gzip
import json
from datetime import date, datetime, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata import serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.options import names, tables, uw, uw_iv_history as uwiv

AFTER_CLOSE = datetime(2026, 10, 30, 21, 0, tzinfo=timezone.utc)      # Fri 30 Oct 2026 is the session
START = date(2026, 10, 26)                                             # Mon: five sessions, 26 to 30 Oct


def _body(day: str) -> dict:
    return {"data": [{"date": day, "days": d, "volatility": "0.3", "implied_move_perc": "0.02", "percentile": "0.5"}
                     for d in (1, 30, 365)]}


@pytest.fixture
def uw_calls(monkeypatch, tmp_path):
    monkeypatch.setattr(calendar, "_now", lambda: AFTER_CLOSE)
    monkeypatch.setattr(uwiv, "START", START)
    monkeypatch.setattr(names, "watch_earnings_names", lambda *a, **k: ["SPX", "AAPL"])
    monkeypatch.setenv(uwiv.ARCHIVE_ENV, str(tmp_path / "archive"))
    seen = []

    def get(ctx, ep, params, part, errors):
        seen.append((ep, params["date"]))
        return _body(params["date"])
    monkeypatch.setattr(uw, "get", get)
    return seen


def _run():
    return base.run_request({"dataset": uwiv.NAME, "params": {}}, sleep=lambda s: None)


def _query(sql):
    with serving.open_read("options") as con:
        return con.execute(sql).fetchall()


def test_every_session_since_start_is_asked_once_per_name_newest_first(uw_calls):
    row = _run()
    assert len(uw_calls) == 10 and row["result"] != "failed"
    assert [d for ep, d in uw_calls if "AAPL" in ep] == ["2026-10-30", "2026-10-29", "2026-10-28", "2026-10-27",
                                                       "2026-10-26"]
    assert _query("SELECT count(*), count(DISTINCT session_date) FROM iv_daily WHERE source = 'uw'")[0] == (30, 5)
    uw_calls.clear()
    _run()
    assert uw_calls == [], "every session is in the raw file: nothing is asked again"


def test_the_archive_seeds_a_name_at_no_call(uw_calls, tmp_path):
    arch = tmp_path / "archive"
    arch.mkdir()
    with gzip.open(arch / "AAPL.jsonl.gz", "wt") as f:
        for day in ("2026-10-26", "2026-10-27", "2026-10-28"):
            f.write(json.dumps({"date": day, "status": 200, "body": json.dumps(_body(day))}) + "\n")
        f.write(json.dumps({"date": "2026-10-29", "status": 500, "body": "oops"}) + "\n")
    _run()
    assert sorted(d for ep, d in uw_calls if "AAPL" in ep) == ["2026-10-29", "2026-10-30"], \
        "the three archived 200 answers cost nothing; the 500 is asked again"


def test_a_failed_name_stops_there_and_the_next_run_goes_on(uw_calls, monkeypatch):
    def flaky(ctx, ep, params, part, errors):
        uw_calls.append((ep, params["date"]))
        if "AAPL" in ep and params["date"] == "2026-10-28":
            raise uw.NameFailed("UW 429")
        return _body(params["date"])
    monkeypatch.setattr(uw, "get", flaky)
    _run()
    assert ("/stock/AAPL/interpolated-iv", "2026-10-27") not in uw_calls
    monkeypatch.setattr(uw, "get", lambda ctx, ep, params, part, errors: uw_calls.append((ep, params["date"]))
                        or _body(params["date"]))
    uw_calls.clear()
    _run()
    assert sorted(d for ep, d in uw_calls) == ["2026-10-26", "2026-10-27", "2026-10-28"], "only what is missing"


def test_several_workers_ask_every_session_once(uw_calls, monkeypatch):
    monkeypatch.setenv(uwiv.WORKERS_ENV, "4")
    monkeypatch.setattr(names, "watch_earnings_names", lambda *a, **k: ["SPX", "AAPL", "MSFT", "NVDA", "AMD", "TSLA"])
    row = _run()
    assert sorted(uw_calls) == sorted({(f"/stock/{t}/interpolated-iv", d) for t in ("SPX", "AAPL", "MSFT", "NVDA",
                                       "AMD", "TSLA") for d in ("2026-10-26", "2026-10-27", "2026-10-28",
                                                                "2026-10-29", "2026-10-30")}), "each pair once"
    assert row["coverage"] == 1.0


def test_a_raw_file_without_its_partition_is_typed_at_no_call(uw_calls):
    _run()
    uwiv.partition("AAPL").unlink()
    uw_calls.clear()
    _run()
    assert uw_calls == [] and uwiv.partition("AAPL").exists(), "typed again from the raw file, nothing asked"


def test_a_volatility_of_zero_or_less_is_not_served(uw_calls, monkeypatch):
    """#2432 rb-r1-lead: UW sends such rows, and an IV rank would take one as its low."""
    def get(ctx, ep, params, part, errors):
        body = _body(params["date"])
        body["data"][0]["volatility"], body["data"][1]["volatility"] = "-0.1", "0"
        return body
    monkeypatch.setattr(uw, "get", get)
    assert _run()["result"] != "failed"
    assert _query("SELECT DISTINCT days, volatility FROM iv_daily WHERE source = 'uw'") == [(365, 0.3)]


def test_an_older_volatility_does_not_stand_in_for_a_newer_zero(uw_calls):
    def row(volatility, fetched_at):
        return {"session_date": START, "ticker": "AAPL", "days": 30, "volatility": volatility, "source": "uw",
                "fetched_at": fetched_at}
    t = tables.TABLES["iv_daily"]
    tables.upsert(tables.LIST_SOURCE, t, [row(0.31, 1.0)])
    base.upsert_partition([row(0.0, 2.0)], t.schema, list(t.key), uwiv.partition("AAPL"))
    with serving.connect_scratch() as con:
        assert tables.build_tables(con, ["iv_daily"]) == {"iv_daily": 0}
