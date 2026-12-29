"""#446 steps 3 and 4: ``prices`` builds on a copy of the live file and reloads only what changed.

The main proof is metamorphic, as for ``fundamentals`` (``test_fund_incremental``): whatever changed in Parquet or in
the spine, the build on the live copy must serve exactly what a whole build of the same tree serves, table by table
and view by view, and leave the same build issues open (``_same_as_whole``). The one table it does not rebuild is the
WRDS difference report, which a build on the live copy keeps as it was (``incremental.KEPT``).

The fixture is ``test_prices_wrds``'s, through ``prices_incremental_world`` (#1153): AAPL (``001690:01``) with a
2-for-1 split ex 4 Jun 2025 and Compustat bars to 27 Oct 2026, a delisted OLDCO (``099999:01``, 2024) the spine does
not hold, Alpaca's bars and a dividend in October. The share classes, the aliases and the forced whole builds are
``test_prices_incremental_classes.py``.
"""

from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.rcdata import serving
from revenuechaser.rcdata.build import base, dirty
from revenuechaser.rcdata.build.prices import stage, wrds_history
from revenuechaser.rcdata.build.prices import serving as prices_serving

from .prices_incremental_world import (
    AAPL, OLDCO, SPINE, _aapl_day, _clock, _note, _open_issues, _q, _report, _respine, _same_as_whole, _secd_rows, _serve,
    _snapshot, _write_secd, env, fake, live
)  # noqa: F401 (the shared world: its helpers, and every fixture a test's own fixtures ask for -- `env` is
#  autouse and runs only where it is in the namespace, `fake` is what `live` is built on)


def _shrunk_build(where: str):
    """A build connection whose ``price_bar_daily`` is the live file's without the rows ``where`` names."""
    import duckdb
    con = duckdb.connect()
    con.execute(f"ATTACH '{serving.live_path('prices')}' AS l (READ_ONLY)")
    con.execute(f"CREATE TABLE price_bar_daily AS SELECT * FROM l.price_bar_daily WHERE NOT ({where})")
    con.execute("DETACH l")
    con.execute("CREATE TABLE _gvkey_alias (gid TEXT, security_id TEXT)")
    con.execute("CREATE TABLE stg_spine (security_id TEXT, cik TEXT, ticker TEXT, composite_figi TEXT)")  # re-key rules
    return con


GONE = "099000:01"
JOINED = "099001:01"


def test_nothing_changed_serves_the_same_file(live, monkeypatch):
    before = _snapshot()
    report = _report()
    row = _serve()
    assert "0 Parquet file(s) changed" in _note(row), _note(row)
    assert _snapshot() == before and _report() == report
    _same_as_whole(monkeypatch, row)


def test_a_new_compustat_day_is_added(live, monkeypatch):
    day = date(2026, 10, 28)
    _write_secd(2026, _secd_rows(2026) + [_aapl_day(day, 203.0)])
    _clock(day)
    row = _serve()
    assert [r["close"] for r in _q("SELECT close FROM price_bar_daily WHERE security_id = ? AND session_date = ?",
                                   [AAPL, day])] == [203.0]
    assert "rebuilt from 2026-" in _note(row) and "0 securities whole" in _note(row), _note(row)
    _same_as_whole(monkeypatch, row)


def test_a_split_that_goes_ex_today_restates_the_factors_and_the_caps(live, monkeypatch):
    day = date(2026, 10, 28)
    rows = [{**r, "ajexdi": 2.0} if r["gvkey"] == "001690" else r for r in _secd_rows(2026)]
    _write_secd(2026, rows + [_aapl_day(day, 101.0, ajexdi=1.0, cshoc=30e9)])
    _clock(day)
    row = _serve()
    assert _q("SELECT 1 FROM corporate_action WHERE security_id = ? AND ex_date = ? AND action = 'split'",
              [AAPL, day])
    _same_as_whole(monkeypatch, row)


def test_an_older_year_rewritten_by_a_refresh_is_reloaded(live, monkeypatch):
    rows = _secd_rows(2025)
    rows = [{**r, "prccd": r["prccd"] + 1.0} if r["datadate"] == date(2025, 6, 3) else r for r in rows]
    _write_secd(2025, rows)
    row = _serve()
    assert _q("SELECT close FROM price_bar_daily WHERE security_id = ? AND session_date = '2025-06-03'",
              [AAPL])[0]["close"] == 203.0
    _same_as_whole(monkeypatch, row)


def test_a_name_that_joins_the_universe_gets_its_whole_history(live, monkeypatch):
    """OLDCO's bars are from 2024, long before anything changed in Parquet: only the spine says it joined."""
    _respine(SPINE + [{"ticker": "OLD-A", "cik": "5550001", "name": "OLD CO", "exchange": "NYSE", "tier": "A",
                          "security_type": "common", "gvkey": "099999", "iid": "01", "composite_figi": None,
                          "cusip": "680000101"}])
    row = _serve()
    assert len(_q("SELECT 1 FROM price_bar_daily WHERE security_id = ?", [OLDCO])) == 2
    _same_as_whole(monkeypatch, row)


def test_a_name_that_leaves_the_universe_keeps_its_bars(live, monkeypatch):
    """avo's rule (DECISIONS S18): the store is never narrowed. #1079 dropped 20 securities when names left
    ``my_universe``; a name that leaves keeps every bar it had, with no ``allow_shrink``, whole build or not."""
    before = _q("SELECT * FROM price_bar_daily WHERE security_id = ? ORDER BY session_date", [AAPL])
    assert before
    _respine([r for r in SPINE if r["ticker"] != "AAPL"])
    row = _serve()
    assert "built on the live file" in _note(row), _note(row)
    assert " 0 ids the live file serves outside it kept" not in _note(row), _note(row)
    assert _q("SELECT * FROM price_bar_daily WHERE security_id = ? ORDER BY session_date", [AAPL]) == before
    got = _snapshot()
    monkeypatch.setenv(dirty.WHOLE_ENV, "1")
    assert _serve()["result"] != "failed"
    assert _snapshot() == got


def test_a_stored_name_the_spine_no_longer_links_to_compustat_keeps_getting_its_bars(live, monkeypatch):
    """25 Dec 2026: SLTE, CSTE and LVWR lost their spine ``gvkey`` and left the universe on one day. Their CUSIP then led
    their Compustat series to the spine's ``figi:`` id, which no build stores: a whole build carried the stored bars
    over without a new one, and the next build on the live copy lost their 2026 and was refused."""
    _respine([{**r, "gvkey": None, "iid": None, "tier": "C"} if r["ticker"] == "AAPL" else r for r in SPINE])
    before = _q("SELECT count(*) AS n FROM price_bar_daily WHERE security_id = ?", [AAPL])[0]["n"]
    rows = _secd_rows(2026)
    for more, close in ((1, 203.0), (2, 204.0)):
        day = date(2026, 10, 27 + more)
        rows = rows + [_aapl_day(day, close)]
        _write_secd(2026, rows)
        _clock(day)
        row = _serve()
        assert row["result"] != "failed" and "built on the live file" in _note(row), row
        assert _q("SELECT count(*) AS n, max(session_date) AS last FROM price_bar_daily WHERE security_id = ?",
                  [AAPL]) == [{"n": before + more, "last": day}]
    _same_as_whole(monkeypatch, row)


@pytest.mark.parametrize("where", [f"security_id = '{AAPL}' AND session_date = (SELECT min(session_date) "
                                   f"FROM l.price_bar_daily WHERE security_id = '{AAPL}')"],
                         ids=["one row"])
def test_the_build_refuses_to_lose_a_security_or_a_row_unless_asked(live, where):
    """#1079's 20 lost securities were 0.13 % of the rows, under the swap's 1 % guard: this one counts rows. A whole
    security no source returns is carried over instead (``test_a_security_no_source_returns_keeps_its_stored_bars``)."""
    con = _shrunk_build(where)
    try:
        with pytest.raises(ValueError, match="price_bar_daily would lose"):
            prices_serving._refuse_shrink(base.RunContext(run_id="t", dataset=prices_serving.NAME), con)
        prices_serving._refuse_shrink(base.RunContext(run_id="t", dataset=prices_serving.NAME, allow_shrink=True),
                                      con)
    finally:
        con.close()


def test_a_security_no_source_returns_keeps_its_stored_bars(live):
    """19 Nov 2026: the whole build after #1089 found no bar of VBNK, KPTI, KNRXF and PLCE in any source (gone from
    Compustat's and Alpaca's files); their stored bars are carried over from the live file, not lost."""
    want = sorted(tuple(r.values()) for r in _q("SELECT * FROM price_bar_daily WHERE security_id = ?", [AAPL]))
    assert want
    con = _shrunk_build(f"security_id = '{AAPL}'")
    try:
        ctx = base.RunContext(run_id="t", dataset=prices_serving.NAME)
        prices_serving._refuse_shrink(ctx, con)
        got = sorted(con.execute("SELECT * FROM price_bar_daily WHERE security_id = ?", [AAPL]).fetchall())
        assert got == want
        assert any(AAPL in n and "kept with their" in n for n in ctx.notes), ctx.notes
    finally:
        con.close()


def test_a_carried_security_swaps_through_with_its_bars(live, monkeypatch):
    """The 19 Nov 2026 whole build carried the 4 securities no source returns a bar for, and the swap then refused
    the file over exactly those rows: ``price_bar_daily has 30905400 rows, expected 30893210``, the 12,190 carried
    bars, because the expected count was taken before the carry. The build names its own count after the carry."""
    import duckdb
    con = duckdb.connect(str(serving.live_path("prices")))
    try:
        con.execute(f"INSERT INTO price_bar_daily BY NAME SELECT * REPLACE ('{GONE}' AS security_id) "
                    "FROM price_bar_daily WHERE security_id = ?", [AAPL])
        carried = con.execute("SELECT count(*) FROM price_bar_daily WHERE security_id = ?", [GONE]).fetchone()[0]
    finally:
        con.close()
    assert carried
    monkeypatch.setenv(dirty.WHOLE_ENV, "1")
    row = _serve()
    assert "built whole" in _note(row), _note(row)
    assert "kept with their" in _note(row), _note(row)
    assert len(_q("SELECT 1 FROM price_bar_daily WHERE security_id = ?", [GONE])) == carried


@pytest.mark.parametrize("back", [False, True])            # over the counter since, or listed again (HTOEU)
def test_days_a_newer_exchange_history_calls_over_the_counter_keep_their_stored_bars(live, monkeypatch, back):
    """25 Dec 2026: the first name snapshot in a month said 26 stocks had left the exchange weeks before. The build left
    out their served days since then and refused itself, every day. The stored bars stay; a new day is added only when
    it is listed."""
    from revenuechaser.rcdata.build.spine import wrds as spine_wrds
    bars = "SELECT * FROM price_bar_daily WHERE security_id = ? ORDER BY session_date"
    before = _q(bars, [AAPL])
    days = [r["session_date"] for r in before]
    assert len(days) > prices_serving.PER_ID_SHRINK_BARS + 2
    period = {"gvkey": "001690", "iid": "01", "item": "EXCHG", "source_as_of": date(2026, 10, 27), "fetched_at": 1.0,
              "run_id": "s", "effthru": None}
    stage.write_rows([{**period, "itemvalue": "14", "efffrom": date(1998, 1, 2), "effthru": days[0]},
                      {**period, "itemvalue": "19", "efffrom": days[1], "effthru": days[-2] if back else None}]
                     + ([{**period, "itemvalue": "14", "efffrom": days[-1]}] if back else []),
                     spine_wrds.IDHIST + spine_wrds.PROVENANCE,
                     spine_wrds.parquet_dir("wrds/sec_idhist") / "snapshot=2026-10-27" / "sec_idhist.parquet")
    row = _serve()
    assert "built whole" in _note(row) and "now calls not listed" in _note(row), _note(row)
    kept = _q(bars, [AAPL])
    assert [(r["session_date"], r["close"]) for r in kept] == [(r["session_date"], r["close"]) for r in before]
    new = date(2026, 10, 28)
    _clock(new)
    _write_secd(2026, _secd_rows(2026) + [_aapl_day(new, 203.0)])
    row = _serve()
    assert [r["session_date"] for r in _q(bars, [AAPL])] == days + ([new] if back else [])
    _same_as_whole(monkeypatch, row)


def test_an_unlisted_day_keeps_only_the_bar_its_own_series_gave(live):
    """A lost bar whose close is not the unlisted day's (a predecessor's line, another series) is still a loss. A stored
    bar stays its own where Yahoo has the day too (SAFX, HCTI: 25 days on 25 Dec 2026)."""
    live_bars = "SELECT * FROM price_bar_daily WHERE security_id = ? ORDER BY session_date"
    want = [tuple(r.values()) for r in _q(live_bars, [AAPL])]
    ctx = base.RunContext(run_id="t", dataset=prices_serving.NAME)
    for off, refused in ((0.0, False), (1.0, True)):
        con = _shrunk_build(f"security_id = '{AAPL}' AND session_date >= '2016-01-01'")
        con.execute("CREATE TEMP TABLE _unlisted_day (security_id TEXT, session_date DATE, close DOUBLE)")
        con.executemany("INSERT INTO _unlisted_day VALUES (?, ?, ?)",
                        [(AAPL, r["session_date"], r["close"] + off) for r in
                         _q("SELECT session_date, close FROM price_bar_daily WHERE security_id = ?", [AAPL])])
        try:
            if refused:
                with pytest.raises(ValueError, match="bars inside 1 securities"):
                    prices_serving._refuse_shrink(ctx, con)
            else:
                con.execute("INSERT INTO price_bar_daily BY NAME SELECT * REPLACE ('yfinance/bars' AS source, "
                            "CAST(NULL AS DOUBLE) AS shares_outstanding, DATE '2026-10-27' AS session_date) "
                            "FROM price_bar_daily WHERE security_id = ? LIMIT 1", [AAPL])
                con.execute("CREATE TEMP TABLE _act AS SELECT * FROM (VALUES (?, DATE '2026-10-27', 'yfinance/bars'), "
                            "(?, DATE '2026-10-27', 'alpaca/corporate_actions')) t (security_id, ex_date, source)",
                            [AAPL, AAPL])
                prices_serving._refuse_shrink(ctx, con)
                assert con.execute(live_bars, [AAPL]).fetchall() == want
                assert con.execute("SELECT source FROM _act").fetchall() == [("alpaca/corporate_actions",)]
        finally:
            con.close()


def test_the_build_lets_the_same_or_more_through(live):
    con = _shrunk_build("false")
    try:
        prices_serving._refuse_shrink(base.RunContext(run_id="t", dataset=prices_serving.NAME), con)
    finally:
        con.close()


def _grown_build(bars: int):
    """A build whose ``price_bar_daily`` is ``bars`` AAPL bars short of the live file and whose **total** is larger
    than the live file's, because a name the live file does not serve joined with a whole AAPL history beside it --
    the shape of the 19 Nov 2026 build: the file was 765,616 rows up and 10 served securities were still short."""
    con = _shrunk_build(f"security_id = '{AAPL}' AND session_date IN (SELECT session_date FROM l.price_bar_daily "
                        f"WHERE security_id = '{AAPL}' ORDER BY session_date LIMIT {bars})")
    con.execute(f"INSERT INTO price_bar_daily BY NAME SELECT * REPLACE ('{JOINED}' AS security_id) "
                "FROM price_bar_daily WHERE security_id = ?", [AAPL])
    live_rows = stage.live_served(con)
    assert con.execute("SELECT count(*) FROM price_bar_daily").fetchone()[0] > sum(live_rows.values())
    assert live_rows[AAPL] > bars
    return con, live_rows


def test_a_served_security_may_not_lose_more_bars_than_the_tolerance_although_the_file_grows(live):
    """#1096: the whole build of 19 Nov 2026 (request #800) grew ``price_bar_daily`` 30,140,389 -> 30,906,005 rows
    and still came out 32 bars short over 10 securities it went on serving, and it swapped in, because the guard
    compared the file total and the swap's own guard compares a table's row count. The rows are compared per security
    id as well: an id more than ``PER_ID_SHRINK_BARS`` bars short of the live file refuses the build, named with its
    counts, and only ``allow_shrink`` lets it through."""
    bars = prices_serving.PER_ID_SHRINK_BARS + 1
    con, live_rows = _grown_build(bars)
    try:
        ctx = base.RunContext(run_id="t", dataset=prices_serving.NAME)
        with pytest.raises(ValueError) as caught:
            prices_serving._refuse_shrink(ctx, con)
        assert f"{AAPL} {live_rows[AAPL]:,} -> {live_rows[AAPL] - bars:,}" in str(caught.value), str(caught.value)
        assert f"{bars} bars inside 1 securities it still serves over the " \
               f"{prices_serving.PER_ID_SHRINK_BARS}-bar" in str(caught.value), str(caught.value)
        prices_serving._refuse_shrink(base.RunContext(run_id="t", dataset=prices_serving.NAME, allow_shrink=True),
                                      con)
    finally:
        con.close()


def test_a_shortfall_within_the_tolerance_is_named_in_the_note_and_not_refused(live):
    """avo's word of 19 Nov 2026: a served security may come out up to ``PER_ID_SHRINK_BARS`` bars short -- what a
    source restating the last days of one name costs -- and the build goes on, with the shortfall and its counts in
    the build note so it is read and not silent."""
    bars = prices_serving.PER_ID_SHRINK_BARS
    con, live_rows = _grown_build(bars)
    try:
        ctx = base.RunContext(run_id="t", dataset=prices_serving.NAME)
        prices_serving._refuse_shrink(ctx, con)
        note = " ".join(ctx.notes)
        assert f"{bars} bars short inside 1 securities" in note, ctx.notes
        assert f"{prices_serving.PER_ID_SHRINK_BARS}-bar tolerance" in note, ctx.notes
        assert f"{AAPL} {live_rows[AAPL]:,} -> {live_rows[AAPL] - bars:,}" in note, ctx.notes
    finally:
        con.close()


def test_a_moved_gvkey_series_is_not_read_as_short(live):
    """The alias path past the per-id check of #1096: a Compustat series that became a served fund's alias loses its
    id and its sessions to the fund, and is moved, not short."""
    import duckdb
    con = duckdb.connect(str(serving.live_path("prices")))
    try:
        con.execute(f"INSERT INTO price_bar_daily BY NAME SELECT * REPLACE ('{GONE}' AS security_id) "
                    "FROM price_bar_daily WHERE security_id = ?", [AAPL])
    finally:
        con.close()
    con = _shrunk_build(f"security_id = '{GONE}'")
    try:
        con.execute("INSERT INTO _gvkey_alias VALUES (?, ?)", [GONE, AAPL])
        ctx = base.RunContext(run_id="t", dataset=prices_serving.NAME)
        prices_serving._refuse_shrink(ctx, con)
        assert not ctx.notes, ctx.notes
    finally:
        con.close()


def test_a_late_cover_restates_the_caps_from_its_day(live, monkeypatch):
    """A cover whose as-of is long before anything else changed: the caps after it change, and only after it."""
    from revenuechaser.rcdata.build.prices import cover_shares
    path = cover_shares.partition_path(2026)
    rows = stage.read_rows(path) + [{
        "cik": "320193", "accession": "0000320193-25-000001", "form": "10-Q", "filed": date(2026, 10, 27),
        "period_end": date(2025, 3, 29), "class_member": "", "symbol": "AAPL", "shares": 15_100_000_000.0,
        "as_of": date(2025, 4, 18), "source_as_of": date(2026, 10, 27), "fetched_at": 9.0, "run_id": "c-late"}]
    stage.write_rows(rows, cover_shares.SCHEMA, path)
    row = _serve()
    _same_as_whole(monkeypatch, row)


def test_a_new_dividend_in_sec_divid_is_applied(live, monkeypatch):
    rows = stage.read_rows(wrds_history.partition_path("sec_divid", 2026))
    assert rows
    rows.append({**rows[-1], "datadate": date(2026, 10, 26), "div": 0.3, "divd": 0.3, "divsp": None})
    schema = wrds_history.DIVID + wrds_history.PROVENANCE
    stage.write_rows(rows, schema, wrds_history.partition_path("sec_divid", 2026))
    row = _serve()
    assert _q("SELECT 1 FROM corporate_action WHERE security_id = ? AND ex_date = '2026-10-26'", [AAPL])
    _same_as_whole(monkeypatch, row)


def test_the_wrds_difference_report_is_kept_on_the_live_copy(live, monkeypatch):
    report = _report()
    day = date(2026, 10, 28)
    _write_secd(2026, _secd_rows(2026) + [_aapl_day(day, 203.0)])
    _clock(day)
    row = _serve()
    assert _report() == report
    assert "wrds_price_diff kept" in _note(row), _note(row)


def test_a_changed_alpaca_action_replaces_the_one_served(live, monkeypatch):
    from revenuechaser.rcdata.build.prices import actions
    path = actions.partition_path(2026)
    rows = stage.read_rows(path)
    assert rows
    stage.write_rows([{**r, "rate": 0.27} for r in rows], actions.SCHEMA, path)
    row = _serve()
    assert [r["amount"] for r in _q("SELECT amount FROM corporate_action WHERE source = ?",
                                    [prices_serving.ALPACA_ACTIONS])] == [0.27]
    _same_as_whole(monkeypatch, row)


@pytest.mark.parametrize("ex", [date(2026, 10, 23), date(2026, 10, 26)], ids=["same day", "three days off"])
def test_a_dividend_alpaca_withdrew_gives_way_to_compustats_on_the_live_copy(live, monkeypatch, ex):
    """#3236: two later answers cover the dividend's process date and no longer have it. It stays in the table, not
    applied and no open issue, and Compustat's row comes in, though no Compustat file changed. Listed again, it is
    applied again and Compustat's row goes. Compustat may have it up to ``SPLIT_SAME_DAYS`` earlier."""
    from revenuechaser.rcdata.build.prices import actions
    path = actions.partition_path(2026)
    [old] = stage.read_rows(path)
    assert (old["symbol"], old["ex_date"]) == ("AAPL", date(2026, 10, 23))
    alpaca, compustat = prices_serving.ALPACA_ACTIONS, wrds_history.NAME

    def serve(last_seen: date, *others: date) -> tuple[dict, dict]:
        def seen(day: date) -> dict:
            return {"source_as_of": day, "fetched_at": old["fetched_at"] + day.day}
        stage.write_rows([{**old, "ex_date": ex, **seen(last_seen)}] + [
            {**old, "action_id": f"other-{d}", "symbol": "NOTOURS", "cusip": None, **seen(d)} for d in others],
            actions.SCHEMA, path)
        row = _serve()
        return row, {(r["source"], r["ex_date"]): (r["applied"], r["not_applied_why"]) for r in _q(
            "SELECT source, ex_date, applied, not_applied_why FROM corporate_action WHERE security_id = ? "
            "AND ex_date BETWEEN '2026-10-23' AND '2026-10-26' AND action = 'cash_dividend'", [AAPL])}

    listed = {(alpaca, ex): (True, None)}
    assert serve(date(2026, 10, 24))[1] == listed
    row, got = serve(date(2026, 10, 24), date(2026, 10, 26), date(2026, 10, 27))
    assert got == {(alpaca, ex): (False, prices_serving.WITHDRAWN_WHY), (compustat, date(2026, 10, 23)): (True, None)}
    assert "1 Alpaca cash dividend(s) on 1 ex-day(s) held back" in _note(row), _note(row)
    assert old["action_id"] not in {i["key"] for i in _open_issues()}
    _same_as_whole(monkeypatch, row)
    monkeypatch.setattr(serving, "MAX_SHRINK", 1.0)               # Compustat's row leaves a table of five
    row, got = serve(date(2026, 10, 27), date(2026, 10, 26))
    assert got == listed
    _same_as_whole(monkeypatch, row)


OLD_AAPL = "cik:320193:AAPL"


def test_a_re_keyed_id_moves_to_its_spine_id_and_is_not_served_twice(live):
    """#1413 / C3 option (a): the spine's night run of 22 Nov 2026 gave five names that had bars under
    ``cik:<CIK>:<T>`` a ``gvkey:iid`` (BRRR, IBIT, NCIQ, XRPC, GBUG). The build fetched under the new id, found no bar
    of the old one, and carried the old id back from the live file: the name served twice, two rows a session. Now
    the old id is moved: the new id takes every live session it has none of, and the old id is not carried back."""
    import duckdb
    con = duckdb.connect(str(serving.live_path("prices")))
    try:                                        # the live file serves AAPL under its old id too, a session earlier
        con.execute(f"INSERT INTO price_bar_daily BY NAME SELECT * REPLACE ('{OLD_AAPL}' AS security_id) "
                    "FROM price_bar_daily WHERE security_id = ?", [AAPL])
        old_days = sorted(r[0] for r in con.execute(
            "SELECT session_date FROM price_bar_daily WHERE security_id = ?", [OLD_AAPL]).fetchall())
        # and a cik: id with no spine row of its CIK and ticker: a security no source returns, carried as before
        con.execute("INSERT INTO price_bar_daily BY NAME SELECT * REPLACE ('cik:1:GONECO' AS security_id) "
                    "FROM price_bar_daily WHERE security_id = ?", [AAPL])
    finally:
        con.close()
    first = old_days[0]
    # The build: the new id has every session but the oldest, the old id none (no source keys it any more).
    build = _shrunk_build(f"security_id IN ('{OLD_AAPL}', 'cik:1:GONECO') "
                          f"OR (security_id = '{AAPL}' AND session_date = '{first}')")
    try:
        build.execute("INSERT INTO stg_spine (security_id, cik, ticker) VALUES (?, '320193', 'AAPL')", [AAPL])
        ctx = base.RunContext(run_id="t", dataset=prices_serving.NAME)
        prices_serving._refuse_shrink(ctx, build)
        assert build.execute("SELECT count(*) FROM price_bar_daily WHERE security_id = ?",
                             [OLD_AAPL]).fetchone()[0] == 0, "the old id came back: served twice"
        new_days = sorted(r[0] for r in build.execute(
            "SELECT session_date FROM price_bar_daily WHERE security_id = ?", [AAPL]).fetchall())
        assert new_days == old_days                                         # the oldest session moved over
        assert any("re-keyed" in n and f"{OLD_AAPL} -> {AAPL}" in n for n in ctx.notes), ctx.notes
        assert build.execute("SELECT count(*) FROM price_bar_daily WHERE security_id = 'cik:1:GONECO'"
                             ).fetchone()[0] > 0                            # the un-re-keyed id is carried
    finally:
        build.close()


OLD_AAPL_FIGI = "figi:BBG000B9XRY4"     # AAPL's composite FIGI in the fixture spine
FLG_FIGI = "figi:BBG000BWBX65"          # FLG's spine row has no gvkey: its FIGI id is its spine id


def test_a_figi_id_the_spine_now_keys_to_a_gvkey_moves_and_is_not_served_twice(live, monkeypatch):
    """#1601: FWONA and FWONK were served under ``figi:BBG01HLMB809`` / ``figi:BBG01HLMBCG3`` (Compustat bars frozen
    on 19 Nov 2026) beside ``027187:01`` / ``027187:03``, because the re-key guard moved only ``cik:`` ids. The pair
    is found by the composite FIGI the spine row holds, never by ticker, and the target is the spine's own id: a
    name whose spine row has no ``gvkey`` (FLG) keeps its FIGI id. A build on the live copy holds every served id in
    ``_universe``, so the FIGI id must be rebuilt for the move to happen there too."""
    import duckdb
    con = duckdb.connect(str(serving.live_path("prices")))
    try:
        aapl = sorted(r[0] for r in con.execute(
            "SELECT session_date FROM price_bar_daily WHERE security_id = ?", [AAPL]).fetchall())
        # The live file serves AAPL's oldest session under its FIGI id, as FWONA's figi: id held sessions on 5 Dec.
        # A move, not a copy, so the row count stays and the swap's own shrink guard has nothing to say.
        con.execute(f"UPDATE price_bar_daily SET security_id = '{OLD_AAPL_FIGI}' "
                    "WHERE security_id = ? AND session_date = ?", [AAPL, aapl[0]])
        con.execute("INSERT INTO build_identity (what, key, security_id, how) VALUES ('universe', NULL, ?, NULL)",
                    [OLD_AAPL_FIGI])
        flg = con.execute("SELECT count(*) FROM price_bar_daily WHERE security_id = ?", [FLG_FIGI]).fetchone()[0]
    finally:
        con.close()
    row = _serve()
    assert "built on the live file" in _note(row), _note(row)
    assert not _q("SELECT 1 FROM price_bar_daily WHERE security_id = ?", [OLD_AAPL_FIGI]), "served twice"
    assert sorted(r["session_date"] for r in _q("SELECT session_date FROM price_bar_daily WHERE security_id = ?",
                                                [AAPL])) == aapl    # the oldest session moved back
    assert f"{OLD_AAPL_FIGI} -> {AAPL}" in _note(row), _note(row)
    assert len(_q("SELECT 1 FROM price_bar_daily WHERE security_id = ?", [FLG_FIGI])) == flg
    assert FLG_FIGI + " ->" not in _note(row), _note(row)
    _same_as_whole(monkeypatch, row)


NEWF_FIGI = "figi:BBG00NEWF0X1"


def test_a_yahoo_name_the_spine_picks_up_moves_to_its_new_id(live, monkeypatch):
    """Review N2, avo's D1 (24 Nov 2026, "Yeni id'ye taşı"): NEWF, a fund only Yahoo prices, is served under the id
    the fetch saw (``sym:NEWF``). The spine then gives it its own id: Yahoo's rows are served under that id, nothing
    keys the old one any more, and the build carried ``sym:NEWF`` back frozen, one fund under two ids. Now the old id's
    bars move to the new id, as C3 moves a re-keyed ``cik:`` id."""
    from revenuechaser.rcdata.build.prices import yahoo_bars

    from .test_prices_wrds import _spine_etf_table
    days = ["2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26", "2026-10-27"]
    answer = [{"date": d, "open": 8.0, "high": 8.0, "low": 8.0, "close": 8.0, "volume": 1000.0, "split": 0}
              for d in days]
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: [dict(r) for r in answer])
    _spine_etf_table([("NEWF", 5e9)])
    row = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["NEWF"]}})
    assert row["result"] != "failed", row
    assert len(_q("SELECT 1 FROM price_bar_daily WHERE security_id = 'sym:NEWF'")) == len(days)
    _respine(SPINE + [{"ticker": "NEWF", "cik": None, "name": "NEW FUND", "exchange": "NYSE", "tier": "B",
                       "security_type": "etf", "gvkey": None, "iid": None, "composite_figi": NEWF_FIGI[5:]}])
    _spine_etf_table([("NEWF", 5e9)])
    row = _serve()
    assert not _q("SELECT 1 FROM price_bar_daily WHERE security_id = 'sym:NEWF'"), "the old id is still served"
    assert len(_q("SELECT 1 FROM price_bar_daily WHERE security_id = ?", [NEWF_FIGI])) == len(days)
    assert f"sym:NEWF -> {NEWF_FIGI}" in _note(row), _note(row)
    _same_as_whole(monkeypatch, row)

DVAL_FIGI = "figi:BBG00DVAL0X1"


def _spine_etf_with_figi(rows) -> None:
    """The live spine's ``etf`` table with ``(ticker, aum, composite_figi)`` rows (the columns #1600 reads)."""
    import duckdb
    con = duckdb.connect(str(serving.live_path("spine")))
    try:
        con.execute("CREATE TABLE etf (ticker TEXT, aum DOUBLE, is_etn BOOLEAN, is_cef BOOLEAN, inception DATE, "
                    "composite_figi TEXT)")
        for ticker, aum, figi in rows:
            con.execute("INSERT INTO etf VALUES (?, ?, NULL, NULL, NULL, ?)", [ticker, aum, figi])
    finally:
        con.close()


def test_a_fund_only_the_etf_table_holds_is_served_under_its_figi_id(live, monkeypatch):
    """#1600: DVAL is a fund of the spine's ``etf`` table with no ``security`` row, so the fetch keyed its Yahoo rows
    ``sym:DVAL`` though the spine implies ``figi:BBG01B8C7YW2`` (measured 27 Nov and 5 Dec 2026). Its Yahoo rows are
    now served under the FIGI of its own ``etf`` row -- never its trust's CIK -- and the old ``sym:`` id's bars move
    there, as the re-key guard moves any id nothing keys any more."""
    from revenuechaser.rcdata.build.prices import yahoo_bars

    from .test_prices_wrds import _spine_etf_table
    days = ["2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26", "2026-10-27"]
    answer = [{"date": d, "open": 6.0, "high": 6.0, "low": 6.0, "close": 6.0, "volume": 800.0, "split": 0}
              for d in days]
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: [dict(r) for r in answer])
    _spine_etf_table([("DVAL", 5e9)])                       # no FIGI on the fund's row yet: served as the fetch saw it
    row = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["DVAL"]}})
    assert row["result"] != "failed", row
    assert len(_q("SELECT 1 FROM price_bar_daily WHERE security_id = 'sym:DVAL'")) == len(days)
    _respine(SPINE)                                         # the security table still has no DVAL row
    _spine_etf_with_figi([("DVAL", 5e9, DVAL_FIGI[5:])])
    row = _serve()
    assert not _q("SELECT 1 FROM price_bar_daily WHERE security_id = 'sym:DVAL'"), "the sym: id is still served"
    assert len(_q("SELECT 1 FROM price_bar_daily WHERE security_id = ?", [DVAL_FIGI])) == len(days)
    assert f"sym:DVAL -> {DVAL_FIGI}" in _note(row), _note(row)
    _same_as_whole(monkeypatch, row)


RNMF_CIK = "7770001"


def test_a_renamed_yahoo_tickers_old_id_moves_to_the_spines_current_id(live, monkeypatch):
    """#1490 finding 8 (#1509): RNMF, a fund only Yahoo prices, is served under ``cik:7770001:RNMF``. The fund is
    then renamed: the spine carries the new ticker and not the old one, so neither the spine join nor the fund's
    ticker claim reaches the old ticker's Yahoo file -- the file kept keying the **old** id, and the fund came out
    under two ids from one file, the old one frozen as soon as that file stopped changing. Now the old ticker's rows
    key to the spine's current id (``yahoo_bars.RENAMED_SQL``, the CIK a rename keeps) and the re-key guard moves the
    old id's stored bars there, as C3 moves a re-keyed ``cik:`` id."""
    from revenuechaser.rcdata.build.prices import yahoo_bars

    from .test_prices_wrds import _spine_etf_table
    days = ["2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26", "2026-10-27"]
    answer = [{"date": d, "open": 7.0, "high": 7.0, "low": 7.0, "close": 7.0, "volume": 900.0, "split": 0}
              for d in days]
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: [dict(r) for r in answer])
    fund = {"ticker": "RNMF", "cik": RNMF_CIK, "name": "RENAMED FUND", "exchange": "NYSE", "tier": "B",
            "security_type": "etf", "gvkey": None, "iid": None, "composite_figi": None}
    _respine(SPINE + [fund])
    _spine_etf_table([("RNMF", 5e9)])
    row = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["RNMF"]}})
    assert row["result"] != "failed", row
    assert len(_q("SELECT 1 FROM price_bar_daily WHERE security_id = ?", [f"cik:{RNMF_CIK}:RNMF"])) == len(days)
    # The rename: the same CIK under a new ticker, and the old ticker's Yahoo file left where it is (review D2).
    _respine(SPINE + [{**fund, "ticker": "RNMG"}])
    _spine_etf_table([("RNMG", 5e9)])
    row = _serve()
    assert not _q("SELECT 1 FROM price_bar_daily WHERE security_id = ?", [f"cik:{RNMF_CIK}:RNMF"]), \
        "the renamed fund is still served under its old ticker's id"
    assert len(_q("SELECT 1 FROM price_bar_daily WHERE security_id = ?", [f"cik:{RNMF_CIK}:RNMG"])) == len(days)
    assert f"cik:{RNMF_CIK}:RNMF -> cik:{RNMF_CIK}:RNMG" in _note(row), _note(row)
    _same_as_whole(monkeypatch, row)
    # Two securities of one CIK say nothing about which one the old ticker was: one CIK reaches an issuer's other
    # classes (review of #1490, findings 3 and 4), so the rows stay where they are and nothing is moved.
    import duckdb
    con = duckdb.connect()
    con.execute(f"CREATE TABLE {yahoo_bars.STAGING} (ticker TEXT, cik TEXT)")
    con.execute(f"INSERT INTO {yahoo_bars.STAGING} VALUES ('RNMF', ?)", [RNMF_CIK])
    con.execute("CREATE TABLE stg_spine (ticker TEXT, cik TEXT, security_id TEXT)")
    con.execute("INSERT INTO stg_spine VALUES ('RNMG', ?, ?)", [RNMF_CIK, f"cik:{RNMF_CIK}:RNMG"])
    assert con.execute(yahoo_bars.RENAMED_SQL).fetchall() == [("RNMF", f"cik:{RNMF_CIK}:RNMG")]
    con.execute("INSERT INTO stg_spine VALUES ('RNMH', ?, ?)", [RNMF_CIK, f"cik:{RNMF_CIK}:RNMH"])
    assert con.execute(yahoo_bars.RENAMED_SQL).fetchall() == []
    con.close()


WQX_FIGI = "figi:BBG00WQX0X1"


def test_a_yahoo_file_keyed_by_a_figi_the_spine_moved_to_a_gvkey_is_served_once(live, monkeypatch):
    """#2213: WQEY's Yahoo file was fetched under ``figi:BBG025N3SGZ0`` with CIK 2107968. On 11 Dec 2026 the spine gave
    WQEY CIK 1738699 and gvkey 321467: the file's CIK no longer met the spine row, so its rows kept keying the FIGI id,
    the build kept that id in ``_universe`` and served it beside ``321467:01``, two rows a session for 44 sessions. The
    file's FIGI is now read as the evidence (``yahoo_bars.FIGI_MOVED_SQL``): its rows key the spine's id, and the old
    id's bars move there and do not come back on the next build."""
    from revenuechaser.rcdata.build.prices import yahoo_bars
    days = ["2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26", "2026-10-27"]
    answer = [{"date": d, "open": 11.0, "high": 11.0, "low": 11.0, "close": 11.0, "volume": 500.0, "split": 0}
              for d in days]
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: [dict(r) for r in answer])
    stock = {"ticker": "WQX", "cik": "2107968", "name": "WQX CORP", "exchange": "Nasdaq", "tier": "A",
             "security_type": "common", "gvkey": None, "iid": None, "composite_figi": WQX_FIGI[5:]}
    _respine(SPINE + [stock])
    row = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["WQX"]}})
    assert row["result"] != "failed", row
    assert len(_q("SELECT 1 FROM price_bar_daily WHERE security_id = ?", [WQX_FIGI])) == len(days)
    # Compustat prices the new series on every day but the first, so both sources hold a session (WQEY's shape).
    _write_secd(2026, _secd_rows(2026) + [
        {**_aapl_day(date.fromisoformat(d), 11.0), "gvkey": "099777", "iid": "01", "tic": "WQX", "cusip": None,
         "ajexdi": 1.0, "trfd": 1.0, "div": None, "divd": None, "divsp": None} for d in days[1:]])
    _respine(SPINE + [{**stock, "cik": "1738699", "gvkey": "099777", "iid": "01"}])
    row = _serve()
    assert not _q("SELECT 1 FROM price_bar_daily WHERE security_id = ?", [WQX_FIGI]), "the FIGI id is still served"
    served = {str(r["session_date"]): r["source"] for r in _q(
        "SELECT session_date, source FROM price_bar_daily WHERE security_id = '099777:01'")}
    assert served == {days[0]: yahoo_bars.NAME, **{d: wrds_history.COMPUSTAT for d in days[1:]}}, served
    assert len(_q("SELECT 1 FROM price_bars_daily WHERE ticker = 'WQX'")) == len(days), "two rows a session"
    assert not _q("SELECT 1 FROM security_symbol WHERE security_id = ?", [WQX_FIGI])
    assert f"{WQX_FIGI} -> 099777:01" in _note(row), _note(row)
    _serve()                                    # and the next build does not bring the FIGI id back
    assert not _q("SELECT 1 FROM price_bar_daily WHERE security_id = ?", [WQX_FIGI]), "the FIGI id came back"
    _same_as_whole(monkeypatch, row)


def test_a_figi_the_spine_holds_under_two_ids_or_as_its_own_id_moves_nothing():
    """``yahoo_bars.FIGI_MOVED_SQL`` moves a file only on one spine id of its FIGI, and never to the FIGI id itself
    (FLG: a spine row with no gvkey keeps its FIGI id)."""
    import duckdb

    from revenuechaser.rcdata.build.prices import yahoo_bars
    con = duckdb.connect()
    con.execute(f"CREATE TABLE {yahoo_bars.STAGING} (ticker TEXT, security_id TEXT)")
    con.execute(f"INSERT INTO {yahoo_bars.STAGING} VALUES ('WQX', ?), ('FLG', ?)", [WQX_FIGI, FLG_FIGI])
    con.execute("CREATE TABLE stg_spine (ticker TEXT, composite_figi TEXT, security_id TEXT)")
    con.execute("INSERT INTO stg_spine VALUES ('WQX', ?, '099777:01'), ('FLG', ?, ?)",
                [WQX_FIGI[5:], FLG_FIGI[5:], FLG_FIGI])
    assert con.execute(yahoo_bars.FIGI_MOVED_SQL).fetchall() == [("WQX", "099777:01")]
    con.execute("INSERT INTO stg_spine VALUES ('WQXB', ?, '099777:02')", [WQX_FIGI[5:]])
    assert con.execute(yahoo_bars.FIGI_MOVED_SQL).fetchall() == []
    con.execute("INSERT INTO stg_spine VALUES ('FLGB', ?, '088888:01')", [FLG_FIGI[5:]])
    assert con.execute(yahoo_bars.FIGI_MOVED_SQL).fetchall() == [], "a FIGI on its own id and a gvkey is ambiguous"
    con.close()


def test_an_alpaca_dividend_fetched_again_under_a_new_id_is_applied_once(live, monkeypatch):
    """#2164 / #2335: Alpaca returned COST's 30.0 dividend ex 24 Nov 2026 again under a new action id, both rows were
    stored and applied, and every adjusted close before it came out (1 - 30/1097.91)^2 instead of once. The newest
    fetch of the same security, ex-date, type, amount and currency is kept (the special flag may flip), and the build
    note counts the other."""
    from revenuechaser.rcdata.build.prices import actions
    path = actions.partition_path(2026)
    rows = stage.read_rows(path)
    divs = [r for r in rows if r["action_type"] == "cash_dividend"]
    assert divs
    once = _q("SELECT security_id, ex_date, amount FROM corporate_action WHERE source = ?",
              [prices_serving.ALPACA_ACTIONS])
    factor = _q("SELECT * FROM adj_factor ORDER BY ALL")
    # A later fetch under a new id, the special flag flipped (JCSE 0.20 ex 30 Nov 2026): still the same dividend.
    again = [{**r, "action_id": r["action_id"] + "-again", "fetched_at": (r["fetched_at"] or 0) + 86400.0,
              "special": not r["special"]} for r in divs]
    stage.write_rows(rows + again, actions.SCHEMA, path)
    row = _serve()
    assert _q("SELECT security_id, ex_date, amount FROM corporate_action WHERE source = ?",
              [prices_serving.ALPACA_ACTIONS]) == once, "the dividend is stored twice"
    assert {r["source_id"] for r in _q("SELECT source_id FROM corporate_action WHERE source = ?",
                                       [prices_serving.ALPACA_ACTIONS])} == {r["action_id"] for r in again}
    assert _q("SELECT * FROM adj_factor ORDER BY ALL") == factor, "the dividend is applied twice"
    assert f"{len(again)} Alpaca cash dividend(s) left out" in _note(row), _note(row)
    _same_as_whole(monkeypatch, row)
    # Rows of one fetch are never merged (review of #2440): PNNT paid 0.04 + 0.04 on 15 Oct 2026 (Compustat div 0.08 =
    # divd 0.04 + divsp 0.04), two Alpaca rows of one fetch. A twin of the newest fetch stays beside it.
    twins = [{**r, "action_id": r["action_id"] + "-twin"} for r in again]
    stage.write_rows(rows + again + twins, actions.SCHEMA, path)
    row = _serve()
    assert {r["source_id"] for r in _q("SELECT source_id FROM corporate_action WHERE source = ?",
                                       [prices_serving.ALPACA_ACTIONS])} == {r["action_id"] for r in again + twins}
    _same_as_whole(monkeypatch, row)
