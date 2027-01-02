"""#1750: a security Compustat renamed, whose new ticker the SEC file lists beside the old one under one CIK, is
linked to the new ticker (RLYB -> AVZO, BKHA -> VESI: Compustat opened the new ``TIC`` period on 23 Nov 2026 while
``comp.security.tic`` still said the old one, and the spine kept the gvkey on the old row)."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.spine import etf, openfigi_map, security

from . import spine_fixture as fx
from .test_spine_etf_adv import put_secd, series
from .test_spine_identity_1334 import (ARMED_DAY, _co, _issues, _sec, _security, _with, _wrds_snapshot,  # noqa: F401
                                       built)


def _tic(gvkey, value, efffrom, effthru):
    return {"gvkey": gvkey, "iid": "01", "item": "TIC", "itemvalue": value, "efffrom": efffrom, "effthru": effthru}


@pytest.mark.parametrize("open_end", [None, "2900-01-01"])          # the fixture's open end, and WRDS's
def test_the_link_follows_the_newest_compustat_ticker_only_when_the_sec_file_lists_it(built, monkeypatch, open_end):
    _with(monkeypatch,
          [[4000031, "RENAMED BIO INC", "RNMO", "Nasdaq"], [4000031, "RENAMED BIO INC", "RNMN", "Nasdaq"],
           [4000032, "SECLATE CORP", "SLTO", "Nasdaq"]],
          [_co("050031", "RENAMED BIO", "0004000031"), _co("050032", "SECLATE", "0004000032")],
          [_security("050031", "RNMO", "75500X101"), _security("050032", "SLTO", "75500X102")])
    monkeypatch.setattr(fx, "IDHIST", fx.IDHIST + [
        _tic("050031", "RNMO", "2021-07-29", "2026-11-22"), _tic("050031", "RNMN", "2026-11-23", open_end),
        # renamed in Compustat, but the SEC file still lists only the old ticker: the old row keeps its link
        _tic("050032", "SLTO", "2020-01-01", "2026-11-22"), _tic("050032", "SLTN", "2026-11-23", open_end)])
    _wrds_snapshot(ARMED_DAY)

    new, old = _sec("RNMN"), _sec("RNMO")
    assert (new["gvkey"], new["iid"], new["link_source"], new["cusip"]) == ("050031", "01", "tic", "75500X101")
    assert new["tier"] == "A" and new["security_type"] != "unknown"
    assert old["gvkey"] is None and old["cusip"] is None
    assert ("compustat_renamed", "RNMO") in _issues() and ("tier_a_no_wrds_link", "RNMN") not in _issues()

    late = _sec("SLTO")
    assert (late["gvkey"], late["link_source"]) == ("050032", "tic")
    assert ("compustat_renamed", "SLTO") not in _issues()
    assert _sec("MSFT")["gvkey"] == "012141" and ("compustat_renamed", "MSFT") not in _issues()


def test_the_daily_price_file_names_a_renamed_ticker_before_the_weekly_name_file(built, monkeypatch):
    """#2747, 23 Dec 2026: ``comp.secd`` carried OMSW while ``security.tic`` and the open ``TIC`` period still said OMH.
    RITR: the name file's open ticker is one the SEC file does not list, its former one is. A ticker the SEC file gives
    another company is not taken, nor a former ticker beside the present one (a last priced day before the rename), nor
    an OTC one (AMZED). The name file's venue is of before the rename too: RITR stood there as OTC, which is Tier C; and
    a renamed stock that fell to OTC (FELN) is Tier C by the daily file's venue, whatever the SEC file still says."""
    _with(monkeypatch,
          [[4000041, "DAILY BIO INC", "DAYO", "Nasdaq"], [4000041, "DAILY BIO INC", "DAYN", "Nasdaq"],
           [4000042, "REITER CORP", "REIT", "Nasdaq"],
           [4000043, "KEPT CORP", "KEPT", "Nasdaq"], [4000044, "OTHER INC", "OTHR", "Nasdaq"],
           [4000045, "HALTED CORP", "HLTO", "Nasdaq"], [4000045, "HALTED CORP", "HLTN", "Nasdaq"],
           [4000046, "COUNTER CORP", "CNTR", "Nasdaq"], [4000046, "COUNTER CORP", "CNTRD", "OTC"],
           [4000047, "FELL CORP", "FELO", "Nasdaq"], [4000047, "FELL CORP", "FELN", "Nasdaq"],
           [4000049, "NOCODE CORP", "NOCN", "Nasdaq"]],
          [_co("050041", "DAILY BIO", "0004000041"), _co("050042", "REITER", "0004000042"),
           _co("050043", "KEPT", "0004000043"), _co("050045", "HALTED", "0004000045"),
           _co("050046", "COUNTER", "0004000046"), _co("050047", "FELL", "0004000047"),
           _co("050049", "NOCODE", "0004000049")],
          [_security("050041", "DAYO", "75500X201"), _security("050042", "REITD", "75500X202", exchg=19),
           _security("050043", "KEPT", "75500X203"), _security("050045", "HLTN", "75500X205"),
           _security("050046", "CNTR", "75500X206"), _security("050047", "FELO", "75500X207"),
           _security("050049", "NOCO", "75500X210", exchg=19)])
    monkeypatch.setattr(fx, "IDHIST", fx.IDHIST + [
        _tic("050041", "DAYO", "2021-07-29", None), _tic("050042", "REITD", "2026-11-12", None),
        _tic("050042", "REIT", "2024-08-23", "2026-11-11"), _tic("050043", "KEPT", "2020-01-01", None),
        _tic("050045", "HLTO", "2020-01-01", "2026-11-19"), _tic("050045", "HLTN", "2026-11-20", None)])
    put_secd([r for g, t, ex in (("050041", "DAYN", 14), ("050042", "REIT", 14), ("050043", "OTHR", 14),
                                   ("050045", "HLTO", 14), ("050046", "CNTRD", 19), ("050047", "FELN", 19),
                                   ("050049", "NOCN", None))
              for r in series(g, "01", t, 3, 1e6, last=date(2026, 11, 20), exchg=ex)])
    _wrds_snapshot(ARMED_DAY)

    assert (_sec("DAYN")["gvkey"], _sec("DAYN")["link_source"]) == ("050041", "tic")
    assert _sec("DAYO")["gvkey"] is None
    assert {k for k, t in _issues() if t == "DAYO"} == {"compustat_renamed"}        # no "no link", no "no FIGI" (#2788)
    assert (_sec("REIT")["gvkey"], _sec("REIT")["link_source"], _sec("REIT")["tier"]) == ("050042", "tic", "A")
    assert _sec("KEPT")["gvkey"] == "050043" and _sec("OTHR")["gvkey"] is None
    assert _sec("HLTN")["gvkey"] == "050045" and _sec("HLTO")["gvkey"] is None
    assert _sec("CNTR")["gvkey"] == "050046" and _sec("CNTRD")["gvkey"] is None
    assert _sec("CNTR")["tier"] == "C"      # the SEC file lists CNTRD too, over the counter (outside read of PR 3331)
    assert (_sec("FELN")["gvkey"], _sec("FELN")["tier"]) == ("050047", "C")
    assert (_sec("NOCN")["gvkey"], _sec("NOCN")["tier"]) == ("050049", "C")     # no code that day: the name file's

    # OMEX and TGL: OpenFIGI answers the old ticker too, which kept it a common stock of the universe beside the new one
    monkeypatch.setitem(fx.TICKER_FIGI, "DAYO", {"figi": "BBG0000DAYO1", "ticker": "DAYO", "exchCode": "US",
                                                 "securityType": "Common Stock", "compositeFIGI": "BBG0000DAYO1"})
    for name in (openfigi_map.NAME, security.NAME):
        base.run_request({"dataset": name, "requested_by": "cli", "params": {"as_of": ARMED_DAY}})
    assert openfigi_map._query(f"SELECT status FROM read_parquet({base.sql_path(openfigi_map.ticker_partition())}) "
                               "WHERE asked_ticker = 'DAYO'") == [("present",)]
    assert (_sec("DAYO")["figi"], _sec("DAYO")["security_type"]) == (None, "unknown")
    assert _sec("DAYN")["gvkey"] == "050041"


def test_a_stock_the_daily_file_has_over_the_counter_is_tier_c_under_its_own_ticker(built, monkeypatch):
    """#2789 (CRIS, STEM): the SEC file and the weekly name file still list it. A stock the name file has over the counter
    is not taken in by the daily file alone."""
    _with(monkeypatch,
          [[4000051, "FALLEN CORP", "FALN", "Nasdaq"], [4000052, "UPLISTED CORP", "UPLS", "Nasdaq"]],
          [_co("050051", "FALLEN", "0004000051"), _co("050052", "UPLISTED", "0004000052")],
          [_security("050051", "FALN", "75500X213"), _security("050052", "UPLS", "75500X214", exchg=19)])
    put_secd(series("050051", "01", "FALN", 3, 1e6, last=date(2026, 11, 20), exchg=19)
             + series("050052", "01", "UPLS", 3, 1e6, last=date(2026, 11, 20), exchg=14))
    _wrds_snapshot(ARMED_DAY)
    assert (_sec("FALN")["gvkey"], _sec("FALN")["tier"]) == ("050051", "C")
    assert (_sec("UPLS")["gvkey"], _sec("UPLS")["tier"]) == ("050052", "C")


def test_a_linked_stock_the_daily_file_has_over_the_counter_under_an_unlisted_ticker_is_tier_c(built, monkeypatch):
    """#3320 (BRAG trades as BRGGF): the SEC file and the name file still have it on Nasdaq under its old ticker. So
    has LONG, whose last day over the counter is weeks before the file's newest and has no trade (outside read of PR
    3331). Not MOVD, on an exchange under its new ticker, nor UPLI, whose over-the-counter ticker ended that day."""
    _with(monkeypatch,
          [[4000071, "BRAGGING CORP", "BRGO", "Nasdaq"], [4000072, "LONGAGO CORP", "LONG", "Nasdaq"],
           [4000073, "MOVED CORP", "MOVD", "Nasdaq"], [4000074, "UPLISTING CORP", "UPLI", "Nasdaq"]],
          [_co("050071", "BRAGGING", "0004000071"), _co("050072", "LONGAGO", "0004000072"),
           _co("050073", "MOVED", "0004000073"), _co("050074", "UPLISTING", "0004000074")],
          [_security("050071", "BRGO", "75500X231"), _security("050072", "LONG", "75500X232"),
           _security("050073", "MOVD", "75500X233"), _security("050074", "UPLI", "75500X234")])
    monkeypatch.setattr(fx, "IDHIST", fx.IDHIST + [
        _tic("050074", "UPLIF", "2020-01-01", "2026-11-19"), _tic("050074", "UPLI", "2026-11-20", None)])
    put_secd(series("050071", "01", "BRGGF", 3, 1e6, last=date(2026, 11, 20), exchg=19)
             + [{**r, "cshtrd": None} for r in series("050072", "01", "LONGF", 3, 1e6, last=date(2026, 11, 1), exchg=19)]
             + series("050074", "01", "UPLIF", 3, 1e6, last=date(2026, 11, 19), exchg=19)
             + series("050073", "01", "MOVN", 3, 1e6, last=date(2026, 11, 20), exchg=14))
    _wrds_snapshot(ARMED_DAY)
    assert [(_sec(t)["gvkey"], _sec(t)["tier"]) for t in ("BRGO", "LONG", "MOVD", "UPLI")] == [
        ("050071", "C"), ("050072", "C"), ("050073", "A"), ("050074", "A")]


def test_a_stock_that_fell_over_the_counter_under_a_new_ticker_keeps_its_link_as_tier_c(built, monkeypatch):
    """#2944 (CSTE is CSTEQ, LVWR is LVWRQ): the SEC file still lists only the old ticker. Not linked: a line that is
    inactive (BTA), one still on an exchange beside another (TWOL), two over the counter (TWOC), an old ticker whose new
    one the SEC file lists too (DRMA), and one the daily price file has another security under (PRCD)."""
    _with(monkeypatch,
          [[4000061, "BANKRUPT CORP", "BNKR", "NYSE"], [4000062, "INACTIVE CORP", "INAC", "NYSE"],
           [4000063, "TWOLIST CORP", "TWOL", "NYSE"],
           [4000064, "BOTH CORP", "BOTO", "Nasdaq"], [4000064, "BOTH CORP", "BOTN", "OTC"],
           [4000065, "TWOCOUNTER CORP", "TWOC", "NYSE"], [4000066, "PRICED CORP", "PRCD", "NYSE"]],
          [_co("050061", "BANKRUPT", "0004000061"), _co("050062", "INACTIVE", "0004000062"),
           _co("050063", "TWOLIST", "0004000063"), _co("050064", "BOTH", "0004000064"),
           _co("050065", "TWOCOUNTER", "0004000065"), _co("050066", "PRICED", "0004000066")],
          [_security("050061", "BNKRQ", "75500X221", exchg=19),
           {**_security("050062", "INACQ", "75500X222", exchg=19), "secstat": "I"},
           _security("050063", "TWOM", "75500X223"), {**_security("050063", "TWOB", "75500X224"), "iid": "02"},
           _security("050064", "BOTN", "75500X225", exchg=19),
           _security("050065", "TWCA", "75500X226", exchg=19),
           {**_security("050065", "TWCB", "75500X227", exchg=19), "iid": "02"},
           _security("050066", "PRCDQ", "75500X228", exchg=19)])
    monkeypatch.setattr(fx, "IDHIST", fx.IDHIST + [
        r for g, old, new in (("050061", "BNKR", "BNKRQ"), ("050062", "INAC", "INACQ"), ("050063", "TWOL", "TWOM"),
                              ("050064", "BOTO", "BOTN"), ("050065", "TWOC", "TWCA"), ("050066", "PRCD", "PRCDQ"))
        for r in (_tic(g, old, "2020-01-01", "2026-11-19"), _tic(g, new, "2026-11-20", None))]
        + [{**_tic("050065", "TWOC", "2019-01-01", "2019-12-31"), "iid": "02"}])
    put_secd(series("050099", "01", "PRCD", 3, 1e6, last=date(2026, 11, 20), exchg=14))
    _wrds_snapshot(ARMED_DAY)
    fell = _sec("BNKR")
    assert (fell["gvkey"], fell["link_source"], fell["tier"]) == ("050061", "tic_former", "C")
    assert ("fell_over_the_counter", "BNKR") in _issues()
    assert [_sec(t)["gvkey"] for t in ("INAC", "TWOL", "BOTO", "TWOC", "PRCD")] == [None] * 5
    assert _sec("BOTN")["gvkey"] == "050064"


@pytest.mark.parametrize("named", ["TWLB", "TWLN"])          # the newer line in the name file: old, or caught up
def test_of_two_securities_on_one_ticker_the_one_priced_last_holds_it(built, monkeypatch, named):
    """Compustat can write a ticker back over the days before a rename, and its name file has it on the older line, which
    sorts first: the older line stays out, also once the name file has the ticker on both."""
    _with(monkeypatch,
          [[4000048, "TWOLINE CORP", "TWLB", "Nasdaq"], [4000048, "TWOLINE CORP", "TWLN", "Nasdaq"]],
          [_co("050048", "TWOLINE", "0004000048")],
          [_security("050048", "TWLN", "75500X208"),
           {**_security("050048", named, "75500X209"), "iid": "02"}])
    put_secd(series("050048", "01", "TWLN", 3, 9e6, last=date(2026, 11, 17))
             + series("050048", "02", "TWLN", 3, 1e6, last=date(2026, 11, 20)))
    _wrds_snapshot(ARMED_DAY)
    assert (_sec("TWLN")["gvkey"], _sec("TWLN")["iid"]) == ("050048", "02")


@pytest.mark.parametrize("last_first", [False, True])
def test_two_lines_of_one_company_move_whatever_the_order_of_the_daily_file(built, monkeypatch, last_first):
    """Line 01 takes ORDB from line 02, whose own last priced day has its former ORDD: 02 stays off it."""
    daily = etf.daily_tickers
    monkeypatch.setattr(etf, "daily_tickers", lambda *a: dict(sorted(daily(*a).items(), reverse=last_first)))
    _with(monkeypatch,
          [[4000050, "ORDER CORP", t, "Nasdaq"] for t in ("ORDA", "ORDB", "ORDD")],
          [_co("050050", "ORDER", "0004000050")],
          [_security("050050", "ORDA", "75500X211"), {**_security("050050", "ORDB", "75500X212"), "iid": "02"}])
    monkeypatch.setattr(fx, "IDHIST", fx.IDHIST + [
        {**_tic("050050", "ORDD", "2020-01-01", "2026-11-10"), "iid": "02"},
        {**_tic("050050", "ORDB", "2026-11-11", None), "iid": "02"}])
    put_secd(series("050050", "01", "ORDB", 3, 1e6, last=date(2026, 11, 20))
             + series("050050", "02", "ORDD", 3, 1e6, last=date(2026, 11, 17)))
    _wrds_snapshot(ARMED_DAY)
    assert (_sec("ORDB")["gvkey"], _sec("ORDB")["iid"]) == ("050050", "01")
    assert _sec("ORDD")["gvkey"] is None


def test_a_reverse_merger_links_by_the_daily_file_when_cik_and_name_both_changed(built, monkeypatch):
    """#2919 (FULC -> SLTE): the SEC file has both tickers under the old name, Compustat has the new one under another
    CIK and name, OpenFIGI has no answer. Without a listed series of that security in the daily file (NODY, OTCD, HLDR)
    nothing says it is the same one, and a CIK the SEC file lists (OWND) is another issuer's."""
    _with(monkeypatch,
          [[4000061, "FULMER BIO INC", "FULM", "Nasdaq"], [4000061, "FULMER BIO INC", "SLAT", "Nasdaq"],
           [4000062, "NODAILY INC", "NODY", "Nasdaq"], [4000063, "COUNTED INC", "OTCD", "Nasdaq"],
           [4000064, "OWNED INC", "OWND", "Nasdaq"], [4000065, "LISTED OWNER INC", "LOWN", "Nasdaq"],
           [4000066, "HOLDER INC", "HLDR", "Nasdaq"]],
          [_co("050061", "SLATER MEDICINES", "0004999961"), _co("050062", "SOMETHING ELSE", "0004999962"),
           _co("050063", "ANOTHER THING", "0004999963"), _co("050065", "DIFFERENT NAME", "0004000065"),
           _co("050066", "UNLIKE", "0004999966")],
          [_security("050061", "SLAT", "75500X215"), _security("050062", "NODY", "75500X216"),
           _security("050063", "OTCD", "75500X217"), _security("050065", "OWND", "75500X218"),
           _security("050066", "HLDR", "75500X219")])
    put_secd([r for g, t, ex in (("050061", "SLAT", 14), ("050063", "OTCD", 19), ("050065", "OWND", 14),
                                   ("050067", "HLDR", 14))
              for r in series(g, "01", t, 3, 1e6, last=date(2026, 11, 20), exchg=ex)])
    _wrds_snapshot(ARMED_DAY)
    row = _sec("SLAT")
    assert (row["gvkey"], row["link_source"]) == ("050061", "tic_cikmoved")
    assert (row["tier"], row["security_type"]) == ("A", "common")
    assert {("linked_cik_moved", "SLAT"), ("linked_by_ticker_name_differs", "SLAT")} <= _issues()
    for t in ("NODY", "OTCD", "OWND", "HLDR"):
        assert _sec(t)["gvkey"] is None, t


def test_a_security_priced_under_its_former_ticker_after_the_rename_is_back_on_it(built, monkeypatch):
    """#2788 (INNI -> INNID -> INNI): the daily file prices the former ticker weeks after the name file ended it."""
    _with(monkeypatch,
          [[4000071, "BACKAGAIN INC", "BAKO", "Nasdaq"], [4000071, "BACKAGAIN INC", "BAKOD", "Nasdaq"]],
          [_co("050071", "BACKAGAIN", "0004000071")], [_security("050071", "BAKOD", "75500X220")])
    monkeypatch.setattr(fx, "IDHIST", fx.IDHIST + [
        _tic("050071", "BAKO", "2020-01-01", "2026-11-03"), _tic("050071", "BAKOD", "2026-11-04", None)])
    put_secd(series("050071", "01", "BAKO", 3, 1e6, last=date(2026, 11, 20), exchg=14))
    _wrds_snapshot(ARMED_DAY)
    assert (_sec("BAKO")["gvkey"], _sec("BAKO")["link_source"]) == ("050071", "tic")
    assert _sec("BAKOD")["gvkey"] is None and ("compustat_renamed", "BAKOD") in _issues()


def test_an_inactive_line_priced_last_does_not_hold_the_active_lines_ticker(built, monkeypatch):
    """#2788: the name file has the ticker on the new, active line, which has no priced day yet."""
    _with(monkeypatch, [[4000072, "NEWLINE CORP", "NLIN", "Nasdaq"]], [_co("050072", "NEWLINE", "0004000072")],
          [{**_security("050072", "NLIN", "75500X221"), "secstat": "I"},
           {**_security("050072", "NLIN", "75500X222"), "iid": "02"}])
    put_secd(series("050072", "01", "NLIN", 3, 1e6, last=date(2026, 11, 18), exchg=14))
    _wrds_snapshot(ARMED_DAY)
    assert (_sec("NLIN")["gvkey"], _sec("NLIN")["iid"], _sec("NLIN")["tier"]) == ("050072", "02", "A")
