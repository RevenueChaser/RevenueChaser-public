"""PR 3, sub-step 5: the SPX Gamma Fetch also asks the builder for the two datasets the board reads (A4).

A Fetch the dashboard accepts (``POST /run/spxgamma`` -> 202) starts the board's job, and the job's first step puts
one ``thetadata/spx_chain`` and one ``market_series`` request into ``ops.sqlite`` (``ops.enqueue_once``,
``requested_by`` ``spx_gamma``), then renders at once with what is stored; it never waits for the builder. A request
already queued is fine and adds nothing. A refused Fetch (403, 409, a failed key probe) starts no job and so queues
nothing, and the queueing runs outside the route's submit lock (review nit, dashboard.py:807).
"""
from __future__ import annotations

import sqlite3

import pytest

import revenuechaser.app.dashboard as d
from revenuechaser.app import runners
from revenuechaser.core.tests.panel_client import panel_test_client
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.tests.conftest import market_roots  # noqa: F401  (each test its own ops.sqlite)

DATASETS = ("thetadata/spx_chain", "market_series")


class _FakeUW:
    def __init__(self, ok=True):
        self.ok = ok

    def verify(self):
        return (True, None) if self.ok else (False, "Unusual Whales rejected the key (401)")


@pytest.fixture
def ran(monkeypatch, tmp_path):
    """jobs.submit runs the job's runner at once (the board's module mocked): what each job was handed."""
    from revenuechaser.module_spx_gamma import run as spx_run
    seen: list[tuple[str, dict]] = []

    def module_run(asof_date, uw=None, force=False, builder_request=None):
        seen.append(("spxgamma", {"asof_date": asof_date, "builder_request": builder_request}))
        return {"paths": {"report_html": tmp_path / "section.html"}}

    def module_refresh(day=None, builder_request=None):
        seen.append(("spxgamma_stored", {"asof_date": day, "builder_request": builder_request}))
        return {"paths": {"report_html": tmp_path / "section.html"}}

    def submit(module, params):
        d.jobs._RUNNERS[module](None, **params)
        return f"job{len(seen)}"
    monkeypatch.setattr(spx_run, "run", module_run)
    monkeypatch.setattr(spx_run, "refresh", module_refresh)
    monkeypatch.setattr(d, "UWClient", lambda: _FakeUW())
    monkeypatch.setattr(d.jobs, "submit", submit)
    monkeypatch.setattr(d.jobs, "active_id", lambda modules: None)
    return seen


def _client():
    d.app.config["TESTING"] = True
    return panel_test_client(d.app)


def _requests() -> list[tuple]:
    ops.ensure()
    return [(r["dataset"], r["requested_by"], r["status"]) for r in ops.rows("build_requests")]


def test_a_fetch_queues_one_request_per_dataset_and_runs_the_board_job(ran):
    r = _client().post("/run/spxgamma", data={"date": "2026-10-26"})
    assert r.status_code == 202
    assert _requests() == [(ds, "spx_gamma", "queued") for ds in DATASETS]
    module, params = ran[0]
    assert module == "spxgamma" and params["asof_date"] == "2026-10-26"
    req = params["builder_request"]
    assert req["requested_at"] and set(req["datasets"]) == set(DATASETS)
    assert set(req["datasets"].values()) == {"queued"}


def test_the_storage_fetch_takes_the_chain_request_and_the_build_takes_market_series(ran):
    """#2811: a whole chain request waited for the 06:30 options build, and the evening's own request could not be
    queued beside it. The quarter-hour storage fetch (``fetch_only``) must be able to claim the chain's."""
    assert _client().post("/run/spxgamma", data={"date": "2026-10-26"}).status_code == 202
    taken = ops.next_request(fetch_only=True, or_by="schedule")
    assert taken and taken["dataset"] == "thetadata/spx_chain"
    ops.finish_request(taken["id"], "skipped")
    assert ops.next_request(fetch_only=True, or_by="schedule") is None, "market_series stays a whole request"
    assert ops.enqueue_once("thetadata/spx_chain", {"no_duckdb": True}, by="schedule") is not None, (
        "the evening's request is not blocked")


def test_a_second_fetch_while_queued_adds_none_and_still_runs(ran):
    c = _client()
    assert c.post("/run/spxgamma", data={"date": "2026-10-26"}).status_code == 202
    r = c.post("/run/spxgamma", data={"date": "2026-10-26"})
    assert r.status_code == 202, "an already queued request is fine"
    assert len(_requests()) == 2
    assert set(ran[1][1]["builder_request"]["datasets"].values()) == {"already queued"}


def test_a_stored_past_day_fetch_queues_them_too(ran, monkeypatch):
    from revenuechaser.module_spx_gamma import run as spx_run
    monkeypatch.setattr(spx_run, "serves_from_disk", lambda asof, data_root=None: True)
    r = _client().post("/run/spxgamma", data={"date": "2026-10-23"})
    assert r.status_code == 202 and ran[0][0] == "spxgamma_stored"
    assert len(_requests()) == 2 and ran[0][1]["builder_request"]


def test_a_write_without_the_panel_header_is_refused_and_queues_nothing(ran):
    d.app.config["TESTING"] = True
    r = d.app.test_client().post("/run/spxgamma", data={"date": "2026-10-26"})
    assert r.status_code == 403
    assert _requests() == [] and ran == []


def test_the_history_pull_still_refuses_the_fetch_with_409_and_nothing_is_queued(ran, monkeypatch):
    monkeypatch.setattr(d.jobs, "active_id", lambda modules: "hist1" if "spxgamma_history" in modules else None)
    r = _client().post("/run/spxgamma", data={"date": "2026-10-26"})
    assert r.status_code == 409 and r.get_json()["job_id"] == "hist1"
    assert _requests() == [] and ran == []


def test_a_fetch_needs_no_uw_key(ran, monkeypatch):
    """#2014 step 1.9: the Fetch reads the stored ThetaData chain, so a rejected (or ended) UW key refuses nothing."""
    monkeypatch.setattr(d, "UWClient", lambda: _FakeUW(ok=False))
    r = _client().post("/run/spxgamma", data={"date": "2026-10-26"})
    assert r.status_code == 202
    assert _requests() == [(ds, "spx_gamma", "queued") for ds in DATASETS] and ran[0][0] == "spxgamma"


def test_the_route_queues_nothing_itself_the_accepted_job_does(monkeypatch):
    """The queueing is the job's first step, so it runs in the job's worker, outside the route's submit lock (each
    enqueue may wait up to ops' busy timeout), and only for a Fetch that was accepted."""
    monkeypatch.setattr(d, "UWClient", lambda: _FakeUW())
    monkeypatch.setattr(d.jobs, "submit", lambda module, params: "job1")
    monkeypatch.setattr(d.jobs, "active_id", lambda modules: None)
    assert _client().post("/run/spxgamma", data={"date": "2026-10-26"}).status_code == 202
    assert _requests() == []


def test_a_locked_queue_never_fails_the_fetch(ran, monkeypatch):
    def locked(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(ops, "enqueue_once", locked)
    r = _client().post("/run/spxgamma", data={"date": "2026-10-26"})
    assert r.status_code == 202
    notes = ran[0][1]["builder_request"]["datasets"]
    assert all(v.startswith("not queued") and "locked" in v for v in notes.values())


def test_the_board_says_the_builder_was_asked_and_when_it_runs():
    from revenuechaser.module_spx_gamma import render
    from revenuechaser.module_spx_gamma.tests.conftest import make_snapshot
    snap = make_snapshot()
    snap["builder_request"] = {"requested_at": "2026-10-26 16:40 New York",
                               "datasets": {"uw/spot_expiry_strike": "queued", "market_series": "already queued"}}
    html = render.render_html(snap)
    assert "builder requested at 2026-10-26 16:40 New York" in html
    assert "the options file is built at 06:30 Amsterdam" in html
