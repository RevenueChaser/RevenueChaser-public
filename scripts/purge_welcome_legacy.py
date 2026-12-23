"""One-off #2395 purge: the Welcome board's dead rows in ``boards/welcome.duckdb``.

Two leftovers no code writes or shows: the retired ``welcome_meta`` table (2 old marks, #643) and the
``welcome_freshness`` rows whose ``job`` is no builder file (17 dashboard jobs from before #643 PR 6; the card skips
them).

    python -m revenuechaser.scripts.purge_welcome_legacy            # counts only, deletes nothing
    python -m revenuechaser.scripts.purge_welcome_legacy --apply    # deletes, ONLY after avo's typed "sil"

Nothing schedules or imports this script. Run it with the dashboard stopped: its Fetch writes the same file. ``--apply`` needs
a verified copy of ``boards/welcome.duckdb`` first; that copy put back is the rollback. It refuses unless the counts are exactly the ones above, and does everything in one
transaction, undone when any other row moved.
"""
from __future__ import annotations

import argparse
import json
import sys

from revenuechaser.core import rawstore
from revenuechaser.module_welcome.build import FILE_LABELS, FRESHNESS

REFUSED_EXIT = 2
META = "welcome_meta"
#: Measured on the 13 Dec 2026 copy (Muse BC-WELC-I3, re-run 16 Dec).
EXPECTED = {"meta": 2, "legacy_freshness": 17}
_LEGACY = f"job NOT IN ({', '.join('?' * len(FILE_LABELS))})"


def counts(conn) -> dict[str, int]:
    """The rows of both leftovers, and the freshness rows that stay. A missing ``welcome_meta`` counts as 0."""
    def one(sql, params=()):
        return int(conn.execute(sql, list(params)).fetchone()[0])
    has_meta = one("SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [META])
    legacy = one(f"SELECT count(*) FROM {FRESHNESS} WHERE {_LEGACY}", FILE_LABELS)
    return {"meta": one(f"SELECT count(*) FROM {META}") if has_meta else 0, "legacy_freshness": legacy,
            "kept_freshness": one(f"SELECT count(*) FROM {FRESHNESS}") - legacy}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="purge_welcome_legacy", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help='delete; only after avo\'s typed "sil"')
    args = parser.parse_args(argv)
    with rawstore.connect(db="welcome") as conn:
        before = counts(conn)
        print(json.dumps({"before": before}))
        if not args.apply:
            return 0
        if any(before[k] != n for k, n in EXPECTED.items()):
            print(f"refusing: expected {EXPECTED}; nothing was deleted", file=sys.stderr)
            return REFUSED_EXIT
        conn.execute("BEGIN")
        try:
            conn.execute(f"DELETE FROM {FRESHNESS} WHERE {_LEGACY}", list(FILE_LABELS))
            conn.execute(f"DROP TABLE {META}")
            after = counts(conn)
            if after != {"meta": 0, "legacy_freshness": 0, "kept_freshness": before["kept_freshness"]}:
                raise RuntimeError(f"rolled back: unexpected counts after the delete: {after}")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        print(json.dumps({"after": after}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
