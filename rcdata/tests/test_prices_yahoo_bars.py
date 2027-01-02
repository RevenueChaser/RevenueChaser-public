"""``yfinance/bars`` (avo, 24 Nov 2026, F28): Yahoo's daily bars of the names Compustat does not price, served only on
a session no Compustat row of the security has, as traded (Yahoo's split-adjusted prices made nominal again)."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.prices import yahoo_bars

from .test_prices_wrds import AAPL, _build, _q, _secd, _spine_etf_table, env, fake  # noqa: F401

FLG = "figi:BBG000BWBX65"          # the fixture's name with no Compustat series
OCT = ["2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26", "2026-10-27"]


def _yahoo(close, split_on=None, ratio=2.0):
    return [{"date": d, "open": close, "high": close, "low": close, "close": close, "volume": 1000.0,
             "split": ratio if d == split_on else 0} for d in OCT]


def test_nominal_scales_the_days_before_a_split_back_to_their_traded_prices():
    rows = yahoo_bars.nominal([{**r, "dividend": 0.25} for r in _yahoo(10.0, split_on="2026-10-23")])
    assert [r["close"] for r in rows] == [20.0, 20.0, 10.0, 10.0, 10.0]
    assert [r["dividend"] for r in rows] == [0.5, 0.5, 0.25, 0.25, 0.25]
    assert [r["volume"] for r in rows] == [500.0, 500.0, 1000.0, 1000.0, 1000.0]


def test_only_the_names_compustat_has_not_priced_lately_are_asked(fake):
    _build()
    asked = {n["security_id"] for n in yahoo_bars.asked(base.Scope(), date(2026, 10, 27))}
    assert FLG in asked and AAPL not in asked


def test_a_fund_compustat_prices_by_its_ticker_and_a_cover_class_are_never_asked(fake, monkeypatch):
    """Review findings 2 and 3 of #1490: GLDX, a fund with no spine row, is served under the Compustat series that
    carries its ticker, so a Yahoo row under ``sym:GLDX`` would be the same fund under a second id; BRK-A's
    ``class:`` id beside Compustat's series of the class would count Berkshire's cap twice. Neither is asked. FLG, a
    stock, is asked even when a Compustat series carries its ticker: a stock's link is the spine's, never the
    ticker's."""
    fake[0].data["comp.secd"] += [_secd("077777", "01", d, "GLDX", 40.0, exchg=17, cusip="77777A100")
                                  for d in ("2026-10-26", "2026-10-27")]
    fake[0].data["comp.secd"] += [_secd("055555", "01", "2026-10-27", "FLG", 4.0, cusip="55555A100")]
    _build()
    names = [{"ticker": "GLDX", "cik": None, "tier": None, "security_id": "sym:GLDX"},
             {"ticker": "BRK-A", "cik": "1067983", "tier": None, "security_id": "class:1067983:a"},
             {"ticker": "FLG", "cik": "910073", "tier": "A", "security_type": "common", "security_id": FLG},
             {"ticker": "NEWF", "cik": None, "tier": None, "security_id": "sym:NEWF"}]
    monkeypatch.setattr(yahoo_bars, "scope", lambda want=None: names)
    asked = {n["ticker"] for n in yahoo_bars.asked(base.Scope(), date(2026, 10, 27))}
    assert asked == {"FLG", "NEWF"}


def test_recent_is_counted_from_compustats_newest_day_and_a_stale_compustat_stops_the_run(fake):
    """Review finding 5: a WRDS refresh a week late made every name look unpriced, so Yahoo was asked for the
    whole universe. Recent is counted back from Compustat's own newest day; one over ``STALE_SESSIONS`` sessions
    old stops the run instead."""
    _build()
    late = {n["security_id"] for n in yahoo_bars.asked(base.Scope(), date(2026, 11, 2))}
    assert FLG in late and AAPL not in late
    with pytest.raises(base.SourceError, match="Compustat's newest priced day is 2026-10-27"):
        yahoo_bars.asked(base.Scope(), date(2026, 11, 10))


def test_a_yahoo_bar_is_served_only_where_compustat_has_none(fake, monkeypatch):
    _build()
    answers = {"FLG": _yahoo(10.0, split_on="2026-10-23"), "AAPL": _yahoo(999.0)}
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: answers[t])
    row = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["FLG", "AAPL"]}})
    assert row["result"] != "failed", row
    flg = _q("SELECT session_date, close, source FROM price_bar_daily WHERE security_id = ? ORDER BY session_date",
             [FLG])
    assert [(str(r["session_date"]), r["close"]) for r in flg] == list(zip(OCT, [20.0, 20.0, 10.0, 10.0, 10.0]))
    assert {r["source"] for r in flg} == {yahoo_bars.NAME}
    aapl = _q("SELECT close, source FROM price_bar_daily WHERE security_id = ? AND session_date = '2026-10-27'",
              [AAPL])
    assert [(r["close"], r["source"]) for r in aapl] == [(202.5, "wrds/compustat")]


def test_a_fund_only_yahoo_prices_is_served_and_a_fund_compustat_claims_keeps_its_series_id(fake, monkeypatch):
    """Review findings 4 and 2 of #1490: NEWF, a universe fund with no spine row, no Alpaca bar and no Compustat
    series, was fetched and never served (its ``sym:`` id reached no ``_universe`` branch). GLDX, a fund whose
    ticker a Compustat series carries, is served under that series: Yahoo fills only the sessions Compustat lacks,
    and no second ``sym:GLDX`` id appears."""
    fake[0].data["comp.secd"] += [_secd("077777", "01", d, "GLDX", 40.0, exchg=17, cusip="77777A100")
                                  for d in ("2026-10-26", "2026-10-27")]
    _spine_etf_table([("NEWF", 5e9), ("GLDX", 5e9)])
    _build()
    answers = {"NEWF": _yahoo(8.0), "GLDX": _yahoo(39.0)}
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: answers[t])
    row = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["NEWF", "GLDX"]}})
    assert row["result"] != "failed", row
    newf = _q("SELECT session_date FROM price_bar_daily WHERE security_id = 'sym:NEWF'")
    assert len(newf) == len(OCT)
    gldx = _q("SELECT CAST(session_date AS TEXT) AS d, close, source FROM price_bar_daily "
              "WHERE security_id = '077777:01' AND session_date >= '2026-10-21' ORDER BY 1")
    assert [(r["d"], r["source"]) for r in gldx] == [(d, yahoo_bars.NAME) for d in OCT[:3]] + [
        (d, "wrds/compustat") for d in OCT[3:]]
    assert not _q("SELECT 1 FROM price_bar_daily WHERE security_id = 'sym:GLDX'")


def test_yahoos_splits_and_dividends_are_served_only_on_a_day_whose_bar_is_yahoos(fake, monkeypatch):
    """avo's D2 (24 Nov 2026, "Evet, Yahoo'dan al") and review finding 1 of #1490: a Yahoo-only name had no split
    and no dividend, so its total return was its price return. FLG's split and dividend are served from Yahoo, the
    dividend as traded (Yahoo writes it split-adjusted like its prices); AAPL's Yahoo dividend on a day Compustat's bar
    is served is not."""
    _build()
    flg = _yahoo(10.0, split_on="2026-10-23")
    for r in flg:
        r["dividend"] = 0.25 if r["date"] in ("2026-10-22", "2026-10-26") else 0
    aapl = [{**r, "dividend": 0.3 if r["date"] == "2026-10-27" else 0} for r in _yahoo(999.0)]
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: {"FLG": flg, "AAPL": aapl}[t])
    row = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["FLG", "AAPL"]}})
    assert row["result"] != "failed", row
    acts = _q("SELECT CAST(ex_date AS TEXT) AS d, action_type, ratio, amount FROM corporate_action "
              "WHERE security_id = ? AND source = ? ORDER BY 1", [FLG, yahoo_bars.NAME])
    assert [(a["d"], a["action_type"]) for a in acts] == [
        ("2026-10-22", "cash_dividend"), ("2026-10-23", "forward_split"), ("2026-10-26", "cash_dividend")]
    assert [a["amount"] for a in acts if a["action_type"] == "cash_dividend"] == [0.5, 0.25]
    assert [a["ratio"] for a in acts if a["action_type"] == "forward_split"] == [2.0]
    assert not _q("SELECT 1 FROM corporate_action WHERE security_id = ? AND source = ?", [AAPL, yahoo_bars.NAME])


def test_no_bar_before_compustats_first_day_and_no_bar_of_a_session_still_open(fake, monkeypatch):
    """Review of #1490, finding 7 and the floor Low: Yahoo answers today's partial bar during the session, and a
    history from 1962; neither is stored. The fixture's clock is 27 Oct 2026 21:00 UTC, so 27 Oct is complete."""
    from datetime import datetime, timezone

    from revenuechaser.core import calendar
    _build()
    old = [{**_yahoo(3.0)[0], "date": d} for d in ("1983-12-29", "1983-12-30")]
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: old + _yahoo(8.0))
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 10, 27, 15, 0, tzinfo=timezone.utc))
    row = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["FLG"]}})
    assert row["result"] != "failed", row
    days = [str(r["session_date"]) for r in _q("SELECT session_date FROM price_bar_daily WHERE security_id = ? "
                                                "ORDER BY 1", [FLG])]
    assert days == ["1983-12-30"] + OCT[:-1]
    import duckdb
    stored = duckdb.sql(f"SELECT max(session_date) FROM read_parquet('{base.parquet_root()}/yfinance/bars/*/*.parquet')"
                        ).fetchone()[0]
    assert str(stored) == "2026-10-26", "the open session's bar is not even kept in the Parquet"


def test_a_refusal_stops_the_run_and_keeps_what_was_read(fake, monkeypatch):
    _build()

    def lookup(t):
        if t == "FLG":
            raise yahoo_bars.YahooRefused("429 Too Many Requests")
        return _yahoo(5.0)
    monkeypatch.setattr(yahoo_bars, "_lookup", lookup)
    row = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["BRK-B", "FLG"]}})
    assert "yfinance stopped at FLG" in (row.get("note") or ""), row
    assert not (yahoo_bars.DATASET.raw_dir(date(2026, 10, 27)) / "FLG.json.gz").exists()
    assert (yahoo_bars.DATASET.raw_dir(date(2026, 10, 27)) / "BRK-B.json.gz").exists()


def test_a_refused_day_is_an_open_issue_until_a_daily_run_reads_every_name(fake, monkeypatch):
    """#3529: 7 to 31 Dec 2026 were refused at the first name, and each read like a good day."""
    _build()
    answers, asked = {}, []
    names = [{"ticker": "FLG", "cik": "910073", "tier": "A", "security_type": "common", "security_id": FLG},
             {"ticker": "NEWF", "cik": None, "tier": None, "security_id": "sym:NEWF"}]
    monkeypatch.setattr(yahoo_bars, "asked",
                        lambda want, as_of: [n for n in names if not want.names or n["ticker"] in want.names])

    def lookup(t):
        asked.append(t)
        if t in answers:
            return answers[t]
        raise RuntimeError("YFRateLimitError: Too Many Requests. Rate limited. Try after a while.")
    monkeypatch.setattr(yahoo_bars, "_lookup", lookup)

    def run(**params):
        row = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", **params}})
        return row, [i["detail"] for i in ops.open_issues_of_kind(yahoo_bars.NAME, yahoo_bars.REFUSED)]
    row, issues = run()
    assert row["result"] == "failed" and "Yahoo refused" in row["note"], row
    assert asked == ["FLG"] * base.HTTP_ATTEMPTS                 # the same name again after each wait, then no other
    assert len(issues) == 1 and "since the run of 2026-10-27" in issues[0] and "2 of 2 names not read" in issues[0]
    answers["FLG"] = _yahoo(5.0)
    assert len(run(names=["FLG"])[1]) == 1                       # a run of one name says nothing about the others
    row, issues = run()                                          # FLG is held since; this run read nothing
    assert row["result"] == "failed" and "1 of 2 names not read" in row["note"] and len(issues) == 1, row
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: (_ for _ in ()).throw(ConnectionError("no route")))
    assert len(run()[1]) == 1                                    # nobody answered: that is no end of the refusal
    monkeypatch.setattr(yahoo_bars, "_lookup", lookup)
    answers["NEWF"] = _yahoo(6.0)
    row, issues = run()
    assert row["result"] in ("changed", "unchanged") and issues == [], row


@pytest.mark.parametrize("split", [0, 0.0, None])
def test_a_day_with_no_split_leaves_the_prices_as_they_are(split):
    rows = yahoo_bars.nominal([{**r, "split": split} for r in _yahoo(7.0)])
    assert {r["close"] for r in rows} == {7.0}


def test_two_tickers_of_one_id_apply_a_split_and_a_dividend_once(fake, monkeypatch):
    """Review N1 (24 Nov 2026 follow-up): a renamed name's old ticker file stays beside the new one, and both rows fall
    back to the same id. Each held the same split and dividend, so the build applied a 2:1 split as 4:1 and the
    dividend twice."""
    _build()
    rows = _yahoo(10.0, split_on="2026-10-23")
    for r in rows:
        r["dividend"] = 0.25 if r["date"] == "2026-10-26" else 0
    names = [{"ticker": "FLG", "cik": "910073", "tier": "A", "security_type": "common", "security_id": FLG},
             {"ticker": "FLGO", "cik": None, "tier": "A", "security_type": "common", "security_id": FLG}]
    monkeypatch.setattr(yahoo_bars, "scope", lambda want=None: names)
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: [dict(r) for r in rows])
    row = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["FLG", "FLGO"]}})
    assert row["result"] != "failed", row
    acts = _q("SELECT CAST(ex_date AS TEXT) AS d, action_type FROM corporate_action "
              "WHERE security_id = ? AND source = ? ORDER BY 1", [FLG, yahoo_bars.NAME])
    assert [(a["d"], a["action_type"]) for a in acts] == [("2026-10-23", "forward_split"),
                                                         ("2026-10-26", "cash_dividend")]


def test_a_nan_from_yahoo_is_no_number():
    """Review N5: ``_num`` passed NaN, and in DuckDB NaN sorts above every number, so a NaN dividend was applied and
    every earlier total-return factor became NaN. A non-finite value is no number; a row with no close is not kept."""
    from revenuechaser.rcdata.build.prices.floats import _num
    assert _num(float("nan")) is None and _num("inf") is None and _num("2.5") == 2.5
    rows = yahoo_bars.nominal([{"date": "2026-10-26", "open": float("nan"), "high": float("nan"),
                                "low": float("nan"), "close": float("nan"), "volume": float("nan"), "split": 0,
                                "dividend": float("nan")}])
    assert rows[0]["close"] is None and rows[0]["dividend"] is None


def test_a_funds_capital_gains_distribution_is_a_cash_distribution(monkeypatch):
    """Review N7: yfinance gives a fund's capital-gains distributions in their own ``Capital Gains`` column, and the
    Yahoo-only names are mostly funds, so their total return missed those days. They are read with the dividend."""
    import pandas as pd

    frame = pd.DataFrame({"Open": [10.0, 10.0], "High": [10.0, 10.0], "Low": [10.0, 10.0], "Close": [10.0, 9.0],
                          "Volume": [100, 100], "Dividends": [0.0, 0.1], "Stock Splits": [0.0, 0.0],
                          "Capital Gains": [0.0, 0.9]},
                         index=pd.DatetimeIndex(["2026-12-14", "2026-12-15"], tz="America/New_York"))

    class Ticker:
        def __init__(self, ticker):
            pass

        def history(self, **kw):
            return frame
    monkeypatch.setattr("yfinance.Ticker", Ticker)
    rows = yahoo_bars._lookup("FUNDX")
    assert [r["dividend"] for r in rows] == [0, pytest.approx(1.0)]


def test_an_empty_history_after_a_logged_401_is_a_refusal_and_a_crumb_warning_alone_is_not(monkeypatch):
    """#2244 xs2-42-I4: yfinance only logs a refusal, so an empty history after a logged 401 raises
    ``YahooRefused``; the crumb warning alone leaves an empty answer empty."""
    import logging

    import pandas as pd

    lines: list[str] = []

    class Ticker:
        def __init__(self, ticker):
            pass

        def history(self, **kw):
            for line in lines:
                logging.getLogger("yfinance").error(line)
            return pd.DataFrame()
    monkeypatch.setattr("yfinance.Ticker", Ticker)
    lines[:] = ["Crumb fetch rate-limited (HTTP 429), continuing without crumb"]
    assert yahoo_bars._lookup("FLG") == []
    lines.append("HTTP Error 401: Unauthorized")
    with pytest.raises(yahoo_bars.YahooRefused, match="401"):
        yahoo_bars._lookup("FLG")


def test_a_name_compustat_prices_only_over_the_counter_is_asked(fake, monkeypatch):
    """Review N4 (24 Nov 2026 live check): CZZL is Nasdaq-listed, and Compustat prices its series only as the OTC
    ``CZZLF`` (exchange 19), whose days are never served. ``asked()`` counted those days as priced, so neither source
    gave CZZL a bar. A day counts only on an exchange whose days are served."""
    fake[0].data["comp.secd"] += [_secd("088888", "01", d, "CZZLF", 3.0, exchg=19, cusip="88888A100")
                                  for d in ("2026-10-26", "2026-10-27")]
    _build()
    names = [{"ticker": "CZZL", "cik": "2105038", "tier": "A", "security_type": "common",
              "security_id": "088888:01"},
             {"ticker": "AAPL", "cik": "320193", "tier": "A", "security_type": "common", "security_id": AAPL}]
    monkeypatch.setattr(yahoo_bars, "scope", lambda want=None: names)
    asked = {n["ticker"] for n in yahoo_bars.asked(base.Scope(), date(2026, 10, 27))}
    assert asked == {"CZZL"}


def test_yahoos_float32_noise_is_rounded_away_so_the_same_bars_leave_the_file_alone(fake, monkeypatch):
    """#1514: Yahoo answers float32 prices (DUKR 2026-11-24 close 1.6799999475479126); stored at six decimals, a
    second answer whose noise differs is the same bars, and the Parquet file is not rewritten."""
    import duckdb
    _build()
    noisy = [{**r, "open": 1.690000057220459, "high": 1.8200000524520874, "low": 1.6699999570846558,
              "close": 1.6799999475479126} for r in _yahoo(1.68)]
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: noisy)
    row = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["FLG"]}})
    assert row["result"] != "failed", row
    final = base.parquet_root() / "yfinance" / "bars" / "ticker=FLG" / "part-0.parquet"
    assert duckdb.sql(f"SELECT DISTINCT open, high, low, close FROM read_parquet('{final}')").fetchall() == [
        (1.69, 1.82, 1.67, 1.68)]
    written = final.stat().st_mtime_ns
    (yahoo_bars.DATASET.raw_dir(date(2026, 10, 27)) / "FLG.json.gz").unlink()   # so the name is asked again
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: [{**r, "close": 1.6800000190734863} for r in noisy])
    again = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["FLG"]}})
    assert again["result"] != "failed", again
    assert (yahoo_bars.DATASET.raw_dir(date(2026, 10, 27)) / "FLG.json.gz").exists(), "the name was not asked again"
    assert final.stat().st_mtime_ns == written, "noise alone rewrote the file"


def test_an_answer_lacking_more_than_five_of_the_files_sessions_keeps_the_file_and_the_build_runs(fake, monkeypatch):
    """#1511: the file is replaced whole, so an answer missing ten old sessions would drop them and the per-id shrink
    guard would refuse the whole prices build. The old file stays, the run says so, and the build does not fail."""
    import duckdb
    _build()
    sep = ["2026-09-%02d" % d for d in (8, 9, 10, 11, 14, 15, 16, 17, 18, 21)]
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: [{**_yahoo(4.0)[0], "date": d} for d in sep] + _yahoo(4.0))
    first = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["FLG"]}})
    assert first["result"] != "failed", first
    final = base.parquet_root() / "yfinance" / "bars" / "ticker=FLG" / "part-0.parquet"
    written = final.stat().st_mtime_ns
    (yahoo_bars.DATASET.raw_dir(date(2026, 10, 27)) / "FLG.json.gz").unlink()   # so the name is asked again
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: _yahoo(4.0))          # September is gone from the answer
    again = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["FLG"]}})
    assert again["result"] != "failed", again
    assert final.stat().st_mtime_ns == written, "a short answer replaced the file"
    assert duckdb.sql(f"SELECT count(*) FROM read_parquet('{final}')").fetchall()[0][0] == 15
    assert "FLG (10)" in (again.get("note") or ""), again
    # the tolerance is the serving guard's own (PER_ID_SHRINK_BARS, 5): an answer lacking three sessions replaces it
    (yahoo_bars.DATASET.raw_dir(date(2026, 10, 27)) / "FLG.json.gz").unlink()
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: [{**_yahoo(4.0)[0], "date": d} for d in sep[3:]] + _yahoo(4.0))
    base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["FLG"]}})
    assert duckdb.sql(f"SELECT count(*) FROM read_parquet('{final}')").fetchall()[0][0] == 12


def test_a_name_whose_file_of_the_day_holds_only_an_error_is_asked_again(fake, monkeypatch):
    """#1514 9d: an error file used to count as the name done for the day, so a passing Yahoo hiccup cost a day."""
    _build()
    calls = []

    def lookup(t):
        calls.append(t)
        if len(calls) == 1:
            raise RuntimeError("HTTP 500 for FLG")
        return _yahoo(5.0)
    monkeypatch.setattr(yahoo_bars, "_lookup", lookup)
    base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["FLG"]}})
    raw = yahoo_bars.DATASET.raw_dir(date(2026, 10, 27)) / "FLG.json.gz"
    assert base.read_raw_json(raw).get("error")
    base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["FLG"]}})
    assert calls == ["FLG", "FLG"]
    assert not base.read_raw_json(raw).get("error") and len(base.read_raw_json(raw)["rows"]) == 5


def test_a_run_that_changes_no_file_reads_unchanged(fake, monkeypatch):
    """#1514 9b: the check read "changed" on every run; a second answer with the same bars leaves the file alone and
    the run says so."""
    _build()
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: _yahoo(5.0))
    first = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["FLG"]}})
    assert first["result"] == "changed", first
    (yahoo_bars.DATASET.raw_dir(date(2026, 10, 27)) / "FLG.json.gz").unlink()   # so the name is asked again
    again = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["FLG"]}})
    assert again["result"] == "unchanged", again


def test_a_restated_yahoo_bar_is_kept_in_price_revision(fake, monkeypatch):
    """#1514 9e: a Yahoo answer that restates a stored bar replaced the file whole and the old value was gone; it is
    now kept, as Alpaca's are, and served in ``price_revision`` under the id the bar is served under."""
    _build()
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: _yahoo(5.0))
    base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["FLG"]}})
    (yahoo_bars.DATASET.raw_dir(date(2026, 10, 27)) / "FLG.json.gz").unlink()   # so the name is asked again
    restated = _yahoo(5.0)
    restated[2] = {**restated[2], "close": 5.5}                                  # 2026-10-23 restated
    monkeypatch.setattr(yahoo_bars, "_lookup", lambda t: restated)
    again = base.run_request({"dataset": yahoo_bars.NAME, "params": {"as_of": "2026-10-27", "names": ["FLG"]}})
    assert again["result"] != "failed", again
    rows = _q("SELECT security_id, CAST(session_date AS TEXT) AS day, close FROM price_revision "
              "WHERE source = ?", [yahoo_bars.NAME])
    assert rows == [{"security_id": FLG, "day": "2026-10-23", "close": 5.0}]
