"""The forecast-ledger freeze hook in the three Fetch runners (#128).

The hook is the last step of ``run_swing`` / ``run_fundamentals`` / ``run_asymmetric_growth``, runs
only on a Fetch (``no_fetch=False``), and reports through ``core.ledger`` notes, never ``JobMessage``.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from revenuechaser.app import jobs, runners
from revenuechaser.core import calendar as cal
from revenuechaser.core import ledger, rawstore

INTRADAY = datetime(2026, 10, 2, 16, 0, tzinfo=timezone.utc)        # 12:00 ET on a trading day

SWING_PAYLOAD = {"candidates": [{"ticker": "AAA"}], "is_fixture": False}
FUND_PAYLOAD = {"candidates": [{"ticker": "BBB"}], "is_fixture": False}
AG_RESULT = {"cards": [{"ticker": "CCC", "total_points": 9}], "asof": "2026-10-02T16:00:00+00:00"}


@pytest.fixture
def order(monkeypatch, tmp_path):
    """Stub the scans, the renderers and the file writes; record the order of every step."""
    calls: list[str] = []
    from revenuechaser.module_asymmetric_growth import engine as ag_engine, report as ag_report
    from revenuechaser.module_fundamentals import pipeline as fu_pipeline, report as fu_report
    from revenuechaser.module_swing_potential import pipeline as sw_pipeline, report as sw_report
    from revenuechaser.core import ticker_store

    def step(name, result=None):
        def f(*a, **k):
            calls.append(name)
            return result
        return f

    monkeypatch.setattr(sw_pipeline, "run_scan", step("swing.scan", SWING_PAYLOAD))
    monkeypatch.setattr(sw_pipeline, "save_payload", step("swing.save"))
    monkeypatch.setattr(sw_report, "render_swing_board", step("swing.render", ("<html/>", None)))
    monkeypatch.setattr(fu_pipeline, "run_scan", step("fund.scan", FUND_PAYLOAD))
    monkeypatch.setattr(fu_pipeline, "save_payload", step("fund.save"))
    monkeypatch.setattr(fu_report, "render_fundamental_board", step("fund.render", ("<html/>", None)))
    monkeypatch.setattr(ag_engine, "run_asymmetric_growth_hunter", step("ag.scan", AG_RESULT))
    monkeypatch.setattr(ag_report, "render_asymmetric_growth_hunter_html", step("ag.render", "<html/>"))
    monkeypatch.setattr(ticker_store, "write_from_cards", step("ag.ticker_store"))
    monkeypatch.setattr(runners, "_write_output", lambda module, *a, **k: calls.append(f"{module}.write"))
    # K10 (#383 R3): Swing and Fundamentals write their HTML and rows file through ``_write_board``.
    monkeypatch.setattr(runners, "_write_board",
                        lambda path, *a, **k: calls.append(f"{path.stem.removesuffix('_latest')}.write"))
    # AG writes its page and its payload file together (S7, K10 #383 C6a).
    from revenuechaser.core import reporting_common
    monkeypatch.setattr(reporting_common, "write_board", lambda *a, **k: calls.append("asymmetric_growth.board"))
    ledger.take_notes()
    return calls


@pytest.fixture
def freezers(monkeypatch, order):
    """Replace the freeze functions with spies that record their call and arguments."""
    from revenuechaser.module_asymmetric_growth import freeze as ag_freeze
    from revenuechaser.module_fundamentals import freeze as fu_freeze
    from revenuechaser.module_swing_potential import freeze as sw_freeze
    seen: dict[str, dict] = {}

    def spy(name, attr):
        def f(payload, **kw):
            order.append(f"{name}.freeze")
            seen[name] = {"payload": payload, **kw}
        return f

    monkeypatch.setattr(sw_freeze, "freeze_payload", spy("swing", "freeze_payload"))
    monkeypatch.setattr(fu_freeze, "freeze_payload", spy("fund", "freeze_payload"))
    monkeypatch.setattr(fu_freeze, "freeze_turnaround", spy("fund_turn", "freeze_turnaround"))   # #67
    monkeypatch.setattr(fu_freeze, "freeze_long_term", spy("fund_long", "freeze_long_term"))     # #61
    monkeypatch.setattr(ag_freeze, "freeze_result", spy("ag", "freeze_result"))
    return seen


# ── a Fetch freezes, as the last step ────────────────────────────────────────

def test_run_swing_fetch_freezes_last_with_the_payload(order, freezers):
    runners.run_swing(None)
    assert order == ["swing.scan", "swing.save", "swing.render", "swing_potential.write", "swing.freeze"]
    assert freezers["swing"]["payload"] is SWING_PAYLOAD
    assert len(freezers["swing"]["run_id"]) == 12


def test_run_fundamentals_fetch_freezes_last_with_the_payload(order, freezers):
    runners.run_fundamentals(None)
    assert order == ["fund.scan", "fund.save", "fund.render", "fundamentals.write", "fund.freeze", "fund_turn.freeze",
                     "fund_long.freeze"]
    assert freezers["fund"]["payload"] is FUND_PAYLOAD
    assert freezers["fund_turn"]["payload"] is FUND_PAYLOAD          # #67: its own source, the same payload
    assert freezers["fund_long"]["payload"] is FUND_PAYLOAD          # #61


def test_run_asymmetric_growth_fetch_freezes_last_with_the_result(order, freezers):
    runners.run_asymmetric_growth(None)
    assert order == ["ag.scan", "asymmetric_growth.write", "ag.render", "asymmetric_growth.board",
                     "ag.ticker_store", "ag.freeze"]
    assert freezers["ag"]["payload"] is AG_RESULT


# ── and the board's own figures of the day are recorded after it (#3019) ──

@pytest.mark.parametrize("runner, table, frozen", [("run_swing", "swing_record", "swing.freeze"),
                                                   ("run_fundamentals", "fundamentals_record", "fund_long.freeze"),
                                                   ("run_asymmetric_growth", "ag_record", "ag.freeze")])
def test_a_fetch_records_its_scored_rows_last_and_a_refresh_does_not(order, freezers, monkeypatch, runner, table, frozen):
    from revenuechaser.module_fundamentals import pipeline as fu_pipeline
    from revenuechaser.module_swing_potential import pipeline as sw_pipeline
    seen = []

    def scan(*a, rows_sink=None, **k):
        order.append("the scan")
        rows_sink.update(scores=[{"ticker": "CCC"}])
        return {"candidates": [], "data_quality": {"dropped": {"compute_error": 2, "edgar_fetch_failed": 1, "stale_bars": 9}}}
    monkeypatch.setattr(sw_pipeline, "run_scan", scan)
    monkeypatch.setattr(fu_pipeline, "run_scan", scan)
    monkeypatch.setitem(AG_RESULT, "summary", {"score_errors": 2})
    monkeypatch.setitem(AG_RESULT, "funnel_steps", [{"key": "fetch_failed", "count": 1}, {"key": "no_price", "count": 9}])
    monkeypatch.setattr(runners.board_record, "builds", lambda: order.append("builds") or {"prices": "p1"})
    monkeypatch.setattr(runners.board_record, "write",
                        lambda table, label, rows, payload, **k: seen.append((order[-1], table, [r["ticker"] for r in rows], k)))
    getattr(runners, runner)(None, no_fetch=True)
    assert seen == []
    order.clear()
    getattr(runners, runner)(None)
    ((after, name, tickers, kw),) = seen
    assert (after, name, tickers, kw["read_from"]) == (frozen, table, ["CCC"], {"prices": "p1"})
    assert order.index("builds") < order.index("ag.scan" if table == "ag_record" else "the scan")
    assert kw["failed"] == 3 and "+" in kw["rule_version"]


# ── a Refresh never freezes ──────────────────────────────────────────────────

@pytest.mark.parametrize("runner", ["run_swing", "run_fundamentals", "run_asymmetric_growth"])
def test_a_refresh_never_freezes(order, freezers, runner):
    getattr(runners, runner)(None, no_fetch=True)
    assert freezers == {}
    assert not [c for c in order if c.endswith(".freeze")]


@pytest.mark.parametrize("runner, board", [("run_swing", "module_swing_potential"), ("run_fundamentals", "module_fundamentals"),
                                           ("run_asymmetric_growth", "module_asymmetric_growth")])
def test_only_a_fetch_checks_the_board_alerts(order, freezers, runner, board, monkeypatch):
    """#1238 step 17: a Refresh shows the last Fetch again, so it has nothing to say; a Fetch hands its result over."""
    seen = []
    monkeypatch.setattr(runners.board_alerts, "after_run", lambda *a: seen.append(a[:2]))
    getattr(runners, runner)(None, no_fetch=True)
    assert seen == []
    getattr(runners, runner)(None)
    assert seen == [(board, {"run_swing": SWING_PAYLOAD, "run_fundamentals": FUND_PAYLOAD}.get(runner, AG_RESULT))]


@pytest.mark.parametrize("runner", ["run_swing", "run_fundamentals", "run_asymmetric_growth"])
def test_a_refresh_writes_no_ledger_rows_even_with_the_real_freezers(order, runner, monkeypatch):
    """The refresh-purity proof: with the real freeze functions and a post-close clock, no_fetch
    still leaves ``forecast_ledger`` untouched (spy on the store's writer)."""
    monkeypatch.setattr(cal, "_now", lambda: datetime(2026, 10, 2, 21, 0, tzinfo=timezone.utc))
    writes = []
    monkeypatch.setattr(rawstore, "write_rows", lambda name, rows: writes.append(name) or 0)
    getattr(runners, runner)(None, no_fetch=True)
    assert "forecast_ledger" not in writes
    assert ledger.take_notes() == []


# ── a freeze error is an error, a skipped freeze is a note ───────────────────

def test_a_freeze_exception_propagates_and_fails_the_job(order, monkeypatch):
    from revenuechaser.module_swing_potential import freeze as sw_freeze

    def boom(payload, **kw):
        raise RuntimeError("ledger write failed")

    monkeypatch.setattr(sw_freeze, "freeze_payload", boom)
    with pytest.raises(RuntimeError, match="ledger write failed"):
        runners.run_swing(None)


def test_the_run_id_is_the_running_jobs_id(order, freezers, monkeypatch):
    monkeypatch.setattr(jobs, "_ensure_worker", lambda: None)
    monkeypatch.setattr(jobs, "_ensure_long_worker", lambda: None)
    jobs.register("t_swing_run_id", lambda uw, **p: runners.run_swing(uw), [], requires_uw=False)
    jid = jobs.submit("t_swing_run_id")
    jobs.execute(jid)
    assert jobs.get(jid)["status"] == "done"
    assert freezers["swing"]["run_id"] == jid




# ── a Fetch opens no popup: the freeze outcome is in ``notes``, never in ``message`` ─────────────────────
# The dashboard calls ``alert(j.message)`` for every finished job that has a message
# (``templates/dashboard.html``, ``poll``). On main these four jobs never have one: they are registered with
# ``requires_uw=False`` (``app/dashboard.py``), so there is no provider-gap message either.

_AFTER_CLOSE = datetime(2026, 10, 2, 21, 0, tzinfo=timezone.utc)      # 17:00 ET on a trading day


