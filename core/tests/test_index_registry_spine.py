"""``core/index_registry.py`` reads the identity spine (build plan PR 6): the badges, the filter's index list and
``load_index`` come from ``rcdata.read`` only; the old store's ``index_constituents`` (``core/index_lists.py``) is
never read by the registry since #642 PR 6 removed ``RC_UNIVERSE_SOURCE``."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from revenuechaser.core import index_registry as ir
from revenuechaser.core import universe
from revenuechaser.rcdata import read
from revenuechaser.rcdata.tests.conftest import http_mock, market_roots  # noqa: F401 - market roots per test
from revenuechaser.rcdata.tests.test_spine_security import built, run_all  # noqa: F401 - the 10 names


def test_the_registry_does_not_import_the_old_store():
    tree = ast.parse(Path(ir.__file__).read_text(encoding="utf-8"))
    imported = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    assert "rawstore" not in imported and not hasattr(ir, "rawstore")


@pytest.mark.usefixtures("built")
def test_one_companys_labels_are_the_registrys_without_reading_every_listed_name(monkeypatch):
    rows, registry = read.identity(), ir.load_registry()
    from revenuechaser.core import spine_reads
    monkeypatch.setattr(spine_reads, "universe", lambda *a: pytest.fail("every listed name was read"))
    monkeypatch.setattr(spine_reads, "membership", lambda *a: pytest.fail("every membership was read"))
    said = {r["ticker"]: ir.labels_of(r) for r in rows}
    assert said == {t: registry.get(t, {}).get("index", []) for t in said} and sum(map(bool, said.values())) > 1
