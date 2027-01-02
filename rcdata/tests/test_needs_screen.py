"""The Settings / Data screen's lists live beside the catalog, not in the screen.

Before this the screen carried six hand-written maps — labels, cadence, coverage target, the newest-date column,
the status order, the retirement list — and a need added to the catalog meant a second edit in a second file, which
is how the mock came to draw lines the code does not read (Implied Probability drawn against 21 tables while the
board reads nothing from the new store). The maps move here, the screen reads them, and a write to the screen's
copy is refused so a second copy cannot be introduced by accident.

**The row's day and the written column are two different columns, on purpose.** ``Need.day_column`` is the day the
board asks about (a quarter's ``period_end``, an earnings ``report_date``); ``WRITTEN_COLUMN`` is the column that
says how recently the dataset was *written* (``filed``, ``source_as_of``), which is what a freshness card shows.
Seven tables differ, and ``test_the_rows_day_and_the_written_column_are_allowed_to_differ`` pins that so the two
are not merged later by someone who reads them as a duplicate.
"""
from __future__ import annotations

import pytest

from revenuechaser.rcdata import read
from revenuechaser.rcdata.needs import catalog, screen

# ``earnings_reported``: the board's day is the quarter the EPS belongs to, the write's day is when UW was asked.
# ``analyst_action``: the board's day is the day an analyst acted, the write's day is when Yahoo was asked (#3449).
DIFFER = {"index_membership", "fundamental_fact", "earnings_event", "segment_revenue", "customer_share",
          "fundamental_revision", "sec13f_periods", "earnings_reported", "earnings_report_history",
          "audit_flag", "analyst_action", "bond_day"}


def test_every_dataset_a_need_names_has_a_card():
    for need in catalog.NEEDS.values():
        if need.dataset is not None:
            assert need.dataset in screen.DATASETS, f"{need.name}: dataset {need.dataset} has no card"


def test_every_dataset_the_store_knows_has_a_card():
    known = {d for d in read.DATASET_OF_TABLE.values() if d is not None}
    assert known <= set(screen.DATASETS)


def test_a_card_carries_a_label_a_cadence_and_a_share_or_nothing():
    for name, card in screen.DATASETS.items():
        assert card.label and card.label != name, f"{name}: a card needs a label in plain words"
        assert card.cadence in ("daily", "weekly", "monthly", "quarterly"), f"{name}: {card.cadence!r}"
        assert card.cadence == "daily" or card.cadence in screen.CYCLE_DAYS, \
            f"{name}: {card.cadence!r} has no cycle length, so the screen cannot count it late"
        assert card.coverage_target is None or 0 < card.coverage_target <= 1, f"{name}: {card.coverage_target!r}"


def test_the_screens_maps_are_the_cards():
    assert screen.labels() == {n: c.label for n, c in screen.DATASETS.items()}
    assert screen.cadences() == {n: c.cadence for n, c in screen.DATASETS.items()}
    assert screen.coverage_targets()["alpaca/bars"] == pytest.approx(0.99)
    assert screen.coverage_targets()["market_series"] is None
    assert "market_series" in screen.coverage_targets(), "a card with no target is still in the map, as None"


def test_the_screen_reads_the_cards_and_refuses_a_copy_of_its_own():
    from revenuechaser.module_settings import newdata
    assert newdata.LABELS == screen.labels()
    assert newdata.DATE_COLUMN == screen.written_columns()
    assert newdata.COVERAGE_TARGET == screen.coverage_targets()
    assert newdata.RETIRING == screen.RETIRING
    for target, key in ((newdata.LABELS, "market_series"), (newdata.DATE_COLUMN, "market_series"),
                        (newdata.COVERAGE_TARGET, "market_series")):
        with pytest.raises(TypeError):
            target[key] = "whatever"


def test_a_label_changed_in_one_place_is_what_the_screen_shows(monkeypatch):
    from revenuechaser.module_settings import newdata
    card = screen.DATASETS["market_series"]
    monkeypatch.setitem(screen.DATASETS, "market_series", type(card)(**{**card.__dict__, "label": "Changed"}))
    assert newdata.LABELS["market_series"] == "Changed"
    assert newdata._card_label("market_series") == "Changed"
    monkeypatch.setitem(screen.WRITTEN_COLUMN, "market_series", "written_on")
    assert newdata.DATE_COLUMN["market_series"] == "written_on", "the screen reads the column, it does not copy it"


def test_every_table_a_need_names_has_a_written_column_or_no_date_at_all():
    for need in catalog.NEEDS.values():
        if need.day_column is None:
            continue
        assert need.table in screen.written_columns(), f"{need.name}: {need.table} has no written column"


#: Served tables that no column dates. The control board draws "Refresh the example rows" for every table a dataset
#: serves (``module_settings/newdata.py``: ``samples`` comes from ``ds.tables``), and the route behind it needs the
#: table's kind — which every served table now has (#338) — and reads the newest rows in the order of the table's
#: written column where it has one. ``peer_group`` is rebuilt whole from the newest facts and carries no day at all,
#: so it is read unordered rather than given a column it does not have. A table joins this set only when it
#: genuinely has no date; it is not a place to park a missing one.
NO_DATE_COLUMN = {"peer_group"}


def test_every_served_table_can_answer_the_boards_refresh():
    """No served table answers the button with 404 "unknown table" any more (#338): each has a kind, and the ones
    with no written column are the named few the route reads unordered."""
    from revenuechaser.rcdata.build import DATASETS
    written = screen.written_columns()
    served = {t for ds in DATASETS.values() for t in ds.tables}
    assert served, "no dataset serves a table: the registry did not load"
    assert {t for t in served if t not in read.KIND_OF_TABLE} == set(), \
        "a served table with no kind cannot be read at all: add it to read.KIND_OF_TABLE"
    assert {t for t in served if t not in written} == NO_DATE_COLUMN


def test_the_board_samples_every_served_table_and_dates_the_ones_with_a_column():
    """The screen's sampled map is the served tables plus the ones only it dates, and it does not widen the
    dating map: a table with no written column is sampled with None, never dated by an invented column."""
    from revenuechaser.module_settings import newdata
    from revenuechaser.rcdata.build import DATASETS
    served = {t for ds in DATASETS.values() for t in ds.tables}
    columns = newdata.sampled_columns()
    assert served <= set(columns)
    written = screen.written_columns()
    assert {t for t, c in columns.items() if c is None} == served - set(written)
    assert {t: c for t, c in columns.items() if c is not None} == written


def test_the_rows_day_and_the_written_column_are_allowed_to_differ():
    written = screen.written_columns()
    differ = {n.table for n in catalog.NEEDS.values()
              if n.day_column and n.table in written and written[n.table] != n.day_column}
    assert differ == DIFFER, ("the board's day and the write's day are two questions; this set is the record of "
                             "where they differ, not a list of mistakes")


def test_the_screens_own_numbers_live_here_too():
    assert screen.CYCLE_DAYS == {"weekly": 8, "monthly": 35, "quarterly": 100}
    assert screen.RETIREMENT_DAYS == 14
    assert screen.STATUS_ORDER == ("stale", "never", "late", "unchanged", "fresh")
    assert screen.STATUS_ORDER[0] == "stale", "the worst status sorts first"


def test_a_retiring_table_names_the_one_that_replaces_it():
    for old, new in screen.RETIRING.items():
        assert old not in screen.written_columns(), f"{old} is retiring, so the screen no longer dates it"
        assert new in screen.written_columns(), f"{old} is replaced by {new}, which the screen does not know"


# ── The control board's own lists (design v28, 30 Oct 2026) ──────────────────────────────────────────────────────

def test_every_card_names_its_build_step_and_its_role():
    for name, card in screen.DATASETS.items():
        assert 1 <= card.step <= 11, f"{name}: step {card.step}"
        assert card.role in screen.ROLES, f"{name}: role {card.role!r}"


def test_compustat_serves_the_daily_prices_and_alpaca_is_the_tester():
    """#484: since the Compustat switch ``price_bar_daily`` follows ``wrds/prices``; Alpaca's bars are compared only."""
    assert read.DATASET_OF_TABLE["price_bar_daily"] == "wrds/prices"
    assert screen.DATASETS["wrds/prices"].role == "first"
    assert screen.DATASETS["alpaca/bars"].role == "cross-check"
    assert "tester" in screen.DATASETS["alpaca/bars"].label


def test_a_kinds_steps_sit_inside_its_files_steps():
    from revenuechaser.rcdata.build import DATASETS
    spans = {"spine": range(1, 8), "prices": (8,), "delisted": (8,), "fundamentals": (9,), "sec_forms": (9,),
             "sec_reads": (9,), "ownership": (10,), "options": (11,), "market": (11,)}
    for name, ds in DATASETS.items():
        assert screen.DATASETS[name].step in spans[ds.kind], f"{name} ({ds.kind}): step {screen.DATASETS[name].step}"


def test_the_files_are_every_serving_kind_in_build_order():
    from revenuechaser.rcdata import serving
    assert set(screen.FILES) == set(serving.KINDS)
    assert list(screen.FILES) == ["spine", "prices", "delisted", "fundamentals", "sec_forms", "sec_reads",
                                  "ownership", "options", "market"]


def test_a_dataset_that_does_not_fill_by_tier_has_words_for_why():
    from revenuechaser.rcdata.build import DATASETS, base
    for name, ds in DATASETS.items():
        if not base.honours_scope(ds):
            assert screen.NO_TIER_DATASET_WORDS.get(name) or screen.NO_TIER_WORDS.get(ds.kind), name


def test_the_universe_offers_a_and_b_in_three_sets_and_shows_c_and_d_unoffered():
    offered = [s for s in screen.UNIVERSE_SETS if s.offered]
    assert [s.key for s in offered] == ["A", "E", "R"]
    assert {s.tier for s in offered} == {"A", "B"}
    assert [s.key for s in screen.UNIVERSE_SETS if not s.offered] == ["C", "D"]
    from revenuechaser.core.identity.types import EXCLUDED_TYPES
    assert set(screen.FUND_TYPES) <= EXCLUDED_TYPES


def test_the_include_words_are_the_builders_own_groups():
    from revenuechaser.rcdata.build import base
    assert tuple(screen.INCLUDE_WORDS) == base.SCOPE_GROUPS


@pytest.mark.parametrize("value,on", [(None, False), ("", False), ("0", False), ("no", False), ("1", True),
                                      ("true", True), ("ON", True)])
def test_the_fill_switch_is_off_unless_set(monkeypatch, value, on):
    if value is None:
        monkeypatch.delenv(screen.FILL_ENV, raising=False)
    else:
        monkeypatch.setenv(screen.FILL_ENV, value)
    assert screen.fill_enabled() is on


# ── The control board's steps and providers (design v28) ───────────────────────────────────────────────────────────

def test_every_card_step_is_a_step_the_board_names():
    from revenuechaser.rcdata.needs import screen
    assert set(screen.STEPS) == set(range(1, 12))
    assert {c.step for c in screen.DATASETS.values()} <= set(screen.STEPS)


def test_every_provider_a_dataset_names_has_its_words():
    from revenuechaser.rcdata.needs import screen
    from revenuechaser.module_settings import newdata
    named = {p for ds in newdata._datasets().values() for p in getattr(ds, "providers", ())}
    assert named, "no provider found at all: the search is broken"
    assert named <= set(screen.PROVIDERS), f"no words for {sorted(named - set(screen.PROVIDERS))}"
    assert all(w.name and w.what for w in screen.PROVIDERS.values())


def test_the_sec_pace_words_state_the_bucket_rate_the_code_runs():
    """#527: the page said "8 a second" while ``core/sec_throttle.RATE`` is 9; the words now read the constant."""
    from revenuechaser.core import sec_throttle
    from revenuechaser.rcdata.needs import screen
    assert f"{sec_throttle.RATE} a second" in screen.PROVIDERS["sec"].pace


def test_the_evren_pace_words_state_the_limit_the_code_runs():
    """#3059: the page's words said "4 requests at a time" while ``evren.MAX_WORKERS`` was 1."""
    from revenuechaser.core.providers import evren
    assert screen.PROVIDERS["evren"].pace == f"{evren.MAX_WORKERS} request at a time"


def test_every_prices_dataset_says_what_it_fetches_in_its_own_words():
    """avo, 24 Nov 2026 16:06 ("tekrardan spine a bak aynisi olsun"): the Grafana prices panel showed each dataset's
    label twice, as its name and as what it fetches, where the spine's rows say it in a few words of their own. Every
    prices card carries an ``about`` and a ``short`` name, as the spine's do."""
    from revenuechaser.rcdata.build import DATASETS as BUILT
    prices = [n for n, d in BUILT.items() if d.kind == "prices"]
    assert prices
    for name in prices:
        card = screen.DATASETS[name]
        assert card.about and card.short and card.about != card.label, name
