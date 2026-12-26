"""The web's and the phone's tests draw Lifecycle from one invented sample: its layout and words are the ones the job writes."""
from __future__ import annotations

import json
from pathlib import Path

from revenuechaser.module_lifecycle import build, v2_layout

SAMPLE = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "screener" / "lifecycle.sample.json"


def test_the_clients_sample_has_the_layout_and_the_words_the_job_writes():
    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))
    assert sample["envelope"]["layout"] == json.loads(json.dumps(v2_layout.layout()))
    head = sample["head"]
    assert (head["notice"], head["unproven"], head["groups"]) == (build.NOTICE, list(build.UNPROVEN), v2_layout.GROUPS)
