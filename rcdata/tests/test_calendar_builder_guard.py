"""The keyless calendars must never lose the dataset that builds their table (Market thread, 3 Dec 2026).

``public/economic_calendar`` and ``public/fda_calendar`` only stage Parquet: their ``build`` is empty and the served
table is built by ``uw/economic_calendar`` / ``uw/fda_calendar``, which read the public folder too. The UW fetch is
switched off and UW ends 6 Dec 2026; a PR that removed those two datasets would leave both calendars with no builder,
and they would freeze without an error. Moving the build to the public datasets belongs to that PR, so until then
this test turns it red.
"""
import pytest

from revenuechaser.rcdata.build import DATASETS, base


@pytest.mark.parametrize("public, table", [("public/economic_calendar", "economic_event"),
                                           ("public/fda_calendar", "fda_event")])
def test_a_keyless_calendar_always_has_one_dataset_that_builds_its_table_from_its_parquet(public, table):
    assert table in base.feeds(DATASETS[public]) or table in DATASETS[public].tables
    owners = [name for name, ds in DATASETS.items() if table in ds.tables]
    assert len(owners) == 1, f"{table} is built by {owners or 'no dataset'}: the {public} rows would freeze"
    owner = DATASETS[owners[0]]
    assert owner.name == public or public in getattr(owner, "parquet_reads", ()), (
        f"{owners[0]} builds {table} but does not read {public}'s Parquet")
