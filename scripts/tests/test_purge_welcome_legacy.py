"""The #2395 purge deletes only with ``--apply``, only at the measured counts, and only the dead rows."""
from __future__ import annotations

from revenuechaser.core import rawstore
from revenuechaser.scripts import purge_welcome_legacy as purge


def _seed(legacy: int) -> None:
    rawstore.write_rows("welcome_freshness", [{"job": "spine", "last_status": "ok"}, {"job": "prices"}]
                        + [{"job": f"module_old_{i}", "last_status": "done"} for i in range(legacy)])
    with rawstore.connect(db="welcome") as conn:
        conn.execute("CREATE TABLE welcome_meta (key TEXT PRIMARY KEY, value TEXT, run_at DOUBLE)")
        conn.execute("INSERT INTO welcome_meta VALUES ('earnings_mark', '1', 1), ('freshness_mark', '1', 1)")


def _counts() -> dict:
    with rawstore.connect(db="welcome") as conn:
        return purge.counts(conn)


def test_without_apply_it_only_counts(rawstore_tmp_db):
    _seed(17)
    assert purge.main([]) == 0
    assert _counts() == {"meta": 2, "legacy_freshness": 17, "kept_freshness": 2}


def test_other_counts_than_the_measured_ones_are_refused(rawstore_tmp_db):
    _seed(16)
    assert purge.main(["--apply"]) == purge.REFUSED_EXIT
    assert _counts() == {"meta": 2, "legacy_freshness": 16, "kept_freshness": 2}


def test_apply_removes_the_dead_rows_and_keeps_the_builder_files(rawstore_tmp_db):
    _seed(17)
    assert purge.main(["--apply"]) == 0
    assert _counts() == {"meta": 0, "legacy_freshness": 0, "kept_freshness": 2}
    assert {r["job"] for r in rawstore.query("SELECT job FROM welcome_freshness", db="welcome")} == {"spine", "prices"}
    assert purge.main(["--apply"]) == purge.REFUSED_EXIT       # a second run finds nothing to delete


def test_an_unexpected_count_after_the_delete_rolls_everything_back(rawstore_tmp_db, monkeypatch):
    import pytest
    _seed(17)
    real, calls = purge.counts, []

    def lying(conn):
        calls.append(1)
        return {**real(conn), **({"kept_freshness": 1} if len(calls) == 2 else {})}
    monkeypatch.setattr(purge, "counts", lying)
    with pytest.raises(RuntimeError, match="rolled back"):
        purge.main(["--apply"])
    monkeypatch.undo()
    assert _counts() == {"meta": 2, "legacy_freshness": 17, "kept_freshness": 2}
