"""The spine's test sources: the build plan's 10 example names in each source's documented shape.

**Not recorded from the real sources** (no WRDS, OpenFIGI or fund-file call is made from here, and the one sec.gov
request this thread tried was refused for its User-Agent). The shapes follow each source's documentation; the
values are chosen for the tests. The SEC CIKs and the CUSIPs are the issuers' real ones as far as known here; the
Compustat gvkeys and iids are illustrative.

The names and what each one tests:

| Name | Case |
|---|---|
| MSFT | the plain case: Nasdaq, linked by ticker, CUSIP, FIGI, GICS, in the S&P 500 and the Nasdaq-100 |
| HEI, HEI-A | two share classes of one CIK and one gvkey, told apart by Compustat's ``tic`` (``HEI.A``) |
| ETN | a CINS CUSIP (Ireland): no US ISIN is derived; Compustat's own ISIN item fills it |
| AEM | a Canadian issuer: a numeric CUSIP whose real ISIN is ``CA...``, so no ``US`` ISIN may be derived |
| TM | an ADR (OpenFIGI ``ADR``), NYSE |
| CNA | a CIK with two Compustat companies: only the ticker match decides |
| FDX | a fund file writes it with a CUSIP only (matched by CUSIP) |
| NVR | OpenFIGI has no FIGI for its CUSIP (``tier_a_no_figi``) |
| WFC-PC | a preferred (the ``-P`` ticker rule): Tier B, no Compustat link |
| VYLR | a new listing Compustat's snapshot does not hold yet (the new-name query); an old, delisted company that
left the S&P 500 in 2009 still carries Compustat tic VYLR (a reused ticker: its history must not become VYLR's) |

Plus WFC (common, so WFC-PC's CIK has two tickers), an OTC name (Tier C), a row with no exchange (Tier D) and an ETF
(SPY: OpenFIGI ``ETP``, Tier B).
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import re

SEC_FILE = {
    "fields": ["cik", "name", "ticker", "exchange"],
    "data": [
        [789019, "MICROSOFT CORP", "MSFT", "Nasdaq"],
        [46619, "HEICO CORP", "HEI", "NYSE"],
        [46619, "HEICO CORP", "HEI.A", "NYSE"],
        [1551182, "Eaton Corp plc", "ETN", "NYSE"],
        [1094517, "TOYOTA MOTOR CORP/", "TM", "NYSE"],
        [21175, "CNA FINANCIAL CORP", "CNA", "NYSE"],
        [1048911, "FEDEX CORP", "FDX", "NYSE"],
        [906163, "NVR INC", "NVR", "NYSE"],
        [72971, "WELLS FARGO & COMPANY/MN", "WFC", "NYSE"],
        [72971, "WELLS FARGO & COMPANY/MN", "WFC-PC", "NYSE"],
        [2000001, "VYLR HOLDINGS INC", "VYLR", "Nasdaq"],
        [1114925, "AGNICO EAGLE MINES LTD", "AEM", "NYSE"],
        [884394, "SPDR S&P 500 ETF TRUST", "SPY", "NYSE"],
        [3000001, "SOME OTC CO", "OTCX", "OTC"],
        [3000002, "NO EXCHANGE CO", "NOEX", None],
    ],
}
NAMES = ("MSFT", "HEI", "HEI-A", "ETN", "TM", "CNA", "FDX", "NVR", "WFC-PC", "VYLR")

# ── The SEC fund file (``sec/company_tickers_mf``) ───────────────────────────────────────────────────────────
#
# The same ``{"fields": [...], "data": [[...]]}`` shape as the equity file, with the fund file's own four fields.
# The rows are chosen for the ETF rule's edge cases, not recorded from the real file (which was measured once:
# 28,614 rows, 1,160 CIKs, 12,266 series):
#
# | Symbol | Case |
# |---|---|
# | XLK, SOXX, QQQ | plain ETF candidates: 3 and 4 letters, no X rule to apply |
# | LACAX, ACRNX | the classic open-end share class: 5 letters ending in X, dropped |
# | elfnx | the same, written lower case: normalised first, then dropped (the file holds 25 such rows) |
# | AAAX | 4 letters ending in X: the rule keeps it, so a mutual fund this short is a known false positive |
# | QINSQ | 5 letters not ending in X: the rule keeps it |
# | (NWAGX), n/a, "" | symbols that do not parse: dropped and counted, never guessed at |
# | NOCIK | a row whose cik is null: dropped for its own reason, not reported as a bad symbol |
# | NOCLASS | a row whose classId is blank: dropped, because keying on a blank would collapse every such row |
# | DUPCLS | the same class id twice, with two symbols: the first row wins |
# | TWINA, TWINB | two class ids of one series: both are rows, so `fund` has no unique ticker and none is claimed |
#
# SPY and GLD are **not** here, and that is the real file too: SPY is a unit investment trust and GLD a commodity
# trust, so neither has a series and a class. They are rows of the equity file (``SEC_FILE`` holds SPY).
SEC_MF_FILE = {
    "fields": ["cik", "seriesId", "classId", "symbol"],
    "data": [
        [1067839, "S000019524", "C000067288", "XLK"],
        [1100663, "S000035196", "C000108211", "SOXX"],
        [1067839, "S000019525", "C000067289", "QQQ"],
        [2110, "S000009184", "C000024954", "LACAX"],
        [2110, "S000009184", "C000024957", "ACRNX"],
        [2110, "S000009185", "C000024958", "elfnx"],
        [2110, "S000009186", "C000024959", "AAAX"],
        [2110, "S000009187", "C000024960", "QINSQ"],
        [2110, "S000009188", "C000024961", "(NWAGX)"],
        [2110, "S000009189", "C000024962", "n/a"],
        [2110, "S000009190", "C000024963", ""],
        [None, "S000009191", "C000024964", "NOCIK"],
        [2110, "S000009192", "", "NOCLASS"],
        [2110, "S000009193", "C000024965", "DUPCLS"],
        [2110, "S000009193", "C000024965", "DUPCLX"],
        [2110, "S000009194", "C000024966", "TWINA"],
        [2110, "S000009194", "C000024967", "TWINB"],
    ],
}
#: What the ETF rule keeps out of ``SEC_MF_FILE``, in ticker order.
MF_ETF_TICKERS = ("AAAX", "DUPCLS", "QINSQ", "QQQ", "SOXX", "TWINA", "TWINB", "XLK")
#: What does not parse, so never reaches the table.
MF_UNPARSED = ("(NWAGX)", "n/a", "")
#: Every ticker the file yields a row for, in the order ``fund`` serves them.
MF_TICKERS = ("AAAX", "ACRNX", "DUPCLS", "ELFNX", "LACAX", "QINSQ", "QQQ", "SOXX", "TWINA", "TWINB", "XLK")

# ── Compustat ────────────────────────────────────────────────────────────────────────────────────────────────

#: ``loc`` is the company's own country as Compustat spells it (alpha-3); the spine serves it as
#: ``security.country`` (spine 10). A row without one is a company Compustat does not place.
COMPANY = [
    {"gvkey": "012141", "conm": "MICROSOFT CORP", "cik": "0000789019", "loc": "USA"},
    {"gvkey": "005567", "conm": "HEICO CORP", "cik": "0000046619", "loc": "USA"},
    {"gvkey": "016478", "conm": "EATON CORP PLC", "cik": "0001551182", "loc": "IRL"},
    {"gvkey": "010581", "conm": "TOYOTA MOTOR CORP", "cik": "0001094517", "loc": "JPN"},
    {"gvkey": "002968", "conm": "CNA FINANCIAL CORP", "cik": "0000021175", "loc": "USA"},
    {"gvkey": "099999", "conm": "CNA SURETY CORP (OLD)", "cik": "0000021175"},
    {"gvkey": "004598", "conm": "FEDEX CORP", "cik": "0001048911"},
    {"gvkey": "025648", "conm": "NVR INC", "cik": "0000906163"},
    {"gvkey": "008007", "conm": "WELLS FARGO & CO", "cik": "0000072971"},
    {"gvkey": "001000", "conm": "SPDR S&P 500 ETF TRUST", "cik": "0000884394"},
    {"gvkey": "001186", "conm": "AGNICO EAGLE MINES LTD", "cik": "0001114925", "loc": "CAN"},
    # A company that left the S&P 500 in 2009 and was delisted, still carrying tic VYLR: today VYLR is another CIK.
    {"gvkey": "123456", "conm": "OLD VAYLOR CORP", "cik": "0000999999"},
]
NEW_COMPANY = [{"gvkey": "040001", "conm": "VYLR HOLDINGS INC", "cik": "0002000001"}]
SECURITY = [
    {"gvkey": "012141", "iid": "01", "tic": "MSFT", "cusip": "594918104", "exchg": 14, "excntry": "USA",
     "secstat": "A", "tpci": "0", "dldtei": None},
    {"gvkey": "005567", "iid": "01", "tic": "HEI", "cusip": "422806109", "exchg": 11, "excntry": "USA",
     "secstat": "A", "tpci": "0", "dldtei": None},
    {"gvkey": "005567", "iid": "02", "tic": "HEI.A", "cusip": "422806208", "exchg": 11, "excntry": "USA",
     "secstat": "A", "tpci": "0", "dldtei": None},
    {"gvkey": "016478", "iid": "01", "tic": "ETN", "cusip": "G29183103", "exchg": 11, "excntry": "USA",
     "secstat": "A", "tpci": "0", "dldtei": None},
    {"gvkey": "010581", "iid": "90", "tic": "TM", "cusip": "892331307", "exchg": 11, "excntry": "USA",
     "secstat": "A", "tpci": "F", "dldtei": None},
    {"gvkey": "002968", "iid": "01", "tic": "CNA", "cusip": "126117100", "exchg": 11, "excntry": "USA",
     "secstat": "A", "tpci": "0", "dldtei": None},
    {"gvkey": "099999", "iid": "01", "tic": "SUR", "cusip": "12612L108", "exchg": 11, "excntry": "USA",
     "secstat": "I", "tpci": "0", "dldtei": "2011-06-01"},
    {"gvkey": "004598", "iid": "01", "tic": "FDX", "cusip": "31428X106", "exchg": 11, "excntry": "USA",
     "secstat": "A", "tpci": "0", "dldtei": None},
    {"gvkey": "025648", "iid": "01", "tic": "NVR", "cusip": "62944T105", "exchg": 11, "excntry": "USA",
     "secstat": "A", "tpci": "0", "dldtei": None},
    {"gvkey": "008007", "iid": "01", "tic": "WFC", "cusip": "949746101", "exchg": 11, "excntry": "USA",
     "secstat": "A", "tpci": "0", "dldtei": None},
    {"gvkey": "001000", "iid": "01", "tic": "SPY", "cusip": "78462F103", "exchg": 11, "excntry": "USA",
     "secstat": "A", "tpci": "%", "dldtei": None},
    {"gvkey": "123456", "iid": "01", "tic": "VYLR", "cusip": "92921Q100", "exchg": 11, "excntry": "USA",
     "secstat": "I", "tpci": "0", "dldtei": "2009-07-15"},
    {"gvkey": "001186", "iid": "01", "tic": "AEM", "cusip": "008474108", "exchg": 11, "excntry": "CAN",
     "secstat": "A", "tpci": "0", "dldtei": None},
]
NEW_SECURITY = [{"gvkey": "040001", "iid": "01", "tic": "VYLR", "cusip": "92921V109", "exchg": 14, "excntry": "USA",
                 "secstat": "A", "tpci": "0", "dldtei": None}]
IDHIST = [
    {"gvkey": "012141", "iid": "01", "item": "TIC", "itemvalue": "MSFT", "efffrom": "1986-03-13", "effthru": None},
    # MSFT's CUSIP before a (made-up) change: a fund file still writing it is MSFT, not a conflict.
    {"gvkey": "012141", "iid": "01", "item": "CUSIP", "itemvalue": "594918100", "efffrom": "1986-03-13",
     "effthru": "2001-12-31"},
    {"gvkey": "005567", "iid": "02", "item": "TIC", "itemvalue": "HEI.A", "efffrom": "1998-04-01", "effthru": None},
    {"gvkey": "005567", "iid": "02", "item": "CUSIP", "itemvalue": "422806208", "efffrom": "1998-04-01",
     "effthru": None},
    {"gvkey": "002968", "iid": "01", "item": "EXCHG", "itemvalue": "11", "efffrom": "1970-01-01", "effthru": None},
    {"gvkey": "777777", "iid": "01", "item": "TIC", "itemvalue": "NOTOURS", "efffrom": "2000-01-01", "effthru": None},
    # ``ISIN`` items, the same shape and dates as the ``CUSIP`` ones. MSFT's first one is the ISIN of its own
    # earlier CUSIP (594918100 above) and ended with it: the period in force is the one the spine must serve. AEM is Canadian, so its real ISIN is a ``CA`` one that no ``US`` + CUSIP
    # derivation can produce; ETN is a CINS, which the derivation refuses outright.
    {"gvkey": "012141", "iid": "01", "item": "ISIN", "itemvalue": "US5949181003", "efffrom": "1986-03-13",
     "effthru": "2001-12-31"},
    {"gvkey": "012141", "iid": "01", "item": "ISIN", "itemvalue": "US5949181045", "efffrom": "2002-01-01",
     "effthru": None},
    {"gvkey": "001186", "iid": "01", "item": "ISIN", "itemvalue": "CA0084741085", "efffrom": "2013-01-01",
     "effthru": None},
    {"gvkey": "016478", "iid": "01", "item": "ISIN", "itemvalue": "IE00B8KQN827", "efffrom": "2012-11-30",
     "effthru": None},
]
NEW_IDHIST = [{"gvkey": "040001", "iid": "01", "item": "TIC", "itemvalue": "VYLR", "efffrom": "2026-10-01",
               "effthru": None}]
HGIC = [
    {"gvkey": "012141", "indfrom": "1999-01-01", "indthru": None, "gsector": "45", "ggroup": "4510", "gind": "451030",
     "gsubind": "45103020"},
    {"gvkey": "005567", "indfrom": "1999-01-01", "indthru": "2015-12-31", "gsector": "20", "ggroup": "2010",
     "gind": "201010", "gsubind": "20101010"},
    {"gvkey": "005567", "indfrom": "2016-01-01", "indthru": None, "gsector": "20", "ggroup": "2010", "gind": "201010",
     "gsubind": "20101010"},
    {"gvkey": "016478", "indfrom": "2012-11-30", "indthru": None, "gsector": "20", "ggroup": "2010", "gind": "201040",
     "gsubind": "20104010"},
    {"gvkey": "010581", "indfrom": "1999-01-01", "indthru": None, "gsector": "25", "ggroup": "2510", "gind": "251020",
     "gsubind": "25102010"},
    {"gvkey": "002968", "indfrom": "1999-01-01", "indthru": None, "gsector": "40", "ggroup": "4030", "gind": "403010",
     "gsubind": "40301040"},
    {"gvkey": "004598", "indfrom": "1999-01-01", "indthru": None, "gsector": "20", "ggroup": "2030", "gind": "203020",
     "gsubind": "20302010"},
    {"gvkey": "025648", "indfrom": "1999-01-01", "indthru": None, "gsector": "25", "ggroup": "2520", "gind": "252010",
     "gsubind": "25201030"},
    {"gvkey": "008007", "indfrom": "1999-01-01", "indthru": None, "gsector": "40", "ggroup": "4010", "gind": "401010",
     "gsubind": "40101010"},
    {"gvkey": "001186", "indfrom": "1999-01-01", "indthru": None, "gsector": "15", "ggroup": "1510", "gind": "151040",
     "gsubind": "15104030"},
]
# Compustat Global: one Dutch company with an ISIN, and the names of its GICS codes.
G_COMPANY = [{"gvkey": "001166", "conm": "ASM INTERNATIONAL NV", "loc": "NLD", "gsector": "45", "ggroup": "4530",
              "gind": "453010", "gsubind": "45301010"}]
G_SECURITY = [{"gvkey": "001166", "iid": "01W", "isin": "NL0000334118", "excntry": "NLD", "secstat": "A", "tpci": "0"}]
GICCD = [{"giccd": "45", "gictype": "GSECTOR", "gicdesc": "Information Technology", "gicstat": "A"},
         {"giccd": "45301010", "gictype": "GSUBIND", "gicdesc": "Semiconductor Materials & Equipment", "gicstat": "A"}]
IDX = [
    {"gvkey": "012141", "iid": "01", "gvkeyx": "000003", "valid_from": "1994-06-01", "thru": None},
    {"gvkey": "016478", "iid": "01", "gvkeyx": "000003", "valid_from": "1957-03-04", "thru": None},
    {"gvkey": "004598", "iid": "01", "gvkeyx": "000003", "valid_from": "1980-12-31", "thru": None},
    {"gvkey": "025648", "iid": "01", "gvkeyx": "000003", "valid_from": "2023-09-18", "thru": None},
    {"gvkey": "008007", "iid": "01", "gvkeyx": "000003", "valid_from": "1976-06-30", "thru": None},
    {"gvkey": "005567", "iid": "01", "gvkeyx": "024248", "valid_from": "2010-01-04", "thru": "2026-10-02"},
    {"gvkey": "005567", "iid": "02", "gvkeyx": "024248", "valid_from": "2010-01-04", "thru": None},
    {"gvkey": "123456", "iid": "01", "gvkeyx": "000003", "valid_from": "2001-03-01", "thru": "2009-06-30"},
]


class FakeWrds:
    """A WRDS connection that answers the eight Compustat tables from the rows above and records every query."""

    def __init__(self, with_new=True):
        self.queries: list[str] = []
        self.closed = False
        self.with_new = with_new

    def raw_sql(self, sql: str):
        self.queries.append(sql)
        table = re.search(r"FROM comp\.(\w+)", sql).group(1)
        rows = {"company": COMPANY + (NEW_COMPANY if self.with_new else []),
                "security": SECURITY + (NEW_SECURITY if self.with_new else []),
                "sec_idhist": IDHIST + (NEW_IDHIST if self.with_new else []), "co_hgic": HGIC,
                "idxcst_his": IDX, "g_company": G_COMPANY, "g_security": G_SECURITY, "r_giccd": GICCD}[table]
        ciks = re.search(r"cik IN \(([^)]*)\)", sql)
        if ciks:
            want = set(re.findall(r"'(\d+)'", ciks.group(1)))
            rows = [r for r in rows if r["cik"] in want]
        gvkeys = re.search(r"gvkey IN \(([^)]*)\)", sql)
        if gvkeys:
            want = set(re.findall(r"'(\d+)'", gvkeys.group(1)))
            rows = [r for r in rows if r["gvkey"] in want]
        return [dict(r) for r in rows]

    def query(self, sql: str, out) -> int:
        """The worker's side (``wrds.Worker.query``): the answer as gzip JSON lines of text values, as
        ``wrds_worker.py`` writes them."""
        rows = self.raw_sql(sql)
        write_jsonl(out, rows)
        return len(rows)

    def close(self):
        self.closed = True


def write_jsonl(path, rows) -> None:
    import gzip
    import pathlib
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps({k: (None if v is None else str(v)) for k, v in r.items()}) + "\n")


def without_new(rows: list[dict], new: list[dict]) -> list[dict]:
    return [r for r in rows if r not in new]


# ── OpenFIGI ─────────────────────────────────────────────────────────────────────────────────────────────────

FIGI = {
    "594918104": {"figi": "BBG000BPH459", "ticker": "MSFT", "securityType": "Common Stock", "exchCode": "US",
                  "compositeFIGI": "BBG000BPH459", "shareClassFIGI": "BBG001S5TD05", "securityType2": "Common Stock",
                  "marketSector": "Equity", "name": "MICROSOFT CORP"},
    "422806109": {"figi": "BBG000BL3X00", "ticker": "HEI", "securityType": "Common Stock", "exchCode": "US"},
    "422806208": {"figi": "BBG000BL3Y00", "ticker": "HEI/A", "securityType": "Common Stock", "exchCode": "US"},
    "G29183103": {"figi": "BBG000BJ3PD2", "ticker": "ETN", "securityType": "Common Stock", "exchCode": "US"},
    "892331307": {"figi": "BBG000BGTHL6", "ticker": "TM", "securityType": "ADR", "exchCode": "US",
                  "securityType2": "Depositary Receipt"},
    "126117100": {"figi": "BBG000BFN3P1", "ticker": "CNA", "securityType": "Common Stock", "exchCode": "US"},
    "31428X106": {"figi": "BBG000BJF1Z8", "ticker": "FDX", "securityType": "Common Stock", "exchCode": "US"},
    "949746101": {"figi": "BBG000BWQFY7", "ticker": "WFC", "securityType": "Common Stock", "exchCode": "US"},
    "78462F103": {"figi": "BBG000BDTBL9", "ticker": "SPY", "securityType": "ETP", "exchCode": "US"},
    "92921V109": {"figi": "BBG0VYLR0000", "ticker": "VYLR", "securityType": "Common Stock", "exchCode": "US"},
    "008474108": {"figi": "BBG000BX3V12", "ticker": "AEM", "securityType": "Common Stock", "exchCode": "US"},
}


# OpenFIGI's ``TICKER`` answers, keyed by the symbol the job asks (OpenFIGI's spelling, ``figi_symbol``). Only a
# name with no CUSIP needs one: the spine asks a TICKER job for a Tier A row with no CUSIP and no FIGI. NVR is the
# fixture's case, with its ``comp.security`` row dropped by the test so that its CIK finds no security and no CUSIP.
TICKER_FIGI = {
    "NVR": {"figi": "BBG000BW5N90", "ticker": "NVR", "securityType": "Common Stock", "exchCode": "US",
            "compositeFIGI": "BBG000BW5N90", "shareClassFIGI": "BBG001S5TNC0", "securityType2": "Common Stock",
            "marketSector": "Equity", "name": "NVR INC"},
}


def figi_answer(request):
    """The mapping endpoint: one entry per job, ``data`` for a known code asked with its own id type, the documented
    warning otherwise. A CINS (a letter first) is found only as ``ID_CINS``: asked as ``ID_CUSIP``, OpenFIGI found
    none of the 2,092 CINS the first live map held (homesrv, 2026-10-28); here a CUSIP is found only as ``ID_CUSIP``.
    A ``TICKER`` job is answered from ``TICKER_FIGI``, whose value may be a list when one symbol has several
    listings (OpenFIGI answers a ``TICKER`` job with every listing it knows)."""
    jobs = json.loads(request.content)

    def hit(job):
        if job.get("idType") == "TICKER":
            return TICKER_FIGI.get(job["idValue"])
        own = "ID_CINS" if job["idValue"][:1].isalpha() else "ID_CUSIP"
        return FIGI.get(job["idValue"]) if job.get("idType") == own else None
    out = [{"data": h if isinstance(h, list) else [h]} if (h := hit(j)) else {"warning": "No identifier found."}
           for j in jobs]
    return 200, json.dumps(out).encode(), {"content-type": "application/json"}


# ── Fund files ───────────────────────────────────────────────────────────────────────────────────────────────
# The iShares and Invesco shapes follow the real files of 28 Oct 2026 (#237); the values are the tests'.

# (ticker as the file writes it, CUSIP or None, name)
SP500 = [("MSFT", "594918104", "MICROSOFT CORP"), ("ETN", "G29183103", "EATON CORP PLC"),
         ("FDX", "31428X106", "FEDEX CORP"), ("NVR", "62944T105", "NVR INC"), ("WFC", "949746101", "WELLS FARGO")]
SP400 = [("HEI", "422806109", "HEICO CORP"), ("HEI.A", "422806208", "HEICO CORP CLASS A")]


def ssga_xlsx(holdings) -> bytes:
    """SSGA's daily holdings workbook: four preamble rows, the header, the lines, a blank row, a footnote."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["Fund Name:", "SPDR S&P 500 ETF Trust"])
    ws.append(["Ticker Symbol:", "SPY"])
    ws.append(["Holdings:", "As of 27-Oct-2026"])
    ws.append([])
    ws.append(["Name", "Ticker", "Identifier", "SEDOL", "Weight", "Sector", "Shares Held", "Local Currency"])
    for t, cusip, name in holdings:
        ws.append([name, t, cusip or "", "", 1.0, "Information Technology", 1000, "USD"])
    ws.append(["US DOLLAR", "CASH_USD", "", "", 0.1, "-", 5, "USD"])
    ws.append([])
    ws.append(["Past performance is not a guarantee of future results."])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# A fund file's request, by the part of its URL that names the fund (the http mock matches a substring).
ISHARES_ROUTE = {"IVV": "products/239726/", "IJH": "products/239763/", "IJR": "products/239774/",
                 "IWM": "products/239710/"}


def ishares_csv(holdings, drop_dash=False, typed=True, weight_col="Market Weight") -> bytes:
    """iShares' ``latest-holdings.csv``, in both shapes the issuer serves (both measured 30 Oct 2026): eight
    preamble lines and a blank one, the header, the lines (every value quoted), a blank line.

    ``typed`` is the core funds' shape (IVV, IJH, IJR, and IAK): a ``Type`` column tells a stock from a swap or a
    warrant, both of which iShares files under ``Asset Class`` Equity, and the weight is ``Market Weight``. Without
    ``typed`` it is the sector and industry funds' shape (SOXX, IBB, ITA, ITB, IGV): no ``Type`` column, the weight
    is ``Weight (%)``, and the lines that are no holding of a stock are a money-market fund, cash collateral, a
    future and cash, each under ``Asset Class`` of its own. ``drop_dash`` writes class tickers without the dot
    (iShares' ``BRKB`` style). ``weight_col="Weight (%)"`` with ``typed`` is ICLN's shape (9 Nov 2026): ``Type``, but
    the weight in ``Weight (%)`` and no ``Market Weight`` or ``Notional Weight``."""
    head = ['iShares Core S&P 500 ETF', 'Fund Holdings as of,"Oct 27, 2026"', 'Inception Date,"May 15, 2000"',
            'Shares Outstanding,"1,000,000.00"', 'Stock,"-"', 'Bond,"-"', 'Cash,"-"', 'Other,"-"', '']
    cols = (["Ticker", "Name", "Type", "Sector", "Asset Class", "Market Value", "Notional Value", "Quantity",
             "Price", "Location", "Exchange", "Currency", "FX Rate", "Market Currency", "Accrual Date",
             "Market Weight", "Notional Weight"] if typed and weight_col == "Market Weight" else
            ["Ticker", "Name", "Type", "Sector", "Asset Class", "Market Value", "Weight (%)", "Notional Value",
             "Quantity", "Price", "Location", "Exchange", "Currency", "FX Rate", "Market Currency",
             "Accrual Date"] if typed else
            ["Ticker", "Name", "Sector", "Asset Class", "Market Value", "Weight (%)", "Notional Value", "Quantity",
             "Price", "Location", "Exchange", "Currency", "FX Rate", "Market Currency", "Accrual Date"])

    def line(t, name, kind, sector, asset_class, weight):
        v = {"Ticker": t, "Name": name, "Type": kind, "Sector": sector, "Asset Class": asset_class,
             "Market Value": "1,000.00", "Notional Value": "1,000.00", "Quantity": "10.00", "Price": "100.00",
             "Location": "United States", "Exchange": "NASDAQ", "Currency": "USD", "FX Rate": "1.00",
             "Market Currency": "USD", "Accrual Date": "-", "Market Weight": weight, "Notional Weight": weight,
             "Weight (%)": weight}
        return ",".join(f'"{v[c]}"' for c in cols)
    lines = head + [",".join(cols)]
    for t, _cusip, name in holdings:
        lines.append(line(t.replace(".", "") if drop_dash else t, name, "EQUITY", "Information Technology",
                          "Equity", "1.00"))
    if typed:
        lines.append(line("ZSWP", "SWAPPED CORP", "SWAP", "Financials", "Equity", "-"))
        lines.append(line("SKYD WS", "SKYDANCE EQUITY WARRANTS", "WARRANT", "Communication", "Equity", "-"))
        lines.append(line("USD", "USD CASH", "CASH", "Cash and/or Derivatives", "Cash", "0.01"))
    else:
        lines.append(line("XTSLA", "BLK CSH FND TREASURY SL AGENCY", "", "Cash and/or Derivatives",
                          "Money Market", "0.30"))
        lines.append(line("WFFUT", "WELLS FARGO CASH COLLATERAL", "", "Cash and/or Derivatives",
                          "Cash Collateral and Margins", "0.02"))
        lines.append(line("IXTZ6", "TECH SELECT SECTOR DEC 26", "", "Cash and/or Derivatives", "Futures", "0.01"))
        lines.append(line("USD", "USD CASH", "", "Cash and/or Derivatives", "Cash", "0.01"))
    lines.append("")
    return ("\n".join(lines) + "\n").encode("utf-8")


def nasdaq_json(symbols) -> bytes:
    return json.dumps({"data": {"data": {"headers": {}, "rows": [{"symbol": s, "companyName": s + " Inc."}
                                                                 for s in symbols]}},
                       "message": None, "status": {"rCode": 200}}).encode()


def nasdaq_screener_json(rows) -> bytes:
    """Nasdaq's stock screener (``/api/screener/stocks?tableonly=true&exchange=NASDAQ&download=true``, the live
    answer of 22 Nov 2026): the rows at ``data.rows``, one per listed symbol with its ``name``, warrants, rights and
    units among them."""
    return json.dumps({"data": {"asOf": None, "headers": {"symbol": "Symbol", "name": "Name"},
                                "rows": [{"symbol": sym, "name": name, "marketCap": "1.00", "country": "United States",
                                          "sector": "Technology", "industry": "Software"} for sym, name in rows]},
                       "message": None, "status": {"rCode": 200}}).encode()


#: The screener's row shapes seen on 22 Nov 2026: a stock, an ADR, an LP's common units (a member), and a SPAC's
#: unit, warrant and right (not members).
SCREENER_ROWS = [("MSFT", "Microsoft Corporation Common Stock"),
                 ("AACG", "ATA Creativity Global American Depositary Shares"),
                 ("PAA", "Plains All American Pipeline L.P. Common Units representing Limited Partner Interests"),
                 ("AACIU", "Armada Acquisition Corp. III Units"), ("AACIW", "Armada Acquisition Corp. III Warrant"),
                 ("BCTXZ", "BriaCell Therapeutics Corp. Warrant expiring 2030"),
                 ("SPEGR", "Silver Pegasus Acquisition Corp Rights."),
                 ("BLUWU", "Blue Water Acquisition Corp. III Unit.")]


def proshares_csv(fund: str, holdings) -> bytes:
    """ProShares' daily holdings CSV (``accounts.profunds.com/etfdata/ByFund/<fund>-psdlyhld.csv``, NOBL of
    22 Nov 2026): three preamble lines, a header with a space after each comma, one line per holding with no CUSIP
    (a SEDOL) and no weight (a market value), and a cash line with no ticker."""
    lines = ["PORTFOLIO HOLDINGS INFORMATION,,,,", "AS OF 11/20/2026,,,,", ",,,,",
             "Fund Ticker, Fund Name, Security Ticker, Security Sedol, Security Description, Coupon, Maturity Date, "
             "Shares/Contracts, Exposure Value (Notional + G/L), Market Value"]
    for t, _cusip, name in holdings:
        lines.append(f'"{fund}","ProShares {fund} ETF","{t}","2000000","{name}",,,1000,,100000.0,')
    lines.append(f'"{fund}","ProShares {fund} ETF","","","Net Other Assets (Liabilities)",,,27671551.7,,27671551.7,')
    return ("\r\n".join(lines) + "\r\n").encode()


def invesco_json(holdings, adr=False) -> bytes:
    """Invesco's QQQ holdings answer (``dng-api.invesco.com/cache/v1/accounts/en_US/shareclasses/QQQ/holdings/fund``):
    common stock and ADR lines are holdings; the index future, the currency and the cash lines are not. ``adr`` adds
    PDD's ADR line (type ``ADR``, as ARM's and PDD's in the real file) and ASML's (``DRNY``)."""
    rows = [{"ticker": t, "issuerName": name, "cusip": cusip, "percentageOfTotalNetAssets": 1.0,
             "securityTypeCode": "COM", "securityTypeName": "Common Stock"} for t, cusip, name in holdings]
    if adr:
        rows.append({"ticker": "PDD", "issuerName": "PDD Holdings Inc", "cusip": "722304102",
                     "percentageOfTotalNetAssets": 1.0, "securityTypeCode": "ADR",
                     "securityTypeName": "American Depository Receipt"})
        rows.append({"ticker": "ASML", "issuerName": "ASML Holding NV", "cusip": "N07059210",
                     "percentageOfTotalNetAssets": 1.0, "securityTypeCode": "DRNY",
                     "securityTypeName": "American Depository Receipt - NY"})
    rows += [{"ticker": "NQZ6", "issuerName": "NASDAQ 100 E-MINI", "cusip": None, "percentageOfTotalNetAssets": 0.1,
              "securityTypeCode": "IFUT", "securityTypeName": "Index Future"},
             {"ticker": "USD", "issuerName": "US Dollar", "cusip": None, "percentageOfTotalNetAssets": 0.1,
              "securityTypeCode": "CURR", "securityTypeName": "Currency"},
             {"ticker": None, "issuerName": "Synthetic Cash", "cusip": None, "percentageOfTotalNetAssets": 0.0,
              "securityTypeCode": "SYN", "securityTypeName": "Synthetic Cash"}]
    return json.dumps({"cusip": "QQQ", "effectiveDate": "2026-10-27", "totalNumberOfHoldings": len(rows),
                       "holdings": rows}).encode()


def add_fund_routes(http_mock, sp500=SP500, sp400=SP400, ndx=("MSFT",), fail=()) -> None:
    """Answer every fund file of ``funds.FILES``: S&P 500 and 400 from the lists above, the SmallCap 600 files 404;
    IWM holds the MidCap list (``russell2000``) and the other single-file indexes 404;
    the Nasdaq list and QQQ both hold ``ndx``; DIA (the one ``dow`` file) holds the fixture's own S&P 500 list,
    whatever ``sp500`` a test passes, so a test that moves the S&P 500 lines does not move ``dow``. The SSGA routes
    end in ``.xlsx``, so ``spy`` does not also answer SPYG, SPYV or SPYD (nor ``mdy`` MDYG and MDYV): every other
    fund file 404s."""
    def maybe(name, body):
        return (500, b"down", {}) if name in fail else (200, body, {})
    http_mock.add("holdings-daily-us-en-spy.xlsx", lambda r: maybe("SPY", ssga_xlsx(sp500)))
    http_mock.add("holdings-daily-us-en-mdy.xlsx", lambda r: maybe("MDY", ssga_xlsx(sp400)))
    http_mock.add("holdings-daily-us-en-dia.xlsx", lambda r: maybe("DIA", ssga_xlsx(SP500)))
    http_mock.add(ISHARES_ROUTE["IVV"], lambda r: maybe("IVV", ishares_csv(sp500)))
    http_mock.add(ISHARES_ROUTE["IJH"], lambda r: maybe("IJH", ishares_csv(sp400, drop_dash=True)))
    # IWM (``russell2000``, one file, the untyped shape): the MidCap list and a name the SEC file does not hold
    http_mock.add(ISHARES_ROUTE["IWM"], lambda r: maybe("IWM", ishares_csv(
        SP400 + [("ZZZQ", None, "UNKNOWN CO")], typed=False)))
    http_mock.add("list-type/nasdaq100", lambda r: maybe("NDX", nasdaq_json(ndx)))
    http_mock.add("shareclasses/QQQ/holdings", lambda r: maybe("QQQ", invesco_json(
        [h for h in sp500 + sp400 + [("NVDA", "67066G104", "NVIDIA CORP")] if h[0] in ndx])))


# ── The ETFs' own holdings (``funds/etf_holdings``) ───────────────────────────────────────────────────────────

def uw_holdings_json(holdings, repeat=(), cusips=False) -> bytes:
    """UW's ``/etfs/<ticker>/holdings`` answer (``docs/openapi.yaml``, ``Holdings``): one row per holding, the
    weights as strings. The schema names no CUSIP, but the live answer of 1 Nov 2026 (SMH) carried a ``cusip`` key:
    ``cusips`` adds it, written as UW might (lower case, padded). A ticker in ``repeat`` is sent twice, the second
    row newer and lighter: the read keeps the newer one, as the client's own rule does
    (``core/providers/unusual_whales._holdings``)."""
    rows = []
    for i, (t, cusip, name) in enumerate(holdings):
        rows.append({"ticker": t, "name": name, "short_name": name.split()[0], "weight": f"{10 - i:.3f}",
                     "shares": 1_000 + i, "sector": "Technology", "type": "stock", "has_options": True,
                     "updated": "2026-10-29T20:00:00Z"})
        if cusips:
            rows[-1]["cusip"] = f" {cusip.lower()} "
        if t in repeat:
            rows.append({**rows[-1], "weight": "0.001", "updated": "2026-10-30T20:00:00Z"})
    rows.append({"ticker": None, "name": "CASH", "weight": "0.1", "updated": "2026-10-29T20:00:00Z"})
    return json.dumps({"data": rows}).encode()


def tickerinside_fund_json(holdings, fund: str, as_of="2026-11-19", layer="issuer", extra_keys=(),
                           abroad=()) -> bytes:
    """TickerInside's ``fund/<ticker>.json`` (the live SMH, VOO and EFA files of 22 Nov 2026): ``holdings`` is one
    object of ticker to weight in percent, with no CUSIP and no name, beside ``holdings_as_of`` and ``source_layer``.

    ``extra_keys`` adds keys as the real files write them -- a US share class with its dot (``BRK.B``), a line listed
    outside the US with its market (``7203.JP``), a preferred share (``JPM.PFD``) -- each with a small weight, and
    ``abroad`` is the file's own list of keys the US list gives to another company."""
    weights = {t: round(10 - i, 3) for i, (t, _cusip, _name) in enumerate(holdings)}
    for i, key in enumerate(extra_keys):
        weights[key] = round(0.5 - i / 100, 3)
    return json.dumps({"ticker": fund, "name": f"{fund} ETF", "holdings_as_of": as_of, "source_layer": layer,
                       "positions": len(weights), "abroad": list(abroad),
                       "cite_as": f"TickerInside, {fund}, https://tickerinside.com/etf/{fund.lower()}/, CC BY 4.0",
                       "holdings": weights}).encode()


def tickerinside_index(bodies: dict, kept=(), list_sha256: str | None = None) -> dict[str, bytes]:
    """TickerInside's index files by route, in the live shapes of 22 Nov 2026: ``manifest.json`` (its
    ``files.list_sha256`` is the sha256 of the *uncompressed* list), ``sha256sums.txt.gz`` (``<sha256>  <path from the
    site's root>`` per file) and ``status.json`` (``run.fetch_holdings.kept_previous``, the funds the site serves from
    an older issuer file). ``bodies`` is fund -> the fund file served; ``kept`` the funds named as kept."""
    text = "".join(f"{hashlib.sha256(b).hexdigest()}  api/v1/fund/{t.lower()}.json\n"
                   for t, b in sorted(bodies.items())).encode()
    manifest = {"manifest_version": 1, "build_date": "2026-11-21",
                "files": {"count": len(bodies), "list": "https://tickerinside.com/api/v1/sha256sums.txt.gz",
                          "list_sha256": list_sha256 or hashlib.sha256(text).hexdigest()}}
    status = {"schema": 1, "run": {"fetch_holdings": {"funds_attempted": 425, "kept_previous": [
        {"ticker": t, "issuer": "Global X", "since": "2026-11-13", "holdings_as_of": "2026-11-11"} for t in kept]}}}
    return {"/manifest.json": json.dumps(manifest).encode(), "/sha256sums.txt.gz": gzip.compress(text),
            "/status.json": json.dumps(status).encode(), "/identifiers.json": tickerinside_identifiers(),
            "/funds.json": tickerinside_funds()}


#: ``identifiers.json``'s ``fields`` in the live order of 20 Nov 2026 (one list per security under ``securities``).
TI_ID_FIELDS = ["ticker", "name", "asset_type", "exchange", "composite_figi", "share_class_figi", "cik", "series_id",
                "class_id"]
#: The ETFs of ``test_spine_etf``'s fixture as TickerInside lists them (values chosen for the tests): XLK with the
#: CIK N-CEN gives it, SPY with its trust's, GLD a commodity trust, SOXX
#: under another CIK (a conflict), QYLD with no CIK (nothing to check it by) and BRK.B with its dot.
TI_IDENTIFIERS = [
    {"ticker": "XLK", "asset_type": "etf", "composite_figi": "BBG000BJ7007", "share_class_figi": "BBG001S5TZJ6",
     "cik": "0001064641", "series_id": "S000099999", "class_id": "C000099999"},
    {"ticker": "SPY", "asset_type": "etf", "composite_figi": "BBG000BDTBL9", "share_class_figi": "BBG001S72SM3",
     "cik": "0000884394", "series_id": None, "class_id": None},
    {"ticker": "GLD", "asset_type": "etf", "composite_figi": "BBG000CRF6Q8", "share_class_figi": "BBG001T7GM63",
     "cik": "0001222333", "series_id": None, "class_id": None},
    {"ticker": "SOXX", "asset_type": "etf", "composite_figi": "BBG000PZ3BK6", "share_class_figi": "BBG001T52N74",
     "cik": "0009999999", "series_id": "S000011111", "class_id": None},
    {"ticker": "QYLD", "asset_type": "etf", "composite_figi": "BBG005QFDDX1", "share_class_figi": "BBG005QFDDY0",
     "cik": None, "series_id": None, "class_id": None},
    {"ticker": "NEWE", "asset_type": "etf", "composite_figi": "BBG01NEWE001", "share_class_figi": None,
     "cik": "0001777777", "series_id": "S000077777", "class_id": None},
    {"ticker": "BRK.B", "asset_type": "stock", "composite_figi": "BBG000DWG505", "share_class_figi": "BBG001S5WXJ2",
     "cik": "0001067983", "series_id": None, "class_id": None},
]
#: ``funds.json``: the funds by their layer's list, each ``t`` (ticker), ``c`` / ``cat_id`` (category) and ``er``
#: (expense ratio, percent). NEWE's category is one the map does not know.
TI_FUNDS = [
    {"list": "funds", "t": "XLK", "c": "Technology", "cat_id": "technology", "er": 0.08},
    {"list": "funds", "t": "SPY", "c": "Large Blend", "cat_id": "us-large-blend", "er": 0.0945},
    # GLD under the miners' category (an equity one): the commodity rule still decides its asset class.
    {"list": "trust_funds", "t": "GLD", "c": "Gold and Silver Miners", "cat_id": "gold-silver-miners", "er": 0.4},
    {"list": "funds", "t": "SOXX", "c": "Technology", "cat_id": "technology", "er": 0.34},
    {"list": "sec_funds", "t": "QYLD", "c": "Option Income", "cat_id": "option-income", "er": 0.6,
     "report_date": "2026-07-31"},
    {"list": "sec_funds", "t": "NEWE", "c": "Something New", "cat_id": "something-new", "er": None},
]


def tickerinside_identifiers(rows=None) -> bytes:
    """``identifiers.json`` in its live shape of 20 Nov 2026: ``fields`` and one list per security."""
    rows = TI_IDENTIFIERS if rows is None else rows
    return json.dumps({"read_on": "2026-11-20", "count": len(rows), "fields": TI_ID_FIELDS,
                       "securities": [[r.get(f) for f in TI_ID_FIELDS] for r in rows],
                       "license": "CC BY 4.0"}).encode()


def tickerinside_funds(rows=None) -> bytes:
    """``funds.json`` in its live shape of 20 Nov 2026: one list per layer (``funds``, ``sec_funds``,
    ``trust_funds``, ...), each fund an object keyed ``t``, ``n``, ``c``, ``cat_id``, ``er``, ..."""
    rows = TI_FUNDS if rows is None else rows
    by: dict[str, list] = {}
    for r in rows:
        by.setdefault(r["list"], []).append({k: v for k, v in r.items() if k != "list"})
    return json.dumps({"as_of": "2026-11-20", "count": len(rows), **by, "license": "CC BY 4.0"}).encode()


def add_tickerinside_index(http_mock, bodies: dict, kept=(), list_sha256: str | None = None,
                           first: bool = False) -> None:
    """Answer TickerInside's index files for ``bodies``; ``first`` puts them ahead of the routes already added."""
    for route, body in tickerinside_index(bodies, kept, list_sha256).items():
        if first:
            http_mock.routes.insert(0, (route, body, 200, {}))
        else:
            http_mock.add(route, body)


def ark_csv(holdings, fund: str = "ARKQ") -> bytes:
    """ARK's daily holdings CSV, in the shape of the real file of 30 Oct 2026 (``fixtures/ark_arkq_holdings.csv``
    is a trimmed copy): the header, one line per holding, the money-market line with no ticker, the disclaimer."""
    lines = ["date,fund,company,ticker,cusip,shares,market value ($),weight (%)"]
    for i, (t, cusip, name) in enumerate(holdings):
        lines.append(f'10/30/2026,{fund},{name},{t},{cusip},"1,000","$1,000.00",{10 - i:.2f}%')
    lines.append(f'10/30/2026,{fund},GOLDMAN FS TRSY OBLIG INST 468,,X9USDGSFT,"1","$1.00",0.13%')
    lines.append('"Investors should carefully consider the investment objectives and risks of an ARK ETF."')
    return ("\n".join(lines) + "\n").encode()


def add_etf_routes(http_mock, holdings=None, fail=(), repeat=()) -> None:
    """Answer every file of ``spine/etf_holdings.FILES`` and of its ``FALLBACKS``: the SPDR workbooks, the iShares
    CSVs (each in the shape its own fund serves — IAK typed, the five sector funds not), TickerInside's fund files
    (and its index files, which list them) and ARK's CSV, each holding ``holdings`` (``SP500`` by default). An ETF
    named in ``fail`` answers 500 instead.
    ``repeat`` is UW's shape and reaches only the sweep's and a named request's routes."""
    from revenuechaser.rcdata.build.spine import etf_holdings as etf
    rows = SP500 if holdings is None else holdings

    def answer(body, etf_name):
        def go(_request):
            return (500, b"down", {}) if etf_name in fail else (200, body, {})
        return go
    ti_bodies: dict[str, bytes] = {}
    for f in etf.FILES + tuple(etf.FALLBACKS.values()):
        if f.provider == "ssga":
            route, body = f"holdings-daily-us-en-{f.etf.lower()}.", ssga_xlsx(rows)
        elif f.provider == "ishares":
            pid, _slug, typed = etf.ISHARES_PRODUCTS[f.etf]
            route, body = f"/products/{pid}/", ishares_csv(rows, typed=typed,
                                                           weight_col=etf.ISHARES_WEIGHT.get(f.etf, "Market Weight"))
        elif f.provider == "ark":
            route, body = f"_{f.etf}_HOLDINGS.csv", ark_csv(rows, f.etf)
        elif f.provider == "tickerinside":
            route, body = f"/fund/{f.etf.lower()}.json", tickerinside_fund_json(rows, f.etf)
        else:
            route, body = f"/etfs/{f.etf}/holdings", uw_holdings_json(rows, repeat=repeat)
        http_mock.add(route, answer(body, f.etf))
        if f.provider == "tickerinside":
            ti_bodies[f.etf] = body
    add_tickerinside_index(http_mock, ti_bodies)


# ── The SEC's Form N-CEN data sets (``sec/ncen``) ────────────────────────────────────────────────────────────

#: ``FUND_REPORTED_INFO.tsv``'s columns the dataset reads, in the real file's order (the file has ~90 more).
NCEN_FUND_COLS = ("FUND_ID", "ACCESSION_NUMBER", "FUND_NAME", "SERIES_ID", "IS_ETF", "IS_INDEX",
                  "IS_MULTI_INVERSE_INDEX", "IS_FUND_OF_FUND", "IS_MONEY_MARKET", "MONTHLY_AVG_NET_ASSETS",
                  "DAILY_AVG_NET_ASSETS")


def ncen_fund(accession, cik, series, name, etf=True, index="", inverse="", fof="", mm="", monthly="", daily="",
              ticker=None, exchange="ARCX") -> dict:
    """One series of one filing; the real file's flags are ``Y`` or blank, and its AUM mostly monthly only."""
    return {"FUND_ID": f"{accession}_{cik:010d}_{series}", "ACCESSION_NUMBER": accession, "FUND_NAME": name,
            "SERIES_ID": series, "IS_ETF": "Y" if etf else "", "IS_INDEX": index,
            "IS_MULTI_INVERSE_INDEX": inverse, "IS_FUND_OF_FUND": fof, "IS_MONEY_MARKET": mm,
            "MONTHLY_AVG_NET_ASSETS": monthly, "DAILY_AVG_NET_ASSETS": daily, "_cik": cik, "_ticker": ticker,
            "_exchange": exchange}


def ncen_zip(funds, filings, classes=None) -> bytes:
    """A quarter's zip in the real one's shape (1 Nov 2026): tab-separated, a header row, ``DD-MON-YYYY`` dates.

    ``filings``: ``[(accession, cik, filing_date, report_end)]``, a UIT's filing among them with no series of its own
    (the real SPY and DIA file N-CEN as S-6 registrants and have no ``FUND_REPORTED_INFO`` row). ``classes``:
    ``[(fund, class_id, class_name, ticker)]`` for ``SHARES_OUTSTANDING.tsv`` (#1891), ``fund`` one of ``funds``;
    None leaves the member out, as the zips before it were written."""
    import zipfile

    def tsv(cols, rows):
        return "\n".join(["\t".join(cols)] + ["\t".join(str(r.get(c, "")) for c in cols) for r in rows]) + "\n"
    sub = [{"ACCESSION_NUMBER": a, "SUBMISSION_TYPE": "N-CEN", "CIK": f"{c:010d}", "FILING_DATE": f,
            "REPORT_ENDING_PERIOD": e} for a, c, f, e in filings]
    exch = [{"FUND_ID": f["FUND_ID"], "FUND_EXCHANGE": f["_exchange"], "FUND_TICKER_SYMBOL": f["_ticker"]}
            for f in funds if f["_ticker"]]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("SUBMISSION.tsv", tsv(("ACCESSION_NUMBER", "SUBMISSION_TYPE", "CIK", "FILING_DATE",
                                          "REPORT_ENDING_PERIOD"), sub))
        z.writestr("FUND_REPORTED_INFO.tsv", tsv(NCEN_FUND_COLS, funds))
        z.writestr("SECURITY_EXCHANGE.tsv", tsv(("FUND_ID", "FUND_EXCHANGE", "FUND_TICKER_SYMBOL"), exch))
        if classes is not None:
            z.writestr("SHARES_OUTSTANDING.tsv", tsv(
                ("FUND_ID", "CLASS_NAME", "CLASS_ID", "TICKER"),
                [{"FUND_ID": f["FUND_ID"], "CLASS_NAME": n, "CLASS_ID": c, "TICKER": t} for f, c, n, t in classes]))
        z.writestr("ncen_readme.htm", "<html></html>")
    return buf.getvalue()


#: Two quarters of N-CEN. XLK files in both: the 2026q3 filing is newer and wins. SPY's trust files with no series.
NCEN_Q2 = ncen_zip(
    [ncen_fund("0001-26-000001", 1064641, "S000006408", "Technology Select Sector SPDR Fund", index="Y",
               monthly="70000000000.5", ticker="XLK"),
     ncen_fund("0001-26-000002", 1100663, "S000004348", "iShares Semiconductor ETF", index="Y",
               daily="15000000000", monthly="14000000000", ticker="SOXX", exchange="XNAS"),
     ncen_fund("0001-26-000003", 2110, "S000009184", "Columbia Acorn Fund", etf=False, monthly="900000000")],
    [("0001-26-000001", 1064641, "28-APR-2026", "31-JAN-2026"),
     ("0001-26-000002", 1100663, "29-MAY-2026", "31-MAR-2026"),
     ("0001-26-000003", 2110, "30-JUN-2026", "31-MAR-2026"),
     ("0001-26-000004", 884394, "15-MAY-2026", "31-JAN-2026")])
NCEN_Q3 = ncen_zip(
    [ncen_fund("0001-26-000010", 1064641, "S000006408", "Technology Select Sector SPDR Fund", index="Y",
               monthly="80000000000", ticker="XLK"),
     ncen_fund("0001-26-000011", 1424958, "S000024908", "Direxion Daily Semiconductor Bull 3X Shares",
               inverse="Y", monthly="11000000000", ticker="SOXL"),
     ncen_fund("0001-26-000012", 1415726, "S000099001", "Example Covered Call Option Income ETF",
               fof="Y", monthly="50000000", ticker="CCOI", exchange="BATS")],
    [("0001-26-000010", 1064641, "29-JUL-2026", "30-APR-2026"),
     ("0001-26-000011", 1424958, "25-AUG-2026", "31-MAY-2026"),
     ("0001-26-000012", 1415726, "10-SEP-2026", "30-JUN-2026")])
#: Two more quarters (LEVX: leveraged by its name only, N-CEN's flag blank; TAPR: an ETF AV names after a bank),
#: so a fixture can hold the four quarters the commodity rule needs.
NCEN_Q1 = ncen_zip(
    [ncen_fund("0001-26-000020", 3000001, "S000099100", "Tradr 2X Long Example Daily ETF", monthly="20000000",
               ticker="LEVX"),
     ncen_fund("0001-26-000020", 3000001, "S000099101", "Example Tactical Rotation ETF", monthly="30000000",
               ticker="TAPR")],
    [("0001-26-000020", 3000001, "02-FEB-2026", "30-NOV-2025")])
NCEN_Q4 = ncen_zip([], [("0001-25-000030", 3000002, "03-NOV-2025", "31-AUG-2025")])


def add_ncen_routes(http_mock, quarters=("2026q3", "2026q2", "2026q1", "2025q4")) -> None:
    """Answer the named quarters' zips; any other quarter is the mock's 404, "not published"."""
    zips = {"2026q3": NCEN_Q3, "2026q2": NCEN_Q2, "2026q1": NCEN_Q1, "2025q4": NCEN_Q4}
    for q in quarters:
        http_mock.add(f"{q}_ncen.zip", zips[q])


def write_etf_holdings(by_etf: dict, as_of: str = "2026-11-07", provider: str = "test",
                       source_layer: str | None = None) -> None:
    """Add one day of ``etf_holdings`` lines (``{etf: [ticker, ...]}``) to the live ``spine.duckdb``, creating the
    file and the table when absent: what ``funds/etf_holdings`` serves, for the readers' tests. A line is a ticker
    (named ``<TICKER> NAME``, weights falling from the list's length to 1) or a ``{ticker, name, weight}`` dict;
    every line of the call carries ``provider`` and ``source_layer``."""
    import duckdb

    from revenuechaser.rcdata import serving
    from revenuechaser.rcdata.build.spine import etf_holdings as etf
    path = serving.live_path("spine")
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    try:
        con.execute(f"CREATE TABLE IF NOT EXISTS {serving.VERSION_TABLE} (kind TEXT, version INTEGER, "
                    "built_at DOUBLE, build_id TEXT)")
        cols = ", ".join(f'"{c}" {t}' for c, t in etf.SERVED)
        con.execute(f"CREATE TABLE IF NOT EXISTS {etf.TABLE} ({cols})")
        for fund, tickers in by_etf.items():
            for i, t in enumerate(tickers):
                line = t if isinstance(t, dict) else {"ticker": t, "name": f"{t or 'NONE'} NAME",
                                                      "weight": float(len(tickers) - i)}
                con.execute(f"INSERT INTO {etf.TABLE} (as_of, etf, provider, ticker, name, weight, source_layer) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?)",
                            [as_of, fund, provider, line["ticker"], line.get("name"), line.get("weight"), source_layer])
    finally:
        con.close()


def write_security(rows: list[dict], replace: bool = False) -> None:
    """Add (or, by ticker, update) ``security`` rows in the live ``spine.duckdb``, creating the file and the table
    when absent; ``replace`` drops every other row first. Each row names any of the served columns (``ticker``,
    ``name``, ``sector``, ``industry``, ``sic``, ...); the rest stay NULL. ``tier`` defaults to ``A``, because the
    readers filter by tier and a NULL would drop the row from every one of them. For the readers' tests."""
    import duckdb

    from revenuechaser.rcdata import serving
    from revenuechaser.rcdata.build.spine import security as sec
    path = serving.live_path("spine")
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    try:
        con.execute(f"CREATE TABLE IF NOT EXISTS {serving.VERSION_TABLE} (kind TEXT, version INTEGER, "
                    "built_at DOUBLE, build_id TEXT)")
        # Every table the spine readers expect (not ``my_universe``: an empty list there would keep no name).
        for table in ("security", "security_history", "gics_history", "index_membership"):
            cols = ", ".join(f'"{c}" {t}' for c, t in sec.SCHEMAS[table])
            con.execute(f"CREATE TABLE IF NOT EXISTS {table} ({cols})")
        if replace:
            con.execute("DELETE FROM security")
        for r in rows:
            con.execute("DELETE FROM security WHERE ticker = ?", [r["ticker"]])
            r = {**r, "tier": r.get("tier") or "A"}   # a NULL tier matches no tier filter, so the readers lose the row
            names = list(r)
            con.execute(f"INSERT INTO security ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
                        [r[n] for n in names])
    finally:
        con.close()
