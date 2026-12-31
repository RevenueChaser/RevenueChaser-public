"""What v2's Implied Probability screen reads (``/api/oipd/v2``): v1's own payload, with the words v1's page writes on
the server, and no file."""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

import pytest

from revenuechaser.app import dashboard
from revenuechaser.module_oipd import config, engine, report, v2_split
from revenuechaser.module_oipd.tests.test_engine import _ASOF, _SPOT, _chain_for, _expiries

SAMPLE = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "oipd" / "oipd.sample.json"


@pytest.fixture
def served(monkeypatch):
    """Two names of one stored session: TST with four expiries, THIN with too few quotes to fit. Returns the fits made."""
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
    from revenuechaser.rcdata import read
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
    assert sorted(sample["aldr"]["map"]["measures"][0]) == sorted(body["map"]["measures"][0])
    assert v2_split.REFRESH_WORDS in sample["aldr"]["help"]
