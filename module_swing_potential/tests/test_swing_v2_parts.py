"""What Swing writes for v2 (``v2_split``, ``v2_layout``): the head part, the default view with its rule parts, the
layout; and that v1's payload file keeps every key."""
from __future__ import annotations

import copy
import gzip
import html as _html
import json
from pathlib import Path
from random import Random

from revenuechaser.app import runners
from revenuechaser.core import price_hygiene, reporting_common, v2_envelope
from revenuechaser.module_swing_potential import pipeline, report, v2_layout, v2_split

RULES = [{"id": "above_150", "passed": True, "actual": 1.5}, {"id": "rs_rating", "passed": None, "actual": None}]


def _row(ticker: str) -> dict:
    gate = {"passed": True, "score": "7/8", "rules": RULES}
    return {"ticker": ticker, "price": 40.42, "gates": {k: dict(gate) for k in ("minervini", "direction")}}


def _payload() -> dict:
    return {"candidates": [{"ticker": "AAA"}], "data_as_of": "2026-12-08", "selection_version": "6",
            "universe_total": 5423, "passing": {"minervini": 525}, "avg_quality": 81.51,
            "summary": {"regime": "RISK-OFF", "spy_price": 724.36, "spy_sma200": 732.84}}


def test_view_and_parts_hold_every_row_exactly_once():
    data = {"rows": [_row(f"T{i}") for i in range(v2_split.ROWS_A_PART + 1)]}
    before = copy.deepcopy(data)
    view, parts = v2_split.split(data)
    assert data == before, "the payload file's rows are never changed"
    assert sorted(parts) == ["swing-gates-000", "swing-gates-001"]
    assert [len(p["tickers"]) for p in parts.values()] == [v2_split.ROWS_A_PART, 1]
    assert view["rows"][-1]["gates"]["minervini"] == {"passed": True, "score": "7/8"}
    rebuilt = []
    for row in view["rows"]:
        row = dict(row)
        rules = parts[row.pop("gates_part")]["tickers"][row["ticker"]]
        rebuilt.append({**row, "gates": {k: {**g, "rules": rules[k]} for k, g in row["gates"].items()}})
    assert rebuilt == data["rows"]


def test_no_rows_give_no_view_and_no_part():
    assert v2_split.split(None) == (None, {})
    assert v2_split.split(None, [_row("AAA")]) == (None, {})


def test_the_reclaims_join_the_view_and_the_parts_hold_each_name_once():
    data = {"rows": [_row(f"T{i}") for i in range(v2_split.ROWS_A_PART)]}
    both, new = {**_row("T3"), "sma50": 39.5}, {**_row("NEW"), "sma50": 40.0, "sector": "Energy", "industry": "Coal"}
    reclaims = [both, new]
    before = copy.deepcopy(reclaims)
    view, parts = v2_split.split(data, reclaims)
    assert reclaims == before, "the stored payload is never changed"
    assert view["rows"] == v2_split.split(data)[0]["rows"], "the setups are as without the list"
    assert [(r["ticker"], r["gates_part"], r["sma50"]) for r in view["reclaims"]] == [
        ("T3", "swing-gates-000", 39.5), ("NEW", "swing-gates-001", 40.0)]
    assert list(parts["swing-gates-001"]["tickers"]) == ["NEW"]
    assert "rules" not in view["reclaims"][1]["gates"]["minervini"]
    assert view["reclaims"][1]["gics"] and view["reclaims"][1]["theme_ids"] == []    # the rail's fields, as the rows'
    assert "reclaims" not in v2_split.split(data)[0]                                 # a Fetch from before the list
    assert v2_split.split(data, [])[0]["reclaims"] == []


def test_a_thousand_real_shaped_rows_stay_under_the_part_line():
    """Four gates with 8, 5, 7 and 2 rules; random figures at full precision, so gzip finds as little as in a scan."""
    random = Random(1)

    def rules(i, n):
        return [{"id": f"rule_{k}", "passed": (i + k) % 3 != 0, "actual": random.random() * 300}
                for k in range(n)]
    data = {"rows": [{"ticker": f"T{i}", "gates": {
        g: {"passed": True, "score": f"{n}/{n}", "rules": rules(i, n)}
        for g, n in (("minervini", 8), ("weinstein", 5), ("qullamaggie", 7), ("direction", 2))}} for i in range(1000)]}
    _, parts = v2_split.split(data)
    assert len(parts) == 7
    for key, part in parts.items():
        size = len(gzip.compress(json.dumps(part, separators=(",", ":")).encode()))
        assert v2_envelope.part_verdict(key, size) == v2_envelope.OK, (key, size)


def test_the_head_carries_what_v1_shows_outside_the_rows(monkeypatch):
    monkeypatch.setattr(report, "_theme_catalog", lambda: {"ai": "AI"})
    spine = {"built_at": "2026-12-23 04:10 UTC", "source_as_of": "2026-12-22"}
    monkeypatch.setattr(v2_split._universe, "spine_provenance", lambda: spine)
    monkeypatch.setattr(v2_split._universe, "has_market_caps", lambda: True)
    payload = {**_payload(), "reclaims": [_row("NEW")]}
    head = v2_split.head_part(payload)["swing-head"]
    assert "candidates" not in head and "reclaims" not in head
    assert (head["universe_total"], head["avg_quality"], head["passing"]) == (5423, 81.51, {"minervini": 525})
    assert (head["regime"], head["data_as_of"]) == ("RISK-OFF", "2026-12-08")     # the Welcome tile's keys
    assert (head["filters"]["board"], head["filters"]["themes"]) == ("swing", {"ai": "AI"})
    assert head["gate_spec"] == report._gate_spec(report._run_settings(payload))
    assert head["scan_line"] == ""                      # this run carries no funnel; v1 prints no line either
    assert head["price_flags"] == price_hygiene.LABELS
    assert head["universe_spine"] == {**spine, "market_caps": True}
    json.dumps(head, allow_nan=False)


def test_the_methodology_is_the_pages_own_table():
    payload = _payload()
    page = report.render_swing_dashboard(payload)
    rows = v2_split.head_part(payload)["swing-head"]["methodology"]
    assert [r["screener"] for r in rows] == ["Minervini Trend", "Weinstein Stage", "Qullamaggie", "Quality",
                                             "Direction", "Levels"]
    assert not any("&amp;" in r["criteria"] or "&gt;" in r["criteria"] for r in rows)
    # the whole table, spaces included: v1's page keeps every byte
    table = "        <tr><th>Screener</th><th>Criteria</th><th>Scoring</th></tr>\n" + "".join(
        f"        <tr><td><b>{r['screener']}</b></td>\n"
        f"          <td>{_html.escape(r['criteria'], quote=False)}</td>\n"
        f"          <td>{_html.escape(r['scoring'], quote=False)}</td></tr>\n" for r in rows) + "      </table>\n"
    assert table in page
    # two rows as v1 wrote them before the text moved into `report.methodology`, so a changed word is seen
    for old in ("""        <tr><td><b>Minervini Trend</b></td>
          <td>Price above 150 &amp; 200-day MA · 150&gt;200-day MA · 200-day MA rising · 50&gt;150-day MA · """
                """price above 50-day MA · ≥30% above 52-week low · within 25% of 52-week high · RS rating ≥ 70 (a """
                """percentile, among the names scanned, of the 12-month return vs SPY)</td>
          <td>7/7 price rules required; RS rating ≥ 70 ranks, does not decide</td></tr>
""", """        <tr><td><b>Direction</b></td>
          <td>Direction (required): 50-day MA ≥ 200-day MA and 3-month return ≥ 0; for a Minervini pass the """
                """first half is already implied (50 &gt; 150 &gt; 200-day MA), so there only the 3-month return """
                """adds a test</td>
          <td>Every card must pass</td></tr>
"""):
        assert old in page


def test_the_layout_is_one_table_over_the_rows():
    lay = v2_layout.layout()
    [panel] = lay["panels"]
    body = panel["body"]
    assert (lay["head"], body["rowsFrom"], body["detail"], body["rows"]) == ("swing-head", "rows",
                                                                           {"part": "swing-gates"}, [])
    assert [c["key"] for c in body["columns"]] == ["ticker", "quality", "price", "change_1m", "market_cap",
                                                   "rs_rating", "levels", "rr", "minervini", "weinstein",
                                                   "qullamaggie"]


def test_the_reclaim_tab_is_drawn_only_when_the_run_carries_the_list():
    setups, tab = v2_layout.layout(reclaims=True)["panels"]
    assert [setups] == v2_layout.layout()["panels"]
    assert (tab["title"], tab["body"]["rowsFrom"]) == ("Reclaim", "reclaims")
    assert tab["body"]["detail"] == {"part": "swing-gates"}
    assert [c["key"] for c in tab["body"]["columns"]] == [
        "ticker", "price", "sma50", "above_sma50", "below_sessions", "change_1m", "market_cap", "rs_rating",
        "minervini", "weinstein", "qullamaggie"]


def test_the_clients_sample_is_the_panel_the_job_writes():
    """The web's and the phone's tests draw the Reclaim tab from this file, so its panel is this one, key by key."""
    sample = Path(__file__).parents[2] / "v2" / "web" / "src" / "screener" / "swing.sample.json"
    assert json.loads(sample.read_text(encoding="utf-8"))["reclaim"]["panel"] == v2_layout.RECLAIM_PANEL


def test_the_runner_writes_the_list_for_v2_only(monkeypatch):
    seen, data = {}, {"rows": [_row("AAA")]}
    monkeypatch.setattr(pipeline, "run_scan", lambda *a, **k: {**_payload(), "reclaims": [_row("NEW")]})
    monkeypatch.setattr(pipeline, "save_payload", lambda *a, **k: None)
    monkeypatch.setattr(report, "render_swing_board", lambda payload: ("<html/>", data))
    monkeypatch.setattr(runners, "_price_parts", dict)
    monkeypatch.setattr(runners, "_end_empty_fetch", lambda *a, **k: None)
    monkeypatch.setattr(reporting_common, "write_board",
                        lambda path, html, payload, **kw: seen.update(payload=payload, **kw))
    runners.run_swing(None, no_fetch=True)
    assert seen["payload"] == {"rows": [_row("AAA")]}
    assert [r["ticker"] for r in seen["envelope_data"]["reclaims"]] == ["NEW"]
    assert [p["id"] for p in seen["layout"]["panels"]] == ["setups", "reclaim"]


def test_the_runner_writes_the_payload_whole_and_the_envelope_as_the_view(monkeypatch):
    seen, data = {}, {"rows": [_row("AAA")]}
    monkeypatch.setattr(pipeline, "run_scan", lambda *a, **k: _payload())
    monkeypatch.setattr(pipeline, "save_payload", lambda *a, **k: None)
    monkeypatch.setattr(report, "render_swing_board", lambda payload: ("<html/>", data))
    monkeypatch.setattr(runners, "_price_parts", lambda: {"close-aaa": {"t": [], "c": []}})
    monkeypatch.setattr(runners, "_end_empty_fetch", lambda *a, **k: None)
    monkeypatch.setattr(reporting_common, "write_board",
                        lambda path, html, payload, **kw: seen.update(payload=payload, **kw))
    runners.run_swing(None, no_fetch=True)
    assert seen["payload"] is data
    assert seen["envelope_data"]["rows"][0]["gates_part"] == "swing-gates-000"
    assert seen["layout"]["title"] == "Swing Potential"
    assert "reclaims" not in seen["envelope_data"] and len(seen["layout"]["panels"]) == 1
    assert {"close-aaa", "swing-head", "swing-gates-000", "swing-top"} <= set(seen["extras"])
    assert "module_swing_potential" in v2_envelope.DEFAULT_VIEW_BOARDS
