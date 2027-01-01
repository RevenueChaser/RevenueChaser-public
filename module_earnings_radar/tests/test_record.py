"""The Earnings Radar's daily record (avo, 27 Dec 2026: "Earnings radar da kayit edilsin hergun"). Offline, every row made up."""
from __future__ import annotations

import json
import math
from datetime import date, datetime

import pytest

from revenuechaser.app import dashboard, jobs, runners
from revenuechaser.core import calendar, ledger, rawstore
from revenuechaser.module_earnings_radar import pipeline as pl
from revenuechaser.module_earnings_radar import record
from revenuechaser.module_earnings_radar.financials import NO_QUARTERS, UNREADABLE
from revenuechaser.module_earnings_radar.models import TradeCard
from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline
from revenuechaser.module_earnings_radar.tests.test_runner_198 import _strong, _tickers, _weak

SESSION = date(2026, 12, 23)
MORNING = datetime(2026, 12, 24, 6, 38, tzinfo=calendar.NY)             # 12:38 in Amsterdam: the session of the 23rd is the latest
COMING, PAST = date(2026, 12, 28), date(2026, 12, 22)
NAMES = _tickers(23)                                                    # T00 fails a gate; T01 has reported


@pytest.fixture
def board(rawstore_tmp_db, monkeypatch, tmp_path):
    """The board's own pipeline over a made-up calendar and screener; ``stored`` says how many names each store answered for."""
    seen = {"days": [], "page": tmp_path / "earnings_radar_latest.html"}
    seen["page"].write_text("the page of avo's last Fetch", encoding="utf-8")

    def fetch(days):
        seen["days"].append(list(days))
        events = [{"ticker": t, "earnings_date": PAST if t == "T01" else COMING, "earnings_time": "AMC", "full_name": f"{t} Inc",
                   "sector": "Technology", "source": "Finnhub", "day_state": "out" if t == "T01" else "coming", "report_time": "",
                   "expected_move_perc": 0.05} for t in seen.get("names", NAMES)]
        runners._CALENDAR_SOURCES.update({"av": len(events), "missing": 1, "av_as_of": "2026-12-23"})
        return events, {e["ticker"]: e for e in events}

    class Pipeline(EarningsPipeline):
        def __init__(self, tickers, cal, etf_quadrant_map=None):
            super().__init__(tickers, cal, etf_quadrant_map=etf_quadrant_map)
            self._screener_cache = {t: _weak() if t == "T00" else _strong() for t in tickers}

        def run(self, **kw):
            cards = super().run(**kw)
            answered = {"ohlc": len(self.tickers), "reported": len(self.tickers), "estimates": len(self.tickers),
                        "screener": len(self.tickers), **seen.get("stored", {})}
            self.input_sources["screener"] = {"none": len(self.tickers) - answered.pop("screener")}
            self.input_sources.update({key: {"stored": n} for key, n in answered.items()})
            self.input_sources["financials"] = {seen.get("statements", "stored"): len(self.tickers)}
            return cards

    monkeypatch.setattr(calendar, "_now", lambda: MORNING)
    monkeypatch.setattr(ledger, "spy_anchor_problem", lambda session: None)
    monkeypatch.setattr(runners, "_fetch_calendar_days", fetch)
    monkeypatch.setattr(runners, "_etf_quadrants", dict)
    monkeypatch.setattr(runners, "EarningsPipeline", Pipeline)
    monkeypatch.setattr(runners, "EARNINGS_LATEST", seen["page"])
    monkeypatch.setattr(record, "companies", lambda tickers: {
        t: {"security_id": f"sym:{t}", "cik": "1", "statement_filed": "2026-12-24" if t == "T03" else "2026-11-05"} for t in tickers})
    return seen


def _rows(where="1=1"):
    return rawstore.query(f"SELECT * FROM earnings_rule_record WHERE {where} ORDER BY subject, component", db="forecast")


def _metrics(subject, component="card") -> dict:
    (row,) = _rows(f"subject = '{subject}' AND component = '{component}'")
    return json.loads(row["metrics"]) if isinstance(row["metrics"], str) else row["metrics"]


def test_a_run_writes_every_rule_and_result_of_every_report(board):
    assert runners.run_earnings_record()["counts"] == {"session": "2026-12-23", "calendar_tickers": 23, "recorded": 23}
    rows = _rows()
    assert {r["forecast_date"] for r in rows} == {SESSION} and len({r["run_id"] for r in rows}) == 1
    assert {r["model_version"] for r in rows} == {record.model_version()}
    by = {}
    for r in rows:
        by.setdefault(r["subject"], set()).add(r["component"])
    assert by.pop(record.RUN) == {"run"}
    assert set(by) == set(NAMES) and all(parts == set(record.COMPONENTS) for parts in by.values()) and len(record.COMPONENTS) == 12
    assert {r["earnings_date"] for r in rows if r["subject"] == "T05"} == {COMING}
    card = _metrics("T05")
    assert (card["security_id"], card["cik"], card["day_state"], card["filter_status"]) == ("sym:T05", "1", "coming", "passed")
    assert card["option_premium"] == 700000 and card["calendar"]["source"] == "Finnhub"


def test_a_row_whose_quarter_no_calendar_named_can_be_found_from_the_record_alone(board, monkeypatch):
    """#3314: both days stand as the run had them, and an empty one stays empty."""
    ends = {"T05": date(2026, 9, 30), "T06": date(2026, 9, 30)}
    real, warm = runners._fetch_calendar_days, EarningsPipeline._warm_estimates

    def fetch(days):
        events, meta = real(days)
        meta["T05"]["awaited_period"] = date(2026, 9, 26)
        return events, meta

    def estimates(self):
        warm(self)
        self._estimates = {t: {"eps_trend_current": 1.2, "eps_trend_30d": 1.0, "eps_rev_up_30d": 4, "eps_rev_down_30d": 0, "quarter_end": end}
                           for t, end in ends.items()}
        return self._estimates
    monkeypatch.setattr(runners, "_fetch_calendar_days", fetch)
    monkeypatch.setattr(EarningsPipeline, "_warm_estimates", estimates)
    runners.run_earnings_record()
    kept = {t: _metrics(t)["calendar"] for t in ("T05", "T06", "T07")}
    assert {t: (c["awaited_period"], c["estimate_quarter_end"]) for t, c in kept.items()} == {
        "T05": ("2026-09-26", "2026-09-30"), "T06": (None, "2026-09-30"), "T07": (None, None)}
    unnamed = [r["subject"] for r in _rows("component = 'card'")
               if (c := _metrics(r["subject"])["calendar"])["estimate_quarter_end"] and not c["awaited_period"]]
    assert unnamed == ["T06"]


def test_a_name_a_gate_threw_out_is_scored_and_recorded_with_the_gates_reason(board):
    runners.run_earnings_record()
    card = _metrics("T00")
    assert (card["filter_status"], card["filter_reasons"]) == ("excluded", "OI")
    assert len(_rows("subject = 'T00' AND component = 'confidence' AND score IS NOT NULL")) == 1
    assert _metrics(record.RUN, "run")["days"]["2026-12-28"]["filters"]["by_reason"] == {"OI": 1}


def test_the_gates_answer_stands_on_a_day_with_few_reports_too(board):
    """The page scores a day of twenty names or fewer without the gates; the record still says what they would have said."""
    board["names"] = ["T00", "T02"]
    runners.run_earnings_record()
    assert (_metrics("T00")["filter_status"], _metrics("T02")["filter_status"]) == ("excluded", "passed")


def test_a_report_that_is_out_is_marked(board):
    runners.run_earnings_record()
    assert _metrics("T01")["day_state"] == "out" and _metrics("T02")["day_state"] == "coming"


def test_it_reads_the_last_three_sessions_and_the_next_five(board):
    runners.run_earnings_record()
    days = [date(2026, 12, d) for d in (21, 22, 23, 24, 28, 29, 30, 31)]             # the 25th is a holiday
    assert board["days"] == [days] and _metrics(record.RUN, "run")["window"] == [d.isoformat() for d in days]


def test_the_second_run_of_a_session_writes_nothing(board):
    runners.run_earnings_record()
    first = _rows()
    board["names"] = [*NAMES, "T99"]
    with pytest.raises(jobs.JobMessage) as said:
        runners.run_earnings_record()
    assert "stands already" in said.value.message and _rows() == first
    assert record.write(record.stamp(SESSION, "beside"), record.rows_of_cards([_card()], BASE), {}, {}) == 0 and _rows() == first        # the check stands at the write as well


def test_a_statement_filed_the_next_morning_is_named_on_its_card(board):
    runners.run_earnings_record()
    assert _metrics("T03")["later_inputs"] == ["statement_filed"] and _metrics("T04")["later_inputs"] == []


READY = {"the prices are not stored yet": "no complete", "no report in the calendar": "has no report", "nothing could be scored": "23 of 23",
         "two of 23 could not be scored": "2 of 23", "the option chain was not read": "has a stored option row",
         "the prices were not read": "has a stored price", "the reported quarters were not read": "has a stored reported quarter",
         "the SEC statements were not read": "23 of 23 companies' SEC statements",
         "the SEC statements were empty": "has a stored SEC quarter", "the session is open": "session is open"}


@pytest.mark.parametrize("why", READY)
def test_a_day_that_is_not_ready_fails_and_writes_nothing(board, monkeypatch, why):
    """The first write wins, so a half-read day would stand for good."""
    real = EarningsPipeline._score
    lost = {"nothing could be scored": set(NAMES), "two of 23 could not be scored": {"T07", "T08"}}.get(why, set())
    monkeypatch.setattr(EarningsPipeline, "_score", lambda self, ticker: 1 / 0 if ticker in lost else real(self, ticker))
    if why == "the prices are not stored yet":
        monkeypatch.setattr(ledger, "spy_anchor_problem", lambda session: f"SPY has no complete {session} bar in the prices store")
    elif why == "no report in the calendar":
        monkeypatch.setattr(runners, "_fetch_calendar_days", lambda days: ([], {}))
    elif why == "the session is open":
        monkeypatch.setattr(calendar, "_now", lambda: MORNING.replace(hour=10))
    board["stored"] = {"the option chain was not read": {"screener": 0}, "the prices were not read": {"ohlc": 0},
                       "the reported quarters were not read": {"reported": 0}}.get(why, {})
    board["statements"] = {"the SEC statements were not read": UNREADABLE, "the SEC statements were empty": NO_QUARTERS}.get(why, "stored")
    with pytest.raises(RuntimeError, match=f"Nothing was recorded: .*{READY[why]}"):
        runners.run_earnings_record()
    assert _rows() == []


def test_a_run_into_the_open_session_writes_nothing(board, monkeypatch):
    real = runners._earnings_record

    def slow(session):
        out = real(session)
        monkeypatch.setattr(calendar, "_now", lambda: MORNING.replace(hour=9, minute=31))
        return out
    monkeypatch.setattr(runners, "_earnings_record", slow)
    with pytest.raises(RuntimeError, match="opened or closed during the run"):
        runners.run_earnings_record()
    assert _rows() == []


def test_a_store_built_anew_during_the_run_is_named_in_the_runs_row(board, monkeypatch):
    answers = iter([{"prices": "b1", "options": "o1"}, {"prices": "b2", "options": "o1"}])
    monkeypatch.setattr(record, "builds", lambda: next(answers))
    runners.run_earnings_record()
    run = _metrics(record.RUN, "run")
    assert (run["builds"], run["built_during_the_run"]) == ({"prices": "b1", "options": "o1"}, ["prices"])


def test_a_company_that_could_not_be_scored_is_named_in_the_runs_row(board, monkeypatch):
    real = EarningsPipeline._score
    monkeypatch.setattr(EarningsPipeline, "_score", lambda self, ticker: 1 / 0 if ticker == "T07" else real(self, ticker))
    assert runners.run_earnings_record()["counts"]["recorded"] == 22
    days = _metrics(record.RUN, "run")["days"]
    assert {day: (d["names"], d["not_scored"]) for day, d in days.items()} == {"2026-12-22": (1, []), "2026-12-28": (22, ["T07"])}
    assert not _rows("subject = 'T07'")


@pytest.mark.parametrize("names, failed, stops", [(19, 1, False), (19, 2, True), (1, 1, True), (400, 20, False), (400, 21, True)])
def test_one_name_that_always_fails_does_not_cost_a_thin_day(names, failed, stops):
    sources = {**{key: {"stored": names} for key in ("ohlc", "reported", "estimates", "financials")}, "screener": {"none": 0}}
    run = {"names": names, "not_scored": ["T"] * failed, "input_sources": sources}
    assert bool(record.problem({"2026-12-23": run})) is stops


def test_the_cap_of_a_day_is_counted_a_day(board, monkeypatch):
    """The gates' cap is the page's for one day: a report of another day takes no place, and a name past it is scored still."""
    monkeypatch.setattr(pl, "MAX_DEEP_CHECKS_PER_DAY", 21)
    runners.run_earnings_record()
    assert not _rows("json_extract_string(metrics, '$.filter_reasons') = 'cap'")
    assert len(_rows("component = 'card'")) == 23


def test_a_name_past_the_cap_is_recorded_with_that_reason(board, monkeypatch):
    monkeypatch.setattr(pl, "MAX_DEEP_CHECKS_PER_DAY", 20)
    runners.run_earnings_record()
    (row,) = _rows("json_extract_string(metrics, '$.filter_reasons') = 'cap'")
    assert _metrics(row["subject"])["filter_status"] == "excluded"


def test_the_page_is_neither_read_nor_written(board, monkeypatch):
    from revenuechaser.module_earnings_radar import kept, report

    def never(*_, **__):
        raise AssertionError("the record touched the page")
    monkeypatch.setattr(report, "export_html", never)
    for name in ("keep", "said", "newest", "put_back"):
        monkeypatch.setattr(kept, name, never)
    before = board["page"].stat().st_mtime_ns
    runners.run_earnings_record()
    assert board["page"].stat().st_mtime_ns == before
    assert [p.name for p in board["page"].parent.iterdir() if p.is_file()] == [board["page"].name]


def _card(**packet) -> TradeCard:
    return TradeCard(ticker="zqaa", earnings_date=COMING, earnings_time="AMC", raw_packet_json=json.dumps(packet), rule_audit={
        "rule1_drivers": {"score": 40.0, "weight": 0.25, "coverage": 0.5, "available": True, "contribution": math.nan,
                          "flags": ["F"], "reasons": ["R"], "metrics": {"growth": math.nan, "day": SESSION}}})


BASE = {"forecast_date": SESSION, "model_version": "10+x", "run_id": "r", "frozen_at": 1.0}


def test_an_input_after_the_session_is_named_on_the_card():
    card = record.rows_of(_card(ohlc_year=[{"date": "2026-12-23"}], options_source="stored 2026-12-23", fin_records=[
        {"fiscal_date": "2026-09-30"}], r2_series=[{"report_date": "2026-12-24"}, {"report_date": "2026-09-24"}],
        short_interest={"settlement_date": "2026-12-15"}), BASE)[-1]
    assert card["component"] == "card" and card["metrics"]["later_inputs"] == ["reported_quarter"]
    assert card["metrics"]["sources"] == {"price": "2026-12-23", "options": "2026-12-23", "statement_quarter": "2026-09-30",
                                          "reported_quarter": "2026-12-24", "short_interest": "2026-12-15", "statement_filed": ""}


def test_a_figure_that_is_no_number_is_kept_as_nothing():
    first, second, *_ = record.rows_of(_card(), BASE)
    assert (first["subject"], first["score"], first["contribution"]) == ("ZQAA", 40.0, None)
    assert first["metrics"] == {"growth": None, "day": "2026-12-23"} and (first["flags"], first["reasons"]) == (["F"], ["R"])
    assert (second["component"], second["available"], second["score"]) == ("rule2_guidance", False, None)


def test_a_rule_without_a_score_keeps_its_reason():
    rows = {r["component"]: r for r in record.rows_of(_card(no_score={"rule6_macro": ["No beta"]}), BASE)}
    assert (rows["rule6_macro"]["available"], rows["rule6_macro"]["reasons"]) == (False, ["No beta"])


def test_a_report_whose_own_day_is_outside_the_window_is_kept_under_that_day(board, monkeypatch):
    fetch, own = runners._fetch_calendar_days, date(2026, 12, 8)

    def moved(days):
        events, cal = fetch(days)
        cal["T04"]["earnings_date"] = own
        return events, cal
    monkeypatch.setattr(runners, "_fetch_calendar_days", moved)
    runners.run_earnings_record()
    assert {r["earnings_date"] for r in _rows("subject = 'T04'")} == {own}
    assert _metrics(record.RUN, "run")["days"]["other"]["names"] == 1


def test_the_route_queues_the_job_only_when_nothing_writes_a_store(monkeypatch):
    sent = []
    monkeypatch.setattr(jobs, "submit", lambda module, params: sent.append((module, params)) or "j1")
    monkeypatch.setattr(jobs, "active_id", lambda modules: None)
    monkeypatch.setattr(jobs, "idle", lambda: (False, ["job lock build-prices held by pid 1"]))
    client = dashboard.app.test_client()
    assert client.post("/run/earnings_record", headers={"X-RC-Panel": "cli"}).status_code == 409 and sent == []
    monkeypatch.setattr(jobs, "idle", lambda: (True, []))
    assert client.post("/run/earnings_record", headers={"X-RC-Panel": "cli"}).status_code == 202 and sent == [("earnings_record", {})]
