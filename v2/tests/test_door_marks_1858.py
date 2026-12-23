"""#1858: the door serves the company marks ``finnhub/logo`` wrote, and only names the ones it holds."""
from __future__ import annotations

import json

import pytest

from revenuechaser.core import config as core_config
from revenuechaser.v2.door import app as door_app

fastapi_testclient = pytest.importorskip("fastapi.testclient")

PNG = b"\x89PNG\r\n\x1a\nmark"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("RC_DOOR_HOSTS", "127.0.0.1")
    monkeypatch.setattr(core_config, "V2_MARKS_DIR", tmp_path)
    with fastapi_testclient.TestClient(door_app.create_app(), base_url="http://127.0.0.1:8100") as c:
        c.folder = tmp_path
        yield c


def test_before_the_first_run_there_are_no_marks_and_no_error(client):
    r = client.get("/api/v1/marks")
    assert r.status_code == 200 and r.json() == {}


def test_the_index_names_only_the_marks_held_and_each_is_served(client):
    (client.folder / "index.json").write_text(json.dumps(
        {"AAA": {"of": "1@1", "v": "abc"}, "BBB": {"of": "2@1", "v": ""}}), encoding="utf-8")
    (client.folder / "AAA.png").write_bytes(PNG)
    assert client.get("/api/v1/marks").json() == {"AAA": "abc"}
    r = client.get("/api/v1/marks/AAA?v=abc")
    assert (r.content, r.headers["content-type"]) == (PNG, "image/png")
    assert "immutable" in r.headers["cache-control"]
    assert client.get("/api/v1/marks/AAA?v=old").headers["cache-control"] == "no-cache"
    assert client.get("/api/v1/marks/BBB").status_code == 404
    assert client.get("/api/v1/marks/..%2Findex").status_code == 404
