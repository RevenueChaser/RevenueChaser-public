"""The incremental calendar build (News board plan §5, DECISIONS S16): upsert by key, retire never delete."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from revenuechaser.core import rawstore
from revenuechaser.module_earnings_radar.tests.market_store_fixture import serve_economic
from revenuechaser.module_news import calendar as cal

T0 = datetime(2026, 11, 10, 14, 30, tzinfo=cal.AMS).timestamp()     # Tue 10 Nov 14:30 Amsterdam
HOUR = 3600.0


def _raw(rows, fetched_at, run_id="sweep"):
    """One builder fetch served in ``market.economic_event``: its own snapshot day, one per fetch here."""
    day = date(2026, 11, 1) + timedelta(days=int(fetched_at // 100))
    items = []
    for ts, event, kind, *rest in rows:
        items.append({"event_ts": ts, "event": event, "type": kind, "forecast": rest[0] if rest else None,
                      "prev": "0.3%", "reported_period": "October"})
    serve_economic({day: items}, fetched_at=fetched_at)


def _events():
    return {(r["event"]): r for r in rawstore.query("SELECT * FROM news_events ORDER BY event_ts", db="news")}


def test_first_build_upserts_every_event_into_the_board_file():
    _raw([(T0, "CPI, M/M%", "report", "0.2%"), (T0 + HOUR, "Wholesale inventories", "report")], fetched_at=100.0)
    out = cal.build(now=200.0)
    ev = _events()
    assert out["read"] == 2 and out["retired"] == 0
    assert ev["CPI, M/M%"]["importance"] == 3 and ev["CPI, M/M%"]["forecast"] == "0.2%"
    assert ev["CPI, M/M%"]["first_seen"] == 100.0 and ev["CPI, M/M%"]["retired_at"] is None


def test_a_second_build_reads_only_new_rows_and_keeps_first_seen():
    _raw([(T0, "CPI, M/M%", "report", "0.2%")], fetched_at=100.0)
    cal.build(now=200.0)
    assert cal.build(now=250.0)["read"] == 0
    _raw([(T0, "CPI, M/M%", "report", "0.3%")], fetched_at=300.0)
    out = cal.build(now=400.0)
    row = _events()["CPI, M/M%"]
    assert out["read"] == 1
    assert row["first_seen"] == 100.0 and row["last_seen"] == 300.0 and row["forecast"] == "0.3%"


def test_an_event_the_newest_fetch_drops_inside_its_span_is_retired_not_deleted():
    _raw([(T0, "CPI, M/M%", "report"), (T0 + HOUR, "Housing starts", "report"),
          (T0 + 2 * HOUR, "GDP", "report")], fetched_at=100.0)
    cal.build(now=200.0)
    _raw([(T0, "CPI, M/M%", "report"), (T0 + 2 * HOUR, "GDP", "report")], fetched_at=300.0)
    out = cal.build(now=400.0)
    ev = _events()
    assert out["retired"] == 1
    assert ev["Housing starts"]["retired_at"] == 400.0
    assert ev["CPI, M/M%"]["retired_at"] is None and len(ev) == 3


def test_an_event_outside_the_newest_fetch_span_stays_live():
    _raw([(T0 - 24 * HOUR, "Retail sales", "report"), (T0, "CPI, M/M%", "report")], fetched_at=100.0)
    cal.build(now=200.0)
    _raw([(T0, "CPI, M/M%", "report")], fetched_at=300.0)
    cal.build(now=400.0)
    assert _events()["Retail sales"]["retired_at"] is None


def test_a_key_seen_only_in_an_older_fetch_of_the_same_batch_is_retired_not_lost():
    """Two fetches land before one build: what the newer one dropped inside its span is retired, and still stored."""
    _raw([(T0, "CPI, M/M%", "report"), (T0 + HOUR, "Housing starts", "report"),
          (T0 + 2 * HOUR, "GDP", "report")], fetched_at=100.0)
    _raw([(T0, "CPI, M/M%", "report"), (T0 + 2 * HOUR, "GDP", "report")], fetched_at=300.0)
    out = cal.build(now=400.0)
    ev = _events()
    assert "Housing starts" in ev and ev["Housing starts"]["retired_at"] == 400.0
    assert out["retired"] == 1 and out["upserted"] == 2


def test_an_event_whose_type_changed_is_retired_by_the_later_fetch_that_covers_it():
    """#2155 (FOMC Minutes of 18 Nov stored as ``fomc`` and ``report``, both live): the old-type key is retired by a
    later fetch of the batch that covers its time, even when the newest fetch's span does not reach that day."""
    _raw([(T0, "FOMC Minutes", "fomc"), (T0 + HOUR, "GDP", "report")], fetched_at=100.0)
    _raw([(T0, "FOMC Minutes", "report"), (T0 + HOUR, "GDP", "report")], fetched_at=300.0)
    _raw([(T0 + 48 * HOUR, "CPI, M/M%", "report")], fetched_at=500.0)
    out = cal.build(now=600.0)
    rows = rawstore.query("SELECT type, retired_at FROM news_events WHERE event = 'FOMC Minutes' ORDER BY type",
                          db="news")
    assert [(r["type"], r["retired_at"]) for r in rows] == [("fomc", 600.0), ("report", None)]
    assert out["retired"] == 1


def test_a_stored_live_event_an_older_fetch_of_the_batch_dropped_is_retired():
    """#2155: the retire of a stored live key is fetch by fetch too, not only inside the newest fetch's span."""
    _raw([(T0, "CPI, M/M%", "report"), (T0 + HOUR, "Housing starts", "report")], fetched_at=100.0)
    cal.build(now=200.0)
    _raw([(T0, "CPI, M/M%", "report"), (T0 + 2 * HOUR, "GDP", "report")], fetched_at=300.0)
    _raw([(T0 + 48 * HOUR, "Retail sales", "report")], fetched_at=500.0)
    cal.build(now=600.0)
    ev = _events()
    assert ev["Housing starts"]["retired_at"] == 600.0
    assert ev["CPI, M/M%"]["retired_at"] is None and ev["Retail sales"]["retired_at"] is None


def test_a_retired_event_that_comes_back_is_live_again():
    _raw([(T0, "CPI, M/M%", "report"), (T0 + HOUR, "Housing starts", "report"),
          (T0 + 2 * HOUR, "GDP", "report")], fetched_at=100.0)
    _raw([(T0, "CPI, M/M%", "report"), (T0 + 2 * HOUR, "GDP", "report")], fetched_at=300.0)
    cal.build(now=400.0)
    _raw([(T0, "CPI, M/M%", "report"), (T0 + HOUR, "Housing starts", "report")], fetched_at=500.0)
    cal.build(now=600.0)
    row = _events()["Housing starts"]
    assert row["retired_at"] is None and row["first_seen"] == 100.0


def test_no_new_rows_retires_nothing():
    _raw([(T0, "CPI, M/M%", "report")], fetched_at=100.0)
    cal.build(now=200.0)
    out = cal.build(now=300.0)
    assert out["read"] == 0 and out["retired"] == 0
    assert _events()["CPI, M/M%"]["retired_at"] is None


def test_the_highlight_is_the_most_important_live_event_earliest_on_a_tie():
    _raw([(T0 - HOUR, "Wholesale inventories", "report"), (T0, "CPI, M/M%", "report", "0.2%"),
          (T0 + HOUR, "Retail sales", "report")], fetched_at=100.0)
    cal.build(now=T0 - 5 * HOUR)
    hl = rawstore.query("SELECT * FROM news_highlight", db="news")
    assert len(hl) == 1 and hl[0]["session_date"] == date(2026, 11, 10)
    assert hl[0]["event"] == "CPI, M/M%" and hl[0]["text_source"] == "template"
    assert "forecast 0.2%" in hl[0]["text"]


def test_a_retired_event_is_never_the_highlight():
    _raw([(T0, "CPI, M/M%", "report"), (T0 + HOUR, "Housing starts", "report")], fetched_at=100.0)
    cal.build(now=T0 - 5 * HOUR)
    _raw([(T0 + HOUR, "Housing starts", "report")], fetched_at=300.0)
    _raw([(T0 - HOUR, "Wholesale inventories", "report"), (T0 + HOUR, "Housing starts", "report")], fetched_at=400.0)
    cal.build(now=T0 - 4 * HOUR)
    hl = rawstore.query("SELECT event FROM news_highlight WHERE session_date = '2026-11-10'", db="news")
    assert hl == [{"event": "Housing starts"}]


def test_a_day_whose_every_event_was_retired_shows_no_highlight():
    """BC-NEWS-F2: a later fetch retires the day's only event; the stored highlight row stays, the page's read
    no longer answers with it."""
    from revenuechaser.module_news import store_reads
    _raw([(T0, "CPI, M/M%", "report"), (T0 + 48 * HOUR, "GDP", "report")], fetched_at=100.0)
    cal.build(now=T0 - 5 * HOUR)
    assert store_reads.highlight("2026-11-10")["event"] == "CPI, M/M%"
    _raw([(T0 - 24 * HOUR, "Retail sales", "report"), (T0 + 48 * HOUR, "GDP", "report")], fetched_at=300.0)
    cal.build(now=T0 - 4 * HOUR)
    assert _events()["CPI, M/M%"]["retired_at"] is not None
    assert store_reads.highlight("2026-11-10") is None


@pytest.mark.parametrize("event, kind, prev, fc, want", [
    ("Core CPI, M/M%", "report", "0.3%", "0.2%", "excluding food and energy"),
    ("Fed Governor Waller speaks", "fed-speaker", None, None, "A speech by a Fed official"),
    ("Baker Hughes rig count", "report", None, None, "highlight on the US economic calendar."),
    ("PPI, M/M%", "report", "0.1%", None, "no forecast published"),
    ("FOMC Minutes", "report", None, None, "No decision is made today."),
    ("FOMC Meeting", "fomc", None, None, "The Fed's rate decision"),
    ("Interest Rate", "report", None, None, "The Fed's rate decision"),
    ("Non Farm Payrolls", "report", None, None, "monthly change in non-farm payrolls"),
    ("Non Farm Payrolls Annual Revision", "report", None, None, "yearly correction"),
    ("Nonfarm Payrolls Private", "report", None, None, "private employers"),                # #3150: side series
    ("Nonfarm Productivity QoQ Revised", "report", None, None, "Today's highlight"),
    ("Interest Rate Projection - 1st Yr", "report", None, None, "a projection, not the decision"),
    ("Interest Rate on Reserve Balances", "report", None, None, "pays banks on their reserves"),
    ("Inflation Rate YoY", "report", None, None, "Measures the change in consumer prices;"),
    ("Core Inflation Rate YoY", "report", None, None, "excluding food and energy"),
])
def test_explain_template(event, kind, prev, fc, want):
    assert want in cal.explain({"event": event, "type": kind, "prev": prev, "forecast": fc})


def test_on_a_tie_a_release_beats_a_fed_speech():
    _raw([(T0 - HOUR, "Fed President Musalem speaks", "fed-speaker"),
          (T0, "NY Fed consumer inflation expectations", "report")], fetched_at=100.0)
    cal.build(now=T0 - 5 * HOUR)
    assert rawstore.query("SELECT event FROM news_highlight", db="news") == [
        {"event": "NY Fed consumer inflation expectations"}]


@pytest.mark.parametrize("names, shown", [
    (("CPI s.a", "Core Inflation Rate YoY", "Inflation Rate MoM", "Inflation Rate YoY"), "Inflation Rate YoY"),
    (("ISM Manufacturing Employment", "ISM Manufacturing New Orders", "ISM Manufacturing PMI"), "ISM Manufacturing PMI"),
    (("PPI Machinery Manufacturing", "Core PPI MoM", "PPI MoM"), "PPI MoM"),
    (("Retail Sales Ex Gas/Autos MoM", "Retail Sales MoM"), "Retail Sales MoM"),
    (("Unemployment Rate", "Non Farm Payrolls"), "Non Farm Payrolls"),          # avo, 27 Dec 2026
    (("FOMC Meeting", "Interest Rate"), "Interest Rate"),                       # the Fed's own row has no figures
    (("PPI Zinc", "PPI Copper"), "PPI Copper"),                                 # no headline figure: the name decides
    (("Nonfarm Payrolls Private", "Initial Jobless Claims"), "Initial Jobless Claims"),          # #3150: a side series
    (("Interest Rate Projection - 1st Yr", "FOMC Meeting"), "FOMC Meeting"),
    (("Interest Rate on Reserve Balances", "FOMC Meeting"), "FOMC Meeting"),
])
def test_the_headline_figure_wins_a_tie_in_one_minute_whatever_the_order_of_the_rows(monkeypatch, names, shown):
    """#3043. The query sorts by time only, so the rows of one minute come in any order."""
    kept = []
    monkeypatch.setattr(cal.rawstore, "write_rows", lambda table, rows, **k: kept.extend(rows))
    for order in (names, names[::-1]):
        events = [{"event_ts": T0, "event": n, "type": "report", "importance": 3} for n in order]
        monkeypatch.setattr(cal.store_reads, "live_economic_from", lambda start: events)
        cal._highlights({date(2026, 11, 10)}, T0, "t")
    assert [r["event"] for r in kept] == [shown, shown]
