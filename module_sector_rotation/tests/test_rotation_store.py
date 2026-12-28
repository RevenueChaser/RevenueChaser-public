"""Tests for rotation snapshot persistence, backfill, and trail rendering."""
from datetime import date, timedelta

from revenuechaser.core import rawstore, rotation_reference
from revenuechaser.module_sector_rotation.models import ETFRotationSnapshot
from revenuechaser.module_sector_rotation import store as rotation_store
from revenuechaser.module_sector_rotation.tests.bars_seed import ny, pin_clock, seed


def _seed_snapshot(asof: str, rows: list[dict]):
    """Write snapshot rows directly into the rawstore rotation_snapshots table."""
    for r in rows:
        r["benchmark"] = r.get("benchmark", "SPY")
        r["generated_at"] = r.get("generated_at", "")
    rawstore.write_rows("rotation_snapshots", rows)


def _snap(ticker="XLK", quadrant="LEADING", rz=1.0, mz=0.5):
    return ETFRotationSnapshot(
        as_of_date=date(2026, 8, 14), ticker=ticker, group_name="sector",
        close_price=100.0, rs_1w=1.0, rs_1m=2.0, rs_3m=3.0,
        rs_ratio=2.0, rs_momentum=1.0, rs_ratio_z=rz, rs_momentum_z=mz,
        rrg_quadrant=quadrant,
    )


def _row(d, ticker="ITA", rz=-0.5, mz=0.4, quadrant="IMPROVING", name="A&D", group="theme"):
    return {"as_of_date": d, "ticker": ticker, "name": name, "group": group,
            "close_price": 100.0, "rs_1w": 1.0, "rs_1m": 2.0, "rs_3m": 3.0,
            "rs_ratio": 100 + rz, "rs_momentum": 100 + mz, "rs_ratio_z": rz, "rs_momentum_z": mz,
            "quadrant": quadrant}


class TestSnapshotPersistence:
    def test_save_load_roundtrip(self, rawstore_tmp_db):
        rotation_store.save_snapshot([_snap()], as_of=date(2026, 8, 14))
        data = rotation_store.load_snapshot(date(2026, 8, 14))
        assert data["etfs"][0]["ticker"] == "XLK"
        assert data["etfs"][0]["quadrant"] == "LEADING"

    def test_same_day_overwrites(self, rawstore_tmp_db):
        rotation_store.save_snapshot([_snap("XLK")], as_of=date(2026, 8, 14))
        rotation_store.save_snapshot([_snap("XLF", "LAGGING")], as_of=date(2026, 8, 14))
        rows = rawstore.query("SELECT * FROM rotation_snapshots WHERE as_of_date = '2026-08-14'", db="sector_rotation")
        assert len(rows) == 1
        assert rows[0]["ticker"] == "XLF"

    def test_list_and_range(self, rawstore_tmp_db):
        rotation_store.save_snapshot([_snap("XLK")], as_of=date(2026, 8, 12))
        rotation_store.save_snapshot([_snap("XLF")], as_of=date(2026, 8, 14))
        dates = rotation_store.list_snapshot_dates()
        assert dates == ["2026-08-12", "2026-08-14"]
        rng = rotation_store.load_range(date(2026, 8, 12), date(2026, 8, 14))
        assert set(rng.keys()) == {"2026-08-12", "2026-08-14"}


class _FakeUW:
    """A client the D01 backfill must never call (M-ROT-2)."""

    def __getattr__(self, name):
        raise AssertionError(f"the backfill must not call uw.{name}")


class TestBackfill:
    def test_backfill_writes_snapshots(self, rawstore_tmp_db, monkeypatch):
        pin_clock(monkeypatch, ny(2026, 8, 14, 18))
        base = date(2026, 8, 14)
        seed("SPY", base, closes=lambda i: 100.0 + i)
        for t in ["XLK", "XLF", "XLE", "XLV"]:
            seed(t, base, closes=lambda i: 100.0 + i * 1.01)
        written = rotation_store.backfill_snapshots(_FakeUW(), days=5)
        assert written == 5
        assert rotation_store.list_snapshot_dates() == ["2026-08-10", "2026-08-11", "2026-08-12", "2026-08-13",
                                                        "2026-08-14"]

    def test_backfill_skips_existing(self, rawstore_tmp_db, monkeypatch):
        pin_clock(monkeypatch, ny(2026, 8, 14, 18))
        base = date(2026, 8, 14)
        seed("SPY", base, closes=lambda i: 100.0 + i)
        seed("XLK", base, closes=lambda i: 100.0 + i * 1.01)
        rotation_store.backfill_snapshots(_FakeUW(), days=3)
        assert rotation_store.backfill_snapshots(_FakeUW(), days=3) == 0
        assert len(rotation_store.list_snapshot_dates()) == 3


    def test_a_session_with_no_etf_to_plot_is_counted(self, rawstore_tmp_db, monkeypatch):
        # #2138: SPY has the session, no rotation ETF has bars: nothing is written, and the message says so
        pin_clock(monkeypatch, ny(2026, 8, 14, 18))
        seed("SPY", date(2026, 8, 14), closes=lambda i: 100.0 + i)
        res = rotation_store.backfill_snapshots(_FakeUW(), days=2)
        assert res == 0 and res.empty == 2 and res.skipped == 0
        assert "2 days not written" in res.message() and "no rotation ETF" in res.message()


class _FakeDate(date):
    @classmethod
    def today(cls):
        return date(2026, 8, 14)


class TestEarlyTurn:
    """#2403: the chip reads the two completed weeks before the session's own, as the score does."""

    def test_early_turn_two_consecutive(self, rawstore_tmp_db):  # two consecutive completed weeks
        from revenuechaser.module_sector_rotation.report import _early_turn_tickers, _rows_to_snapshots
        for d in ["2026-08-05", "2026-08-12"]:                     # weeks ending 08-02 and 08-09
            _seed_snapshot(d, [_row(d, ticker="ITA", rz=-0.5, mz=0.4)])
        snaps = _rows_to_snapshots([_row("2026-08-14", ticker="ITA", rz=-0.3, mz=0.5)])
        assert _early_turn_tickers(date(2026, 8, 14), snaps) == {"ITA"}

    def test_two_sessions_of_one_week_are_not_two_priors(self, rawstore_tmp_db):
        from revenuechaser.module_sector_rotation.report import _early_turn_tickers, _rows_to_snapshots
        for d in ["2026-08-12", "2026-08-13"]:                     # one completed week (ending 08-09)
            _seed_snapshot(d, [_row(d, ticker="ITA", rz=-0.5, mz=0.4)])
        snaps = _rows_to_snapshots([_row("2026-08-14", ticker="ITA", rz=-0.3, mz=0.5)])
        assert _early_turn_tickers(date(2026, 8, 14), snaps) == set()

    def test_the_chip_follows_prior_weeks_not_daily_snapshots(self, rawstore_tmp_db):
        # the XLK case of #2403: the stored sessions just before carry the current week's point; the two weeks
        # before it had momentum below 100, so no chip
        from revenuechaser.module_sector_rotation.report import _early_turn_tickers, _rows_to_snapshots
        for d, mz in [("2026-07-29", -0.4), ("2026-08-05", -0.2), ("2026-08-11", 0.4), ("2026-08-12", 0.4)]:
            _seed_snapshot(d, [_row(d, ticker="ITA", rz=-0.5, mz=mz)])
        snaps = _rows_to_snapshots([_row("2026-08-13", ticker="ITA", rz=-0.3, mz=0.5)])
        assert _early_turn_tickers(date(2026, 8, 13), snaps) == set()

    def test_early_turn_requires_two_prior(self, rawstore_tmp_db):
        from revenuechaser.module_sector_rotation.report import _early_turn_tickers, _rows_to_snapshots
        _seed_snapshot("2026-08-13", [_row("2026-08-13", ticker="ITA", rz=-0.5, mz=0.4)])
        snaps = _rows_to_snapshots([_row("2026-08-14", ticker="ITA", rz=-0.3, mz=0.5)])
        assert _early_turn_tickers(date(2026, 8, 14), snaps) == set()


class TestTrailPayload:
    def test_a_friday_and_the_next_monday_are_one_week(self, rawstore_tmp_db):
        # #2258 F2: both stand for the completed week ending Sunday 08-09
        from revenuechaser.module_sector_rotation.report import _rrg_payload
        for d in ("2026-08-07", "2026-08-10"):
            _seed_snapshot(d, [_row(d, ticker="XLK", rz=-1.0, mz=0.2, quadrant="LAGGING", group="sector")])
        payload = _rrg_payload([_snap("XLK", quadrant="IMPROVING", rz=-1.0, mz=0.6)], date(2026, 8, 14))
        assert payload["weeks"] == ["2026-08-09", "2026-08-16"]

    def test_weeks_in_quadrant_reads_the_stored_quadrant(self, rawstore_tmp_db):
        # #2258 F3: the stored week says LAGGING; a walk over the trail alone starts unbanded and says IMPROVING
        from revenuechaser.module_sector_rotation.report import _rrg_payload
        _seed_snapshot("2026-08-07", [_row("2026-08-07", ticker="XLK", rz=-1.0, mz=0.2, quadrant="LAGGING",
                                           group="sector")])
        payload = _rrg_payload([_snap("XLK", quadrant="IMPROVING", rz=-1.0, mz=0.6)], date(2026, 8, 14))
        assert payload["etfs"][0]["weeks_in_quadrant"] == 1

    def test_a_week_with_no_stored_session_ends_the_run(self, rawstore_tmp_db):
        from revenuechaser.module_sector_rotation.report import _rrg_payload
        for d in ("2026-07-24", "2026-08-07"):                     # nothing stored for the week ending 08-02
            _seed_snapshot(d, [_row(d, ticker="XLK", rz=0.5, mz=0.5, quadrant="LEADING", group="sector")])
        payload = _rrg_payload([_snap("XLK", quadrant="LEADING", rz=0.5, mz=0.5)], date(2026, 8, 14))
        assert payload["etfs"][0]["weeks_in_quadrant"] == 2

    def test_a_count_cut_by_a_missing_week_says_so_and_the_missing_week_is_named(self, rawstore_tmp_db):
        # #3068: AIRR showed 5 weeks and had at least 13; the line joined 15 Nov to 29 Nov with no mark
        from revenuechaser.module_sector_rotation.report import _rrg_payload
        for d in ("2026-07-24", "2026-08-07"):                     # nothing stored for the week ending 08-02
            _seed_snapshot(d, [_row(d, ticker=t, rz=0.5, mz=0.5, quadrant=q, group="sector") for t, q in (
                ("XLK", "LEADING"), ("XLF", "LAGGING" if d == "2026-08-07" else "LEADING"))])
        snaps = [_snap(t, quadrant="LEADING", rz=0.5, mz=0.5) for t in ("XLK", "XLF")]
        payload = _rrg_payload(snaps, date(2026, 8, 14))
        cut, changed = payload["etfs"]
        assert (cut["weeks_in_quadrant"], cut["weeks_at_least"]) == (2, True)
        assert (changed["weeks_in_quadrant"], changed["weeks_at_least"]) == (1, False)
        assert payload["weeks"] == ["2026-07-26", "2026-08-02", "2026-08-09", "2026-08-16"]
        assert [p and p[2] for p in cut["points"]] == ["2026-07-26", None, "2026-08-09", "2026-08-16"]
        assert "3 of the last 13 weekly points" in payload["note"] and "week that ended 2 Aug 2026" in payload["note"]


class TestBreakdown:
    def test_a_breakdown_of_the_week_still_shows_on_its_later_sessions(self, rawstore_tmp_db):
        # #3068: six funds left Leading on Friday 18 Dec 2026 and the card was empty from Monday on
        from revenuechaser.module_sector_rotation.report import sector_cards
        for d, quadrant in (("2026-08-06", "LEADING"), ("2026-08-07", "WEAKENING"), ("2026-08-10", "WEAKENING")):
            _seed_snapshot(d, [_row(d, ticker="XLK", quadrant=quadrant, group="sector")])
        snaps = [_snap("XLK", quadrant="WEAKENING")]
        assert sector_cards(snaps, date(2026, 8, 11))[1] == ["XLK"]
        assert sector_cards(snaps, date(2026, 8, 14))[1] == []     # the next week: it was Weakening before too


class TestHeatStyle:
    def test_positive_tint(self):
        from revenuechaser.module_sector_rotation.report import _rs_heat_style
        s = _rs_heat_style(15.0)
        assert "52,211,153" in s and "0.12" in s  # subtle 0.12-opacity green tint
        assert _rs_heat_style(1.0) == s  # no intensity ramp

    def test_negative(self):
        from revenuechaser.module_sector_rotation.report import _rs_heat_style
        s = _rs_heat_style(-15.0)
        assert "248,113,113" in s and "0.12" in s

    def test_none(self):
        from revenuechaser.module_sector_rotation.report import _rs_heat_style
        assert _rs_heat_style(None) == ""


class TestTrail:
    def _seed_two_weeks(self):
        for d, rz, mz, q in [("2026-08-12", -0.5, 0.2, "IMPROVING"),
                             ("2026-08-19", 0.5, 0.6, "LEADING")]:
            _seed_snapshot(d, [
                _row(d, ticker="ITA", rz=rz, mz=mz, quadrant=q, name="Aerospace & Defense"),
                _row(d, ticker="XLK", rz=-rz, mz=-mz, quadrant="LAGGING", name="Technology", group="sector"),
            ])

    def test_trail_shows_all_etfs_with_decay(self, rawstore_tmp_db, monkeypatch):
        from revenuechaser.module_sector_rotation.report import export_rotation_trail
        import revenuechaser.module_sector_rotation.report as rd
        monkeypatch.setattr(rd, "OUTPUT_DIR", rawstore_tmp_db)
        monkeypatch.setattr(rd, "OUTPUT_DIR", rawstore_tmp_db)
        self._seed_two_weeks()
        p = export_rotation_trail(date(2026, 8, 12), date(2026, 8, 19))
        content = p.read_text(encoding="utf-8")
        assert "ROTATION TRAIL" in content
        assert "ITA" in content
        assert "XLK" in content
        assert "path d=" in content  # faint trail line per ETF (2 weekly points)

    def test_trail_weekly_samples_last_of_week(self, rawstore_tmp_db, monkeypatch):
        from revenuechaser.module_sector_rotation.report import export_rotation_trail, _weekly_sample
        import revenuechaser.module_sector_rotation.report as rd
        monkeypatch.setattr(rd, "OUTPUT_DIR", rawstore_tmp_db)
        monkeypatch.setattr(rd, "OUTPUT_DIR", rawstore_tmp_db)
        for d in ["2026-08-10", "2026-08-12", "2026-08-14", "2026-08-17", "2026-08-19", "2026-08-21"]:
            _seed_snapshot(d, [_row(d, ticker="ITA", rz=0.1, mz=0.1, quadrant="LEADING")])
        sampled = _weekly_sample(["2026-08-10", "2026-08-12", "2026-08-14",
                                  "2026-08-17", "2026-08-19", "2026-08-21"])
        assert len(sampled) == 2
        p = export_rotation_trail(date(2026, 8, 10), date(2026, 8, 21))
        content = p.read_text(encoding="utf-8")
        assert content.count("<title>ITA") == 2

    def test_trail_empty_range(self, rawstore_tmp_db, monkeypatch):
        from revenuechaser.module_sector_rotation.report import export_rotation_trail
        import revenuechaser.module_sector_rotation.report as rd
        monkeypatch.setattr(rd, "OUTPUT_DIR", rawstore_tmp_db)
        monkeypatch.setattr(rd, "OUTPUT_DIR", rawstore_tmp_db)
        p = export_rotation_trail(date(2026, 8, 12), date(2026, 8, 13))
        content = p.read_text(encoding="utf-8")
        assert "No stored snapshots" in content


class TestBackfillWeekly:
    def _ohlc(self, closes, start):
        return [{"date": (start + timedelta(days=i)).isoformat(), "close": c}
                for i, c in enumerate(closes)]

    def test_wednesdays(self):
        from revenuechaser.module_sector_rotation.store import _wednesdays
        ws = _wednesdays(date(2026, 1, 1), date(2026, 1, 31))
        assert ws == [date(2026, 1, 7), date(2026, 1, 14), date(2026, 1, 21), date(2026, 1, 28)]

    def test_backfill_weekly_writes_wednesdays(self, rawstore_tmp_db, monkeypatch):
        pin_clock(monkeypatch, ny(2026, 8, 14, 18))
        base = date(2026, 8, 14)
        seed("SPY", base, closes=lambda i: 100.0 + i)
        seed("XLK", base, closes=lambda i: 100.0 + i * 1.01)
        written = rotation_store.backfill_weekly(_FakeUW(), date(2026, 8, 1), date(2026, 8, 14))
        dates = rotation_store.list_snapshot_dates()
        for d in dates:
            assert date.fromisoformat(d).weekday() == 2, f"{d} is not a Wednesday"
        assert written == len(dates) == 2

    def test_backfill_weekly_skips_existing(self, rawstore_tmp_db, monkeypatch):
        pin_clock(monkeypatch, ny(2026, 8, 14, 18))
        _seed_snapshot("2026-08-12", [_row("2026-08-12", ticker="XLK")])
        base = date(2026, 8, 14)
        seed("SPY", base, closes=lambda i: 100.0 + i)
        seed("XLK", base, closes=lambda i: 100.0 + i * 1.01)
        rotation_store.backfill_weekly(_FakeUW(), date(2026, 8, 1), date(2026, 8, 14))
        assert rotation_store.load_snapshot(date(2026, 8, 12))["etfs"][0]["rs_ratio_z"] == -0.5   # not rewritten
        assert rotation_store.list_snapshot_dates() == ["2026-08-05", "2026-08-12"]


    def test_a_stored_session_on_the_old_scale_is_recomputed(self, rawstore_tmp_db, monkeypatch):
        # #2153: a session stored before A1 (z is not the value less 100) is rewritten by a one-day window,
        # and no Wednesday outside the stored sessions is added
        pin_clock(monkeypatch, ny(2026, 8, 14, 18))
        old = _row("2026-08-10", ticker="XLK")
        old["rs_ratio"] = 3.2                               # pooled z era: ratio not around 100
        _seed_snapshot("2026-08-10", [old])
        base = date(2026, 8, 14)
        seed("SPY", base, closes=lambda i: 100.0 + i)
        seed("XLK", base, closes=lambda i: 100.0 + i * 1.01)
        written = rotation_store.backfill_weekly(_FakeUW(), date(2026, 8, 10), date(2026, 8, 10))
        assert written == 1 and rotation_store.list_snapshot_dates() == ["2026-08-10"]
        row = rotation_store.load_snapshot(date(2026, 8, 10))["etfs"][0]
        assert row["source"] == "backfill" and not rotation_store.old_scale([row])

    def test_the_rewrite_replaces_the_whole_session(self, rawstore_tmp_db, monkeypatch):
        # #2153, avo 18 Dec 2026 "A": a macro row stored with an old session goes with the rewrite; a macro row alone
        # does not make a session stale
        pin_clock(monkeypatch, ny(2026, 8, 14, 18))
        old = _row("2026-08-10", ticker="XLK")
        old["rs_ratio"] = 3.2
        macro = _row("2026-08-10", ticker="US10Y")
        macro["rs_ratio"] = 0.4
        _seed_snapshot("2026-08-10", [old, macro])
        assert not rotation_store.old_scale([macro]) and rotation_store.old_scale([old, macro])
        base = date(2026, 8, 14)
        seed("SPY", base, closes=lambda i: 100.0 + i)
        seed("XLK", base, closes=lambda i: 100.0 + i * 1.01)
        assert rotation_store.backfill_weekly(_FakeUW(), date(2026, 8, 10), date(2026, 8, 10)) == 1
        tickers = {r["ticker"] for r in rotation_store.load_snapshot(date(2026, 8, 10))["etfs"]}
        assert tickers == {"XLK"}


class TestUniverseShape:
    def test_the_module_docstring_states_the_real_counts(self):
        """#49: the docstring said 50 symbols and 39/41 ETFs while the code held 78 (67 ETFs + 11 macro)."""
        from revenuechaser.module_sector_rotation import universe
        doc = universe.__doc__ or ""
        macro = [t for t in rotation_reference.SEED_ROTATION_ETFS if t in universe.MACRO_SERIES]
        assert f"{len(rotation_reference.SEED_ROTATION_ETFS)} symbols" in doc
        assert f"{len(rotation_reference.SEED_ROTATION_ETFS) - len(macro)} ETFs" in doc
        assert f"{len(macro)} macro" in doc

    def test_rrg_symbols(self):
        from revenuechaser.core.rotation_reference import SEED_ROTATION_ETFS as ROTATION_ETFS
        assert len(ROTATION_ETFS) == 108, f"expected 108 RRG symbols, got {len(ROTATION_ETFS)}"
        groups = {}
        for t, info in ROTATION_ETFS.items():
            groups.setdefault(info["group"], []).append(t)
        assert len(groups["sector"]) == 11, "11 sectors"
        assert len(groups["theme"]) == 41, "41 themes (23 + 5 of 17 Nov D1 and watch lists + 13 from the Relatedness research; ARKW and ARKG dropped)"
        assert len(groups["style"]) == 5, "5 style & size (QQQ RSP VUG VTV MAGS)"
        assert len(groups["industry"]) == 7, "7 GICS industry-group ETFs no other row stands for (17 Nov 2026)"
        assert len(groups["bond"]) == 3, "3 bond ETFs"
        assert len(groups["region"]) == 30, "30 region (2 broad + 28 country)"
        assert len(groups["yield"]) == 7, "7 yield-curve symbols"
        assert len(groups["commodity"]) == 4, "4 volatility/commodity symbols"
        assert "benchmark" not in groups, "benchmark group should be removed"

    def test_macro_symbols_mapped(self):
        from revenuechaser.core.rotation_reference import MACRO_SERIES, SEED_ROTATION_ETFS as ROTATION_ETFS
        for sym, info in ROTATION_ETFS.items():
            if info["group"] in ("yield", "commodity"):
                assert sym in MACRO_SERIES, f"{sym} should be in MACRO_SERIES"

    def test_country_etfs_present(self):
        from revenuechaser.core.rotation_reference import SEED_ROTATION_ETFS as ROTATION_ETFS
        for t in ("EWZ", "EWY", "FXI", "INDA", "EWT", "MCHI", "VNM", "IDX", "EPU"):
            assert t in ROTATION_ETFS, f"{t} should be in the RRG universe"
            assert ROTATION_ETFS[t]["group"] == "region", f"{t} should be region"

    def test_benchmark_removed(self):
        from revenuechaser.core.rotation_reference import SEED_ROTATION_ETFS as ROTATION_ETFS
        assert "SPY" not in ROTATION_ETFS
        assert "benchmark" not in {v["group"] for v in ROTATION_ETFS.values()}


class TestUiContract:
    """Interface-contract tests: if the rendered UI changes, these fail with a reason."""

    def _render(self, tmp_path, monkeypatch):
        import revenuechaser.module_sector_rotation.report as rd
        monkeypatch.setattr(rd, "OUTPUT_DIR", tmp_path)
        monkeypatch.setattr(rd, "OUTPUT_DIR", tmp_path)
        snaps = [ETFRotationSnapshot(as_of_date=date(2026, 8, 14), ticker="XLK",
                                     group_name="sector", close_price=100.0,
                                     rs_1w=1.0, rs_1m=2.0, rs_3m=3.0,
                                     rs_ratio=2.0, rs_momentum=1.0,
                                     rs_ratio_z=1.0, rs_momentum_z=0.5, rrg_quadrant="LEADING"),
                 ETFRotationSnapshot(as_of_date=date(2026, 8, 14), ticker="XLF",
                                     group_name="sector", close_price=30.0,
                                     rs_1w=1.0, rs_1m=2.0, rs_3m=3.0,
                                     rs_ratio=1.0, rs_momentum=1.0,
                                     rs_ratio_z=-0.5, rs_momentum_z=0.2, rrg_quadrant="IMPROVING")]
        p = rd.export_rotation_dashboard(snaps, filename="test_rot.html", uw=None)
        return p.read_text(encoding="utf-8")

    def test_headers_say_what_the_numbers_are_of(self, tmp_path, monkeypatch):
        # #2258 M1-r: SSGA only where its rows are stored; M2: the close is the completed week's, not the session's
        html = self._render(tmp_path, monkeypatch)
        assert "Select Sector SPDRs where it is stored" in html
        assert "close of the last completed week the session stands for" in html

    def test_embedded_holdings_self_contained(self, tmp_path, monkeypatch):
        import revenuechaser.module_sector_rotation.report as rd
        monkeypatch.setattr(rd, "OUTPUT_DIR", tmp_path)
        monkeypatch.setattr(rd, "OUTPUT_DIR", tmp_path)
        snaps = [_snap("XLK"), _snap("XLV", "IMPROVING")]
        holdings = {"XLK": [{"ticker": "UNH", "name": "UnitedHealth", "weight": 8.5,
                             "close": 500.0, "rs_1w": 1.0, "rs_1m": 2.0, "rs_3m": 3.0}]}
        p = rd.export_rotation_dashboard(snaps, filename="test_hold.html", uw=None, holdings=holdings)
        c = p.read_text(encoding="utf-8")
        assert "var ROTATION_HOLDINGS" in c
        assert "UNH" in c  # embedded fragment contains the holding
        assert "UnitedHealth" in c
        # JS prefers the embedded map before any fetch
        assert "ROTATION_HOLDINGS[ticker]" in c

    def test_embedded_holdings_empty_map_when_none(self, tmp_path, monkeypatch):
        import revenuechaser.module_sector_rotation.report as rd
        monkeypatch.setattr(rd, "OUTPUT_DIR", tmp_path)
        monkeypatch.setattr(rd, "OUTPUT_DIR", tmp_path)
        snaps = [_snap("XLK")]
        p = rd.export_rotation_dashboard(snaps, filename="test_nohold.html", uw=None)
        c = p.read_text(encoding="utf-8")
        assert "var ROTATION_HOLDINGS = {};" in c

    def test_no_all_filter(self, tmp_path, monkeypatch):
        c = self._render(tmp_path, monkeypatch)
        assert 'data-group="all"' not in c, "The 'All' filter button should be removed"

    def test_sector_is_default_active(self, tmp_path, monkeypatch):
        c = self._render(tmp_path, monkeypatch)
        assert 'class="filter-btn active" data-group="sector"' in c, \
            "Sector should be the default active filter"

    def test_table_filtering_js(self, tmp_path, monkeypatch):
        c = self._render(tmp_path, monkeypatch)
        assert "tbody tr[data-ticker]" in c, "Table rows should be filtered by the same group/ticker filter"

    def test_holdings_caret_present(self, tmp_path, monkeypatch):
        c = self._render(tmp_path, monkeypatch)
        assert 'hold-caret' in c, "Expandable rows should have an expand caret (hold-caret)"
        assert 'id="caret-XLK"' in c, "Caret should be keyed by ticker id"

    def test_no_caret_for_non_equity_groups(self, tmp_path, monkeypatch):
        c = self._render(tmp_path, monkeypatch)
        # region (EWZ) must NOT have an expand caret; sector (XLK) must
        assert 'id="caret-EWZ"' not in c, "Region rows should not have an expand caret"
        assert 'id="caret-XLK"' in c, "Sector rows should have an expand caret"
        assert "row.querySelector('.hold-caret')" in c, "Click binding should gate on caret presence"

    def test_toggle_holdings_js_present(self, tmp_path, monkeypatch):
        c = self._render(tmp_path, monkeypatch)
        assert 'toggleHoldings' in c, "toggleHoldings JS should be present"
        assert '/view/module_sector_rotation/holdings?ticker=' in c, \
            "Rows should fetch the holdings fragment route"

    def test_holdings_row_click_binding(self, tmp_path, monkeypatch):
        c = self._render(tmp_path, monkeypatch)
        assert 'holdings-row' in c, "Detail row class (holdings-row) should be referenced"
        assert "row.addEventListener('click'" in c, "Row click should be bound to expand holdings"

    def test_radial_quadrant_bias(self):
        from revenuechaser.module_sector_rotation.report import _quadrant_bias_offset
        # chart center at (0,0): each quadrant pushes outward diagonally
        assert _quadrant_bias_offset(5, 5, 0, 0, 8) == (8, 8)     # LEADING (x+, y+)
        assert _quadrant_bias_offset(-5, 5, 0, 0, 8) == (-8, 8)   # IMPROVING (x-, y+)
        assert _quadrant_bias_offset(-5, -5, 0, 0, 8) == (-8, -8) # LAGGING (x-, y-)
        assert _quadrant_bias_offset(5, -5, 0, 0, 8) == (8, -8)   # WEAKENING (x+, y-)

    def test_the_chart_draws_trails_from_embedded_data(self, tmp_path, monkeypatch):
        """avo 17 Nov 2026: the map shows each ETF's path; the chart is drawn from one embedded payload."""
        c = self._render(tmp_path, monkeypatch)
        assert 'id="rrg"' in c and "var RRG = " in c and "drawRRG" in c
        assert 'onclick="setTrail(13)"' in c and "setFocus" in c
        assert "RS-Ratio" in c and "RS-Momentum" in c and "Z-Scores" not in c

    def test_the_table_shows_ratio_and_momentum_around_100(self, tmp_path, monkeypatch):
        c = self._render(tmp_path, monkeypatch)
        assert 'data-col="rs_ratio_z" data-val="1.0000">101.0<' in c
        assert 'data-col="rs_momentum_z" data-val="0.5000">100.5<' in c
        assert 'data-col="theta"' not in c

    def test_moneyflow_panel_present(self, tmp_path, monkeypatch):
        c = self._render(tmp_path, monkeypatch)
        assert 'id="mf-inflows"' in c, "Money-flow inflow card should be present"
        assert 'id="mf-outflows"' in c, "Money-flow outflow card should be present"
        assert '/api/moneyflow' in c, "Money-flow panel should fetch the cached endpoint"
        assert 'toggleMoneyFlow' in c, "Money-flow panel should be collapsible"
        assert 'id="mf-panel"' in c, "Money-flow panel wrapper should be present"

    def test_summary_cards_replace_raw_transitions(self, tmp_path, monkeypatch):
        c = self._render(tmp_path, monkeypatch)
        assert 'summary-cards' in c, "3-card metric strip should be present"
        assert 'Sector Counts' in c, "Card 1 (the sectors' counts; no macro on the map since B1) should be present"
        assert '⚡ Early Turn' in c, "Card 2 (early turn) should be present"
        assert '⚠️ Breakdown' in c, "Card 3 (breakdown) should be present"
        assert 'Quadrant transitions:' not in c, "Raw transitions list should be removed"

    def test_counts_include_sector_commodity_exclude_theme(self, tmp_path, monkeypatch):
        import revenuechaser.module_sector_rotation.report as rd
        monkeypatch.setattr(rd, "OUTPUT_DIR", tmp_path)
        monkeypatch.setattr(rd, "OUTPUT_DIR", tmp_path)
        snaps = [
            ETFRotationSnapshot(as_of_date=date(2026, 8, 14), ticker="XLK",
                                group_name="sector", close_price=100.0,
                                rs_1w=1.0, rs_1m=2.0, rs_3m=3.0, rs_ratio=2.0,
                                rs_momentum=1.0, rs_ratio_z=1.0, rs_momentum_z=0.5,
                                rrg_quadrant="LEADING"),
            ETFRotationSnapshot(as_of_date=date(2026, 8, 14), ticker="SMH",
                                group_name="theme", close_price=100.0,
                                rs_1w=1.0, rs_1m=2.0, rs_3m=3.0, rs_ratio=1.0,
                                rs_momentum=1.0, rs_ratio_z=-0.5, rs_momentum_z=-0.4,
                                rrg_quadrant="LAGGING"),
        ]
        p = rd.export_rotation_dashboard(snaps, filename="test_theme.html", uw=None)
        c = p.read_text(encoding="utf-8")
        # sector XLK (LEADING) counted; theme SMH (LAGGING) excluded
        assert 'LEADING: 1' in c, "Sector LEADING should be counted"
        assert 'LAGGING: 0' in c, "Theme LAGGING should be excluded from counts"

    def test_single_top_level_filter_bar(self, tmp_path, monkeypatch):
        c = self._render(tmp_path, monkeypatch)
        assert 'topbar' in c, "Top-level filter bar should be present"
        # filters must appear once, outside the quadrant panel
        assert c.count('class="filters"') == 1, "Filters should be consolidated to a single bar"

    def test_ticker_contrast_and_alignment(self, tmp_path, monkeypatch):
        c = self._render(tmp_path, monkeypatch)
        assert '.ticker{color:#F1F5F9' in c, "Ticker should use off-white #F1F5F9"
        assert '#94A3B8' in c, "Name text should use muted slate #94A3B8"
        assert 'th.num,td.num{text-align:right' in c, "Numeric columns should be right-aligned"
        assert 'ui-monospace' in c, "Numeric columns should use monospace font"

    def test_watchlist_export_removed(self, tmp_path, monkeypatch):
        c = self._render(tmp_path, monkeypatch)
        assert 'copyWatchlist' not in c, "Watchlist export JS should be removed"
        assert 'Copy TV watchlist' not in c, "Watchlist export button should be removed"

    def test_breakdown_badge_rendered(self, rawstore_tmp_db, monkeypatch):
        import revenuechaser.module_sector_rotation.report as rd
        monkeypatch.setattr(rd, "OUTPUT_DIR", rawstore_tmp_db)
        monkeypatch.setattr(rd, "OUTPUT_DIR", rawstore_tmp_db)
        # prior snapshot: XLK LEADING; current: XLK LAGGING (breakdown)
        _seed_snapshot("2026-08-13", [_row("2026-08-13", ticker="XLK", rz=1.0, mz=0.5,
                                           quadrant="LEADING", group="sector")])
        snaps = [ETFRotationSnapshot(as_of_date=date(2026, 8, 14), ticker="XLK",
                                     group_name="sector", close_price=100.0,
                                     rs_1w=1.0, rs_1m=2.0, rs_3m=3.0, rs_ratio=1.0,
                                     rs_momentum=1.0, rs_ratio_z=-0.5, rs_momentum_z=-0.4,
                                     rrg_quadrant="LAGGING")]
        p = rd.export_rotation_dashboard(snaps, filename="test_bd.html", uw=None)
        c = p.read_text(encoding="utf-8")
        assert '⚠️ Breakdown' in c, "Breakdown badge should appear for a transition into LAGGING"
        assert 'XLK — Technology' in c


class TestTrailUiContract:
    def _trail(self, rawstore_tmp_db, monkeypatch):
        import revenuechaser.module_sector_rotation.report as rd
        monkeypatch.setattr(rd, "OUTPUT_DIR", rawstore_tmp_db)
        monkeypatch.setattr(rd, "OUTPUT_DIR", rawstore_tmp_db)
        for d in ["2026-08-12", "2026-08-19"]:
            _seed_snapshot(d, [_row(d, ticker="XLK", rz=0.5, mz=0.4, quadrant="LEADING",
                                    name="Technology", group="sector")])
        p = rd.export_rotation_trail(date(2026, 8, 12), date(2026, 8, 19))
        return p.read_text(encoding="utf-8")

    def test_trail_no_all_filter(self, rawstore_tmp_db, monkeypatch):
        c = self._trail(rawstore_tmp_db, monkeypatch)
        assert 'data-group="all"' not in c, "Trail should not have an 'All' filter"

    def test_trail_sector_default(self, rawstore_tmp_db, monkeypatch):
        c = self._trail(rawstore_tmp_db, monkeypatch)
        assert 'class="filter-btn active" data-group="sector"' in c, "Trail sector should be default active"

    def test_trail_watermark_transparent(self, rawstore_tmp_db, monkeypatch):
        c = self._trail(rawstore_tmp_db, monkeypatch)
        assert 'opacity="0.12"' in c, "Trail quadrant rects should use opacity 0.12"

    def test_trail_zoom_present(self, rawstore_tmp_db, monkeypatch):
        c = self._trail(rawstore_tmp_db, monkeypatch)
        assert 'setZoom' in c, "Trail zoom controls should be present"

    def test_trail_week_numbers(self, rawstore_tmp_db, monkeypatch):
        c = self._trail(rawstore_tmp_db, monkeypatch)
        # 2026-08-12 = ISO W33; 2026-08-19 = ISO W34
        assert 'W33' in c, "Trail header should show ISO week number W33"
        assert 'W34' in c, "Trail header should show ISO week number W34"

    def test_trail_ticker_picker(self, rawstore_tmp_db, monkeypatch):
        c = self._trail(rawstore_tmp_db, monkeypatch)
        assert 'Show tickers' in c, "Trail ticker picker should be present"
        assert 'data-ticker="XLK"' in c, "Trail ETF groups should carry data-ticker"

    def test_trail_labels_text_anchor(self, rawstore_tmp_db, monkeypatch):
        c = self._trail(rawstore_tmp_db, monkeypatch)
        assert 'text-anchor="middle"' in c, "Trail labels should use text-anchor"

    def test_trail_velocity_vector(self, rawstore_tmp_db, monkeypatch):
        import revenuechaser.module_sector_rotation.report as rd
        monkeypatch.setattr(rd, "OUTPUT_DIR", rawstore_tmp_db)
        monkeypatch.setattr(rd, "OUTPUT_DIR", rawstore_tmp_db)
        # two weeks with distinct z-scores -> non-zero velocity at head node
        for d, rz, mz in [("2026-08-12", 0.1, 0.1), ("2026-08-19", 0.9, 0.8)]:
            _seed_snapshot(d, [_row(d, ticker="XLK", rz=rz, mz=mz, quadrant="LEADING",
                                    name="Technology", group="sector")])
        p = rd.export_rotation_trail(date(2026, 8, 12), date(2026, 8, 19))
        c = p.read_text(encoding="utf-8")
        assert 'class="velocity-arrow"' in c, "Trail should draw a velocity arrow at the head node"

    def test_trail_hover_focus(self, rawstore_tmp_db, monkeypatch):
        c = self._trail(rawstore_tmp_db, monkeypatch)
        assert 'focusTrail' in c, "Trail hover-focus JS should be present"
        assert "'0.15'" in c, "Hover focus should dim non-selected trails to 0.15 opacity"
