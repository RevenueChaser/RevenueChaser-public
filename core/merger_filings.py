"""Which companies are in the middle of a merger, from the stored SEC filing lists (#68): one rule for every board.

The price of a company under a cash offer follows the offer, so a chart or momentum rule reads something into it that is
not there. A board marks such a company and keeps it: an acquirer whose own holders vote files the same proxy.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta

from revenuechaser.rcdata import read

#: The proxies and information statements "relating to a merger", and a target's answer to a tender offer (EDGAR Filer
#: Manual volume II, table 3-2). shortcut: nothing in the weeks between the signing and the first of them, nor for a
#: company that files as a foreign issuer; the 8-K's item 1.01 covers any large contract, so it would need its text read.
FORMS = ("PREM14A", "DEFM14A", "PREM14C", "DEFM14C", "SC 14D9")
LASTS = timedelta(days=365)


def newest(tickers: Iterable[str], as_of: date) -> dict[str, date]:
    """``{ticker: filing day}`` of the newest merger filing in the year up to ``as_of``; a ticker without one is absent."""
    tickers_of: dict[int, list[str]] = {}
    for row in read.fundamental_companies(tickers):
        if str(row["cik"] or "").isdigit():
            tickers_of.setdefault(int(row["cik"]), []).append(row["ticker"])
    out: dict[str, date] = {}
    for form in FORMS:
        for row in read.filing_items(tickers_of, form, as_of - LASTS):
            for ticker in tickers_of[int(row["cik"])]:
                if row["filing_date"] <= as_of:
                    out[ticker] = max(row["filing_date"], out.get(ticker, row["filing_date"]))
    return out
