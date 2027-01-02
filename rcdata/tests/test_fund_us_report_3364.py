"""#3364: a 10-Q or 10-K neither the SEC's facts nor a co-filer's hold is read from the file the SEC extracts from it.

Citigroup's three 10-Qs of 2026 were in no facts answer on 30 December 2026. ``P`` is such a company here, with the
invented figures of ``test_fund_co_filer_2743``. A report that is not read stands beside the same one that is.
"""
from __future__ import annotations

import pytest

from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import common, companyfacts, filings, own_xbrl

from . import fund_fixture as fx
from .test_fund_co_filer_2743 import (JULY, LINES, OCTOBER, OWN, P, Q1, Q2, Q3, QUARTERS, S, SHEET, _body, _index,
                                      _revenue, _stored, _value, sec)

__all__ = ["sec"]                       # the fixture is used by name
ALONE = _index(("20260724", [(P, "NEXTERA ENERGY INC", Q2)]),
               ("20261021", [(P, "NEXTERA ENERGY INC", Q3), (S, "FLORIDA POWER & LIGHT CO", Q3)]))


def _file(ends=JULY[2], cik: str = P, period: str = "Q2", scale: float = 1, tail: str = "") -> bytes:
    """The extracted file of a joint report: ``cik`` on its cover, the subsidiary under a dimension."""
    head, body = [], []
    member = ('<segment><xbrldi:explicitMember dimension="dei:LegalEntityAxis">x:Sub</xbrldi:explicitMember></segment>')
    for end in ends:
        for kind, dates in (("f", f"<startDate>{QUARTERS[end]}</startDate><endDate>{end}</endDate>"),
                            ("i", f"<instant>{end}</instant>")):
            for part, segment in (("", ""), ("s", member)):
                head.append(f'<context id="{kind}{part}{end}"><entity><identifier scheme="http://www.sec.gov/CIK">{P}'
                            f"</identifier>{segment}</entity><period>{dates}</period></context>")
        for concept in LINES + SHEET:
            kind = "f" if concept in LINES else "i"
            for part, value in (("", _value(concept, end) * scale), ("s", 7)):
                body.append(f'<us-gaap:{concept} contextRef="{kind}{part}{end}" unitRef="usd" decimals="0">{value}'
                            f"</us-gaap:{concept}>")
    newest = max(ends)
    for part, filer in (("", cik), ("s", S)):
        body.append(f'<dei:EntityCentralIndexKey contextRef="f{part}{newest}">{int(filer):010d}'
                    "</dei:EntityCentralIndexKey>")
    body.append(f'<dei:DocumentFiscalPeriodFocus contextRef="f{newest}">{period}</dei:DocumentFiscalPeriodFocus>')
    return ('<?xml version="1.0"?><xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:x="urn:x" '
            'xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:dei="http://xbrl.sec.gov/dei/2026" '
            'xmlns:us-gaap="http://fasb.org/us-gaap/2026">' + "".join(head)
            + '<unit id="usd"><measure>iso4217:USD</measure></unit>' + "".join(body) + tail + "</xbrl>").encode()


def _tagged(*accessions: str) -> None:
    """The stored filing list, with the reports the SEC marks as carrying XBRL."""
    raw = filings._subs_raws(P)[-1]
    body = base.read_raw_json(raw)
    recent = body["filings"]["recent"]
    recent["isXBRL"] = [int(a in accessions) for a in recent["accessionNumber"]]
    base.write_raw_json(raw, body)


def _served(sec, accession: str, content: bytes) -> None:
    folder = f"{accession.replace('-', '')}/"
    sec.add(f"{folder}index.json", {"directory": {"item": [{"name": "nee.htm"}, {"name": "nee_htm.xml"}]}})
    sec.add(f"{folder}nee_htm.xml", content)


def _skipped() -> dict:
    return own_xbrl.read_sidecar(common.parquet_dir(companyfacts.NAME) / f"cik={P}")["skipped"]


def test_a_10q_in_nobodys_facts_is_read_from_its_own_file(sec):
    _stored(sec, {S: _body(S, "FLORIDA POWER & LIGHT CO", [OCTOBER])}, ALONE)
    _tagged(Q1, Q2, Q3)
    _served(sec, Q2, _file())
    fx.run(companyfacts.NAME, "2026-11-10")                              # looked for under the co-filers first
    assert _revenue("2026-06-30") == [] and _revenue("2026-09-30") == [(_value("Revenues", "2026-09-30"), Q3)]
    note = fx.run(companyfacts.NAME, "2026-11-11")["note"]
    assert f"reports the SEC lacks, read from the report itself: merged 1 ({P})" in note, note
    assert _revenue("2026-06-30") == [(_value("Revenues", "2026-06-30"), Q2)]
    assert _revenue("2026-03-31") == [(_value("Revenues", "2026-03-31"), Q1)]
    # A balance has no start: only the report's own fiscal period makes it a quarter's.
    assert fx.q("SELECT value, accn, form FROM fundamental_fact WHERE cik = ? AND field = 'total_assets' AND "
                "period_type = 'quarterly' AND period_end = DATE '2026-06-30'", P) == [
                    (_value("Assets", "2026-06-30"), Q2, "10-Q")]
    fx.run(companyfacts.NAME, "2026-11-12")
    # Once, and never for the report the co-filer's answer held.
    assert len(sec.calls("nee_htm.xml")) == 1 and not sec.calls(f"{Q3.replace('-', '')}/")


def test_a_filing_without_xbrl_is_not_asked_for(sec):
    _stored(sec, {}, ALONE)
    _tagged(Q1)
    _served(sec, Q2, _file())
    for day in ("2026-11-10", "2026-11-11"):
        fx.run(companyfacts.NAME, day)
    assert not sec.calls(f"{Q2.replace('-', '')}/")
    _tagged(Q1, Q2)
    fx.run(companyfacts.NAME, "2026-11-12")
    assert _revenue("2026-06-30") == [(_value("Revenues", "2026-06-30"), Q2)]


def test_a_whole_file_that_is_not_valid_xml_is_asked_for_once(sec):
    # BT Brands' 10-K of March 2026 (0001477932-26-001755): a stray character in a text, and the end tag in its place.
    _stored(sec, {}, ALONE)
    _tagged(Q1, Q2)
    _served(sec, Q2, _file(tail="<x:Note>a < b</x:Note>"))
    for day in ("2026-11-10", "2026-11-11", "2026-11-12"):
        fx.run(companyfacts.NAME, day)
    assert len(sec.calls("nee_htm.xml")) == 1 and _revenue("2026-06-30") == []
    assert _skipped()[Q2].startswith("unreadable: ParseError"), _skipped()
    assert _revenue("2026-03-31") == [(_value("Revenues", "2026-03-31"), Q1)]


@pytest.mark.parametrize("wrong, why", [
    ({"cik": S}, "another company's report"),
    ({"period": ""}, "no fiscal period"),
    ({"scale": 0.4}, "0 of 24 earlier figures equal"),                   # Vivmark after its merger: 3 of 134
])
def test_a_report_that_is_not_the_companys_own_is_not_read(market_roots, wrong, why):
    fx.parquet_root()
    base.write_raw_json(filings._subs_dir(P) / "2026-11-05.json.gz",
                        fx.submissions(P, [(Q2, "10-Q", "2026-07-24", "2026-06-30", "nee.htm", "")]))
    path = filings._exhibit_path(P, Q2, "nee_htm.xml")
    for content, merged, skipped in ((_file(), [Q2], {}), (_file(**wrong), [], {Q2: why})):
        base.write_raw(path, content)
        done = own_xbrl.merge(_body(P, "NEXTERA ENERGY INC", OWN), P, {Q1})
        assert (done["merged"], done["skipped"]) == (merged, skipped)


def test_a_company_without_enough_earlier_figures_is_read(market_roots):
    # JBS files under us-gaap since 2026: nothing earlier can be compared.
    fx.parquet_root()
    base.write_raw_json(filings._subs_dir(P) / "2026-11-05.json.gz",
                        fx.submissions(P, [(Q2, "10-Q", "2026-07-24", "2026-06-30", "nee.htm", "")]))
    base.write_raw(filings._exhibit_path(P, Q2, "nee_htm.xml"), _file())
    body = {"cik": int(P), "entityName": "NEXTERA ENERGY INC", "facts": {}}
    assert own_xbrl.merge(body, P, set())["merged"] == [Q2]
    kept = body["facts"]["us-gaap"]["Assets"]["units"]["USD"]
    assert {(f["end"], f["val"], f["fp"], f["form"], f["filed"]) for f in kept} == {
        (end, _value("Assets", end), "Q2", "10-Q", "2026-07-24") for end in JULY[2]}
