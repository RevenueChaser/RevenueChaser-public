"""Which board reads which need, declared in the board's own package and checked against its source.

The flow chart on the Settings / Data screen is drawn from this record, so the record has to be the truth rather
than a second list that drifts. Two rules carry that, and this file is where they are enforced:

- **A board declares what it reads** (``READS`` in its package ``__init__``), or it is named in
  ``boards.UNDECLARED`` as not migrated yet. A new board package can be neither, so it cannot be forgotten.
- **A board names no need it has not declared.** The check reads the board's own source for need names as string
  literals, which is exact — a name is either in ``NEEDS`` or it is not — rather than guessing from table names.

Only the mechanism and this test land with this PR (avo's plan, 29 Oct 2026); the declarations fill in board by
board as each board migrates to the API.
"""
from __future__ import annotations

import pytest

from revenuechaser.rcdata import needs
from revenuechaser.rcdata.needs import boards


def test_every_board_package_is_either_declared_or_named_as_not_migrated():
    found = set(boards.board_packages())
    assert found, "no board packages found at all: the search is broken, not the tree"
    declared = set(boards.all_reads())
    assert declared | boards.UNDECLARED == found
    assert not (declared & boards.UNDECLARED)


def test_the_boards_search_finds_the_ones_that_exist_and_leaves_out_what_is_not_a_board():
    found = boards.board_packages()
    assert "module_earnings_radar" in found
    assert "module_spx_gamma" in found
    assert "module_testing" not in found, "the e2e tier is not a dashboard"
    assert found == tuple(sorted(found))


def test_every_declared_need_is_a_need_the_catalog_has():
    for board, reads in boards.all_reads().items():
        for name in reads:
            assert name in needs.NEEDS, f"{board} declares {name!r}, which the catalog does not have"


def test_a_declaration_is_sorted_and_without_a_repeat():
    for board, reads in boards.all_reads().items():
        assert isinstance(reads, tuple) and all(isinstance(n, str) for n in reads)
        assert list(reads) == sorted(set(reads)), f"{board}: READS is sorted and each name appears once"


def test_the_migrated_board_declares_the_eleven_needs_it_reads():
    # 11 Nov 2026: R6's rate events read market.economic_event (market.economic_calendar), not raw.
    # 19 Nov 2026 (#273): E5a's calendar comes from options.screener, so the board declares it too.
    # 21 Nov 2026 (#1214): store_reads.release_texts calls read.form_release, which is sec.release's reader.
    # ``undeclared_uses`` cannot catch a miss here, because it searches the package source for the need name as a
    # string literal and store_reads.py never writes "sec.release" -- only its dataset and source names. So this
    # exact tuple is the only thing standing between a new reader and a need no board admits to reading.
    # 21 Nov 2026 (#644): the print history and the upcoming event come from the stored tape, so earnings.tape too.
    # 21 Nov 2026 (#1214): R8's text half is the stored earnings call, so earnings.transcript as well -- and that
    # one is invisible to ``undeclared_uses`` for the same reason as sec.release above.
    # 8 Dec 2026 (#1964): the wide forward record reads earnings_reported (R2's input) and earnings_event (the label
    # of the coming report); store_reads' beat/miss column read earnings_reported already.
    # 8 Dec 2026: the liquidity gate without UW reads the nightly Alpaca chain's sums, options.liquidity.
    # 23 Dec 2026 (#1867): the insider-buys column reads Form 4 through core.ownership, ownership.insider, and takes
    # the 13F board's newest quarter, ownership.periods_13f.
    # 23 Dec 2026 (#2276): R2 finds a company's quarters through its CIK, fundamentals.companies.
    # 23 Dec 2026 (#2666): the company names come from the spine, identity.security; the stored calendar has none.
    # 23 Dec 2026 (#2350): R3 and R7 read the SEC statements through core.fundamentals_layer: fundamentals.companies,
    # fundamentals.statements, and sec.read, which the layer asks for the debt notes.
    # 25 Dec 2026 (#2822): the expected move of a report that is out comes from the evening before it, options.quotes.
    # 24 Dec 2026 (#2830): a report whose 10-Q or 10-K is out stands on its filing day, fundamentals.filings.
    assert boards.all_reads()["module_earnings_radar"] == (
        "earnings.next", "earnings.options", "earnings.tape", "earnings.transcript", "fundamentals.companies",
        "fundamentals.earnings_event", "fundamentals.earnings_reported", "fundamentals.estimates", "fundamentals.filings",
        "fundamentals.statements", "identity.security", "macro.dgs10",
        "market.economic_calendar", "options.liquidity", "options.quotes", "options.screener", "ownership.insider",
        "ownership.periods_13f", "ownership.short_interest", "ownership.shortable", "sec.read", "sec.release")


def test_spx_gamma_is_the_second_migrated_board_and_leaves_the_plan():
    """#330: SPX Gamma declares the needs it reads and is neither "not migrated" nor "planned" any more (its plan
    named three option needs it never read). Since #291 the DTE-band walls read the stored greek grid too, and since
    #1433 the week's volatility calendar reads the stored economic calendar. Since A5/M35 the two option reads ask the
    evening ThetaData chain first."""
    reads = boards.all_reads()
    assert reads["module_spx_gamma"] == ("market.cot", "market.cot_release", "market.economic_calendar", "market.spx_close",
                                         "market.spx_expiry_strike", "market.spx_greek_expiry_strike",
                                         "market.vix", "options.chain", "options.daily", "options.spx_chain", "options.strikes")
    assert "module_spx_gamma" not in boards.UNDECLARED and "module_spx_gamma" not in boards.PLANNED_READS
    assert boards.reads_of("module_spx_gamma") == {"declared": True, "needs": reads["module_spx_gamma"]}
    assert boards.readers_of("market.spx_close") == ("module_spx_gamma", "module_welcome")   # #643 PR 5


def test_no_board_names_a_need_it_has_not_declared():
    offenders = {b: boards.undeclared_uses(b) for b in boards.board_packages()}
    assert {b: u for b, u in offenders.items() if u} == {}


def test_the_source_search_sees_a_need_named_in_the_board_and_not_one_named_in_its_tests(tmp_path, monkeypatch):
    pkg = tmp_path / "module_fake"
    (pkg / "tests").mkdir(parents=True)
    (pkg / "__init__.py").write_text('READS = ("macro.dgs10",)\n', encoding="utf-8")
    (pkg / "board.py").write_text('NEED = "macro.dgs10"\nOTHER = "prices.bars"\n', encoding="utf-8")
    (pkg / "tests" / "test_board.py").write_text('X = "market.vix"\n', encoding="utf-8")
    monkeypatch.setattr(boards, "root", lambda: tmp_path)
    assert boards.need_literals("module_fake") == ("macro.dgs10", "prices.bars")
    assert boards.undeclared_uses("module_fake") == ("prices.bars",)


def test_which_boards_read_a_need_is_answered_from_the_same_record():
    assert "module_earnings_radar" in boards.readers_of("earnings.next")
    # The Watch lists board joined this need in #786: its Performance, Risk and Technicals columns are derived
    # from the same daily bars, and the record is the one place that says so. Lifecycle reads the whole history (#65), Chart Setups about
    # 1,000 sessions of it (#68).
    assert boards.readers_of("prices.bars") == ("module_chart_setups", "module_comovement", "module_lifecycle",
                                                    "module_watchlists")
    with pytest.raises(needs.UnknownNeed):
        boards.readers_of("no.such.need")


def test_the_flow_chart_rows_come_from_the_record_and_carry_what_it_draws():
    rows = boards.flow_rows()
    row = next(r for r in rows if r["need"] == "earnings.next")
    need = needs.NEEDS["earnings.next"]
    # Welcome (#643), Portfolio (#1818) and, for their Earnings filter, Lifecycle (#65) and Chart Setups (#68) read it too
    assert row["boards"] == ("module_chart_setups", "module_earnings_radar", "module_lifecycle", "module_portfolio",
                             "module_welcome")
    assert row["dataset"] == need.dataset and row["kind"] == need.kind
    assert row["max_lag"] == need.max_lag and row["max_lag_unit"] == need.max_lag_unit
    assert {r["need"] for r in rows} == set(needs.NEEDS)
    counted_in_days = next(r for r in rows if r["need"] == "fundamentals.estimates")
    assert counted_in_days["max_lag_unit"] == "days", "the chart carries each need's own unit, not one for all"



# ── The review's m6: the record is read from code, not from prose ──

def test_a_need_named_only_in_a_comment_is_not_a_use(tmp_path, monkeypatch):
    """``need_literals`` matched a need name in any string, docstrings and comments included, so a board that only
    mentions a need in prose read as an undeclared use - and the CI guard then asks for a declaration of something
    the board does not read."""
    pkg = tmp_path / "module_fake"
    pkg.mkdir()
    (pkg / "__init__.py").write_text('READS = ("identity.universe",)\n', encoding="utf-8")
    (pkg / "notes.py").write_text(
        '"""This board once read \'prices.bars\' and no longer does."""\n'
        "# see also 'identity.security' for why\n"
        'NEEDS_READ = ("identity.universe",)\n', encoding="utf-8")
    monkeypatch.setattr(boards, "root", lambda: tmp_path)
    assert boards.need_literals("module_fake") == ("identity.universe",)
    assert boards.undeclared_uses("module_fake") == ()


def test_a_declaration_is_read_whole_even_with_a_bracket_in_a_comment(tmp_path, monkeypatch):
    """The regex stopped at the first ``)``, so a comment carrying one inside the tuple truncated the declaration
    silently - the board then looked as if it had never declared the needs below that line."""
    pkg = tmp_path / "module_fake"
    pkg.mkdir()
    (pkg / "__init__.py").write_text(
        'READS = (\n'
        '    "identity.universe",   # the shared universe (see load_universe(), D6)\n'
        '    "prices.bars",\n'
        ')\n', encoding="utf-8")
    monkeypatch.setattr(boards, "root", lambda: tmp_path)
    assert boards.declared_reads("module_fake") == ("identity.universe", "prices.bars")


# ── Planned reads: what a board not migrated yet will read (the control board's dashed lines) ──────────────────────

def test_a_planned_read_belongs_to_a_board_not_migrated_yet():
    assert set(boards.PLANNED_READS) <= boards.UNDECLARED
    assert not set(boards.PLANNED_READS) & set(boards.all_reads()), "a declared board's reads are its own, not planned"


def test_every_planned_need_is_a_need_the_catalog_has():
    from revenuechaser.rcdata.needs import catalog
    for board, needs in boards.PLANNED_READS.items():
        assert needs == tuple(sorted(set(needs), key=needs.index)), f"{board}: a need named twice"
        for name in needs:
            assert name in catalog.NEEDS, f"{board}: planned need {name!r} is not in the catalog"


def test_the_reads_of_a_board_say_whether_it_declared_them():
    declared = boards.reads_of("module_earnings_radar")
    assert declared["declared"] is True and "macro.dgs10" in declared["needs"]
    planned = boards.reads_of("module_fundamentals")
    assert planned["declared"] is False and "prices.bars" in planned["needs"]
    assert boards.reads_of("module_no_such_board") == {"declared": False, "needs": ()}


def test_comovement_declares_the_corporate_actions_its_bar_reads_join():
    """#489: ``ohlc.py`` calls ``read.changed_at`` and ``read.bar_facts``, and both query ``corporate_action``. Since
    #642 PR 6 the board declares its reads itself and has left the plan."""
    assert "prices.actions" in boards.all_reads()["module_comovement"]
    assert "module_comovement" not in boards.UNDECLARED and "module_comovement" not in boards.PLANNED_READS


def test_relatedness_plans_the_universe_and_the_fundamentals_needs_it_reads():
    """#490: ``engine.py`` calls ``read.fundamental_companies``, so the board has a plan entry instead of none,
    and the control board draws its lines. The prompt's name, sector and industry came from ``read.identity``
    (10 Nov 2026) and the themes still read it; #642: its run's ETF scan calls ``read.etf_holding_tickers``.

    #1520: the reads that fed the board's **own** profile writer are gone with it -- the three SEC document reads
    (#841) and the filing's segment and customer blocks (#400 WP6). The profile is the service's answer
    (``sec.read``, #894 step 3b) and the service makes those reads itself."""
    want = ("identity.universe", "identity.security", "identity.etf_holdings", "fundamentals.companies",
            "sec.read")
    assert boards.PLANNED_READS["module_relatedness"] == want
    assert boards.reads_of("module_relatedness") == {"declared": False, "needs": want}


def test_value_chain_plans_the_form_readers_business_section():
    """#841: the board's corpus is ``read.form_business`` (``sec.business``), not ``read.filing_texts``
    (``fundamentals.filings``) - one independent SEC cut, read by the boards, instead of a second cut per board.
    ``fundamentals.companies`` stays: the ticker -> CIK map is the fundamentals layer's. #894 step 4: the company
    profiles are the SEC reading service's answers (``sec.read``), so the board plans that need too. #1674: the
    private-company chip reads the registered funds' marks (``ownership.fund_private_marks``)."""
    want = ("identity.universe", "identity.security", "fundamentals.companies",
            "sec.business", "fundamentals.segments", "fundamentals.customers", "sec.read",
            "ownership.fund_private_marks")
    assert boards.PLANNED_READS["module_value_chain"] == want
    assert boards.reads_of("module_value_chain") == {"declared": False, "needs": want}
    calls = set(boards.read_calls("module_value_chain"))
    assert "form_business" in calls and "filing_texts" not in calls
    assert "sec_reads" in calls           # the service's reader, which is what the new need is for


# ── #491: a board's planned reads are compared with the rcdata.read calls of its own code ─────────────────────────

def test_the_reader_map_names_the_catalog_tables_each_read_function_queries():
    tables = boards.reader_tables()
    assert tables["changed_at"] == {"price_bar_daily", "corporate_action"}, "the SQL text counts, not only _rows' table"
    assert tables["bar_facts"] == {"price_bar_daily", "corporate_action"}
    # #858: the three document readers query ``filing_section``, the one cutter's table, not ``filing_item``.
    assert tables["filing_texts"] == {"filing_section"}
    assert tables["filing_items"] == {"filing_item"}, "the filing list itself is still sec/filings'"
    assert tables["fundamental_companies"] == {"fundamental_company"}
    assert tables["market_series"] == {"market_series"}
    assert tables["watched"] == set(), "a watch list lives in ops.sqlite, which no need covers"


def test_the_call_scan_sees_every_import_form_and_leaves_tests_out(tmp_path, monkeypatch):
    pkg = tmp_path / "module_fake"
    (pkg / "tests").mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "a.py").write_text("from revenuechaser.rcdata import read\n\ndef f():\n    return read.ticker_bars([])\n",
                              encoding="utf-8")
    (pkg / "b.py").write_text("def g():\n    from revenuechaser.rcdata import read as rc\n    return rc.filing_texts([])\n",
                              encoding="utf-8")
    (pkg / "c.py").write_text("from revenuechaser.rcdata.read import actions as acts\n\nX = acts\n", encoding="utf-8")
    (pkg / "d.py").write_text("read = object()\n\ndef h():\n    return read.peers(1)\n", encoding="utf-8")
    (pkg / "tests" / "test_x.py").write_text("from revenuechaser.rcdata import read\nread.customers(1)\n",
                                             encoding="utf-8")
    monkeypatch.setattr(boards, "root", lambda: tmp_path)
    assert boards.read_calls("module_fake") == ("actions", "filing_texts", "ticker_bars")


def test_a_read_the_code_makes_and_the_plan_leaves_out_is_named_with_its_function(tmp_path, monkeypatch):
    pkg = tmp_path / "module_fake"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "a.py").write_text("from revenuechaser.rcdata import read\nread.changed_at([])\nread.market_series([])\n",
                              encoding="utf-8")
    monkeypatch.setattr(boards, "root", lambda: tmp_path)
    monkeypatch.setattr(boards, "PLANNED_READS", {"module_fake": ("prices.bars", "macro.dgs10", "options.daily")})
    assert boards.unplanned_reads("module_fake") == (("changed_at", "corporate_action", ("prices.actions",)),)
    assert boards.unread_plans("module_fake") == ("options.daily",)


def test_a_needs_own_reader_is_covered_only_by_that_need_not_by_a_sibling_over_its_table(tmp_path, monkeypatch):
    """The review's 1: ``prices.market_cap`` and ``prices.latest`` share ``market_cap_daily``, so a table match let
    a board call ``read.latest_market`` with only ``prices.market_cap`` planned, and the diagram drew no line."""
    pkg = tmp_path / "module_fake"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "a.py").write_text("import revenuechaser.rcdata.read as rd\nrd.latest_market([])\n", encoding="utf-8")
    monkeypatch.setattr(boards, "root", lambda: tmp_path)
    monkeypatch.setattr(boards, "PLANNED_READS", {"module_fake": ("prices.market_cap",)})
    assert ("latest_market", "market_cap_daily", ("prices.latest",)) in boards.unplanned_reads("module_fake")
    monkeypatch.setattr(boards, "PLANNED_READS", {"module_fake": ("prices.market_cap", "prices.latest", "prices.bars",
                                                                  "prices.security_ids")})
    assert boards.unplanned_reads("module_fake") == ()


def test_the_call_scan_sees_the_real_boards_reads_so_an_empty_scan_cannot_pass():
    """The review's 2: a scan that found nothing would make the board-wide test pass on every board."""
    assert {"changed_at", "bar_facts", "ticker_bars"} <= set(boards.read_calls("module_comovement"))
    assert {"fundamental_companies", "identity", "sec_reads", "etf_holding_tickers"} <= set(
        boards.read_calls("module_relatedness"))


def test_every_board_not_migrated_yet_plans_every_need_its_code_reads():
    """#491: the plan is written by hand and drifted from the code (#483 found three boards with lines missing).
    Only the board's own package is scanned: a read made inside a shared ``core`` module is not counted here,
    because a board importing a core module may use none of that module's reads."""
    missing = {b: boards.unplanned_reads(b) for b in sorted(boards.UNDECLARED)}
    assert {b: m for b, m in missing.items() if m} == {}
