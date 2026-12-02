"""avo, 2 Dec 2026: the 13F row's detail lists the 5 % owners from Schedule 13D and 13G (#1423, the second of the
four unread ownership tables on a board): each filer's newest filing, a group by its largest line, under 5 % gone,
and a 13G holder that turned 13D marked."""
from __future__ import annotations

from revenuechaser.module_sec_13f import report


def _bo(acc, filer, form, filed, pct, amount=1000.0, person="P"):
    return {"accession": acc, "filer_cik": filer, "filer_name": f"FILER {filer}", "person_name": person,
            "form": form, "filed": filed, "percent": pct, "amount": amount}


def test_each_filers_newest_filing_largest_first_and_a_13g_turned_13d_marked():
    v = report.owners_view([
        _bo("a1", "1", "SC 13G", "2025-02-10", 6.0), _bo("a2", "1", "SCHEDULE 13D", "2026-10-01", 7.5),
        _bo("b1", "2", "SCHEDULE 13G/A", "2026-02-10", 9.1, person="GROUP MEMBER"),
        _bo("b1", "2", "SCHEDULE 13G/A", "2026-02-10", 9.8, person="GROUP TOTAL"),
        _bo("c1", "3", "SC 13G", "2024-05-01", 5.5), _bo("c2", "3", "SC 13G/A", "2026-01-15", 3.0),  # left
        _bo("d1", "4", "SC 13D", "2026-03-01", None, amount=None)])                                    # header only
    assert v["total"] == 2
    assert [(r["filer_name"], r["percent"], r["kind"], r["switched"]) for r in v["rows"]] == [
        ("FILER 2", 9.8, "G", False), ("FILER 1", 7.5, "D", True)]
