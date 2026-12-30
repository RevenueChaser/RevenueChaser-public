"""The redis container's start script (#2843): it repairs a small damaged end of the append file and nothing more.

``redis-check-aof`` and the image's entrypoint are stand-ins; the real ones were tried by hand (PR #2844)."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CHECK = """#!/bin/sh
# Valid until the first Z, as the real one is until the first byte it cannot read.
[ "$1" = --fix ] && fix=1 && shift
f=$(dirname "$1")/appendonly.aof.1.incr.aof
ok=$(tr -d Z < "$f" | wc -c); size=$(wc -c < "$f"); diff=$((size - ok))
echo "AOF analyzed: filename=appendonly.aof.1.incr.aof, size=$size, ok_up_to=$ok, ok_up_to_line=1, diff=$diff"
[ "$diff" -eq 0 ] && exit 0
[ -e "$(dirname "$1")/not-last" ] && echo "Failed to truncate AOF because it is not the last file" && exit 1
[ -n "$fix" ] && read -r answer && [ "$answer" = y ] && truncate -s "$ok" "$f" && exit 0
exit 1
"""


@pytest.mark.parametrize("damage, last, left, kept", [
    (0, True, 0, 0), (1046, True, 0, 1), (900_000, True, 0, 1), (2_097_153, True, 2_097_153, 0), (1046, False, 1046, 0)])
def test_a_small_damaged_end_is_cut_and_kept_and_any_other_damage_is_left_alone(tmp_path, damage, last, left, kept):
    tools, data = tmp_path / "bin", tmp_path / "data"
    tools.mkdir()
    (tools / "redis-check-aof").write_text(CHECK)
    (tools / "docker-entrypoint.sh").write_text('#!/bin/sh\necho "started: $@"\n')
    for tool in tools.iterdir():
        tool.chmod(0o755)
    folder = data / "appendonlydir"
    folder.mkdir(parents=True)
    (folder / "appendonly.aof.manifest").write_text("")
    if not last:
        (folder / "not-last").write_text("")
    aof = folder / "appendonly.aof.1.incr.aof"
    aof.write_text("good" + "Z" * damage)
    out = subprocess.run(["sh", str(REPO / "scripts" / "redis-start.sh"), "--port", "1"], capture_output=True, text=True,
                         check=True, env={"PATH": f"{tools}:{os.environ['PATH']}", "REDIS_DATA": str(data)}).stdout
    assert "started: redis-server --port 1" in out                        # also with damage left: Redis itself refuses
    assert aof.read_text() == "good" + "Z" * left
    assert [p.stat().st_size for p in data.glob("aof-cut-*")] == [damage] * kept


def test_the_container_starts_through_the_script():
    compose = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    assert 'command: ["sh", "/redis-start.sh", "--appendonly", "yes"' in compose
    assert '"./scripts/redis-start.sh:/redis-start.sh:ro"' in compose
