"""The door's part route (#1788): ``GET /api/v1/boards/{board}/part/{key}``, served like the board's own envelope.

Stored gzip bytes, an ETag that is the hash of those bytes, a 304 on a match, and a 404 — never a file outside the
board's own parts — for an unknown board, a bad key or a part the board does not write now.
"""
from __future__ import annotations

import gzip
import json

import pytest

from revenuechaser.core import reporting_common as rc
from revenuechaser.core import v2_envelope as env
from revenuechaser.core import v2_parts
from revenuechaser.v2.door import app as door_app
from revenuechaser.v2.door import boards

fastapi_testclient = pytest.importorskip("fastapi.testclient")

HOST = "127.0.0.1"
PAYLOAD = {"as_of": "2026-11-20", "rows": [{"ticker": "AAPL"}, {"ticker": "MSFT"}]}
TOP = {"rows": [{"ticker": "AAPL"}]}
ROUTE = "/api/v1/boards/module_relatedness/part/top"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("RC_DOOR_HOSTS", HOST)
    monkeypatch.setattr(boards, "artifacts_dir", lambda: tmp_path)
    with fastapi_testclient.TestClient(door_app.create_app(), base_url=f"http://{HOST}:8100") as c:
        c.artifacts = tmp_path
        yield c


def _write(root, extras, run_id="run-1"):
    html = root / f"{env.BOARDS['module_relatedness']}.html"
    rc.write_board(html, "<html></html>", PAYLOAD, run_id=run_id, extras=extras)
    return html


def test_a_part_is_served_gzip_as_stored(client):
    html = _write(client.artifacts, {"top": TOP})
    answer = client.get(ROUTE, headers={"Accept-Encoding": "gzip"})
    assert answer.status_code == 200
    assert answer.headers["content-encoding"] == "gzip"
    assert answer.headers["etag"] == boards.etag(v2_parts.part_path(html, "top").read_bytes())
    body = answer.json()   # the test client decodes gzip
    assert body["part"] == "top" and body["data"] == TOP and body["run_id"] == "run-1"


def test_a_part_answers_304_on_the_same_bytes_and_200_once_they_change(client):
    _write(client.artifacts, {"top": TOP})
    tag = client.get(ROUTE).headers["etag"]
    assert client.get(ROUTE, headers={"If-None-Match": tag}).status_code == 304
    _write(client.artifacts, {"top": {"rows": [{"ticker": "MSFT"}]}}, run_id="run-2")
    moved = client.get(ROUTE, headers={"If-None-Match": tag})
    assert moved.status_code == 200 and moved.json()["run_id"] == "run-2"


def test_a_client_that_takes_no_gzip_gets_plain_json(client):
    _write(client.artifacts, {"top": TOP})
    answer = client.get(ROUTE, headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in answer.headers
    assert json.loads(answer.content)["data"] == TOP


@pytest.mark.parametrize("path", [
    "/api/v1/boards/module_made_up/part/top",        # unknown board
    "/api/v1/boards/module_relatedness/part/Top",    # bad key
    "/api/v1/boards/module_relatedness/part/a.b",    # bad key
    "/api/v1/boards/module_relatedness/part/other",  # a part the board does not write
])
def test_anything_but_a_written_part_is_a_404(client, path):
    _write(client.artifacts, {"top": TOP})
    assert client.get(path).status_code == 404


def test_a_part_the_board_stopped_writing_is_gone_from_the_door(client):
    _write(client.artifacts, {"top": TOP})
    _write(client.artifacts, {})
    assert client.get(ROUTE).status_code == 404


def test_the_part_is_the_same_bytes_on_disk(client):
    html = _write(client.artifacts, {"top": TOP})
    answer = client.get(ROUTE, headers={"Accept-Encoding": "identity"})
    assert answer.content == gzip.decompress(v2_parts.part_path(html, "top").read_bytes())
