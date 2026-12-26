"""A company in the middle of a merger is known by its filings (#68)."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from revenuechaser.core import merger_filings
from revenuechaser.rcdata.tests import fund_store

AS_OF = date(2026, 12, 23)


def _filed(cik, form, day):
    return {"cik": cik, "accession": f"{cik}-{form}-{day}", "form": form, "filing_date": day}


def test_the_newest_merger_filing_of_the_year_up_to_the_day_counts():
    fund_store.put_companies([("SOLD", "0000000011"), ("SOLD.B", "11"), ("BID", "12"), ("OLD", "13"), ("LATER", "14"), ("PLAIN", "15"), ("ODD", "x")])
    fund_store.put_filings([
        _filed("11", "PREM14A", date(2026, 11, 6)), _filed("11", "DEFM14A", date(2026, 11, 16)),
        _filed("12", "SC 14D9", date(2025, 12, 23)),                                                 # 365 days before
        _filed("13", "DEFM14A", date(2025, 12, 22)), _filed("14", "DEFM14A", date(2026, 12, 24)),
        _filed("15", "DEF 14A", date(2026, 5, 1)), _filed("15", "8-K", date(2026, 11, 1))])
    names = ["SOLD", "SOLD.B", "BID", "OLD", "LATER", "PLAIN", "ODD", "NOBODY"]
    assert merger_filings.newest(names, AS_OF) == {
        "SOLD": date(2026, 11, 16), "SOLD.B": date(2026, 11, 16), "BID": date(2025, 12, 23)}
    assert merger_filings.newest([], AS_OF) == {}


def test_a_price_is_tied_with_a_deal_in_the_filings_and_ten_flat_closes(monkeypatch):
    fund_store.put_companies([(t, str(i)) for i, t in enumerate(("PROXY", "FRESH", "MOVES", "LOAN", "LATE", "SHORT", "QUIET"), 21)])
    signed = {"items": "1.01,9.01"}
    fund_store.put_filings([
        _filed("21", "DEFM14A", date(2026, 11, 16)),
        {**_filed("22", "8-K", date(2026, 12, 1)), **signed}, _filed("22", "425", date(2026, 12, 4)),          # 3 days after
        _filed("23", "DEFM14A", date(2026, 11, 16)),
        {**_filed("24", "8-K", date(2026, 12, 1)), "items": "2.02"}, _filed("24", "DEFA14A", date(2026, 12, 1)),   # no contract
        {**_filed("25", "8-K", date(2026, 12, 1)), **signed}, _filed("25", "DEFA14A", date(2026, 12, 5)),      # 4 days after
        _filed("26", "DEFM14A", date(2026, 11, 16))])
    asked = []

    def bars(tickers, start, end):
        assert end == AS_OF and start < AS_OF - timedelta(days=16)      # nothing after the day, and room for ten sessions
        asked.extend(tickers)
        return pd.DataFrame([{"ticker": t, "close": 200.0 if i == 0 else 100.0 + (i % 2) * (2.0 if t == "MOVES" else 1.4)}
                             for t in tickers for i in range(10 if t == "SHORT" else 11) if not (t == "SHORT" and i == 5)])
    monkeypatch.setattr(merger_filings.read, "ticker_bars", bars)
    names = ["PROXY", "FRESH", "MOVES", "LOAN", "LATE", "SHORT", "QUIET"]
    assert merger_filings.tied(names, AS_OF) == {"PROXY", "FRESH"}
    assert sorted(asked) == ["FRESH", "MOVES", "PROXY", "SHORT"]          # prices are read for names with a deal only
    assert merger_filings.tied(["QUIET"], AS_OF) == set()
    assert merger_filings.tied(names, AS_OF - timedelta(days=400)) == set()
    with pytest.raises(LookupError):
        merger_filings.tied(["NOBODY"], AS_OF)
