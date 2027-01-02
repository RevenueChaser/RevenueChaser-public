"""v2 step 7 (#1317): the door's proxy — its route table, the four classes and the one function that authorises.

Everything a request is allowed or refused by lives in :func:`v2.door.proxy.decide`, which takes a method, a path
and the request's headers and returns a decision. That is deliberate: route authorisation is the kind of logic the
repository asks for a mutation check on, and a mutation check needs one named function to mutate. A decorator or a
chain of ``if`` statements spread through ``app.py`` could not be read red.

The rules these tests hold to, each from the run plan's row 7 and the Grok round-1 blocker it answers
(``/mnt/project-files/gui_redesign/revenuechaser_v2_plan.md`` §9 item 1):

* only a **named** route is proxied at all — anything else is 404, never forwarded;
* class **Guarded** is refused outright, by both methods, and is never forwarded;
* a **Write** needs ``Tailscale-User-Login``, and the caller's own ``X-RC-Panel`` is passed through rather than
  minted by the door, so the dashboard's cross-site check still sees the caller;
* the upstream is loopback or the door refuses to start, so no environment variable turns the proxy into a relay;
* every write and every guarded press is written to the write log, and the log carries no body and no header but
  the login.
"""
from __future__ import annotations

import json

import pytest

from revenuechaser.v2.door import config, proxy, writelog

LOGIN = {"tailscale-user-login": "tester@tailnet.invalid", "x-rc-panel": "v2"}


# ── the route table ─────────────────────────────────────────────────────────────────────────────────────────────

def test_every_route_in_the_table_carries_one_of_the_four_classes():
    assert proxy.ROUTES, "the table is empty"
    for route in proxy.ROUTES:
        assert isinstance(route.klass, proxy.RouteClass), route
    assert {r.klass for r in proxy.ROUTES} == set(proxy.RouteClass), "a class has no route"
    assert {klass.value for klass in proxy.RouteClass} == {"read", "private", "write", "guarded"}


def test_the_table_names_no_route_twice():
    patterns = [r.pattern for r in proxy.ROUTES]
    assert len(patterns) == len(set(patterns)), "a path is classified twice"


def test_every_pattern_is_an_absolute_path_with_no_wildcard_segment():
    for route in proxy.ROUTES:
        assert route.pattern.startswith("/"), route.pattern
        assert ":path}" not in route.pattern, f"{route.pattern} would match any depth"
        assert ".." not in route.pattern, route.pattern


def test_the_three_presses_avo_reserved_for_himself_are_guarded():
    """The builder timer, the Value Chain sync and a watch-list delete are never pressed through the door."""
    for path in ("/api/build/timer", "/run/module_value_chain", "/api/watchlist/stock/remove/NVDA"):
        route = proxy.classify(path)
        assert route is not None, f"{path} is not in the table at all, so a later edit could open it"
        assert route.klass is proxy.RouteClass.GUARDED, path


def test_no_route_that_spends_or_deletes_is_classified_read():
    """A Read is forwarded without a login, so a route that changes anything must never be one."""
    for route in proxy.ROUTES:
        if route.klass is not proxy.RouteClass.READ:
            continue
        for verb in ("/delete", "/remove", "/cancel", "/timer", "/run/"):
            assert verb not in route.pattern, f"{route.pattern} is Read but reads like a press"


def test_the_fundamentals_settings_are_read_freely_and_saved_only_as_a_write():
    """Live-funnel PR 5: the read, Save and Defaults are named for Fundamentals alone; no other board's settings
    route, and no ``{board}`` segment, reaches the dashboard through the door."""
    base = "/api/settings/board/module_fundamentals"
    assert proxy.decide("GET", base, {}).allowed
    for press in ("/save", "/reset"):
        assert proxy.decide("POST", base + press, LOGIN).allowed
        assert proxy.decide("POST", base + press, {"x-rc-panel": "v2"}).status == 403
        assert proxy.decide("GET", base + press, LOGIN).status == 405
    assert proxy.decide("POST", "/api/settings/board/module_swing_potential/save", LOGIN).status == 404


def test_the_llm_writers_are_read_freely_and_saved_only_as_a_write_with_the_login_forwarded():
    """#1318 (avo 12 Dec 2026): Save and Reset of the LLM writers are writes; the login goes on to the dashboard,
    which refuses a paid writer without it. No generic ``/api/settings/board/llm_writers`` route is opened."""
    base = "/api/settings/llm-writers"
    assert proxy.decide("GET", base, {}).allowed
    for press in ("/save", "/reset"):
        d = proxy.decide("POST", base + press, LOGIN)
        assert d.allowed and d.klass is proxy.RouteClass.WRITE and d.upstream_path == base + press
        assert proxy.decide("POST", base + press, {"x-rc-panel": "v2"}).status == 403
        assert proxy.decide("GET", base + press, LOGIN).status == 405
    assert proxy.LOGIN_HEADER in proxy.FORWARD_REQUEST_HEADERS
    assert proxy.decide("POST", "/api/settings/board/llm_writers/save", LOGIN).status == 404


def test_saved_views_are_read_freely_and_saved_or_deleted_only_as_a_write():
    """#2187 (avo 13 Dec 2026, "4B", "8A"): a v2 screen's views; the screen allowlist is the dashboard's."""
    base = "/api/settings/views/module_fundamentals"
    assert proxy.decide("GET", base, {}).allowed
    for press in ("/save", "/delete"):
        d = proxy.decide("POST", base + press, LOGIN)
        assert d.allowed and d.klass is proxy.RouteClass.WRITE and d.upstream_path == base + press
        assert proxy.decide("POST", base + press, {"x-rc-panel": "v2"}).status == 403
        assert proxy.decide("GET", base + press, LOGIN).status == 405
    assert proxy.decide("GET", "/api/settings/views/a/b", {}).status == 404


def test_alerts_are_read_freely_and_set_armed_or_deleted_only_as_a_write():
    """#1238 step 17: avo's price alerts."""
    base = "/api/settings/alerts"
    assert proxy.decide("GET", base, {}).allowed
    for press in ("/save", "/arm", "/delete"):
        d = proxy.decide("POST", base + press, LOGIN)
        assert d.allowed and d.klass is proxy.RouteClass.WRITE and d.upstream_path == base + press
        assert proxy.decide("POST", base + press, {"x-rc-panel": "v2"}).status == 403
        assert proxy.decide("GET", base + press, LOGIN).status == 405


def test_value_chain_refresh_is_a_write_while_its_fetch_stays_guarded():
    """avo "5A": only the model-only route is opened; the Fetch route is still refused and never forwarded."""
    d = proxy.decide("POST", "/run/module_value_chain/refresh", LOGIN)
    assert d.allowed and d.klass is proxy.RouteClass.WRITE
    assert proxy.classify("/run/module_value_chain").klass is proxy.RouteClass.GUARDED
    assert not proxy.decide("POST", "/run/module_value_chain", LOGIN).allowed


def test_relatedness_refresh_is_a_write_while_its_weekly_fetch_stays_guarded():
    d = proxy.decide("POST", "/run/module_relatedness/refresh", LOGIN)
    assert d.allowed and d.klass is proxy.RouteClass.WRITE
    assert proxy.decide("GET", "/run/module_relatedness/refresh", LOGIN).status == 405
    assert proxy.classify("/run/module_relatedness").klass is proxy.RouteClass.GUARDED
    assert proxy.decide("POST", "/run/module_relatedness", LOGIN).status == 403


def test_settings_reads_its_files_and_presses_for_a_recount_and_the_gateways_login():
    for path in ("/api/settings/files", "/api/settings/control", "/needs"):
        d = proxy.decide("GET", path, {})
        assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == path
        assert proxy.decide("POST", path, LOGIN).status == 405
    for path in ("/run/storage-picture", "/api/settings/ibkr-login"):
        d = proxy.decide("POST", path, LOGIN)
        assert d.allowed and d.klass is proxy.RouteClass.WRITE
        assert proxy.decide("POST", path, {}).status == 403, "a press without a login"
        assert proxy.decide("GET", path, LOGIN).status == 405
    # an ask of one need is written to the dashboard's request log, and a read needs no login
    assert proxy.decide("GET", "/needs/prices.bars", LOGIN).status == 404


def test_the_status_lane_reads_the_universes_count():
    d = proxy.decide("GET", "/api/universe", {})
    assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == "/api/universe"
    assert proxy.decide("POST", "/api/universe", LOGIN).status == 405


def test_sec13f_refresh_is_a_write_and_only_its_v2_reads_are_open():
    d = proxy.decide("POST", "/run/module_sec_13f", LOGIN)
    assert d.allowed and d.klass is proxy.RouteClass.WRITE
    assert proxy.decide("POST", "/run/module_sec_13f", {}).status == 403
    assert proxy.decide("GET", "/run/module_sec_13f", LOGIN).status == 405
    for path in ("/api/sec_13f/v2/state", "/api/sec_13f/BRK.B/extras", "/api/sec_13f/filers",
                 "/api/sec_13f/v2/filers/1067983", "/api/sec_13f/reported_by", "/api/sec_13f/reveals",
                 "/api/sec_13f/etfs", "/api/sec_13f/etfs/VTI", "/api/sec_13f/congress",
                 "/api/sec_13f/insiders"):
        d = proxy.decide("GET", path, {})
        assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == path
        assert proxy.decide("POST", path, LOGIN).status == 405
    # v1's own chart routes, and a depth the table never read.
    for path in ("/api/sec_13f/AAPL", "/api/sec_13f/types/value_investor", "/api/sec_13f/filers/1067983",
                 "/api/sec_13f", "/api/sec_13f/a/b/extras", "/api/sec_13f/v2/filers", "/api/sec_13f/v2/filers/1/2",
                 "/api/sec_13f/etfs/VTI/x", "/run/module_sec_13f/refresh"):
        for method in ("GET", "POST"):
            assert proxy.decide(method, path, LOGIN).status == 404, path


def test_lifecycle_has_one_press():
    d = proxy.decide("POST", "/run/module_lifecycle", LOGIN)
    assert d.allowed and d.klass is proxy.RouteClass.WRITE and d.upstream_path == "/run/module_lifecycle"
    assert proxy.decide("POST", "/run/module_lifecycle", {}).status == 403
    assert proxy.decide("GET", "/run/module_lifecycle", LOGIN).status == 405


def test_chart_setups_has_one_press():
    path = "/run/module_chart_setups"
    assert proxy.decide("POST", path, LOGIN).klass is proxy.RouteClass.WRITE
    assert [proxy.decide("POST", path, {}).status, proxy.decide("GET", path, LOGIN).status] == [403, 405]


def test_implied_probability_is_one_live_read_and_its_job_stays_closed():
    d = proxy.decide("GET", "/api/oipd/v2", {})
    assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == "/api/oipd/v2"
    assert proxy.decide("POST", "/api/oipd/v2", LOGIN).status == 405
    for path in ("/run/module_oipd", "/run/module_oipd/refresh", "/api/oipd/v2/SPY", "/api/oipd/odds/KXCPIYOY", "/api/oipd"):
        assert proxy.decide("POST", path, LOGIN).status == 404, path


def test_the_market_odds_are_a_private_read():
    """#1819: Kalshi's permission is for the owner's own research, so the odds need a login and his own page."""
    path, who = "/api/oipd/odds", {"tailscale-user-login": LOGIN["tailscale-user-login"]}
    d = proxy.decide("GET", path, who)
    assert d.allowed and d.klass is proxy.RouteClass.PRIVATE and d.upstream_path == path
    for headers in ({}, {"x-rc-panel": "v2"}, {**who, "sec-fetch-site": "cross-site"}, {**who, "origin": "null"}):
        assert proxy.decide("GET", path, headers).status == 403
    assert proxy.decide("POST", path, LOGIN).status == 405


def test_financials_is_read_live_and_its_job_stays_closed():
    for path in ("/api/financials/v2", "/api/financials/v2/names"):
        d = proxy.decide("GET", path, {})
        assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == path
        assert proxy.decide("POST", path, LOGIN).status == 405
    for path in ("/run/quick", "/run/module_financials", "/run/quick/refresh", "/api/financials/v2/NORD", "/api/financials"):
        assert proxy.decide("POST", path, LOGIN).status == 404, path


def test_the_ticker_page_is_one_live_read():
    d = proxy.decide("GET", "/api/company/v2", {})
    assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == "/api/company/v2"
    assert proxy.decide("POST", "/api/company/v2", LOGIN).status == 405
    assert proxy.decide("GET", "/api/company/v2/NORD", {}).status == 404


def test_sector_rotation_is_read_live_and_its_fetch_stays_closed():
    for path in ("/api/rotation/v2", "/api/rotation/v2/extras", "/api/rotation/v2/heatmap", "/api/rotation/v2/holdings", "/api/rotation/v2/trail"):
        d = proxy.decide("GET", path, {})
        assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == path
        assert proxy.decide("POST", path, LOGIN).status == 405
    for path in ("/run/rotation", "/run/rotation/refresh", "/run/moneyflow", "/api/rotation/v2/holdings/XLK", "/api/rotation/weeks"):
        assert proxy.decide("POST", path, LOGIN).status == 404, path


def test_spx_gamma_is_read_live_and_its_history_pull_stays_closed():
    assert proxy.classify("/run/spxgamma").klass is proxy.RouteClass.WRITE
    for path in ("/api/spxgamma/v2", "/api/spxgamma/v2/days", "/api/spxgamma/v2/stock"):
        d = proxy.decide("GET", path, {})
        assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == path
        assert proxy.decide("POST", path, LOGIN).status == 405
    for path in ("/run/spxgamma_history", "/run/module_spx_gamma/refresh", "/api/spxgamma/history", "/api/spxgamma/latest",
                 "/api/spxgamma/v2/stock/x"):
        for method in ("GET", "POST"):
            assert proxy.decide(method, path, LOGIN).status == 404, path


def test_earnings_radar_is_read_live_and_v1s_refresh_stays_closed():
    assert proxy.classify("/run/earnings").klass is proxy.RouteClass.WRITE
    d = proxy.decide("GET", "/api/earnings/v2", {})
    assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == "/api/earnings/v2"
    assert proxy.decide("POST", "/api/earnings/v2", LOGIN).status == 405
    d = proxy.decide("GET", "/api/earnings/v2/around", {})
    assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == "/api/earnings/v2/around"
    assert proxy.decide("POST", "/api/earnings/v2/around", LOGIN).status == 405
    for path in ("/run/earnings/refresh", "/run/module_earnings_radar/refresh"):
        for method in ("GET", "POST"):
            assert proxy.decide(method, path, LOGIN).status == 404, path


def test_welcome_is_read_live_and_its_fetch_stays_closed():
    d = proxy.decide("GET", "/api/welcome/v2", {})
    assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == "/api/welcome/v2"
    assert proxy.decide("POST", "/api/welcome/v2", LOGIN).status == 405
    for path in ("/run/module_welcome", "/run/module_welcome/refresh"):
        assert proxy.decide("POST", path, LOGIN).status == 404, path


def test_news_reads_and_asks_ibkr_for_one_stock_and_starts_no_pass():
    for path in ("/api/news/v2", "/api/news/v2/picker", "/api/news/headlines", "/api/news/ticker/BRK.B", "/api/news/call/NVDA"):
        d = proxy.decide("GET", path, {})
        assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == path
        assert proxy.decide("POST", path, LOGIN).status == 405
    d = proxy.decide("POST", "/run/news_ticker", LOGIN)
    assert d.allowed and d.klass is proxy.RouteClass.WRITE and d.upstream_path == "/run/news_ticker"
    assert proxy.decide("POST", "/run/news_ticker", {}).status == 403 and proxy.decide("GET", "/run/news_ticker", LOGIN).status == 405
    # A language model, or X with avo's own login: in the table, and shut.
    for path in ("/run/news_reading", "/run/news_sentiment", "/run/news_x_follow"):
        d = proxy.decide("POST", path, LOGIN)
        assert d.status == 403 and d.klass is proxy.RouteClass.GUARDED, path
    # The board's Fetch, its passes and the windowed reads belong to the timers and to v1.
    for path in ("/run/module_news", "/run/module_news/refresh", "/run/news_headlines", "/api/news/events",
                 "/api/news/reading", "/api/news/ticker", "/api/news/ticker/A/B"):
        for method in ("GET", "POST"):
            assert proxy.decide(method, path, LOGIN).status == 404, path


PORTFOLIO = "/api/portfolio/v2"


def test_the_portfolio_is_read_with_a_login_only():
    """#1818: a private read. The panel header is a press's; the job that asks IBKR stays closed."""
    who = {"tailscale-user-login": LOGIN["tailscale-user-login"]}
    for method in ("GET", "HEAD"):
        d = proxy.decide(method, PORTFOLIO, who)
        assert d.allowed and d.klass is proxy.RouteClass.PRIVATE and d.upstream_path == PORTFOLIO
    for headers in ({}, {"x-rc-panel": "v2"}, {"tailscale-user-login": "  "}):
        d = proxy.decide("GET", PORTFOLIO, headers)
        assert not d.allowed and d.status == 403 and d.upstream_path == ""
    assert proxy.decide("POST", PORTFOLIO, LOGIN).status == 405
    for path in ("/run/portfolio", "/api/portfolio", "/api/portfolio/v2/x"):
        for method in ("GET", "POST"):
            assert proxy.decide(method, path, LOGIN).status == 404, path


@pytest.mark.parametrize("extra", [{"sec-fetch-site": "cross-site"}, {"sec-fetch-site": "same-site"}, {"origin": "null"},
                                   {"origin": "https://someone-elses.example"}])
def test_another_page_cannot_read_the_portfolio(extra):
    d = proxy.decide("GET", PORTFOLIO, {**LOGIN, **extra})
    assert not d.allowed and d.status == 403 and d.klass is proxy.RouteClass.PRIVATE


def test_leaps_is_one_live_read_and_its_old_scan_stays_closed():
    d = proxy.decide("GET", "/api/leaps/v2", {})
    assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == "/api/leaps/v2"
    assert proxy.decide("POST", "/api/leaps/v2", LOGIN).status == 405
    for path in ("/run/module_leaps", "/run/module_leaps/refresh", "/api/leaps/v2/x", "/api/leaps"):
        assert proxy.decide("POST", path, LOGIN).status == 404, path


def test_credit_report_is_two_live_reads_and_its_pdf_reading_stays_closed():
    for path in ("/api/credit-report/v2", "/api/credit-report/v2/debts"):
        d = proxy.decide("GET", path, {})
        assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == path
        assert proxy.decide("POST", path, LOGIN).status == 405
    for path in ("/run/credit_report", "/run/module_credit_report", "/run/module_credit_report/refresh", "/api/credit-report"):
        assert proxy.decide("POST", path, LOGIN).status == 404, path


def test_backtest_is_one_live_read_and_one_press():
    d = proxy.decide("GET", "/api/backtest/v2", {})
    assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == "/api/backtest/v2"
    assert proxy.decide("POST", "/api/backtest/v2", LOGIN).status == 405
    d = proxy.decide("POST", "/run/backtest", LOGIN)
    assert d.allowed and d.klass is proxy.RouteClass.WRITE and d.upstream_path == "/run/backtest"
    assert proxy.decide("POST", "/run/backtest", {}).status == 403 and proxy.decide("GET", "/run/backtest", LOGIN).status == 405
    for path in ("/run/module_backtest", "/run/backtest/refresh", "/api/backtest", "/api/backtest/v2/x"):
        assert proxy.decide("POST", path, LOGIN).status == 404, path


def test_the_two_lists_of_companies_are_read_and_start_nothing():
    for path in ("/api/on-boards/v2", "/api/volatility/v2"):
        d = proxy.decide("GET", path, {})
        assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == path
        assert proxy.decide("POST", path, LOGIN).status == 405
    for path in ("/run/module_on_boards", "/run/module_volatility"):
        assert proxy.decide("POST", path, LOGIN).status == 404, path


def test_comovement_presses_only_recluster_stored_prices():
    for path in ("/run/module_comovement/refresh", "/run/module_comovement/variant/all/qqq/5/126"):
        d = proxy.decide("POST", path, LOGIN)
        assert d.allowed and d.klass is proxy.RouteClass.WRITE and d.upstream_path == path
        assert proxy.decide("GET", path, LOGIN).status == 405
    for path in ("/run/module_comovement", "/run/module_comovement/variant/all/qqq/5",
                 "/run/module_comovement/variant/../qqq/5/126", "/run/module_comovement/variant/a%2Fb/qqq/5/126"):
        assert proxy.decide("POST", path, LOGIN).status == 404


def test_the_lower_database_parts_are_reads_only():
    """#2190: the need catalog and the Board inputs are reads; neither path takes a press."""
    for base in ("/api/settings/needs", "/api/settings/board-inputs", "/api/settings/fetch-extras"):
        d = proxy.decide("GET", base, {})
        assert d.allowed and d.klass is proxy.RouteClass.READ and d.upstream_path == base
        assert proxy.decide("POST", base, LOGIN).status == 405


# ── the decision ────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_path_that_is_not_in_the_table_is_not_proxied():
    d = proxy.decide("GET", "/api/made/up", {})
    assert not d.allowed and d.status == 404 and d.klass is None


def test_a_read_is_allowed_with_no_login_at_all():
    d = proxy.decide("GET", "/api/settings/status", {})
    assert d.allowed and d.klass is proxy.RouteClass.READ
    assert d.upstream_path == "/api/settings/status"


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_a_read_route_pressed_with_a_write_method_is_405_not_a_write(method):
    d = proxy.decide(method, "/api/settings/status", LOGIN)
    assert not d.allowed and d.status == 405


def test_a_write_with_a_login_and_the_panel_header_is_allowed():
    d = proxy.decide("POST", "/api/build/request/spine/security", LOGIN)
    assert d.allowed and d.klass is proxy.RouteClass.WRITE
    assert d.upstream_path == "/api/build/request/spine/security"


def test_a_write_without_a_login_is_refused_403():
    d = proxy.decide("POST", "/api/build/request/spine/security", {"x-rc-panel": "v2"})
    assert not d.allowed and d.status == 403
    assert "login" in d.reason


def test_a_blank_login_is_no_login():
    headers = {"tailscale-user-login": "   ", "x-rc-panel": "v2"}
    assert not proxy.decide("POST", "/api/build/request/spine/security", headers).allowed


def test_a_write_without_the_callers_panel_header_is_refused():
    """The door never mints ``X-RC-Panel``: the dashboard's own check must see the caller, not the door."""
    headers = {"tailscale-user-login": "tester@tailnet.invalid"}
    d = proxy.decide("POST", "/api/build/request/spine/security", headers)
    assert not d.allowed and d.status == 403 and "panel" in d.reason


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_a_guarded_route_is_refused_by_both_methods_even_with_a_login(method):
    d = proxy.decide(method, "/api/build/timer", LOGIN)
    assert not d.allowed and d.status == 403
    assert d.klass is proxy.RouteClass.GUARDED
    assert not d.upstream_path, "a guarded route must not even name an upstream path"


@pytest.mark.parametrize("site", ["cross-site", "same-site"])
def test_a_write_the_browser_says_came_from_another_page_is_refused(site):
    """Another port on the same host is ``same-site``, which is why that value counts as another site (#231)."""
    d = proxy.decide("POST", "/api/build/request/spine/security", {**LOGIN, "sec-fetch-site": site})
    assert not d.allowed and d.status == 403


@pytest.mark.parametrize("site", ["same-origin", "none", ""])
def test_the_doors_own_pages_and_the_address_bar_are_not_another_site(site):
    assert proxy.decide("POST", "/api/build/request/spine/security", {**LOGIN, "sec-fetch-site": site}).allowed


def test_an_origin_outside_the_host_allowlist_is_refused():
    d = proxy.decide("POST", "/api/build/request/spine/security",
                     {**LOGIN, "origin": "https://someone-elses.example"})
    assert not d.allowed and d.status == 403


def test_the_literal_null_origin_is_refused():
    d = proxy.decide("POST", "/api/build/request/spine/security", {**LOGIN, "origin": "null"})
    assert not d.allowed and d.status == 403


def test_the_doors_own_origin_is_accepted(monkeypatch):
    monkeypatch.setenv("RC_DOOR_HOSTS", "127.0.0.1,homesrv.example")
    d = proxy.decide("POST", "/api/build/request/spine/security",
                     {**LOGIN, "origin": "https://homesrv.example:8100"})
    assert d.allowed


def test_the_header_names_are_matched_whatever_their_case():
    headers = {"Tailscale-User-Login": "tester@tailnet.invalid", "X-RC-Panel": "v2"}
    assert proxy.decide("POST", "/api/build/request/spine/security", headers).allowed


# ── the path, rebuilt and never passed through ──────────────────────────────────────────────────────────────────

def test_the_upstream_path_is_rebuilt_from_the_pattern_and_the_matched_segments():
    d = proxy.decide("GET", "/api/job/abc-123", {})
    assert d.allowed and d.upstream_path == "/api/job/abc-123"


@pytest.mark.parametrize("path", [
    "/api/job/../../api/build/timer",
    "/api/job/a%2f..%2fb",
    "/api/job/a/b",
    "/api/job/",
    "//api/job/x",
    "/api/job/a b",
])
def test_a_segment_that_is_not_one_plain_segment_is_not_proxied(path):
    """The forwarded path is rebuilt from the table, so a traversal cannot reach a route the table never named."""
    d = proxy.decide("GET", path, {})
    assert not d.allowed, f"{path} was allowed as {d.upstream_path!r}"


def test_a_trailing_slash_is_not_the_same_route():
    assert not proxy.decide("GET", "/api/settings/status/", {}).allowed


# ── the upstream ────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_upstream_defaults_to_the_dashboard_on_loopback():
    assert proxy.upstream_base() == "http://127.0.0.1:8000"


@pytest.mark.parametrize("url", [
    "http://example.com:8000",
    "http://10.0.0.5:8000",
    "https://homesrv.rhinoceros-dominant.ts.net:8000",
    "file:///etc/passwd",
    "http://127.0.0.1:8000@example.com",
])
def test_an_upstream_that_is_not_loopback_is_refused(monkeypatch, url):
    """The dashboard is on the same box. A door that would forward anywhere else is a relay, so it refuses."""
    monkeypatch.setenv("RC_DOOR_UPSTREAM", url)
    with pytest.raises(proxy.UnsafeUpstream):
        proxy.upstream_base()


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000", "http://localhost:8000", "http://[::1]:8000"])
def test_a_loopback_upstream_is_accepted(monkeypatch, url):
    monkeypatch.setenv("RC_DOOR_UPSTREAM", url)
    assert proxy.upstream_base() == url


def test_only_the_named_headers_are_forwarded_upstream():
    """The caller's identity and panel header go; a cookie or an authorization header never does."""
    sent = proxy.forwarded_headers({**LOGIN, "cookie": "session=secret", "authorization": "Bearer t",
                                    "content-type": "application/json", "host": "evil.example"})
    assert set(sent) == {"X-RC-Panel", "Tailscale-User-Login", "Content-Type"}
    assert sent["Tailscale-User-Login"] == "tester@tailnet.invalid"
    assert sent["X-RC-Panel"] == "v2"


def test_the_forwarded_panel_header_is_the_callers_value_not_one_the_door_invented():
    assert proxy.forwarded_headers({**LOGIN, "x-rc-panel": "settings"})["X-RC-Panel"] == "settings"


# ── the write log ───────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def log_file(tmp_path, monkeypatch):
    path = tmp_path / "writes.log"
    monkeypatch.setenv("RC_DOOR_WRITE_LOG", str(path))
    return path


def _lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_an_allowed_write_is_logged_with_its_login_class_and_status(log_file):
    writelog.record(proxy.decide("POST", "/api/build/request/spine/security", LOGIN),
                    method="POST", path="/api/build/request/spine/security",
                    login="tester@tailnet.invalid", status=200, duration_ms=12)
    row, = _lines(log_file)
    assert row["login"] == "tester@tailnet.invalid"
    assert row["klass"] == "write" and row["outcome"] == "allowed" and row["status"] == 200
    assert row["path"] == "/api/build/request/spine/security"
    assert row["ts"].endswith("Z")


def test_a_refused_guarded_press_is_logged_with_its_reason(log_file):
    d = proxy.decide("POST", "/api/build/timer", LOGIN)
    writelog.record(d, method="POST", path="/api/build/timer", login="tester@tailnet.invalid",
                    status=403, duration_ms=0)
    row, = _lines(log_file)
    assert row["klass"] == "guarded" and row["outcome"] == "refused" and row["status"] == 403
    assert row["reason"] == d.reason


def test_the_log_carries_no_body_no_query_and_no_header_but_the_login(log_file):
    writelog.record(proxy.decide("POST", "/api/build/request/spine/security", LOGIN),
                    method="POST", path="/api/build/request/spine/security",
                    login="tester@tailnet.invalid", status=200, duration_ms=1)
    row, = _lines(log_file)
    assert set(row) == {"ts", "login", "method", "path", "klass", "outcome", "reason", "status", "duration_ms"}


def test_a_login_cannot_forge_a_second_log_line(log_file):
    """A header value is a caller's text: one press is one line, whatever newlines the value holds."""
    writelog.record(proxy.decide("POST", "/api/build/timer", LOGIN), method="POST", path="/api/build/timer",
                    login="a@b.invalid\n{\"login\": \"root\"}", status=403, duration_ms=0)
    rows = _lines(log_file)
    assert len(rows) == 1
    assert "\n" not in rows[0]["login"]


def test_an_overlong_login_is_truncated_rather_than_written_whole(log_file):
    writelog.record(proxy.decide("POST", "/api/build/timer", LOGIN), method="POST", path="/api/build/timer",
                    login="x" * 5000, status=403, duration_ms=0)
    assert len(_lines(log_file)[0]["login"]) <= writelog.MAX_LOGIN_CHARS


def test_with_no_log_path_set_the_record_still_works_and_writes_no_file(tmp_path, monkeypatch):
    """The container is ``read_only: true``; the line goes to the process log, which journald keeps."""
    monkeypatch.delenv("RC_DOOR_WRITE_LOG", raising=False)
    assert config.write_log_path() is None
    writelog.record(proxy.decide("POST", "/api/build/timer", LOGIN), method="POST", path="/api/build/timer",
                    login="tester@tailnet.invalid", status=403, duration_ms=0)
    assert not list(tmp_path.iterdir())


def test_a_read_is_not_written_to_the_write_log(log_file):
    assert writelog.should_record(proxy.decide("GET", "/api/settings/status", {})) is False
    for klass in (proxy.RouteClass.WRITE, proxy.RouteClass.GUARDED):
        assert writelog.should_record(proxy.Decision(False, 403, klass, "x")) is True


# ── the HTTP surface ────────────────────────────────────────────────────────────────────────────────────────────
#
# The unit tier opens no socket at all (the root ``conftest.py`` raises ``NetworkAccessAttempted``), so the
# forwarding itself is stubbed here and driven over a real socket in ``module_testing/e2e/test_v2_door.py``.
# What these tests are for is the wiring: that the method guard lets a proxy write through and nothing else, and
# that a refusal never reaches :func:`proxy.forward`.

fastapi_testclient = pytest.importorskip("fastapi.testclient")

HOST = "127.0.0.1"


@pytest.fixture
def client(monkeypatch, log_file):
    """A door whose proxy records what it would have forwarded instead of forwarding it."""
    from revenuechaser.v2.door import app as door_app

    monkeypatch.setenv("RC_DOOR_HOSTS", HOST)
    sent = []

    def fake_forward(method, upstream_path, query, headers, body):
        sent.append({"method": method, "path": upstream_path, "query": query, "headers": headers, "body": body})
        return 200, {"Content-Type": "application/json"}, b'{"ok": true}'

    monkeypatch.setattr(proxy, "forward", fake_forward)
    with fastapi_testclient.TestClient(door_app.create_app(), base_url=f"http://{HOST}:8100") as c:
        c.sent = sent
        c.log_file = log_file
        yield c


def _url(path: str) -> str:
    return f"{config.API_PREFIX}/proxy{path}"


def test_a_proxied_read_is_forwarded_and_answered(client):
    r = client.get(_url("/api/settings/status"))
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert client.sent[0]["path"] == "/api/settings/status"


def test_a_proxied_read_keeps_the_query_string(client):
    client.get(_url("/api/settings/lookup/AAPL"), params={"force": "1"})
    assert client.sent[0]["query"] == "force=1"


def test_a_proxied_write_with_a_login_is_forwarded_with_the_callers_headers(client):
    r = client.post(_url("/api/build/request/spine/security"), headers={
        "Tailscale-User-Login": "tester@tailnet.invalid", "X-RC-Panel": "v2"})
    assert r.status_code == 200
    assert client.sent[0]["headers"]["Tailscale-User-Login"] == "tester@tailnet.invalid"
    assert client.sent[0]["headers"]["X-RC-Panel"] == "v2"


PRESS = {"Tailscale-User-Login": "tester@tailnet.invalid", "X-RC-Panel": "v2"}
FORM = "application/x-www-form-urlencoded"


#: Presses the dashboard would read as a Fetch, or could.
FETCHES = [
    (b"", FORM), (b"refresh_universe=1", FORM), (b"no_fetch=", FORM), (b"no_fetch=1&refresh_universe=1", FORM),
    (b"no_fetch=1", "text/plain"), (b"no_fetch=1", None)]


@pytest.mark.parametrize("body, media", FETCHES)
def test_a_fundamentals_press_that_would_fetch_is_400_and_is_never_forwarded(client, body, media):
    """#2176 L5: the dashboard starts a full Fetch when the form has no ``no_fetch``; v2 only refreshes."""
    headers = {**PRESS, "Content-Type": media} if media else PRESS
    r = client.post(_url("/run/module_fundamentals"), headers=headers, content=body)
    assert r.status_code == 400
    assert client.sent == [], "a Fetch reached the dashboard"


@pytest.mark.parametrize("media", [FORM, FORM + ";charset=UTF-8"])
def test_the_fundamentals_refresh_press_is_forwarded_as_sent(client, media):
    r = client.post(_url("/run/module_fundamentals"), headers={**PRESS, "Content-Type": media}, content=b"no_fetch=1")
    assert r.status_code == 200
    assert client.sent[0]["body"] == b"no_fetch=1"


@pytest.mark.parametrize("body, media", FETCHES)
def test_a_swing_press_that_would_fetch_is_400_and_is_never_forwarded(client, body, media):
    headers = {**PRESS, "Content-Type": media} if media else PRESS
    assert client.post(_url("/run/swing"), headers=headers, content=body).status_code == 400
    assert client.sent == [], "a Fetch reached the dashboard"


def test_the_swing_refresh_press_is_a_write_and_is_forwarded_as_sent(client):
    route = proxy.classify("/run/swing")
    assert route is not None and route.klass is proxy.RouteClass.WRITE
    assert not proxy.decide("POST", "/run/swing", {}).allowed, "no login, no press"
    assert not proxy.decide("GET", "/run/swing", LOGIN).allowed
    r = client.post(_url("/run/swing"), headers={**PRESS, "Content-Type": FORM}, content=b"no_fetch=1")
    assert r.status_code == 200
    assert client.sent[0]["body"] == b"no_fetch=1"


DAYS = {"/run/spxgamma": b"date=2026-12-22", "/run/earnings": b"dates=2026-12-22%2C2026-12-23"}


@pytest.mark.parametrize("path", sorted(DAYS))
def test_a_fetch_for_picked_days_is_a_write_and_is_forwarded_as_sent(client, path):
    route = proxy.classify(path)
    assert route is not None and route.klass is proxy.RouteClass.WRITE
    assert not proxy.decide("POST", path, {}).allowed, "no login, no press"
    assert not proxy.decide("GET", path, LOGIN).allowed
    assert not proxy.decide("POST", path, {**LOGIN, "Sec-Fetch-Site": "cross-site"}).allowed
    r = client.post(_url(path), headers={**PRESS, "Content-Type": FORM}, content=DAYS[path])
    assert r.status_code == 200
    assert client.sent[0]["body"] == DAYS[path] and client.sent[0]["headers"]["X-RC-Panel"] == "v2"


@pytest.mark.parametrize("path, body, headers", [
    ("/run/spxgamma", b"", {}), ("/run/spxgamma", b"date=2026-12-22&force=1", {}), ("/run/spxgamma", b"force=1", {}),
    ("/run/spxgamma", b"date=2026-12-22,2026-12-23", {}), ("/run/spxgamma", b"date=today", {}), ("/run/spxgamma", b"date=", {}),
    ("/run/spxgamma", b"asof=2026-12-22", {}), ("/run/spxgamma", b"date=2026-12-22&date=2026-12-23", {}),
    ("/run/spxgamma", b"date=2026-12-22", {"Content-Type": "text/plain"}), ("/run/spxgamma", b"date=2026-12-22", {"X-RC-Panel": "cli"}),
    ("/run/earnings", b"", {}), ("/run/earnings", b"start=2020-01-01&end=2026-12-23", {}), ("/run/earnings", b"dates=2026-12-22,", {}),
    ("/run/earnings", b"dates=" + b",".join([b"2026-12-22"] * 201), {}), ("/run/earnings", b"dates=2026-12-22", {"X-RC-Panel": "dashboard"})])
def test_a_fetch_that_names_anything_but_its_days_is_400_and_is_never_forwarded(client, path, body, headers):
    assert client.post(_url(path), headers={**PRESS, "Content-Type": FORM, **headers}, content=body).status_code == 400
    assert client.sent == [], "the press reached the dashboard"


@pytest.mark.parametrize("path", sorted(DAYS))
def test_a_fetch_carries_no_query_string(client, path):
    assert client.post(_url(path) + "?force=1", headers={**PRESS, "Content-Type": FORM}, content=DAYS[path]).status_code == 400
    assert client.sent == [], "the press reached the dashboard"


BACK = b"page=20261224T140205123456Z"


def test_the_replaced_earnings_page_is_put_back_by_its_name_only(client):
    path = "/run/earnings/put-back"
    assert proxy.classify(path).klass is proxy.RouteClass.WRITE
    assert not proxy.decide("POST", path, {}).allowed and not proxy.decide("GET", path, LOGIN).allowed
    sent = {**PRESS, "Content-Type": FORM}
    for body in (b"", b"page=", b"page=../earnings_radar_latest", BACK + b"&page=x", BACK + b"\n", b"id=20261224T140205123456Z"):
        assert client.post(_url(path), headers=sent, content=body).status_code == 400, body
    assert client.post(_url(path) + "?x=1", headers=sent, content=BACK).status_code == 400
    assert client.sent == [], "the press reached the dashboard"
    assert client.post(_url(path), headers=sent, content=BACK).status_code == 200
    assert client.sent[0]["body"] == BACK
    read = proxy.decide("GET", "/api/earnings/v2/before-fetch", {})
    assert read.allowed and read.klass is proxy.RouteClass.READ


@pytest.mark.parametrize("body, media", FETCHES)
def test_an_asymmetric_growth_press_that_would_fetch_is_400_and_is_never_forwarded(client, body, media):
    headers = {**PRESS, "Content-Type": media} if media else PRESS
    assert client.post(_url("/run/module_asymmetric_growth"), headers=headers, content=body).status_code == 400
    assert client.sent == [], "a Fetch reached the dashboard"


def test_the_asymmetric_growth_refresh_press_is_a_write_and_is_forwarded_as_sent(client):
    route = proxy.classify("/run/module_asymmetric_growth")
    assert route is not None and route.klass is proxy.RouteClass.WRITE
    assert not proxy.decide("POST", "/run/module_asymmetric_growth", {}).allowed, "no login, no press"
    headers = {**PRESS, "Content-Type": FORM}
    r = client.post(_url("/run/module_asymmetric_growth"), headers=headers, content=b"no_fetch=1")
    assert r.status_code == 200
    assert client.sent[0]["body"] == b"no_fetch=1"


def test_a_write_without_a_login_is_403_and_is_never_forwarded(client):
    r = client.post(_url("/api/build/request/spine/security"), headers={"X-RC-Panel": "v2"})
    assert r.status_code == 403
    assert client.sent == [], "a refused write reached the dashboard"


# The watch-list delete left this list on 13 Dec 2026 (now a Write); the old job-list remove route that stays Guarded
# is checked by class in test_the_three_presses_avo_reserved_for_himself_are_guarded.
@pytest.mark.parametrize("path", ["/api/build/timer", "/run/module_value_chain", "/run/module_relatedness"])
def test_every_guarded_route_is_403_over_http_and_never_forwarded(client, path):
    for call in (client.post, client.get):
        r = call(_url(path), headers={"Tailscale-User-Login": "tester@tailnet.invalid", "X-RC-Panel": "v2"})
        assert r.status_code == 403, path
    assert client.sent == [], path


def test_a_path_the_table_does_not_name_is_404_and_never_forwarded(client):
    assert client.post(_url("/api/build/switch/does-not-exist/extra/depth"), headers={
        "Tailscale-User-Login": "tester@tailnet.invalid", "X-RC-Panel": "v2"}).status_code == 404
    assert client.get(_url("/api/made/up")).status_code == 404
    assert client.sent == []


@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE"])
def test_the_proxy_prefix_takes_only_get_and_post(client, method):
    r = client.request(method, _url("/api/build/request/spine/security"), headers={
        "Tailscale-User-Login": "tester@tailnet.invalid", "X-RC-Panel": "v2"})
    assert r.status_code == 405
    assert client.sent == []


def test_the_read_routes_outside_the_proxy_are_still_read_only(client):
    """Step 7 opens one prefix and not the door: a POST anywhere else is still refused by the method guard."""
    for path in (f"{config.API_PREFIX}/boards", f"{config.API_PREFIX}/health", "/"):
        assert client.post(path).status_code == 405, path


def test_a_proxied_write_leaves_a_line_in_the_write_log(client):
    client.post(_url("/api/build/request/spine/security"), headers={
        "Tailscale-User-Login": "tester@tailnet.invalid", "X-RC-Panel": "v2"})
    row, = _lines(client.log_file)
    assert row["outcome"] == "allowed" and row["klass"] == "write"
    assert row["path"] == "/api/build/request/spine/security"


def test_a_refused_write_leaves_a_line_too(client):
    client.post(_url("/api/build/timer"), headers={
        "Tailscale-User-Login": "tester@tailnet.invalid", "X-RC-Panel": "v2"})
    row, = _lines(client.log_file)
    assert row["outcome"] == "refused" and row["klass"] == "guarded" and row["status"] == 403


def test_a_proxied_read_leaves_no_line(client):
    client.get(_url("/api/settings/status"))
    assert not client.log_file.exists() or not _lines(client.log_file)


def test_the_proxy_answers_carry_the_doors_own_headers(client):
    r = client.get(_url("/api/settings/status"))
    assert "Content-Security-Policy" in r.headers
    assert r.headers["X-Content-Type-Options"] == "nosniff"


# ── the rules that are about the file rather than a call ─────────────────────────────────────────────────────────

_DOOR = __import__("pathlib").Path(proxy.__file__).parent
_DOC = (_DOOR.parents[1] / "docs" / "v2" / "door.md").read_text(encoding="utf-8")


def test_the_proxy_and_the_write_log_add_no_third_party_package_to_the_image():
    """The image installs ``v2/door/requirements.txt`` alone, and a loopback proxy needs nothing beyond stdlib.

    ``httpx`` would be the obvious reach and is deliberately not taken: it would be a fourth pinned dependency,
    a line in ``THIRD-PARTY-NOTICES.md`` and a megabyte in a door whose whole job is a handful of small presses.
    """
    import ast
    import sys
    allowed = {"revenuechaser", "__future__"}
    for name in ("proxy.py", "writelog.py"):
        tree = ast.parse((_DOOR / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                modules = [node.module or ""]
            else:
                continue
            for module in modules:
                root = module.split(".")[0]
                assert root in sys.stdlib_module_names or root in allowed, f"{name} imports {module}"


def test_the_doc_names_every_route_in_the_table_with_its_class():
    """A route table in code and a different one in the doc is how a Guarded route quietly becomes a Write."""
    for route in proxy.ROUTES:
        assert f"`{route.pattern}`" in _DOC, f"{route.pattern} is not in docs/v2/door.md"
    for klass in proxy.RouteClass:
        assert f"**{klass.value.capitalize()}**" in _DOC, klass


def test_the_doc_states_the_prefix_and_the_timeout_the_code_owns():
    from revenuechaser.v2.door import app as door_app
    assert f"`{door_app.PROXY_PREFIX}`" in _DOC
    assert f"{config.UPSTREAM_TIMEOUT_S:g} s" in _DOC.replace("**", "")
    for variable in ("RC_DOOR_UPSTREAM", "RC_DOOR_WRITE_LOG"):
        assert variable in _DOC, variable


def test_the_fundamentals_refresh_press_is_a_write_that_needs_a_login():
    """avo D7 (10 Dec 2026): v2's REFRESH on Fundamentals presses v1's own job route, as a Write."""
    route = proxy.classify("/run/module_fundamentals")
    assert route is not None and route.klass is proxy.RouteClass.WRITE
    assert not proxy.decide("POST", "/run/module_fundamentals", {}).allowed, "no login, no press"
    assert not proxy.decide("GET", "/run/module_fundamentals", {}).allowed
    d = proxy.decide("POST", "/run/module_fundamentals", LOGIN)
    assert d.allowed and d.upstream_path == "/run/module_fundamentals"


def test_the_watch_list_tick_is_a_write_that_needs_a_login():
    """avo (10 Dec 2026): v2's watch-list sheet ticks a name on or off a list through the door, as a Write."""
    path = "/api/watchlists/core/tick/BRK.B"
    route = proxy.classify(path)
    assert route is not None and route.klass is proxy.RouteClass.WRITE
    assert not proxy.decide("POST", path, {}).allowed, "no login, no press"
    d = proxy.decide("POST", path, LOGIN)
    assert d.allowed and d.upstream_path == path
    # The old job-list remove route stays avo's own press.
    assert proxy.classify("/api/watchlist/stock/remove/NVDA").klass is proxy.RouteClass.GUARDED


def test_the_watch_list_board_and_its_tabs_are_reads():
    """avo (12 Dec 2026): the v2 Watch lists screen reads a list's board, a tab's numbers and its export, nothing else."""
    for path in ("/api/watchlists/jobs.option-earnings/board", "/api/watchlists/core/columns/performance",
                 "/api/watchlists/core/export.txt", "/api/watchlists/search"):
        route = proxy.classify(path)
        assert route is not None and route.klass is proxy.RouteClass.READ, path
        d = proxy.decide("GET", path, {})
        assert d.allowed and d.upstream_path == path
        assert not proxy.decide("POST", path, LOGIN).allowed, "a read is never pressed"


def test_the_watch_list_edits_and_removals_are_writes_that_need_a_login():
    """avo (12 Dec 2026 19:53; 13 Dec 00:24 "V2 de herseyi yap, v1 i dondur"): v2 edits and removes as v1 did."""
    for path in ("/api/watchlists/new", "/api/watchlists/core", "/api/watchlists/core/symbol/add",
                 "/api/watchlists/core/symbol/note", "/api/watchlists/core/symbol/move",
                 "/api/watchlists/core/section/add", "/api/watchlists/core/section/rename",
                 "/api/watchlists/core/sections/order", "/api/watchlists/core/delete",
                 "/api/watchlists/core/symbol/remove", "/api/watchlists/core/section/delete"):
        assert proxy.classify(path).klass is proxy.RouteClass.WRITE, path
        assert not proxy.decide("POST", path, {}).allowed, "no login, no press"
        assert proxy.decide("POST", path, LOGIN).allowed, path
    assert proxy.classify("/api/watchlists/jobs/seed") is None, "seeding the job lists is not v2's"
