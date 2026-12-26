"""The web's tests draw Chart Setups from one invented sample: its layout and words are the ones the job writes."""
from __future__ import annotations

import json
from pathlib import Path

from revenuechaser.module_chart_setups import v2_layout

SAMPLE = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "screener" / "chartSetups.sample.json"


def test_the_clients_sample_has_the_layout_and_the_words_the_job_writes():
    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))
    assert sample["envelope"]["layout"] == json.loads(json.dumps(v2_layout.layout()))
    assert sample["head"]["setups"] == {key: {**about, "rule": v2_layout.rule(key)} for key, about in v2_layout.SHOWN.items()}
