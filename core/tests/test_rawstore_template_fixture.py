"""The ``rawstore_tmp_db`` fixture copies a per-session template instead of applying the schema per test.

The template is built once per pytest process by ``ensure_all_tables`` itself, and every test gets its OWN copy of
the files in its own ``tmp_path``; the template is never handed to a test. A test marked
``rawstore_schema_from_scratch``, or one whose schema inputs (``MANIFEST`` and the migration tables) differ from the
template's, still gets the apply run on its own file. See ``conftest.py`` and ``docs/testing_framework.md``.
"""
from __future__ import annotations

import pytest

from revenuechaser.core import rawstore


def _changed(value):
    if isinstance(value, dict):
        return {**value, "fingerprint_probe": None}
    if isinstance(value, (list, tuple)):
        return type(value)([*value, "fingerprint_probe"])
    return value + "-probe"


@pytest.mark.parametrize("name", ["_SCHEMA_VERSION", "MANIFEST"])
def test_a_change_to_any_schema_input_moves_the_fingerprint(name, monkeypatch):
    """Each input the copy is checked against; a change to one sends the test to the apply (see the MANIFEST test)."""
    from revenuechaser.conftest import _schema_fingerprint
    before = _schema_fingerprint()
    monkeypatch.setattr(rawstore, name, _changed(getattr(rawstore, name)))
    assert _schema_fingerprint() != before
