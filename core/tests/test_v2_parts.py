"""Board parts (#1788): the side envelopes ``write_board(..., extras=...)`` writes and the door serves on their own.

The rules under test are the ones Brain set on 6 Dec 2026 18:46: built in memory before any file is written, the
same run as the board, no stale part left behind, kept at a restart and dropped with the board's data on Refresh.
"""
from __future__ import annotations

import gzip
import json

import pytest

from revenuechaser.core import reporting_common as rc
from revenuechaser.core import v2_envelope as env
from revenuechaser.core import v2_parts
from revenuechaser.scripts import drop_board_artifacts

PAYLOAD = {"as_of": "2026-11-20", "rows": [{"ticker": "AAPL", "score": 1.5}, {"ticker": "MSFT", "score": 0.25}]}
TOP = {"rows": [{"ticker": "AAPL", "score": 1.5}]}


def _html(tmp_path, board="module_relatedness"):
    return tmp_path / f"{env.BOARDS[board]}.html"


def _read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def test_a_part_carries_its_boards_run_and_its_own_data(tmp_path):
    html = _html(tmp_path)
    rc.write_board(html, "<html></html>", PAYLOAD, run_id="run-1", extras={"top": TOP})
    envelope = _read(env.envelope_path(html))
    part = _read(v2_parts.part_path(html, "top"))
    assert part["part"] == "top"
    assert part["data"] == TOP
    for key in v2_parts.CARRIED:
        assert part[key] == envelope[key], key
    assert "layout" not in part and "renderer" not in part


def test_no_extras_writes_no_part(tmp_path):
    html = _html(tmp_path)
    rc.write_board(html, "<html></html>", PAYLOAD, run_id="run-1")
    assert v2_parts.existing(html) == {}


def test_a_key_the_board_no_longer_writes_is_removed(tmp_path):
    html = _html(tmp_path)
    rc.write_board(html, "<html></html>", PAYLOAD, run_id="run-1", extras={"top": TOP, "old": TOP})
    rc.write_board(html, "<html></html>", PAYLOAD, run_id="run-2", extras={"top": TOP})
    assert set(v2_parts.existing(html)) == {"top"}
    assert _read(v2_parts.part_path(html, "top"))["run_id"] == "run-2"


def test_a_part_that_cannot_be_built_leaves_every_previous_file_as_it_was(tmp_path):
    """In memory first (#1757, A16): a failing part must not leave a new payload beside an old envelope."""
    html = _html(tmp_path)
    rc.write_board(html, "<html></html>", PAYLOAD, run_id="run-1", extras={"top": TOP})
    before = {p: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    with pytest.raises(v2_parts.BadPartKey):
        rc.write_board(html, "<html>new</html>", {"rows": []}, run_id="run-2", extras={"../escape": TOP})
    after = {p: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    assert after == before


@pytest.mark.parametrize("key", ["", "Top", "a.b", "a/b", "../x", "-x", "x" * 65, None])
def test_a_bad_key_is_refused(tmp_path, key):
    with pytest.raises(v2_parts.BadPartKey):
        v2_parts.part_path(_html(tmp_path), key)


def test_refresh_drops_the_parts_with_the_boards_data(tmp_path):
    html = _html(tmp_path)
    rc.write_board(html, "<html></html>", PAYLOAD, run_id="run-1", extras={"top": TOP})
    rc.drop_board_data(html)
    assert v2_parts.existing(html) == {}
    assert not env.envelope_path(html).exists()


def test_a_restart_keeps_the_parts_as_it_keeps_the_envelope(tmp_path):
    """#1772: the start-up cut drops the page and its rows only."""
    html = _html(tmp_path)
    rc.write_board(html, "<html></html>", PAYLOAD, run_id="run-1", extras={"top": TOP})
    dropped = drop_board_artifacts.dropped_at_start(html)
    assert v2_parts.part_path(html, "top") not in dropped


def test_a_series_part_over_its_line_turns_the_e2e_tier_red_and_writes_nothing(tmp_path, monkeypatch):
    """#1758: ``build_all`` checks each part's gzip size before any file of the board is written."""
    monkeypatch.setenv("RC_E2E", "1")
    monkeypatch.setattr(env, "FAIL_SERIES_PART_GZIP_BYTES", 10)
    html = _html(tmp_path)
    rc.write_board(html, "<html></html>", PAYLOAD, run_id="run-1", extras={"top": TOP})
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(env.EnvelopeTooLarge, match="close-aapl: fail"):
        rc.write_board(html, "<html></html>", PAYLOAD, run_id="run-2",
                       extras={"close-aapl": {"t": [1], "c": [2.0]}})
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before
