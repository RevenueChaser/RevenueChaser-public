"""RC-public #1238 step 17: a message when a name newly meets a condition on a board's own result."""
from __future__ import annotations

import gzip
import json
from datetime import date, datetime, timedelta

import pytest

from revenuechaser.app import board_alerts, runners
from revenuechaser.core import alert_store
from revenuechaser.core.reporting_common import payload_path
from revenuechaser.core.tests.panel_client import panel_test_client

FUND, SWING, AG = "module_fundamentals", "module_swing_potential", "module_asymmetric_growth"
LOGIN = {"Tailscale-User-Login": "avo@tailnet.invalid"}


def fund(ticker, ro40=True, quality=True, momentum=True):
    return {"ticker": ticker, "gates": {"rule_of_40": {"passed": ro40}, "quality": {"passed": quality}, "momentum": {"passed": momentum}}}


def write(page, payload):
    path = payload_path(page)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(json.dumps(payload).encode()))


@pytest.fixture(autouse=True)
def boards(monkeypatch, tmp_path):
    for name in ("FUNDAMENTALS_LATEST", "SWING_LATEST", "ASYMMETRIC_GROWTH_LATEST"):
        monkeypatch.setattr(runners, name, tmp_path / f"{name.lower()}.html")
    write(runners.FUNDAMENTALS_LATEST, {"rows": [fund("OLD"), fund("AAA", momentum=False), fund("BBB", quality=None)]})
    monkeypatch.setattr(alert_store, "_close", lambda t: (t != "NOPE", None, ""))


def scan(judged=1000, **more):
    """A scan's result: 3,000 stored names, of which ``judged`` had their figures."""
    return {"funnel_steps": [{"kind": "start", "count": 3000}, {"kind": "drop", "by_design": False, "count": 3000 - judged},
                             {"kind": "drop", "by_design": True, "count": judged - 5}], **more}


def run(*rows, day="2026-12-28", **more):
    board_alerts.after_run(FUND, scan(**more), list(rows), day)


def said():
    return [(m["title"], m["text"]) for m in alert_store.fired()]


def test_only_a_name_that_newly_meets_the_condition_is_said_and_once():
    alert = board_alerts.save(FUND, "all", note="look at it", by="avo")
    run(fund("OLD"), fund("AAA"), fund("BBB", quality=None))
    assert said() == [("AAA passes all three rules", "Fundamentals. Data of 2026-12-28")]
    [m] = alert_store.fired()
    assert (m["alert"], m["ticker"], m["tickers"], m["note"]) == (alert["id"], "AAA", ["AAA"], "look at it")
    run(fund("OLD"), fund("AAA"), fund("BBB", quality=None), day="2026-12-29")
    assert len(said()) == 1


def test_many_names_make_one_message():
    board_alerts.save(FUND, "all", by="avo")
    run(fund("OLD"), *(fund(f"N{i:02d}") for i in range(14)))
    [(title, text)] = said()
    assert title == "14 new tickers in Fundamentals"
    assert text.startswith("Each passes all three rules: N00, N01") and text.endswith("N11 and 2 more. Data of 2026-12-28")


def test_a_name_that_leaves_and_returns_within_a_week_is_not_said_again(monkeypatch):
    board_alerts.save(FUND, "all", by="avo")
    clock = [1_900_000_000.0]
    monkeypatch.setattr(board_alerts.time, "time", lambda: clock[0])
    on, off = [fund("OLD"), fund("AAA"), fund("BBB")], [fund("OLD"), fund("AAA", quality=False), fund("BBB")]
    run(*off)
    assert [t for t, _ in said()] == ["BBB passes all three rules"]
    for days, count in ((1, 2), (3, 2), (12, 3)):      # AAA comes, goes and comes again: said, silent, said
        clock[0] = 1_900_000_000.0 + days * 86400
        run(*on)
        assert len(said()) == count
        run(*off)


def test_an_alert_on_one_name_reads_only_that_name():
    write(runners.FUNDAMENTALS_LATEST, {"rows": [fund("AAA", quality=False), fund("CCC", quality=False)]})
    board_alerts.save(FUND, "quality", "aaa", by="avo")
    run(fund("AAA", quality=False), fund("CCC"))
    run(fund("AAA"), fund("CCC"), day="2026-12-29")
    assert [t for t, _ in said()] == ["AAA passes Quality"]


def test_a_thin_run_says_nothing_and_the_names_from_before_it_stand():
    board_alerts.save(FUND, "all", by="avo")
    run(fund("OLD"))
    run(fund("AAA"), judged=400, day="2026-12-29")
    assert said() == []
    run(fund("OLD"), fund("BBB"), day="2026-12-30")
    assert [t for t, _ in said()] == ["BBB passes all three rules"]


def test_a_fetch_without_spy_is_passed_over():
    board_alerts.save(FUND, "all", by="avo")
    run(fund("OLD", momentum=False), summary={"spy_missing": True})
    run(fund("OLD"), day="2026-12-29")
    assert said() == []


def test_a_board_that_stays_thin_becomes_the_measure_and_its_recovery_says_nothing():
    board_alerts.save(FUND, "all", by="avo")
    run(fund("OLD"), fund("AAA", quality=False))
    run(fund("OLD"), judged=400, day="2026-12-29")
    run(fund("OLD"), judged=400, day="2026-12-30")
    run(fund("OLD"), fund("BBB"), judged=400, day="2026-12-31")
    assert [t for t, _ in said()] == ["BBB passes all three rules"]
    run(*(fund(f"N{i}") for i in range(9)), day="2027-01-04")
    assert len(said()) == 1


def test_names_that_come_with_other_rules_are_not_news(monkeypatch):
    """A saved threshold is another rule: the scan's own, so a Save after the scan does not count either."""
    board_alerts.save(FUND, "all", by="avo")
    run(fund("OLD"))
    run(fund("OLD"), fund("AAA"), day="2026-12-29", setting_overrides={"RO40_MIN": 0.3})
    assert said() == []
    run(fund("OLD"), fund("AAA"), fund("BBB"), day="2026-12-30", setting_overrides={"RO40_MIN": 0.3})
    assert [t for t, _ in said()] == ["BBB passes all three rules"]


def test_the_names_are_written_only_when_they_change():
    """The store keeps every row, and a board runs every day."""
    from revenuechaser.rcdata import ops
    alert = board_alerts.save(FUND, "all", by="avo")
    for day in ("2026-12-28", "2026-12-29"):
        run(fund("OLD"), day=day)
    assert [r["key"] for r in ops.setting_changes(board_alerts.TRUE)] == [alert["id"], f"run:{FUND}", f"run:{FUND}"]
    assert board_alerts.payload()["boards"][0]["day"] == "2026-12-29"


def test_a_deleted_alert_says_nothing_more():
    alert = board_alerts.save(FUND, "all", by="avo")
    assert board_alerts.delete(alert["id"], by="avo") and not board_alerts.delete(alert["id"], by="avo")
    run(fund("AAA"))
    assert said() == [] and board_alerts.payload()["boards"] == []


def test_the_real_boards_rows_are_read():
    from revenuechaser.module_fundamentals.pipeline import build_payload
    from revenuechaser.module_fundamentals.report import render_fundamental_board
    from revenuechaser.module_fundamentals.tests.test_fundamentals_w3_386 import _RO40, _T3, _m, _row
    rows = render_fundamental_board(build_payload([_row("T3", _m(**_T3)), _row("R1", _m(**_RO40))], top_n=10))[1]["rows"]
    asked = {"board": FUND, "ticker": "", "level": None}
    assert board_alerts._names({**asked, "cond": "all"}, rows) == ["T3"]
    assert board_alerts._names({**asked, "cond": "rule_of_40"}, rows) == ["R1", "T3"]


def test_swing_and_asymmetric_growth_conditions():
    write(runners.SWING_LATEST, {"rows": [{"ticker": "OLD", "gates": {"minervini": {"passed": True}}}]})
    write(runners.ASYMMETRIC_GROWTH_LATEST, {"cards": [{"ticker": "OLD", "tier": 2, "total_points": 6}, {"ticker": "AAA", "tier": None, "total_points": 6}]})
    board_alerts.save(SWING, "weinstein", by="avo")
    board_alerts.save(AG, "strong", by="avo")
    board_alerts.save(AG, "points", level=7, by="avo")
    board_alerts.after_run(SWING, scan(), [{"ticker": "OLD", "gates": {"minervini": {"passed": True}, "weinstein": {"passed": True}}}], "2026-12-28")
    board_alerts.after_run(AG, scan(), [{"ticker": "OLD", "tier": 3, "total_points": 6}, {"ticker": "AAA", "tier": 2, "total_points": 7}], "2026-12-28T21:00:00+00:00")
    assert sorted(t for t, _ in said()) == ["AAA has 7 points or more", "AAA is Strong or Balanced", "OLD passes Weinstein"]
    assert ("AAA is Strong or Balanced", "Asymmetric Growth. Data of 2026-12-28") in said()


def test_a_fault_never_reaches_the_job(monkeypatch):
    monkeypatch.setattr(board_alerts, "_check", lambda *a: 1 / 0)
    run(fund("AAA"))
    board_alerts.after_run(FUND, {}, None, None)       # a scan without rows


@pytest.mark.parametrize("ask, word", [
    ({"board": "module_vix", "cond": "all"}, "board must be"), ({"board": FUND, "cond": "momentum"}, "condition must be"),
    ({"board": AG, "cond": "points", "level": 9}, "points must be"), ({"board": AG, "cond": "points", "level": True}, "points must be"),
    ({"board": FUND, "cond": "all", "ticker": "a b"}, "ticker must be"), ({"board": FUND, "cond": "all", "ticker": "NOPE"}, "NOPE is not"),
    ({"board": SWING, "cond": "minervini"}, "no result yet"), ({"board": FUND, "cond": "all", "note": "a\nb"}, "note must be"),
])
def test_a_bad_board_alert_is_refused_by_name(ask, word):
    with pytest.raises(alert_store.AlertError, match=word):
        board_alerts.save(**ask, by="avo")
    assert board_alerts.alerts() == []


@pytest.fixture
def client(rawstore_tmp_db):
    from revenuechaser.app.dashboard import app
    return panel_test_client(app)


def test_the_routes_save_list_ask_and_delete_a_board_alert(client):
    base = "/api/settings/alerts"
    body = client.post(f"{base}/save", json={"board": FUND, "cond": "all"}, headers=LOGIN).get_json()
    [row] = body["boards"]
    assert (row["name"], row["words"], row["true_now"], row["ticker"]) == ("Fundamentals", "passes all three rules", 1, "")
    assert body["alerts"] == [] and body["armed"] == 0
    assert {o["name"] for o in body["board_options"]} == {"Fundamentals", "Swing Potential", "Asymmetric Growth", "Insiders and Congress"}
    assert client.post(f"{base}/save", json={"board": FUND, "cond": "all"}).status_code == 400
    asked = client.post(f"{base}/save", json={"board": FUND, "cond": "all", "ticker": "OLD"})
    assert asked.status_code == 409 and asked.get_json()["ask"].startswith("OLD passes all three rules already")
    assert client.post(f"{base}/save", json={"board": FUND, "cond": "all", "ticker": "OLD", "sure": True}).status_code == 200
    assert client.post(f"{base}/delete", json={"id": row["id"]}).status_code == 200
    assert [b["ticker"] for b in client.get(base).get_json()["boards"]] == ["OLD"]


# ── insiders and Congress (#3256) ──
FILINGS = board_alerts.FILINGS
SET = date(2026, 12, 28)         # the day the alerts below are set, a Monday in New York


@pytest.fixture
def filings(monkeypatch):
    """The ownership build on a day: ``build(day)`` reads what ``store`` holds, which starts with a trade filed before the alert."""
    from revenuechaser.core import calendar, ownership
    from revenuechaser.rcdata import read
    store = {"insiders": [], "congress": []}
    monkeypatch.setattr(read, "my_universe", lambda: [{"ticker": "BBB"}])
    monkeypatch.setattr(read, "company_tickers", lambda t: ["BBA", "BBB"] if t in ("BBA", "BBB") else [t])
    clock = [datetime(2026, 12, 28, 12, tzinfo=calendar.NY).timestamp()]
    monkeypatch.setattr(board_alerts.time, "time", lambda: clock[0])
    monkeypatch.setattr(ownership, "insider_trades_filed",
                        lambda since, least, today: [t for t in store["insiders"] if t["filed"] >= since.isoformat()])
    monkeypatch.setattr(ownership, "congress_reports", lambda: store["congress"])

    def build(day):
        clock[0] = datetime(day.year, day.month, day.day, 8, tzinfo=calendar.NY).timestamp()
        monkeypatch.setattr(calendar, "today_ny", lambda: day)
        board_alerts.after_ownership_build()
    return store, build


def insider(ticker, value=600_000.0, side="buy", filed=SET, name="Jane Doe", day=date(2026, 12, 24), notes=(), others=(), cik=None):
    return {"cik": cik or ticker, "ticker": ticker, "tickers": sorted([ticker, *others]), "day": day.isoformat(), "name": name, "side": side, "value": value, "filed": filed.isoformat(), "notes": list(notes)}


def congress(ticker, filed=SET, report="r1", member="Jane Roe", traded=date(2026, 12, 1), txn="purchase"):
    return {"chamber": "House", "report_id": report, "office": "XX01", "filer_name": member, "filing_date": filed.isoformat(),
            "report_status": "ok", "line": 1, "owner": "self", "account": None, "asset_name": f"{ticker} Inc", "asset_type": "ST",
            "ticker": ticker, "txn_type": txn, "txn_type_raw": txn, "transaction_date": traded.isoformat(), "amount_range": "$15,001 - $50,000",
            "amount_min": 15_001.0, "amount_max": 50_000.0, "url": None}


def test_a_large_insider_buy_is_said_once_and_one_filed_before_the_alert_never(filings):
    store, build = filings
    board_alerts.save(FILINGS, "insider_buy", by="avo")
    store["insiders"] = [insider("OLD", filed=SET - timedelta(days=1)), insider("AAA"), insider("SSS", side="sale")]
    build(SET)
    assert said() == [("AAA has a new insider buy of $500K or more", "Insiders and Congress. Jane Doe, buy $600,000. Data of 2026-12-28")]
    build(SET)
    held, store["insiders"] = store["insiders"], []                    # one build without it, then it is back
    build(SET + timedelta(days=1))
    store["insiders"] = held
    build(SET + timedelta(days=1))
    assert len(said()) == 1
    [row] = board_alerts.payload()["boards"]
    assert (row["true_now"], row["day"]) == (2, "2026-12-29")          # both buys of the last two weeks


def test_the_same_ticker_is_said_again_for_another_trade(filings):
    store, build = filings
    board_alerts.save(FILINGS, "insider_buy", by="avo")
    store["insiders"] = [insider("AAA")]
    build(SET)
    store["insiders"] += [insider("AAA", 900_000.0, name="John Doe", filed=SET + timedelta(days=1)),
                          insider("AAA", 700_000.0, day=date(2026, 12, 28), filed=SET + timedelta(days=1))]
    build(SET + timedelta(days=1))
    assert said()[-1][1] == "Insiders and Congress. John Doe, buy $900,000 and 1 more. Data of 2026-12-29" and len(said()) == 2


def test_a_trade_is_not_said_again_under_the_companys_other_share_class(filings):
    store, build = filings
    board_alerts.save(FILINGS, "insider_buy", by="avo")
    for ticker, notes in (("GOOG", ()), ("GOOGL", ()), ("GOOGL", ["Class A", "10b5-1 plan"])):          # the last: a correction names the class and ticks the plan box
        store["insiders"] = [insider(ticker, notes=notes, cik="1652044")]
        build(SET)
    assert len(said()) == 1


def test_an_insider_alert_on_a_company_that_is_not_checked_is_refused(filings):
    with pytest.raises(alert_store.AlertError, match="BDC is not a company whose insider trades are checked"):
        board_alerts.save(FILINGS, "insider_sale", "BDC", by="avo")
    assert board_alerts.save(FILINGS, "congress", "BDC", by="avo")["ticker"] == "BDC"


def test_a_plan_sale_is_not_said_and_a_sale_has_its_own_alert(filings):
    store, build = filings
    board_alerts.save(FILINGS, "insider_sale", by="avo")
    store["insiders"] = [insider("AAA"), insider("PLN", side="sale", notes=["10b5-1 plan"]), insider("SSS", side="sale")]
    build(SET)
    assert [t for t, _ in said()] == ["SSS has a new insider sale of $500K or more, no 10b5-1 plan"]


def test_congress_trades_make_one_message_and_a_repeated_report_none(filings):
    store, build = filings
    board_alerts.save(FILINGS, "congress", by="avo")
    old = congress("OLD", filed=SET - timedelta(days=90), report="r0")
    store["congress"] = [old, congress("BBB"), congress("AAA", txn="sale")]
    build(SET)
    assert said() == [("2 tickers in Insiders and Congress",
                       "Each has a new Congress trade: AAA (Jane Roe, sale $15K–50K), BBB (Jane Roe, purchase $15K–50K). Data of 2026-12-28")]
    store["congress"] += [{**old, "report_id": "r2", "filing_date": "2026-12-29"}, {**congress("BBB"), "report_id": "r3", "filing_date": "2026-12-29"}]
    build(SET + timedelta(days=1))
    assert len(said()) == 1


def test_an_alert_on_one_ticker_is_set_without_asking_and_reads_only_that_company(filings):
    store, build = filings
    store["insiders"] = [insider("AAA"), insider("BBB", others=["BBA"])]
    board_alerts.save(FILINGS, "insider_buy", "bba", by="avo")
    build(SET)
    assert [t for t, _ in said()] == ["BBB has a new insider buy of $500K or more"]
    assert board_alerts.payload()["boards"][0]["true_now"] == 1


def test_without_an_alert_nothing_is_read_and_a_fault_in_one_leaves_the_others(filings, monkeypatch):
    from revenuechaser.core import ownership
    store, build = filings
    monkeypatch.setattr(ownership, "congress_reports", lambda: 1 / 0)
    build(SET)
    assert board_alerts._states() == {}
    board_alerts.save(FILINGS, "congress", by="avo")
    board_alerts.save(FILINGS, "insider_buy", by="avo")
    store["insiders"], store["congress"] = [insider("AAA")], [congress("BBB")]
    build(SET)
    assert [t for t, _ in said()] == ["AAA has a new insider buy of $500K or more"]
    monkeypatch.setattr(ownership, "congress_reports", lambda: None)              # an unreadable store is no empty list
    build(SET)
    monkeypatch.setattr(ownership, "congress_reports", lambda: store["congress"])
    build(SET + timedelta(days=1))
    assert said()[-1][0] == "BBB has a new Congress trade"


def test_a_deleted_filing_alert_says_nothing_more(filings):
    store, build = filings
    alert = board_alerts.save(FILINGS, "insider_buy", by="avo")
    assert board_alerts.delete(alert["id"], by="avo")
    store["insiders"] = [insider("AAA")]
    build(SET)
    assert said() == []


def test_a_day_of_hundreds_of_congress_trades_names_the_largest_and_says_where_the_rest_are(filings):
    """22 Dec 2026: 521 tickers in the reports of one day."""
    store, build = filings
    alert = board_alerts.save(FILINGS, "congress", by="avo")
    store["congress"] = [congress(f"N{i:03d}") for i in range(520)] + [
        {**congress("ZZZ", report="r2", member="John Roe"), "amount_range": "$250,001 - $500,000", "amount_min": 250_001.0, "amount_max": 500_000.0}]
    build(SET)
    [message] = alert_store.fired()
    assert message["title"] == "521 tickers in Insiders and Congress"
    assert message["text"].startswith("Each has a new Congress trade: ZZZ (John Roe, purchase $250K–500K), N000 (")
    assert message["text"].endswith(" and 509 more, all on SEC 13F's Congress tab. Data of 2026-12-28")
    assert message["alert"] == alert["id"] and len(message["tickers"]) == 12 and len(message["filed"]) == 2      # two reports
    assert board_alerts.payload()["boards"][0]["true_now"] == 521


def test_buys_and_sales_are_one_read(filings, monkeypatch):
    from revenuechaser.core import ownership
    store, build = filings
    asked = []
    monkeypatch.setattr(ownership, "insider_trades_filed", lambda *a: asked.append(a) or [insider("AAA"), insider("SSS", side="sale")])
    board_alerts.save(FILINGS, "insider_buy", by="avo")
    board_alerts.save(FILINGS, "insider_sale", by="avo")
    build(SET)
    assert len(said()) == 2 and asked == [(date(2026, 12, 14), 500_000, SET)]
