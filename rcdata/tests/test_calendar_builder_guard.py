"""The keyless calendars must never lose the dataset that builds their table (Market thread, 3 Dec 2026).

Until 5 Dec 2026 ``public/economic_calendar`` and ``public/fda_calendar`` only staged Parquet and the served table was
built by ``uw/economic_calendar`` / ``uw/fda_calendar``. Those two datasets were removed that day and the build moved
to the public datasets in the same PR; this test keeps one builder per table that reads the public Parquet, so a
later change cannot leave a calendar with no builder, frozen without an error.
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
