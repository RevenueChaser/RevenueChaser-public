"""The card's price, quarter history, "Return since print", Edge and GEX without Unusual Whales (#2819): what the store holds
is shown, and no rule reads it. Offline; every name and figure is invented."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.module_earnings_radar import pipeline, shown, store_reads, stored_inputs
from revenuechaser.module_earnings_radar.models import TradeCard
from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline, nrc_from_card
from revenuechaser.module_earnings_radar.report import _edge_cell, _er_spark_cell, _gamma_regime_tip, _gex_profile_cell, _price_cell
from revenuechaser.core.tests.d01_seed import write_d01

LATEST = date(2026, 12, 23)                                        # Wednesday
NOW = datetime(2026, 12, 24, 11, 35, tzinfo=timezone.utc)          # 06:35 New York, before the open
REPORTS = {"2025-12-18": 8.0, "2026-03-19": -6.0, "2026-06-18": 4.0, "2026-09-17": 10.0}      # report day -> its move, %


@pytest.fixture(autouse=True)
def _store_and_clock(rawstore_tmp_db, monkeypatch):
    monkeypatch.setattr(calendar, "_now", lambda: NOW)
    return rawstore_tmp_db


def _sessions(first=date(2025, 11, 3), last=LATEST) -> list[date]:
    out, d = [], calendar.next_trading_day(first)
    while d <= last:
        out.append(d)
        d = calendar.next_trading_day(d)
    return out


def _bars(after_close=True, last=LATEST) -> list[dict]:
    """Flat closes with one jump per report, on the session the time of day moves."""
    out, close, due = [], 100.0, None
    for d in _sessions(last=last):
        jump = REPORTS.get(d.isoformat())
        move, due = (due, jump) if after_close else (jump, None)
        close *= 1 + (move or 0) / 100
        out.append({"date": d.isoformat(), "open": close, "high": close, "low": close, "close": close, "volume": 1e6})
    return out


ROWS = [{"cik": "1", "ticker": "ZQAA", "period_end": date.fromisoformat(d) - timedelta(days=48), "report_date": date.fromisoformat(d),
         "eps_reported": 1.1, "eps_estimate": 1.0, "surprise_pct": 10.0, "source": "invented"} for d in REPORTS]
LEVELS = {"call_wall": 130.0, "gamma_flip": 110.0, "gamma_magnet": None, "put_wall": 90.0}


def _pipeline(report="2026-12-28", time="AMC", rows=ROWS, bars=None, evening=None) -> EarningsPipeline:
    p = EarningsPipeline(["ZQAA"], cal_meta={"ZQAA": {"earnings_date": report, "report_time": time, "full_name": "Aster", "expected_move_perc": 0.05}})
    p._screener_cache = {"ZQAA": {"call_volume": 5000, "put_volume": 5000, "total_open_interest": 9000}}   # the stored row has no close
    bars = _bars() if bars is None else bars
    p._ohlc_bars = {"ZQAA": bars}
    p._past_closes = {"ZQAA": [{"date": b["date"], "close": b["close"]} for b in bars]}
    p._reported = {"ZQAA": rows}
    p._dgs10_cache = {}
    p._evenings_before = {} if evening is None else {"ZQAA": {"session_date": evening, "gex_levels": LEVELS}}
    return p


# ── the card shows what the store holds ──────────────────────────────────────

def test_the_price_is_the_last_stored_close():
    card = _pipeline()._score("ZQAA")
    assert card.current_price == f"${_bars()[-1]['close']:.2f}" and card.price_as_of == ""


def test_an_old_close_is_shown_with_its_day():
    card = _pipeline(bars=_bars(last=date(2026, 12, 4)))._score("ZQAA")
    assert card.current_price and card.price_as_of == "2026-12-04"
    assert "close 12/04" in _price_cell(card.current_price, card.price_as_of)


def test_no_stored_bar_is_no_price():
    card = _pipeline(bars=[])._score("ZQAA")
    assert (card.current_price, card.price_as_of) == ("", "")


@pytest.mark.parametrize(("time", "after_close"), [("AMC", True), ("BMO", False), ("AMC", False), ("", True)])
def test_the_past_quarters_and_their_two_day_moves_come_from_the_store(time, after_close):
    """The time of day of the card's own report plays no part: each past move spans both days its report can move."""
    card = _pipeline(time=time, bars=_bars(after_close))._score("ZQAA")
    quarters = json.loads(card.detail_json)
    assert [q["date"] for q in quarters] == sorted(REPORTS) and all(q["two_day"] for q in quarters)
    assert [q["actual"] for q in quarters] == pytest.approx([REPORTS[d] for d in sorted(REPORTS)])
    assert all(q["implied"] is None and (q["eps_actual"], q["eps_est"]) == (1.1, 1.0) for q in quarters)
    assert (card.earn_m1_pct, card.earn_m2_pct, card.earn_note) == ("+0.0%", "+10.0%", "")      # after its own reaction
    assert card.earn_days == sorted(REPORTS, reverse=True) and "Return since the report of 2026-06-18: +10%" in _er_spark_cell(card)
    assert (card.edge_ratio, card.edge_median_realized) == (0.0, 0.0) and ">N/A<" in _edge_cell(card)       # no 8-K time (#2825)


def test_no_close_after_the_report_yet_is_said_in_the_cell():
    own = {**ROWS[0], "report_date": LATEST, "period_end": date(2026, 11, 30)}
    card = _pipeline(report=LATEST.isoformat(), rows=[*ROWS, own])._score("ZQAA")
    assert card.earn_m1_pct == "" and card.earn_m2_pct == "+0.0%" and json.loads(card.detail_json)[-1]["actual"] is None
    assert "The stored prices end on 2026-12-23: no close after the report of 2026-12-23 yet." in _er_spark_cell(card)
    alone = _pipeline(report=LATEST.isoformat(), rows=[own])._score("ZQAA")
    assert "The stored prices end on 2026-12-23" in _er_spark_cell(alone) and ">N/A<" in _er_spark_cell(alone)
    assert "No past report is stored" in _er_spark_cell(_pipeline(rows=[])._score("ZQAA"))
    assert "No price is stored" in _er_spark_cell(_pipeline(bars=[])._score("ZQAA"))
    young = _pipeline(bars=_bars()[-5:])._score("ZQAA")
    assert "The stored prices start on 2026-12-17, after the report of 2026-09-17." in _er_spark_cell(young)


def _passed(confirmed=(), rows=ROWS):
    """A card whose report day, 18 December, has passed; the price rose 20 % on the last session."""
    bars = _bars()
    bars[-1]["close"] = bars[-2]["close"] * 1.2
    p = _pipeline(report="2026-12-18", rows=rows, bars=bars)
    p._confirmed = {"ZQAA": list(confirmed)}
    return p._score("ZQAA")


def test_an_older_report_never_stands_for_the_cards_own():
    """The calendar's day has passed and no result is known: -1E is empty with its reason, September stays -2E."""
    card = _passed()
    assert (card.earn_m1_pct, card.earn_m2_pct, card.last_beat) == ("", "+20.0%", "") and card.earn_days[:2] == ["", "2026-09-17"]
    assert "The calendar put this report on 2026-12-18, and no result of it is stored yet." in _er_spark_cell(card)
    assert [q.get("not_this") for q in json.loads(card.detail_json)] == [None, None, None, "2026-12-18"]


def test_an_8k_starts_the_return_before_the_result_is_stored():
    card = _passed(confirmed=["2026-12-10", "2026-12-17"])             # the nearest to the card's day
    assert card.earn_days[:2] == ["2026-12-17", "2026-09-17"] and (card.earn_m1_pct, card.earn_note) == ("+20.0%", "")
    assert "Return since the report of 2026-12-17: +20%" in _er_spark_cell(card)
    assert json.loads(card.detail_json)[-1]["not_this"] == "2026-12-18"         # its quarter is still not stored


def test_a_stored_result_near_the_calendars_day_is_the_cards_own():
    own = {**ROWS[0], "report_date": date(2026, 12, 16), "period_end": date(2026, 11, 30)}
    card = _passed(confirmed=["2026-12-18"], rows=[*ROWS, own])
    assert card.earn_days[:2] == ["2026-12-16", "2026-09-17"] and card.earn_m1_pct == "+20.0%"
    assert not any("not_this" in q for q in json.loads(card.detail_json))


def test_an_8k_filed_the_session_after_confirms_the_cards_day():
    assert _passed(confirmed=["2026-12-21"]).earn_days[0] == "2026-12-18"          # Friday's report, Monday's filing
    assert _passed(confirmed=["2026-12-22"]).earn_days[0] == "2026-12-22"


def test_the_start_day_stands_in_the_cell_when_it_is_not_the_cards():
    assert ">-1E from 12/16</span>" in _er_spark_cell(_passed(confirmed=["2026-12-16"]))
    assert "-1E from" not in _er_spark_cell(_passed(confirmed=["2026-12-18"]))     # the card's own day
    assert "-1E from" not in _er_spark_cell(_passed())                             # empty, with its reason
    assert "-1E from" not in _er_spark_cell(_pipeline()._score("ZQAA"))            # a coming report: -1E is the one before it


def test_no_result_and_old_prices_are_both_said():
    card = _pipeline(report="2026-12-18", bars=_bars(last=date(2026, 12, 21)))._score("ZQAA")
    assert "no result of it is stored yet. The stored prices end on 2026-12-21, before" in _er_spark_cell(card)


def test_the_confirmed_reports_are_the_companys_8ks_around_the_cards_day(monkeypatch):
    """An 8-K row has a CIK and no ticker, as the build writes it; two share classes share one."""
    def row(day, cik="0000000001", confirmed=True):
        return {"cik": cik, "ticker": None if confirmed else "ZQAA", "report_date": date.fromisoformat(day), "confirmed": confirmed}
    rows = [row("2026-12-01"), row("2026-12-17"), row("2026-12-18", confirmed=False), row("2026-12-18", cik="0000000009")]
    asked = {}
    monkeypatch.setattr(stored_inputs.market_read, "earnings_events", lambda **kw: asked.update(kw) or rows)
    monkeypatch.setattr(stored_inputs.market_read, "fundamental_companies",
                        lambda names: [{"ticker": t, "cik": "0000000001"} for t in names if t != "ZQBB"])
    day = date(2026, 12, 18)
    assert stored_inputs.confirmed_reports({"ZQAA": day, "ZQAB": day, "ZQBB": day, "ZQCC": None}) == {
        "ZQAA": ["2026-12-17"], "ZQAB": ["2026-12-17"]}
    assert asked == {"start": date(2026, 12, 8), "end": date(2026, 12, 24)}
    assert stored_inputs.confirmed_reports({"ZQAA": date(2027, 2, 1)}) == {}


def test_no_return_is_measured_to_an_old_close():
    """A page built before the prices build: the price keeps its day, the return is empty and names it."""
    card = _pipeline(bars=_bars(last=date(2026, 12, 22)))._score("ZQAA")
    assert card.price_as_of == "2026-12-22" and not (card.earn_m1_pct or card.earn_m2_pct)
    assert "The stored prices end on 2026-12-22, before the latest session" in _er_spark_cell(card)
    assert json.loads(card.detail_json)[-1]["actual"] == 10.0             # the past quarters stay


def test_a_past_report_shows_the_evening_before_it_against_that_evenings_close():
    bars = _bars()
    bars[-1]["close"] = 200.0                                        # after the report: never beside the older levels
    card = _pipeline(report="2026-12-22", bars=bars, evening=date(2026, 12, 21))._score("ZQAA")
    close = next(b["close"] for b in bars if b["date"] == "2026-12-21")
    assert (card.gex_gamma_flip, card.gex_call_wall, card.gex_as_of, card.gex_spot) == ("$110.00", "$130.00", "2026-12-21", f"${close:.2f}")
    assert card.current_price == "$200.00" and "levels of the evening of 2026-12-21" in card.gex_structure
    cell = _gex_profile_cell(card)
    assert f"{close:.2f}" in cell and "200.00" not in cell and "vs flip · 12/21" in cell


def test_tonights_levels_are_not_compared_with_an_old_close():
    card = _pipeline(report="2026-12-24", bars=_bars(last=date(2026, 12, 4)), evening=LATEST)._score("ZQAA")
    assert (card.gex_gamma_flip, card.gex_spot, card.price_as_of) == ("$110.00", "", "2026-12-04")
    assert card.gex_structure.startswith("GEX unavailable: no stored close") and "unknown" in _gamma_regime_tip(card)
    assert "flip N/A" in _gex_profile_cell(card)


def test_a_name_without_options_says_so_beside_its_price():
    card = _pipeline()._score("ZQAA")
    assert card.current_price and card.gex_structure == "GEX unavailable: no stored options for this report"
    assert "No stored options" in _gex_profile_cell(card) and "gex-track" not in _gex_profile_cell(card)


# ── no rule reads it ─────────────────────────────────────────────────────────

SHOWN = {"current_price", "price_as_of", "shown_price", "detail_json", "badges_json", "edge_ratio", "edge_median_realized", "edge_note", "earn_note", "earn_days", "gex_call_wall",
         "gex_put_wall", "gex_gamma_flip", "gex_gamma_magnet", "gex_structure", "gex_spot", "gex_as_of", "last_beat"} | {
    f"earn_m{i}_{k}" for i in range(1, 5) for k in ("pct", "eps")}


@pytest.mark.parametrize("report", ["2026-12-28", "2026-12-22"])
def test_the_rules_score_the_same_with_and_without_the_shown_values(monkeypatch, report):
    """The same inputs with the shown values and with none: every other field of the card, and its NRC tier, is equal."""
    seen = []
    real = pipeline.rule4_volatility.score
    monkeypatch.setattr(pipeline.rule4_volatility, "score", lambda opt: seen.append(opt) or real(opt))
    with_them = _pipeline(report=report, evening=date(2026, 12, 21))._score("ZQAA")
    monkeypatch.setattr(shown, "past_reports", lambda *a: [])
    monkeypatch.setattr(shown, "last_close", lambda bars: None)
    without = _pipeline(report=report)._score("ZQAA")
    a, b = vars(with_them), vars(without)
    assert {k for k in a if a[k] != b[k]} <= SHOWN and a["current_price"] != b["current_price"]
    assert nrc_from_card(with_them, set()) == nrc_from_card(without, set())
    assert seen[0] == seen[1]
    assert all(seen[0][k] is None for k in ("underlying_price", "gamma_flip", "hist_move_ratio", "straddle_payoff_median"))


def _quarter(day: str) -> dict:
    return {**ROWS[-1], "report_date": date.fromisoformat(day), "period_end": date.fromisoformat(day) - timedelta(days=48)}


def _dropped(monkeypatch, *days, **more) -> set[str]:
    """The sessions one card's R6 beta leaves out."""
    seen = []
    real = pipeline.r6_beta
    monkeypatch.setattr(pipeline, "r6_beta", lambda bars, yields, gaps: seen.append(gaps) or real(bars, yields, gaps))
    p = _pipeline(rows=[*ROWS, *(_quarter(d) for d in days)], **more)
    p._releases = {"ZQAA": [datetime(2025, 12, 18, 21, 5), datetime(2026, 10, 22, 20, 5), datetime(2026, 12, 21, 21, 5)]}    # 16:05 in New York
    p._score("ZQAA")
    return seen[0]


def test_the_rate_beta_leaves_out_the_reaction_days_of_past_reports(monkeypatch):
    """Until 31 Dec 2026 it read a history that was always empty, so a report's jump stood in the beta. The report of 19 November
    has no 8-K here, so its day stays; the one of a year ago is older than the beta's sessions."""
    assert _dropped(monkeypatch, "2026-10-22", "2026-11-19") == {"2026-10-23"}


def test_the_rate_beta_leaves_out_the_cards_own_report_once_it_is_out(monkeypatch):
    assert _dropped(monkeypatch, "2026-12-21", report="2026-12-21") == {"2026-12-22"}
    assert _dropped(monkeypatch, report="2026-12-28") == set()


# ── the readers ──────────────────────────────────────────────────────────────

def _evening(ticker, day, report=None, **levels):
    return {"ticker": ticker, "session_date": date.fromisoformat(day), "report_date": report, **{**LEVELS, **levels}}


def test_the_evening_is_the_newest_strictly_before_the_report(monkeypatch):
    asked = {}
    rows = [_evening("ZQAA", "2026-12-18"), _evening("ZQAA", "2026-12-21", put_wall=91.0), _evening("ZQAA", "2026-12-22", put_wall=99.0),
            _evening("ZQBB", "2026-12-11"), _evening("ZQCC", "2026-12-21", call_wall=None, gamma_flip=None, put_wall=None)]

    def served(start=None, end=None, tickers=None):
        asked.update(start=start, end=end, tickers=list(tickers))
        return [r for r in rows if start <= r["session_date"] <= end and r["ticker"] in tickers]
    monkeypatch.setattr(store_reads.read, "earnings_options", served)
    days = {"ZQAA": date(2026, 12, 22), "ZQBB": date(2026, 12, 23), "ZQCC": date(2026, 12, 22), "ZQDD": date(2026, 12, 28), "ZQEE": None}
    got = store_reads.evenings_before(days, today=date(2026, 12, 24))
    assert asked["tickers"] == ["ZQAA", "ZQBB", "ZQCC"]              # a coming report is R4's reader's
    assert set(got) == {"ZQAA"}                                      # ZQBB's is too old, ZQCC's has no level
    assert got["ZQAA"]["session_date"] == date(2026, 12, 21) and got["ZQAA"]["gex_levels"]["put_wall"] == 91.0


def test_a_failed_evening_read_leaves_the_cards_standing(monkeypatch):
    def broken(**_):
        raise OSError("store file missing")
    monkeypatch.setattr(store_reads.read, "earnings_options", broken)
    assert store_reads.evenings_before({"ZQAA": date(2026, 12, 22)}, today=date(2026, 12, 24)) == {}


def test_past_closes_reach_further_back_than_the_rules_bars():
    days = [d for d in _sessions(first=date(2025, 1, 2))]
    write_d01([{"ticker": "ZQAA", "session_date": d, "open": 9.0, "high": 9.0, "low": 9.0, "close": 9.0, "volume": 1.0, "source": "uw", "fetched_at": 0.0}
               for d in days])
    closes, bars = stored_inputs.past_closes(["ZQAA"])["ZQAA"], stored_inputs.ohlc_bars(["ZQAA"])["ZQAA"]
    assert len(closes) == len(days) > len(bars) == 270 and closes[-1] == {"date": LATEST.isoformat(), "close": 9.0}
    assert stored_inputs.past_closes([]) == {}


def test_the_run_log_says_no_provider_is_asked(caplog):
    stored_inputs._LOGGED.discard("zq_table")
    with caplog.at_level("INFO"):
        stored_inputs._note_once("zq_table")
    assert "provider" not in caplog.text and "goes on without it" in caplog.text


@pytest.mark.parametrize(("day", "move"), [
    ("2026-12-18", 0.10), ("2026-12-21", 0.12),        # a Friday report: Thursday to Monday; a Monday one: Friday to Tuesday
    ("2026-12-19", 0.10),                              # a Saturday: Friday to Monday
    ("2026-12-23", None), ("2026-12-17", None)])       # no session after it yet, no close before it
def test_the_two_day_move(day, move):
    closes = [{"date": d, "close": c} for d, c in (("2026-12-17", 50.0), ("2026-12-18", 50.0), ("2026-12-21", 55.0), ("2026-12-22", 56.0), ("2026-12-23", 60.0))]
    assert shown.move_2d(closes, day) == (None if move is None else pytest.approx(move))


@pytest.mark.parametrize("missing", ["2026-12-14", "2026-12-16"])
def test_a_missing_session_is_no_move(missing):
    """The next stored close would span another number of days."""
    closes = [{"date": d, "close": c} for d, c in (("2026-12-11", 50.0), ("2026-12-14", 50.0), ("2026-12-15", 55.0), ("2026-12-16", 55.0), ("2026-12-17", 55.0)) if d != missing]
    assert shown.move_2d(closes, "2026-12-15") is None


def test_the_empty_cells_say_what_is_missing():
    assert "No stored price" in _price_cell("")
    assert "Edge needs three past 1-day moves" in _edge_cell(TradeCard())


def test_an_early_8k_is_the_report_s_day_only_with_a_stored_result(monkeypatch):
    """#2890: the 10-Q came long after an 8-K with results. A return is measured from the 8-K's day where a stored result
    stands on it, from no day otherwise, and never from the filing's."""
    def score(early, rows):
        p = _pipeline(report="2026-12-09", time="", rows=rows)
        p.cal_meta["ZQAA"] |= {"calendar_date": "2026-12-28", "filed_form": "10-Q", "results_date": early}
        return p._score("ZQAA")
    on_it = {**ROWS[-1], "period_end": date(2026, 10, 31), "report_date": date(2026, 11, 24)}
    card = score("2026-11-24", [*ROWS, on_it])
    assert card.day_note.endswith("on 2026-12-28. An 8-K with results came earlier, on 2026-11-24.")
    assert card.earn_days[:2] == ["2026-11-24", "2026-09-17"] and card.earn_m1_pct and card.earn_note == ""
    assert card.last_er_label.startswith("11-24")
    card = score("2026-11-24", ROWS)
    assert card.earn_days[:2] == ["", "2026-09-17"] and (card.earn_m1_pct, card.return_since_er, card.since_er_chart) == ("", "", "")
    assert card.earn_note.startswith("An 8-K with results came on 2026-11-24, before the filing of 2026-12-09")


def test_a_card_moved_to_its_filing_day_says_what_moved_it(tmp_path):
    """#2830: the date cell's tooltip names the filing and the calendar's day, in v1 and so in v2; another card has none."""
    from revenuechaser.module_earnings_radar import v2_split
    from revenuechaser.module_earnings_radar.tests import radar_rows
    p = _pipeline(report="2026-12-09", time="")
    p.cal_meta["ZQAA"] |= {"calendar_date": "2026-12-18", "filed_form": "10-K"}
    card = p._score("ZQAA")
    said = "The 10-K was filed on 2026-12-09, so this report is out. The calendar still waits for it on 2026-12-18."
    assert card.earnings_date == date(2026, 12, 9) and card.day_note == said
    assert card.earn_days[0] == "2026-12-09" and card.earn_m1_pct, "the filing day is a report day: the return since it is shown"
    assert _pipeline()._score("ZQAA").day_note == ""
    cards = radar_rows.cards()[:2]
    cards[0].day_note = said
    sections = v2_split.read_page(radar_rows.write_page(tmp_path / "page.html", cards))["sections"]
    cells = {r["ticker"]: r["cells"]["datetime"] for s in sections for r in s["rows"]}
    assert cells["ZQAA"]["tip"] == said and "tip" not in cells["ZQBB"]
