"""One model gate (avo, 15 Nov 2026): the Relatedness writers DeepSeek and EVREN call the LiteLLM gate on homesrv
with RevenueChaser's own virtual key, by names of home-server etc/litellm/config.yaml, the one model list (Flash
only). A profile is stale by its prompt version, not its model (store.is_stale), so the new names re-ask nothing."""
from __future__ import annotations

import json

import pytest

from revenuechaser.core import config, credentials
from revenuechaser.core.providers import deepseek, evren

GATE = "http://127.0.0.1:9720/v1/chat/completions"
KEY = "sentinel-litellm-rc-key"


class _Client:
    def __init__(self):
        self.posts = []

    def post(self, url, **k):
        self.posts.append({"url": url, "json": k["json"], "headers": dict(k["headers"])})
        r = type("R", (), {})()
        r.status_code, r.headers = 200, {}
        r.json = lambda: {"choices": [{"message": {"content": "{}"}}]}
        r.text = json.dumps(r.json())
        return r

    def close(self):
        pass


@pytest.fixture(autouse=True)
def _gate(monkeypatch, rawstore_tmp_db):
    for name in ("RC_DEEPSEEK_BASE", "RC_EVREN_BASE", "DEEPSEEK_API_KEY", "EVREN_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LITELLM_RC_KEY", KEY)
    monkeypatch.setenv("RC_DEEPSEEK_OFF_PEAK_ONLY", "0")


def test_both_writers_share_rc_s_gate_key_which_never_comes_from_dotenv():
    assert credentials.get("deepseek").env_var == credentials.get("evren").env_var == "LITELLM_RC_KEY"
    assert "LITELLM_RC_KEY" in config.ENV_ONLY_KEYS


@pytest.mark.parametrize("thinking, wire", [(False, "deepseek-v4-flash-nothink"), (True, "deepseek-v4-flash-think")])
def test_deepseek_goes_to_the_gate_by_its_flash_name_and_caches_by_the_board_s_name(thinking, wire, monkeypatch):
    looked = []
    monkeypatch.setattr(deepseek, "_cache_get", lambda key: looked.append(key))   # a miss
    c = _Client()
    deepseek.complete("s", "u", thinking=thinking, client=c, model="deepseek-v4-flash")
    (post,) = c.posts
    assert post["url"] == GATE and post["headers"]["Authorization"] == f"Bearer {KEY}"
    assert post["json"]["model"] == wire and "pro" not in wire
    # The cache key is the model asked for, not the thinking switch's name.
    assert looked == [deepseek._cache_key("s", "u", thinking, "deepseek-v4-flash", None)]


@pytest.mark.parametrize("model", [None, "evren-glm-5.3"])
def test_evren_goes_to_the_gate_by_its_config_name(model):
    c = _Client()
    evren.complete("s", "u", client=c, use_cache=False, model=model)
    (post,) = c.posts
    assert post["url"] == GATE and post["headers"] == {"Authorization": f"Bearer {KEY}",
                                                        "Content-Type": "application/json"}
    assert post["json"]["model"] == (model or "evren-deepseek-v4.1-flash")



def test_a_sent_temperature_gets_its_own_cache_key_and_the_default_key_stays_pinned(monkeypatch):
    """#2352 PD-rc-a-2-F5/F6: two asks that differ only in a sent temperature (or in json_mode) never share a cached
    answer; the default ask's key is the old one, byte for byte, so no stored answer is lost."""
    import hashlib
    looked = []
    monkeypatch.setattr(deepseek, "_cache_get", lambda key: looked.append(key))   # a miss
    for kw in ({}, {"temperature": 0.7}, {"json_mode": False}, {"thinking": True, "temperature": 0.7}):
        deepseek.complete("s", "u", client=_Client(), model="deepseek-v4-flash", **kw)
    pinned = hashlib.sha256("deepseek-v4-flash\x000\x00\x00s\x00u".encode()).hexdigest()[:32]
    default, warm, plain, thinking = looked
    assert default == pinned and len({default, warm, plain}) == 3
    # thinking sends no temperature, so it is not in the key
    assert thinking == deepseek._cache_key("s", "u", True, "deepseek-v4-flash", None)


def test_an_evren_ask_with_a_sent_temperature_gets_its_own_cache_key(monkeypatch):
    """Gemini read of #2504: evren shares ``llm_cache`` and sends temperature and json_mode, so they are in its key
    as in deepseek's; the default ask's key is the old one, byte for byte."""
    import hashlib
    looked = []
    monkeypatch.setattr(deepseek, "_cache_get", lambda key: looked.append(key))   # a miss
    for kw in ({}, {"temperature": 0.7}, {"json_mode": False}):
        evren.complete("s", "u", client=_Client(), model="evren-deepseek-v4.1-flash", **kw)
    pinned = hashlib.sha256(f"{evren.PROVIDER}\x00evren-deepseek-v4.1-flash\x00s\x00u".encode()).hexdigest()[:32]
    default, warm, plain = looked
    assert default == pinned and len({default, warm, plain}) == 3
