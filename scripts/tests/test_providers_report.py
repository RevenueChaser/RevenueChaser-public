"""scripts/providers_report.py: the provider inventory is read from the code, and nothing else is.

The script exists because a hand-written list rots. These tests hold the two properties that make it worth
trusting: every provider the need catalog names is in the report, and our own serving lanes are not reported as
providers.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

from scripts import providers_report

ROOT = Path(providers_report.__file__).resolve().parent.parent


def _catalog_providers() -> set[str]:
    """The ``providers=`` names, read here a second way, so the test does not lean on the script's own parser."""
    src = (ROOT / "rcdata" / "needs" / "catalog.py").read_text(encoding="utf-8")
    found: set[str] = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Need":
            for kw in node.keywords:
                if kw.arg == "providers":
                    found |= {
                        e.value for e in getattr(kw.value, "elts", [])
                        if isinstance(e, ast.Constant) and isinstance(e.value, str)
                    }
    return found


def test_every_catalog_provider_is_reported():
    inv = providers_report.inventory()
    reported = {p["provider"] for p in inv["providers"] if p["in_need_catalog"]}
    assert reported == _catalog_providers()
    assert inv["totals"]["providers_in_catalog"] == len(_catalog_providers())


def test_catalog_has_more_than_one_provider():
    """A parser that silently matches nothing would pass the equality above against an empty set."""
    assert len(_catalog_providers()) > 10


def test_our_own_serving_lanes_are_not_providers():
    inv = providers_report.inventory()
    names = {p["provider"] for p in inv["providers"]}
    for lane in ("prices", "ownership", "spine", "fundamentals", "delisted", "regsho", "funds", "public"):
        assert lane not in names, f"{lane} is a serving lane of ours, not a provider"
    assert any(job.startswith("prices/") for job in inv["internal_jobs"])


def test_providers_outside_the_catalog_are_flagged_not_dropped():
    """``openfigi`` is a builder's PROVIDER with no need of its own; a report that drops it is wrong."""
    inv = providers_report.inventory()
    outside = {p["provider"] for p in inv["providers"] if not p["in_need_catalog"]}
    assert "openfigi" in outside


def test_markdown_and_json_both_render():
    inv = providers_report.inventory()
    text = providers_report.markdown(inv)
    assert "| Provider |" in text and "`sec`" in text
    assert json.loads(json.dumps(inv))["totals"]["needs"] > 0


def test_market_sources_and_helpers_are_read():
    inv = providers_report.inventory()
    assert {"treasury", "bls", "cboe", "fred"} <= set(inv["market_sources"])
    assert "tickerinside" in inv["helper_modules"]


def test_every_dataset_card_is_read_with_a_label():
    """``screen.py``'s ``DATASETS`` is the registry that holds the jobs ``NAME`` alone misses."""
    cards = providers_report.dataset_cards()
    flat = {name: label for rows in cards.values() for name, label in rows}
    # the six the NAME-only scan missed (endpoint review, 27 Nov 2026, claude-coordinator PR #1524)
    for missed in ("wrds/funda", "wrds/fundq", "wrds/segments", "wrds/exrt",
                   "yfinance/float", "tradingview/float"):
        assert missed in flat, missed
    assert len(flat) > 40, "the DATASETS map was not parsed"
    assert all(flat.values()), "a dataset card was read without its label"


def test_a_name_that_is_a_label_and_not_a_fetch_is_not_read_as_a_dataset():
    """``wrds/compustat`` and ``wrds/crsp`` tag ``price_bar_daily``'s rows; neither is a job."""
    flat = {n for rows in providers_report.dataset_cards().values() for n, _ in rows}
    assert "wrds/compustat" not in flat and "wrds/crsp" not in flat
    assert "wrds/prices" in flat                                   # the fetch those two labels come from


def test_every_dataset_card_prefix_is_a_provider_or_one_of_our_own_lanes():
    """Measured against the providers the **report** names, not the catalog's alone.

    `openfigi` is the named exception and the reason this distinction matters: it declares
    ``PROVIDER = "openfigi"`` (`rcdata/build/spine/openfigi_map.py:55`) and owns the dataset
    ``openfigi/map``, but it has no ``Need(...)`` of its own, so the need catalog does not list it. It is a
    provider by the report's own rule, and the report flags it ``in catalog: no`` rather than dropping it -- so
    a dataset card naming it is correct, and comparing cards against the catalog alone failed this test on a
    provider that was never missing (FULL CI on 0198c996, unit 4/6).
    """
    inv = providers_report.inventory()
    reported = {p["provider"] for p in inv["providers"]}
    lanes = {job.split("/", 1)[0] for job in inv["internal_jobs"]}
    unplaced = set(providers_report.dataset_cards()) - reported - lanes
    assert not unplaced, f"a dataset card names something that is neither: {sorted(unplaced)}"

    # the exception, written by name: a provider with a dataset and no need of its own.
    openfigi = next(p for p in inv["providers"] if p["provider"] == "openfigi")
    assert openfigi["in_need_catalog"] is False and openfigi["need_count"] == 0
    assert "openfigi/map" in {d["name"] for d in openfigi["datasets"]}
    assert "openfigi" not in set(providers_report.needs_by_provider())


def test_a_reader_declared_outside_rcdata_is_reported():
    """``module_news/x_lane.py`` declares ``PROVIDER = "x-follow"`` and has no ``Need(...)`` of its own."""
    outside = providers_report.module_providers()
    assert "x-follow" in outside and outside["x-follow"].startswith("module_news/")
    inv = providers_report.inventory()
    row = next(p for p in inv["providers"] if p["provider"] == "x-follow")
    assert row["in_need_catalog"] is False and row["declared_outside_rcdata"]


def test_the_source_enum_is_read_and_not_mistaken_for_the_provider_list():
    """``core/datasets.py``'s ``Source`` is a per-dataset label: it names fewer providers than the code has."""
    inv = providers_report.inventory()
    enum = inv["source_enum"]
    assert {"uw", "sec", "yfinance"} <= set(enum)
    assert len(enum) < inv["totals"]["providers_in_code"]
    assert "derived" in inv["source_enum_not_a_provider"]


def test_who_counts_each_provider_is_read_from_the_counting_calls():
    """Ops logging plan step 5: ``counted`` says which half writes a provider's calls to ``provider_calls_daily``."""
    inv = providers_report.inventory()
    counted = {p["provider"]: p["counted"] for p in inv["providers"]}
    assert counted["ibkr"] == "both"               # the IBKR option jobs, and the TWS client for the News board
    assert counted["openfigi"] == "both"           # openfigi/map, and the dashboard's two OpenFIGI clients
    assert counted["uw"] == "both" and counted["sec"] == "both"
    assert counted["fda"] == "dashboard"           # a dashboard client with no builder of its own is still listed
    assert counted["wrds"] == "builder"
    assert set(counted.values()) <= {"builder", "dashboard", "both", "none"}
    assert any(c.startswith("rcdata/build/sec_reads/asker.py:") for c in inv["counted_at_run_time"])
    assert "| Counted |" in providers_report.markdown(inv)


def test_a_tuple_constant_names_its_provider():
    tree = ast.parse('SOURCE, DATASET_DIR = "fred", "series"\nPROVIDER = "x"\nlower = "y"\n')
    assert providers_report._all_constants(tree) == {"SOURCE": "fred", "DATASET_DIR": "series", "PROVIDER": "x"}


def test_finnhub_is_reported_as_builder_counted_with_caps_windows_column():
    """#1854 A9: finnhub appears through its counted builder call, and the report shows caps.WINDOWS."""
    inv = providers_report.inventory()
    finnhub_rows = [p for p in inv["providers"] if p["provider"] == "finnhub"]
    assert len(finnhub_rows) == 1
    finnhub_row = finnhub_rows[0]
    assert finnhub_row["counted"] == "builder"
    assert finnhub_row["window"] == "60 / 60 s"
    assert finnhub_row["in_need_catalog"] is True          # #1860: fundamentals.earnings_event names it
    assert finnhub_row["capped"] is False

    by_name = {p["provider"]: p for p in inv["providers"]}
    assert by_name["alpaca"]["window"] == "200 / 60 s"
    assert not by_name["wrds"]["window"]

    md = providers_report.markdown(inv)
    assert "| Window |" in md
    lines = md.splitlines()
    finnhub_line = next(line for line in lines if line.startswith("| `finnhub` |"))
    alpaca_line = next(line for line in lines if line.startswith("| `alpaca` |"))
    assert "| builder |" in finnhub_line and "| 60 / 60 s |" in finnhub_line
    assert "| 200 / 60 s |" in alpaca_line

