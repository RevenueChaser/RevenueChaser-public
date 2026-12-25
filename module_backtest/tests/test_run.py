"""``module_backtest/run.py``, the job and its route: when a rule may run, and a child that fails, hangs or grows alone."""
from __future__ import annotations

import json
import subprocess
import sys

import numpy as np
import pytest

from revenuechaser.core import job_control
from revenuechaser.module_backtest import costs, engine, panel, rules, run, selfcheck, store
from revenuechaser.module_backtest.tests.test_engine import DAYS, _panel

RULE = rules.parse({"buy": [{"kind": "day", "side": "up", "percent": 3}], "hold": 5})
TABLE = ((0.02, 0.01, 0.005, 0.002), (0.01, 0.005, 0.002, 0.001))


def _child(code):
    return [sys.executable, "-c", code]


def _ready(folder, monkeypatch, **check):
    folder.mkdir(exist_ok=True)
    (folder / "panel.json").write_text(json.dumps({"version": panel.VERSION, "panel": "p1"}))
    (folder / selfcheck.FILE).write_text(json.dumps({"panel": "p1", "engine": engine.VERSION, "ok": True, "rules": 1000, "over": 0.06,
                                                     "mean": 0.0, "se": 0.1, **check}))
    monkeypatch.setattr(costs, "TABLE", TABLE)


def test_no_rule_runs_before_the_price_file_the_costs_and_the_self_check(tmp_path, monkeypatch):
    monkeypatch.setattr(costs, "TABLE", None)
    assert "not built" in run.state(tmp_path)["why"]
    (tmp_path / "panel.json").write_text(json.dumps({"version": panel.VERSION + 1, "panel": "p1"}))
    assert "older version" in run.state(tmp_path)["why"]
    (tmp_path / "panel.json").write_text(json.dumps({"version": panel.VERSION, "panel": "p1"}))
    assert "cost table" in run.state(tmp_path)["why"]
    monkeypatch.setattr(costs, "TABLE", TABLE)
    assert "has not been run" in run.state(tmp_path)["why"]
    for wrong in ({"panel": "p0"}, {"engine": engine.VERSION + 1}):
        _ready(tmp_path, monkeypatch, **wrong)
        assert "has not been run" in run.state(tmp_path)["why"]
    _ready(tmp_path, monkeypatch, ok=False)
    assert "failed" in run.state(tmp_path)["why"]
    _ready(tmp_path, monkeypatch)
    assert run.state(tmp_path)["ready"] and run.state(tmp_path)["why"] is None


def test_the_check_of_another_price_file_is_not_shown(client, monkeypatch):
    _ready(client.folder, monkeypatch)
    assert "passed" in client.get("/api/backtest/v2").get_json()["check"]
    _ready(client.folder, monkeypatch, draw=2)
    assert client.get("/api/backtest/v2").get_json()["check"].endswith("passed on the second draw.")
    _ready(client.folder, monkeypatch, panel="p0")
    assert client.get("/api/backtest/v2").get_json()["check"] is None


def test_costs_go_by_size_and_years_and_no_size_pays_most(monkeypatch):
    monkeypatch.setattr(costs, "TABLE", TABLE)
    caps = np.array([np.nan, 1e6, 50e6, 299e6, 300e6, 2e9, 9e11])
    assert costs.one_trade(caps, True).tolist() == [0.02, 0.02, 0.01, 0.01, 0.005, 0.002, 0.002]
    assert costs.one_trade(caps, False).tolist() == [0.01, 0.01, 0.005, 0.005, 0.002, 0.001, 0.001]


def test_the_frozen_table_falls_with_size_and_is_never_cheaper_in_the_early_years():
    early, late = costs.TABLE
    assert len(early) == len(late) == len(costs.EDGES) + 1
    assert list(early) == sorted(early, reverse=True) and list(late) == sorted(late, reverse=True)
    assert all(a >= b for a, b in zip(early, late)) and 0 < min(late) and max(early) < 0.05


def test_a_real_child_reads_the_price_file_and_answers(tmp_path):
    r1 = np.zeros((len(DAYS), 3))
    r1[30, 0] = 0.05
    _panel(tmp_path, np.ones((len(DAYS), 3)), r1=r1)
    out = run.start(RULE, tmp_path)
    assert (out["trades"], out["testable"], out["panel"], out["engine"]) == (1, False, "test", engine.VERSION)


def test_the_work_of_a_child(tmp_path):
    r1 = np.zeros((len(DAYS), 3))
    r1[30, 0] = 0.05
    _panel(tmp_path, np.ones((len(DAYS), 3)), r1=r1)
    out = run.work(tmp_path, RULE.as_dict())
    assert (out["trades"], out["companies"], out["testable"], out["panel"], out["engine"]) == (1, 1, False, "test", engine.VERSION)
    json.dumps(out, allow_nan=False)


def test_the_rule_goes_in_and_the_numbers_come_back(tmp_path):
    out = run.start(RULE, tmp_path, _child("import json, sys; print(json.dumps({'got': json.load(sys.stdin)}))"))
    assert out == {"got": RULE.as_dict()}


def test_a_child_that_fails_says_why(tmp_path):
    with pytest.raises(run.RunError, match="The run failed: ValueError: no such year"):
        run.start(RULE, tmp_path, _child("raise ValueError('no such year')"))


def test_a_child_gone_before_it_read_its_rule_still_says_why(tmp_path, monkeypatch):
    real = subprocess.Popen

    def late(*a, **k):
        child = real(*a, **k)
        child.wait()
        return child
    monkeypatch.setattr(run.subprocess, "Popen", late)
    with pytest.raises(run.RunError, match="The run failed: ValueError: no such year"):
        run.start(RULE, tmp_path, _child("raise ValueError('no such year')"))


def test_a_child_over_its_memory_fails_alone(tmp_path):
    code = ("import sys, numpy as np\nfrom revenuechaser.module_backtest import run\nrun.LIMIT = 2 ** 30\n"
            "run.work = lambda folder, raw: {'sum': float(np.ones(400_000_000).sum())}\nsys.argv = ['run', '.']\nraise SystemExit(run.main())")
    with pytest.raises(run.RunError, match="more memory than its limit"):
        run.start(RULE, tmp_path, _child(code))


def test_a_cancelled_job_takes_its_child_along(tmp_path, monkeypatch):
    children, real = [], subprocess.Popen
    monkeypatch.setattr(run.subprocess, "Popen", lambda *a, **k: children.append(real(*a, **k)) or children[-1])
    token = job_control.StopToken()
    token.cancel()
    with job_control.bound(token), pytest.raises(job_control.JobCancelled):
        run.start(RULE, tmp_path, _child("import time; time.sleep(60)"))
    assert children[0].returncode is not None


@pytest.fixture
def client(rawstore_tmp_db, tmp_path, monkeypatch):
    from revenuechaser.app import dashboard
    from revenuechaser.core.tests.panel_client import panel_test_client
    monkeypatch.setattr(run.config, "BACKTEST_DIR", tmp_path / "backtest")
    sent = []
    monkeypatch.setattr(dashboard, "_submit", lambda module, params: sent.append((module, params)) or (dashboard.jsonify(ok=True, job_id="j"), 202))
    out = panel_test_client(dashboard.app)
    out.sent, out.folder = sent, tmp_path / "backtest"
    return out


def _press(client, rule=None):
    return client.post("/run/backtest", data={"rule": json.dumps(rule or RULE.as_dict())})


def test_run_takes_only_a_rule_of_the_catalogue_and_only_when_ready(client, monkeypatch):
    bad = _press(client, {"buy": [{"kind": "average", "side": "above", "days": 201}], "hold": 5})
    assert bad.status_code == 400 and "days must be one of" in bad.get_json()["error"]
    assert client.post("/run/backtest").status_code == 400
    assert client.post("/run/backtest", data={"rule": "{"}).status_code == 400
    early = _press(client)
    assert early.status_code == 409 and "not built" in early.get_json()["error"]
    assert client.sent == []
    _ready(client.folder, monkeypatch)
    assert _press(client).status_code == 202
    assert client.sent == [("backtest", {"rule": RULE.as_dict()})]


def test_a_rule_already_run_on_this_price_file_is_not_run_again(client, monkeypatch):
    from revenuechaser.module_backtest.tests.test_store import _out
    _ready(client.folder, monkeypatch)
    store.save(RULE, _out(engine=engine.VERSION), "a")
    again = _press(client)
    assert again.status_code == 409 and "was run already" in again.get_json()["error"] and client.sent == []
    store.save(RULE, _out(engine=engine.VERSION, panel="p0"), "b")
    assert _press(client).status_code == 202


def test_nothing_starts_while_the_stores_are_built(client, monkeypatch):
    from revenuechaser.core import job_lock
    _ready(client.folder, monkeypatch)
    with job_lock.acquire("rcdata_build", wait=0) as got:
        assert got
        held = _press(client)
    assert held.status_code == 409 and "store build" in held.get_json()["error"] and client.sent == []


def test_one_rule_at_a_time(client, monkeypatch):
    from revenuechaser.app import dashboard
    _ready(client.folder, monkeypatch)
    monkeypatch.setattr(dashboard, "_busy", lambda names, said: (dashboard.jsonify(ok=False, error=said), 409) if names == ("backtest",) else None)
    held = _press(client)
    assert held.status_code == 409 and "queued or running" in held.get_json()["error"] and client.sent == []


def test_the_job_stores_what_the_child_said(rawstore_tmp_db, monkeypatch):
    from revenuechaser.app import runners
    from revenuechaser.module_backtest.tests.test_store import _out
    monkeypatch.setattr(run, "start", lambda rule: _out())
    runners.run_backtest(rule=RULE.as_dict())
    assert [r["rule_key"] for r in store.newest()] == [RULE.key]


def test_the_two_reads(client):
    from revenuechaser.module_backtest.tests.test_store import _out
    assert client.get("/api/backtest/v2").get_json()["tries"] == []
    assert client.get("/api/backtest/v2?run=nope").status_code == 404
    store.save(RULE, _out(), "a")
    assert client.get(f"/api/backtest/v2?run={RULE.key}").get_json()["key"] == RULE.key
