"""The served files and the control lines as data for v2 Settings (``v2_parts``): every word of them stands on the page
v1 draws from the same model, and the gateway's login address stands in neither part."""
from __future__ import annotations

import html
import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from revenuechaser.module_settings import control, control_render, report, v2_parts
from revenuechaser.module_settings.tests.test_control_view import NOW, control_nd

LOGIN = "https://gateway.invalid/login"


@pytest.fixture
def view(monkeypatch) -> dict:
    monkeypatch.setattr(control, "_this_year", lambda: NOW.year)
    nd = control_nd()
    nd["builds"] = {
        "prices": {"kind": "prices", "mode": "live", "built_at": "2026-10-30T02:04:00+00:00", "files": 3130, "changed": None,
                   "audited_at": "2026-10-30T03:00:00+00:00", "audited": 50, "differs": 2, "owed": 3},
        "spine": {"kind": "spine", "mode": None, "built_at": "2026-10-28T02:04:00+00:00", "files": None,
                  "audited_at": None, "owed": 0}}
    bars = next(d for d in nd["datasets"] if d["dataset"] == "alpaca/bars")
    bars["issues"] = [{"kind": "gap", "key": "XYZW", "detail": "no bar for 2026-10-27", "found_on": "2026-10-28"}]
    bars["recent"] = [{"checked_on": "2026-10-29", "result": "loaded", "source_as_of": "2026-10-28", "added": 5600,
                       "removed": 2, "calls": 12, "note": "one session"}]
    view = control.build(nd, now=NOW, ibkr={"state": "up"})
    view["gateway"]["login"] = LOGIN
    return view


def _words(value, key: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _words(v, k)
    elif isinstance(value, list):
        for v in value:
            yield from _words(v, key)
    elif isinstance(value, str):
        yield key, value


def _tight(text: str) -> str:
    return re.sub(r"\s", "", text)


@pytest.mark.parametrize("part", [v2_parts.files_part, v2_parts.control_part])
def test_every_word_of_a_part_stands_on_v1s_page(view, part):
    page = control_render.render_data(view, "") + control_render.render_fetch(view)
    shown, source = (_tight(html.unescape(x)) for x in (re.sub(r"<[^>]*>", " ", page), page))
    # `walked` counts from the reader's clock on v1 and from the read here; `needs` and `name` are v1's attributes.
    apart = [(k, w) for k, w in _words(part(view)) if k not in ("read_at", "walked", "needs", "name", "path") and _tight(w) not in shown]
    assert not apart
    assert not [(k, w) for k, w in _words(part(view)) if k in ("needs", "name", "path") and _tight(w) not in source]


def test_the_age_of_the_folder_counts_is_taken_at_the_read(view):
    assert v2_parts.control_part(view)["walked"] == "walked 08:30, 58 h ago"


def test_the_builds_say_the_mode_the_audit_and_the_owed_keys(view):
    got = v2_parts.files_part(view)["builds"]
    assert got["live"] == "1 of 2 files built on a copy of the live one" and got["owed"] == "3 key(s) owed a rebuild"
    prices, spine = got["rows"]
    assert (prices["file"], prices["audit_found"], prices["differs"], prices["owed"]) == ("prices.duckdb", "2 differ", True, "3")
    assert (spine["mode_note"], spine["parquet"], spine["audit"], spine["owed"]) == ("no mode on record", "no manifest yet", "no round yet", None)


def test_a_build_and_its_audit_carry_amsterdam_time(view):
    """#3011: the page says Amsterdam; a build at 12:25 read "11:25". Winter time, then summer time over midnight."""
    prices = v2_parts.files_part(view)["builds"]["rows"][0]
    assert (prices["built"], prices["audit_at"]) == ("2026-10-30 03:04", "2026-10-30 04:00")
    assert control_render._when("2026-07-01T22:30:00+00:00") == "2026-07-02 00:30"
    assert control_render._when(None) == "—"


def test_a_build_step_says_each_folder_and_each_day_under_its_own_name(view):
    files = {f["name"]: f for f in v2_parts.files_part(view)["files"]}
    step = next(s for s in files["prices.duckdb"]["steps"] if s["dataset"] == "alpaca/bars")
    assert (step["raw"], step["parquet"]) == ("52 files · 29.6 MB", "52 files · 8.6 MB")
    assert (step["state"], step["checked"], step["source_as_of"], step["sources"]) == ("built", "29 Oct", "27 Oct", ["Alpaca"])


def test_a_coverage_that_was_never_measured_is_neither_met_nor_missed():
    nd = control_nd()
    nd["datasets"][0].update(coverage=None, coverage_target=0.99)
    files = v2_parts.control_part(control.build(nd, now=NOW))["files"]
    got = next(d for f in files for d in f["datasets"] if d["dataset"] == nd["datasets"][0]["dataset"])
    assert got["coverage"] == {"share": None, "target": 0.99, "text": "not measured yet · target 99%", "ok": None}


def test_a_dataset_carries_its_coverage_its_open_rows_and_its_last_runs(view):
    files = {f["name"]: f for f in v2_parts.control_part(view)["files"]}
    bars = next(d for d in files["prices.duckdb"]["datasets"] if d["dataset"] == "alpaca/bars")
    assert bars["coverage"] == {"share": 0.97, "target": 0.99, "text": "97.0% · target 99%", "ok": False}
    assert bars["open"] == 3 and bars["issues"] == [{"kind": "gap", "detail": "no bar for 2026-10-27", "key": "XYZW", "since": "28 Oct"}]
    assert bars["runs"][0]["rows"] == "+5,600 / −2"


def test_neither_part_names_the_login_address(view, monkeypatch):
    """Only that there is one: the address is read from its own route, at the press."""
    monkeypatch.setattr(report, "_needs_catalog", dict)
    monkeypatch.setattr(report, "_board_inputs", dict)
    extras = report.settings_extras({**view, "read_errors": [{"table": "ibkr", "where": "ibkr_login.collect", "error": "OSError: locked"}]})
    assert extras["control"]["gateway"] == {"state": "open", "ok": True, "words": "logged in", "login": True}
    assert extras["control"]["errors"][0]["error"] == "OSError: locked"
    assert extras["files"]["files"] and LOGIN not in json.dumps(extras)


def test_the_phones_sample_has_the_keys_the_parts_have(view):
    """The phone's parser and its pictures are held to ``parts.sample.json``: a key renamed here is renamed there."""
    def keys(value, path="") -> set[str]:
        if isinstance(value, dict):
            return set().union(*({f"{path}.{k}"} | keys(v, f"{path}.{k}") for k, v in value.items()), set())
        return set().union(*(keys(v, path) for v in value), set()) if isinstance(value, list) else set()

    bars = next(d for f in view["files"] for d in f["datasets"] if d["dataset"] == "alpaca/bars")
    bars["samples"] = [{"table": "price_bar_daily", "built": True, "notes": ["one line"], "pv": [], "columns": [{"name": "symbol", "type": "TEXT"}]}]
    view["read_errors"] = [{"table": "ibkr", "where": "ibkr_login.collect", "error": "OSError: locked"}]
    sample = json.loads((Path(__file__).parents[2] / "v2/web/src/settings/parts.sample.json").read_text("utf-8"))
    # No step of this view is built from another one; the sample has such a step.
    assert keys(sample["files"]) - {".files.steps.from.step", ".files.steps.from.dataset"} == keys(v2_parts.files_part(view))
    assert keys(sample["control"]) == keys(v2_parts.control_part(view))
