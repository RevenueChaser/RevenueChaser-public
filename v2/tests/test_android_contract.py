"""The Android app's generated contract matches v2/schemas and the web tokens (#1766, plan section 5).

A schema or token change without re-running ``v2/android/tools/gen_contract.py`` leaves the APK reading a shape the
door no longer writes; this check turns that into a red CI run instead of a broken phone screen.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _generator():
    spec = importlib.util.spec_from_file_location("gen_contract", ROOT / "v2" / "android" / "tools" / "gen_contract.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_generated_contract_is_current():
    assert _generator().main(["--check"]) == 0


def test_every_board_schema_has_a_kotlin_envelope():
    gen = _generator()
    text = gen.contract_kt()
    for path in sorted((ROOT / "v2" / "schemas").glob("module_*.schema.json")):
        stem = gen.pascal(path.name.removesuffix(".schema.json").removeprefix("module_"))
        assert f"data class {stem}Envelope(" in text, path.name


def test_tokens_cover_both_schemes():
    text = _generator().tokens_kt()
    assert "val RcDarkColors = RcColors(" in text and "val RcLightColors = RcColors(" in text
    assert "bg = Color(0xFF11161D)" in text and "bg = Color(0xFFF6F5F1)" in text
