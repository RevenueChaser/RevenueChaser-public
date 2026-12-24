"""What v2's Sector Rotation screen reads (``/api/rotation/v2`` and what stands beside it): v1's page as data, in v1's
words. Every check draws v1's own page from the same invented rows and compares it with the answer."""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

import pytest

from revenuechaser.app import dashboard
from revenuechaser.module_sector_rotation import engine, heatmap, report, store, v2_split
from revenuechaser.module_sector_rotation.tests import rotation_rows
from revenuechaser.module_sector_rotation.tests.rotation_rows import LAST

SAMPLE = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "rotation" / "rotation.sample.json"


@pytest.fixture
def page(monkeypatch, tmp_path) -> str:
    rotation_rows.seed(monkeypatch)
    monkeypatch.setattr(report, "OUTPUT_DIR", tmp_path)
    return report.export_rotation_from_store(LAST, "v1.html").read_text(encoding="utf-8")


def _text(markup: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", markup)).split())


def _between(markup: str, start: str, end: str) -> str:
    return markup.split(start, 1)[1].split(end, 1)[0]


def _cells(row: str) -> list[tuple[str, str]]:
    """``(text, tooltip)`` of each cell of one row of v1's table."""
    return [(_text(body), html.unescape(m.group(1)) if (m := re.search(r'title="([^"]*)"', attrs)) else "")
            for attrs, body in re.findall(r"<td([^>]*)>(.*?)</td>", row, re.S)]


def _rs(value) -> str:
    return "—" if value is None else f"{value:+.1f}%"


def test_every_cell_of_the_fund_table_is_v1s(page):
    body, more = v2_split.answer(), v2_split.extras()["funds"]
    rows = re.findall(r'<tr data-group="([^"]*)" data-ticker="([^"]*)">(.*?)</tr>', page, re.S)
    assert [(g, t) for g, t, _ in rows] == [(r["group"], r["ticker"]) for r in body["rows"]] and len(rows) == 15
    for (_, _, markup), r in zip(rows, [{**r, **more[r["ticker"]]} for r in body["rows"]]):
        ticker, name, quadrant, *numbers = _cells(markup)
        assert ("⚡" in ticker[0], "▸" in ticker[0], "rc-watch" in markup) == (r["early"], r["holds"], r["watch"]), r["ticker"]
        assert name[0] == " ".join(x for x in (r["name"], r["by_data"]) if x) and quadrant[0].upper() == r["quadrant"]
        axis = ["—" if r[k] is None else f"{r[k]:.1f}" for k in ("ratio", "momentum")]
        assert numbers == [(_rs(r["rs_1w"]), ""), (_rs(r["rs_1m"]), ""), (_rs(r["rs_3m"]), ""), (axis[0], ""), (axis[1], ""), (r["price"], ""),
                           *((r[k]["text"], r[k]["title"]) for k in ("flow_1w", "flow_4w")),
                           *((r[k]["text"], r["owners_title"]) for k in ("holders", "held"))], r["ticker"]
    assert [t for t, m in more.items() if m["flow_1w"]["text"] == "sparse"] == [rotation_rows.SPARSE]


def test_the_map_is_v1s_payload(page):
    body = v2_split.answer()
    drawn = json.loads(_between(page, "var RRG = ", ";\nvar TRAIL"))["etfs"]
    ours = {r["ticker"]: r for r in body["rows"] if r["points"] is not None}
    assert sorted(ours) == sorted(e["ticker"] for e in drawn) and rotation_rows.RATE not in ours
    for e in drawn:
        r = ours[e["ticker"]]
        assert {k: e[k] for k in ("name", "group", "quadrant", "weeks_in_quadrant", "points", "differs")} == {k: r[k] for k in (
            "name", "group", "quadrant", "weeks_in_quadrant", "points", "differs")}
        assert (e["rs_1m"], e["rs_3m"]) == (r["rs_1m"], r["rs_3m"])
    assert ours["SEBB"]["differs"] == "LEADING" and ours[rotation_rows.SHORT]["points"][:-3] == [None] * 10
    assert json.loads(_between(page, "var THEME_ETFS = ", ";\n")) == body["themes"]
    assert sorted(json.loads(re.search(r"var INDUSTRY_ETFS = (\[.*?\]);", page).group(1))) == body["industry"]
    assert re.findall(r'<button class="filter-btn[^"]*" data-group="([^"]*)"', page) == body["groups"]


def test_header_cards_notes_and_help_are_v1s(page):
    body = v2_split.answer()
    assert f'{body["as_of"]} | fetched {body["fetched"]} | {body["sub"]}' == _text(_between(page, '<div class="meta">', "</div>"))
    counts, early, breakdowns = re.findall(r'<div class="sum-card">(.*?)(?=<div class="sum-card">|<div class="summary-cards rank-cards">)', page, re.S)[:3]
    assert _text(counts) == "Sector Counts " + " ".join(f"{k}: {n}" for k, n in body["counts"].items())

    def named(rows):
        return " ".join(f'{r["ticker"]} — {r["name"]}' for r in rows) or "None"
    assert _text(early) == f'⚡ Early Turn {named(body["early"])} {v2_split.extras()["early_note"]}' and body["early"]
    assert _text(breakdowns) == f'⚠️ Breakdown {named(body["breakdowns"])}' and body["breakdowns"]
    ranks = re.findall(r'<div class="rank-row">(.*?)</div>', page, re.S)
    assert [_text(r) for r in ranks] == [f'{r["ticker"]} {r["name"]} {r["quadrant"]} {r["ratio"]}' for r in body["strongest"] + body["weakest"]]
    assert ["rk-ring" in r for r in ranks] == [r["differs"] != "" for r in body["strongest"] + body["weakest"]]
    notes = re.findall(r'<div class="note">(.*?)</div>', page, re.S)
    assert " ".join(_text(n) for n in notes[:2]).replace(" ,", ",") == " ".join(body["notes"]).replace(" ,", ",")
    assert body["help"][0] in _text(page) and body["help"][1] == v2_split.REFRESH_WORDS


def test_the_macro_table_is_v1s(page):
    macro = v2_split.answer()["macro"]
    panel = _between(page, 'id="macro-panel"', "</table>")
    blocks, rows = re.findall(r'<tr class="mblock">(.*?)</tr>', panel), re.findall(r'<tr class="mrow"[^>]*>(.*?)</tr>', panel, re.S)
    assert [_text(b) for b in blocks] == list(dict.fromkeys(r["block"] for r in macro["rows"]))
    assert [_text(r) for r in rows] == [
        " ".join([r["ticker"], r["name"], r["last"], r["last_date"], *(r[k]["text"] for k in ("chg_1w", "chg_4w", "chg_13w")),
                  "—" if r["pct_1y"] is None else str(r["pct_1y"])]) for r in macro["rows"]]
    assert macro["note"] in html.unescape(page)


def test_a_fund_opens_v1s_holdings_and_always_names_their_source(page, monkeypatch):
    client = dashboard.app.test_client()

    def both(ticker):
        return (client.get(f"/view/module_sector_rotation/holdings?ticker={ticker}").get_data(as_text=True),
                client.get(f"/api/rotation/v2/holdings?ticker={ticker}").get_json())
    fragment, body = both("SEAA")
    rows = [_text(r) for r in re.findall(r"<tr>(.*?)</tr>", fragment.split("<tbody>")[1], re.S)]
    seen: set[str] = set()
    assert rows == [" ".join(x for x in ("" if r["industry"] in seen or seen.add(r["industry"]) else r["industry"], r["ticker"], r["name"],
                                         f'{r["weight"]:.2f}%') if x) for r in body["rows"]] and body["title"] in _text(fragment)
    for ticker in ("THAA", "THBB"):
        fragment, body = both(ticker)
        rows = [_text(r) for r in re.findall(r'<tr data-ticker="[^"]*">(.*?)</tr>', fragment, re.S)]
        assert rows == [f'{r["ticker"]} {r["name"]} {r["weight"]:.2f}% {_rs(r["rs_1w"])} {_rs(r["rs_1m"])} {_rs(r["rs_3m"])} '
                        + ("—" if r["close"] is None else f'${r["close"]:.2f}') for r in body["rows"]] and body["title"] in _text(fragment)
    assert body["source"] in _text(fragment)                      # the spine's own list: v1 names it too
    first = both("THAA")[1]                                       # a list from the Fetch: v1 leaves the source out
    assert first["source"] == "Source: TickerInside, 2027-03-10" and first["link"]["licence"] == "CC BY 4.0"
    for ticker in ("SEBB", "THCC"):
        fragment, body = both(ticker)
        assert body["empty"] == _text(fragment) and body["rows"] == []
    monkeypatch.setattr(engine, "sector_etf_trees", lambda *a, **k: 1 / 0)
    assert both("SEAA")[1]["empty"] == v2_split.NO_HOLDINGS


def test_the_trail_stands_on_the_maps_weeks_and_scale(page, monkeypatch):
    client = dashboard.app.test_client()
    eight = client.get("/api/rotation/v2/trail").get_json()
    assert len(eight["weeks"]) == 20 and eight["weeks"][-1] == {"week": "2027-03-14", "day": "2027-03-12", "label": "W10 2027"}
    on_map = {r["ticker"]: r["points"] for r in v2_split.answer()["rows"] if r["points"] is not None}
    assert {e["ticker"]: [p and [p["ratio"], p["momentum"]] for p in e["points"]] for e in eight["etfs"]} == {
        t: [p and p[:2] for p in points[-8:]] for t, points in on_map.items()}
    two = client.get("/api/rotation/v2/trail?start=2027-02-28&end=2027-03-07").get_json()
    assert (two["start"], two["end"]) == ("2027-02-28", "2027-03-07") and {len(e["points"]) for e in two["etfs"]} == {2}
    assert client.get("/api/rotation/v2/trail?start=2027-03-14&end=2027-02-28").get_json()["etfs"] == []
    monkeypatch.setattr(v2_split, "TRAIL_WEEKS", 5)
    long = client.get("/api/rotation/v2/trail?start=1900-01-01&end=2027-03-14").get_json()
    assert long["start"] == long["weeks"][-5]["week"] and {len(e["points"]) for e in long["etfs"]} == {5}


def test_up_volume_keeps_the_sign_rule_and_its_states():
    board = v2_split.up_volume(rotation_rows.UP_VOLUME)
    assert [r["ticker"] for r in board["up"]["rows"]] == ["SEAA", "THAA"] and [r["ticker"] for r in board["down"]["rows"]] == ["SEDD"]
    assert board["asof"] == "as of 2027-03-13 12:40" and "1 ETF(s) have too few" in board["partial"] and "(THCC)" in board["partial"]
    nothing = v2_split.up_volume({"inflows": [], "outflows": [], "generated_at": None})
    assert nothing["asof"] in report.JS and nothing["up"]["empty"] == nothing["down"]["empty"] == "No data yet." and nothing["partial"] == ""
    one_side = v2_split.up_volume({**rotation_rows.UP_VOLUME, "outflows": [], "partial": False})
    assert one_side["down"]["empty"] == "No ETF with a negative score." and all(w in report.JS for w in (one_side["down"]["empty"], "No ETF with a positive score."))


def test_no_snapshot_and_bad_questions_answer_in_words(monkeypatch):
    rotation_rows.seed(monkeypatch)
    monkeypatch.setattr(store, "list_snapshot_dates", lambda: [])
    client = dashboard.app.test_client()
    body = client.get("/api/rotation/v2").get_json()
    assert body["ok"] and body["as_of"] is None and body["message"] == v2_split.EMPTY
    assert client.get("/api/rotation/v2/trail").get_json()["weeks"] == []
    assert client.get("/api/rotation/v2/extras").get_json() == {"ok": True, "early_note": "", "funds": {}}
    assert client.get("/api/rotation/v2/holdings?ticker=a%20b").status_code == 400
    assert client.get("/api/rotation/v2/trail?start=yesterday").status_code == 400


def test_a_failed_read_is_not_kept(monkeypatch):
    """The readers answer a failed read with nothing; the next press reads again, and a good answer is kept."""
    rotation_rows.seed(monkeypatch)
    client, asked, good = dashboard.app.test_client(), [], heatmap.payload
    monkeypatch.setattr(heatmap, "payload", lambda: asked.append(1) or (None if len(asked) == 1 else good()))
    assert [client.get("/api/rotation/v2/heatmap").get_json()["map"] is None for _ in range(3)] == [True, False, False] and len(asked) == 2
    owners = report._etf_owners
    monkeypatch.setattr(report, "_etf_owners", lambda tickers: {})
    assert client.get("/api/rotation/v2/extras").get_json()["funds"]["SEAA"]["holders"]["n"] is None
    monkeypatch.setattr(report, "_etf_owners", owners)
    assert client.get("/api/rotation/v2/extras").get_json()["funds"]["SEAA"]["holders"]["n"] is not None


def test_the_web_and_phone_sample_is_what_the_routes_answer(monkeypatch):
    """Written by ``rotation_rows.web_sample()``; a key the server drops or a word it changes shows here."""
    rotation_rows.seed(monkeypatch)
    assert json.loads(SAMPLE.read_text(encoding="utf-8")) == rotation_rows.web_sample()
    client = dashboard.app.test_client()
    for part in ("heatmap", "extras"):
        assert client.get(f"/api/rotation/v2/{part}").get_json() == rotation_rows.web_sample()[part]
