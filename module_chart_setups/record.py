"""The companies Chart Setups listed on each session, in ``chart_setups_record`` (#3019; avo, 27 Dec 2026: "Evet, altı pano").

A row a company and setup, matches only: whether another company met a rule follows from the day's stored bars and the
commit. The board has no file of its own, so the record stands in ``forecast.duckdb``, as Lifecycle's does.
"""
from __future__ import annotations

from revenuechaser.core import board_record, ledger
from revenuechaser.module_chart_setups import setups, v2_layout


def rule_version() -> str:
    return ledger.model_version("cs1", {**{k: getattr(setups, k) for k in ("EMAS", "SETTLED_ROW", "TOUCH", "DEEPEST")},
                                        "SETUPS": {k: setups.SETUPS[k] for k in v2_layout.SHOWN}})


def write(payload: dict, *, read_from: dict, run_id: str, now=None) -> ledger.Outcome:
    """Record a finished scan; the first complete one of a session stands. A day without one match writes nothing, as a
    day that was not recorded: some 68 companies are listed a day (``v2_layout.SHOWN``)."""
    rows = [{**r, "setup": key} for key, found in payload["setups"].items() for r in found]
    return board_record.write("chart_setups_record", "Chart Setups daily record", rows, payload, failed=0,
                              rule_version=rule_version(), read_from=read_from, run_id=run_id, now=now)
