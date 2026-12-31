"""#3435: a foreign company's quarter comes on a 6-K, so a 6-K with tagged figures is asked for like a yearly report.

The company is Toyota's fixture CIK with invented figures. Golar LNG's quarter to September 2026 (filed 19 November)
stood in the SEC's answer for six weeks, and no rule asked for it. Where the answer never gets a 6-K's figures (Shell's
half year), they come from the file the SEC extracts from the filing (#3438).
"""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import companyfacts, filings, own_xbrl

from . import fund_fixture as fx
from .test_fund_own_xbrl import _context, _fact, _flat, _instance

CIK = "1094517"
OLD, PRESS, QUARTER = (f"0001193125-26-{n}" for n in ("300001", "300002", "300003"))


def _list(day: str, *rows: tuple[str, str, int], cik: str = CIK, ends: tuple[str, ...] = ()) -> None:
    """The company's filing list as ``sec/filings`` keeps it: (accession, filing day, isXBRL) of its 6-Ks, and their
    period ends, 30 June 2026 for each by default."""
    ends = ends or ("2026-06-30",) * len(rows)
    raw = filings._subs_dir(cik) / f"{day}.json.gz"
    body = fx.submissions(cik, [(accn, "6-K", filed, end, "x.htm", "") for (accn, filed, _), end in zip(rows, ends)])
    body["filings"]["recent"]["isXBRL"] = [tagged for _, _, tagged in rows]
    base.write_raw_json(companyfacts.common.meta_path(raw), {"as_of": day, "fetched_at": 1.0, "run_id": "r"})
    base.write_raw_json(raw, body)
    filings.Filings().to_parquet(None, raw)


@pytest.mark.parametrize("loaded, asked", [(True, [1, 1, 0, 0]), (False, [1, 1, 1, 0])])
def test_a_6k_with_figures_is_asked_for_until_it_is_held_or_a_week_old(market_roots, monkeypatch, http_mock, loaded,
                                                                               asked):
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    monkeypatch.setattr(companyfacts.fx_rates, "held_rates", _flat)
    fx.spine()
    answer = fx.tm_facts()
    fx.sec_routes(http_mock, {"789019": fx.msft_facts(), "46619": fx.hei_facts(), CIK: lambda _r: (200, answer, {})})
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-05")
    calls = lambda: len(http_mock.calls(f"CIK{int(CIK):010d}"))  # noqa: E731

    # A press release, and a quarter the last answer lacked two weeks after it was filed: no request.
    _list("2026-10-20", (OLD, "2026-09-20", 1), (PRESS, "2026-10-20", 0))
    before = calls()
    fx.run(companyfacts.NAME, "2026-10-21")
    assert calls() == before

    _list("2026-10-21", (OLD, "2026-09-20", 1), (PRESS, "2026-10-20", 0), (QUARTER, "2026-10-20", 1))
    seen = []
    for day in ("2026-10-22", "2026-10-23", "2026-10-28", "2026-10-29"):
        if loaded and day == "2026-10-23":                      # the SEC has loaded it by now
            answer["facts"]["ifrs-full"]["Revenue"]["units"]["JPY"].append(
                fx._fact(12e12, "2026-06-30", QUARTER, "2026-10-20", "6-K", "Q1", 2026, "2026-04-01"))
        before = calls()
        check = fx.run(companyfacts.NAME, day)
        seen.append(calls() - before)
        assert ("(1 on a 6-K)" in check["note"]) == bool(seen[-1]), check["note"]
    assert seen == asked
    assert fx.q("SELECT count(*) > 0 FROM fundamental_fact WHERE cik = ? AND accn = ?", CIK, QUARTER) == [(loaded,)]


def test_a_damaged_list_or_a_facts_answer_that_is_gone_stops_no_other_company(market_roots):
    fx.parquet_root()
    # MSFT's list is cut off, HEI's facts answered 404 two weeks ago: Toyota's quarter is still looked for.
    for cik in (CIK, "789019", "46619"):
        base.write_raw_json(companyfacts.cik_dir(cik) / "2026-10-05.json.gz", {"facts": {}})
        base.write_raw_json(companyfacts.common.meta_path(companyfacts.cik_dir(cik) / "2026-10-05.json.gz"), {})
        _list("2026-10-21", (QUARTER, "2026-10-20", 1), cik=cik)
    filings._subs_raws("789019")[-1].write_bytes(b"cut")
    base.write_raw_json(companyfacts.cik_dir("46619") / "2026-10-08.absent.json", {})
    ctx = SimpleNamespace(notes=[])
    found = companyfacts._quarter_reports(
        ctx, companyfacts._six_ks(ctx, [CIK, "789019", "46619"], date(2026, 10, 22)), date(2026, 10, 22))
    assert found == {CIK: {QUARTER}}
    assert ctx.notes == ["1 companies not looked at for a 6-K, unreadable files: 789019"]


@pytest.mark.parametrize("focus", ["Q2", "FY", ""])
def test_a_half_year_the_sec_never_loads_is_read_from_its_own_file_3438(market_roots, monkeypatch, http_mock, focus):
    # AstraZeneca reports the half year and the second quarter, not the first one.
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    monkeypatch.setattr(companyfacts.fx_rates, "held_rates", _flat)
    fx.spine()
    answer = fx.tm_facts()
    answer["facts"]["ifrs-full"]["Revenue"]["units"]["JPY"][0]["val"] = 48_036_704_000_000
    fx.sec_routes(http_mock, {"789019": fx.msft_facts(), "46619": fx.hei_facts(), CIK: answer})
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-05")
    # The other one is a press release whose cover page is tagged: its period ends on its filing day.
    _list("2026-10-20", (OLD, "2025-11-14", 1), (PRESS, "2026-10-01", 1), ends=("2025-09-30", "2026-10-01"))
    folder = f"{OLD.replace('-', '')}/"
    http_mock.add(f"{folder}index.json", {"directory": {"item": [{"name": "x.htm"}, {"name": "x_htm.xml"}]}})
    http_mock.add(f"{folder}x_htm.xml", _instance(
        _context("half", "2025-04-01", "2025-09-30"), _context("quarter", "2025-07-01", "2025-09-30"),
        f'<dei:DocumentFiscalPeriodFocus xmlns:dei="urn:dei" contextRef="half">{focus}</dei:DocumentFiscalPeriodFocus>',
        _fact("Revenue", "26000000000000", "half"), _fact("Revenue", "14000000000000", "quarter"),
        _fact("Revenue", "48037000000000", "b").replace('"-6"', '"-9"')).encode())
    for day in ("2026-10-21", "2026-10-22"):
        fx.run(companyfacts.NAME, day)
    assert len(http_mock.calls("_htm.xml")) == len(http_mock.calls(f"{folder}index.json")) == 1
    assert http_mock.calls(PRESS.replace("-", "")) == []
    stored = companyfacts.common.meta_path(own_xbrl._instances(CIK)[OLD])
    assert base.read_raw_json(stored)["filed"] == "2025-11-14"
    rows = fx.q("SELECT period_type, CAST(period_end AS VARCHAR), value, form FROM fundamental_fact "
                "WHERE cik = ? AND field = 'revenue' ORDER BY period_end, period_type", CIK)
    assert rows == [("annual", "2025-03-31", pytest.approx(480_367_040_000), "20-F"),
                    ("quarterly", "2025-09-30", pytest.approx(140_000_000_000), "6-K"),
                    ("ytd", "2025-09-30", pytest.approx(260_000_000_000), "6-K")]


@pytest.mark.parametrize("focus, fp", [("Q2", "Q2"), ("FY", "Q2"), ("", None)])
def test_what_a_half_years_file_adds_to_the_secs_answer_3438(market_roots, focus, fp):
    # argenx rounds last year's figures, to 0 for a small one: the exact ones stay. Twelve months to the half year's end
    # are a trailing column, no year. The company's list has moved on: the filing day kept beside the file counts.
    fx.parquet_root()
    body = fx.tm_facts()
    ifrs = body["facts"]["ifrs-full"]
    ifrs["Revenue"]["units"]["JPY"][0]["val"] = 48_036_704_000_000
    ifrs["FinanceCosts"] = {"units": {"JPY": [{**ifrs["Revenue"]["units"]["JPY"][0], "val": 480_000}]}}
    _list("2026-12-20", (PRESS, "2026-12-01", 1))
    path = filings._exhibit_path(CIK, OLD, "x_htm.xml")
    base.write_raw_json(companyfacts.common.meta_path(path), {"form": "6-K", "filed": "2025-11-14"})
    base.write_raw(path, _instance(
        _context("half", "2025-04-01", "2025-09-30"), _context("trailing", "2024-10-01", "2025-09-30"),
        f'<dei:DocumentFiscalPeriodFocus xmlns:dei="urn:dei" contextRef="half">{focus}</dei:DocumentFiscalPeriodFocus>',
        _fact("Revenue", "26000000000000", "half"), _fact("Revenue", "50000000000000", "trailing"),
        _fact("Revenue", "48037000000000", "b").replace('"-6"', '"-9"'), _fact("FinanceCosts", "0", "b")).encode())
    assert own_xbrl.merge(body, CIK, set())["merged"] == [OLD]
    added = [(concept, f) for concept, said in ifrs.items() for f in said["units"]["JPY"] if f["accn"] == OLD]
    assert added == [("Revenue", {"start": "2025-04-01", "end": "2025-09-30", "val": 26e12, "accn": OLD, "fp": fp,
                                  "form": "6-K", "filed": "2025-11-14"})]
