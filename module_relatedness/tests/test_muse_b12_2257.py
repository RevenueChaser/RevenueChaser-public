"""The Relatedness rows of #2159, #2257 and #2264 (lane B12), one test per fixed row. Offline: no model, no network."""
from __future__ import annotations

import json

import pytest

from revenuechaser.core import rawstore
from revenuechaser.core.providers import deepseek
from revenuechaser.module_relatedness import __main__ as cli
from revenuechaser.module_relatedness import config, embeddings, engine, naming, report, similarity, store

from .service_fixture import attributes
from .test_naming import _labels, _seed_run


def test_2159_shares_from_several_breakdowns_are_scaled_to_one():
    axes = [{"name": n, "share": s} for n, s in (("Digital", 0.97), ("Physical", 0.03), ("Recurrent", 0.78),
                                                  ("Full game", 0.22), ("Mobile", 0.5), ("Console", 0.4))]
    got = embeddings.pieces({"summary": "Games.", "segments": axes})
    assert got[0] == ("Games.", 1.0)
    assert sum(w for _, w in got[1:]) == pytest.approx(1.0)
    one = embeddings.pieces({"summary": "S.", "segments": [{"name": "A", "share": 0.6}, {"name": "B", "share": 0.4}]})
    assert one == [("S.", 1.0), ("A", 0.6), ("B", 0.4)]            # one breakdown: as written


def test_2257_f2_a_missing_sector_is_no_shared_code():
    tickers = ("AAA", "BBB")
    blend = similarity.Blend({t: attributes() for t in tickers}, {}, {t: [0.0, 0.0] for t in tickers}, sectors={})
    assert float(blend.block([0])[0][1]) == 0.0


def test_2257_f3_an_empty_ask_reads_no_profile(monkeypatch):
    row = {"ticker": "AAA", "profile_json": {"summary": "x"}, "attributes": attributes()}
    monkeypatch.setattr(engine, "service_rows", lambda tickers=None: [row])     # falsy ask: the whole board
    assert store.load_profile_json([]) == {}
    assert store.profile_meta([]) == {}


def test_2257_f4_provider_does_not_go_with_theme_naming(rawstore_tmp_db):
    with pytest.raises(SystemExit):
        cli.main(["--name-themes", "--provider", "deepseek"])


def test_2257_f5_names_written_before_an_auth_failure_reach_ticker_themes(rawstore_tmp_db):
    run_id = _seed_run()
    calls = {"n": 0}

    def fake(system, user, **kw):
        calls["n"] += 1
        if calls["n"] >= 3:
            raise deepseek.DeepSeekAuthError("rejected (HTTP 401)")
        return json.dumps({"name": f"Name {calls['n']}"})

    with pytest.raises(deepseek.DeepSeekAuthError):
        naming.name_themes(run_id, complete=fake)
    labels = _labels(run_id)
    synced = rawstore.query("SELECT theme_id, theme FROM ticker_themes WHERE theme_run_id = ?", [run_id],
                            db="relatedness")
    assert sum(1 for r in synced if r["theme"].startswith("Name ")) > 0
    assert all(r["theme"] == labels[r["theme_id"]] for r in synced)


def test_2257_f7_m2_help_says_no_model_and_by_hand(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert "calls no model" in out and "by hand" in out and "Saturday" not in out and "off-peak LLM" not in out


def test_2257_f8_a_filtered_top_peer_leaves_room_for_the_next(monkeypatch):
    # AAA's best cosine is BBB, which shares one tag; CCC shares two but carries eight tags of its own, so it scores
    # lower. With top=1 and min_shared=2 the list must be CCC, not empty.
    profiles = {"AAA": attributes(products=["x", "y", "z"]),
                "BBB": attributes(products=["x", "x2"]),
                "CCC": attributes(products=["y", "z"] + [f"q{i}" for i in range(8)])}
    scale = similarity.idf(profiles)
    w = {t: similarity.term_weights(p, scale) for t, p in profiles.items()}
    assert similarity.cosine(w["AAA"], w["BBB"]) > similarity.cosine(w["AAA"], w["CCC"]) > 0
    peers, _ = similarity.peer_lists(profiles, top=1, min_score=0.0, min_shared=2)
    assert [p["peer"] for p in peers["AAA"]] == ["CCC"]


def test_2257_f9_status_prints_the_saved_payload(rawstore_tmp_db, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "RELATEDNESS_JSON", tmp_path / "relatedness_latest.json")
    config.RELATEDNESS_JSON.write_text(json.dumps({"as_of": "2026-12-18T00:00:00+00:00", "n": 7, "pending": 1,
                                                   "similarity": "embedding", "companies": []}), encoding="utf-8")
    assert cli.main(["--status"]) == 0
    last = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert last == {"as_of": "2026-12-18T00:00:00+00:00", "n": 7, "pending": 1, "similarity": "embedding"}


def test_2257_m1_m3_2264_f4_banner_and_help_say_what_the_numbers_are():
    page = report.render_relatedness_dashboard({"as_of": "2026-12-18T00:00:00+00:00", "n": 0, "companies": [],
                                                "peers": {}, "similarity": "tags", "shell": 55})
    assert "55 shell companies" in page
    assert "pairs that share a tag" in page
    assert "business model, channel, stage, sector" in page


def test_2273_item6_one_segment_without_a_share_keeps_the_stated_shares():
    """MR01 item 6 (#2273): one segment without a share set every segment to an equal weight (517 CIKs). The stated
    shares stay as written and the unstated ones split what is left of 1."""
    got = embeddings.pieces({"summary": "S.", "segments": [{"name": "A", "share": 0.8}, {"name": "B"},
                                                           {"name": "C"}]})
    assert got == [("S.", 1.0), ("A", 0.8), ("B", pytest.approx(0.1)), ("C", pytest.approx(0.1))]
    # Stated shares that already cover the whole leave nothing: the unstated segment adds no line.
    assert embeddings.pieces({"segments": [{"name": "A", "share": 1.0}, {"name": "B"}]}) == [("A", 1.0)]
