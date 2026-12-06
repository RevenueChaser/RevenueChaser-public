"""The Welcome board's v2 widget parts (#1820): the breadth part, its size, and the envelope that indexes it."""
from __future__ import annotations

import gzip
import json
from datetime import date, timedelta

from revenuechaser.core import rawstore
from revenuechaser.core import reporting_common as rc
from revenuechaser.core import v2_envelope as env
from revenuechaser.core import v2_parts
from revenuechaser.module_welcome import build as wb
from revenuechaser.module_welcome import widgets


def _rows(n=25):
    start = date(2026, 11, 2)
    return [{"session_date": start + timedelta(days=i), "universe": 5325, "names": 5310 - i, "advancers": 2000 + i,
             "decliners": 3000 - i, "above_50d": 1900 + i, "above_50d_of": 5264, "near_high": 500 + i,
             "near_high_of": 4980, "run_id": "r", "run_at": 1.0} for i in range(n)]


def test_no_stored_breadth_is_no_part():
    assert widgets.breadth_part([]) is None
    assert widgets.parts() == {}


def test_the_breadth_part_is_the_newest_session_with_a_line_of_the_stored_ones():
    rawstore.write_rows(wb.BREADTH, _rows())
    part = widgets.parts()[widgets.BREADTH]
    assert part["as_of"] == "2026-11-26"
    assert (part["names"], part["universe"]) == (5286, 5325)
    assert part["pct_above_50d"] == round(100 * 1924 / 5264, 1)
    assert len(part["line"]["session_date"]) == wb.SPARK_DAYS == len(part["line"]["ad_net"])
    assert part["line"]["session_date"][0] < part["line"]["session_date"][-1]       # oldest first


def test_a_zero_denominator_is_no_percentage():
    row = {**_rows(1)[0], "above_50d_of": 0, "above_50d": 0}
    assert widgets.breadth_part([row])["pct_above_50d"] is None


def test_the_written_part_is_under_the_widget_line_and_the_envelope_indexes_it(tmp_path):
    rawstore.write_rows(wb.BREADTH, _rows())
    parts = widgets.parts()
    html = tmp_path / "welcome_latest.html"
    rc.write_board(html, "<html></html>", widgets.payload(parts, "2026-11-26T22:00:00Z"), board="module_welcome",
                   asof="2026-11-26", extras=parts)
    raw = v2_parts.part_path(html, widgets.BREADTH).read_bytes()
    assert env.part_verdict(widgets.BREADTH, len(raw)) == env.OK
    envelope = json.loads(gzip.decompress(env.envelope_path(html).read_bytes()))
    assert envelope["board"] == "module_welcome"
    assert envelope["data"]["parts"] == {widgets.BREADTH: "2026-11-26"}
