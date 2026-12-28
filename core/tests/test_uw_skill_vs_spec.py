"""Drift guard: every Unusual Whales endpoint the code writes out must exist in ``docs/openapi.yaml``, the vendor's API
description. The paths are read from the code itself (#3060: a list typed by hand lacked six of them). Pure file reads:
no network and no provider import. A path built from a name at run time (``/stock/{ticker}/{name}`` in
``rcdata/build/options/uw.py``) is only checked for its shape.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

RC_ROOT = Path(__file__).resolve().parents[2]
SPEC = RC_ROOT / "docs" / "openapi.yaml"
#: The files that call the API: the client, the SPX Gamma snapshot, the fund holdings and every ``uw*`` source.
SOURCES = sorted({RC_ROOT / "core/providers/unusual_whales.py", RC_ROOT / "module_spx_gamma/snapshot.py",
                  RC_ROOT / "rcdata/build/spine/etf_holdings.py", *(RC_ROOT / "rcdata/build").rglob("uw*.py")})


def _spec_paths() -> list[list[str]]:
    paths = re.findall(r"^  /api/(\S+):\s*$", SPEC.read_text(encoding="utf-8"), re.M)
    return [re.sub(r"\{[^}]*\}", "{}", p).split("/") for p in paths]


def _called(source: Path, roots: set[str]) -> set[str]:
    """The endpoint paths a file writes out, without ``/api``, every filled-in part as ``{}``."""
    out, inner = set(), set()
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if isinstance(node, ast.JoinedStr):
            inner |= {id(v) for v in node.values}
            text = "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in inner:
            text = node.value
        else:
            continue
        path = re.sub(r"\{[^}]*\}", "{}", text).removeprefix("/api")
        if re.fullmatch(r"(/[\w{}-]+)+", path) and path.split("/")[1] in roots:
            out.add(path)
    return out


def _in_spec(path: str, spec: list[list[str]]) -> bool:
    parts = path.strip("/").split("/")
    return any(len(s) == len(parts) and all(a == b or "{}" in (a, b) for a, b in zip(s, parts)) for s in spec)


def test_every_endpoint_the_code_writes_out_exists_in_the_spec():
    spec = _spec_paths()
    assert len(spec) >= 200, f"expected about 207 spec paths, parsed {len(spec)}"
    roots = {s[0] for s in spec}
    called = {(p, s.relative_to(RC_ROOT).as_posix()) for s in SOURCES for p in _called(s, roots)}
    assert {p for p, _ in called} >= {"/option-contract/{}/flow", "/stock/{}/greek-flow", "/screener/option-contracts",
                                      "/stock/{}/spot-exposures/expiry-strike"}, "the search misses known calls"
    missing = sorted(c for c in called if not _in_spec(c[0], spec))
    assert not missing, f"endpoints that are not in docs/openapi.yaml: {missing}"
