"""#1818: the screen's answer says what IBKR's report says, and only its owner gets it."""
from __future__ import annotations

import gzip
import json
import logging
from datetime import date, datetime

import pytest

from revenuechaser.app import dashboard
from revenuechaser.core import credentials, earnings_dates, rawstore, v2_envelope
from revenuechaser.core.providers import ibkr_flex
from revenuechaser.module_portfolio import job, store, v2
from revenuechaser.module_portfolio.tests import flex_xml as xml
from revenuechaser.rcdata import read

pytestmark = pytest.mark.usefixtures("rawstore_tmp_db")

THURSDAY = datetime(2026, 12, 24, 8, 20, tzinfo=job.LOCAL)
OWNER = "owner@tailnet.invalid"
URL = "/api/portfolio/v2"


@pytest.fixture(autouse=True)
def known(monkeypatch):
    """What our own store knows of the invented holdings."""
    monkeypatch.setattr(read, "identity", lambda tickers: [
        {"ticker": "AAAA", "name": "Aaaa Invented", "sector": "Technology"}])
    monkeypatch.setattr(read, "etf_names", lambda tickers: [{"ticker": "EEEE"}])
    monkeypatch.setattr(earnings_dates, "stored_next_dates", lambda: {"AAAA": date(2027, 1, 20)})
    monkeypatch.setattr(earnings_dates, "calendar_next_dates", lambda: {"AAAA": date(2027, 1, 28)})


def _answer(files=None, **kw) -> dict:
    return v2.answer(files or {}, **{"key_set": True, "key_ends": "2027-12-20", "now": THURSDAY, **kw})


def _by_id(answer: dict) -> dict:
    return {p["id"]: p for p in answer["positions"]}


def test_every_figure_is_the_reports_own_or_a_share_of_it():
    job.run(xml.report, now=THURSDAY)
    got = _answer()
    # Shares 4500 + 3600 + 2000 - 540, the option -270, the bond 4410, cash 1000: the report's own total.
    assert got["state"] == "ok" and got["day"] == "2026-12-23" and got["base"] == "EUR" and got["warnings"] == []
    assert got["value"] == pytest.approx(14700) and got["cash"] == 1000 and got["cash_share"] == pytest.approx(1000 / 14700)
    assert got["change"] == pytest.approx(100) and got["change_since"] == "2026-12-22"
    assert [p["id"] for p in got["positions"]] == ["101", "105", "102", "103", "106", "104"], "the largest first, a short too"
    one = _by_id(got)["101"]
    assert (one["name"], one["sector"], one["next_report"]) == ("Aaaa Invented", "Technology", "2027-01-28")
    assert one["share"] == pytest.approx(4500 / 14700) and one["pnl_share"] == pytest.approx(0.25)
    assert sum(p["pnl_base"] for p in got["positions"]) == pytest.approx(got["pnl"])
    assert sum(s["value"] for s in got["sectors"]) == pytest.approx(got["value"])
    assert got["values"] == [{"d": "2026-12-22", "v": pytest.approx(14600)}, {"d": "2026-12-23", "v": pytest.approx(14700)}]


def test_an_option_stands_with_its_share_and_a_foreign_listing_has_no_ticker_of_ours():
    job.run(xml.report, now=THURSDAY)
    held = _by_id(_answer())
    option = held["104"]
    assert option["group"] == held["101"]["group"] == "101" and option["sector"] == "Technology"
    assert (option["put_call"], option["strike"], option["expiry"]) == ("C", 60.0, "2027-01-15")
    assert held["103"]["ticker"] is None and held["103"]["sector"] == "Other" and held["103"]["name"] == "CCCC INVENTED CO"
    assert held["105"]["sector"] == "Bonds" and held["106"]["sector"] == "Funds" and held["106"]["etf"] is True


def test_an_option_stands_with_its_share_also_when_the_query_has_no_underlying_conid():
    rows = [{k: v for k, v in p.items() if k != "underlyingConid"} for p in xml.POSITIONS]
    job.run(lambda: xml.report(xml.statement(rows)), now=THURSDAY)
    assert _by_id(_answer())["104"]["group"] == "101"


def test_a_future_has_no_share_of_the_account():
    """Its value in the report is the whole contract, many times the money in it."""
    rows = (*xml.POSITIONS, xml.position("ZZH7", "107", 1, 5000.0, 4990.0, assetCategory="FUT", multiplier="50"))
    job.run(lambda: xml.report(xml.statement(rows)), now=THURSDAY)
    got = _answer()
    assert _by_id(got)["107"]["share"] is None and _by_id(got)["107"]["pnl"] == pytest.approx(500)
    assert sum(s["share"] for s in got["sectors"]) == pytest.approx(1)
    assert got["pnl_share"] == pytest.approx(got["pnl"] / sum(abs(p["cost_base"]) for p in got["positions"] if p["id"] != "107"))


def test_what_was_bought_since_the_report_before_it():
    earlier = [{**p, "reportDate": "20261222"} for p in xml.POSITIONS[:2]]
    earlier[0].update(position="80", positionValue="4000")
    values = [xml.value_day("20261222", earlier)]
    job.run(lambda: xml.report(xml.statement(earlier, values=values, to="20261222")), now=THURSDAY)
    assert all(p["moved"] is None for p in _answer()["positions"]), "nothing to compare the first report with"
    job.run(xml.report, now=THURSDAY)
    got = _answer()
    moved = {i: p["moved"] for i, p in _by_id(got).items()}
    assert got["moved_since"] == "2026-12-22" and moved["101"] == 20 and moved["102"] == 0
    assert moved["106"] == -30, "a position the earlier report did not have is all new"


def test_two_accounts_are_shown_one_at_a_time_and_never_summed():
    other = "DEMO-ACCOUNT-456"
    rows = tuple({**p, "accountId": other} for p in xml.POSITIONS[:1])
    second = xml.statement(rows, values=[xml.value_day("20261223", rows, 0.0, accountId=other, currency="USD")],
                           cash=(("USD", 0.0),), account=other)
    job.run(lambda: xml.report(xml.statement(), second), now=THURSDAY)
    first, last = _answer(account=0), _answer(account=1)
    assert first["accounts"] == [{"name": "…456", "base": "USD"}, {"name": "…789", "base": "EUR"}]
    assert (len(first["positions"]), len(last["positions"])) == (1, 6)
    assert _answer(account=7)["account"] == 0


def _write(path, data):
    path = v2_envelope.envelope_path(path)
    path.write_bytes(gzip.compress(json.dumps({"data": data}).encode()))


def test_the_boards_that_list_a_holding_come_from_their_own_files(tmp_path):
    job.run(xml.report, now=THURSDAY)
    files = {name: tmp_path / f"{name}_latest.html" for name in ("Fundamentals", "Swing Potential", "Asymmetric Growth")}
    before = v2.stamps(files)
    _write(files["Fundamentals"], {"rows": [{"ticker": "AAAA"}, {"ticker": "ZZZZ"}]})
    # Asymmetric Growth scores every company: only its tiers 2 and 3 count, also for a card kept whole.
    _write(files["Asymmetric Growth"], {"keys": ["ticker", "tier"], "columns": [["AAAA", "BB-B", None], [2, None, None]],
                                        "odd": {"2": {"ticker": "EEEE", "tier": 3}}})
    held = _by_id(_answer(files))
    assert held["101"]["boards"] == ["Fundamentals", "Asymmetric Growth"] and held["102"]["boards"] == []
    assert held["106"]["boards"] == ["Asymmetric Growth"] and v2.stamps(files) != before
    v2_envelope.envelope_path(files["Fundamentals"]).write_bytes(b"half a file")
    assert _by_id(_answer(files))["101"]["boards"] == ["Asymmetric Growth"]


def test_the_real_writers_file_is_what_the_board_marks_read():
    """The packed form is Asymmetric Growth's own (``v2_split.split``), so a change of it is seen here."""
    from revenuechaser.module_asymmetric_growth import v2_split
    cards = [{"ticker": "AAAA", "tier": 3}, {"ticker": "BB-B", "tier": None}, {"tier": 2, "ticker": "EEEE"}]
    view, _parts = v2_split.split({"schema": 1, "cards": cards})
    assert sorted(v2._tickers(json.loads(json.dumps(view)))) == ["AAAA", "EEEE"]


def test_the_warnings_say_only_what_is_wrong():
    assert _answer()["state"] == "empty" and _answer()["message"] == "Waiting for the first report."
    waiting = _answer(key_set=False, key_ends=None)
    assert waiting["state"] == "no_key" and waiting["message"] == "Waiting for the IBKR key." and "value" not in waiting
    assert waiting["warnings"] == [], "the message says it already"
    assert _answer(key_ends="2026-12-24")["warnings"] == ["The IBKR key ends today. Make a new one."]
    job.run(xml.report, now=THURSDAY)
    assert _answer(key_ends=None)["warnings"] == []
    assert _answer(key_ends="2027-01-23")["warnings"] == ["The IBKR key ends in 30 days. Make a new one."]
    assert _answer(key_ends="2026-12-24")["warnings"] == ["The IBKR key ends today. Make a new one."]
    assert _answer(key_ends="2026-12-23")["warnings"] == ["The IBKR key has ended. Make a new one."]
    assert "not set" in _answer(key_set=False)["warnings"][0]


def test_a_report_is_late_only_after_the_last_hour_it_is_asked_in():
    job.run(xml.report, now=THURSDAY)
    late = "A newer report should be here by now."
    friday = datetime(2026, 12, 25, 14, 59, tzinfo=job.LOCAL)            # Thursday's report is still being asked for
    assert _answer(now=friday)["warnings"] == []
    assert _answer(now=friday.replace(hour=15, minute=0))["warnings"] == [late]


def test_a_refused_key_and_sums_that_do_not_agree_are_said():
    def expired():
        raise ibkr_flex.FlexError(*ibkr_flex.ERRORS["1012"])

    body = xml.report(xml.statement(values=[xml.value_day("20261223", bonds="9000")]))
    job.run(lambda: body, now=THURSDAY)
    assert _answer()["warnings"] == ["The positions do not add up to the account value (bonds)."]
    with pytest.raises(job.PortfolioError):
        job.run(expired, now=THURSDAY)
    assert _answer()["warnings"][0] == "The IBKR key has expired. Make a new one."


# ── who gets it ───────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def ask(monkeypatch):
    monkeypatch.setenv("RC_OWNER_LOGIN", OWNER)
    monkeypatch.setenv(credentials.PROVIDERS["ibkr_flex"].env_var, "plantedkey000")
    monkeypatch.setenv(ibkr_flex.QUERY_ENV, "9988776655")
    dashboard._RENDER_MEMO.pop("module_portfolio_v2", None)
    job.run(xml.report, now=THURSDAY)
    client = dashboard.app.test_client()
    return lambda login=OWNER, url=URL, **headers: client.get(
        url, headers={**({"Tailscale-User-Login": login} if login is not None else {}), **headers})


def test_the_owner_gets_it_and_no_browser_keeps_it(ask):
    answer = ask()
    assert answer.status_code == 200 and answer.get_json()["positions"]
    assert answer.headers["Cache-Control"] == "no-store" and "ETag" not in answer.headers
    assert ask(login=OWNER.upper()).status_code == 200
    assert "plantedkey000" not in answer.text and "9988776655" not in answer.text and xml.ACCOUNT not in answer.text


@pytest.mark.parametrize("login", [None, "", "  ", "other@tailnet.invalid", f"x{OWNER}", f"{OWNER}.x"])
def test_nobody_else_gets_it(ask, login):
    answer = ask(login=login)
    assert answer.status_code == 403 and set(answer.get_json()) == {"ok", "error"}


@pytest.mark.parametrize("owner", [None, "", " "])
def test_without_an_owner_named_it_is_closed_to_all(ask, monkeypatch, owner):
    monkeypatch.delenv("RC_OWNER_LOGIN") if owner is None else monkeypatch.setenv("RC_OWNER_LOGIN", owner)
    for login in (None, "", " ", OWNER):
        assert ask(login=login).status_code == 403


def test_another_page_cannot_read_it_with_the_owners_login(ask):
    for site in ("cross-site", "same-site"):
        assert ask(**{"Sec-Fetch-Site": site}).status_code == 403


def test_a_failure_says_a_fixed_sentence_and_logs_only_its_kind(ask, monkeypatch, caplog):
    def broken(*_a, **_kw):
        raise rawstore.RawStoreError("Conversion Error: AAAA 4500.0")

    monkeypatch.setattr(store, "held", broken)
    with caplog.at_level(logging.DEBUG):
        answer = ask()
    assert answer.status_code == 500 and answer.get_json()["error"].startswith("The stored report could not be read.")
    assert "RawStoreError" in caplog.text
    assert not [v for v in ("AAAA", "4500") if v in caplog.text + answer.text]


def test_the_other_answers_hold_nothing_of_it(ask):
    """The pages and answers that list jobs, runs, files and tables: the day may stand there, no holding and no amount."""
    paths = ("/api/jobs", "/api/runs", "/api/logs", "/api/automations", "/api/settings/status", "/api/data_asof/module_portfolio")
    for path in paths:
        text = ask(url=path).text
        assert not [v for v in ("AAAA", "BB-B", "INVENTED CO", "14700.0", "4500.0", "…789") if v in text], path
    # Settings shows five rows of a table it samples; of these it has no sample.
    for table in ("portfolio_reports", "portfolio_positions", "portfolio_cash", "portfolio_values", "portfolio_status"):
        assert ask(url=f"/api/settings/sample/{table}").status_code == 404, table


def test_the_job_line_is_hourly_and_only_queues_the_scheduled_run():
    from revenuechaser.core import automations
    from revenuechaser.scripts import board_fetch
    e = automations.entry("RC-Fetch-Portfolio")
    assert e.hourly and e.time == "00:55" and e.unit == "life-rc-fetch-portfolio" and e.after is None
    assert board_fetch.ROUTES["portfolio"] == "portfolio" and board_fetch.FORM["portfolio"] == {"scheduled": "1"}
    assert "portfolio" not in board_fetch.NEEDS_SESSION
    assert board_fetch._BOARD_WAIT_S["portfolio"] + ibkr_flex.WAIT_S < e.settings.limit_minutes * 60
    assert 55 not in [int(x.time[-2:]) for x in automations.REGISTRY if x.hourly and x.name != e.name]
