"""#2606: every DuckDB file the app creates names its storage format, so moving to DuckDB 2 can be undone."""
from __future__ import annotations

import duckdb

from revenuechaser.core import duckdb_files, rawstore
from revenuechaser.rcdata import serving


def _format(con, name: str) -> str:
    return con.execute("SELECT tags['storage_version'] FROM duckdb_databases() WHERE database_name = ?",
                       [name]).fetchall()[0][0]


def _named(con) -> str:
    """The format this connection gives a file it creates (its own setting, not DuckDB's default)."""
    return con.execute("SELECT current_setting('storage_compatibility_version')").fetchall()[0][0]


def test_a_board_file_and_its_compacted_copy_are_in_the_named_format(rawstore_tmp_db):
    rawstore.write_rows("chain_filings", [{"ticker": "AAA", "item_text": "text"}])
    path = rawstore.board_db_path("value_chain")
    with rawstore.connect(db="value_chain") as con:
        assert _named(con) == duckdb_files.STORAGE_VERSION
        assert _format(con, path.stem) == "v1.0.0+"
    rawstore.compact("value_chain")
    with rawstore.connect(db="value_chain") as con:
        assert _format(con, path.stem) == "v1.0.0+"
        assert con.execute("SELECT count(*) FROM chain_filings").fetchall() == [(1,)]


def test_a_built_serving_file_is_in_the_named_format():
    with serving.build("market") as b:
        assert _named(b.con) == duckdb_files.STORAGE_VERSION
        assert _format(b.con, b.con.execute("SELECT current_database()").fetchall()[0][0]) == "v1.0.0+"


def test_a_scratch_file_and_a_reader_name_the_format_too(tmp_path):
    con = serving.connect_scratch_file(tmp_path / "scratch.duckdb")
    con.execute("CREATE TABLE t (i INTEGER)")
    assert _named(con) == duckdb_files.STORAGE_VERSION
    con.close()
    reader = serving.connect_read(tmp_path / "scratch.duckdb")
    assert _named(reader) == duckdb_files.STORAGE_VERSION
    reader.close()


def test_the_callers_own_settings_stay():
    assert duckdb_files.file_config(threads=2) == {
        "threads": 2, "storage_compatibility_version": duckdb_files.STORAGE_VERSION}
    duckdb.connect(config=duckdb_files.file_config(threads=2)).close()
