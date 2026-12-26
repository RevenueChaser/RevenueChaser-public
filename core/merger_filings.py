"""Which companies are in the middle of a merger, from the stored SEC filing lists (#68): one rule for every board.

The price of a company under a cash offer follows the offer, so a chart or momentum rule reads something into it that is
not there. A board marks such a company and keeps it: an acquirer whose own holders vote files the same proxy. ``tied``
names the ones whose price already stands still at an offer, for a board that leaves them out (avo, 26 Dec 2026).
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

#: A price is tied to an offer when the highest of the last ``FLAT_SESSIONS`` closes is at most ``FLAT_RANGE`` above the
#: lowest and the filings show a deal. shortcut: both numbers were chosen on four days of autumn 2026, not on earlier years.
FLAT_SESSIONS = 10
FLAT_RANGE = 0.015
#: The first weeks of a deal: an 8-K for a signed contract (item 1.01) with proxy material or a merger communication at
#: most this long after it. Alone it is too wide (a loan signed near the annual meeting), so only ``tied`` reads it.
PAIR = timedelta(days=3)


def _companies(tickers: Iterable[str]) -> dict[int, list[str]]:
    tickers_of: dict[int, list[str]] = {}
    for row in read.fundamental_companies(tickers):
        if str(row["cik"] or "").isdigit():
            tickers_of.setdefault(int(row["cik"]), []).append(row["ticker"])
    return tickers_of


def newest(tickers: Iterable[str], as_of: date) -> dict[str, date]:
    """``{ticker: filing day}`` of the newest merger filing in the year up to ``as_of``; a ticker without one is absent."""
    tickers_of = _companies(tickers)
    out: dict[str, date] = {}
    for form in FORMS:
        for row in read.filing_items(tickers_of, form, as_of - LASTS):
            for ticker in tickers_of[int(row["cik"])]:
                if row["filing_date"] <= as_of:
                    out[ticker] = max(row["filing_date"], out.get(ticker, row["filing_date"]))
    return out


def _signing(tickers: Iterable[str], as_of: date) -> set[str]:
    """The tickers with the ``PAIR`` of filings in the year up to ``as_of``."""
    tickers_of = _companies(tickers)
    since = as_of - LASTS
    signed: dict[int, set[date]] = {}
    for row in read.filing_items(tickers_of, "8-K", since):
        if row["item"] == "1.01":
            signed.setdefault(int(row["cik"]), set()).add(row["filing_date"])
    return {ticker for form in ("DEFA14A", "425") for row in read.filing_items(signed, form, since)
            if row["filing_date"] <= as_of and any(timedelta(0) <= row["filing_date"] - day <= PAIR for day in signed[int(row["cik"])])
            for ticker in tickers_of[int(row["cik"])]}


def tied(tickers: Iterable[str], as_of: date) -> set[str]:
    """The tickers whose price is tied to an offer on ``as_of``: a merger filing or a fresh signing, and a flat price.

    Raises when no ticker has a stored company: the store then cannot say that nobody is being bought."""
    tickers = list(tickers)
    if tickers and not _companies(tickers):
        raise LookupError("no stored company for any of the tickers")
    deal = _signing(tickers, as_of) | set(newest(tickers, as_of))
    if not deal:
        return set()
    bars = read.ticker_bars(sorted(deal), start=as_of - timedelta(days=30), end=as_of)
    closes = {t: list(g["close"].dropna())[-FLAT_SESSIONS:] for t, g in bars.groupby("ticker")}
    return {t for t, c in closes.items() if len(c) == FLAT_SESSIONS and max(c) <= (1 + FLAT_RANGE) * min(c)}
