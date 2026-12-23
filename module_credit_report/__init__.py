"""Weekly US credit market report board (#63): the reading of a weekly PDF, stored and checked against the PDF itself.

A weekly report arrives as a PDF in ``<RC_STORE_DIR>/inbox/credit_report/01_kredi_haftalik/``. The job
``credit_report.reading`` on EVREN (free LLM, ``module_credit_report/reader.py``; avo 17 Dec 2026 02:54, "A: EVREN
ile çıkar", #2346) reads it and writes one ``<sha256>.extract.json`` beside it; a hand-written reading still works.
The firewall never trusts it: ``ingest.py`` checks every cell of that file against the PDF's own page text
(``extract.py``) and writes ``boards/credit_report.duckdb``; ``board.py`` renders it on load from that file only.

Slice 1 (Brain, 6 Dec 2026, after step 0b and its part 2): the numbered-section layout that ten of the twelve
reports share, three sections: credit spreads (Bölüm 1), treasury and curve (Bölüm 2 and 3), and "Geçen Haftadan
Farklar". A report is keyed on its date, never on its issue number. A report in another layout (the old pre-series
shape, a mid-week cut) is listed as unread until a hand-written reading of its tables (layout ``tables``) arrives. The
report's own thresholds, scenarios and calibration ledger are later slices. Nothing from a real report (PDF, text, number) ever goes into this repository.
"""

# The weekly report's only input is the inbox folder; the AI debt section (#1753) reads TickerInside's file as the
# builder serves it, and the market's credit spreads.
# The own-count section (#1753) reads avo's list and the ownership store's fund_debt_holding, and each shown company's
# total debt through ``core.fundamentals_layer`` (its statements, and the SEC service's ``debt.note`` answers).
READS = ("fundamentals.companies", "fundamentals.statements", "identity.my_universe", "market.ai_debt",
         "market.series", "ownership.fund_debt", "sec.read")
