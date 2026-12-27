"""What the Android app's tests and emulator script read from outside their own files (#3070)."""
from __future__ import annotations

import re
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_TESTS = _REPO / "v2" / "android" / "app" / "src" / "test"
_WEB = re.compile(r"\.\./\.\./(web/[\w./$-]+)")


def _pattern() -> re.Pattern[str]:
    plan = (_REPO / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    step = plan.split("\n      - id: android\n", 1)[1].split("\n      - id: ", 1)[0]
    [pattern] = re.findall(r"grep -Eq '([^']+)'", step)
    return re.compile(pattern)


def _read_by_the_phone() -> set[str]:
    """Every web file a Kotlin test opens; a helper such as `web("news/news.sample.json")` adds its own folder."""
    found = set()
    for source in _TESTS.rglob("*.kt"):
        text = source.read_text(encoding="utf-8")
        for path in _WEB.findall(text):
            folder, variable, _ = path.partition("$")
            if not variable:
                found.add(f"v2/{path}")
                continue
            helper = re.search(r"fun (\w+)\([^)]*\) = [^\n]*" + re.escape(path), text)
            assert helper, f"{source.name}: {path} is opened by no one-line helper this test can follow"
            found |= {f"v2/{folder}{name}" for name in re.findall(rf'\b{helper[1]}\("([^"]+)"\)', text)}
    return found


def test_a_web_file_the_phones_tests_read_starts_the_android_job():
    read = _read_by_the_phone()
    assert {"v2/web/src/components/boards.tsx", "v2/web/src/leaps/leaps.v1.json", "v2/web/src/ticker/ticker.drawn.json",
            "v2/web/src/hub/macro.fixture.json", "v2/web/tests/fixtures/vix-sample.json"} <= read
    assert [path for path in sorted(read) if not (_REPO / path).is_file()] == []
    assert [path for path in sorted(read) if not _pattern().search(path)] == []


def test_another_web_file_does_not_start_it():
    others = ["v2/web/src/leaps/data.ts", "v2/web/src/components/components.css", "v2/web/src/earnings/data.ts",
              "v2/web/package.json", "v2/web/tests/fixtures/README.md", "docs/v2/android/x.md"]
    assert [path for path in others if _pattern().search(path)] == []


def test_the_emulator_script_taps_labels_the_app_has():
    script = (_REPO / "v2" / "android" / "scripts" / "emulator-shots.sh").read_text(encoding="utf-8")
    nav = (_REPO / "v2/android/app/src/main/java/com/revenuechaser/v2/ui/Nav.kt").read_text(encoding="utf-8")
    labels = re.findall(r"""grep 'text="([^"]+)"'""", script)
    assert len(labels) == 2
    assert [label for label in labels if f'"{label}"' not in nav] == []
