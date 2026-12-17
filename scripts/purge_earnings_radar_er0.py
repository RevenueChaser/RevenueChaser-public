"""One-off RC-ER0 purge: remove the Earnings Radar's retired rows from ``boards/forecast.duckdb``.

One-off for RC-ER0 (avo, 17 Dec 2026 02:46/02:52): the Radar no longer freezes or records rows, so the old
``earnings_radar`` rows of the ledger and outcomes and the three Radar-only tables are removed. Run it with the
dashboard stopped, because its in-process jobs write the same file. Rollback: stop the dashboard, restore
``/mnt/data/apps/revenuechaser/backups/deploy-2026-12-17-rc-er0/forecast.duckdb`` over
``boards/forecast.duckdb``, revert the merge, re-enable the three timers, and start the dashboard.

``forecast_ledger``, ``earnings_rule_record`` and ``earnings_wide_record`` are history tables, so
``rawstore.execute`` and ``transaction`` refuse a DELETE on them; this script opens a caller's own
``rawstore.connect(db="forecast")`` handle and runs the five deletes between ``BEGIN`` and ``COMMIT``. It prints the
before counts as JSON and refuses unless the five guarded counts are 100 / 200 / 627 / 5529 / 100 (``--force``
overrides). It then prints the after counts. ``--dry-run`` only counts. It takes the ``forecast_purge`` job lock.
"""
from __future__ import annotations

import argparse
import json
import sys

from revenuechaser.core import job_lock, rawstore

BUSY_EXIT = 3
REFUSED_EXIT = 2

#: The five guarded before counts, in the order the plan lists them (ledger, outcomes, rule record, wide record,
#: report move). Totals and the other tables are printed too, but are not part of the refusal rule.
EXPECTED_BEFORE = {
    "forecast_ledger.earnings_radar": 100,
    "forecast_outcomes.earnings_radar": 200,
    "earnings_rule_record": 627,
    "earnings_wide_record": 5529,
    "earnings_report_move": 100,
}

#: What is counted before and after; the keys are the JSON keys printed.
COUNT_SQL = {
    "forecast_ledger": "SELECT count(*) FROM forecast_ledger",
    "forecast_ledger.earnings_radar": "SELECT count(*) FROM forecast_ledger WHERE source = 'earnings_radar'",
    "forecast_outcomes": "SELECT count(*) FROM forecast_outcomes",
    "forecast_outcomes.earnings_radar": "SELECT count(*) FROM forecast_outcomes WHERE source = 'earnings_radar'",
    "earnings_rule_record": "SELECT count(*) FROM earnings_rule_record",
    "earnings_wide_record": "SELECT count(*) FROM earnings_wide_record",
    "earnings_report_move": "SELECT count(*) FROM earnings_report_move",
    "forecast_baselines": "SELECT count(*) FROM forecast_baselines",
}

DELETES = (
    "DELETE FROM forecast_ledger WHERE source = 'earnings_radar'",
    "DELETE FROM forecast_outcomes WHERE source = 'earnings_radar'",
    "DELETE FROM earnings_rule_record",
    "DELETE FROM earnings_wide_record",
    "DELETE FROM earnings_report_move",
)


def refusal(counts: dict[str, int], *, force: bool = False) -> str | None:
    """The refusal message when a guarded before count differs from ``EXPECTED_BEFORE``; None otherwise."""
    if force:
        return None
    bad = [f"{key}: got {counts.get(key)}, expected {want}"
           for key, want in EXPECTED_BEFORE.items() if counts.get(key) != want]
    if not bad:
        return None
    return "refusing: the before counts do not match the backup's; " + "; ".join(bad) + " (use --force to override)"


def check_after(before: dict[str, int], after: dict[str, int]) -> str | None:
    """Why the counts inside the transaction are wrong, or None: every Radar count is 0, the ledger and outcome totals
    fell by exactly their Radar rows, and the baselines did not move."""
    want = {key: 0 for key in EXPECTED_BEFORE}
    for total, radar in (("forecast_ledger", "forecast_ledger.earnings_radar"),
                         ("forecast_outcomes", "forecast_outcomes.earnings_radar")):
        want[total] = before[total] - before[radar]
    want["forecast_baselines"] = before["forecast_baselines"]
    bad = [f"{key}: {after.get(key)} after, expected {n}" for key, n in want.items() if after.get(key) != n]
    return "rolled back: " + "; ".join(bad) if bad else None


def _counts(conn) -> dict[str, int]:
    return {key: int(conn.execute(sql).fetchone()[0]) for key, sql in COUNT_SQL.items()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="purge_earnings_radar_er0", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="only count; write nothing")
    parser.add_argument("--force", action="store_true", help="run even when the before counts differ from expected")
    args = parser.parse_args(argv)

    with job_lock.acquire("forecast_purge", wait=0) as got:
        if not got:
            print("forecast_purge: another run holds the lock; nothing was written", file=sys.stderr)
            return BUSY_EXIT
        with rawstore.connect(db="forecast") as conn:
            before = _counts(conn)
            print(json.dumps({"before": before}, indent=2, sort_keys=True))
            why = refusal(before, force=args.force)
            if why:
                print(why, file=sys.stderr)
                return REFUSED_EXIT
            if args.dry_run:
                return 0
            conn.execute("BEGIN")
            try:
                for sql in DELETES:
                    conn.execute(sql)
                after = _counts(conn)
                bad = check_after(before, after)
                if bad:            # the delete reached rows it should not have: undo all of it (Fable review)
                    raise RuntimeError(bad)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            print(json.dumps({"after": after}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
