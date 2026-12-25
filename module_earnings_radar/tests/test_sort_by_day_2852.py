"""A press on Date/Time or Trade by sorts the names by day (#2852): v1's own ``sortColumn``, run under node on invented rows."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from revenuechaser.core.tests.board_js import function_source, inline_scripts
from revenuechaser.module_earnings_radar.tests import radar_rows

ROWS = """
var rows = %s.map(function (v, i) {
  return {getAttribute: function (k) { return k === 'data-idx' ? String(i) : v; }, v: v};
});
var shown = rows.slice();
var tbody = {querySelectorAll: function () { return shown.slice(); }, closest: function () { return table; },
             appendChild: function (r) { shown.splice(shown.indexOf(r), 1); shown.push(r); }};
var table = {querySelector: function () { return tbody; }, querySelectorAll: function () { return []; }};
var th = {closest: function () { return table; }, setAttribute: function () {}};
function closeDetail() {}
var SORT_STATE = {}, got = [];
for (var n = 0; n < 3; n++) { sortColumn('x', th); got.push(shown.map(function (r) { return r.v; })); }
console.log(JSON.stringify(got));
"""


def test_a_day_sorts_as_a_day_and_a_number_as_a_number(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("node not on PATH")
    script = next(s for s in inline_scripts(radar_rows.write_page(tmp_path / "page.html", radar_rows.cards()[:1])) if "function sortColumn" in s)
    code = "\n".join(function_source(script, name) for name in ("sortColumn", "sortValue") if f"function {name}(" in script)

    def presses(values):
        path = tmp_path / "sort.js"
        path.write_text(code + ROWS % json.dumps(values), encoding="utf-8")
        out = subprocess.run(["node", str(path)], capture_output=True, text=True, encoding="utf-8")
        assert out.returncode == 0, out.stderr[-2000:]
        return json.loads(out.stdout)

    days = ["2026-12-16", None, "2026-12-24", "2026-12-09"]
    assert presses(days) == [["2026-12-24", "2026-12-16", "2026-12-09", None], ["2026-12-09", "2026-12-16", "2026-12-24", None], days]
    numbers = ["9.5", "-10", "", "100", "1200000.0"]
    assert presses(numbers) == [["1200000.0", "100", "9.5", "-10", ""], ["-10", "9.5", "100", "1200000.0", ""], numbers]
