"""What the Co-movement board writes for v2: ``head`` beside the packed rows, the envelope that only a dashboard job
writes, and one part per control setting (the board's v2 plan of 23 Dec 2026, PR A)."""
from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

import pytest

from revenuechaser.app import dashboard, jobs, runners
from revenuechaser.core import reporting_common as rc
from revenuechaser.core import v2_envelope, v2_parts
from revenuechaser.core.html_safe import plain
from revenuechaser.core.tests.panel_client import panel_test_client
from revenuechaser.module_comovement import engine, report, v2_split
from revenuechaser.module_comovement.tests.test_page_pack_379 import _payload
from revenuechaser.v2 import validate

SCHEMA = Path(__file__).resolve().parents[2] / "v2" / "schemas" / "module_comovement.schema.json"
STEPS = [
    {"key": "universe", "label": "Scanned universe", "count": 7000, "kind": "start"},
    {"key": "short", "label": "Listed recently", "count": 9, "kind": "drop", "by_design": True},
    {"key": "gap", "label": "Missing price bars", "count": 4, "kind": "drop", "fix": {"label": "Fetch"}},
    {"key": "n", "label": "Names a source lost", "count": 3, "kind": "note",
     "link": {"tab": "module_settings", "anchor": "x", "label": "Settings"}},
    {"key": "end", "label": "Clustered", "count": 6984, "kind": "result"},
]
SHORT = {"window": 21, "horizon": 1, "horizon_locked": True, "short_window_note": "21 sessions only",
         "oos_note": "not run under 6 months"}
RUNS = [
    {}, {"funnel_steps": STEPS, "oos_start": "2026-06-20", "n_factors": 12}, SHORT,
    {"benchmark": "off", "benchmark_applied": False}, {"benchmark_status": "stale", "window_end": "2026-09-15"},
    {"benchmark_status": "fallback:SPX", "verdicts_from": "2026-09-01", "view": "all"},
    {"benchmark": "dia", "benchmark_applied": False, "benchmark_status": "short"},
]


def _run(**over) -> dict:
    return {**_payload(), "source": {"floor_mc": 0, "period": "2y"},
            "funnel": {"scanned_total": 7000, "classification_total": 6000, "out_of_view": 900, "floor_total": 6000,
                       "clustered": 4}, **over}


def _read(path) -> dict:
    return json.loads(gzip.decompress(Path(path).read_bytes()))


def _texts(head: dict) -> list[str]:
    out = [head["sync_text"], head["sub"], head["limits"], head["help"], head["oos_info"], *head["alerts"]]
    out += [t for block in head["about"] for t in (block["title"], block["text"]) if t]
    out += [row["label"] for block in head["about"] for row in block.get("funnel", ())]
    for control in head["controls"]:
        out += [control["label"], control["info"], *([control["now"]] if control["now"] else [])]
        out += [t for o in control.get("options", ()) for t in (o["label"], o["hint"]) if t]
    return out


@pytest.mark.parametrize("over", RUNS)
def test_every_text_of_head_stands_on_v1s_page(over):
    payload = _run(**over)
    page = plain(report.render_comovement_board(payload)[0])
    head = v2_split.head(payload)
    for text in _texts(head):
        assert text in page, text
        assert not re.search(r"</?[a-z]+[ >]|&(amp|lt|gt|quot|#)", text), text


def test_no_sentence_asks_for_a_fetch_press():
    """v2 has no Fetch button for this board: the timer runs it (``core/automations.py``, "comovement")."""
    heads = [v2_split.head(_run(**over)) for over in RUNS]
    said = [t for head in heads for t in [*_texts(head), head["empty_text"]]]
    assert any("The next Fetch recomputes them." in t for t in said)
    assert not [t for t in said if re.search(r"\brun Fetch\b", t, re.IGNORECASE)]


def test_a_bare_less_than_sign_is_text_not_a_tag():
    """The board's own help says "(BH q < 0.01). The label shows ... <b>": the rest of the sentence must survive."""
    assert plain("a <b>q</b> < 0.01 &amp; <i class='x'>r</i>  > 2") == "a q < 0.01 & r > 2"
    [group] = [b["text"] for b in v2_split.head(_run())["about"] if b["key"] == "group"]
    assert "(BH q < 0.01). The label shows that share" in group


def test_head_names_the_setting_and_its_options():
    head = v2_split.head(_run(**SHORT, benchmark="qqq", view="etf"))
    assert head["setting"] == {"view": "etf", "benchmark": "qqq", "horizon": 1, "window": 21}
    assert head["short_window"] == 126                    # under it the page asks for one-day returns only
    options = {c["key"]: c.get("options") for c in head["controls"]}
    assert list(options) == ["view", "market", "horizon", "window", "cut", "find"]
    assert options["cut"] is None and options["find"] is None
    assert [(o["value"], o["disabled"]) for o in options["horizon"]] == [
        ("1", False), ("3", True), ("5", True), ("10", True)]
    assert head["lock_reason"] == options["horizon"][1]["title"] == report._LOCK_REASON
    assert options["window"][0] == {"value": "21", "label": "1m", "hint": None, "title": "21 trading sessions",
                                    "disabled": False}
    assert head["cuts"] == ["4", "20"] and head["cut_words"] == ["Coarse", "Medium"]


def test_head_keeps_the_funnel_and_a_notes_link():
    head = v2_split.head(_run(funnel_steps=STEPS))
    assert head["funnel_line"] == [{"label": "Scanned universe", "n": 7000, "after": "all market caps"},
                                   {"label": "stocks", "n": 5100, "after": None},
                                   {"label": "clustered", "n": 4, "after": None}]
    [funnel] = [b["funnel"] for b in head["about"] if b["key"] == "funnel"]
    assert [(r["kind"], r["n"]) for r in funnel] == [("step", 7000), ("minus", -9), ("minus", -4), ("note", 3),
                                                     ("total", 6984)]
    assert funnel[1]["label"] == "Listed recently (by design)"
    assert funnel[3]["link"]["tab"] == "module_settings" and "link" not in funnel[4]


def test_the_view_is_the_payload_files_rows_plus_head():
    payload = _run()
    data = report.render_comovement_board(payload)[1]
    view = v2_split.view(payload, data)
    assert {k: v for k, v in view.items() if k != "head"} == data
    assert view["head"]["filters"] == report._facts(payload)["meta"]
    part = v2_split.view(payload, data, filters=False)
    assert "filters" not in part["head"]
    assert part["head"] == {k: v for k, v in view["head"].items() if k != "filters"}


def test_a_setting_that_clusters_nothing_has_no_rows_and_says_why():
    payload = _run(clusters={}, cuts=[], eligible=0)
    view = v2_split.view(payload, report.render_comovement_board(payload)[1])
    assert view["members"] == view["names"] == [] and view["groups"] == {}
    assert view["head"]["empty_text"] in plain(report.render_comovement_board(payload)[0])


# ── who writes v2's files ──
@pytest.fixture
def out(tmp_path, monkeypatch):
    monkeypatch.setattr(runners, "COMOVEMENT_LATEST", tmp_path / "comovement_latest.html")
    monkeypatch.setattr(runners, "COMOVEMENT_JSON", tmp_path / "comovement" / "comovement_latest.json")
    asked = []

    def run(**kw):
        asked.append(kw)
        benchmark, window = kw.get("benchmark") or "spy", kw.get("window") or 252
        return _run(benchmark=benchmark, benchmark_applied=benchmark != "off", window=window,
                    horizon=kw.get("horizon") or 1, view=kw.get("view") or "stock")

    monkeypatch.setattr(engine, "run", run)
    return runners.COMOVEMENT_LATEST, asked


def _v2_files(html) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in Path(html).parent.glob("*.v2.*")}


def test_a_job_writes_the_view_as_its_envelope(out):
    html, _ = out
    runners.run_comovement(None, no_fetch=True)
    envelope = _read(v2_envelope.envelope_path(html))
    assert envelope["data"]["head"]["setting"]["benchmark"] == "spy"
    assert validate.errors(envelope, json.loads(SCHEMA.read_text(encoding="utf-8"))) == []
    assert _read(rc.payload_path(html)) == {k: v for k, v in envelope["data"].items() if k != "head"}
    assert "module_comovement" in v2_envelope.DEFAULT_VIEW_BOARDS
    assert set(v2_parts.existing(html)) == {"comove-top"}


def test_a_run_that_clusters_nothing_still_gives_v2_its_reason_and_controls(out, monkeypatch):
    html, _ = out
    runners.run_comovement(None, no_fetch=True)
    monkeypatch.setattr(engine, "run", lambda **kw: _run(clusters={}, cuts=[], eligible=0))
    runners.run_comovement(None, no_fetch=True)
    envelope = _read(v2_envelope.envelope_path(html))
    assert envelope["data"]["groups"] == {} and envelope["data"]["head"]["empty_text"]
    assert [c["key"] for c in envelope["data"]["head"]["controls"]]
    assert not rc.payload_path(html).exists() and v2_parts.existing(html) == {}       # as v1's empty page needs it
    monkeypatch.setattr(engine, "run", lambda **kw: _run(window=126))
    runners.run_comovement_variant(None, view="stock", benchmark="spy", horizon=1, window=126)
    assert _read(v2_parts.part_path(html, "co-v-stock-spy-1-126"))["data"]["groups"]


@pytest.mark.parametrize("query", ["?refresh=1&benchmark=qqq&window=126", "?refresh=1", ""])
def test_a_v1_page_load_leaves_v2s_files_alone(out, monkeypatch, query, rawstore_tmp_db):
    """F1: v1's controls re-cluster on a GET, which used to rewrite the envelope v2 reads at the setting v1 viewed."""
    html, asked = out
    monkeypatch.setattr(dashboard, "_module_file", lambda mod: html)
    monkeypatch.setattr(dashboard, "_universe_loading", lambda mod: False)
    runners.run_comovement(None, no_fetch=True)
    before = _v2_files(html)
    if not query:
        html.unlink()                                              # the self-heal of a missing page
    dashboard.app.config["TESTING"] = True
    assert dashboard.app.test_client().get(f"/view/module_comovement{query}").status_code == 200
    assert len(asked) == 2 and len(before) == 2
    assert _v2_files(html) == before
    assert rc.payload_path(html).exists() and html.exists()        # v1's own page and rows are written as before


def test_a_setting_is_one_part_of_the_boards_run(out):
    html, asked = out
    runners.run_comovement(None, no_fetch=True)
    before, page = _v2_files(html), html.read_bytes()
    assert runners.run_comovement_variant(None, view="all", benchmark="qqq", horizon=5, window=126) == {
        "counts": {"names": 4}}
    assert asked[-1] == {"no_fetch": True, "horizon": 5, "benchmark": "qqq", "window": 126, "view": "all"}
    path = v2_parts.part_path(html, "co-v-all-qqq-5-126")
    part, envelope = _read(path), _read(v2_envelope.envelope_path(html))
    assert part["run_id"] == envelope["run_id"] and part["part"] == "co-v-all-qqq-5-126"
    assert part["data"]["head"]["setting"] == {"view": "all", "benchmark": "qqq", "horizon": 5, "window": 126}
    assert "filters" not in part["data"]["head"]
    assert html.read_bytes() == page
    assert {k: v for k, v in _v2_files(html).items() if k != path.name} == before
    runners.run_comovement(None, no_fetch=True)                    # the board's next run removes it
    assert not path.exists()


def test_a_run_on_a_day_without_a_session_is_dated_by_its_prices(out, monkeypatch):
    """#3024: run on Saturday 26 Dec 2026 over the prices of the 24th, the board said its data was of the 26th."""
    html, _ = out
    ran = "2026-12-26T11:48:30.437020+00:00"
    monkeypatch.setattr(engine, "run", lambda **kw: _run(as_of=ran, generated_at=ran, prices_through="2026-12-24"))
    runners.run_comovement(None, no_fetch=True)
    runners.run_comovement_variant(None, view="all", benchmark="qqq", horizon=5, window=126)
    files = [_read(p) for p in (v2_envelope.envelope_path(html), v2_parts.part_path(html, "comove-top"),
                                v2_parts.part_path(html, "co-v-all-qqq-5-126"))]
    assert [f["data_asof"] for f in files] == ["2026-12-24"] * 3


def test_a_setting_on_newer_prices_says_its_own_day(out, monkeypatch):
    """The prices build can add a session between the board's Fetch and a press."""
    html, _ = out
    runners.run_comovement(None, no_fetch=True)
    newer = _run(as_of="2026-09-18T01:00:00+00:00", prices_through="2026-09-18")
    monkeypatch.setattr(engine, "run", lambda **kw: newer)
    runners.run_comovement_variant(None, view="stock", benchmark="spy", horizon=1, window=126)
    part, envelope = (_read(p) for p in (v2_parts.part_path(html, "co-v-stock-spy-1-126"),
                                         v2_envelope.envelope_path(html)))
    assert part["data"]["head"]["prices_through"] == "2026-09-18"
    assert envelope["data"]["head"]["prices_through"] == "2026-09-17"
    assert part["run_id"] == envelope["run_id"]
    assert (part["data_asof"], envelope["data_asof"]) == ("2026-09-18", "2026-09-17")


@pytest.mark.parametrize("over", [{}, {"benchmark": "off", "benchmark_applied": False}, {"clusters": {}, "cuts": []}])
def test_the_rows_without_the_page_are_the_pages_rows(over):
    payload = _run(**over)
    assert report.board_data(payload) == report.render_comovement_board(payload)[1]


def test_a_setting_needs_a_run_to_belong_to(out):
    with pytest.raises(RuntimeError, match="no run yet"):
        runners.run_comovement_variant(None, view="stock", benchmark="spy", horizon=1, window=126)
    assert out[1] == []                                            # nothing was clustered for it


def test_a_whole_view_part_has_the_envelopes_lines():
    key = v2_split.part_key("stock", "spy", 10, 378)
    v2_parts.check_key(key)
    assert v2_envelope.part_verdict(key, 200_000) == v2_envelope.OK
    assert v2_envelope.part_verdict(key, 300_001) == v2_envelope.WARN
    assert v2_envelope.part_verdict("comove-top", 200_000) == v2_envelope.WARN


# ── the two presses ──
@pytest.fixture
def client(monkeypatch, rawstore_tmp_db):
    sent = []
    monkeypatch.setattr(dashboard, "_submit", lambda module, params: sent.append((module, params)) or ("", 202))
    monkeypatch.setattr(jobs, "_JOBS", {})
    dashboard.app.config["TESTING"] = True
    return panel_test_client(dashboard.app), sent


def test_the_presses_submit_a_store_only_run_and_one_setting(client):
    c, sent = client
    assert c.post("/run/module_comovement/refresh", data={"no_fetch": "", "x": "1"}).status_code == 202
    assert c.post("/run/module_comovement/variant/etf/off/1/42").status_code == 202
    assert sent == [("module_comovement", {"no_fetch": True}),
                    ("comovement_variant", {"view": "etf", "benchmark": "off", "horizon": 1, "window": 42})]
    assert jobs._RUNNERS["comovement_variant"] is runners.run_comovement_variant
    assert jobs._REQUIRES_UW["comovement_variant"] is False


@pytest.mark.parametrize("path, why", [
    ("bonds/spy/1/252", "bad universe"), ("stock/vix/1/252", "bad market"), ("stock/spy/2/252", "bad horizon"),
    ("stock/spy/1/100", "bad window"), ("stock/spy/5/42", report._LOCK_REASON)])
def test_a_setting_the_board_does_not_have_is_refused(client, path, why):
    c, sent = client
    r = c.post(f"/run/module_comovement/variant/{path}")
    assert (r.status_code, r.get_json()["error"], sent) == (400, why, [])


@pytest.mark.parametrize("module", ["module_comovement", "comovement_recompute", "comovement_variant"])
@pytest.mark.parametrize("status", ["queued", "running"])
def test_a_press_waits_for_the_boards_running_job(client, module, status):
    c, sent = client
    jobs._JOBS["job-9"] = {"id": "job-9", "module": module, "status": status}
    for path in ("refresh", "variant/stock/spy/1/126"):
        r = c.post(f"/run/module_comovement/{path}")
        assert (r.status_code, r.get_json()["job_id"]) == (409, "job-9")
    jobs._JOBS["job-9"]["status"] = "done"
    assert c.post("/run/module_comovement/refresh").status_code == 202 and len(sent) == 1
