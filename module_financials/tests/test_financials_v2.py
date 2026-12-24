"""What v2's Financials screens read (``/api/financials/v2``): v1's own result for one company, every figure and sentence as
v1's page prints it, and no file."""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

import pytest

from revenuechaser.app import dashboard, runners
from revenuechaser.module_financials import run, v2_split
from revenuechaser.module_financials.engines import credit_capacity_engine as engine
from revenuechaser.module_financials.reporting.html_builder import build_report_html
from revenuechaser.module_financials.tests import financials_rows

SAMPLE = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "financials" / "financials.sample.json"
NAMES = ("NORD", "BNKX", "LOSS", "THNQ", "NOSC")


@pytest.fixture
def served(monkeypatch):
    """The five invented companies. Returns the names the models ran for."""
    financials_rows.install(monkeypatch)
    ran, whole = [], run.run
    monkeypatch.setattr(run, "run", lambda t, *a, **k: ran.append(t) or whole(t, *a, **k))
    dashboard._FINANCIALS_MEMO.clear()
    monkeypatch.setattr(dashboard, "_memo_render", lambda name, key, render: render())
    yield ran
    dashboard._FINANCIALS_MEMO.clear()


def _get(query: str = "?ticker=NORD", status: int = 200, **headers) -> dict:
    r = dashboard.app.test_client().get("/api/financials/v2" + query, headers=headers)
    assert r.status_code == status
    return r.get_json()


def _text(markup: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", re.sub(r"<(style|script)\b.*?</\1>", " ", markup, flags=re.S))).split())


def _page(ticker: str) -> str:
    """v1's page of the same company, a missing figure written as v2 writes it."""
    markup = build_report_html(run.run(ticker, modules=v2_split.MODULES, output="none", picker=False)["results"])
    return re.sub(r"\bN/A\b", "—", markup)


def _blocks(body: dict, kind: str) -> list[dict]:
    return [b for s in body["sections"] for b in s["blocks"] if b["kind"] == kind]


def _section(body: dict, key: str) -> dict:
    return next(s for s in body["sections"] if s["key"] == key)


@pytest.mark.parametrize("ticker", NAMES)
def test_every_figure_is_the_one_v1s_page_prints(served, ticker):
    body, markup = _get(f"?ticker={ticker}"), _page(ticker)
    page = _text(markup)
    rows = [(html.unescape(_text(k)), _text(v)) for k, v in re.findall(r'<div class="kv"><span class="k"[^>]*>(.*?)</span>\s*<span[^>]*>(.*?)</span></div>', markup, re.S)]
    ours = [(r["label"], " ".join([r["value"], *([r["grade"]] if "grade" in r else [])])) for b in _blocks(body, "pairs") for r in b["rows"]]
    assert ours == [(k, v.replace("N/Ax", "—")) for k, v in rows]          # v1 writes "N/Ax" for a ratio it cannot make
    tables = [[[_text(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.S)] for r in re.findall(r"<tr>(.*?)</tr>", t, re.S)]
              for t in re.findall(r"<table>(.*?)</table>", markup, re.S)]
    drawn = [[b["head"], *b["rows"]] for b in _blocks(body, "table")]
    peers = [[b["head"], *([" ".join([p["ticker"], *(m["text"] for m in p["marks"])]), *p["cells"]] for p in b["rows"])] for b in _blocks(body, "peers")]
    grids = [[["g \\ WACC", *b["wacc"]], *([g, *(c["text"] for c in line)] for g, line in zip(b["growth"], b["cells"]))] for b in _blocks(body, "grid")]
    assert sorted(drawn + peers + grids) == sorted(tables)
    assert [w for w in body["warnings"] if w not in page] == [w for w in body["warnings"] if w.startswith("This filer also tagged")]
    for fact in body["facts"]:
        assert f'{fact["label"]}: {fact["value"]}' + (f' ({fact["note"]})' if fact["note"] else "") in page
    assert f'Source: {body["source"]}' in page and body["disclaimer"] in page and f'{body["company"]} {ticker}' in page
    for block in _blocks(body, "text"):
        assert block["text"] in page
    for block in _blocks(body, "check"):
        assert " ".join([block["word"], *block["items"]]) in page
    assert not re.search(r"\bN/A\b", json.dumps(body))


def test_quick_remarks_are_v1s_card(served):
    card, page = _get()["remarks"], _text(_page("NORD"))
    assert card["name"] in page and (card["score"], card["max"], card["share"]) == ("6", "9", 0.667)
    for fact in card["facts"]:
        assert fact in page
    for tag in card["tags"]:
        assert tag["text"] in page
    assert [t["tone"] for t in card["tags"]] == ["neg", "pos", ""]
    for signal in card["signals"]:
        assert f'{signal["name"]} {signal["score"]}' in page
        for line in signal["lines"]:
            mark = {None: "?", True: "✓", False: "✗"}[line["passed"]]
            assert f'{mark} {line["label"]} {line["value"]} {line["threshold"]}' in page
    unscored = _get("?ticker=LOSS")["remarks"]
    assert (unscored["scored"], unscored["score"], unscored["share"], unscored["signals"]) == (False, "—", 0, [])


def test_the_help_is_v1s_without_its_two_buttons(served):
    help_, page = _get()["help"], _text(_page("NORD")).replace(" ", "")
    own, refresh = help_.rsplit(" REFRESH", 1)
    assert refresh.endswith("the board calls no provider.") and "Fetch" not in help_
    for sentence in own.split(". "):
        assert sentence.rstrip(".").replace(" ", "") in page


def test_a_model_that_could_not_run_keeps_its_place_and_says_why(served):
    """v1 leaves the section out and names the reason among its warnings."""
    body = _get("?ticker=THNQ")
    assert [s["key"] for s in body["sections"]] == ["dcf", "three_statement", "comps", "credit", "sensitivity"]
    three = _section(body, "three_statement")
    assert three["note"] == ("This model could not run: missing total_debt, total_equity in the latest year: opening balance sheet unknown.")
    assert three["blocks"] == [] and "Three Statement Model" not in _text(_page("THNQ"))
    assert body["warnings"][-1] == "This filer also tagged figures in EUR; only those served in dollars are used here."


def test_a_bank_says_which_models_do_not_describe_it(served):
    body = _get("?ticker=BNKX")
    page = _text(_page("BNKX"))
    for key in ("dcf", "credit", "sensitivity"):
        section = _section(body, key)
        assert section["blocks"] == [] and f'{section["title"]} {section["note"]}' in page
    assert [b["head"] for b in _blocks(body, "peers")] == [["Ticker", "Market Cap", "P/E"]]


def test_a_company_without_statements_has_no_model(served):
    body = _get("?ticker=NOSC")
    assert body["sections"] == [] and body["source"].startswith("No SEC data") and body["company"] == "NOSC"
    assert body["warnings"] == ["NOSC: no SEC data (the company facts hold no annual year at all), so no model was run"]


def test_the_grid_marks_the_base_and_colours_no_missing_value(served):
    grid = _blocks(_get(), "grid")[0]
    row, column = grid["base"]
    base = grid["cells"][row][column]
    assert base["text"] == next(r["value"] for b in _blocks(_get(), "pairs") for r in b["rows"] if r["label"] == "Per Share (Gordon)")
    assert base["step"] == 1 and base["text"] in grid["rule"]
    assert (grid["wacc"][column], grid["growth"][row]) == ("9.1%", "2.5%") and "WACC 9.1%, growth 2.5%" in grid["rule"]
    value = lambda c: float(c["text"].strip("$"))
    cells = [c for line in grid["cells"] for c in line]
    assert [c["step"] > 0 for c in cells] == [value(c) >= value(base) for c in cells]
    assert [abs(c["step"]) for c in sorted(cells, key=lambda c: abs(value(c) - value(base)))] == sorted(abs(c["step"]) for c in cells)
    assert max(c["step"] for c in cells) == 4 and min(c["step"] for c in cells) == -2
    none = _blocks(_get("?ticker=LOSS"), "grid")[0]
    assert {c["step"] for line in none["cells"] for c in line} == {0} and none["rule"] == "No base value, so no colours."


def test_the_credit_grades_name_the_limits_they_are_made_with(served):
    foot = next(b["foot"] for b in _section(_get(), "credit")["blocks"] if b["title"] == "Ratios")
    assert foot == (f"Debt/EBITDA: healthy below {engine.DEBT_EBITDA_SAFE:g}x, moderate below {engine.DEBT_EBITDA_STRESSED:g}x, else stressed. "
                    f"Interest coverage: healthy above {engine.INTEREST_COVERAGE_SAFE:g}x, moderate above {engine.INTEREST_COVERAGE_STRESSED:g}x, "
                    "else stressed.")


def test_the_bridge_names_the_day_of_the_shares(served):
    """v1 dates them with the day its report was made."""
    foot = next(b["foot"] for b in _section(_get(), "dcf")["blocks"] if b["title"] == "Result")
    assert "net debt as of FY2025, divided by the shares as of 2026-09-28." in foot
    assert foot.split(", divided")[0] in _text(_page("NORD")) and foot.split(". ", 1)[1] in _text(_page("NORD"))


def test_it_writes_no_file_and_runs_a_company_once_while_the_data_stands(served, monkeypatch, tmp_path):
    files = [tmp_path / "latest.html", tmp_path / "latest.json"]         # the company v1 shows
    for name, p in zip(("QUICK_LATEST", "QUICK_STATE"), files):
        monkeypatch.setattr(runners, name, p)
        p.write_text("v1", encoding="utf-8")
    _get(), _get("?ticker=loss"), _get()
    assert served == ["NORD", "LOSS"]
    assert [p.read_text(encoding="utf-8") for p in files] == ["v1", "v1"]


def test_a_changed_file_and_a_refresh_run_again_and_an_answer_without_a_price_is_not_kept(served, monkeypatch):
    stamp = ["one"]
    monkeypatch.setattr(dashboard, "_data_version", lambda: tuple(stamp))
    _get(), _get("?ticker=NORD&refresh=1"), _get()
    assert served == ["NORD"] * 2
    stamp[0] = "two"
    _get()
    assert served == ["NORD"] * 3
    _get("?ticker=THNQ"), _get("?ticker=THNQ")
    assert served == ["NORD"] * 3 + ["THNQ"] * 2
    monkeypatch.setattr(dashboard, "_FINANCIALS_MEMO_SIZE", 2)
    _get("?ticker=LOSS"), _get(), _get("?ticker=BNKX"), _get()       # NORD was used after LOSS, so LOSS gives way
    assert served[5:] == ["LOSS", "BNKX"]


def test_a_bad_ticker_and_another_site_are_refused(served):
    assert _get("?ticker=../x", 400) == {"ok": False, "error": "bad ticker"}
    assert _get("?ticker=NORD", 403, **{"Sec-Fetch-Site": "cross-site"})["ok"] is False
    assert served == []


def test_the_board_opens_with_v1s_first_company(served):
    assert _get("")["ticker"] == v2_split.DEFAULT_TICKER == runners._last_quick_ticker()


def _names() -> dict:
    r = dashboard.app.test_client().get("/api/financials/v2/names")
    assert r.status_code == 200
    return r.get_json()


def test_the_names_are_the_ones_v1_writes_into_its_page(served, monkeypatch):
    asked, picker = [], run.picker_payload
    monkeypatch.setattr(run, "picker_payload", lambda t: asked.append(t) or picker(t))
    got = _names()
    assert asked == [""] and got["meta"] == financials_rows.PICKER["meta"]
    # The same names with the same filter fields; the sector and industry stand in ``gics``.
    rows = [{**{k: v for k, v in r.items() if k != "themes"}, "theme_ids": [got["themes"][i] for i in r["themes"]]} for r in got["rows"]]
    assert rows == [{k: v for k, v in r.items() if k not in ("sector", "industry")} for r in financials_rows.PICKER["rows"]]
    page = build_report_html(run.run("NORD", modules=(), output="none")["results"])
    for row in financials_rows.PICKER["rows"]:
        assert row["name"] in page


def test_an_answer_asks_for_no_names(served, monkeypatch):
    monkeypatch.setattr(run, "picker_payload", lambda t: pytest.fail("the names were read"))
    assert _get()["ok"] is True


def test_the_web_sample_is_the_answer_of_the_invented_companies(served):
    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))
    assert sorted(sample) == sorted(["names", *(t.lower() for t in NAMES)])
    assert sample["names"] == _names()
    for ticker in NAMES:
        assert sample[ticker.lower()] == _get(f"?ticker={ticker}")
