"""#3058: every module ``app.sh`` starts is in the tree (``migrate-raw-data`` started a script #860 had removed)."""
from __future__ import annotations

import re
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]


def test_every_module_app_sh_starts_exists():
    names = set(re.findall(r"-m ([\w.]+)", (_REPO / "app.sh").read_text(encoding="utf-8")))
    ours = sorted(n for n in names if n.startswith(("revenuechaser.", "scripts.")))
    assert len(ours) >= 5, f"the search found too little to prove anything: {ours}"
    missing = []
    for name in ours:
        path = _REPO.joinpath(*name.removeprefix("revenuechaser.").split("."))
        if not (path.with_suffix(".py").is_file() or (path / "__main__.py").is_file()):
            missing.append(name)
    assert not missing, f"app.sh starts modules that do not exist: {missing}"
