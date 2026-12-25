"""One run of one rule in a process of its own (#2325).

The dashboard's process holds every store's writer and dies whole when the kernel kills it for memory, so the prices
are read in a child that may not hold more than :data:`LIMIT`: past it the child fails with an error and the dashboard
writes nothing. The child reads the price file, writes no file, and prints its numbers as one line of JSON.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from revenuechaser.core import config, job_control

from . import costs, engine, panel, rules, selfcheck, verdict

LIMIT = 3 * 1024 ** 3
MEMORY = "The run needed more memory than its limit."


class RunError(RuntimeError):
    """The run ended without a result; the message says why."""


def state(folder: Path | None = None) -> dict:
    """Whether a rule can be run, ``why`` not, and what the price file and its self-check say of themselves."""
    folder = Path(folder or config.BACKTEST_DIR)
    out = {"ready": False, "why": None, "panel": None, "check": None, "checked": False}
    try:
        out["panel"] = json.loads((folder / "panel.json").read_text(encoding="utf-8"))
        out["check"] = json.loads((folder / selfcheck.FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    facts, check = out["panel"], out["check"]
    out["checked"] = None not in (facts, check) and (check["panel"], check["engine"]) == (facts["panel"], engine.VERSION)
    if facts is None:
        out["why"] = "The price file is not built yet."
    elif facts["version"] != panel.VERSION:
        out["why"] = "The price file is of an older version and has to be built again."
    elif costs.TABLE is None:
        out["why"] = "The cost table is not set yet."
    elif not out["checked"]:
        out["why"] = "The self-check has not been run on this price file."
    elif not check["ok"]:
        out["why"] = "The self-check failed, so no rule is run until the calculation is repaired."
    out["ready"] = out["why"] is None
    return out


def work(folder: Path, raw: dict) -> dict:
    """The numbers of one rule: what the child does."""
    began = time.time()
    rule = rules.parse(raw)
    data = engine.Panel(folder)
    book, = engine.run(data, [engine.rule_picker(rule)], rule.hold, rules.columns(rule), costs.one_trade)
    out = verdict.measure(engine.monthly(book, data.days), book.trades, int(book.seen.sum()))
    return {**out, "rounds": book.rounds, "small": book.small, "skipped": book.skipped, "left_out": book.left_out, "ended": book.ended,
            "ended_unknown": book.ended_unknown, "panel": data.facts["panel"], "engine": engine.VERSION,
            "seconds": round(time.time() - began, 1)}


def start(rule: rules.Rule, folder: Path | None = None, command: list[str] | None = None) -> dict:
    """The child's numbers. It ends with the job: a cancel or a deadline kills it."""
    folder = Path(folder or config.BACKTEST_DIR)
    command = command or [sys.executable, "-m", "revenuechaser.module_backtest.run", str(folder)]
    with tempfile.TemporaryFile("w+") as said, tempfile.TemporaryFile("w+") as wrong:
        child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=said, stderr=wrong, text=True,
                                 cwd=config.BASE_DIR.parent)
        try:
            try:
                child.stdin.write(json.dumps(rule.as_dict()))
                child.stdin.close()
            except BrokenPipeError:                      # it ended before it read its rule: its own words say why
                pass
            while True:
                try:
                    code = child.wait(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    job_control.checkpoint()
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
        said.seek(0)
        wrong.seek(0)
        if code:
            last = (wrong.read().strip().splitlines() or [f"it ended with code {code}"])[-1]
            raise RunError(last if last == MEMORY else f"The run failed: {last}")
        return json.loads(said.read())


def main() -> int:
    import resource

    import duckdb

    raw = json.load(sys.stdin)
    resource.setrlimit(resource.RLIMIT_DATA, (LIMIT, LIMIT))
    try:
        out = work(Path(sys.argv[1]), raw)
    except (MemoryError, duckdb.OutOfMemoryException):
        print(MEMORY, file=sys.stderr)
        return 1
    out["peak_mb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    print(json.dumps(out, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
