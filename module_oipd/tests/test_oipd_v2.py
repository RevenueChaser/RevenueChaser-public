"""What v2's Implied Probability screen reads (``/api/oipd/v2``): v1's own payload, with the words v1's page writes on
the server, and no file."""
from __future__ import annotations

import html
import json
import re
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from revenuechaser.app import dashboard, option_figures
from revenuechaser.core.vol_metrics import clean_ohlc, yang_zhang
from revenuechaser.module_earnings_radar import pipeline
from revenuechaser.module_oipd import config, engine, report, v2_split
from revenuechaser.module_oipd.tests.test_engine import _ASOF, _SPOT, _chain_for, _expiries
from revenuechaser.rcdata import read

SAMPLE = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "oipd" / "oipd.sample.json"


@pytest.fixture
def served(monkeypatch):
    """Two names of one stored session: TST with four expiries, THIN with too few quotes to fit; no straddle and no volatility
    stored for either. Returns the fits made."""
    from revenuechaser.module_oipd import uw_chain
    rows = uw_chain.map_rows([c for e in _expiries() for c in _chain_for(e)])
    for r in rows:
        r.update(gamma=0.02, iv=0.3)
    chains = {"TST": rows, "THIN": rows[:4]}
    fits = []
    monkeypatch.setattr(engine, "list_names", lambda: ["THIN", "TST"])
    monkeypatch.setattr(engine, "thin_names", lambda: ["THIN"])
    monkeypatch.setattr(engine, "session_risk_free", lambda s: (0.04, "dgs10", _ASOF, None))
    monkeypatch.setattr(engine, "_now", lambda: "2026-09-24T06:00:00+00:00")
    monkeypatch.setattr(engine, "stored_chain", lambda t, s=None: fits.append(t) or (_ASOF, chains[t], _SPOT, None))
    monkeypatch.setattr(read, "straddles_before", lambda report_days, reach_days: [])
    monkeypatch.setattr(read, "iv_history", lambda *a, **k: [])
    for clock in (option_figures.calendar, pipeline):
        monkeypatch.setattr(clock, "today_ny", lambda: date(2026, 9, 24))
    dashboard._OIPD_MEMO.clear()
    yield fits
    dashboard._OIPD_MEMO.clear()


def _get(query: str = "?ticker=TST", status: int = 200) -> dict:
    r = dashboard.app.test_client().get("/api/oipd/v2" + query)
    assert r.status_code == status
    return r.get_json()


def _text(markup: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", markup)).split())


def test_the_answer_is_v1s_payload_with_v1s_words(served):
    body, payload = _get(), json.loads(json.dumps(engine.build("TST")))
    page = _text(report.render_oipd_dashboard(engine.build("TST")))
    assert {k: body[k] for k in payload if k in body} == {k: v for k, v in payload.items() if k in body}
    assert set(payload) - set(body) == {"names", "names_thin", "expiry_map"}
    assert len(body["expiries"]) == 4 and body["error"] is None
    for box in body["boxes"]:
        assert f'{box["value"]} {box["label"]} {box["line"]}' in page
    assert [b["label"] for b in body["boxes"]] == ["Ticker", "Share price", "Expiries fitted", "Horizon (days)"]
    assert body["sub"] in page and f'Last sync: {body["sync"]}' in page
    squeezed = page.replace(" ", "")
    said, checked = body["disclaimer"].split(" Checked on SPY, ")
    assert said.replace(" ", "") in squeezed
    assert "452 of 493 weeks" in checked and "Checked on SPY" not in page      # v1's page is frozen
    help_, own = body["help"].rsplit("REFRESH", 1)
    assert help_.replace(" ", "") in squeezed and own.endswith("the board itself calls no provider.")
    assert "Fetch" not in body["help"]


def test_the_map_is_v1s_table_in_words(served):
    body = _get()
    page = report._map_html(engine.build("TST"), hidden=False)
    assert body["map"]["note"] in _text(page)
    assert [m["key"] for m in body["map"]["measures"]] == ["gamma", "vega", "vanna"]
    for m, drawn in zip(body["map"]["measures"], page.split('<div class="xmeasure"')[1:]):
        assert _text(drawn.split("<caption", 1)[1].split("</caption>")[0].split(">", 1)[1]) == m["caption"]
        rows = [[_text(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r)] for r in re.findall(r"<tr[^>]*>(.*?)</tr>", drawn)]
        head, *lines, foot = rows
        assert head == ["Strike $", *[f'{e["day"]} {e["dte"]}d' for e in m["expiries"]]]
        assert foot == ["All strikes", *m["totals"]]
        assert lines.pop(m["spot_at"]) == [m["spot"]]
        assert lines == [[r["strike"], *[("★ " if lead else "") + text for text, _, lead in r["cells"]]] for r in m["rows"]]
        tints = [re.findall(r'<td(?: class="([^"]*)")?>', r)[1:] for r in re.findall(r"<tr>(.*?)</tr>", drawn.split("<tbody>")[1].split("</tbody>")[0])]
        assert [[int(f"{'-' if c[1] == 'n' else ''}{c[2]}") if re.match(r"x[pn]\d", c) else 0 for c in r] for r in tints] == [
            [step for _, step, _ in r["cells"]] for r in m["rows"]]
        for tile in m["tiles"]:
            assert _text(f'{tile["value"]} {tile["label"]} {tile["lines"]}') in _text(drawn)
        assert _text(m["shown"]) in _text(drawn) and _text(m["gaps"]) in _text(drawn)
        assert m["low"] == ('class="xnote low"' in drawn)


# ── above the charts: the move, the volatility and the skew (#3267, #3260) ──────────────────────────────────────────

def test_each_fitted_expiry_has_the_move_its_straddle_prices_and_the_range_it_is_of_the_close(served, monkeypatch):
    asked = []

    def straddles(report_days, reach_days):
        asked.append((report_days, reach_days))
        return [{"ticker": "TST", "session_date": date.fromisoformat(_ASOF), "expiry": date.fromisoformat(day), "spot": _SPOT,
                 "atm_strike": 100.0, "atm_call_mid": 4.0, "atm_put_mid": put} for day, put in zip(_expiries(), (4.5, None))]
    monkeypatch.setattr(read, "straddles_before", straddles)
    options = _get()["options"]
    assert asked == [({"TST": date(2026, 9, 24)}, 1)]                     # the chain's own session, never an older one
    assert options["words"] is None and [m["date"] for m in options["moves"]] == _expiries()
    first, *others = options["moves"]
    assert [first[k] for k in ("move", "low", "high")] == pytest.approx([85 * 8.5 / 100, 92.775, 107.225])      # Earnings Radar's 0.85
    assert all((m["move"], m["low"], m["high"]) == (None, None, None) for m in others)
    assert options["iv30"] == options["iv_rank"] == options["iv_rv"] == {"value": None, "as_of": None}
    assert _get("?ticker=THIN")["options"]["moves"] == [] and len(asked) == 1       # nothing fitted, nothing to price


def test_the_volatility_figures_are_earnings_radars_each_with_its_session(served, monkeypatch):
    days = pd.bdate_range(end=_ASOF, periods=260)
    history = [{"ticker": "TST", "session_date": d.date(), "days": 30, "source": "thetadata", "volatility": 0.2 + 0.001 * (i % 200)}
               for i, d in enumerate(days)]
    bars = pd.DataFrame({"ticker": "TST", "session_date": days, "open": 100.0, "high": [101.0 + i % 3 for i in range(260)],
                         "low": 99.0, "close": [100.0 + i % 2 for i in range(260)], "volume": 1000.0})
    monkeypatch.setattr(read, "iv_history", lambda *a, **k: history)
    monkeypatch.setattr(read, "ticker_bars", lambda *a, **k: bars)
    options, radar = _get()["options"], pipeline.iv_summary(history)
    realized = yang_zhang(clean_ohlc(bars.assign(date=days.strftime("%Y-%m-%d")).to_dict("records")))
    assert realized > 0 and {options[k]["as_of"] for k in ("iv30", "iv_rank", "iv_rv")} == {_ASOF}
    assert options["iv30"]["value"] == pytest.approx(25.9) == 100 * radar["iv30"] and options["iv_rank"]["value"] == radar["iv_rank"]
    assert options["iv_rv"]["value"] == pytest.approx(25.9 - 100 * realized)


def test_a_store_that_cannot_be_read_costs_its_figures_and_not_the_fit_and_the_answer_is_not_kept(served, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("the file is being replaced")
    monkeypatch.setattr(read, "straddles_before", broken)
    body = _get()
    assert body["error"] is None and len(body["expiries"]) == len(body["options"]["moves"]) == 4
    assert body["options"]["words"] == "The expected move could not be read (RuntimeError: the file is being replaced)."
    assert body["options"]["unread"] == ["move"]
    monkeypatch.setattr(read, "straddles_before", lambda *a: [])
    whole = read.iv_history
    monkeypatch.setattr(read, "iv_history", broken)
    options = _get()["options"]                                         # an expiry without quotes is no failed read
    assert options["unread"] == ["volatility"] and options["words"].startswith("The volatility figures could not be read (")
    monkeypatch.setattr(read, "iv_history", whole)
    assert _get()["options"]["words"] is None and served == ["TST", "TST", "TST"]


def test_put_minus_call_volatility_is_read_at_25_delta_of_each_expiry_on_the_root_that_was_fitted(served, monkeypatch):
    _, rows, *_ = engine.stored_chain("TST")
    near, far, *_ = _expiries()
    deltas = {(near, "P", 90.0): (-0.24, 0.36), (near, "C", 110.0): (0.26, 0.29), (near, "P", 86.0): (-0.18, 0.41), (far, "P", 90.0): (-0.25, 0.33)}
    chain = [{**r, **dict(zip(("delta", "iv"), deltas.get((r["expiry"], r["option_type"], r["strike"]), (0.5, 0.3))))} for r in rows]
    other = [{**r, "root": "TSTX", "delta": -0.25 if r["option_type"] == "P" else 0.25, "iv": 0.9} for r in chain[:4]]
    monkeypatch.setattr(engine, "stored_chain", lambda t, s=None: (_ASOF, chain + other, _SPOT, None))
    skew = _get()["skew"]
    assert [s["date"] for s in skew] == _expiries()
    assert [skew[0][k] for k in ("put", "call", "skew")] == pytest.approx([0.36, 0.29, 0.07])
    assert [skew[1][k] for k in ("put", "call", "skew")] == [None] * 3              # one side alone is no gap
    assert _get("?ticker=ZZZZ")["skew"] == []


def test_a_name_without_a_fit_says_v1s_sentence_and_is_marked_in_the_list(served):
    body = _get("?ticker=thin")
    assert body["ticker"] == "THIN" and body["error"].startswith("No expiry could be fitted for THIN.")
    assert [(r["ticker"], r.get("dim", False)) for r in body["universe"]] == [("THIN", True), ("TST", False)]
    missing = _get("?ticker=ZZZZ")
    assert missing["error"].startswith("ZZZZ is not on the option list") and missing["map"] is None


def test_it_writes_no_file_and_fits_a_name_once_while_the_data_stands(served):
    before = [p.stat().st_mtime_ns if p.exists() else None for p in (config.OIPD_LATEST, config.OIPD_JSON)]
    _get(), _get("?ticker=THIN"), _get()
    assert served == ["TST", "THIN"]
    assert before == [p.stat().st_mtime_ns if p.exists() else None for p in (config.OIPD_LATEST, config.OIPD_JSON)]


def test_a_changed_file_and_a_refresh_fit_again_and_the_last_used_names_are_kept(served, monkeypatch):
    stamp = ["one"]
    monkeypatch.setattr(dashboard, "_data_version", lambda: tuple(stamp))
    _get(), _get("?ticker=TST&refresh=1"), _get()
    assert served == ["TST", "TST"]
    stamp[0] = "two"
    _get()
    assert served == ["TST"] * 3
    monkeypatch.setattr(dashboard, "_OIPD_MEMO_SIZE", 2)
    _get("?ticker=THIN"), _get(), _get("?ticker=ZZZZ"), _get()       # TST was used after THIN, so THIN gives way
    assert served == ["TST"] * 3 + ["THIN"]
    _get("?ticker=THIN")
    assert served == ["TST"] * 3 + ["THIN"] * 2


def test_no_ticker_and_the_first_name_are_one_fit(served, monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_TICKER", "TST")
    assert _get("")["ticker"] == "TST" and _get()["ticker"] == "TST"
    assert served == ["TST"]


def test_a_number_that_is_none_is_null_and_another_site_starts_no_fit(served, monkeypatch):
    whole = engine.build
    monkeypatch.setattr(engine, "build", lambda t=None: {**whole(t), "horizon_years": float("nan")})
    assert _get()["horizon_years"] is None
    r = dashboard.app.test_client().get("/api/oipd/v2?ticker=THIN", headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403 and served == ["TST"]


def test_an_unreadable_list_is_said_and_asked_for_again(served, monkeypatch):
    asked = []

    def unreadable():
        asked.append(1)
        raise read.JobListUnreadable("the lists are locked")
    monkeypatch.setattr(engine, "list_names", unreadable)
    assert _get()["universe"] is None and _get()["error"].startswith("The option list could not be read (the lists are locked)")
    assert len(asked) == 2


def test_a_bad_ticker_is_refused(served):
    assert _get("?ticker=../x", 400) == {"ok": False, "error": "bad ticker"}
    assert served == []


def test_the_web_sample_has_the_shape_of_the_answer(served):
    """The screen's tests run on an invented sample; a key the server drops or adds shows here."""
    sample, body = json.loads(SAMPLE.read_text(encoding="utf-8")), _get()
    assert sorted(sample["aldr"]) == sorted(body) and sorted(sample["nochain"]) == sorted(_get("?ticker=ZZZZ"))
    assert sorted(sample["aldr"]["expiries"][0]) == sorted(body["expiries"][0])
    for part in ("curve", "smile", "greeks", "quantiles"):
        assert sorted(sample["aldr"]["expiries"][0][part]) == sorted(body["expiries"][0][part])
    assert sorted(sample["aldr"]["options"]) == sorted(body["options"]) and sorted(sample["aldr"]["skew"][0]) == sorted(body["skew"][0])
    assert sorted(sample["aldr"]["options"]["moves"][0]) == sorted(body["options"]["moves"][0])
    assert sorted(sample["aldr"]["map"]["measures"][0]) == sorted(body["map"]["measures"][0])
    assert v2_split.REFRESH_WORDS in sample["aldr"]["help"]
