"""Which names the options datasets fetch.

- **The list set** (decision D2): SPX always, and the option watch list, read at each run through
  ``rcdata.read.watched("option")`` (the list of ``boards/watchlists.duckdb`` marked ``option``; there is no second
  accessor, and an unreadable list fails the run rather than read as empty). A name added
  to the list is in the next run's set; a name taken off it is no longer fetched, and its rows stay.
- **The earnings set** of session S: the screener-set names that report on one of the next ``REPORT_DAYS`` sessions
  (whether before the open or after the close), pass the Earnings Radar gates on S, and are not in the list set,
  which has their full chain already. Each is fetched once an evening, so a name is fetched on each of the
  ``REPORT_DAYS`` evenings before its report (avo's D1, 10 Nov 2026: the evening set widened to two days; no
  intraday mode, 11 Nov 2026).
- **The Option watch + earnings list** (was "the Option watch + earnings list"; avo 11 Dec 2026, "B") (``ibkr/iv_history``, #1640): the list set, then every name with a coming report in the next
  ``IV_REPORT_WINDOW`` days on the fundamentals calendar (``earnings_event``, not UW's screener, which ends with UW),
  so Earnings Radar has IBKR's IV30 and IV rank for the names it shows. A name stays ``AFTER_REPORT_DAYS`` after
  its report (avo 18 Dec 2026, "A": "Bilanço açıklandıktan sonra da listede kalsın", 30 days), so the move and the IV
  crush after it are in the chain. Only the evening chain and ``option_quote`` keep those 30 days (avo 18 Dec 2026,
  "A1"); the IV history pulls (``ibkr/iv_history``, ``uw/iv_history``) ask the set with ``after_days=0``.
"""
from __future__ import annotations

from datetime import date

from ....core import calendar

# Fetched whatever the list holds (newdata.OPTIONS_ALWAYS shows the same name on the Settings card).
ALWAYS = ("SPX",)
REPORT_DAYS = 2   # the next sessions whose reporters are in the earnings set (avo's D1)
IV_REPORT_WINDOW = 28   # calendar days: the reporting window Earnings Radar shows (``option_screener``'s 28)
AFTER_REPORT_DAYS = 30  # calendar days a reporter stays in the set after its report


def list_names() -> list[str]:
    """SPX, then the option watch list in ticker order, each once."""
    from ... import read
    return [*ALWAYS, *sorted(read.watched("option") - set(ALWAYS))]


# earnings_event.report_time in er_options.report_session's words (as fundamentals' earnings view maps it).
REPORT_SESSION = {"pre-market": "premarket", "post-market": "afterhours"}


def coming_reports(session: date) -> dict[str, tuple[date, str | None]]:
    """``{ticker: (report_date, report_time)}`` of the names reporting on one of the next ``REPORT_DAYS`` sessions.

    Every ``read.earnings_events`` row whose report date is among those sessions (confirmed or not) counts; a name
    reporting more than once in the window keeps its earliest report date and that row's report time. Tickers are
    upper-cased.
    """
    from ... import read
    days, d = set(), session
    for _ in range(REPORT_DAYS):
        days.add(d := calendar.next_trading_day(d))
    out: dict[str, tuple[date, str | None]] = {}
    for r in read.earnings_events(start=min(days), end=max(days)):
        ticker = str(r.get("ticker") or "").strip().upper()
        day = r.get("report_date")
        if not ticker or day not in days:
            continue
        if ticker not in out or day < out[ticker][0]:
            out[ticker] = (day, REPORT_SESSION.get(r.get("report_time"), r.get("report_time")))
    return out


def watch_earnings_names(today: date, after_days: int = AFTER_REPORT_DAYS) -> list[str]:
    """The list set, then the names with a report from ``today - after_days`` to ``today + IV_REPORT_WINDOW``, each
    once. ``after_days`` 0 is the set before 18 Dec 2026 (coming reports only): the IV history pulls ask it, because
    avo's A1 (18 Dec 2026) keeps the 30 days to the evening chain and ``option_quote``."""
    return [r["ticker"] for r in watch_earnings_rows(today, after_days)]


def watch_earnings_rows(today: date, after_days: int = AFTER_REPORT_DAYS) -> list[dict]:
    """:func:`watch_earnings_names` with why each name is in the set: ``{ticker, reasons}``, ``reasons`` being
    ``"always"`` (SPX), ``"list"`` (the option watch list), ``"reports <date>"`` (its first coming report in the
    window) and ``"reported <date>"`` (its latest report in the last ``after_days``), every one that holds. Same names in the same order; the Watch lists board shows it (plan v6 step 15)."""
    from datetime import timedelta
    from ... import read
    first = list_names()
    reports: dict[str, str] = {}
    reported: dict[str, str] = {}
    for r in read.earnings_events(start=today - timedelta(days=after_days),
                                  end=today + timedelta(days=IV_REPORT_WINDOW)):
        if not r.get("ticker"):
            continue
        t = str(r["ticker"]).strip().upper()
        when = str(r["report_date"])[:10] if r.get("report_date") else "date unknown"
        if r.get("confirmed") or when < today.isoformat():
            if after_days and (t not in reported or when > reported[t]):     # the latest report it had
                reported[t] = when
        elif t not in reports or when < reports[t]:            # the first coming report, whatever the row order
            reports[t] = when
    rows = [{"ticker": t, "reasons": ["always" if t in ALWAYS else "list"]} for t in first]

    def why(t: str) -> list[str]:
        return ([f"reports {reports[t]}"] if t in reports else []) + (
            [f"reported {reported[t]}"] if t in reported else [])
    for row in rows:
        row["reasons"] += why(row["ticker"])
    on = set(first)
    rows += [{"ticker": t, "reasons": why(t)} for t in sorted((set(reports) | set(reported)) - on)]
    return rows


def earnings_set(session: date, screener_rows: list[dict], on_list: set[str]) -> list[dict]:
    """The rows of ``screener_rows`` (``option_screener_daily`` of ``session``) in the earnings set, by ticker."""
    days, d = set(), session
    for _ in range(REPORT_DAYS):
        days.add(d := calendar.next_trading_day(d))
    return sorted((r for r in screener_rows
                   if r["report_date"] in days and r["passes_gates"] and r["ticker"] not in on_list),
                  key=lambda r: r["ticker"])
