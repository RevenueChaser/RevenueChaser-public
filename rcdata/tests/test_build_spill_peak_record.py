"""A store build's DuckDB spill peak, in bytes, in the run row, the runner's log line and the measurement log.

The dell-micro tuning plan (claude-coordinator ``repos/home-server/plans/2026-12-05_1650_claude-a_dell-linux-tuning-
plan.md``, step L1) decides two later steps on it: whether a build's spill moves to the NVMe (L6) and whether the
DuckDB buffer cap may rise (K7). Until now the peak was measured per dataset only, rounded to 0.01 GB, and kept in
the measurement file's ``build`` object and a per-dataset log line; the run row (``job_runs2.counts``) and the
runner's one line per run (``format_check``) did not carry it, and what the audit, the checks and the swap spilled
was not measured at all.

The datasets are fakes registered over ``DATASETS``, as in ``test_run_step_times_1166.py``: no call, no Parquet tree.
The fake's build writes a block into the build connection's own ``temp_directory``, the folder DuckDB spills into
(``serving.spill_dir``), so the sampler reads a real file in the real folder.
"""
from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

import pytest

from revenuechaser.rcdata import build as build_pkg
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import __main__ as cli
from revenuechaser.rcdata.build import base, due

AS_OF = date(2026, 11, 6)
BLOCK = 3 * 4096 + 17                               # an odd size, so a rounded GB figure cannot pass for it


class Fake:
    providers: tuple[str, ...] = ()

    def __init__(self, name: str, kind: str = "market", *, spill: int = 0, fails: bool = False):
        self.name, self.kind, self.spill, self.fails = name, kind, spill, fails
        self.tables = (f"t_{name.replace('/', '_')}",)

    def default_as_of(self) -> date:
        return AS_OF

    def fetch(self, ctx, as_of):
        return []

    def to_parquet_all(self, ctx, raws):
        return []

    def build(self, ctx, con):
        con.execute(f"CREATE OR REPLACE TABLE {self.tables[0]} AS SELECT 1 AS x")
        if self.spill:
            [(folder,)] = con.execute("SELECT current_setting('temp_directory')").fetchall()
            Path(folder).mkdir(parents=True, exist_ok=True)
            (Path(folder) / f"{self.tables[0]}.block").write_bytes(b"x" * self.spill)
        if self.fails:
            raise base.SourceError(f"{self.name}: build broke after it spilled")
        return {self.tables[0]: 1}

    def check(self, ctx, con):
        return {"dataset": self.name, "result": "changed", "rows": 1, "added": 1, "removed": 0}


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    base.parquet_root().mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("RC_MEASURE_DIR", str(tmp_path / "measure"))
    reg = {"m/one": Fake("m/one", spill=BLOCK), "m/two": Fake("m/two")}
    monkeypatch.setattr(build_pkg, "DATASETS", reg)
    monkeypatch.setattr(due, "enqueue_due", lambda *a, **k: [])
    return reg


def _counts(run_id: str) -> dict:
    [row] = [r for r in ops.rows("job_runs2") if r["run_id"] == run_id]
    return ops._loads(row["counts"]) or {}


def _measure_lines(tmp_path: Path) -> list[dict]:
    return [json.loads(t) for log in (tmp_path / "measure").glob("datasets-*.jsonl")
            for t in log.read_text().splitlines()]


def test_a_build_s_spill_peak_in_bytes_is_in_its_run_row(fakes):
    row = base.run_request({"dataset": "m/one", "params": {}}, trigger="test")
    assert row["result"] == "changed"
    assert _counts(row["run_id"])["spill_peak_bytes"] >= BLOCK


def test_the_runner_s_line_for_the_run_names_the_peak_in_bytes(fakes, caplog):
    with caplog.at_level(logging.INFO, logger=base.logger.name):
        row = base.run_request({"dataset": "m/one", "params": {}}, trigger="test")
    [line] = [r.getMessage() for r in caplog.records if r.getMessage().startswith("m/one changed")]
    peak = _counts(row["run_id"])["spill_peak_bytes"]
    assert line.endswith(f" spill_peak={peak}")
    [whole] = [r.getMessage() for r in caplog.records if r.getMessage().startswith("build market (")]
    assert whole.endswith(f"spill peak {peak} bytes"), "one line per store build, in bytes"


def test_the_measurement_line_carries_the_build_s_peak_in_bytes(fakes, tmp_path):
    row = base.run_request({"dataset": "m/one", "params": {}}, trigger="test")
    [line] = [x for x in _measure_lines(tmp_path) if x["run_id"] == row["run_id"]]
    assert line["spill_peak_bytes"] == _counts(row["run_id"])["spill_peak_bytes"] >= BLOCK


def test_every_member_of_a_batch_pass_gets_the_one_build_s_peak(fakes):
    """One build serves the pass, so m/two, whose own dataset spilled nothing, carries the build's peak too."""
    for name in ("m/one", "m/two"):
        ops.enqueue(name, None, by="test")
    assert cli._run_queue(None, once=True) == 0
    peaks = {r["dataset"]: _counts(r["run_id"]).get("spill_peak_bytes")
             for r in ops.rows("job_runs2") if r["dataset"] in ("m/one", "m/two")}
    assert peaks["m/one"] == peaks["m/two"] and peaks["m/one"] >= BLOCK


def test_a_failed_build_still_records_what_it_spilled(fakes):
    fakes["m/one"].fails = True
    row = base.run_request({"dataset": "m/one", "params": {}}, trigger="test")
    assert row["result"] == "failed"
    assert _counts(row["run_id"])["spill_peak_bytes"] >= BLOCK


def test_a_run_that_reached_no_build_has_no_peak(fakes, tmp_path):
    row = base.run_request({"dataset": "m/one", "params": {"no_duckdb": True}}, trigger="test")
    assert "spill_peak_bytes" not in _counts(row["run_id"])
    [line] = [x for x in _measure_lines(tmp_path) if x["run_id"] == row["run_id"]]
    assert line["spill_peak_bytes"] is None
