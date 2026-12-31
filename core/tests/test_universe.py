"""Shared classification universe — membership + filter-field join."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.rcdata.tests import universe_store
from revenuechaser.core import rawstore, universe
from revenuechaser.core.identity import types as id_types


def _seed_universe(rows):
    universe_store.replace([{
        "ticker": r["ticker"], "cik": "", "name": r.get("name") or r["ticker"],
        "market_cap": r.get("market_cap", 1.0e9), "price": 10.0,
        "sector": r.get("sector") or "Technology", "industry": r.get("industry", "x"),
        "ggroup": r.get("ggroup"), "gind": r.get("gind"), "gsubind": r.get("gsubind"),
        "quote": {"symbol": r["ticker"]},
    } for r in rows])


def test_classification_universe_has_no_market_cap_floor(rawstore_tmp_db):
    """avo, 29 Oct 2026: the tier is the whole limit, so the default keeps every cap."""
    _seed_universe([
        {"ticker": "BIG", "market_cap": 400e6},
        {"ticker": "TINY", "market_cap": 50e6},
    ])
    assert universe.DEFAULT_MC_MIN == 0
    assert universe.classification_universe() == ["BIG", "TINY"]


def test_a_caller_can_still_ask_for_a_floor_of_its_own(rawstore_tmp_db):
    """The parameter stays for --floor and the Co-movement setting, it is only no longer the default."""
    _seed_universe([
        {"ticker": "BIG", "market_cap": 400e6},
        {"ticker": "TINY", "market_cap": 50e6},
    ])
    assert universe.classification_universe(mc_min=300_000_000) == ["BIG"]


def test_filter_fields_joins_name_gics_and_index(rawstore_tmp_db, monkeypatch):
    _seed_universe([{"ticker": "NVDA", "name": "NVIDIA Corporation",
                     "market_cap": 1e12, "sector": "Technology", "industry": "Semiconductors"}])
    from revenuechaser.core import spine_reads           # the badges are the spine's members (#642 PR 6)
    monkeypatch.setattr(spine_reads, "membership", lambda *a, **k: [{"index_slug": "sp500", "ticker": "NVDA"}])
    meta = universe.filter_fields(["NVDA", "MISSING"])
    assert meta["NVDA"]["name"] == "NVIDIA Corporation"
    assert meta["NVDA"]["market_cap"] == 1e12
    assert meta["NVDA"]["sector"] == "Technology"
    assert "S&P 500" in (meta["NVDA"]["index"] or [])
    assert meta["MISSING"]["ticker"] == "MISSING"
    assert meta["MISSING"]["name"] == "MISSING"


def test_filter_fields_takes_the_earnings_date_from_the_calendar(rawstore_tmp_db, monkeypatch):
    """#3021: the date came from Asymmetric Growth's score table, so a name that board does not score (AZN) had none and
    an earnings filter left it out. A name's date of an old scan is not used either."""
    from revenuechaser.core import config, earnings_dates
    from revenuechaser.rcdata import needs
    _seed_universe([{"ticker": t} for t in ("AZN", "NVDA", "OLD")])
    rawstore.write_rows("ticker_scores", [{"ticker": "NVDA", "earnings_date": 1.0}, {"ticker": "OLD", "earnings_date": 1.0}])
    (config.MARKET_DIR / "fundamentals.duckdb").touch()
    monkeypatch.setattr(earnings_dates.calendar, "today_ny", lambda: date(2026, 12, 28))
    events = [{"ticker": t, "report_date": day, "source": earnings_dates.FINNHUB_CALENDAR_SOURCE,
               "source_as_of": "2026-12-28"} for t, day in (("AZN", "2027-02-10"), ("NVDA", "2027-02-24"), ("OFF", "2026-12-29"))]
    asked = []

    def ask(need, **params):
        asked.append(need)
        if len(asked) == 1:
            raise RuntimeError("the file is being swapped")
        return needs.Answer(need=need, rows=events if need == "fundamentals.earnings_event" else [], state="fresh",
                            freshness={"as_of_session": None}, coverage={}, provenance=[], status="ok")
    monkeypatch.setattr(needs, "ask", ask)

    def dates():
        return {t: r["earnings_date"] for t, r in universe.filter_fields(["AZN", "NVDA", "OLD", "OFF"]).items()}
    assert set(dates().values()) == {None}                       # a failed read gives no date and is not kept
    right = {"AZN": earnings_dates.epoch(date(2027, 2, 10)), "NVDA": earnings_dates.epoch(date(2027, 2, 24)),
             "OLD": None, "OFF": earnings_dates.epoch(date(2026, 12, 29))}       # OFF is not on the spine
    assert dates() == right
    n = len(asked)
    assert dates() == right and len(asked) == n                  # kept until the file or the day changes


# ── spine reader contract (plan SC1 / filters S1) ───────────────────────────
def _seed_theme_run(run="r1"):
    rawstore.write_rows("theme_runs", [{"id": run, "created_at": "x", "k_fine": 2,
                                        "k_medium": 2, "k_coarse": 2,
                                        "jaccard": 1.0, "is_current": 1}])
    p = f"{run}:"
    rawstore.write_rows("relatedness_themes", [
        # coarse named after a GICS sector with a numeric suffix (today's harm)
        {"theme_id": p + "c1", "level": "coarse", "parent_id": "", "label": "Financials (2)", "size": 3},
        {"theme_id": p + "c2", "level": "coarse", "parent_id": "", "label": "Gold Miners", "size": 1},
        {"theme_id": p + "m1", "level": "medium", "parent_id": p + "c1", "label": "Regional Lending", "size": 2},
        {"theme_id": p + "m2", "level": "medium", "parent_id": p + "c1", "label": "Card Networks", "size": 1},
        {"theme_id": p + "m3", "level": "medium", "parent_id": p + "c2", "label": "Precious Metals", "size": 1},
        {"theme_id": p + "f1", "level": "fine", "parent_id": p + "m1", "label": "Community Banks", "size": 2},
        {"theme_id": p + "f2", "level": "fine", "parent_id": p + "m2", "label": "Payments", "size": 1},
        {"theme_id": p + "f3", "level": "fine", "parent_id": p + "m3", "label": "Gold (2)", "size": 1},
    ])
    rawstore.write_rows("relatedness_theme_members", [
        {"ticker": "FITB", "theme_id": p + "f1", "weight": 1.0},
        {"ticker": "HBAN", "theme_id": p + "f1", "weight": 1.0},
        {"ticker": "V", "theme_id": p + "f2", "weight": 1.0},
        {"ticker": "AEM", "theme_id": p + "f3", "weight": 1.0},
        # a member of an older run must not leak in
        {"ticker": "OLD", "theme_id": "r0:f9", "weight": 1.0},
    ])


def test_filter_fields_carries_the_two_levels(rawstore_tmp_db):
    _seed_universe([{"ticker": "AEM", "sector": "Basic Materials", "industry": "Gold"}])
    row = universe.filter_fields(["AEM"])["AEM"]
    assert row["sector"] == "Basic Materials"
    assert row["industry"] == "Gold"
    assert row["gics"] == ["Basic Materials", "Gold"]
    assert "industry_group" not in row and "sub_industry" not in row


def test_filter_fields_adds_the_gics_industry_and_sub_industry_codes(rawstore_tmp_db):
    """K6: Compustat's ``gind`` / ``gsubind`` extend the path; a row without them keeps two levels."""
    _seed_universe([{"ticker": "MSFT", "sector": "Technology", "industry": "Software & Services",
                     "ggroup": "4510", "gind": "451030", "gsubind": "45103020"},
                    {"ticker": "NOSUB", "sector": "Technology", "industry": "Software & Services",
                     "ggroup": "4510", "gind": "451030"},
                    {"ticker": "SIC", "sector": "Technology", "industry": "Software & Services", "ggroup": "4510"}])
    rows = universe.filter_fields(["MSFT", "NOSUB", "SIC"])
    assert rows["MSFT"]["gics"] == ["Technology", "Software & Services", "451030", "45103020"]
    assert rows["NOSUB"]["gics"] == ["Technology", "Software & Services", "451030"]
    assert rows["SIC"]["gics"] == ["Technology", "Software & Services"]


def test_classification_universe_rows_carry_the_gics_codes(rawstore_tmp_db):
    _seed_universe([{"ticker": "MSFT", "ggroup": "4510", "gind": "451030", "gsubind": "45103020"},
                    {"ticker": "BARE"}])
    rows = {r["ticker"]: r for r in universe.classification_universe_rows()}
    assert (rows["MSFT"]["ggroup"], rows["MSFT"]["gind"], rows["MSFT"]["gsubind"]) == ("4510", "451030", "45103020")
    assert (rows["BARE"]["ggroup"], rows["BARE"]["gind"], rows["BARE"]["gsubind"]) == (None, None, None)
    assert "industry_group" not in rows["MSFT"] and "sub_industry" not in rows["MSFT"]


def test_filter_fields_normalises_an_old_gics_sector_to_the_morningstar_name(rawstore_tmp_db):
    _seed_universe([{"ticker": "AEM", "sector": "Materials", "industry": "Gold"},
                    {"ticker": "FITB", "sector": "Financials", "industry": "Banks - Regional"}])
    rows = universe.filter_fields(["AEM", "FITB"])
    assert rows["AEM"]["gics"] == ["Basic Materials", "Gold"] and rows["AEM"]["sector"] == "Basic Materials"
    assert rows["FITB"]["gics"] == ["Financial Services", "Banks - Regional"]


def test_filter_fields_gives_a_ticker_with_no_industry_a_sector_only_path(rawstore_tmp_db):
    _seed_universe([{"ticker": "NOIND", "sector": "Energy", "industry": ""}])
    row = universe.filter_fields(["NOIND"])["NOIND"]
    assert row["industry"] == "" and row["gics"] == ["Energy", ""]


def test_filter_fields_trims_the_stored_industry_text(rawstore_tmp_db):
    _seed_universe([{"ticker": "XOM", "sector": "Energy", "industry": "  Oil & Gas E&P "}])
    row = universe.filter_fields(["XOM"])["XOM"]
    assert row["industry"] == "Oil & Gas E&P" and row["gics"] == ["Energy", "Oil & Gas E&P"]


def test_theme_catalog_is_the_pinned_run_only_with_display_fixes(rawstore_tmp_db):
    _seed_theme_run()
    cat = universe.theme_catalog()
    assert set(cat) == {f"r1:{x}" for x in ("c1", "c2", "m1", "m2", "m3", "f1", "f2", "f3")}
    # A GICS-sector coarse label is replaced by its largest medium child's label.
    assert cat["r1:c1"]["label"] == "Regional Lending"
    assert cat["r1:c1"]["level"] == "coarse" and cat["r1:c1"]["parent"] == ""
    assert cat["r1:c2"]["label"] == "Gold Miners"
    # " (n)" is dropped when the bare label is unique.
    assert cat["r1:f3"]["label"] == "Gold"
    assert cat["r1:f1"]["parent"] == "r1:m1"


def test_a_coarse_theme_named_like_a_morningstar_sector_reads_as_its_largest_medium_child(rawstore_tmp_db):
    rawstore.write_rows("theme_runs", [{"id": "r2", "created_at": "x", "k_fine": 1, "k_medium": 2, "k_coarse": 2,
                                        "jaccard": 1.0, "is_current": 1}])
    rawstore.write_rows("relatedness_themes", [
        {"theme_id": "r2:c1", "level": "coarse", "parent_id": "", "label": "Healthcare (3)", "size": 3},
        {"theme_id": "r2:c2", "level": "coarse", "parent_id": "", "label": "Consumer Cyclical", "size": 3},
        {"theme_id": "r2:c3", "level": "coarse", "parent_id": "", "label": "Health Care (4)", "size": 3},
        {"theme_id": "r2:m1", "level": "medium", "parent_id": "r2:c1", "label": "Biotech Tools", "size": 2},
        {"theme_id": "r2:m2", "level": "medium", "parent_id": "r2:c1", "label": "Devices", "size": 1},
        {"theme_id": "r2:m3", "level": "medium", "parent_id": "r2:c2", "label": "Autos", "size": 2},
        {"theme_id": "r2:m4", "level": "medium", "parent_id": "r2:c3", "label": "Hospitals", "size": 2},
    ])
    cat = universe.theme_catalog()
    assert cat["r2:c1"]["label"] == "Biotech Tools"
    assert cat["r2:c2"]["label"] == "Autos"
    assert cat["r2:c3"]["label"] == "Hospitals"          # a run built before the rename: the GICS spelling too


@pytest.mark.parametrize("old_name", ["Information Technology", "Consumer Discretionary", "Consumer Staples",
                                      "Financials", "Health Care", "Materials"])
def test_every_old_gics_sector_spelling_still_reads_as_a_sector_name_in_a_stored_theme_run(rawstore_tmp_db, old_name):
    rawstore.write_rows("theme_runs", [{"id": "r3", "created_at": "x", "k_fine": 1, "k_medium": 1, "k_coarse": 1,
                                        "jaccard": 1.0, "is_current": 1}])
    rawstore.write_rows("relatedness_themes", [
        {"theme_id": "r3:c1", "level": "coarse", "parent_id": "", "label": old_name, "size": 2},
        {"theme_id": "r3:m1", "level": "medium", "parent_id": "r3:c1", "label": "Child", "size": 2}])
    assert universe.theme_catalog()["r3:c1"]["label"] == "Child"


def test_a_sector_coarse_run_keeps_its_sector_names(rawstore_tmp_db):
    """#108 card "Sektörden coarse": a run whose coarse level IS the sectors (``<run>:sec-<slug>`` ids) shows them
    as they are; only an NMF coarse that happens to carry a sector name reads as its largest medium child."""
    rawstore.write_rows("theme_runs", [{"id": "r4", "created_at": "x", "k_fine": 1, "k_medium": 3, "k_coarse": 3,
                                        "jaccard": 1.0, "is_current": 1}])
    rawstore.write_rows("relatedness_themes", [
        {"theme_id": "r4:sec-technology", "level": "coarse", "parent_id": "", "label": "Technology", "size": 3},
        {"theme_id": "r4:sec-unclassified", "level": "coarse", "parent_id": "", "label": "Unclassified", "size": 1},
        {"theme_id": "r4:c9", "level": "coarse", "parent_id": "", "label": "Energy", "size": 2},
        {"theme_id": "r4:m1", "level": "medium", "parent_id": "r4:sec-technology", "label": "Semis", "size": 3},
        {"theme_id": "r4:m2", "level": "medium", "parent_id": "r4:sec-unclassified", "label": "Shells", "size": 1},
        {"theme_id": "r4:m3", "level": "medium", "parent_id": "r4:c9", "label": "Drillers", "size": 2},
    ])
    cat = universe.theme_catalog()
    assert cat["r4:sec-technology"]["label"] == "Technology"
    assert cat["r4:sec-unclassified"]["label"] == "Unclassified"
    assert cat["r4:c9"]["label"] == "Drillers"


def test_filter_fields_carries_theme_ids_for_every_level(rawstore_tmp_db):
    _seed_universe([{"ticker": t} for t in ("FITB", "AEM", "NOPROF")])
    _seed_theme_run()
    rows = universe.filter_fields(["FITB", "AEM", "NOPROF"])
    assert sorted(rows["FITB"]["theme_ids"]) == ["r1:c1", "r1:f1", "r1:m1"]
    assert sorted(rows["AEM"]["theme_ids"]) == ["r1:c2", "r1:f3", "r1:m3"]
    assert rows["NOPROF"]["theme_ids"] == []          # explicit "Unthemed"


def test_no_pinned_run_means_no_themes_not_a_crash(rawstore_tmp_db):
    _seed_universe([{"ticker": "AEM"}])
    assert universe.theme_catalog() == {}
    assert universe.filter_fields(["AEM"])["AEM"]["theme_ids"] == []


def test_universe_counts_are_all_caps_and_the_classified_slice(rawstore_tmp_db):
    """With no floor (the default) nothing is below it, and a NULL cap is kept just as the universe keeps it."""
    _seed_universe([{"ticker": "BIG", "market_cap": 4e8},
                    {"ticker": "TINY", "market_cap": 5e7},
                    {"ticker": "NOCAP", "market_cap": None}])
    c = universe.universe_counts()
    assert c == {"scanned_total": 3, "classification_total": 3, "operating_total": 3, "floor_total": 3,
                 "funds_etfs": 0, "spacs": 0, "other_securities": 0, "unknown_type": 3,
                 "below_floor": 0, "no_market_cap": 0,
                 "floor": 0}


def test_the_funnel_and_the_universe_are_the_same_set(rawstore_tmp_db):
    """The funnel's last line is what the boards read, at any floor (the C2 lesson: never report another set)."""
    _seed_universe([{"ticker": "BIG", "market_cap": 4e8},
                    {"ticker": "TINY", "market_cap": 5e7},
                    {"ticker": "NOCAP", "market_cap": None}])
    for mc_min in (0, 1e7, 3e8, 1e9):
        c = universe.universe_counts(mc_min=mc_min)
        assert c["classification_total"] == len(universe.classification_universe(mc_min)), mc_min
        assert c["operating_total"] == len(universe.classification_universe(mc_min, operating_only=True)), mc_min
        assert c["scanned_total"] == c["below_floor"] + c["no_market_cap"] + c["floor_total"], mc_min


def test_universe_counts_still_split_by_an_explicit_floor(rawstore_tmp_db):
    """The funnel machinery stays for the callers that pass a floor (--floor, the Co-movement setting)."""
    _seed_universe([{"ticker": "BIG", "market_cap": 4e8},
                    {"ticker": "TINY", "market_cap": 5e7},
                    {"ticker": "NOCAP", "market_cap": None}])
    c = universe.universe_counts(mc_min=300_000_000)
    assert c["below_floor"] == 1 and c["no_market_cap"] == 1
    assert c["floor_total"] == 1 and c["classification_total"] == 1
    assert c["floor"] == 300_000_000


# ── R3 (#86): an unknown GICS value reads Unclassified (never the legacy "Other") ─────────────
def test_filter_fields_reads_an_unknown_sector_as_unclassified(rawstore_tmp_db):
    universe_store.replace([
        {"ticker": "LEG", "name": "Legacy", "market_cap": 1e9, "sector": "Other", "industry": "Other",
         "quote": {}},                                                                  # vendor fallback
        {"ticker": "MAS", "name": "Master", "market_cap": 1e9, "sector": "Unclassified",
         "industry": "Unclassified", "quote": {}},
        {"ticker": "NUL", "name": "Blank", "market_cap": 1e9, "sector": None, "industry": None, "quote": {}},
        {"ticker": "PART", "name": "Part", "market_cap": 1e9, "sector": "Financial Services",
         "industry": "Unclassified", "quote": {}},
    ])
    rows = universe.filter_fields(["LEG", "MAS", "NUL", "PART", "MISSING"])
    for t in ("LEG", "MAS", "NUL", "MISSING"):
        assert rows[t]["sector"] == "Unclassified", t
        assert rows[t]["gics"][0] == "Unclassified", t
        assert "Other" not in rows[t]["gics"], t
    assert rows["MAS"]["gics"] == ["Unclassified"] * 2
    assert rows["LEG"]["gics"] == ["Unclassified"] * 2           # the legacy ``Other`` industry too
    assert rows["NUL"]["gics"] == ["Unclassified", ""]
    assert rows["PART"]["sector"] == "Financial Services"
    assert rows["PART"]["gics"] == ["Financial Services", "Unclassified"]


def test_a_coarse_theme_named_like_the_unknown_bucket_is_replaced_by_its_child(rawstore_tmp_db):
    rawstore.write_rows("theme_runs", [{"id": "r1", "created_at": "x", "k_fine": 1, "k_medium": 1,
                                        "k_coarse": 1, "jaccard": 1.0, "is_current": 1}])
    rawstore.write_rows("relatedness_themes", [
        {"theme_id": "r1:c1", "level": "coarse", "parent_id": "", "label": "Unclassified (3)", "size": 3},
        {"theme_id": "r1:c2", "level": "coarse", "parent_id": "", "label": "Other", "size": 3},
        {"theme_id": "r1:m1", "level": "medium", "parent_id": "r1:c1", "label": "Shell Companies", "size": 3},
        {"theme_id": "r1:m2", "level": "medium", "parent_id": "r1:c2", "label": "Misc Holdings", "size": 3},
    ])
    cat = universe.theme_catalog()
    assert cat["r1:c1"]["label"] == "Shell Companies"
    assert cat["r1:c2"]["label"] == "Misc Holdings"


# ── security-type filter (#87, Identity R4) ─────────────────────────────────


def test_type_groups_are_disjoint_and_cover_exactly_the_excluded_types():
    keys = [k for k, _label, _types in universe.TYPE_GROUPS]
    assert len(keys) == len(set(keys))
    union: set = set()
    for _k, _label, group in universe.TYPE_GROUPS:
        assert not (union & group), "a type may be in only one funnel row"
        union |= group
    assert union == id_types.EXCLUDED_TYPES      # a new excluded type needs a funnel row






def test_each_board_has_a_type_filter_default_that_keeps_its_old_set():
    """The plan's table: the boards that read company data screen operating types, Co-movement and 13F all."""
    d = universe.BOARD_OPERATING_ONLY
    for board in ("module_fundamentals", "module_swing_potential", "module_asymmetric_growth",
                  "module_relatedness", "module_value_chain"):
        assert d[board] is True, board
    for board in ("module_comovement", "module_sec_13f"):
        assert d[board] is False, board


def test_every_board_that_reads_the_universe_has_a_decided_type_filter_default():
    """PR 2 review S2: no board reaches its default through the ``.get`` fallback."""
    from revenuechaser.module_settings import boards
    # #642 N1: the universe is a served need, not a store table a board names, so the readers are the boards whose
    # own record names it (``identity.universe``), which is also what the Settings card draws.
    readers = {e["key"] for e in boards.BOARD_INPUTS
               if "identity.universe" in boards._needs_of(e["key"])["needs"]}
    assert readers, "the registry names the universe's readers"
    assert readers <= set(universe.BOARD_OPERATING_ONLY), sorted(readers - set(universe.BOARD_OPERATING_ONLY))
    assert universe.BOARD_OPERATING_ONLY["module_sector_rotation"] is False








def test_a_missing_security_master_table_leaves_the_universe_unfiltered(tmp_path):
    """``rawstore.query`` answers [] for a missing table: a JOIN would empty the universe."""
    _seed_universe([{"ticker": "AAA", "market_cap": 2e9}, {"ticker": "BBB", "market_cap": 1e9}])
    assert not any(universe._security_types().values())     # every name untyped, none typed by the master
    assert universe.classification_universe() == ["AAA", "BBB"]
    assert universe.excluded_tickers() == set()
    c = universe.universe_counts()
    assert c["classification_total"] == c["operating_total"] == c["floor_total"] == 2
    assert c["funds_etfs"] == c["spacs"] == c["other_securities"] == 0
    assert c["unknown_type"] == 2             # nothing is typed, nothing is hidden


def test_an_empty_security_master_table_leaves_the_universe_unfiltered(rawstore_tmp_db):
    _seed_universe([{"ticker": "AAA", "market_cap": 2e9}])
    assert universe.classification_universe() == ["AAA"]










# ── R5 (#88): screeners read the spine GICS ─────────────────────────────────
def test_spine_gics_reads_the_universe_and_marks_unknown_names_unclassified(rawstore_tmp_db):
    _seed_universe([
        {"ticker": "NVDA", "sector": "Technology", "industry": "Semiconductors"},
        {"ticker": "OLD", "sector": "Other", "industry": ""},   # legacy unknown spelling
        {"ticker": "GAP", "sector": "Energy", "industry": "Other"},
    ])
    g = universe.spine_gics()
    assert g["NVDA"].sector == "Technology"
    assert g["NVDA"].industry == "Semiconductors"
    assert (g["OLD"].sector, g["OLD"].industry) == ("Unclassified", "Unclassified")
    assert (g["GAP"].sector, g["GAP"].industry) == ("Energy", "Unclassified")
    # a ticker without a row is Unclassified at both levels, never a vendor guess
    miss = universe.gics_of("MISSING", g)
    assert (miss.sector, miss.industry) == ("Unclassified",) * 2
    assert universe.gics_of("nvda", g).sector == "Technology"


def test_spine_gics_normalises_an_old_gics_sector_spelling(rawstore_tmp_db):
    _seed_universe([{"ticker": "NVDA", "sector": "Information Technology", "industry": "Semiconductors"},
                    {"ticker": "JNJ", "sector": "Health Care", "industry": "Drug Manufacturers - General"}])
    g = universe.spine_gics()
    assert (g["NVDA"].sector, g["JNJ"].sector) == ("Technology", "Healthcare")


def test_spine_gics_for_named_tickers_filters_in_sql(rawstore_tmp_db, monkeypatch):
    """A per-ticker lookup (Earnings Radar, Financials) must not scan and ship the whole universe."""
    _seed_universe([
        {"ticker": "NVDA", "sector": "Technology"},
        {"ticker": "XOM", "sector": "Energy"},
    ])
    from revenuechaser.rcdata import read
    seen = []
    real = read.identity
    monkeypatch.setattr(read, "identity", lambda tickers=None: seen.append(tickers) or real(tickers))
    g = universe.spine_gics(["nvda"])
    assert set(g) == {"NVDA"}
    assert seen == [["NVDA"]]                            # only the named row is asked for
    assert universe.spine_gics([]) == {}


def test_spine_gics_without_a_universe_table_is_empty(tmp_path):
    assert universe.spine_gics() == {}
    assert universe.gics_of("AAA", {}).sector == "Unclassified"


def test_load_cached_universe_returns_normalised_rows(rawstore_tmp_db):
    _seed_universe([{"ticker": "AAA", "market_cap": 2e9, "sector": "Energy"}])
    rows = universe.load_cached_universe()
    assert [r["ticker"] for r in rows] == ["AAA"]
    assert rows[0]["market_cap"] == 2e9
    assert rows[0]["sector"] == "Energy"
    assert rows[0]["quote"] is None                       # the stored quote went with raw.duckdb (#860)
    assert set(rows[0]) == {"ticker", "market_cap", "class_cap", "income_cap", "sector", "price", "name", "industry",
                            "industry_group", "sub_industry", "quote", "security_type",
                            # spine 10 (#645): where the business is, for Asymmetric Growth's non-US test
                            "country"}




def test_load_cached_universe_is_empty_without_rows(rawstore_tmp_db):
    assert universe.load_cached_universe() == []










def test_a_listed_fund_with_no_security_row_is_in_the_universe_as_a_fund(rawstore_tmp_db):
    """#2163: avo's list takes ETFs from the spine's ``etf`` table, which holds funds ``security`` does not (VOO). The
    universe is the list whole, so VOO is in it, typed ``etp``: the boards that keep funds (Co-movement) get it, and an
    operating-only board still leaves it out. An emptied list still keeps no name."""
    universe_store.replace([
        {"ticker": "AAA", "name": "A Co", "market_cap": 2e9, "price": 10.0, "security_type": "common"},
        {"ticker": "SPY", "name": "SPDR S&P 500", "market_cap": 5e11, "price": 600.0, "security_type": "etp",
         "tier": "B"}])
    universe_store.my_list([
        {"ticker": "AAA", "kind": "stock", "name": "A Co"},
        {"ticker": "SPY", "kind": "etf", "security_type": "etf", "name": "SPDR S&P 500"},
        {"ticker": "VOO", "kind": "etf", "security_type": "etf", "name": "Vanguard S&P 500 ETF",
         "market_cap": 1e12, "price": 550.0}])

    assert set(universe.classification_universe()) == {"AAA", "SPY", "VOO"}
    assert universe.classification_universe(operating_only=True) == ["AAA"]
    assert [r["ticker"] for r in universe.classification_universe_rows(operating_only=True)] == ["AAA"]
    assert "VOO" in universe.excluded_tickers()
    counts = universe.universe_counts()
    assert (counts["scanned_total"], counts["funds_etfs"], counts["operating_total"]) == (3, 2, 1)
    voo = universe.filter_fields(["VOO"])["VOO"]
    assert voo["name"] == "Vanguard S&P 500 ETF" and voo["market_cap"] == 1e12
    rows = {r["ticker"]: r for r in universe.load_cached_universe()}
    assert rows["VOO"]["security_type"] == "etp" and rows["VOO"]["market_cap"] == 1e12

    universe_store.my_list([])                            # an emptied list keeps no name; no list is another answer
    assert universe.classification_universe() == []


def test_a_listed_fund_whose_security_row_has_no_type_is_typed_by_the_list(rawstore_tmp_db):
    """Fable review of PR 2205, finding 5: a list fund with a ``security`` row outside the universe's tiers and a NULL
    type is still a fund: the list's ``etp`` wins over the NULL, so an operating-only board leaves it out."""
    universe_store.replace([
        {"ticker": "AAA", "name": "A Co", "market_cap": 2e9, "price": 10.0, "security_type": "common"},
        {"ticker": "VOO", "name": "Vanguard S&P 500 ETF", "tier": "E", "security_type": None}])
    universe_store.my_list([
        {"ticker": "AAA", "kind": "stock", "name": "A Co"},
        {"ticker": "VOO", "kind": "etf", "name": "Vanguard S&P 500 ETF", "market_cap": 1e12, "price": 550.0}])
    assert "VOO" in universe.excluded_tickers()
    counts = universe.universe_counts()
    assert (counts["funds_etfs"], counts["operating_total"]) == (1, 1)


def test_kinds_keep_only_the_view_s_names(rawstore_tmp_db):
    """The Co-movement views read the universe by the spine's ``kind``: stocks only, funds only (ETF + trust), or all."""
    universe_store.replace([
        {"ticker": "AAA", "name": "A Co", "market_cap": 2e9, "price": 10.0, "security_type": "common"},
        {"ticker": "SPY", "name": "SPDR S&P 500", "market_cap": 5e11, "price": 600.0, "security_type": "etp"},
        {"ticker": "GLD", "name": "SPDR Gold Trust", "market_cap": 1e11, "price": 200.0, "security_type": "etp"},
        {"ticker": "VOO", "name": "Vanguard S&P 500 ETF", "market_cap": 1e12, "price": 550.0, "security_type": None}])
    universe_store.my_list([
        {"ticker": "AAA", "kind": "stock", "security_type": "common", "name": "A Co"},
        {"ticker": "SPY", "kind": "etf", "security_type": "etf", "name": "SPDR S&P 500"},
        {"ticker": "GLD", "kind": "trust", "security_type": "etp", "name": "SPDR Gold Trust"},
        {"ticker": "VOO", "kind": "etf", "security_type": "etf", "name": "Vanguard S&P 500 ETF"}])
    assert universe.classification_universe(kinds=("stock",)) == ["AAA"]
    assert set(universe.classification_universe(kinds=("etf", "trust"))) == {"SPY", "GLD", "VOO"}
    assert set(universe.classification_universe()) == {"AAA", "SPY", "GLD", "VOO"}
    assert [r["ticker"] for r in universe.classification_universe_rows(kinds=("stock",))] == ["AAA"]
    assert {r["ticker"] for r in universe.classification_universe_rows(kinds=("etf", "trust"))} == {
        "SPY", "GLD", "VOO"}
    assert len(universe.classification_universe_rows()) == 4


def test_without_a_list_a_fund_is_the_kind_of_its_security_type(rawstore_tmp_db):
    universe_store.replace([
        {"ticker": "AAA", "name": "A Co", "market_cap": 2e9, "price": 10.0, "security_type": "common"},
        {"ticker": "SPY", "name": "SPDR S&P 500", "market_cap": 5e11, "price": 600.0, "security_type": "etp"}])
    assert universe.classification_universe(kinds=("stock",)) == ["AAA"]
    assert universe.classification_universe(kinds=("etf", "trust")) == ["SPY"]


# ── per-board stock filter switches (#2191 PR 2) ─────────────────────────────
def _seed_stock_filter_universe():
    universe_store.replace([
        {"ticker": "CAUGHT", "name": "Caught Co", "market_cap": 2.0e9, "price": 10.0,
         "security_type": "common"},
        {"ticker": "KEPT", "name": "Kept Inc", "market_cap": 0.5e9, "price": 10.0,
         "security_type": "common"},
        {"ticker": "NULLFLAG", "name": "Null Flag", "market_cap": 2.0e9, "price": 10.0,
         "security_type": "common"},
        {"ticker": "FUND", "name": "Fund ETF", "market_cap": 5.0e11, "price": 100.0,
         "security_type": "etp"},
    ])
    universe_store.my_list([
        {"ticker": "CAUGHT", "kind": "stock", "name": "Caught Co", "stock_filter_pass": False},
        {"ticker": "KEPT", "kind": "stock", "name": "Kept Inc", "stock_filter_pass": True},
        {"ticker": "NULLFLAG", "kind": "stock", "name": "Null Flag", "stock_filter_pass": None},
        {"ticker": "FUND", "kind": "etf", "name": "Fund ETF", "stock_filter_pass": False},
    ])


def test_stock_filter_drops_a_caught_stock_for_its_board_only(rawstore_tmp_db):
    """A stock whose list row says ``stock_filter_pass`` is False leaves that board's universe when its switch is on;
    a fund (even with the flag False), a NULL-flag stock, and every board whose switch is off stay whole."""
    from revenuechaser.rcdata import ops
    _seed_stock_filter_universe()
    all_tickers = {"CAUGHT", "KEPT", "NULLFLAG", "FUND"}
    assert universe.stock_filter_caught() == {"CAUGHT"}
    assert set(universe.classification_universe(board="fundamentals")) == all_tickers
    ops.switch_set("stock-filter-fundamentals", True, by="avo")
    assert universe.classification_universe(board="fundamentals") == ["FUND", "NULLFLAG", "KEPT"]
    assert universe.classification_universe(board="module_fundamentals") == ["FUND", "NULLFLAG", "KEPT"]
    assert set(universe.classification_universe(board="swing_potential")) == all_tickers, "another board's switch is off"
    assert set(universe.classification_universe()) == all_tickers, "board=None is the wide universe"
    assert [r["ticker"] for r in universe.classification_universe_rows(board="fundamentals")] == [
        "FUND", "NULLFLAG", "KEPT"]
    assert {r["ticker"] for r in universe.load_cached_universe(board="fundamentals")} == {
        "FUND", "NULLFLAG", "KEPT"}, "load_cached_universe keeps the universe's own order, not cap order"


def test_stock_filter_caught_is_empty_without_my_universe(rawstore_tmp_db):
    _seed_universe([{"ticker": "AAA", "market_cap": 2e9}])
    assert universe.stock_filter_caught() == set()


def test_two_boards_in_one_render_do_not_share_the_filtered_universe(rawstore_tmp_db):
    from revenuechaser.rcdata import ops
    _seed_stock_filter_universe()
    ops.switch_set("stock-filter-fundamentals", True, by="avo")
    ops.switch_set("stock-filter-swing_potential", False, by="avo")
    assert "CAUGHT" not in universe.classification_universe(board="fundamentals")
    assert "CAUGHT" in universe.classification_universe(board="swing_potential")
    assert "CAUGHT" not in [r["ticker"] for r in universe.load_cached_universe(board="fundamentals")]
    assert "CAUGHT" in [r["ticker"] for r in universe.load_cached_universe(board="swing_potential")]


def test_universe_counts_keeps_the_funnel_identity_with_the_stock_filter_on(rawstore_tmp_db):
    from revenuechaser.rcdata import ops
    _seed_stock_filter_universe()
    off = universe.universe_counts(board="fundamentals")
    assert "stock_filter_caught" not in off
    assert off["classification_total"] == len(universe.classification_universe(board="fundamentals"))
    ops.switch_set("stock-filter-fundamentals", True, by="avo")
    for mc_min in (0, 1e9):
        c = universe.universe_counts(mc_min=mc_min, board="fundamentals")
        assert c["classification_total"] == len(universe.classification_universe(mc_min, board="fundamentals"))
        assert c["operating_total"] == len(universe.classification_universe(
            mc_min, operating_only=True, board="fundamentals"))
        assert c["scanned_total"] == c["below_floor"] + c["no_market_cap"] + c["floor_total"]
        assert c["stock_filter_caught"] == 1
    wide = universe.universe_counts()
    assert "stock_filter_caught" not in wide and wide["classification_total"] == 4


def test_universe_with_stats_applies_the_board_stock_filter(rawstore_tmp_db):
    from revenuechaser.rcdata import ops
    _seed_stock_filter_universe()
    rows, stats = universe.universe_with_stats(board="fundamentals")
    assert set(r["ticker"] for r in rows) == {"CAUGHT", "KEPT", "NULLFLAG", "FUND"}
    assert stats["raw_total"] == 4
    ops.switch_set("stock-filter-fundamentals", True, by="avo")
    rows, stats = universe.universe_with_stats(board="fundamentals")
    assert set(r["ticker"] for r in rows) == {"KEPT", "NULLFLAG", "FUND"}
    assert stats["raw_total"] == 3
    rows, _ = universe.universe_with_stats()
    assert "CAUGHT" in {r["ticker"] for r in rows}


def test_filter_fields_still_returns_a_caught_name_with_the_switch_on(rawstore_tmp_db):
    from revenuechaser.rcdata import ops
    _seed_stock_filter_universe()
    ops.switch_set("stock-filter-fundamentals", True, by="avo")
    row = universe.filter_fields(["CAUGHT"])["CAUGHT"]
    assert row["name"] == "Caught Co" and row["market_cap"] == 2.0e9
