"""A company in the middle of a merger is known by its filings (#68)."""
from __future__ import annotations

from datetime import date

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
