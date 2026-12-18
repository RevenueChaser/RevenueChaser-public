"""The SPX position map escapes its context values (G15, #175).

``render_html`` used to run Jinja with ``autoescape=False``, so a provider string in the
snapshot (``ticker``, ``source``, a candle source) reached the page as markup. HTML now
renders with autoescape on; the three Plotly fragments are the only trusted markup and
are marked ``Markup`` in ``render_html``. The Markdown template stays unescaped (it is
not HTML).

``golden/position_map.base.md`` is the pre-change renderer's Markdown for ``make_snapshot()``, compared byte for
byte. The HTML golden went stale and unread (no help block) and was removed (#2248 xs3-37-I1): the HTML is checked
by its fragments and two hostile payloads below.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from revenuechaser.core.reporting_common import THEME_CSS
from revenuechaser.module_spx_gamma import render, run
from .conftest import make_snapshot

GOLDEN = Path(__file__).resolve().parent / "golden"
CHART = '<div id="gex-chart"><b>chart &amp; more</b><script>var a = 1 < 2;</script></div>'
TORNADO = '<div id="tornado"><svg><text>t &lt; 5</text></svg></div>'
ENVELOPE = '<div id="env"><i>envelope</i></div>'


@pytest.fixture(autouse=True)
def _no_local_state(monkeypatch):
    """History and the Brier scorecard are files; the golden was cut without them."""
    monkeypatch.setattr(run, "_load_history", lambda: {})
    monkeypatch.setattr(render, "scorecard", lambda: {
        "average": None, "n": 0, "verdict": "No scored weeks yet", "calibrated": None, "records": []})


def _snapshot(**over) -> dict:
    snap = make_snapshot()
    snap["api_snapshot_time"] = "2026-08-14T21:00:00Z"   # normalize_snapshot stamps "now"
    snap.update(over)
    return snap


def _html(snap=None) -> str:
    return render.render_html(snap or _snapshot(), chart_png="chart.png", chart_html=CHART,
                              tornado_html=TORNADO, envelope_html=ENVELOPE)


def test_the_three_plotly_fragments_stay_markup():
    html = _html()
    for fragment in (CHART, TORNADO, ENVELOPE):
        assert fragment in html


def test_markdown_is_byte_identical_to_base():
    md = render.render_markdown(_snapshot(), chart_png="chart.png")
    assert md == (GOLDEN / "position_map.base.md").read_text(encoding="utf-8")


def test_a_hostile_snapshot_string_is_text_in_the_html():
    payload = '<img src=x onerror=__x(1)>"\'</script>'
    snap = _snapshot(ticker=payload, candle_source=payload)
    html = _html(snap)
    assert "<img src=x onerror" not in html
    assert "&lt;img src=x onerror=__x(1)&gt;" in html


def test_a_hostile_chart_path_cannot_leave_its_attribute():
    html = render.render_html(_snapshot(), chart_png='x"><img src=y onerror=__x(2)>')
    assert "<img src=y onerror" not in html


def test_the_markdown_template_is_not_escaped():
    """It is not HTML: ``&`` and ``<`` in a ticker must reach the file as written."""
    assert "A&B<C>" in render.render_markdown(_snapshot(ticker="A&B<C>"))
