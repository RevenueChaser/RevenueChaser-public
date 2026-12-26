"""Every rule that was ever run, in ``boards/backtest.duckdb`` (#2325). Rows are added and never changed or deleted: how
many rules were tried is part of every result."""
from __future__ import annotations

import json
import time

from revenuechaser.core import rawstore

from .rules import Rule, sentence

DB, TABLE = "backtest", "backtest_runs"


def tries() -> int:
    """How many distinct rules showed a result. The same rule again is no new try, and a rule with too little to judge
    showed no return."""
    rows = rawstore.query(f"SELECT count(DISTINCT rule_key) AS n FROM {TABLE} WHERE testable", db=DB)
    return rows[0]["n"] if rows else 0


def save(rule: Rule, out: dict, run_id: str) -> None:
    out = {**out, "sentence": sentence(rule)}               # as it was read on the day: the catalogue's words may change
    curve = out.pop("curve", None)
    seen = rawstore.query(f"SELECT 1 FROM {TABLE} WHERE testable AND rule_key = ? LIMIT 1", [rule.key], db=DB)
    then = tries() + (1 if out["testable"] and not seen else 0)
    rawstore.write_rows(TABLE, [{
        "run_id": run_id, "rule_key": rule.key, "rule": rule.as_dict(), "testable": out["testable"], "tries_then": then,
        "panel": out["panel"], "engine": out["engine"], "result": out, "curve": curve, "run_at": time.time()}])


def newest() -> list[dict]:
    """The newest run of each rule, newest first, without its curve."""
    rows = rawstore.query(f"SELECT * EXCLUDE (curve) FROM {TABLE} QUALIFY row_number() OVER "
                          "(PARTITION BY rule_key ORDER BY run_at DESC, run_id) = 1 ORDER BY run_at DESC, run_id", db=DB)
    return [_read(r) for r in rows]


def one(key: str) -> dict | None:
    rows = rawstore.query(f"SELECT * FROM {TABLE} WHERE rule_key = ? ORDER BY run_at DESC, run_id LIMIT 1", [key], db=DB)
    return _read(rows[0]) if rows else None


def _read(row: dict) -> dict:
    return {**row, **{k: json.loads(row[k]) for k in ("rule", "result", "curve") if row.get(k) is not None}}
