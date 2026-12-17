"""SEC Form 13F — what the board needs from the ownership serving store.

The numbers come from the builder (``rcdata/build/ownership``, PR 16): it walks the SEC's Form 13F data sets and
the EDGAR daily index, keeps every filing and holding in Parquet, names each CUSIP through the spine and derives
the per-ticker metrics into ``ownership.duckdb``. ``load_totals`` reads them.

This module used to do all of that itself, into ``raw.duckdb``: download the data-set zips, ingest them, ask
OpenFIGI for a CUSIP map and derive ``sec13f_totals``. Two writers of the same numbers meant the board showed
whichever had run last, and on a machine where only the builder ever ran it showed nothing at all. The old path is
gone (G9); what stays here is the board's own material: the quarter calendar, the names and sectors (from
the spine), and the totals read.
"""
import logging
from datetime import date, datetime, timedelta
from typing import Optional

logger = logging.getLogger(__name__)

# The first quarter the board and its chart show (avo, 22 Nov 2026, #1442: "2019'a kadar"). The store holds 13F
# back to 2013q2; before this the closes and split factors are not read, so a chart reaching further would draw
# shares on a pre-split basis (NVDA's 10-for-1 of 2024 as a ten-fold jump).
START_QUARTER = "2019-03-31"

FILING_LAG_DAYS = 45  # 13F filings are due 45 days after quarter-end

def _quarter_end_before(d) -> date:
    """Latest quarter-end strictly before ``d``."""
    latest = date(d.year - 1, 12, 31)
    for m, day in ((3, 31), (6, 30), (9, 30), (12, 31)):
        qe = date(d.year, m, day)
        if qe < d:
            latest = qe
    return latest


def _add_quarter(qe: date) -> date:
    m = qe.month + 3
    y = qe.year
    if m > 12:
        m -= 12
        y += 1
    nxt = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
    return nxt - timedelta(days=1)


def quarter_ends(start: str = START_QUARTER, today: date = None) -> list:
    """Quarter-end ISO dates from ``start`` through the latest completed quarter."""
    start_d = date.fromisoformat(start)
    end_d = _quarter_end_before(today or date.today())
    out = []
    d = start_d
    while d <= end_d:
        out.append(d.isoformat())
        d = _add_quarter(d)
    return out


def quarter_label(qe: str) -> str:
    d = date.fromisoformat(qe)
    return f"{d.year} Q{(d.month - 1) // 3 + 1}"


def expected_report_date(today: date = None) -> str:
    """Latest quarter-end whose 13F filings are due by now (45-day lag)."""
    d = today or date.today()
    due = d - timedelta(days=FILING_LAG_DAYS)
    return _quarter_end_before(due + timedelta(days=1)).isoformat()


def release_schedule(n: int = 8, today: date = None) -> list:
    """Upcoming 13F release dates (45-day filing deadline) for the next ``n`` quarters, starting with the latest
    quarter end whose due date has not passed (#2251 F1: on 1 Apr the Q1 release due 15 May comes first)."""
    d = today or date.today()
    qe = _quarter_end_before(d)
    if qe + timedelta(days=FILING_LAG_DAYS) < d:
        qe = _add_quarter(qe)
    out = []
    for _ in range(n):
        due = qe + timedelta(days=FILING_LAG_DAYS)
        out.append({
            "report_period": quarter_label(qe.isoformat()),
            "quarter_end": qe.isoformat(),
            "filing_due": due.isoformat(),
            "weekday": due.strftime("%A"),
        })
        qe = _add_quarter(qe)
    return out


def _meta_type(kind) -> str:
    """The board's type of a spine ``security_type`` or a ``my_universe`` ``kind``: a fund (``etp``, ``etf``,
    ``trust``) is an ETF; anything else typed is a Stock."""
    k = str(kind or "").lower()
    return "ETF" if k in ("etp", "etf", "trust") else ("Stock" if k else "Other")


def load_sec13f_meta() -> dict:
    """``{ticker: {"name", "sector", "type"}}`` of the 13F tickers, from the spine's ``security`` rows.

    A ticker those rows do not name (#2163: a fund the spine holds only in its ``etf`` table) is named from ``etf``,
    then from avo's list (``my_universe``), as the Watch lists board does; it is a fund there and Unclassified. The list
    only names here, it decides no 13F row (the board is exempt from it, DECISIONS S7). The cached
    ``sec13f_security_meta`` (a UW screener pass) went with raw.duckdb (#860); a ticker none of them names has no
    entry, so the board shows it unnamed and Unclassified."""
    from revenuechaser.core.gics_map import UNCLASSIFIED, sector_or_unclassified
    from revenuechaser.rcdata import read
    tickers = [t for t in load_totals() if t]
    out = {}
    for r in read.identity(tickers):
        out[r["ticker"]] = {"name": r.get("name") or "", "sector": sector_or_unclassified(r.get("sector")),
                            "type": _meta_type(r.get("security_type"))}
    missing = {t for t in tickers if not (out.get(t) or {}).get("name")}
    if missing:
        named = {r["ticker"]: (r["name"], "etf") for r in read.etf_names(missing) if r.get("name")}
        rest = missing - set(named)
        if rest:
            named.update({r["ticker"]: (r["name"], r.get("kind")) for r in read.my_universe()
                          if r.get("ticker") in rest and r.get("name")})
        for t, (name, kind) in named.items():
            out[t] = {**out[t], "name": name} if t in out else {"name": name, "sector": UNCLASSIFIED,
                                                                 "type": _meta_type(kind)}
    return out


def normalize_period(raw: str) -> Optional[str]:
    """``31-MAR-2026`` -> ``2026-03-31`` (None if unparseable)."""
    if not raw:
        return None
    raw = raw.strip()
    for fmt in ("%d-%b-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def load_totals() -> dict:
    """The 13F per-ticker totals the board shows: its own file (``store``, #732) while it is current, else the
    builder's rows merged over the file's closed quarters. Asymmetric Growth reads the builder's rows directly
    (``core.ownership.sec13f_totals``, #16) and must not import this engine for them."""
    from revenuechaser.module_sec_13f import store
    return store.read_totals()
