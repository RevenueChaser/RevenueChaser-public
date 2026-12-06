"""#1770: the door never imports DuckDB, and its image never installs it.

The door serves stored envelope bytes and never opens a store (`decisions/store-layout.md`, "the door never opens a
store"); its image is Alpine (musl), where DuckDB's own docs warn of much slower builds (plan tuning row T14). Two
checks: importing every door module in a fresh interpreter leaves ``duckdb`` out of ``sys.modules``, and the door's
``requirements.txt`` does not name it. Adding ``import duckdb`` to any door module turns the first one red.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

DOOR = Path(__file__).resolve().parent.parent / "door"
DOOR_MODULES = sorted(p.stem for p in DOOR.glob("*.py") if p.stem != "__init__")


def test_importing_every_door_module_does_not_import_duckdb():
    """A fresh interpreter: the test process itself may already hold duckdb through other tests."""
    imports = "; ".join(f"import revenuechaser.v2.door.{m}" for m in DOOR_MODULES)
    code = f"import sys; {imports}; print('duckdb' in sys.modules)"
    # The child gets the parent's import path: pytest makes `revenuechaser` importable through its rootdir, which a
    # bare interpreter does not see (the first CI run failed on ModuleNotFoundError, not on duckdb).
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if p))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().splitlines()[-1] == "False", f"a door module imports duckdb: {DOOR_MODULES}"


def test_the_door_image_requirements_do_not_name_duckdb():
    names = [re.split(r"[=<>!~\[ ;]", line.strip(), maxsplit=1)[0].lower()
             for line in (DOOR / "requirements.txt").read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    assert names, "the door's requirements.txt lists nothing"
    assert "duckdb" not in names
