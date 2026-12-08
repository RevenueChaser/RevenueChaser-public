"""Forecast outcomes CLI (#380 S0): the ``RC-Forecast-Outcomes`` nightly and the attended first fill.

``--nightly`` recomputes every ledger pick's outcome rows that are not closed yet (chained on RC-Daily-Bars, so it
reads tonight's D01 bars); ``--full`` recomputes every row (the first fill, or after a rule change). ``--dry-run``
computes and counts without writing. Reads ``forecast_ledger`` and the stored bars, writes ``forecast_outcomes``
(``core/outcomes.py``), the Earnings Radar cards' ``earnings_report_move`` (``module_earnings_radar/report_move.py``,
#1250) and ``earnings_wide_record`` (``module_earnings_radar/wide_record.py``, #1964), no network call.

One writer at a time (``job_lock`` name ``"forecast_outcomes"``, #26): a run that holds the lock makes this exit
``BUSY_EXIT`` with one line on stderr and no table write; ``--report`` still gets a ``{"status": "busy"}`` record, so
yesterday's success JSON cannot be read as tonight's (S-3). ``--dry-run`` writes nothing, so it takes no lock and
still answers while the task runs.
"""
from __future__ import annotations

import sys

from revenuechaser.core import outcomes
from revenuechaser.module_earnings_radar import report_move, wide_record
from revenuechaser.scripts import forecast_cli
from revenuechaser.scripts.forecast_cli import BUSY_EXIT  # noqa: F401 - the task's documented busy exit code

# The job_lock name, as a constant so the lock-name guard (core/tests/test_job_lock_names_pl6a.py) sees it.
LOCK = "forecast_outcomes"
CLI = forecast_cli.WriterCli(
    prog="forecast_outcomes", what="forecast outcomes", lock=LOCK,
    # The Earnings Radar move over the report (#1250) and the wide forward record (#1964) ride the same run and lock.
    run=lambda **kw: {**outcomes.run(**kw), "report_move": report_move.run(**kw),
                      "wide_record": wide_record.run(**kw)},
    description=__doc__, nightly_help="recompute the rows that are not closed yet", full_help="recompute every row")


def main(argv: list[str] | None = None) -> int:
    return forecast_cli.main(CLI, argv)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
