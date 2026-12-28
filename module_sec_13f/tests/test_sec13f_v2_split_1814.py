"""What the SEC 13F board writes for v2 (#1814, and the board's v2 plan of 23 Dec 2026, PR A): the head and the first
rows in the envelope, the other rows in ``ix-`` parts, one row's detail in ``rows-`` parts, a type's charts in
``type-`` parts; and which of them a v1 page load touches."""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from revenuechaser.core import ownership, v2_envelope, v2_parts, v2_widget_parts
from revenuechaser.core.html_safe import esc, plain
from revenuechaser.core.reporting_common import payload_path
from revenuechaser.module_sec_13f import report, v2_split

Q1, Q2, Q3 = "2026-03-31", "2026-06-30", "2026-09-30"


def test_fnv1a32_known_vectors():
    assert v2_split.fnv1a32("") == 0x811C9DC5
    assert v2_split.fnv1a32("a") == 0xE40C292C
    assert v2_split.fnv1a32("foobar") == 0xBF9CF968


def _cell(shares, **kw):
    return {"shares": shares, "value": shares * 10.0, "holders": 3, "new_holders": 1, "exited_holders": 0,
            "top10_pct": 90.0, "hhi": 4000.0, "buy_flow": 1.0, "sell_flow": 0.0, "complete": True, **kw}


def _board(n=5):
    """``n`` names, the last the largest, plus one that stopped a quarter early and one with no shares at all."""
    totals = {f"T{i}": {Q1: _cell(100.0 * (i + 1)), Q2: _cell(110.5 * (i + 1)), Q3: _cell(5.0, complete=False)}
              for i in range(n)}
    totals["OLD"] = {Q1: _cell(70.0)}
    totals["NIL"] = {Q1: _cell(0.0)}
    meta = {t: {"name": f"Name {t}", "sector": "Energy"} for t in totals}
    enrichment = {"T1": {"price": {Q1: 10.0, Q2: 12.0}, "split_factor": {Q1: 2.0},
                         "breaks": [{"period": Q2, "kind": "stopped", "shares": 60.0, "filer_name": "Big & Co"}]}}
    return totals, meta, enrichment


def _fields(entries):
    return [{"ticker": e["ticker"], "name": "Alpha Inc" if e["ticker"] == "T0" else e["name"], "market_cap": 5e9,
             "index": ["sp500"], "gics": ["Energy", "Oil"], "theme_ids": ["ai"]} for e in entries], None


@pytest.fixture
def out(tmp_path, monkeypatch):
    monkeypatch.setattr(report, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(report, "_kit_rows", _fields)
    return tmp_path


def _write(n=5, **kw):
    totals, meta, enrichment = _board(n)
    return report.export_sec13f_dashboard(totals, meta, enrichment, filename="sec_13f_latest.html",
                                          **{"notice": "A <b>note</b>", **kw})


def _read(path) -> dict:
    return json.loads(gzip.decompress(Path(path).read_bytes()))


def _files(html):
    payload = _read(payload_path(html))
    parts = {k: _read(p)["data"] for k, p in v2_parts.existing(html).items()}
    return payload, _read(v2_envelope.envelope_path(html))["data"], parts


# ── the rows ──

def test_every_row_is_in_the_envelope_or_in_one_index_part_in_the_boards_order(out, monkeypatch):
    monkeypatch.setattr(v2_split, "FIRST", 3)
    monkeypatch.setattr(v2_split, "INDEX_ROWS", 4)
    payload, view, parts = _files(_write(9))
    packs = [view["first"]] + [parts[f"ix-{i:03d}"] for i in range(view["parts"]["index"]["count"])]
    assert [len(p["ticker"]) for p in packs] == [3, 4, 4] and [p["start"] for p in packs] == [0, 3, 7]
    assert [t for p in packs for t in p["ticker"]] == [r[0] for r in payload["rows"]]
    assert view["row_count"] == 11 and view["empty_count"] == 1
    assert {k for k in parts if k.startswith("ix-")} == {"ix-000", "ix-001"}


def test_a_packed_cell_is_v1s_text_with_its_sort_value_and_tone(out):
    payload, view, _ = _files(_write())
    first, cols = view["first"], payload["cols"]
    assert list(first["cells"]) == [c for c in cols if c[:3] in ("sh_", "ch_") or c in report._TABLE_SNAP]
    for col, (texts, values, *tones) in first["cells"].items():
        cells = [r[3][cols.index(col)] for r in payload["rows"]]
        assert texts == [c[0] for c in cells]
        assert (tones[0] if tones else ["zero"] * len(cells)) == [c[2] for c in cells]
        for value, cell in zip(values, cells):
            assert value == (None if cell[1] is None else pytest.approx(cell[1], abs=0.5 if col[:3] != "ch_" else 1e-4))


def test_a_row_says_which_quarter_its_snapshot_is_of_and_carries_what_the_filters_read(out):
    payload, view, parts = _files(_write())
    assert view["parts"]["detail"]["cols"] == payload["cols"]        # what a detail row's cells are
    assert parts["13f-value"] == v2_widget_parts.sec_13f(payload)["13f-value"]     # the Dashboard widget's rows
    first, quarters = view["first"], [q["key"] for q in view["head"]["quarters"]]
    row = first["ticker"].index
    assert quarters[first["last"][row("T4")]] == Q2 and quarters[first["last"][row("OLD")]] == Q1
    assert first["mark"] == [row("T1")]                              # the filers that left held over 5 %
    assert first["sectors"][first["sector"][row("T0")]] == "Energy"
    assert first["gics_paths"][first["gics"][row("T0")]] == ["Energy", "Oil"]
    assert first["index"][row("T0")] == ["sp500"] and first["theme_ids"][row("T0")] == ["ai"]
    assert first["market_cap"][row("T0")] == 5_000_000_000
    assert first["filter_name"] == {str(row("T0")): "Alpha Inc"}     # v1 searches this name, and shows the other


# ── one row's detail ──

def test_the_detail_parts_hold_every_full_row_and_its_charts_numbers(out):
    totals, _, enrichment = _board()
    payload, _, parts = _files(_write())
    detail = {k: p for k, p in parts.items() if k.startswith("rows-")}
    assert len(detail) == v2_split.BUCKETS
    assert {t: r for p in detail.values() for t, r in p["rows"].items()} == {r[0]: r for r in payload["rows"]}
    series = detail[v2_split.bucket_key("T1")]["series"]["T1"]
    by_name = {t["name"]: t for t in report.build_chart_fig("T1", totals["T1"], enrichment["T1"])["data"]}
    assert series["labels"] == ["2026 Q1", "2026 Q2", "2026 Q3*"] == list(by_name["Shares"]["x"])
    assert series["shares"] == [100, 221, 5] == [round(v) for v in by_name["Shares"]["y"]]
    assert series["price"] == [10.0, 12.0, None] == list(by_name["Price"]["y"])
    assert series["value"] == list(by_name["Value ($)"]["y"]) and series["holders"] == [3, 3, 3]
    assert detail[v2_split.bucket_key("T0")]["series"]["T0"]["price"] is None


# ── the numbers the build corrected (#3167) ──

def _line(cik, period, shares, value, filed_shares, filed_value, name=None):
    return {"ticker": "T1", "period": period, "cik": cik, "filer_name": name, "how": "shares", "shares": shares,
            "value": value, "filed_shares": filed_shares, "filed_value": filed_value}


def _corrected(monkeypatch, *lines):
    """The board with these corrected lines of T1: 200 shares and $2,000 in Q1, 221 and $2,210 in Q2."""
    totals, meta, enrichment = _board()
    enrichment["T1"]["corrected"] = list(lines)
    _, head, parts = _files(report.export_sec13f_dashboard(totals, meta, enrichment, filename="sec_13f_latest.html"))
    fixed = {}
    for pack in [head["first"], *(p for k, p in parts.items() if k.startswith("ix-"))]:
        for col, rows in pack["fixed"].items():
            fixed.setdefault(col, []).extend(pack["ticker"][i] for i in rows)
    return fixed, {t: v for k, p in parts.items() if k.startswith("rows-") for t, v in p["corrected"].items()}


def test_a_total_is_marked_from_a_twentieth_of_it_on_corrected_lines(out, monkeypatch):
    at, under = _line("1", Q1, 10.0, 90.0, 9000.0, 90.0), _line("2", Q2, 11.0, 100.0, 9000.0, 100.0)
    fixed, lists = _corrected(monkeypatch, at, under)
    assert fixed == {f"sh_{Q1}": ["T1"]} and list(lists) == ["T1"]
    assert [(x["title"], x["rows"]) for x in lists["T1"]] == [
        ("Corrected lines, 2026 Q1", [["CIK 1", report._fmt_shares(9000.0), "shares", report._fmt_shares(10.0)]])]
    assert lists["T1"][0]["note"].startswith("5% of the shares rests on lines of 1 filer that the build corrected")


def test_the_value_is_marked_only_in_the_quarter_it_is_of(out, monkeypatch):
    fixed, lists = _corrected(monkeypatch, _line("1", Q1, 5.0, 1000.0, 5.0, 9e6), _line("2", Q2, 5.0, 1105.0, 5.0, 9e6))
    assert fixed == {"value": ["T1"]}                       # the row's Value is Q2's; Q1's stands in the opened row
    assert [x["title"] for x in lists["T1"]] == ["Corrected lines, 2026 Q2", "Corrected lines, 2026 Q1"]


def test_a_line_that_changed_only_an_unmarked_column_is_not_blamed(out, monkeypatch):
    """The other filer's corrected $100 is under 5 % of $2,000: neither the list nor its count of filers names it."""
    _, lists = _corrected(monkeypatch, _line("1", Q1, 10.0, 90.0, 9000.0, 90.0), _line("2", Q1, 9.0, 99.0, 9.0, 9e6))
    assert [r[0] for r in lists["T1"][0]["rows"]] == ["CIK 1"] and " of 1 filer that " in lists["T1"][0]["note"]


def test_the_list_has_both_columns_of_a_swapped_line_and_ten_filers(out, monkeypatch):
    swapped = _line("1", Q2, 100.0, 1000.0, 1000.0, 100.0, "Big & Co")
    fixed, lists = _corrected(monkeypatch, *(_line(str(i), Q2, 1.0, float(i), 900.0, float(i)) for i in range(2, 13)),
                              swapped)
    [quarter] = lists["T1"]
    assert fixed == {f"sh_{Q2}": ["T1"], "value": ["T1"]} and len(quarter["rows"]) == 11
    assert quarter["rows"][:2] == [["Big & Co", report._fmt_shares(1000.0), "shares", report._fmt_shares(100.0)],
                                   ["Big & Co", report._fmt_money(100.0), "value", report._fmt_money(1000.0)]]
    assert "rest on lines of 12 filers" in quarter["note"] and quarter["note"].endswith("The largest 10 filers are shown.")


def test_corrected_lines_that_cannot_be_read_mark_nothing(monkeypatch):
    from revenuechaser.module_sec_13f import enrich
    row = _line("1", Q1, 1.0, 1.0, 2.0, 1.0)
    monkeypatch.setattr(ownership, "sec13f_corrected", lambda tickers, start: {"T1": [row]})
    assert enrich._corrected(["T1"]) == {"T1": [row]}

    def broken(*a):
        raise OSError("no ownership store")
    monkeypatch.setattr(ownership, "sec13f_corrected", broken)
    assert enrich._corrected(["T1"]) == {}


# ── a type's charts ──

def test_a_types_part_has_the_numbers_of_v1s_three_figures(monkeypatch):
    held = [{"period": q, "ticker": t, "share": s, "type_filers": 4, "type_value": 1e9}
            for q in (Q1, Q2) for t, s in (("AAA", 60.0), ("BBB", 25.0))]
    monkeypatch.setattr(ownership, "sec13f_open_periods", lambda: {Q2})
    monkeypatch.setattr(ownership, "sec13f_type_holdings", lambda tag: held if tag == "energy" else [])
    monkeypatch.setattr(ownership, "sec13f_type_sector", lambda tag: [{"period": Q1, "sector": "Energy", "share": 7.0}])
    monkeypatch.setattr(ownership, "sec13f_type_flow", lambda tag: [
        {"period": Q1, "bought": 9.0, "sold": 4.0, "net": 5.0}])
    parts = v2_split.type_parts([{"tag": "energy", "label": "Energy", "filers": 4},
                                 {"tag": "credit", "label": "Credit", "filers": 0},
                                 {"tag": "biotech", "label": "Biotech", "filers": 9}])
    assert set(parts) == {"type-energy", "type-credit", "type-biotech"}
    part = parts["type-energy"]
    assert part["holdings"] == {"x": ["2026 Q1", "2026 Q2*"], "lines": [
        {"name": "AAA", "y": [60.0, 60.0]}, {"name": "BBB", "y": [25.0, 25.0]}, {"name": "Other", "y": [15.0, 15.0]}]}
    assert part["sectors"]["lines"] == [{"name": "Energy", "y": [7.0]}]
    assert [(t["name"], t["y"]) for t in part["flow"]["lines"]] == [("Bought", [9.0]), ("Sold", [-4.0]), ("Net", [5.0])]
    assert part["label"] == "Energy" and "4 filers" in part["note"]
    assert parts["type-credit"]["holdings"] is None and "No 13F filer" in parts["type-credit"]["note"]
    assert parts["type-biotech"]["note"] == v2_split.TYPE_UNREAD     # nine filers and no rows: the read failed


# ── the head ──

def test_every_text_of_the_head_stands_on_v1s_page(out):
    html = _write()
    page = plain(html.read_text(encoding="utf-8").replace("><", "> <"))
    head = _files(html)[1]["head"]
    raw = html.read_text(encoding="utf-8")
    assert all(esc(n) in raw for n in head["notices"]) and head["notices"][0] == "A <b>note</b>"   # v1 shows it as text
    assert "hover" not in head["legend"][0] and v2_split.HOVER in page
    for text in [head["sub"], *head["legend"][1:], *(s["text"] for s in head["status"]),
                 *(s["label"] for s in head["stats"] if s["table"]), head["help"].split(" REFRESH ")[0]]:
        assert text in page, text
    assert len(head["legend"]) == 12 and head["legend"][0].startswith("Total ownership = ")


def test_the_head_says_the_quarters_and_where_the_page_starts(out):
    head = _files(_write())[1]["head"]
    assert [(q["label"], q["arriving"]) for q in head["quarters"]] == [
        ("2026 Q1", False), ("2026 Q2", False), ("2026 Q3", True)]
    assert head["default_sort"] == f"sh_{Q2}"                        # the newest settled quarter
    assert head["defaults"] == {"filer": "1067983", "etf": "VTI", "type": "value_investor"}
    assert head["filters"]["facets"] == ["index", "mc", "gics", "theme"]
    assert "<" not in head["filters"]["explain"]["mc"].replace("min ≤ cap < max", "")
    assert "provider_health" not in head


def test_the_stamp_is_the_one_the_totals_were_read_at(out, monkeypatch):
    from revenuechaser.app import runners
    from revenuechaser.module_sec_13f import engine, enrich, store
    totals, meta, enrichment = _board()
    html = out / "sec_13f_latest.html"
    monkeypatch.setattr(runners, "SEC_13F_LATEST", html)
    monkeypatch.setattr(engine, "load_totals", lambda: totals)
    monkeypatch.setattr(engine, "load_sec13f_meta", lambda tickers: meta)
    monkeypatch.setattr(enrich, "load_inputs",               # a job that lands meanwhile moves the file on
                        lambda t, breaks: monkeypatch.setattr(store, "stored_stamp", lambda: "later") or enrichment)
    monkeypatch.setattr(store, "sync", lambda: (totals, {}, False))
    monkeypatch.setattr(store, "stored_stamp", lambda: "build-1")
    runners.run_sec_13f_latest(None)
    assert _files(html)[1]["head"]["stamp"] == v2_split.stamp_id("build-1")

    def broken():
        raise RuntimeError("board file locked")
    monkeypatch.setattr(store, "sync", broken)                       # the rows are the builder's: of no known build
    runners.run_sec_13f_latest(None)
    assert _files(html)[1]["head"]["stamp"] is None


# ── who touches v2's files ──

def _v2_files(html) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in Path(html).parent.glob("*.v2.*")}


def test_a_v1_refresh_leaves_v2s_files_until_the_new_draw_has_written_its_own(out, monkeypatch, rawstore_tmp_db):
    from revenuechaser.app import dashboard, runners
    html = _write()
    before, during = _v2_files(html), {}

    def draw(_):
        during.update(v2=_v2_files(html), page=html.exists(), rows=payload_path(html).exists())
        return _write(6)
    monkeypatch.setattr(runners, "run_sec_13f_latest", draw)
    monkeypatch.setattr(dashboard, "_module_file", lambda mod: html)
    monkeypatch.setattr(dashboard, "_sec13f_stale", lambda: False)
    monkeypatch.setitem(dashboard.app.config, "TESTING", True)
    assert dashboard.app.test_client().get("/view/module_sec_13f?refresh=1").status_code == 200
    assert during == {"v2": before, "page": False, "rows": False} and len(before) > 1000
    assert _files(html)[1]["row_count"] == 8


def test_a_v2_build_that_fails_costs_v1_nothing_and_v2_keeps_its_files(out, monkeypatch):
    html = _write()
    before = _v2_files(html)

    def broken(types):
        raise ValueError("bad figure")
    monkeypatch.setattr(v2_split, "type_parts", broken)
    assert _write(6) == html
    assert _v2_files(html) == before and len(_read(payload_path(html))["rows"]) == 8
    assert "v2 keeps its older 13F rows" in html.read_text(encoding="utf-8")


def test_the_job_and_a_page_load_never_draw_at_once(monkeypatch):
    from revenuechaser.app import dashboard, jobs, runners
    drawn = []
    monkeypatch.setattr(runners, "_build_sec13f", lambda uw: drawn.append(dashboard._sec13f_rerender_in_background()))
    runners.build_sec13f()
    assert drawn == [False]                                          # the page load starts none beside the job
    with dashboard._SEC13F_RERENDER, pytest.raises(jobs.JobMessage, match="drawing the 13F board already"):
        runners.build_sec13f()
    assert len(drawn) == 1 and not dashboard._SEC13F_RERENDER.locked()


# ── v2's own routes ──

def test_the_filer_route_for_v2_gives_the_figures_numbers(monkeypatch):
    from revenuechaser.app import dashboard
    rows = [{"cik": "7", "period": q, "ticker": "AAA", "rank": 1, "weight": w, "value": 1e9, "shares": 5.0}
            for q, w in ((Q1, 40.0), (Q2, 55.0))]
    data = {"holdings": rows, "style": {"filer_name": "Seven"}, "tags": ["energy"]}
    monkeypatch.setattr(ownership, "sec13f_filer", lambda cik: data if cik == "7" else
                        {"holdings": [], "style": None, "tags": []})
    monkeypatch.setattr(ownership, "sec13f_open_periods", lambda: set())
    client = dashboard.app.test_client()
    v1, v2 = (client.get(f"/api/sec_13f/{p}filers/7?quarters=all").get_json() for p in ("", "v2/"))
    assert v2.pop("series") == {"x": ["2026 Q1", "2026 Q2"], "lines": [
        {"name": "AAA", "y": [40.0, 55.0]}, {"name": "Other", "y": [60.0, 45.0]}]}
    v1.pop("fig")
    assert v2 == v1 and v2["name"] == "Seven"
    assert client.get("/api/sec_13f/v2/filers/abc").status_code == 400
    assert client.get("/api/sec_13f/v2/filers/42").status_code == 404


def test_the_state_route_says_whether_the_rows_are_the_live_ones(monkeypatch):
    from revenuechaser.app import dashboard
    from revenuechaser.module_sec_13f import store
    client = dashboard.app.test_client()
    monkeypatch.setattr(store, "source_stamp", lambda: "12:34:2026-12-23")
    body = client.get("/api/sec_13f/v2/state").get_json()
    assert body == {"ok": True, "stamp": v2_split.stamp_id("12:34:2026-12-23"), "drawing": False}
    assert body["stamp"] != v2_split.stamp_id("12:35:2026-12-23") and "2026" not in body["stamp"]
    monkeypatch.setattr(store, "source_stamp", lambda: None)
    with dashboard._SEC13F_RERENDER:
        assert client.get("/api/sec_13f/v2/state").get_json() == {"ok": True, "stamp": None, "drawing": True}
