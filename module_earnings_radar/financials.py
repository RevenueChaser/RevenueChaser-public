"""The quarters rules R3 (financial quality) and R7 (accounting quality) score, from a company's SEC statements.

``rule_records`` turns one company's quarterly and annual records into the rows the two rules read, newest first. The
records are those of ``core.fundamentals_layer.records_many``, which gives ``(annual, quarterly, meta)``, or of
``sec_edgar.extract_quarterly`` / ``extract_annual``; the two lists are passed by name, so they cannot be swapped.

A test on past reports calls the same function on the facts of ``facts_filed_before``. For a company that files US GAAP
in dollars that is what the card would have scored. The layer also converts IFRS and other currencies, which this path
does not: such a company has rows on the board and none in a test, which has to count it as left out.

The board reads it once per run through ``store_reads.rule_financials``; both rules are scored and shown and have no vote
(avo, 23 Dec 2026, #2350). Design: claude-coordinator ``repos/revenuechaser/board_earnings_radar/backtesting/r3_financial/``.

What it does that a plain copy would not:

- **Year-end balance.** ``sec_edgar`` keeps a balance on a quarter only when its filing says Q1 to Q4, and a 10-K says FY.
  Until the next 10-Q repeats it, the fiscal year-end quarter has no total assets, receivables or inventory, and R7 has
  no score. The annual record holds the value; it is taken when it ends on the same day.
- **SEC values only** (avo, 10 Nov 2026). A preliminary press-release figure in the layer is read as missing, so a
  quarter the company has not filed yet is no quarter here.
- **Known before the report.** Records that hold a value filed on or after ``report_day`` give no rows: the later filing has
  replaced what was known, in older quarters too (a 10-Q repeats the year-ago quarter). Served records therefore
  work for a report that is still to come; for a past one, take the records of ``facts_filed_before``.
- **Age.** R7 has no age check of its own: a company whose newest quarter is older than ``MAX_AGE_DAYS`` gets no rows.

SG&A, deferred revenue and RPO are not extracted from the SEC facts yet (#2282), and the cash-flow statement's own net
income is not kept apart; they are None, which both rules read as "no signal".
"""
from __future__ import annotations

from datetime import date

QUARTERS = 8            # what the two rules read
# Newest quarter end to report day. A quarter is reported about three weeks to three months after it ends, and the one before
# it is then up to six months old. On the live store of 23 Dec 2026 7 % of the companies were older than this (#2350).
MAX_AGE_DAYS = 200
# Why a company has no rows, as the card says it. A served record holds only the last filing of a value, so "the earlier value
# is gone" and "it was filed on the report day" cannot be told apart: both read ``FILED_SINCE``.
NO_REPORT_DAY = "no data: no report day"
FILED_SINCE = "no data: report already filed"
NO_QUARTERS = "no data: no quarterly SEC statements"
TOO_OLD = f"no data: newest SEC quarter older than {MAX_AGE_DAYS} days"
UNREADABLE = "no data: SEC statements could not be read"
_BALANCE = ("total_assets", "receivables", "inventory")
# ``cost_of_revenue``: a derived gross profit carries no filing date of its own, its two parts do.
_FLOWS = ("revenue", "gross_profit", "cost_of_revenue", "ebit", "net_income", "net_income_incl_minority",
          "operating_cash_flow")


def facts_filed_before(facts: dict, report_day: date) -> dict:
    """A raw ``companyfacts`` body with only the facts filed before ``report_day``: what the SEC held then."""
    day = report_day.isoformat()
    taxonomies = {}
    for taxonomy, concepts in (facts.get("facts") or {}).items():
        taxonomies[taxonomy] = {
            name: {**concept, "units": {unit: [f for f in rows if f.get("filed") and f["filed"] < day]
                                        for unit, rows in (concept.get("units") or {}).items()}}
            for name, concept in concepts.items()}
    return {**facts, "facts": taxonomies}


def _sec_value(rec: dict, field: str) -> float | None:
    return None if field in (rec.get("preliminary") or ()) else rec.get(field)


def _group_income(rec: dict) -> float | None:
    """The profit of the whole group, minority owners included, as the cash flow and the assets R7 sets it against are
    (#2894); the shareholders' part where the company files no group figure for the quarter."""
    group = _sec_value(rec, "net_income_incl_minority")
    return _sec_value(rec, "net_income") if group is None else group


def _all_filed_before(records: list[dict], fields: tuple[str, ...], day: str) -> bool:
    """Whether every SEC value of ``fields`` in ``records`` was filed before ``day``."""
    return all(filed < day for rec in records for f, filed in (rec.get("filed") or {}).items()
               if f in fields and _sec_value(rec, f) is not None)


def _year_end_balances(annual: list[dict]) -> dict[tuple[str, str], float]:
    """``{(field, period end): value}`` of the balance fields of the annual records."""
    return {(f, rec["period_ends"][f]): rec[f] for rec in annual for f in _BALANCE
            if rec.get(f) is not None and f in (rec.get("period_ends") or {})}


def _margin(part: float | None, revenue: float | None) -> float | None:
    return round(part / revenue, 3) if part is not None and revenue is not None and revenue > 0 else None


def rule_records(*, quarterly: list[dict], annual: list[dict], report_day: date | None) -> tuple[list[dict], str]:
    """``(rows, why)``: the last ``QUARTERS`` quarters R3 and R7 may read for a report on ``report_day``, newest first, and
    ``""``; or no rows and the reason (one of the constants above)."""
    if report_day is None:
        return [], NO_REPORT_DAY
    # A quarter without an income statement (a balance alone) is no quarter to score.
    quarters = sorted((r for r in quarterly
                       if _sec_value(r, "revenue") is not None or _group_income(r) is not None),
                      key=lambda r: r["period"], reverse=True)
    if not quarters:
        return [], NO_QUARTERS
    day = report_day.isoformat()
    if not (_all_filed_before(quarterly, _FLOWS + _BALANCE, day) and _all_filed_before(annual, _BALANCE, day)):
        return [], FILED_SINCE
    if (report_day - date.fromisoformat(quarters[0]["period"])).days > MAX_AGE_DAYS:
        return [], TOO_OLD

    year_end = _year_end_balances(annual)
    out = []
    for rec in quarters[:QUARTERS]:
        end = rec["period"]
        revenue, operating_income = _sec_value(rec, "revenue"), _sec_value(rec, "ebit")
        balance = {f: _sec_value(rec, f) for f in _BALANCE}
        balance = {f: year_end.get((f, end)) if v is None else v for f, v in balance.items()}
        out.append({
            "fiscal_date": end,
            "revenue": revenue,
            "gross_margin": _margin(_sec_value(rec, "gross_profit"), revenue),
            "operating_margin": _margin(operating_income, revenue),
            "operating_income": operating_income,
            "net_income": _group_income(rec),
            "cash_from_operations": _sec_value(rec, "operating_cash_flow"),
            **balance,
            "sga": None, "deferred_revenue": None, "rpo": None, "cash_net_income": None,
        })
    return out, ""
