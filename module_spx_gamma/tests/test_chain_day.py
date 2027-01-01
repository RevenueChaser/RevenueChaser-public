"""#2014 step 1.9: the SPX Gamma Fetch builds its day from the stored ThetaData chain (``chain_day``), stored as a
marker day (owner's K1), with no provider call. The rows here are invented."""
from __future__ import annotations

import json
import random
from datetime import date
from pathlib import Path

import pytest

from revenuechaser.module_spx_gamma import brier, chain_day, run as spx_run, store as spx_store
from revenuechaser.module_spx_gamma.normalize import compute_positioning_deltas, day_source, normalize_snapshot
from revenuechaser.module_spx_gamma.scenarios import REPORT_AS_OF
from revenuechaser.module_spx_gamma.snapshot import SnapshotError

SESSION = date(2026, 12, 10)          # Thursday
NEXT = date(2026, 12, 11)             # Friday: the target expiry
FAR = date(2027, 1, 15)
SPOT = 6800.0


def row(expiry, strike, call_oi, put_oi, call_gamma_oi, put_gamma_oi, call_charm=10.0, put_charm=4.0,
        call_delta=None, put_delta=None, call_iv=0.2, put_iv=0.22):
    greeks = expiry > SESSION
    return {"session_date": SESSION, "expiry": expiry, "strike": strike, "dte": 1, "dte_days": (expiry - SESSION).days,
            "spot": SPOT, "oi_date": date(2026, 12, 9),
            "call_oi": call_oi, "put_oi": put_oi, "call_volume": 7, "put_volume": 3,
            "call_iv": call_iv if greeks else None, "put_iv": put_iv if greeks else None,
            "call_gamma_oi": call_gamma_oi if greeks else None, "put_gamma_oi": put_gamma_oi if greeks else None,
            "call_gex": call_gamma_oi / 1e4 if greeks else None, "put_gex": put_gamma_oi / 1e4 if greeks else None,
            "call_delta": (call_delta if call_delta is not None else 0.5 * call_oi * 100) if greeks else None,
            "put_delta": (put_delta if put_delta is not None else -0.5 * put_oi * 100) if greeks else None,
            "call_charm": call_charm if greeks else None, "put_charm": put_charm if greeks else None,
            "call_vanna": 2.0 if greeks else None, "put_vanna": 3.0 if greeks else None}


ROWS = [
    row(SESSION, 6800.0, 999, 999, 9e12, -9e12),         # the session's own expiry: settled, no greeks
    row(NEXT, 6700.0, 100, 400, 1e9, -6e9),
    row(NEXT, 6800.0, 300, 300, 4e9, -4e9),
    row(NEXT, 6900.0, 500, 50, 8e9, -1e9),
    row(FAR, 6900.0, 20, 0, 1e9, 0.0),
]


def test_the_day_sums_live_expiries_per_strike_and_drops_the_settled_one():
    raw = chain_day.raw(SESSION, ROWS)
    by = {r["strike"]: r for r in raw["strike_exposure"]["data"]}
    assert set(by) == {6700.0, 6800.0, 6900.0}
    assert by[6900.0]["call_gex"] == pytest.approx((8e9 + 1e9) / 1e4), "both live expiries, never the settled one"
    assert [e["expiry"] for e in raw["expiry_exposure"]["data"]] == [NEXT.isoformat(), FAR.isoformat()]
    assert set(raw["strike_expiry_all"]) == {NEXT.isoformat(), FAR.isoformat()}
    assert raw["spot"] == {"source": chain_day.SOURCE, "value": SPOT}


def test_levels_are_ours_from_the_gamma_per_strike():
    lv = chain_day.raw(SESSION, ROWS)["gex_levels"]["data"]
    assert lv["call_wall"] == 6900.0, "largest call gamma above spot"
    assert lv["put_wall"] == 6700.0, "largest put gamma below spot"
    assert lv["source"].startswith("ours")


def test_the_flip_is_where_the_repriced_book_changes_sign():
    """Puts heavy below spot and calls above: dealer gamma is negative low and positive high, so the zero-gamma level
    lies between, even though the cumulative crossing over strikes may never cross."""
    book = [row(FAR, 6600.0, 0, 5000, 0.0, -1e9), row(FAR, 7000.0, 5000, 0, 1e9, 0.0)]
    flips = chain_day.zero_gamma(book, SPOT, SESSION)
    assert flips and 6600.0 < flips[0] < 7000.0
    assert chain_day.zero_gamma([row(FAR, 6600.0, 0, 5000, 0.0, -1e9)], SPOT, SESSION) == [], "puts only: no zero"


def test_spot_exposure_flips_the_put_charm_and_vanna_to_uws_sign():
    se = {r["strike"]: r for r in chain_day.raw(SESSION, ROWS)["spot_exposure"]["data"]}
    assert se[6800.0]["put_charm_oi"] == -4.0 and se[6800.0]["call_charm_oi"] == 10.0
    assert se[6800.0]["put_vanna_oi"] == -3.0


def test_max_pain_is_the_strike_that_pays_holders_least():
    rows = [{"strike": 90.0, "call_oi": 0, "put_oi": 100}, {"strike": 100.0, "call_oi": 50, "put_oi": 50},
            {"strike": 110.0, "call_oi": 100, "put_oi": 0}]
    assert chain_day.max_pain(rows) == 100.0
    assert chain_day.max_pain([]) is None

    # The sum strike by strike, on whole books; a tie goes to the first row.
    rng = random.Random(7)
    for _ in range(20):
        rows = [{"strike": float(k), "call_oi": rng.randint(0, 9000), "put_oi": rng.choice((None, rng.randint(0, 9000)))} for k in range(6000, 7000, 25)]
        rng.shuffle(rows)
        paid = {r["strike"]: sum((s["call_oi"] or 0) * max(0.0, r["strike"] - s["strike"]) + (s["put_oi"] or 0) * max(0.0, s["strike"] - r["strike"])
                                 for s in rows) for r in rows}
        assert chain_day.max_pain(rows) == min((r["strike"] for r in rows), key=paid.__getitem__)
    assert chain_day.max_pain([{"strike": 110.0, "call_oi": 0, "put_oi": 0}, {"strike": 90.0, "call_oi": 5, "put_oi": 0},
                               {"strike": 80.0, "call_oi": 0, "put_oi": 0}]) == 90.0


def test_contracts_carry_the_delta_of_their_own_volatility_and_no_quote():
    """#3115: 800 of the 1,000 contracts at 6,800 have no greeks, so the stored delta sum over all of them read 0.1."""
    part = {**row(NEXT, 6800.0, 1000, 1000, 4e9, -4e9, call_delta=0.5 * 200 * 100, put_delta=-0.5 * 200 * 100),
            "contracts": 4, "with_greeks": 2}
    chain = chain_day.raw(SESSION, [*ROWS[:2], part, *ROWS[3:]])["target_chain"]["data"]
    call, put = (next(c for c in chain if c["option_symbol"].endswith(k)) for k in ("C06800000", "P06800000"))
    assert (call["delta"], put["delta"]) == (pytest.approx(0.5, abs=0.02), pytest.approx(-0.5, abs=0.02))
    assert call["open_interest"] == 1000
    assert "nbbo_bid" not in call, "no quote on this table: the price is modeled"


@pytest.mark.parametrize("session, expiry", [(SESSION, NEXT), (date(2026, 12, 23), date(2026, 12, 24)),
                                             (date(2026, 11, 27), date(2026, 11, 30))],
                         ids=["full day", "expiry on a half day", "quoted on a half day"])
def test_a_contracts_delta_is_the_stored_one_or_the_same_solved_again(session, expiry):
    """#3115: every delta solved again on a 24-hour clock moved the 25-delta put of 21 Dec 2026 one strike."""
    from revenuechaser.rcdata.build.options import alpaca_chain, thetadata_spx_chain
    solved, _ = alpaca_chain.ours(SPOT, 6850.0, expiry, "C", 12.0, thetadata_spx_chain.quote_at(session))

    def delta(with_greeks, stored):
        r = {**row(expiry, 6850.0, 100, 100, 1e9, -1e9, call_iv=solved["iv"], call_delta=stored * 100 * 100),
             "session_date": session, "dte_days": (expiry - session).days, "contracts": 4, "with_greeks": with_greeks}
        chain = chain_day.raw(session, [r])["option_chain"]["data"]
        return next(c["delta"] for c in chain if c["option_symbol"].endswith("C06850000"))

    assert delta(4, 0.31) == pytest.approx(0.31), "every contract has greeks: the stored delta as it is"
    assert delta(2, 0.31) == pytest.approx(solved["delta"], abs=1e-6), "one without: the store's own clock"


def test_a_session_with_no_live_expiry_is_no_day():
    assert chain_day.raw(SESSION, [ROWS[0]]) is None


def test_the_cards_read_oi_mode_on_a_chain_day():
    raw = chain_day.raw(SESSION, ROWS)
    raw["_meta"] = {"effective_date": SESSION.isoformat(), "origin": chain_day.ORIGIN,
                    "api_snapshot_time": chain_day.snapshot_time(SESSION)}
    snap = normalize_snapshot(raw, SESSION.isoformat())
    assert snap["charm_mode"] == snap["vanna_mode"] == "open_interest"
    assert snap["current_level"] == SPOT


@pytest.fixture
def chain_store(monkeypatch):
    asked: list[date] = []

    def chain(d):
        asked.append(d)
        return [dict(r) for r in ROWS] if d == SESSION else []
    monkeypatch.setattr(chain_day, "chain", chain)
    monkeypatch.setattr(spx_run, "today_ny", lambda: date(2026, 12, 11))

    def no_uw(*a, **k):
        raise AssertionError("the chain Fetch calls no provider")
    monkeypatch.setattr(spx_run, "UWClient", no_uw)
    monkeypatch.setattr(spx_run, "fetch_snapshot", no_uw)
    return asked


@pytest.mark.chain_fetch
def test_a_fetch_stores_a_marker_day_of_the_newest_chain_session_and_builds_it(tmp_path, chain_store):
    out = spx_run.run("2026-12-11", data_root=tmp_path)
    manifest = spx_store.raw_manifest(SESSION.isoformat())
    assert manifest["origin"] == chain_day.ORIGIN and manifest["source"] == "thetadata/spx_chain"
    assert spx_store.raw_files(SESSION.isoformat()) == {}, "a marker: the chain is read at render time"
    assert out["latest"]["effective_date"] == SESSION.isoformat() and out["fetched"] is True
    assert out["snapshot"]["levels"]["upper_resistance_band"] == 6900.0
    assert chain_store[:2] == [date(2026, 12, 11), SESSION], "today first, then back to the newest session held"


def _migration(page: str) -> str:
    return page.split("Level Migration vs Prior Snapshot")[1].split("<h2>")[0]


def _older_folder(root, day: str) -> None:
    """A snapshot file of an earlier day whose levels no test day has."""
    folder = root / "parsed" / day
    folder.mkdir(parents=True)
    (folder / "snapshot.json").write_text(json.dumps(
        {"asof_date": day, "spot_source": chain_day.SOURCE, "levels": {"upper_resistance_band": 1234.0}}), encoding="utf-8")


@pytest.mark.chain_fetch
def test_the_levels_are_compared_with_the_session_before_though_only_the_backfill_stored_it(tmp_path, monkeypatch):
    """#2833: 17 Dec was compared with 15 Dec, because the 16th was stored by the backfill and had no snapshot file."""
    lower = [{**r, "session_date": date(2026, 12, 9), "strike": r["strike"] - 100} for r in ROWS]
    held = {SESSION: ROWS, date(2026, 12, 9): lower}
    monkeypatch.setattr(chain_day, "chain", lambda d: [dict(r) for r in held.get(d, [])])
    monkeypatch.setattr(spx_run, "today_ny", lambda: date(2026, 12, 11))
    _older_folder(tmp_path, "2026-12-08")
    out = spx_run.run("2026-12-11", data_root=tmp_path)
    assert not (tmp_path / "parsed" / "2026-12-09").exists(), "the backfill leaves no snapshot file"
    table = _migration(Path(out["paths"]["report_html"]).read_text(encoding="utf-8"))
    assert "<th>2026-12-10</th><th>2026-12-09</th>" in table and "This Week" not in table
    assert "6,900" in table and "6,800" in table and "+100.0" in table and "1,234" not in table


@pytest.mark.chain_fetch
def test_the_backfill_comes_before_the_page_and_its_failure_never_costs_the_page(tmp_path, chain_store, monkeypatch):
    """#2833: after the page was written, the session before came too late for its table."""
    pages: list[list] = []

    def broken(*a, **k):
        pages.append(list(tmp_path.glob("reports/*/section.html")))
        raise RuntimeError("no history")
    monkeypatch.setattr(spx_run, "_backfill_chain_history", broken)
    out = spx_run.run("2026-12-11", data_root=tmp_path)
    assert pages == [[]], "no page yet when the backfill runs"
    assert out["fetched"] is True and Path(out["paths"]["report_html"]).exists()
    assert SESSION.isoformat() in spx_store.gex_days(), "the day's own record is the build's"


@pytest.mark.chain_fetch
@pytest.mark.parametrize("before", [None, "uw"])
def test_with_no_session_before_of_the_same_source_the_table_says_so(tmp_path, chain_store, before):
    """An older day, or the session before from another provider, is not compared (#2833)."""
    _older_folder(tmp_path, "2026-12-08")
    if before:
        _older_folder(tmp_path, "2026-12-09")
        file = tmp_path / "parsed" / "2026-12-09" / "snapshot.json"
        file.write_text(file.read_text(encoding="utf-8").replace(chain_day.SOURCE, "uw"), encoding="utf-8")
    out = spx_run.run("2026-12-11", data_root=tmp_path)
    part = _migration(Path(out["paths"]["report_html"]).read_text(encoding="utf-8"))
    assert "No earlier day of the same source." in part and "<table" not in part and "1,234" not in part


@pytest.mark.chain_fetch
def test_a_refresh_of_a_marker_day_reads_the_chain_again(tmp_path, chain_store):
    spx_run.run("2026-12-11", data_root=tmp_path)
    again = spx_run.refresh(SESSION.isoformat(), data_root=tmp_path)
    assert again["snapshot"]["levels"]["lower_support_band"] is not None


@pytest.mark.chain_fetch
def test_a_fetch_with_no_chain_session_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(chain_day, "chain", lambda d: [])
    with pytest.raises(SnapshotError, match="holds no session"):
        spx_run.run("2026-12-11", data_root=tmp_path)


def test_the_deltas_restart_at_the_uw_to_chain_seam():
    """K6: a chain day's 1D/1W deltas compare only chain days; a record with no source is a UW day."""
    hist = {"2026-12-04": {"net_gex_oi": 50.0, "is_friday_close": True},             # UW, no source
            "2026-12-09": {"net_gex_oi": 90.0, "source": "uw"},
            "2026-12-10": {"net_gex_oi": 70.0, "source": "chain"}}
    out = compute_positioning_deltas(100.0, "net_gex_oi", hist, asof="2026-12-11", source="chain")
    assert out["delta_1d"] == 30.0 and out["delta_1w"] is None
    first = compute_positioning_deltas(100.0, "net_gex_oi", hist, asof="2026-12-10", source="chain")
    assert first["delta_1d"] is None, "the first chain day has no earlier chain day"
    uw = compute_positioning_deltas(100.0, "net_gex_oi", hist, asof="2026-12-11", source="uw")
    assert uw["delta_1d"] == 10.0 and uw["delta_1w"] == 50.0


def test_a_chain_day_record_carries_its_source():
    assert day_source({"spot_source": "thetadata/spx_chain"}) == "chain"
    assert spx_run.gex_record({"spot_source": "thetadata/spx_chain"}, "2026-12-10")["source"] == "chain"
    assert spx_run.gex_record({}, "2026-12-10")["source"] == "uw"


def test_an_unknown_fetch_source_never_reaches_the_uw_fetch(monkeypatch):
    """#2168: only "uw" reaches the UW fetch; a mistyped value fetched from UW and was stamped "+thetadata"."""
    monkeypatch.setattr(spx_run, "FETCH_SOURCE", "Chain")
    called = []
    monkeypatch.setattr(spx_run, "fetch_snapshot", lambda *a, **k: called.append(a))
    uw = type("UW", (), {"key": "set"})()          # a keyed client: the base reached the UW fetch with it
    with pytest.raises(ValueError, match="RC_SPX_FETCH_SOURCE"):
        spx_run.run("2099-01-02", uw=uw, force=True)
    assert called == []


def test_the_brier_scorecard_restarts_on_the_chain(monkeypatch):
    """K6: the chain fetch scores under its own rule, so UW-era records stay for the audit, uncounted."""
    monkeypatch.setattr(spx_run, "FETCH_SOURCE", "chain")
    rule = brier.current_rule()
    assert rule != REPORT_AS_OF and rule.startswith(REPORT_AS_OF)
    old = {"date": "2026-12-01", "brier": 0.5, "rule": REPORT_AS_OF}
    assert brier.scored_under_current_rule([old]) == []


# ── M3 5-A (12.2-F2): every Vanna/Charm reader uses the day's mode; a chain day carries OI fields only ──────────
def _chain_snapshot(rows=ROWS):
    raw = chain_day.raw(SESSION, rows)
    raw["_meta"] = {"effective_date": SESSION.isoformat(), "origin": chain_day.ORIGIN,
                    "api_snapshot_time": chain_day.snapshot_time(SESSION)}
    return normalize_snapshot(raw, SESSION.isoformat())


def test_vanna_card_reads_oi_rows():
    from revenuechaser.module_spx_gamma.summary import build_summary
    snap = _chain_snapshot()
    assert snap["vanna_at_spot"] is not None, "the OI vanna at spot, not None from the missing volume fields"
    vanna = {c["title"]: c for c in build_summary(snap)}["Vanna"]
    assert vanna["signal"]["label"] in ("Short", "Long")
    total = dict((r[0], r[1]) for r in vanna["rows"])["Net Vanna"]
    assert total not in ("$0", "+$0"), "the total reads the OI fields"


def test_snapshot_net_vanna_is_the_oi_sum_on_a_chain_day():
    snap = _chain_snapshot()
    expected = sum((r.get("call_vanna_oi") or 0) + (r.get("put_vanna_oi") or 0) for r in snap["spot_exposures"])
    assert expected != 0
    assert snap["net_vanna"] == pytest.approx(expected), "not the 0.0 the volume fields sum to"


def test_relations_read_oi_vanna_and_charm_on_a_chain_day():
    from revenuechaser.module_spx_gamma import relations
    snap = _chain_snapshot()
    cards = {c["greek"]: c for c in relations.greek_relations(snap)}
    net_v = sum((r.get("call_vanna_oi") or 0) + (r.get("put_vanna_oi") or 0) for r in snap["spot_exposures"])
    want = "Short vanna" if net_v < 0 else "Long vanna"
    assert cards["Vanna"]["headline"].startswith(want)
    assert cards["Charm"]["headline"] != "Charm — unknown", "the OI charm, not the missing volume leg"


def test_charm_card_on_a_chain_day_reads_positioning_only_and_casts_no_vote():
    from revenuechaser.module_spx_gamma.summary import build_summary
    charm = {c["title"]: c for c in build_summary(_chain_snapshot())}["Charm"]
    assert charm["signal"]["label"] == "Positioning only" and charm["lean"] is None
    assert dict((r[0], r[1]) for r in charm["rows"])["Positioning"] != "N/A"
    assert "imbalance" not in dict((r[0], r[2]) for r in charm["rows"])["Positioning"], "no live leg to compare"


def test_a_chain_day_call_wall_and_magnet_are_not_labelled_provider_levels():
    """#2259 F7: the Put Wall row switched by source, the Call Wall row said "Provider GEX Level" on a chain day."""
    from revenuechaser.module_spx_gamma import render
    rows = {d["level"]: d for d in render.build_context(_chain_snapshot())["details"]}
    assert rows["Call Wall"]["ref"] == "Chain GEX Level" and "ThetaData" in rows["Call Wall"]["method"]
    assert "Provider" not in rows["Gamma Magnet"]["method"] and "ThetaData" in rows["Gamma Magnet"]["method"]
    flips = render._flip_methods(_chain_snapshot())
    assert flips[0]["method"].startswith("Chain flip")
    assert not any("UW" in f["method"] or "UW" in f["note"] for f in flips[:2])
    # Same chain day, F4 guard (green on base alone, so it rides here): F4 exempts a chain day, whose book was
    # priced at the chain's spot and whose spot marks the day, even once the store has the close.
    raw = chain_day.raw(SESSION, ROWS)
    raw["_meta"] = {"effective_date": SESSION.isoformat(), "origin": chain_day.ORIGIN,
                    "api_snapshot_time": chain_day.snapshot_time(SESSION)}
    raw["ohlc"] = {"source": "rcdata:market_series SPX", "data": [
        {"date": SESSION.isoformat(), "open": SPOT, "high": SPOT + 9.0, "low": SPOT - 9.0, "close": SPOT + 5.0}]}
    snap = normalize_snapshot(raw, SESSION.isoformat())
    assert snap["current_level"] == SPOT
    assert day_source(snap) == "chain" and spx_run.gex_record(snap, SESSION.isoformat())["source"] == "chain"


def test_a_chain_day_names_thetadata_in_every_note_and_never_uw_as_the_source():
    """#2709: the structures, the butterfly, the dealer book, the walls, the flips and the charm caveat named UW."""
    import re
    from revenuechaser.module_spx_gamma import render
    from revenuechaser.module_spx_gamma.charts import position_map
    quarter = row(NEXT, 6950.0, 100, 100, 1e8, -1e8, call_delta=2500.0, put_delta=-2500.0)     # 25 delta: a skew
    snap = _chain_snapshot(ROWS + [quarter])
    assert snap["iron_butterfly"] and snap["dealer_book"] and snap["session_flow"] and snap["skew"], "the notes read"
    snap["candles"] = [{"date": d, "open": SPOT, "high": SPOT, "low": SPOT, "close": SPOT}
                       for d in ("2026-12-09", "2026-12-10")]
    assert "Option levels: ThetaData evening chain" in position_map.build(snap).to_json()
    assert render._structures(snap)["label"].startswith("Report structure, not advice: the stored ThetaData chain table")
    for text in (render.render_html(snap), render.render_markdown(snap)):
        assert "modeled (Black-Scholes on the chain's IV)" in text.replace("&#39;", "'")
        assert "our own Black-Scholes charm summed over the ThetaData chain" in text
        shown = re.sub(r"<style.*?</style>|<script.*?</script>|<!--.*?-->|<[^>]+>", " ", text, flags=re.S)
        # Left on purpose: "UW units", the scale's name (#2259 F1, avo 18 Dec 2026), and the Fetch help's history line.
        shown = shown.replace("came from Unusual Whales", "")
        assert re.findall(r".{0,40}(?:\bUW\b(?! units)|Unusual Whales).{0,40}", shown) == []


# ── #2765: one reading of the charm sign on a ThetaData day, the dealer book's ──────────────────────────────────


@pytest.mark.parametrize("side, strike, word", [("call", 6900.0, "buy"), ("call", 6700.0, "sell"),
                                                ("put", 6900.0, "sell"), ("put", 6700.0, "buy")])
def test_one_contract_reads_the_same_way_in_the_cards_the_session_table_and_the_dealer_book(side, strike, word):
    """Dealers long a call above spot lose delta as time passes and buy; a short put at that strike is the mirror."""
    from revenuechaser.module_spx_gamma import relations
    from revenuechaser.module_spx_gamma.summary import build_summary
    from revenuechaser.rcdata.build.options.ibkr_spx_chain import charm_vanna
    charm, _ = charm_vanna(SPOT, strike, 1 / 365.0, 0.2, side[0].upper())
    oi = {"call": 0, "put": 0, side: 100}
    book = row(NEXT, strike, oi["call"], oi["put"], 1e9, -1e9, call_charm=charm * oi["call"] * 100,
               put_charm=charm * oi["put"] * 100, put_iv=0.2)
    snap = _chain_snapshot([book])
    card = {c["title"]: c for c in build_summary(snap)}["Charm"]
    relation = {c["greek"]: c for c in relations.greek_relations(snap)}["Charm"]
    assert card["narrative"].startswith(f"Positioning only — {word} pressure")
    assert relation["row"][0][2] == f"{word.capitalize()} pressure" and f"mechanical {word}ing" in relation["headline"]
    assert f"dealers {word.upper()}" in relation["english"].replace("mechanically ", "")
    assert f"charm {word}s into the close" in snap["session_flow"][0]["effect"]
    assert f"charm {word}s into expiry" in snap["dealer_book"]["a"]["words"]


def test_the_report_pin_keeps_calls_plus_puts_and_the_page_says_so():
    """The pin's strike is a scenario edge under the report's own sum, so the sign rule leaves it alone (#2765)."""
    from revenuechaser.module_spx_gamma.regime import change_conditions
    from revenuechaser.module_spx_gamma.summary import build_summary
    snap = _chain_snapshot()
    assert snap["charm_pin_report"]["net_charm"] == 14.0, "10 calls + 4 puts"
    card = {c["title"]: c for c in build_summary(snap)}["Charm"]
    assert "charm, calls plus puts," in dict((r[0], r[2]) for r in card["rows"])["Report pin"]
    triggers = [c["trigger"] for c in change_conditions(snap, {}, SESSION.isoformat())]
    assert "The report pin's charm (calls plus puts) changes sign (from plus to minus)" in triggers


def test_a_half_days_chain_is_stamped_1315():
    """#2867: 13:15 and 16:15 New York in one test; the full day alone passes without the fix."""
    assert [chain_day.snapshot_time(d) for d in (date(2026, 12, 24), date(2026, 12, 23))] == [
        "2026-12-24T18:15:00Z", "2026-12-23T21:15:00Z"]
