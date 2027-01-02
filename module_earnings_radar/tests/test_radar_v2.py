"""What v2's Earnings Radar screens read (``/api/earnings/v2``): v1's written page as data, every cell and tooltip in v1's
words, and no file of its own."""
from __future__ import annotations

import html
import json
import re

import pytest

from revenuechaser.app import dashboard, runners
from revenuechaser.module_earnings_radar import v2_split

from revenuechaser.module_earnings_radar.tests import radar_rows as rows


@pytest.fixture
def page(tmp_path):
    return rows.write_page(tmp_path / "page.html", rows.cards(), rows.STATS)


@pytest.fixture
def served(tmp_path, monkeypatch):
    path = tmp_path / "earnings_radar_latest.html"
    monkeypatch.setattr(runners, "EARNINGS_LATEST", path)
    dashboard._EARNINGS_MEMO.clear()
    yield path
    dashboard._EARNINGS_MEMO.clear()


def _get(query: str = "", status: int = 200, **headers) -> dict:
    r = dashboard.app.test_client().get("/api/earnings/v2" + query, headers=headers)
    assert r.status_code == status
    return r.get_json()


def _tight(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _bare(markup: str) -> str:
    """The markup's words, read as a browser reads them: a bare ``>`` in a tooltip ends no tag, and "<50" starts none."""
    return _tight(html.unescape(re.sub(r'</?[a-zA-Z](?:"[^"]*"|[^">])*>', "", markup)))


def _cells_of_v1(page: str) -> dict[tuple[str, str], str]:
    """``{(ticker, column): the cell's markup}`` cut out of v1's page, without the reader under test."""
    out = {}
    for ticker, body in re.findall(r'(?s)<tr class="[^"]*" data-ticker="([^"]+)".*?>(<td.*?)</tr>', page):
        for column, cell in re.findall(r'(?s)<td class="[^"]*" data-col="(\w+)"[^>]*>(.*?)</td>', body):
            out[html.unescape(ticker), column] = cell
    return out


def _words(cell: dict) -> str:
    """A cell's words in the order v1 prints them."""
    if "line" in cell:
        line = cell["line"]
        return line["from"] + line["now"] + cell["t"] + line["at"] + line["to"]
    drawn = [x["t"] for x in cell.get("bars", [])]
    levels = [x["key"] + x["strike"] + x["name"] for x in cell.get("levels", [])]
    return "".join([cell["t"]] if not drawn else drawn) + "".join(levels) + cell.get("sub", "") + cell.get("tag", "") + "".join(m["t"] for m in cell.get("marks", []))


def _tips(cell: dict) -> set[str]:
    parts = [cell, *(x for key in ("bars", "chips", "levels", "marks") for x in cell.get(key, []))]
    return {p["tip"] for p in parts if p.get("tip")}


def _rows(answer: dict) -> list[dict]:
    return [row for section in answer["sections"] for row in section["rows"]]


def test_every_cell_of_v1s_table_is_the_answers_cell_tooltips_included(page):
    v1, seen, wrong = _cells_of_v1(page), set(), []
    for row in _rows(v2_split.read_page(page)):
        cells = {column: cell for column, cell in row["cells"].items() if column != "reactions"}        # v2's own, not on v1's page
        assert len(cells) == 25
        for column, cell in cells.items():
            markup = v1[row["ticker"], column]
            seen.add((row["ticker"], column))
            v2_says = _tight(_words(cell)), _tips(cell)
            v1_says = _bare(markup), {html.unescape(t) for t in re.findall(r'title="([^"]*)"', markup)}
            if v2_says != v1_says:
                wrong.append((row["ticker"], column, v2_says, v1_says))
    assert wrong == []
    assert seen == set(v1) and len(v1) == 6 * 25


def test_scan_shows_the_expected_move_and_the_last_four_reactions_and_full_keeps_what_it_gave_up(page):
    answer = v2_split.read_page(page)
    views = {v["key"]: v["columns"] for v in answer["views"]}
    assert views["scan"][-3:] == ["expMove", "reactions", "gex"]
    assert not {"liquidity", "rotation"} & set(views["scan"]) and {"liquidity", "rotation", "expMove"} <= set(views["full"])
    column = next(c for c in answer["columns"] if c["id"] == "reactions")
    assert (column["label"], column["sort"]) == ("Last 4 reactions", "reaction")
    rows_ = {r["ticker"]: r for r in _rows(answer)}
    cell, quarters = rows_["ZQAA"]["cells"]["reactions"], rows_["ZQAA"]["card"]["quarters"]
    assert [q["actual"] for q in quarters[-4:]] == [-2.35, 11.05, 6.0, -12.5], "the drawer's own moves, the oldest left"
    assert [(b["t"], b["tone"], b["h"]) for b in cell["bars"]] == [("-2%", "neg", 4.0), ("+11%", "pos", 18.0), ("+6%", "pos", 10.0), ("-13%", "neg", 20.0)]
    assert cell["bars"][-1]["tip"] == "Report of 2026-11-12: -12.5%, options implied ±8.3%"
    assert rows_["ZQAA"]["sort"]["reaction"] == 7.975, "the average size of the four, without the sign"
    flat = rows_["ZQDD"]["cells"]["reactions"]["bars"][1]
    assert (flat["t"], flat["tone"]) == ("0%", "muted")
    assert [b["t"] for b in rows_["ZQFF"]["cells"]["reactions"]["bars"]] == ["+4%"], "one report is one bar, none is made up"
    assert "(two-day), options implied not stored" in rows_["ZQBB"]["cells"]["reactions"]["bars"][0]["tip"]
    assert rows_["ZQCC"]["cells"]["reactions"]["t"] == "—" and rows_["ZQCC"]["sort"]["reaction"] is None


def test_the_sections_the_gates_and_the_folds_say_what_v1s_say(page):
    answer = v2_split.read_page(page)
    titles = re.findall(r'<div class="section-title [^"]*">\S+ (.*?) <span class="n"[^>]*>\((\d+)\)', page)
    assert [(s["title"], s["count"]) for s in answer["sections"]] == [(html.unescape(t), n) for t, n in titles]
    assert [row["ticker"] for row in _rows(answer)] == re.findall(r'<tr class="[^"]*" data-ticker="([^"]+)"', page)
    assert {s["title"].rsplit(" ", 1)[1] for s in answer["sections"]} == {"AM", "PM", "Other"}
    gates = page.split('<div class="formula" style="line-height:1.7">')[1].split("</div>")[0]
    assert _tight("".join(p["t"] for line in answer["gates"] for p in line)) == _bare(gates)
    folds = "".join(m for m in re.findall(r'(?s)<details class="section methodology".*?</details>', page))
    said = "".join(f["title"] + "".join(b.get("text", "") + "".join(b.get("lines", [])) + "".join(b.get("head", [])) + "".join(c for r in b.get("rows", []) for c in r)
                                       for b in f["blocks"]) for f in answer["folds"])
    assert _tight(said) == _bare(folds)
    assert "This is not a hit rate" in " ".join(line for b in answer["folds"][1]["blocks"] for line in b.get("lines", []))


def test_every_colour_and_class_of_the_table_has_a_tone(page):
    root = v2_split.tree(page)
    names = {name for td in root.all("td", has="data-col") for node in td.walk() for name in v2_split.names_of(node)}
    strokes = {n.get("stroke") for td in root.all("td", has="data-col") for n in td.all("polyline")}
    assert names - set(v2_split.TONES) - v2_split.SHAPES == set() and strokes <= set(v2_split.TONES)
    assert {"tone-bull", "tone-bear", "tone-neutral", "tone-info", "tone-muted", "bm-x", "gex-cap"} <= names


def test_a_row_sorts_by_v1s_values_and_a_chip_keeps_the_rows_v1s_rule_keeps(page):
    by = {row["ticker"]: row for row in _rows(v2_split.read_page(page))}
    assert by["ZQAA"]["passes"] == ["score6", "accel", "bull", "liq", "wl"] and by["ZQEE"]["passes"] == ["liq", "wl"]
    assert by["ZQAA"]["sort"]["insider"] == 2_450_000 and by["ZQAA"]["sort"]["date"] == "2026-12-24" and "insider" not in by["ZQCC"]["sort"]


@pytest.mark.parametrize(("value", "digits", "said"), [(0.5, 0, "1"), (2.5, 0, "3"), (-2.5, 0, "-3"), (1.005, 2, "1.00"), (0.125, 2, "0.13")])
def test_a_half_is_rounded_as_the_browser_rounds_it(value, digits, said):
    assert v2_split._fixed(value, digits) == said


def _sold(*quarters) -> list[dict]:
    empty = dict.fromkeys(("implied", "actual", "eps_actual", "eps_est", "surprise_pct", "revenue_est"))
    return [{**empty, "q": q, "date": day, "revenue_actual": revenue} for q, day, revenue in quarters]


@pytest.mark.parametrize(("quarters", "said"), [
    (_sold(("Q3 2026", "2026-11-05", 100.0), ("Q4 2026", "2027-02-20", 110.0)), "+10.0%"),
    (_sold(("Q1 2026", "2026-05-05", 100.0), ("Q2 2026", "2026-08-05", None), ("Q3 2026", "2026-11-05", 110.0)), "N/A"),   # its revenue is missing
    (_sold(("Q1 2026", "2026-05-05", 100.0), ("Q3 2026", "2026-11-05", 110.0)), "N/A"),   # the quarter itself is missing
    (_sold(("Q4 2022", "2023-02-08", 100.0), ("Q2 2023", "2023-05-10", 110.0)), "+10.0%"),   # quarters that ended on 31 Dec 2022 and 1 Apr 2023
])
def test_the_growth_figure_compares_with_the_quarter_just_before_or_not_at_all(quarters, said):
    assert dict(v2_split._figures(quarters)["revenue"])["Growth vs prev Q"] == said


def test_the_sample_file_is_the_answer(tmp_path):
    assert rows.SAMPLE.read_text(encoding="utf-8") == rows.text(tmp_path), "run python -m revenuechaser.module_earnings_radar.tests.radar_rows"
    assert rows.V1.read_text(encoding="utf-8") == rows.v1_text(tmp_path)


def test_no_events_no_card_no_page_and_another_versions_page_each_say_so(tmp_path):
    said = rows.answers(tmp_path)
    assert {name: a["state"] for name, a in said.items()} == {"page": "page", "empty": "empty", "bare": "empty", "none": "none", "old": "old"}
    assert said["bare"]["message"].startswith("No card in this Fetch: none of the 41 calendar names") and said["bare"]["gates"]
    assert [said[name]["asof"] for name in ("page", "bare", "empty")] == ["2026-12-23", *["2026-12-24T11:35:00+00:00"] * 2]
    assert all(a["message"] and (a["hint"] or name == "bare") for name, a in said.items() if name != "page")


def test_v1s_notices_are_read_from_its_page(tmp_path, monkeypatch):
    def unread(_tickers):
        raise OSError("locked")
    monkeypatch.setattr(rows, "fields", unread)
    said = v2_split.read_page(rows.write_page(tmp_path / "page.html", rows.cards()[:2], provider_health={"provider": "Finnhub", "calls": 4, "failed": 1, "failures": [{"ticker": "ZQAA", "status": 503}]},
                                              notice="The calendar of 24 Dec comes from Alpha Vantage."))["notices"]
    assert len(said) == 3 and "Finnhub" in said[0] and said[1] == "The calendar of 24 Dec comes from Alpha Vantage." and said[2].startswith("The filter fields")


def test_a_value_that_is_no_number_is_a_missing_one_and_the_page_still_opens(served):
    html = rows.write_page(served, rows.cards(), rows.STATS)
    for was in ('"confidence": 62.0', '"implied": 6'):
        assert was in html
    broken = html.replace('"confidence": 62.0', '"confidence": NaN').replace('"implied": 6', '"implied": Infinity, "x": 6').replace('data-sort-em="6.4"', 'data-sort-em="nan"')
    served.write_text(broken, encoding="utf-8")
    said = _get()
    assert said["state"] == "page" and [r["ticker"] for r in _rows(said)] == [r["ticker"] for r in _rows(v2_split.read_page(html))]
    assert all(r["sort"]["em"] is None for r in _rows(said) if r["ticker"] != "ZQCC")
    json.dumps(said, allow_nan=False)


def test_a_zero_is_drawn_and_a_missing_bar_is_not():
    tree = v2_split.tree('<td><span style="color:#f85149">0%</span><div style="min-width:40px"><div style="width:0%"></div></div></td>').one("td")
    assert v2_split._cov(tree)["fill"] == 0.0 and "fill" not in v2_split._cov(v2_split.tree("<td>N/A</td>").one("td"))
    pips = v2_split.tree('<td><span class="tone-muted">0/9</span><span class="pips">' + '<i></i>' * 9 + "</span></td>").one("td")
    assert (v2_split._score(pips)["pips"], v2_split._score(pips)["of"]) == (0, 9)


def test_the_route_reads_the_written_page_again_only_when_it_changed_and_writes_nothing(served, monkeypatch):
    assert _get()["state"] == "none"
    rows.write_page(served, rows.cards(), rows.STATS)
    before = {p: p.stat().st_mtime_ns for p in served.parent.rglob("*")}
    reads = []
    real = v2_split.answer
    monkeypatch.setattr(v2_split, "answer", lambda path: reads.append(path) or real(path))
    assert _get() == _get() == json.loads(json.dumps(real(served))) and len(reads) == 1
    _get("?refresh=1")
    assert len(reads) == 2 and {p: p.stat().st_mtime_ns for p in served.parent.rglob("*")} == before
    rows.write_page(served, rows.cards()[:2])
    assert len(_rows(_get())) == 2 and len(reads) == 3


def test_another_site_gets_nothing(served):
    assert _get(status=403, **{"Sec-Fetch-Site": "cross-site"})["ok"] is False


def test_a_name_the_filters_excluded_stands_in_v1s_last_section(tmp_path):
    """A run scores no excluded name today, so v1 draws this section on no page; if it does, v2 shows it too."""
    cards = rows.cards()[:2]
    cards[1].filter_status = "excluded"
    sections = v2_split.read_page(rows.write_page(tmp_path / "page.html", cards))["sections"]
    assert [(s["title"], [r["ticker"] for r in s["rows"]]) for s in sections][-1] == ("Excluded by Filters", ["ZQBB"])


NO_OPTIONS = "No options in the evening's chain"


def test_the_names_without_an_option_row_stand_in_one_closed_section_under_the_list(tmp_path):
    """#2822 (avo, 24 Dec 2026): AM, PM and Other alike; their card and their order stay."""
    cards = rows.cards()
    for card in cards:
        if card.ticker in ("ZQCC", "ZQEE", "ZQFF"):
            card.badges_json = '["DATA PARTIAL", "NO SCREENER ROW"]'
    page = rows.write_page(tmp_path / "page.html", cards)
    box = page.split('<details class="section names-closed">')[1].split("</details>")[0]
    assert re.findall(r'data-ticker="([^"]+)"', box) == ["ZQCC", "ZQEE", "ZQFF"] and "<details" not in box
    answer = v2_split.read_page(page)
    assert [(s["title"], s["count"], [r["ticker"] for r in s["rows"]]) for s in answer["sections"] if s.get("closed")] == [
        (NO_OPTIONS, "3", ["ZQCC", "ZQEE", "ZQFF"])]
    assert answer["sections"][-1]["title"] == NO_OPTIONS and sorted(r["ticker"] for r in _rows(answer)) == sorted(c.ticker for c in cards)
    assert all(r["card"]["tiles"] for r in _rows(answer))
    assert [f["title"] for f in answer["folds"]] == ["Scoring formulas (Rotation + NRC)", "Methodology"]
    # No name of a run has a row: the chain itself was not readable, it says nothing about a name, and none is grouped.
    for card in cards:
        card.badges_json = '["NO SCREENER ROW"]'
    sections = v2_split.read_page(rows.write_page(tmp_path / "page.html", cards))["sections"]
    assert len(sections) == 6 and not any(s.get("closed") for s in sections)
