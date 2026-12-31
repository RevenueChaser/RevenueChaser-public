"""The fundamentals kind (build plan PR 12): registered at serving schema version 1, every dataset starts by hand,
``fundamentals/tables`` builds last, and a build with no source yet serves the spine's Tier A companies."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.rcdata import caps, ops, serving
from revenuechaser.rcdata.build import DATASETS, due
from revenuechaser.rcdata.build.fundamentals import KIND, tables

from . import fund_fixture as fx

FUND = [n for n, d in DATASETS.items() if d.kind == KIND]


def test_the_fundamentals_kind_is_served_at_its_version():
    """2 since ``earnings_reported`` (``uw/earnings``, avo's decision of 5 Nov 2026); 3 since the freeze of #645;
    4 since ``report_tables`` (#1048); 5 since ``earnings_report_history`` (#1181);
    6 since ``audit_flag`` (#1181 step C); 7 since ``earnings_transcript`` and the fiscal columns of
    ``earnings_report_history`` (#1214); 8 since ``recommendation_trend`` (#1856);
    9 since the ``ytd`` period type; 10 since ``segment_revenue.revenue_split`` (#2208);
    11 since ``source_difference`` (#2207); 12 since ``filing_item.accepted_at`` (#2825);
    13 since the period types of the standard a company left (#3141);
    14 since ``analyst_action`` and ``earnings_release`` (#3449);
    15 since ``bond`` and ``bond_day`` (#3456) and ``audit_flag``'s auditor opinions (#3457)."""
    assert serving.SERVING_SCHEMA_VERSION["fundamentals"] == 15 and "fundamentals" in serving.KINDS


def test_every_fundamentals_dataset_starts_by_hand_and_the_served_tables_build_last():
    assert FUND and FUND[-1] == tables.NAME
    assert all(getattr(DATASETS[n], "starts_by_hand", False) for n in FUND)
    assert all(due.is_due(DATASETS[n])[0] is False for n in FUND)            # not before a first CLI run


def test_the_day_caps_name_the_new_providers():
    assert caps.DAY_CAPS["alphavantage"] == 25 and "yfinance" not in caps.DAY_CAPS and "sec" not in caps.DAY_CAPS


def test_the_alpha_vantage_key_is_declared_by_name_only():
    from revenuechaser.core import credentials
    assert credentials.PROVIDERS["alphavantage"].env_var == "ALPHAVANTAGE_API_KEY"


def test_a_build_with_no_source_yet_serves_the_tier_a_companies():
    fx.spine()
    check = fx.run(tables.NAME, "2026-10-28")
    assert check["result"] in ("changed", "unchanged"), check["note"]
    assert set(tables.TABLES) <= {r[0] for r in fx.q("SELECT table_name FROM duckdb_tables()")}
    rows = fx.q("SELECT ticker, cik, gvkey, gsubind, spine_as_of, source FROM fundamental_company ORDER BY ticker")
    assert [r[0] for r in rows] == fx.TIER_A                                 # WFC-PC is Tier B
    assert rows[0] == ("HEI", "46619", "005567", "20101010", date(2026, 10, 27), "spine/security")
    assert fx.q("SELECT kind, version FROM serving_schema_version") == [
        ("fundamentals", serving.SERVING_SCHEMA_VERSION["fundamentals"])]


def test_no_spine_yet_builds_empty_tables_not_an_error():
    check = fx.run(tables.NAME, "2026-10-28")
    assert check["result"] == "unchanged" and fx.q("SELECT count(*) FROM fundamental_company") == [(0,)]


def test_the_spine_going_missing_refuses_the_swap_and_keeps_the_live_file():
    fx.spine()
    fx.run(tables.NAME, "2026-10-28")
    serving.live_path("spine").unlink()
    check = fx.run(tables.NAME, "2026-10-29")
    assert check["result"] == "failed" and "empties" in check["note"]
    assert fx.q("SELECT count(*) FROM fundamental_company") == [(len(fx.TIER_A),)]


@pytest.mark.parametrize("name", FUND)
def test_a_paused_dataset_sends_nothing(name):
    ops.schedule_pause(name, by="test")
    assert fx.run(name, "2026-10-28")["result"] == "skipped"


def test_a_404_that_the_caller_did_not_declare_missing_raises_and_counts_no_failure(http_mock):
    """#1304: ``common.get``'s raise spends a ``failures`` count only for provider trouble. A 404 the caller did
    not declare in ``missing`` still raises -- the dataset was asking for something it expected to be there --
    but it is the host answering, so the day's ``failures`` figure stays readable."""
    from revenuechaser.rcdata.build import base
    from revenuechaser.rcdata.build.fundamentals import common

    ctx = base.RunContext(run_id="r", dataset="d", sleep=lambda s: None)
    with pytest.raises(base.SourceError, match="HTTP 404"):
        common.get(ctx, "sec", "https://nothing.test/CIK0000320193.json")
    assert ctx.calls["sec"] == [1, 0, 0]

    http_mock.add("down.test", b"nope", status=503)
    with pytest.raises(base.SourceError, match="HTTP 503"):
        common.get(ctx, "sec", "https://down.test/CIK0000320193.json")
    assert ctx.calls["sec"] == [1 + base.HTTP_ATTEMPTS, 1, 0]
