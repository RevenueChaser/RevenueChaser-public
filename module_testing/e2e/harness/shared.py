"""Dashboards for the e2e fixtures: one per test (``conftest.dashboard``) or one shared by read-only tests.

A test module whose tests only read what one Fetch left behind shares one dashboard and one Fetch through
``shared_dashboard`` in a module- or class-scoped fixture, instead of booting a dashboard and fetching again for
every test. Under ``pytest -n 4 --dist loadgroup`` such a module marks its shared tests with one
``xdist_group``, so they land on one worker and the Fetch really runs once.
"""
from __future__ import annotations

import shutil
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest

from . import mock_provider_server as mps
from .dashboard_driver import Dashboard


def provider_env(base: str) -> dict[str, str]:
    """Environment that points every redirectable provider at the mock server at ``base``.

    ``UNUSUAL_WHALES_API_KEY`` is set to a dummy: the mock server accepts any
    token, and an unset key would trip the credential preflight before a single
    board ran.
    """
    return {
        "RC_E2E": "1",
        "RC_UW_BASE": f"{base}/api",
        "RC_UW_BASE_ROOT": base,
        "RC_SEC_WWW_BASE": base,
        "RC_SEC_DATA_BASE": base,
        "RC_FORM13F_INDEX_URL": f"{base}/data-research/sec-markets-data/form-13f-data-sets",
        # identity master (issue #85): every source adapter reads its own RC_<NAME>_BASE
        "RC_OPENFIGI_BASE": base,
        "RC_NASDAQTRADER_BASE": f"{base}/dynamic/SymDir",
        "RC_FDIC_BASE": base,
        "RC_WIKIPEDIA_BASE": base,
        "RC_SPDR_BASE": f"{base}/spdr",
        "OPENFIGI_API_KEY": "",
        "RC_FRED_BASE": f"{base}/fred/series/observations",
        "RC_CFTC_BASE": f"{base}/resource/udgc-27he.json",
        "UNUSUAL_WHALES_API_KEY": "e2e-test-token",
        # DeepSeek: the mock host, a dummy gate key (so the box's real one is never read) and the
        # off-peak gate open (so no test depends on the clock).
        "RC_DEEPSEEK_BASE": base,
        "LITELLM_RC_KEY": "e2e-test-token",
        "RC_DEEPSEEK_OFF_PEAK_ONLY": "0",
        # FRED short-circuits when its key is absent; keep it absent so a missing
        # fixture cannot silently reach the real internet.
        "FRED_API_KEY": "",
    }



@contextmanager
def running_dashboard(root: Path, store: Path, cache: Path, base_env: dict[str, str]) -> Iterator[Dashboard]:
    """A dashboard subprocess whose every writable root sits under ``root``; stopped on exit."""
    env = dict(base_env)
    env["SPX_GAMMA_DATA_ROOT"] = str(root / "spx_gamma")
    env["RC_PATREON_DATA_DIR"] = str(root / "patreon")
    # Every other root the subprocess writes to: inherited, it would be the root conftest's one folder per
    # RUN, which all xdist workers share (and the backup dir would be the host's real platform default).
    env["RC_EDGAR_DOCS_DIR"] = str(root / "edgar_docs")
    env["RAW_STORE_BACKUP_DIR"] = str(root / "backups")
    # #212: the backup start gate off, because that folder holds no copy and every Fetch press in this tier would
    # be refused. The gate's own refusals are unit-tested (``app/tests/test_build_request_backup_gate_212.py``).
    env["RC_BUILD_BACKUP_GATE"] = "0"
    # The market roots hold ops.sqlite, and with it the watch lists (PR 4): one per run, a pin one test made would
    # be every later dashboard's. A test that passes its own market roots keeps them.
    env.setdefault("RC_MARKET_DIR", str(root / "market"))
    env.setdefault("RC_MARKET_RAW_DIR", str(root / "market_raw"))
    env["RC_BACKTEST_DIR"] = str(root / "backtest")
    (root / "patreon").mkdir(exist_ok=True)
    dash = Dashboard(store_dir=store, cache_dir=cache, env=env,
                     log_path=root / "dashboard.log")
    try:
        dash.start()
        yield dash
    finally:
        dash.stop()


@contextmanager
def shared_dashboard(tmp_path_factory, mock_provider, name: str, env: dict[str, str] | None = None
                     ) -> Iterator[Dashboard]:
    """One dashboard for several read-only tests (a module- or class-scoped fixture builds on this).

    Its own store and cache, the default provider routes at the start; the caller seeds it and runs its Fetch
    once. The tests that share it may only read: a test that changes the store, the routes or the cache in a
    way a later test could see takes the function-scoped ``dashboard`` instead.
    """
    root = tmp_path_factory.mktemp(name)
    store, cache = root / ".store", root / ".cache"
    store.mkdir()
    cache.mkdir()
    mock_provider.reset()
    mps.default_routes(mock_provider)
    with running_dashboard(root, store, cache, {**provider_env(mock_provider.url), **(env or {})}) as dash:
        yield dash


#: Every column ``sec13f_ticker_period`` carries for the board (G9).
SEC13F_METRICS = ("shares", "value", "holders", "top10_pct", "hhi", "new_holders", "exited_holders", "buy_flow",
                  "sell_flow", "breadth", "breadth_chg")


def write_13f_totals(dashboard: Dashboard, totals: dict) -> dict:
    """Write the 13F tables the board reads into ``dashboard``'s ownership serving file (G9).

    Seeding the serving file directly is right: the build is a CLI path the dashboard never runs, and what the
    board's routes promise is "render whatever the store holds". ``{ticker: {"YYYY-MM-DD": {metric: value}}}``,
    the board's own shape. A plain function and not only a fixture, because a module-scoped fixture that shares one
    dashboard across read-only tests (#896) cannot request the function-scoped one.
    """
    import duckdb

    market = Path(dashboard.env["RC_MARKET_DIR"])
    market.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(market / "ownership.duckdb"))
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS sec13f_ticker_period (ticker TEXT, period DATE, "
                     + ", ".join(f"{m} DOUBLE" for m in SEC13F_METRICS) + ", filing_deadline DATE)")
        for ticker, by_period in totals.items():
            for period, cell in by_period.items():
                conn.execute("INSERT INTO sec13f_ticker_period (ticker, period, "
                             + ", ".join(SEC13F_METRICS) + ") VALUES (?, ?, "
                             + ", ".join("?" * len(SEC13F_METRICS)) + ")",
                             [ticker, period] + [cell.get(m) for m in SEC13F_METRICS])
    finally:
        conn.close()
    return totals


def serve_earnings_calendar(dashboard: Dashboard, rows: list[dict]) -> None:
    """Serve ``rows`` as ``dashboard``'s ``fundamentals.earnings_event`` (the Earnings Radar's calendar, #1860).

    Each row is an ``earnings_event`` row (``cik``, ``ticker``, ``report_date``, ``report_time``, ``eps_estimate``,
    ``source``, ``source_as_of``); the other columns stay empty. Built and swapped like any serving file, from the
    test process; the values are invented, never a provider's."""
    from revenuechaser.rcdata import serving
    from revenuechaser.rcdata.build.fundamentals.tables import EARNINGS_EVENT

    cols = [c for c, _ in EARNINGS_EVENT]
    with store_of(dashboard):
        Path(dashboard.env["RC_MARKET_DIR"]).mkdir(parents=True, exist_ok=True)
        with serving.build("fundamentals") as b:
            b.con.execute("CREATE TABLE earnings_event (" + ", ".join(f"{c} {t}" for c, t in EARNINGS_EVENT) + ")")
            for r in rows:
                b.con.execute(f"INSERT INTO earnings_event VALUES ({', '.join('?' * len(cols))})",
                              [r.get(c, False if c == "confirmed" else None) for c in cols])
            b.swap({"earnings_event": len(rows)})


@contextmanager
def store_of(dashboard: Dashboard) -> Iterator[None]:
    """``rawstore.STORE_DIR`` at ``dashboard``'s store and ``config.MARKET_DIR`` at its market root (the prices
    store's folder, G3) for the block: the test process reads and seeds through them."""
    from revenuechaser.core import config, rawstore
    mp = pytest.MonkeyPatch()
    mp.setattr(rawstore, "STORE_DIR", dashboard.store_dir)
    mp.setattr(config, "MARKET_DIR", dashboard.env["RC_MARKET_DIR"])
    try:
        yield
    finally:
        mp.undo()


def clear_cache_dir(cache_dir: Path) -> None:
    """Delete every rendered artifact — the "empty the cache" step."""
    for child in cache_dir.iterdir():
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()


def ops_rows(market_dir, table: str) -> list[dict]:
    """``table``'s rows in the ops store of the dashboard whose market root is ``market_dir``: ``ops.sqlite`` there,
    or its Redis namespace when ``RC_REDIS_URL`` is set (master plan Order 3). The test process reads them as the
    dashboard writes them, through ``rcdata.ops``; no file is opened by hand."""
    from revenuechaser.core import config
    from revenuechaser.rcdata import ops
    mp = pytest.MonkeyPatch()
    mp.setattr(config, "MARKET_DIR", Path(market_dir))
    try:
        return ops.rows(table)
    finally:
        mp.undo()
