"""``boards/portfolio.duckdb``: the one place that reads and writes the owner's positions (#1818).

An account is "…" and its last three characters. The report's XML is never written anywhere.
"""
from __future__ import annotations

import time
from datetime import date

from revenuechaser.core import rawstore

DB = "portfolio"
REPORTS, POSITIONS = "portfolio_reports", "portfolio_positions"
CASH, VALUES, STATUS = "portfolio_cash", "portfolio_values", "portfolio_status"


def save(accounts: list[dict]) -> None:
    """Every account of one report in one transaction. A day already stored is replaced: IBKR corrects a report. All
    days of the value section are written again for the same reason, and days it no longer names stay."""
    run_id, now = rawstore.writer_run_id(), time.time()

    def stamped(rows: list[dict]) -> list[dict]:
        return [{**r, "run_id": run_id, "run_at": now} for r in rows]

    def write(tx) -> None:
        for one in accounts:
            key = [one["report"]["report_date"], one["report"]["account"]]
            for table in (POSITIONS, CASH):
                tx.ensure_table(table)
                tx.execute(f"DELETE FROM {table} WHERE report_date = ? AND account = ?", key)
            tx.write_rows(POSITIONS, stamped(one["positions"]))
            tx.write_rows(CASH, stamped(one["cash"]))
            tx.write_rows(VALUES, stamped(one["values"]))
            tx.write_rows(REPORTS, stamped([one["report"]]))

    rawstore.atomic(write, db=DB)


def newest_day() -> date | None:
    """The day of the newest stored report."""
    rows = rawstore.query(f"SELECT max(report_date) AS d FROM {REPORTS}", db=DB)
    return rows[0]["d"] if rows else None


def note(kind: str, said: str) -> None:
    """How the last run ended: ``ok``, or the kind and the fixed sentence of its failure. The screen shows it."""
    rawstore.write_rows(STATUS, [{"id": "last", "kind": kind, "said": said, "run_id": rawstore.writer_run_id(),
                                  "run_at": time.time()}])


def last_run() -> dict | None:
    """The row :func:`note` left, or None before the first run."""
    rows = rawstore.query(f"SELECT kind, said, run_at FROM {STATUS} WHERE id = 'last'", db=DB)
    return rows[0] if rows else None


def newest_reports() -> list[dict]:
    """The newest day's report of every account in it, by account."""
    return rawstore.query(f"SELECT * FROM {REPORTS} WHERE report_date = (SELECT max(report_date) FROM {REPORTS}) "
                          "ORDER BY account", db=DB)


def held(account: str, day: date) -> dict:
    """The account's positions and cash on ``day``, and the quantities (``{conid: quantity}``) of the stored report
    before it; None when there is none."""
    rows = {table: rawstore.query(f"SELECT * FROM {table} WHERE report_date = ? AND account = ?", [day, account], db=DB)
            for table in (POSITIONS, CASH)}
    before = rawstore.query(f"SELECT max(report_date) AS d FROM {REPORTS} WHERE report_date < ? AND account = ?",
                            [day, account], db=DB)[0]["d"]
    quantities = None if before is None else {r["conid"]: r["quantity"] for r in rawstore.query(
        f"SELECT conid, quantity FROM {POSITIONS} WHERE report_date = ? AND account = ?", [before, account], db=DB)}
    return {"positions": rows[POSITIONS], "cash": sorted(rows[CASH], key=lambda r: r["currency"]),
            "before_day": before, "before": quantities}


def account_values(account: str, until: date) -> list[dict]:
    """The account's value of each stored day up to ``until``, the oldest first."""
    return rawstore.query(f"SELECT value_date, total, cash FROM {VALUES} WHERE account = ? AND value_date <= ? "
                          "ORDER BY value_date", [account, until], db=DB)
