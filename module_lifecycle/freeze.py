"""Lifecycle board -> forecast ledger, with what each name looked like that day (#65; plan section 3, "Forward record").

``freeze_payload`` is the last step of the board's one job. Every listed name is frozen, Desert as the control group.
``forecast_ledger`` keeps a ticker only, and a company that leaves the exchange drops out of the served prices, so
``lifecycle_record`` keeps its security id and CIK beside the figures the rule stood on, in the ledger's own transaction.
A record, not a test: no hit rate comes from it before the look back has passed.
"""
from __future__ import annotations

from datetime import date

from revenuechaser.core import fiscal_year, ledger
from revenuechaser.module_lifecycle import config
from revenuechaser.rcdata import read

SOURCE = "lifecycle"
LABEL = "Lifecycle"
TABLE = "lifecycle_record"

# What decides who is listed and in which column; ``model_version`` hashes exactly these.
_HASHED = ("EXCLUDED_SECTORS", "MIN_MARKET_CAP", "MAX_MARKET_CAP", "MIN_BARS", "MIN_FALL", "BASE_MONTHS", "NEAR_HIGH",
           "OFF_TROUGH", "SHARES_SHRINK", "SHARES_IMPLAUSIBLE")
_HASHED_ELSEWHERE = ((fiscal_year, "STALE_DAYS"), (read, "PEAK_SPIKE"), (read, "PEAK_RELISTED_DAYS"))

#: The record's fields that are the board row's under the same name.
FIGURES = ("name", "security_id", "cik", "chart", "stage", "fall_now", "fall_trough", "fall_with_dividends", "x_trough", "base_months",
           "peak", "peak_day", "trough", "trough_day", "from_high", "sma150", "sma200", "sma200_before", "net_income", "fy_end",
           "filed", "share_change", "share_note", "ttm_net_income", "first_day", "relisted", "spin_off", "odd_prints",
           "dollar_volume")


def effective_config() -> dict:
    return {**{name: getattr(config, name) for name in _HASHED},
            **{name: getattr(mod, name) for mod, name in _HASHED_ELSEWHERE}}


def model_version() -> str:
    return ledger.model_version(config.SELECTION_VERSION, effective_config())


def picks(rows: list[dict]) -> list[dict]:
    """The board's rows as ledger picks: ``bucket`` is the column, ``rank`` the 1-based place on the board."""
    return [{"subject": r["ticker"], "rank": position, "score": r["x_trough"], "bucket": r["column"], "market_cap": r["market_cap"],
             "sector": r["sector"], "shown_price": r["price"], "stop": None, "target": None}
            for position, r in enumerate(rows, start=1)]


def record(rows: list[dict], frozen: list[dict]) -> tuple[str, list[dict]]:
    """``(table, rows)`` for ``ledger.write_picks(extra=)``: one record for each ledger row just built."""
    by_ticker = {r["ticker"].strip().upper(): r for r in rows}
    return TABLE, [{**{k: by_ticker[p["subject"]][k] for k in FIGURES}, "board_column": p["bucket"],
                    **{k: p[k] for k in ("forecast_date", "subject", "model_version", "run_id", "frozen_at")}} for p in frozen]


def freeze_payload(payload: dict, *, run_id: str | None = None, now=None) -> ledger.Outcome:
    """Freeze a finished scan when the shared rule allows it; the outcome is also a job note.

    Beside SPY's bar and every listed name's own, the day is refused when too many names lack a price (``prices_outage``)
    and when the board stands on an older session than the one the ledger would stamp.
    """
    def day_problem(session: date) -> str | None:
        if payload["data_as_of"] != session.isoformat():
            return f"the board shows {payload['data_as_of']}, not {session}"
        return ledger.spy_anchor_problem(session)

    def outage(p: dict) -> str | None:
        return "too many names have no price on the session" if p["prices_outage"] else None

    return ledger.freeze_board(
        SOURCE, LABEL, payload, rows_key="rows", to_rows=picks, model_version=model_version(), run_id=run_id, now=now,
        payload_check=outage, anchor=day_problem, bar_gaps=ledger.ohlc_gaps, extra=lambda frozen: record(payload["rows"], frozen))
