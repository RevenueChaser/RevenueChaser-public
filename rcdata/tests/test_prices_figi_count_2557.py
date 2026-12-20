"""``FIGI_REKEYED_SQL`` and ``yahoo_bars.FIGI_MOVED_SQL`` count the spine ids of a FIGI the same way (#2557 item 1).

Before, the re-key rule dropped the FIGI's own ``figi:`` row and the unserved ids before counting, the Yahoo rule
counted every one: a FIGI the spine held on its own row and on a gvkey moved the bars away while the Yahoo file stayed
on the FIGI id. Bare connection over ``stg_spine``, ``price_bar_daily`` and the Yahoo staging."""
from __future__ import annotations

import duckdb

from revenuechaser.rcdata.build.prices import serving as prices_serving, yahoo_bars

F = "BBG0TESTWQX1"


def _world(spine: list[tuple], served: list[str]) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("CREATE TABLE stg_spine (ticker TEXT, composite_figi TEXT, security_id TEXT)")
    con.executemany("INSERT INTO stg_spine VALUES (?, ?, ?)", spine)
    con.execute("CREATE TABLE price_bar_daily (security_id TEXT)")
    con.executemany("INSERT INTO price_bar_daily VALUES (?)", [(s,) for s in served])
    con.execute(f"CREATE TABLE {yahoo_bars.STAGING} (ticker TEXT, security_id TEXT)")
    con.execute(f"INSERT INTO {yahoo_bars.STAGING} VALUES ('WQX', 'figi:{F}')")
    return con


def _both(con) -> tuple[dict, dict]:
    rekeyed = dict(con.execute(prices_serving.FIGI_REKEYED_SQL, [[f"figi:{F}"]]).fetchall())
    moved = dict(con.execute(yahoo_bars.FIGI_MOVED_SQL).fetchall())
    return rekeyed, moved


def test_one_served_spine_id_of_the_figi_is_the_move():
    rekeyed, moved = _both(_world([("WQX", F, "099777:01")], ["099777:01"]))
    assert rekeyed == {f"figi:{F}": "099777:01"}
    assert moved == {"WQX": "099777:01"}


def test_a_second_spine_id_not_served_makes_the_figi_ambiguous_to_both_rules():
    rekeyed, moved = _both(_world([("WQX", F, "099777:01"), ("WQX.B", F, "099777:02")], ["099777:01"]))
    assert rekeyed == {} and moved == {}


def test_a_figi_on_its_own_row_and_on_a_gvkey_moves_nothing_in_either_rule():
    rekeyed, moved = _both(_world([("WQX", F, f"figi:{F}"), ("WQX", F, "088888:01")], ["088888:01", f"figi:{F}"]))
    assert rekeyed == {} and moved == {}
