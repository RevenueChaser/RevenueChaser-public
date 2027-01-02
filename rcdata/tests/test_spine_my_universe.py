"""``my_universe``: the list of names RevenueChaser itself keeps, and ``my_universe_changes``, who entered or left.

avo's rules (4 Nov 2026, the plan ``2026-11-04_2025_rc-our-universe.md``, decisions 1-2 and 13-15):

- a stock is a ``security`` row of Tier A or D whose type is common, ADR, REIT or MLP -- no royalty trust, no BDC,
  no non-SEC bank, and nothing Tier B or C whatever its type;
- an ETF is an ``etf`` row that is no ETN and no CEF, with an AUM at or over 100 million, or, where N-CEN gives it
  no AUM, a 20-session average daily dollar volume at or over 10 million;
- a delisted name never enters (neither source holds one);
- avo's manual file adds and removes names by hand.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import duckdb
import pytest

from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.spine import etf, my_universe, ncen, sec_tickers, sec_tickers_mf, security

from .test_spine_etf_adv import put_secd, series


def _plain(schema):
    return [(c, t.replace(" PRIMARY KEY", "")) for c, t in schema]


def _ctx(as_of=date(2026, 11, 4)) -> base.RunContext:
    return base.RunContext(run_id="run-test", dataset=security.NAME, as_of=as_of)


def _con(securities=(), etfs=(), fund_file=None, sec_lists=()) -> duckdb.DuckDBPyConnection:
    """``security``, ``etf``, the stored SEC lists and the N-CEN filer staging ``etf.TRUST_SQL`` reads; ``fund_file``
    (ETF tickers) adds the SEC fund file's staging, which only the spine build holds."""
    con = duckdb.connect()
    base.rows_table(con, "security", _plain(security.SECURITY), list(securities))
    base.rows_table(con, "etf", _plain(etf.SCHEMA), list(etfs))
    base.rows_table(con, ncen.FILERS, ncen.FILER, [])
    base.rows_table(con, "stg_sec_all", sec_tickers.SCHEMA, list(sec_lists))
    if fund_file is not None:
        base.rows_table(con, "stg_sec_mf", sec_tickers_mf.SCHEMA, [{"ticker": t, "is_etf": True} for t in fund_file])
    return con


def _sec(ticker, security_type="common", tier="A", **kw) -> dict:
    return {"ticker": ticker, "security_type": security_type, "tier": tier, "name": f"{ticker} Inc",
            "exchange": "Nasdaq", "source": "sec/company_tickers_exchange", "source_as_of": date(2026, 11, 2),
            "fetched_at": 1.0, **kw}


def _etf(ticker, aum=None, adv=None, **kw) -> dict:
    return {"ticker": ticker, "name": f"{ticker} ETF", "aum": aum, "aum_as_of": date(2026, 6, 30) if aum else None,
            "adv_usd_20d": adv, "is_etn": False, "is_cef": False, "source": "both",
            "source_as_of": date(2026, 11, 2), "fetched_at": 1.0, **kw}


@pytest.fixture
def live_my_universe():
    """Write a live ``spine.duckdb`` holding ``my_universe`` and ``my_universe_changes`` rows, as a build left them."""
    def write(rows=(), changes=(), etfs=None):
        from revenuechaser.rcdata import serving
        path = serving.live_path("spine")
        path.parent.mkdir(parents=True, exist_ok=True)
        con = duckdb.connect(str(path))
        try:
            base.rows_table(con, my_universe.TABLE, _plain(my_universe.SCHEMA), list(rows))
            base.rows_table(con, my_universe.CHANGES, _plain(my_universe.CHANGES_SCHEMA), list(changes))
            if etfs is not None:                               # the live etf table: yesterday's series per ticker
                base.rows_table(con, etf.TABLE, _plain(etf.SCHEMA), list(etfs))
        finally:
            con.close()
    return write


def _rows(con, **kw):
    kw.setdefault("listed", {})                    # no fund is on a job list unless the test says so (rule E)
    rows, changes, issues = my_universe.rows(_ctx(), con, **kw)
    return {r["ticker"]: r for r in rows}, changes, issues


# ── The rules file and the manual file ────────────────────────────────────────────────────────────────────────

def test_the_rules_file_holds_avos_numbers_and_the_module_reads_them():
    r = my_universe.load_rules()
    assert r.stock_tiers == ("A", "D")
    assert r.stock_types == ("adr", "common", "mlp", "reit")
    assert (r.etf_aum_floor, r.etf_adv_floor) == (100_000_000.0, 10_000_000.0)
    assert (r.etf_aum_exit_floor, r.etf_adv_exit_floor) == (80_000_000.0, 8_000_000.0)    # SP6: 20 % under entry
    assert r.exclude_etn is True and r.exclude_cef is True


def test_the_shipped_manual_file_no_longer_names_idx_and_every_line_carries_a_reason():
    """IDX is in by rule E now (it is on the map list), so its hand-written line is gone: one home (plan v5 7d)."""
    adds, removes = my_universe.load_manual(Path(my_universe.__file__).with_name("my_universe_manual.json"))
    assert "IDX" not in {line["ticker"] for line in adds}
    assert all(line["reason"] for line in adds + removes)


# ── rule E: a fund on a list the jobs read is a universe name ────────────────────────────────────────────────────

def test_the_lists_the_rule_reads_are_the_map_and_the_industry_groups_without_the_macro_rows():
    listed = my_universe.listed_etfs()
    assert listed["IDX"] == "on the Sector Rotation map list" and listed["XLK"] == "on the Sector Rotation map list"
    assert listed["KRE"].startswith("on the ") and "US10Y" not in listed


def test_a_listed_fund_the_rules_left_out_enters_and_one_they_let_in_keeps_its_row():
    con = _con([], [_etf("IDX", aum=30e6), _etf("XLK", aum=60e9), _etf("TINY", aum=30e6)])
    rows, _, issues = _rows(con, listed={"IDX": "on the Sector Rotation map list",
                                         "XLK": "on the Sector Rotation map list"})
    assert sorted(rows) == ["IDX", "XLK"] and issues == []
    assert (rows["IDX"]["rule"], rows["IDX"]["reason"], rows["IDX"]["kind"]) == (
        "job_list", "on the Sector Rotation map list", "etf")
    assert rows["XLK"]["rule"] == "etf_aum"


def test_a_fund_taken_off_the_list_stays_until_a_manual_remove(live_my_universe):
    was = {c: None for c, _ in my_universe.SCHEMA}
    was.update(ticker="IDX", kind="etf", rule="job_list", reason="on the Sector Rotation map list",
               entered_on=date(2026, 11, 1))
    live_my_universe([was])
    con = _con([], [_etf("IDX", aum=30e6)])
    rows, changes, _ = _rows(con)                                        # on no list today
    assert rows["IDX"]["rule"] == "job_list" and rows["IDX"]["entered_on"] == date(2026, 11, 1)
    assert rows["IDX"]["reason"] == "on the Sector Rotation map list" and changes == []
    rows, changes, _ = _rows(con, manual=([], [{"ticker": "IDX", "reason": "avo: no longer watched"}]))
    assert "IDX" not in rows and changes[0]["change"] == "left"


def test_a_manual_remove_wins_over_the_list():
    con = _con([], [_etf("IDX", aum=30e6)])
    rows, _, issues = _rows(con, listed={"IDX": "on the Sector Rotation map list"},
                            manual=([], [{"ticker": "IDX", "reason": "avo: out"}]))
    assert rows == {} and issues == []


def test_listed_funds_the_etf_table_does_not_hold_are_one_issue_never_a_row():
    rows, _, issues = _rows(_con([], [_etf("XLK", aum=60e9)]), listed={"NOPE": "x", "GONE": "x", "XLK": "x"})
    assert sorted(rows) == ["XLK"]
    assert [(k, key) for k, key, _ in issues] == [("my_universe_list_unknown", "etf")]
    assert "2 funds" in issues[0][2] and "GONE, NOPE" in issues[0][2]


def test_a_list_that_cannot_be_read_fails_the_build(monkeypatch):
    from revenuechaser.core import rotation_reference
    from revenuechaser.rcdata import read

    def unreadable(feed):
        raise read.JobListUnreadable("watchlists.duckdb: no such file")
    monkeypatch.setattr(rotation_reference, "_rows", unreadable)
    with pytest.raises(read.JobListUnreadable):
        my_universe.rows(_ctx(), _con([], [_etf("XLK", aum=60e9)]))


def test_a_rules_file_without_a_rule_is_refused_rather_than_defaulted(tmp_path):
    path = tmp_path / "rules.json"
    path.write_text(json.dumps({"stocks": {"tiers": ["A"]}}), encoding="utf-8")
    with pytest.raises(ValueError, match="types"):
        my_universe.load_rules(path)


@pytest.mark.parametrize("key", ["aum_exit_floor_usd", "adv_usd_20d_exit_floor"])
def test_a_rules_file_without_an_exit_floor_is_refused_rather_than_defaulted(tmp_path, key):
    doc = json.loads(my_universe.RULES_FILE.read_text(encoding="utf-8"))
    del doc["etfs"][key]
    path = tmp_path / "rules.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError, match=key):
        my_universe.load_rules(path)


# ── Stocks ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_tier_a_common_adr_reit_and_mlp_enter_and_a_royalty_trust_bdc_or_bank_does_not():
    con = _con([_sec("MSFT"), _sec("TM", "adr"), _sec("O", "reit"), _sec("EPD", "mlp"),
                _sec("DMLP", "royalty_trust"), _sec("ARCC", "bdc"), _sec("TWNO", "bank_nonsec")])
    rows, _, _ = _rows(con)
    assert sorted(rows) == ["EPD", "MSFT", "O", "TM"]
    assert rows["EPD"]["kind"] == "stock" and rows["EPD"]["rule"] == "stock"
    assert rows["TM"]["security_type"] == "adr"


def test_tier_d_enters_and_tier_b_and_c_never_do_whatever_the_type_says():
    con = _con([_sec("TCBI", tier="D"), _sec("OTCX", tier="C"), _sec("WFC-PC", "preferred", tier="B"),
                _sec("SPY", "etp", tier="B"), _sec("BEEP", "common", tier="B")])
    rows, _, _ = _rows(con)
    assert sorted(rows) == ["TCBI"] and rows["TCBI"]["tier"] == "D"


def test_an_untyped_tier_a_name_stays_out_until_it_is_typed():
    con = _con([_sec("MSGS", None), _sec("UROY", "unknown"), _sec("MSFT")])
    rows, _, _ = _rows(con)
    assert sorted(rows) == ["MSFT"]


# ── ETFs ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_an_etf_at_or_over_the_aum_floor_enters_and_one_under_it_does_not():
    con = _con(etfs=[_etf("XLK", aum=80_000_000_000.0), _etf("FLOOR", aum=100_000_000.0),
                     _etf("CCOI", aum=50_000_000.0)])
    rows, _, _ = _rows(con)
    assert sorted(rows) == ["FLOOR", "XLK"]
    assert rows["XLK"]["rule"] == "etf_aum" and rows["XLK"]["kind"] == "etf"
    assert rows["XLK"]["security_type"] == "etf" and rows["XLK"]["aum"] == 80_000_000_000.0


def test_an_etf_with_no_aum_enters_on_a_20_session_dollar_volume_at_or_over_the_floor():
    con = _con(etfs=[_etf("SPY", adv=40_000_000_000.0), _etf("FLOOR", adv=10_000_000.0),
                     _etf("THIN", adv=9_999_999.0)])
    rows, _, _ = _rows(con)
    assert sorted(rows) == ["FLOOR", "SPY"]
    assert rows["SPY"]["rule"] == "etf_adv" and rows["SPY"]["adv_usd_20d"] == 40_000_000_000.0


def test_a_fund_under_the_aum_floor_stays_on_its_volume_and_is_out_without_it():
    """avo, 18 Nov 2026 22:30 ("Kalsın: hacim de yeter", #357): either number at its floor is enough. ZSL's own
    assets are under 100 M$ and it trades 88 M$ a day."""
    con = _con(etfs=[_etf("ZSL", aum=50_000_000.0, adv=500_000_000.0), _etf("THIN", aum=50_000_000.0, adv=9_999_999.0),
                     _etf("NOVOL", aum=50_000_000.0)])
    rows, _, issues = _rows(con)
    assert sorted(rows) == ["ZSL"] and issues == []           # a known AUM is no undecided fund
    assert rows["ZSL"]["rule"] == "etf_adv"
    assert rows["ZSL"]["reason"] == "AUM 50.0M USD; 20-session dollar volume 500.0M USD"


def test_an_etn_or_a_cef_never_enters_however_large_it_is():
    con = _con(etfs=[_etf("TAPR", aum=5_000_000_000.0, is_etn=True),
                     _etf("DHY", aum=5_000_000_000.0, is_cef=True),
                     _etf("BNKU", adv=50_000_000.0, is_etn=True)])
    rows, _, _ = _rows(con)
    assert rows == {}


def test_every_undecided_etf_is_one_issue_between_them_not_one_each():
    """``source_never_run``'s rule: thousands of rows for one input gap is noise, so the undecided funds are one
    issue that names them. On the live store today this would otherwise open ~4,200 rows in ops.sqlite."""
    con = _con(etfs=[_etf("NEWE"), _etf("QYLD"), _etf("XLK", aum=80_000_000_000.0)])
    rows, _, issues = _rows(con)
    assert sorted(rows) == ["XLK"]
    assert [(k, key) for k, key, _ in issues] == [("my_universe_etf_undecided", "etf")]
    assert "2 ETFs" in issues[0][2] and "NEWE, QYLD" in issues[0][2]


def test_a_leveraged_or_inverse_fund_enters_on_its_aum_like_any_other():
    con = _con(etfs=[_etf("SOXL", aum=11_000_000_000.0, is_lev_inverse=True)])
    rows, _, _ = _rows(con)
    assert sorted(rows) == ["SOXL"]


# ── The manual file ──────────────────────────────────────────────────────────────────────────────────────────

def test_with_no_aum_anywhere_n_cen_has_not_run_and_no_fund_is_called_undecided():
    """``aum`` comes from N-CEN alone. Before it has answered every fund would be "undecided", which is the
    missing source's story (``source_never_run``), not the funds'."""
    con = _con(etfs=[_etf("SPY"), _etf("GLD"), _etf("NEWE")])
    rows, _, issues = _rows(con)
    assert rows == {} and issues == []


def test_an_undecided_fund_a_manual_remove_took_out_is_not_named_undecided():
    """``my_universe_etf_undecided`` is built after the manual lines (#444): a fund avo removed by hand is gone on
    purpose, not a fund the rule cannot judge."""
    con = _con(etfs=[_etf("ZZZ"), _etf("XLK", aum=80_000_000_000.0)])
    rows, _, issues = _rows(con, manual=([], [{"ticker": "ZZZ", "reason": "avo took it out"}]))
    assert sorted(rows) == ["XLK"]
    assert issues == []


def test_an_undecided_fund_a_manual_add_let_in_is_not_named_undecided():
    """The other side of the same rule: the fund is in the list, by hand, so the rule's silence is no longer news."""
    con = _con(etfs=[_etf("ZZZ"), _etf("XLK", aum=80_000_000_000.0)])
    rows, _, issues = _rows(con, manual=([{"ticker": "ZZZ", "reason": "avo wants it"}], []))
    assert sorted(rows) == ["XLK", "ZZZ"] and rows["ZZZ"]["rule"] == "manual"
    assert issues == []


def test_the_undecided_issue_still_names_the_funds_the_manual_file_says_nothing_about():
    con = _con(etfs=[_etf("ZZZ"), _etf("WWW"), _etf("XLK", aum=80_000_000_000.0)])
    _, _, issues = _rows(con, manual=([], [{"ticker": "ZZZ", "reason": "avo took it out"}]))
    kind, key, detail = issues[0]
    assert (kind, key) == ("my_universe_etf_undecided", my_universe.ETF)
    assert detail.startswith("1 ETFs") and "WWW" in detail and "ZZZ" not in detail


def test_the_undecided_issue_names_the_first_twenty_funds_and_counts_the_rest():
    """One issue, not thousands of rows, and it names at most :data:`my_universe.MANY` of them."""
    many = [f"U{i:03d}" for i in range(my_universe.MANY + 2)]
    con = _con(etfs=[_etf(t) for t in many] + [_etf("XLK", aum=80_000_000_000.0)])
    _, _, issues = _rows(con)
    detail = issues[0][2]
    assert issues[0][0] == "my_universe_etf_undecided"
    assert detail.endswith("and 2 more") and many[my_universe.MANY - 1] in detail
    assert many[my_universe.MANY] not in detail


def test_a_name_a_manual_remove_took_out_says_so_in_the_changes_table(live_my_universe):
    """The append-only changes table told every leaver "the rules no longer hold", even one avo removed by hand,
    which is the one case where the rules were not applied at all (#444)."""
    live_my_universe(rows=[{"ticker": "SPY", "kind": "etf", "rule": "etf_aum", "entered_on": date(2026, 10, 1)}])
    con = _con(etfs=[_etf("SPY", aum=80_000_000_000.0), _etf("XLK", aum=80_000_000_000.0)])
    rows, changes, _ = _rows(con, manual=([], [{"ticker": "SPY", "reason": "avo took it out"}]))
    assert sorted(rows) == ["XLK"]
    gone = [c for c in changes if c["change"] == "left"]
    assert [(c["ticker"], c["reason"]) for c in gone] == [
        ("SPY", "taken out by hand in my_universe_manual.json: avo took it out")]


def test_a_manual_add_enters_with_its_reason_and_the_spines_own_name():
    con = _con([_sec("MSGS", None)], [_etf("NEWE")])
    rows, _, _ = _rows(con, manual=([{"ticker": "msgs", "reason": "avo: a real stock, untyped"},
                                     {"ticker": "NEWE", "reason": "avo: new fund, watch it"}], []))
    assert sorted(rows) == ["MSGS", "NEWE"]
    assert rows["MSGS"]["rule"] == "manual" and rows["MSGS"]["reason"] == "avo: a real stock, untyped"
    assert rows["MSGS"]["kind"] == "stock" and rows["MSGS"]["name"] == "MSGS Inc"
    assert rows["NEWE"]["kind"] == "etf"


def test_a_manual_remove_takes_a_name_the_rules_let_in():
    con = _con([_sec("MSFT"), _sec("TM", "adr")])
    rows, _, _ = _rows(con, manual=([], [{"ticker": "TM", "reason": "avo: not interested"}]))
    assert sorted(rows) == ["MSFT"]


def test_a_manual_remove_wins_over_a_manual_add_of_the_same_ticker():
    con = _con([_sec("MSFT")])
    rows, _, _ = _rows(con, manual=([{"ticker": "MSFT", "reason": "x"}], [{"ticker": "MSFT", "reason": "y"}]))
    assert rows == {}


def test_a_manual_line_naming_a_ticker_the_spine_does_not_hold_is_an_issue_not_a_row():
    con = _con([_sec("MSFT")])
    rows, _, issues = _rows(con, manual=([{"ticker": "NOPE", "reason": "r"}],
                                         [{"ticker": "GONE", "reason": "r"}]))
    assert sorted(rows) == ["MSFT"]
    assert sorted((k, key) for k, key, _ in issues) == [("my_universe_manual_unknown", "GONE"),
                                                        ("my_universe_manual_unknown", "NOPE")]


def test_a_manual_add_of_an_etf_security_also_holds_as_an_etp_row_is_the_etf():
    """SPY is a row of the SEC equity file too, typed ``etp`` and so Tier B. Resolving a manual add against
    ``security`` first would write it as a stock with ``security_type='etp'`` and no AUM."""
    con = _con([_sec("SPY", "etp", tier="B")], [_etf("SPY", aum=50_000_000.0)])   # under the floor: the rules say no
    rows, _, _ = _rows(con, manual=([{"ticker": "SPY", "reason": "avo: the benchmark"}], []))
    assert rows["SPY"]["kind"] == "etf" and rows["SPY"]["security_type"] == "etf"
    assert rows["SPY"]["aum"] == 50_000_000.0 and rows["SPY"]["rule"] == "manual"


def test_a_manual_add_of_an_untyped_stock_is_still_a_stock_even_with_no_etf_row():
    con = _con([_sec("MSGS", None)])
    rows, _, _ = _rows(con, manual=([{"ticker": "MSGS", "reason": "avo: a real stock"}], []))
    assert rows["MSGS"]["kind"] == "stock"


def test_a_manual_add_of_a_name_the_rules_already_let_in_keeps_the_rules_row():
    con = _con([_sec("MSFT")])
    rows, _, _ = _rows(con, manual=([{"ticker": "MSFT", "reason": "r"}], []))
    assert rows["MSFT"]["rule"] == "stock"


# ── Both kinds at once ───────────────────────────────────────────────────────────────────────────────────────

def test_a_ticker_both_rules_claim_is_the_stock_once_and_an_issue():
    con = _con([_sec("TWIN")], [_etf("TWIN", aum=500_000_000.0)])
    rows, _, issues = _rows(con)
    assert sorted(rows) == ["TWIN"] and rows["TWIN"]["kind"] == "stock"
    assert [(k, key) for k, key, _ in issues] == [("my_universe_both_kinds", "TWIN")]


# ── The changes table ────────────────────────────────────────────────────────────────────────────────────────

def test_with_no_live_file_every_name_entered_today_and_nothing_left():
    con = _con([_sec("MSFT")], [_etf("XLK", aum=80_000_000_000.0)])
    rows, changes, _ = _rows(con)
    assert {(c["ticker"], c["change"]) for c in changes} == {("MSFT", "entered"), ("XLK", "entered")}
    assert {c["as_of"] for c in changes} == {date(2026, 11, 4)}
    assert {r["entered_on"] for r in rows.values()} == {date(2026, 11, 4)}


def test_the_changes_of_the_live_file_are_carried_forward_and_todays_appended(live_my_universe):
    live_my_universe(rows=[{"ticker": "MSFT", "kind": "stock", "entered_on": date(2026, 10, 1)},
                           {"ticker": "GONE", "kind": "stock", "entered_on": date(2026, 10, 1)}],
                     changes=[{"ticker": "MSFT", "kind": "stock", "change": "entered", "reason": "stock",
                               "as_of": date(2026, 10, 1), "run_id": "old"}])
    con = _con([_sec("MSFT"), _sec("TM", "adr")])
    rows, changes, _ = _rows(con)
    assert sorted(rows) == ["MSFT", "TM"]
    assert rows["MSFT"]["entered_on"] == date(2026, 10, 1)      # it did not enter again today
    assert rows["TM"]["entered_on"] == date(2026, 11, 4)
    assert [(c["ticker"], c["change"], c["as_of"]) for c in changes] == [
        ("MSFT", "entered", date(2026, 10, 1)),
        ("GONE", "left", date(2026, 11, 4)),
        ("TM", "entered", date(2026, 11, 4))]


def test_the_build_refuses_when_the_volume_source_went_away_under_names_that_need_it(live_my_universe):
    """``my_universe`` is exempt from the swap guard's shrink limit, so an input outage would otherwise drop every
    ``etf_adv`` fund quietly and write a permanent ``left`` row. The build fails instead."""
    live_my_universe(rows=[{"ticker": "SPY", "kind": "etf", "rule": "etf_adv", "entered_on": date(2026, 10, 1)}])
    con = _con(etfs=[_etf("SPY"), _etf("XLK", aum=80_000_000_000.0)])     # no adv on any row: the prices file is gone
    with pytest.raises(ValueError, match="20-session dollar volume"):
        my_universe.rows(_ctx(), con)


def test_one_fund_losing_its_volume_is_held_even_while_another_still_measures(live_my_universe):
    """The guard is per name, not over the table (#424): a fund whose own volume went away keeps its live row and
    writes no ``left`` row, however many other funds still measure. ``adv_usd_20d`` NULL is unknown, not zero."""
    live_my_universe(rows=[{"ticker": "SPY", "kind": "etf", "security_type": "etf", "rule": "etf_adv",
                            "reason": "no AUM; 20-session dollar volume 40,000.0M USD",
                            "adv_usd_20d": 40_000_000_000.0, "entered_on": date(2026, 10, 1)}])
    con = _con(etfs=[_etf("SPY"), _etf("GLD", adv=50_000_000.0)])
    rows, changes, issues = _rows(con)
    assert sorted(rows) == ["GLD", "SPY"]
    assert rows["SPY"]["rule"] == "etf_adv" and rows["SPY"]["adv_usd_20d"] == 40_000_000_000.0
    assert rows["SPY"]["entered_on"] == date(2026, 10, 1)
    assert [(c["ticker"], c["change"]) for c in changes] == [("GLD", "entered")]
    assert [(k, key) for k, key, _ in issues] == [("my_universe_etf_volume_lost", "etf")]
    assert "SPY" in issues[0][2]


def test_a_held_fund_is_not_also_called_undecided(live_my_universe):
    """It is not a fund the rule cannot judge; it is a fund whose own number went missing, and one issue says so."""
    live_my_universe(rows=[{"ticker": "SPY", "kind": "etf", "rule": "etf_adv", "adv_usd_20d": 40_000_000_000.0,
                            "entered_on": date(2026, 10, 1)}])
    con = _con(etfs=[_etf("SPY"), _etf("GLD", aum=80_000_000_000.0), _etf("IBIT", adv=50_000_000.0)])
    _, _, issues = _rows(con)
    assert [k for k, _, _ in issues] == ["my_universe_etf_volume_lost"]


def test_a_volume_fund_that_got_an_aum_under_the_floor_is_still_held_when_its_volume_is_lost(live_my_universe):
    """Since the volume alone lets a fund in (#357), an AUM under the floor no longer answers for it: a lost volume
    is a missing measurement whatever the AUM says, so the fund is held and named."""
    live_my_universe(rows=[{"ticker": "SPY", "kind": "etf", "rule": "etf_adv", "adv_usd_20d": 4e10,
                            "entered_on": date(2026, 10, 1)}])
    con = _con(etfs=[_etf("SPY", aum=1_000_000.0), _etf("GLD", adv=50_000_000.0)])
    rows, changes, issues = _rows(con)
    assert sorted(rows) == ["GLD", "SPY"] and rows["SPY"]["entered_on"] == date(2026, 10, 1)
    assert ("SPY", "left") not in [(c["ticker"], c["change"]) for c in changes]
    assert [k for k, _, _ in issues] == ["my_universe_etf_volume_lost"]


def test_a_fund_a_manual_remove_takes_out_is_not_named_as_held(live_my_universe):
    """A fund avo removed by hand is gone on purpose, so the issue does not report it as held (review N1)."""
    live_my_universe(rows=[{"ticker": "SPY", "kind": "etf", "rule": "etf_adv", "adv_usd_20d": 4e10,
                            "entered_on": date(2026, 10, 1)}])
    con = _con(etfs=[_etf("SPY"), _etf("GLD", adv=50_000_000.0)])
    rows, _, issues = _rows(con, manual=([], [{"ticker": "SPY", "reason": "avo took it out"}]))
    assert sorted(rows) == ["GLD"]
    assert issues == []


def test_the_held_issue_counts_only_the_funds_the_manual_file_left_in(live_my_universe):
    """Two funds lose their volume and avo removes one by hand: the issue names and counts the other alone. The
    single-fund test above cannot tell the filtered list from the whole one (#443)."""
    live_my_universe(rows=[{"ticker": t, "kind": "etf", "rule": "etf_adv", "adv_usd_20d": 4e10,
                            "entered_on": date(2026, 10, 1)} for t in ("GLD", "SPY")])
    con = _con(etfs=[_etf("GLD"), _etf("SPY"), _etf("IBIT", adv=50_000_000.0)])
    rows, _, issues = _rows(con, manual=([], [{"ticker": "GLD", "reason": "avo took it out"}]))
    assert sorted(rows) == ["IBIT", "SPY"]
    kind, key, detail = issues[0]
    assert (kind, key) == ("my_universe_etf_volume_lost", my_universe.ETF)
    assert detail.startswith("1 ETFs") and "SPY" in detail and "GLD" not in detail


def test_the_held_issue_names_the_first_twenty_funds_and_counts_the_rest(live_my_universe):
    """One issue, not thousands of rows: it names :data:`my_universe.MANY` tickers and says how many more (N2)."""
    many = [f"F{i:03d}" for i in range(my_universe.MANY + 3)]
    live_my_universe(rows=[{"ticker": t, "kind": "etf", "rule": "etf_adv", "adv_usd_20d": 4e10,
                            "entered_on": date(2026, 10, 1)} for t in many])
    con = _con(etfs=[_etf(t) for t in many] + [_etf("GLD", adv=50_000_000.0)])
    rows, _, issues = _rows(con)
    assert sorted(rows) == sorted(many + ["GLD"])
    detail = issues[0][2]
    assert detail.endswith("and 3 more") and many[my_universe.MANY - 1] in detail
    assert many[my_universe.MANY] not in detail


def test_a_fund_whose_volume_fell_under_the_floor_still_leaves(live_my_universe):
    """A number under the floor is the rule's answer, not an outage: only NULL where the live row had one is held."""
    live_my_universe(rows=[{"ticker": "SPY", "kind": "etf", "rule": "etf_adv", "adv_usd_20d": 40_000_000_000.0,
                            "entered_on": date(2026, 10, 1)}])
    con = _con(etfs=[_etf("SPY", adv=1_000_000.0), _etf("GLD", adv=50_000_000.0)])
    rows, changes, issues = _rows(con)
    assert sorted(rows) == ["GLD"]
    assert [(c["ticker"], c["change"]) for c in changes] == [("SPY", "left"), ("GLD", "entered")]
    assert issues == []


def test_a_fund_that_entered_on_its_aum_is_not_held_by_the_volume_guard(live_my_universe):
    """The guard protects the names that entered **on the volume**; an ``etf_aum`` name leaving is the AUM's story."""
    live_my_universe(rows=[{"ticker": "CCOI", "kind": "etf", "rule": "etf_aum", "entered_on": date(2026, 10, 1)}])
    con = _con(etfs=[_etf("CCOI"), _etf("GLD", adv=50_000_000.0)])
    rows, changes, issues = _rows(con)
    assert sorted(rows) == ["GLD"]
    assert ("CCOI", "left") in [(c["ticker"], c["change"]) for c in changes]
    assert [k for k, _, _ in issues] == []


def test_a_ticker_the_stock_rule_already_kept_is_not_overwritten_by_the_held_row(live_my_universe):
    """A ticker that is already in today's list stays the row the rules wrote; the hold is only for a name that
    would otherwise be dropped."""
    live_my_universe(rows=[{"ticker": "SPY", "kind": "etf", "rule": "etf_adv", "adv_usd_20d": 4e10,
                            "entered_on": date(2026, 10, 1)}])
    con = _con([_sec("SPY")], [_etf("SPY"), _etf("GLD", adv=50_000_000.0)])
    rows, _, issues = _rows(con)
    assert rows["SPY"]["kind"] == "stock" and rows["SPY"]["rule"] == "stock"
    assert [k for k, _, _ in issues] == []


def test_a_fund_the_etf_table_no_longer_holds_at_all_is_held_too(live_my_universe):
    """``etf`` is the union of three sources, so a fund one of them alone carries is missing from the whole table
    when that source comes back short. That is an input outage, not a rule change, so the fund keeps its live row
    and writes no irreversible ``left`` row (avo's decision A, #432)."""
    live_my_universe(rows=[{"ticker": "GLD", "kind": "etf", "security_type": "etf", "rule": "etf_adv",
                            "reason": "no AUM; 20-session dollar volume 1,200.0M USD",
                            "adv_usd_20d": 1_200_000_000.0, "entered_on": date(2026, 10, 1)}])
    con = _con(etfs=[_etf("SLV", adv=50_000_000.0)])
    rows, changes, issues = _rows(con)
    assert sorted(rows) == ["GLD", "SLV"]
    assert rows["GLD"]["rule"] == "etf_adv" and rows["GLD"]["adv_usd_20d"] == 1_200_000_000.0
    assert rows["GLD"]["entered_on"] == date(2026, 10, 1)
    assert [(c["ticker"], c["change"]) for c in changes] == [("SLV", "entered")]
    assert [(k, key) for k, key, _ in issues] == [("my_universe_etf_row_gone", "etf")]
    assert "GLD" in issues[0][2]


def test_a_vanished_fund_a_manual_remove_takes_out_is_not_named_as_held(live_my_universe):
    """Two funds vanish from ``etf`` and avo removes one by hand: the removed one is gone on purpose, so the issue
    names and counts the other alone."""
    live_my_universe(rows=[{"ticker": t, "kind": "etf", "rule": "etf_adv", "adv_usd_20d": 4e10,
                            "entered_on": date(2026, 10, 1)} for t in ("GLD", "USO")])
    con = _con(etfs=[_etf("SLV", adv=50_000_000.0)])
    rows, _, issues = _rows(con, manual=([], [{"ticker": "GLD", "reason": "avo took it out"}]))
    assert sorted(rows) == ["SLV", "USO"]
    kind, key, detail = issues[0]
    assert (kind, key) == ("my_universe_etf_row_gone", my_universe.ETF)
    assert detail.startswith("1 ETFs") and "USO" in detail and "GLD" not in detail


def test_a_fund_whose_etf_row_is_flagged_an_etn_today_still_leaves(live_my_universe):
    """The guard asks the whole ``etf`` table, not the rule's filtered rows: a row that is there and is today an ETN
    or a CEF is the rule's own answer, and that fund leaves as it always did."""
    live_my_universe(rows=[{"ticker": "OIL", "kind": "etf", "rule": "etf_adv", "adv_usd_20d": 4e10,
                            "entered_on": date(2026, 10, 1)}])
    con = _con(etfs=[_etf("OIL", adv=4e10, is_etn=True), _etf("SLV", adv=50_000_000.0)])
    rows, changes, issues = _rows(con)
    assert sorted(rows) == ["SLV"]
    assert ("OIL", "left") in [(c["ticker"], c["change"]) for c in changes]
    assert issues == []


def test_a_vanished_fund_that_entered_on_its_aum_stays_only_while_it_is_priced(live_my_universe):
    """#2757: Alpha Vantage's list dropped QQQ for four days, no other source of ``etf`` had it, and it left although
    Compustat priced it every session. CCOI closed: nothing prices it. CORZ is a stock ``security`` now names."""
    live_my_universe(rows=[{"ticker": t, "kind": "etf", "rule": "etf_aum", "aum": 4e11, "entered_on": date(2026, 10, 1)}
                           for t in ("CCOI", "CORZ", "QQQ")])
    put_secd([r for g, t, day in (("118936", "QQQ", date(2026, 11, 3)), ("050001", "CORZ", date(2026, 11, 3)),
                                  ("050002", "CCOI", date(2026, 9, 30))) for r in series(g, "01", t, 3, 1e6, last=day)])
    con = _con(securities=[_sec("CORZ", tier="C")], etfs=[_etf("SLV", adv=50_000_000.0)])
    rows, changes, issues = _rows(con)
    assert sorted(rows) == ["QQQ", "SLV"]
    # its size is the day's shares times close, not the last build's (#2788)
    assert (rows["QQQ"]["rule"], rows["QQQ"]["aum"], rows["QQQ"]["entered_on"]) == ("etf_aum", 1e11, date(2026, 10, 1))
    assert (rows["QQQ"]["aum_as_of"], rows["QQQ"]["reason"]) == (date(2026, 11, 3), "AUM 100,000.0M USD")
    assert sorted(c["ticker"] for c in changes if c["change"] == "left") == ["CCOI", "CORZ"]
    assert [k for k, _, _ in issues] == ["my_universe_etf_row_gone"]
    assert "QQQ" in issues[0][2] and "CCOI" not in issues[0][2]


def test_a_lost_volume_and_a_vanished_row_are_two_issues_of_their_own(live_my_universe):
    """The two outages are told apart: the fund whose row is there with no volume, and the fund with no row."""
    live_my_universe(rows=[{"ticker": t, "kind": "etf", "rule": "etf_adv", "adv_usd_20d": 4e10,
                            "entered_on": date(2026, 10, 1)} for t in ("GLD", "SPY")])
    con = _con(etfs=[_etf("SPY"), _etf("SLV", adv=50_000_000.0)])
    rows, changes, issues = _rows(con)
    assert sorted(rows) == ["GLD", "SLV", "SPY"]
    assert [(c["ticker"], c["change"]) for c in changes] == [("SLV", "entered")]
    assert sorted(k for k, _, _ in issues) == ["my_universe_etf_row_gone", "my_universe_etf_volume_lost"]
    assert "SPY" in dict((k, d) for k, _, d in issues)["my_universe_etf_volume_lost"]
    assert "GLD" in dict((k, d) for k, _, d in issues)["my_universe_etf_row_gone"]


def test_the_vanished_issue_names_the_first_twenty_funds_and_counts_the_rest(live_my_universe):
    """One issue, not thousands of rows: it names :data:`my_universe.MANY` tickers and says how many more."""
    many = [f"V{i:03d}" for i in range(my_universe.MANY + 2)]
    live_my_universe(rows=[{"ticker": t, "kind": "etf", "rule": "etf_adv", "adv_usd_20d": 4e10,
                            "entered_on": date(2026, 10, 1)} for t in many])
    con = _con(etfs=[_etf("SLV", adv=50_000_000.0)])
    rows, _, issues = _rows(con)
    assert sorted(rows) == sorted(many + ["SLV"])
    detail = issues[0][2]
    assert detail.endswith("and 2 more") and many[my_universe.MANY - 1] in detail
    assert many[my_universe.MANY] not in detail


def test_every_held_fund_is_one_issue_between_them_naming_them_all(live_my_universe):
    live_my_universe(rows=[{"ticker": t, "kind": "etf", "rule": "etf_adv", "adv_usd_20d": 5e10,
                            "entered_on": date(2026, 10, 1)} for t in ("GLD", "SLV", "SPY")])
    con = _con(etfs=[_etf("GLD"), _etf("SLV"), _etf("SPY"), _etf("IBIT", adv=50_000_000.0)])
    rows, _, issues = _rows(con)
    assert sorted(rows) == ["GLD", "IBIT", "SLV", "SPY"]
    assert len(issues) == 1
    kind, key, detail = issues[0]
    assert (kind, key) == ("my_universe_etf_volume_lost", "etf")
    assert "GLD" in detail and "SLV" in detail and "SPY" in detail and "3" in detail


def test_a_live_table_written_before_a_column_existed_is_read_anyway():
    """The build reads its whole live row to carry a fund forward, so it asks for today's columns of a file an
    older build wrote. A column that file does not hold is NULL, not a broken build."""
    from revenuechaser.rcdata import serving
    path = serving.live_path("spine")
    path.parent.mkdir(parents=True, exist_ok=True)
    old = duckdb.connect(str(path))
    try:                                                        # the four columns the build read before #424
        base.rows_table(old, my_universe.TABLE,
                        [("ticker", "TEXT"), ("kind", "TEXT"), ("rule", "TEXT"), ("entered_on", "DATE")],
                        [{"ticker": "SPY", "kind": "etf", "rule": "etf_adv", "entered_on": date(2026, 10, 1)}])
        base.rows_table(old, my_universe.CHANGES, _plain(my_universe.CHANGES_SCHEMA), [])
    finally:
        old.close()
    con = _con(etfs=[_etf("SPY"), _etf("GLD", adv=50_000_000.0)])
    rows, changes, issues = _rows(con)
    assert sorted(rows) == ["GLD", "SPY"]
    assert rows["SPY"]["adv_usd_20d"] is None                   # the old file holds no such column
    assert rows["SPY"]["entered_on"] == date(2026, 10, 1)
    assert [(c["ticker"], c["change"]) for c in changes] == [("GLD", "entered")]
    assert [k for k, _, _ in issues] == ["my_universe_etf_volume_lost"]


def test_a_name_that_left_names_the_rule_it_held_under(live_my_universe):
    """The build cannot know why a name left (its source row is simply gone); it names the rule it held under."""
    live_my_universe(rows=[{"ticker": "CCOI", "kind": "etf", "rule": "etf_aum", "entered_on": date(2026, 10, 1)}])
    con = _con(etfs=[_etf("CCOI", aum=50_000_000.0)])
    rows, changes, _ = _rows(con)
    assert rows == {}
    assert [(c["ticker"], c["change"], c["reason"]) for c in changes] == [
        ("CCOI", "left", "the rules no longer hold (was etf_aum)")]


# ── The exit floors (SP6, avo 22 Nov 2026: 80 M AUM / 8 M dollar volume out, 20 % under the entry floors) ─────────

def test_a_live_fund_that_fell_under_the_entry_floor_but_not_the_exit_floor_stays(live_my_universe):
    """The buffer against churn (151 names in and out in two weeks): a fund in the list leaves only under the exit
    floor. No ``left`` row is written, the live ``entered_on`` stands and the reason says why it stayed.
    Under both exit floors a live fund leaves; a fund the live list does not hold needs the entry floors; a live
    fund with no numbers at all is the volume guard's case (NULL is unknown, not under the floor)."""
    live_my_universe(rows=[{"ticker": "MIDA", "kind": "etf", "rule": "etf_aum", "entered_on": date(2026, 10, 1)},
                           {"ticker": "MIDV", "kind": "etf", "rule": "etf_adv", "entered_on": date(2026, 10, 1)},
                           {"ticker": "LOW", "kind": "etf", "rule": "etf_aum", "entered_on": date(2026, 10, 1)},
                           {"ticker": "SPY", "kind": "etf", "rule": "etf_adv", "adv_usd_20d": 4e10,
                            "entered_on": date(2026, 10, 1)}])
    con = _con(etfs=[_etf("MIDA", aum=90_000_000.0), _etf("MIDV", aum=10_000_000.0, adv=9_000_000.0),
                     _etf("LOW", aum=79_999_999.0, adv=7_999_999.0), _etf("NEW", aum=90_000_000.0, adv=9e6),
                     _etf("SPY"), _etf("GLD", adv=50_000_000.0)])
    rows, changes, issues = _rows(con)
    assert sorted(rows) == ["GLD", "MIDA", "MIDV", "SPY"]
    assert rows["SPY"]["adv_usd_20d"] == 4e10 and not rows["SPY"]["reason"]          # the carried live row
    assert rows["MIDA"]["reason"].startswith("held above the exit floor") and rows["MIDA"]["aum"] == 90_000_000.0
    assert rows["MIDV"]["reason"].startswith("held above the exit floor") and rows["MIDV"]["adv_usd_20d"] == 9e6
    assert (rows["MIDA"]["rule"], rows["MIDV"]["rule"]) == ("etf_aum", "etf_adv")     # the live rule it held under
    assert rows["MIDA"]["entered_on"] == date(2026, 10, 1)
    assert [(c["ticker"], c["change"]) for c in changes] == [("LOW", "left"), ("GLD", "entered")]
    assert [k for k, _, _ in issues] == ["my_universe_etf_volume_lost"]


def test_either_number_at_its_exit_floor_keeps_the_fund(live_my_universe):
    """Like the entry rule: either number is enough, and the floor itself counts (at or over)."""
    live_my_universe(rows=[{"ticker": t, "kind": "etf", "rule": "etf_aum", "entered_on": date(2026, 10, 1)}
                           for t in ("ATAUM", "ATADV")])
    con = _con(etfs=[_etf("ATAUM", aum=80_000_000.0, adv=1.0), _etf("ATADV", aum=1.0, adv=8_000_000.0)])
    rows, _, _ = _rows(con)
    assert sorted(rows) == ["ATADV", "ATAUM"]


# ── Trusts (avo, 23 Nov 2026: "Bence trust lazım", option a) ───────────────────────────────────────────────────

def _etp(*tickers):
    """``security`` etp rows of 1933-Act trusts: each its own CIK, none of them an N-CEN filer."""
    return [_sec(t, "etp", tier="B", cik=str(9000 + i)) for i, t in enumerate(tickers)]


def test_a_commodity_or_crypto_trust_is_kind_trust_on_the_etf_floors():
    """FBEQ is an Alpha Vantage row TickerInside classes commodity, with no etp row of its own: the trust rule never
    saw it, so it is an ETF (review M1, 24 Nov 2026)."""
    con = _con(securities=_etp("GLD", "IBIT", "TINY"),
               etfs=[_etf("GLD", aum=1e11, asset_class="commodity", source="av"),
                     _etf("IBIT", adv=2e9, asset_class="crypto", source="etp"),
                     _etf("SPY", aum=5e11),                                   # a unit trust: no class, an ETF
                     _etf("DBC", aum=1.5e9, series_id="S1", asset_class="commodity"),   # a 40-Act fund
                     _etf("FBEQ", aum=2e8, asset_class="commodity", source="av"),
                     _etf("TINY", aum=1e6, adv=1e5, asset_class="commodity", source="av")])  # under both floors
    rows, _, _ = _rows(con)
    assert {t: r["kind"] for t, r in rows.items()} == {
        "GLD": "trust", "IBIT": "trust", "SPY": "etf", "DBC": "etf", "FBEQ": "etf"}
    assert (rows["GLD"]["rule"], rows["IBIT"]["rule"]) == ("etf_aum", "etf_adv")
    assert my_universe.TRUST in my_universe.FUNDS and my_universe.ETF in my_universe.FUNDS


def test_a_live_etf_that_is_now_a_trust_moves_kind_without_a_left_or_entered_row(live_my_universe):
    live_my_universe(rows=[{"ticker": "GLD", "kind": "etf", "rule": "etf_aum", "entered_on": date(2026, 10, 1)},
                           {"ticker": "IBIT", "kind": "etf", "rule": "etf_adv", "adv_usd_20d": 2e9,
                            "entered_on": date(2026, 10, 1)}])
    con = _con(securities=_etp("GLD", "IBIT"),
               etfs=[_etf("GLD", aum=1e11, adv=5e9, asset_class="commodity", source="av"),   # volume answers
                     _etf("IBIT", asset_class="crypto", source="av")])   # no volume today: held on its live row
    rows, changes, _ = _rows(con)
    assert (rows["GLD"]["kind"], rows["IBIT"]["kind"]) == ("trust", "trust")
    assert rows["GLD"]["entered_on"] == date(2026, 10, 1)
    assert [c for c in changes if c["ticker"] in ("GLD", "IBIT")] == []


# ── One fund, one row; a renamed fund keeps its entry (avo's 2A, 24 Nov 2026) ─────────────────────────────────

def test_two_kept_rows_of_one_series_are_one_row_and_the_twin_leaves_as_the_same_fund(live_my_universe):
    """RPSA (N-CEN) and RSPA (Alpha Vantage) carry one series: the row with a Compustat series stays. With neither
    a gvkey, the SEC fund file's ticker stays. The live RPSA leaves as the same fund, not as "rules no longer hold"."""
    live_my_universe(rows=[{"ticker": t, "kind": "etf", "rule": "etf_aum", "entered_on": date(2026, 11, 5)}
                           for t in ("RPSA", "RSPA")],
                     etfs=[{"ticker": "RPSA", "series_id": "S30"}, {"ticker": "RSPA", "series_id": "S30"}])
    con = _con(etfs=[_etf("RPSA", aum=2e8, series_id="S30"), _etf("RSPA", aum=2e8, series_id="S30", gvkey="0333"),
                     _etf("AAA", aum=2e8, series_id="S31"), _etf("BBB", aum=2e8, series_id="S31")],
               fund_file=["BBB"])
    rows, changes, _ = _rows(con)
    assert sorted(rows) == ["BBB", "RSPA"]
    assert {c["ticker"]: c["reason"] for c in changes if c["change"] == "left"} == {
        "RPSA": "the same fund as RSPA, kept once under it"}


def test_a_renamed_fund_keeps_its_entry_day_and_exit_floor_and_says_renamed(live_my_universe):
    """SPLG -> SPYM: the live list held SPLG on its volume; today the series is on SPYM, whose volume is under the
    entry floor and over the exit floor. SPYM stays on SPLG's floor and entry day, SPLG's vanished etf row is no
    outage to hold, and the two change rows say renamed."""
    live_my_universe(rows=[{"ticker": "SPLG", "kind": "etf", "rule": "etf_adv", "adv_usd_20d": 2e7,
                            "entered_on": date(2026, 11, 5)}],
                     etfs=[{"ticker": "SPLG", "series_id": "S2"}])
    con = _con(etfs=[_etf("SPYM", adv=9e6, series_id="S2", aum=None), _etf("XLK", aum=6e10, adv=1e9)])
    rows, changes, issues = _rows(con)
    assert sorted(rows) == ["SPYM", "XLK"]
    assert (rows["SPYM"]["rule"], rows["SPYM"]["entered_on"]) == ("etf_adv", date(2026, 11, 5))
    got = {(c["ticker"], c["change"]): c["reason"] for c in changes}
    assert got[("SPLG", "left")] == "renamed to SPYM"
    assert got[("SPYM", "entered")].startswith("renamed from SPLG; held above the exit floor")
    assert not [i for i in issues if i[0] == "my_universe_etf_row_gone"]


# ── dead funds (avo, 2 Dec 2026: "Olu fonlar icin de kural ekle") ──────────────────────────────────────────────────

def test_a_fund_with_ncen_aum_only_and_no_recent_bar_is_no_member(monkeypatch):
    """BSCP's shape: a matured fund keeps its last N-CEN AUM for a year, has no Compustat volume and no bar."""
    monkeypatch.setattr(my_universe, "priced_since", lambda tickers, since: (set(), set()))
    rows, _, issues = _rows(_con([], [_etf("BSCP", aum=3.6e9, aum_source="ncen_series")]))
    assert "BSCP" not in rows
    assert [k for k, _, d in issues if k == "my_universe_etf_dead" and "BSCP" in d]


def test_a_fund_with_ncen_aum_only_and_a_recent_bar_stays(monkeypatch):
    """DVAL's shape: no Compustat series, but Yahoo priced it within the window."""
    monkeypatch.setattr(my_universe, "priced_since", lambda tickers, since: ({"DVAL"}, set()))
    rows, _, issues = _rows(_con([], [_etf("DVAL", aum=1.2e9, aum_source="ncen_series")]))
    assert rows["DVAL"]["rule"] == "etf_aum"
    assert not [k for k, _, _ in issues if k == "my_universe_etf_dead"]


def test_no_bar_source_at_all_drops_nothing(monkeypatch):
    """An outage of both bar sources is no evidence that a fund stopped trading."""
    monkeypatch.setattr(my_universe, "priced_since", lambda tickers, since: (set(), set(tickers)))
    rows, _, _ = _rows(_con([], [_etf("BSCP", aum=3.6e9, aum_source="ncen_series")]))
    assert "BSCP" in rows


def test_an_outage_brings_no_dead_fund_back(live_my_universe, monkeypatch):
    live_my_universe(rows=[{"ticker": "DVAL", "kind": "etf", "rule": "etf_aum", "entered_on": date(2026, 8, 1)}])
    monkeypatch.setattr(my_universe, "priced_since", lambda tickers, since: (set(), set(tickers)))
    rows = _rows(_con([], [_etf(t, aum=3.6e9, aum_source="ncen_series") for t in ("BSCP", "DVAL")]))[0]
    assert sorted(rows) == ["DVAL"]


def test_a_fund_with_a_compustat_volume_or_its_own_shares_aum_is_never_asked(monkeypatch):
    asked = []
    monkeypatch.setattr(my_universe, "priced_since", lambda tickers, since: asked.extend(tickers) or (set(), set()))
    rows, _, _ = _rows(_con([], [_etf("SPY", aum=6e11, aum_source="shares_x_close"),
                                 _etf("XLK", aum=6e10, adv=5e8, aum_source="ncen_series")]))
    assert {"SPY", "XLK"} <= set(rows) and asked == []


def test_priced_since_reads_the_alpaca_and_yahoo_bars_on_or_after_the_day():
    """The real Parquet read the four tests above stub: an old bar is no sign of life, a recent one is."""
    root = base.parquet_root()
    con = duckdb.connect()
    try:
        for sub, rows in (("alpaca/bars/date=2026-11-01", [("AOLD", "2026-11-01")]),
                          ("alpaca/bars/date=2026-12-10", [("ANEW", "2026-12-10")]),
                          ("yfinance/bars/ticker=YOLD", [("YOLD", "2026-11-01")]),
                          ("yfinance/bars/ticker=YNEW", [("YNEW", "2026-11-01"), ("YNEW", "2026-12-10")])):
            d = root / sub
            d.mkdir(parents=True)
            values = ", ".join(f"('{t}', DATE '{day}', {0 if t == 'YNEW' else 100})" for t, day in rows)
            con.execute(f"COPY (SELECT * FROM (VALUES {values}) v(ticker, session_date, volume)) "
                        f"TO '{d / 'part-0.parquet'}' (FORMAT PARQUET)")
    finally:
        con.close()
    got = my_universe.priced_since(["aold", "ANEW", "YOLD", "YNEW", "ZZZ"], date(2026, 12, 1))
    assert got == ({"ANEW", "YNEW"}, set())
    # ``traded``: Yahoo's day without a volume is a price and no trade (SVA, 20 Nov 2026)
    assert my_universe.priced_since(["ANEW", "YNEW"], date(2026, 12, 1), traded=True) == ({"ANEW"}, set())
    assert my_universe.priced_since(["ZZZ"], date(2026, 12, 10)) == (set(), set())
    # Alpaca's files are only old: an outage, not a silence of every name (outside read of PR 3331, point 1)
    assert my_universe.priced_since(["ANEW", "ZZZ"], date(2026, 12, 11)) == (set(), {"ANEW", "ZZZ"})
    # Yahoo's are: it can speak for the few names it holds and for no other (2 Jan 2027: none since 24 December)
    (root / "yfinance/bars/ticker=YNEW/part-0.parquet").unlink()
    for since in (date(2026, 12, 1), date(2026, 11, 1)):        # also when the day it stopped is after ``since``
        got = my_universe.priced_since(["YOLD", "ANEW", "ZZZ"], since, traded=True)
        assert got == (({"ANEW"}, {"YOLD"}) if since.month == 12 else ({"ANEW", "YOLD"}, set()))
    con = duckdb.connect()
    con.execute("COPY (SELECT 'QUIET' AS ticker, DATE '2026-11-01' AS session_date, 0 AS volume) TO "
                f"'{root / 'yfinance/bars/ticker=YOLD/part-0.parquet'}' (FORMAT PARQUET)")
    con.close()
    assert my_universe.priced_since(["YOLD", "ZZZ"], date(2026, 11, 1), traded=True) == (set(), {"YOLD"})
    (root / "yfinance/bars/ticker=YOLD/part-0.parquet").unlink()
    assert my_universe.priced_since(["YOLD"], date(2026, 12, 1)) == (set(), set())
    for f in (root / "alpaca/bars").glob("date=*/part-0.parquet"):
        f.unlink()
    assert my_universe.priced_since(["YOLD"], date(2026, 12, 1)) == (set(), {"YOLD"})       # no source at all


# ── stocks that do not trade (#3009, #3320) ─────────────────────────────────────────────────────────────────────────

def _entered(ticker, day):
    return {"ticker": ticker, "kind": "stock", "change": "entered", "reason": "stock", "as_of": day, "run_id": "old"}


def _live_stock(ticker, day):
    return {"ticker": ticker, "kind": "stock", "rule": "stock", "entered_on": day}


def _bars(monkeypatch, *tickers):
    """The tickers Alpaca or Yahoo has a trade of, whatever the day; the list that is returned holds what was asked."""
    asked = []

    def priced_since(wanted, since, traded=False):
        assert traded                                             # a price without a volume is no trade
        asked.append((sorted(wanted), since))
        return set(tickers) & set(wanted), set()
    monkeypatch.setattr(my_universe, "priced_since", priced_since)
    return asked


#: MSFT's 60 sessions (one a calendar day here) up to 2 Nov 2026: the newest 60 begin on 4 Sep, the newest 5 on 29 Oct.
_NEWEST, _FIRST_60, _FIRST_5 = date(2026, 11, 2), date(2026, 9, 4), date(2026, 10, 29)
_MARKET = series("000001", "01", "MSFT", 60, 1e6)


def _halted(gvkey, tic, last_trade, days=3):
    """A stock Compustat goes on pricing every day after its last trade, without a volume (OST's shape)."""
    quiet = [{**r, "cshtrd": v} for v, rows in ((None, series(gvkey, "01", tic, 2, 1e6)),
                                               (0.0, series(gvkey, "01", tic, 2, 1e6, last=date(2026, 10, 31))))
             for r in rows]
    return quiet + series(gvkey, "01", tic, days, 1e6, last=last_trade)


def _form(cik, form, day):
    folder = base.parquet_root() / "sec" / "filings" / f"cik={cik}"
    folder.mkdir(parents=True)
    with duckdb.connect() as con:
        con.execute(f"COPY (SELECT '{form}' AS form, DATE '{day}' AS filing_date) "
                    f"TO '{folder / 'filings.parquet'}' (FORMAT PARQUET)")


def test_a_stock_that_has_not_traded_yet_leaves_after_45_days(live_my_universe, monkeypatch):
    """RZRA's shape: registered and listed by Compustat, not trading. LINK trades by its Compustat security, TICK by the
    ticker of a row with no link, BARS by Alpaca or Yahoo only; YOUNG has 45 days to get its first trade."""
    old, young = date(2026, 9, 20), date(2026, 9, 21)
    names = {"RZRA": old, "LINK": old, "TICK": old, "BARS": old, "YOUNG": young}
    live_my_universe(rows=[_live_stock(t, d) for t, d in names.items()],
                     changes=[_entered(t, d) for t, d in names.items()])
    put_secd(_MARKET + series("000003", "01", "WASLINK", 3, 1e6) + series("000002", "01", "TICK", 3, 1e6))
    asked = _bars(monkeypatch, "BARS")
    rows, changes, issues = _rows(_con([_sec("RZRA", gvkey="000009", iid="01"), _sec("LINK", gvkey="000003", iid="01"),
                                        _sec("TICK"), _sec("BARS"), _sec("YOUNG"), _sec("NEW")]))
    assert sorted(rows) == ["BARS", "LINK", "NEW", "TICK", "YOUNG"]
    assert asked == [(["BARS", "RZRA"], _FIRST_60)]
    assert [(c["ticker"], c["change"], c["reason"][:23]) for c in changes if c["run_id"] != "old"] == [
        ("RZRA", "left", "no trade in 60 sessions"), ("NEW", "entered", "tier A, common")]
    assert [d for k, _, d in issues if k == "my_universe_stock_unpriced" and "RZRA" in d and "BARS" not in d]


def test_a_stock_without_a_trade_in_60_sessions_leaves_and_comes_back_with_its_first_trade(live_my_universe, monkeypatch):
    """#3320, avo 29 Dec 2026 "Tamam cikar" (SVA, OST, UCFI, EFTY, PC, MAGH, HCHL): a day Compustat prices without a
    volume is no trade. EDGE traded on the 60th newest session and stays."""
    first = date(2026, 8, 1)
    live_my_universe(rows=[_live_stock(t, first) for t in ("MSFT", "OST", "EDGE")],
                     changes=[_entered(t, first) for t in ("MSFT", "OST", "EDGE")])
    _bars(monkeypatch)
    put_secd(_MARKET + _halted("000002", "OST", date(2026, 9, 3)) + _halted("000003", "EDGE", _FIRST_60, days=1))
    con = _con([_sec("MSFT"), _sec("OST", gvkey="000002", iid="01"), _sec("EDGE", gvkey="000003", iid="01")])
    assert sorted(_rows(con)[0]) == ["EDGE", "MSFT"]
    # the next day it is no live row any more: it stays out, until Compustat has a trade of it
    live_my_universe(rows=[_live_stock(t, first) for t in ("MSFT", "EDGE")], changes=[
        *[_entered(t, first) for t in ("MSFT", "OST", "EDGE")],
        {**_entered("OST", date(2026, 11, 3)), "change": "left"}])
    assert sorted(_rows(con)[0]) == ["EDGE", "MSFT"]
    put_secd(_MARKET + series("000002", "01", "OST", 1, 1e6) + _halted("000003", "EDGE", _FIRST_60, days=1))
    assert sorted(_rows(con)[0]) == ["EDGE", "MSFT", "OST"]


def test_with_a_form_25_five_sessions_without_a_trade_are_enough(live_my_universe, monkeypatch):
    """VRNS left the exchange; BRAG traded on for days after its form. AAPL's form is for a note, and it trades; HALT is
    silent as long as VRNS without a form; LATE traded on the fifth newest session; PAST's form is long over; YOUNG
    entered this week; FEED trades in Yahoo's file."""
    first, last = date(2026, 8, 1), date(2026, 10, 28)
    names = {t: f"{i:06d}" for i, t in enumerate(
        ("VRNS", "BRAG", "AAPL", "HALT", "LATE", "PAST", "YOUNG", "FEED"), start=11)}
    for t, form, day in (("VRNS", "25-NSE", "2026-10-29"), ("BRAG", "25", "2026-08-10"), ("AAPL", "25-NSE", "2026-10-20"),
                         ("HALT", "8-K", "2026-10-29"), ("LATE", "25-NSE", "2026-10-29"), ("PAST", "25", "2026-08-01"),
                         ("YOUNG", "25-NSE", "2026-10-29"), ("FEED", "25-NSE", "2026-10-29")):
        _form(int(names[t]), form, day)
    live_my_universe(rows=[_live_stock(t, date(2026, 10, 30) if t == "YOUNG" else first) for t in names])
    _bars(monkeypatch, "FEED")
    put_secd(_MARKET + [r for t, g in names.items() for r in _halted(
        g, t, {"AAPL": _NEWEST, "LATE": _FIRST_5}.get(t, last), days=1) if t != "AAPL" or r["cshtrd"]])
    rows, changes, _ = _rows(_con([_sec(t, gvkey=g, iid="01", cik=g) for t, g in names.items()]))
    assert sorted(rows) == ["AAPL", "FEED", "HALT", "LATE", "PAST", "YOUNG"]
    assert {c["ticker"]: c["reason"] for c in changes} == {
        t: "Form 25 filed, no trade in 5 sessions" for t in ("BRAG", "VRNS")}


def test_a_filing_list_that_cannot_be_read_is_no_form_25(live_my_universe, monkeypatch):
    folder = base.parquet_root() / "sec" / "filings" / "cik=11"
    folder.mkdir(parents=True)
    (folder / "filings.parquet").write_text("not parquet")
    _form(12, "25-NSE", "2026-10-29")
    live_my_universe(rows=[_live_stock(t, date(2026, 8, 1)) for t in ("VRNS", "SMTI")])
    _bars(monkeypatch)
    put_secd(_MARKET + [r for g, t in (("000011", "VRNS"), ("000012", "SMTI"))
                        for r in _halted(g, t, date(2026, 10, 28))])
    assert sorted(_rows(_con([_sec("VRNS", gvkey="000011", iid="01", cik="11"),
                              _sec("SMTI", gvkey="000012", iid="01", cik="12")]))[0]) == ["VRNS"]


def test_a_missing_price_source_drops_no_stock(live_my_universe, monkeypatch):
    live_my_universe(rows=[_live_stock("RZRA", date(2026, 9, 1))])
    con, out = _con([_sec("RZRA")]), False
    monkeypatch.setattr(my_universe, "priced_since", lambda tickers, since, traded=False: (
        set(), set(tickers) if out else set()))
    assert "RZRA" in _rows(con)[0]                              # no Compustat file
    put_secd(_MARKET[:59])
    assert "RZRA" in _rows(con)[0]                              # one that holds fewer than 60 sessions
    put_secd(_MARKET)
    assert "RZRA" not in _rows(con)[0]                          # both there, and neither has a trade
    out = True
    assert "RZRA" in _rows(con)[0]                              # no bar source at all


def test_many_silent_stocks_at_once_are_a_short_price_file_not_halted_companies(live_my_universe, monkeypatch):
    """The outside read of #3108: Compustat's year file is there but short, and Alpaca and Yahoo have few stocks."""
    names = [f"S{i:02d}" for i in range(my_universe.MAX_UNPRICED + 1)]
    live_my_universe(rows=[_live_stock(t, date(2026, 9, 1)) for t in names], changes=[
        _entered("GONE", date(2026, 9, 1)), {**_entered("GONE", date(2026, 10, 20)), "change": "left"}])
    put_secd(_MARKET)
    _bars(monkeypatch)
    rows, _, issues = _rows(_con([_sec(t) for t in [*names, "GONE"]]))
    assert sorted(rows) == names                                # GONE left before: it stays out
    assert [d for k, _, d in issues if k == "my_universe_stock_unpriced" and "short" in d]
    assert _rows(_con([_sec(t) for t in names[1:]]))[0] == {}


def test_any_number_of_stocks_that_compustat_prices_without_a_trade_may_leave(live_my_universe, monkeypatch):
    """Outside read of PR 3331, point 4: 21 real ones held each other in the list for good. Compustat's own rows without a
    volume say that the stock is silent and the file is not short. One it has no row of is still counted for the guard."""
    names = [f"S{i:02d}" for i in range(my_universe.MAX_UNPRICED + 1)]
    live_my_universe(rows=[_live_stock(t, date(2026, 8, 1)) for t in [*names, "NOROW"]])
    _bars(monkeypatch)
    put_secd(_MARKET + [r for i, t in enumerate(names) for r in _halted(f"1{i:05d}", t, date(2026, 9, 3), days=1)])
    rows, _, issues = _rows(_con([_sec(t) for t in [*names, "NOROW"]]))
    assert rows == {} and not [d for _, key, d in issues if key == "short_file"]


def test_many_stocks_that_would_leave_by_a_form_25_at_once_are_still_a_short_file(live_my_universe, monkeypatch):
    """Five sessions of prices without volumes may be Compustat's gap: 59 of 66 members with a Form 25 traded on."""
    names = [f"S{i:02d}" for i in range(my_universe.MAX_UNPRICED + 1)]
    for i in range(len(names)):
        _form(100 + i, "25-NSE", "2026-10-20")
    live_my_universe(rows=[_live_stock(t, date(2026, 8, 1)) for t in names])
    _bars(monkeypatch)
    put_secd(_MARKET + [r for i, t in enumerate(names) for r in _halted(f"1{i:05d}", t, date(2026, 10, 28), days=1)])
    rows, _, issues = _rows(_con([_sec(t, gvkey=f"1{i:05d}", iid="01", cik=str(100 + i)) for i, t in enumerate(names)]))
    assert sorted(rows) == names and [d for _, key, d in issues if key == "short_file"]


def test_a_session_that_is_only_half_loaded_is_no_session(live_my_universe, monkeypatch):
    """Point 1: five days on which Compustat has one stock of ten do not make the other nine silent for five sessions."""
    market = [r for i in range(9) for r in series(f"2{i:05d}", "01", f"M{i}", 60, 1e6, last=date(2026, 10, 28))]
    for t, cik in (("VRNS", 11), ("GONE", 12)):
        _form(cik, "25-NSE", "2026-10-20")
    live_my_universe(rows=[_live_stock(t, date(2026, 8, 1)) for t in ("VRNS", "GONE")])
    _bars(monkeypatch)
    put_secd(market + series("000001", "01", "MSFT", 70, 1e6)
             + series("000011", "01", "VRNS", 1, 1e6, last=date(2026, 10, 28))
             + series("000012", "01", "GONE", 1, 1e6, last=date(2026, 10, 23)))
    con = _con([_sec("VRNS", gvkey="000011", iid="01", cik="11"), _sec("GONE", gvkey="000012", iid="01", cik="12")])
    assert sorted(_rows(con)[0]) == ["VRNS"]                    # GONE: silent on the five whole days, 24 to 28 October


def test_a_stock_that_left_by_its_form_25_stays_out_when_the_form_is_old(live_my_universe, monkeypatch):
    """Point 5: the form falls out of the window before 60 silent sessions are full, and the stock came back untraded. An
    outage of every file does not bring it back either. Its next trade does."""
    first = date(2026, 6, 1)
    _form(11, "25-NSE", "2026-07-01")
    live_my_universe(rows=[_live_stock("MSFT", first)], changes=[_entered("MSFT", first), _entered("OLDF", first), {
        **_entered("OLDF", date(2026, 10, 5)), "change": "left", "reason": "Form 25 filed, no trade in 5 sessions"}])
    _bars(monkeypatch)
    con = _con([_sec("MSFT"), _sec("OLDF", gvkey="000011", iid="01", cik="11")])
    assert sorted(_rows(con)[0]) == ["MSFT"]                    # no Compustat file at all
    put_secd(_MARKET + series("000011", "01", "OLDF", 1, 1e6, last=date(2026, 9, 20)))
    assert sorted(_rows(con)[0]) == ["MSFT"]
    asked = _bars(monkeypatch, "OLDF")                          # on the watch list: Yahoo is still asked
    assert sorted(_rows(con)[0]) == ["MSFT", "OLDF"] and asked[0] == (["OLDF"], date(2026, 10, 5))
    _bars(monkeypatch)
    put_secd(_MARKET + series("000011", "01", "OLDF", 1, 1e6, last=date(2026, 10, 30)))
    assert sorted(_rows(con)[0]) == ["MSFT", "OLDF"]


def test_a_new_company_on_an_old_ticker_has_its_own_45_days(live_my_universe, monkeypatch):
    """Point 6: REUS belonged to another company until the summer. SAME has been the same company all along."""
    first = date(2026, 6, 1)
    live_my_universe(rows=[_live_stock("MSFT", first)], changes=[
        r for t in ("REUS", "SAME") for r in (_entered(t, first), {**_entered(t, date(2026, 8, 1)), "change": "left"})])
    _bars(monkeypatch)
    put_secd(_MARKET)
    lists = [{"ticker": t, "cik": cik, "source_as_of": day} for t, cik, day in (
        ("REUS", "1", first), ("REUS", "2", date(2026, 10, 30)), ("SAME", "3", first), ("SAME", "3", date(2026, 10, 30)))]
    rows = _rows(_con([_sec("MSFT"), _sec("REUS", cik="2"), _sec("SAME", cik="3")], sec_lists=lists))[0]
    assert sorted(rows) == ["MSFT", "REUS"]


# ── The stock filter flag (UV02, RC-public #2191) ───────────────────────────────────────────────────────────────

_FLT = my_universe.StockFilter(cap_floor=50e6, adv_floor=1e6, cap_exit_floor=40e6, adv_exit_floor=0.8e6)
_DAY = date(2026, 12, 11)


def _flagged(con, numbers, **kw):
    kw.setdefault("stock_filter", _FLT)
    return _rows(con, numbers=numbers, **kw)[0]


def _was_stock(ticker, passes):
    was = {c: None for c, _ in my_universe.SCHEMA}
    was.update(ticker=ticker, kind="stock", rule="stock", reason="tier A, common", entered_on=date(2026, 11, 1),
               stock_filter_pass=passes)
    return was


def test_the_rules_file_holds_avos_floors_and_they_are_no_membership_input():
    f = my_universe.load_stock_filter()
    assert (f.cap_floor, f.adv_floor, f.cap_exit_floor, f.adv_exit_floor) == (50e6, 1e6, 40e6, 0.8e6)
    assert "filter" not in my_universe.Rules.__dataclass_fields__


@pytest.mark.parametrize("key", ["cap_floor_usd", "adv_usd_20d_floor", "cap_exit_floor_usd", "adv_usd_20d_exit_floor"])
def test_a_filter_floor_missing_is_refused_rather_than_defaulted(tmp_path, key):
    doc = json.loads(my_universe.RULES_FILE.read_text(encoding="utf-8"))
    del doc["stocks"]["filter"][key]
    path = tmp_path / "rules.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError, match=key):
        my_universe.load_stock_filter(path)


def test_a_stock_passes_on_either_floor_and_one_under_both_fails_but_stays_in_the_list():
    con = _con([_sec("CAP"), _sec("VOL"), _sec("LOW"), _sec("EDGE")])
    rows = _flagged(con, ({"CAP": (50e6, 0.0), "VOL": (1e6, 1e6), "LOW": (49.9e6, 0.99e6),
                           "EDGE": (None, 1e6)}, _DAY))
    assert sorted(rows) == ["CAP", "EDGE", "LOW", "VOL"]                       # a flag, never a membership rule
    assert {t: r["stock_filter_pass"] for t, r in rows.items()} == {
        "CAP": True, "VOL": True, "LOW": False, "EDGE": True}
    assert (rows["LOW"]["stock_cap"], rows["LOW"]["stock_adv_usd_20d"], rows["LOW"]["stock_filter_as_of"]) == (
        49.9e6, 0.99e6, _DAY)


def test_a_missing_number_counts_as_zero_and_is_stored_as_none():
    rows = _flagged(_con([_sec("GONE"), _sec("HALF")]), ({"HALF": (None, 0.5e6)}, _DAY))
    assert rows["GONE"]["stock_filter_pass"] is False and rows["GONE"]["stock_cap"] is None
    assert rows["HALF"]["stock_filter_pass"] is False and rows["HALF"]["stock_adv_usd_20d"] == 0.5e6


def test_a_stock_that_passed_stays_until_both_numbers_are_under_the_exit_floors(live_my_universe):
    live_my_universe([_was_stock("HELD", True), _was_stock("CAPX", True), _was_stock("NEW", False),
                      _was_stock("OUT", True), _was_stock("EDGE", True)])
    con = _con([_sec("HELD"), _sec("CAPX"), _sec("NEW"), _sec("OUT"), _sec("EDGE")])
    rows = _flagged(con, ({"HELD": (45e6, 0.0), "CAPX": (0.0, 0.8e6), "NEW": (45e6, 0.9e6),
                           "OUT": (39.9e6, 0.79e6), "EDGE": (40e6, None)}, _DAY))
    assert {t: r["stock_filter_pass"] for t, r in rows.items()} == {
        "HELD": True, "CAPX": True, "NEW": False, "OUT": False, "EDGE": True}


def test_a_live_list_built_before_the_flag_holds_nobody(live_my_universe):
    from revenuechaser.rcdata import serving
    live_my_universe([_was_stock("OLD", None)])
    con = duckdb.connect(str(serving.live_path("spine")))
    try:                                         # the spine 12 table: no filter columns at all
        for c in my_universe.FILTER_COLUMNS:
            con.execute(f"ALTER TABLE {my_universe.TABLE} DROP COLUMN {c}")
    finally:
        con.close()
    rows = _flagged(_con([_sec("OLD")]), ({"OLD": (45e6, 0.9e6)}, _DAY))
    assert rows["OLD"]["stock_filter_pass"] is False           # the entry rule alone


def test_funds_carry_no_flag():
    con = _con([_sec("MSFT")], [_etf("SPY", aum=500e9), _etf("TINY", adv=20e6)])
    rows = _flagged(con, ({"MSFT": (3e12, 1e10)}, _DAY))
    for t in ("SPY", "TINY"):
        assert rows[t]["kind"] == "etf"
        assert all(rows[t][c] is None for c in my_universe.FILTER_COLUMNS)


def test_with_no_prices_numbers_every_stock_keeps_its_live_flag_and_a_new_one_has_none(live_my_universe):
    was = _was_stock("KEEP", False)
    was.update(stock_cap=10e6, stock_adv_usd_20d=0.1e6, stock_filter_as_of=date(2026, 12, 10))
    live_my_universe([was, _was_stock("HOLD", True)])
    rows = _flagged(_con([_sec("KEEP"), _sec("FRESH"), _sec("HOLD")]), None)
    assert rows["HOLD"]["stock_filter_pass"] is True
    assert (rows["KEEP"]["stock_filter_pass"], rows["KEEP"]["stock_cap"], rows["KEEP"]["stock_filter_as_of"]) == (
        False, 10e6, date(2026, 12, 10))
    assert all(rows["FRESH"][c] is None for c in my_universe.FILTER_COLUMNS)


@pytest.fixture
def live_prices():
    """Write a live ``prices.duckdb`` with the three tables :func:`my_universe.stock_numbers` reads."""
    def write(symbols=(), bars=(), caps=(), skip=()):
        from revenuechaser.rcdata import serving
        path = serving.live_path("prices")
        path.parent.mkdir(parents=True, exist_ok=True)
        con = duckdb.connect(str(path))
        try:
            tables = {"security_symbol": ("security_id TEXT, symbol TEXT, valid_to DATE", symbols),
                      "price_bar_daily": ("security_id TEXT, session_date DATE, close DOUBLE, volume DOUBLE", bars),
                      "market_cap_daily": ("security_id TEXT, session_date DATE, issuer_market_cap DOUBLE", caps)}
            for name, (cols, rows) in tables.items():
                if name in skip:
                    continue
                con.execute(f"CREATE TABLE {name} ({cols})")
                if rows:
                    con.executemany(f"INSERT INTO {name} VALUES ({', '.join('?' * len(rows[0]))})", list(rows))
        finally:
            con.close()
    return write


def _sessions(sid, n, last=_DAY, close=10.0, volume=200_000.0):
    from datetime import timedelta
    return [(sid, last - timedelta(days=i), close, volume) for i in range(n)]


def test_stock_numbers_read_the_boards_numbers_from_the_live_prices_file(live_prices):
    from datetime import timedelta
    live_prices(symbols=[("s:AAA", "AAA", None), ("s:OLD", "AAA", None), ("s:BBB", "BBB", None),
                         ("s:CCC", "CCC", None), ("s:GONE", "DDD", date(2026, 1, 1))],
                bars=_sessions("s:AAA", 20) + _sessions("s:AAA", 5, last=_DAY - timedelta(days=20), volume=9e9)
                     + [("index:SPX", _DAY + timedelta(days=3), 6000.0, None)] + _sessions("s:OLD", 25, last=_DAY - timedelta(days=30), volume=1e9)
                     + _sessions("s:BBB", 19) + _sessions("s:CCC", 20, last=_DAY - timedelta(days=15)),
                caps=[("s:AAA", _DAY, 60e6), ("s:AAA", _DAY - timedelta(days=1), 1.0),
                      ("s:BBB", _DAY - timedelta(days=15), 70e6), ("s:CCC", _DAY - timedelta(days=15), 80e6)])
    got, newest = my_universe.stock_numbers(["AAA", "BBB", "CCC", "DDD"])
    assert newest == _DAY
    assert got["AAA"] == (60e6, 2e6)            # the current symbol with the newer bar; its newest cap; newest 20
    assert got["BBB"] == (None, None)            # a cap older than 14 days and only 19 sessions: no numbers
    assert got["CCC"] == (None, None)            # newest bar 15 days before the file's newest session
    assert "DDD" not in got                      # a closed symbol is not the ticker's security


def test_stock_numbers_is_none_without_a_prices_file_or_a_table(live_prices):
    assert my_universe.stock_numbers(["AAA"]) is None
    live_prices(skip=("market_cap_daily",))
    assert my_universe.stock_numbers(["AAA"]) is None


def test_a_prices_file_that_cannot_be_read_is_an_outage_not_a_failed_build(live_prices):
    from revenuechaser.rcdata import serving
    live_prices(skip=("market_cap_daily",))
    con = duckdb.connect(str(serving.live_path("prices")))
    try:                                         # a table under the right name with the wrong columns
        con.execute("CREATE TABLE market_cap_daily (security_id TEXT, session_date DATE)")
        con.execute("INSERT INTO price_bar_daily VALUES ('s:A', DATE '2026-12-11', 1.0, 1.0)")
    finally:
        con.close()
    assert my_universe.stock_numbers(["AAA"]) is None
    ctx = _ctx()
    rows, _, _ = my_universe.rows(ctx, _con([_sec("AAA")]), listed={}, stock_filter=_FLT)
    assert rows[0]["stock_filter_pass"] is None and any("stock filter" in n for n in ctx.notes)


def test_the_build_reads_the_live_prices_file_by_default(live_prices):
    live_prices(symbols=[("s:BIG", "BIG", None), ("s:SML", "SML", None)],
                bars=_sessions("s:BIG", 20) + _sessions("s:SML", 20, volume=1_000.0),
                caps=[("s:BIG", _DAY, 2e9), ("s:SML", _DAY, 5e6)])
    rows = _rows(_con([_sec("BIG"), _sec("SML")]))[0]
    assert (rows["BIG"]["stock_filter_pass"], rows["SML"]["stock_filter_pass"]) == (True, False)
    assert rows["SML"]["stock_filter_as_of"] == _DAY
