"""#3435: a foreign company's quarter comes on a 6-K, so a 6-K with tagged figures is asked for like a yearly report.

The company is Toyota's fixture CIK with invented figures. Golar LNG's quarter to September 2026 (filed 19 November)
stood in the SEC's answer for six weeks, and no rule asked for it.
"""
from __future__ import annotations

import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import companyfacts, filings

from . import fund_fixture as fx
from .test_fund_own_xbrl import _flat

CIK = "1094517"
OLD, PRESS, QUARTER = (f"0001193125-26-{n}" for n in ("300001", "300002", "300003"))


def _list(day: str, *rows: tuple[str, str, int]) -> None:
    """The company's filing list as ``sec/filings`` keeps it: (accession, filing day, isXBRL) of its 6-Ks."""
    raw = filings._subs_dir(CIK) / f"{day}.json.gz"
    body = fx.submissions(CIK, [(accn, "6-K", filed, "2026-06-30", "x.htm", "") for accn, filed, _ in rows])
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
