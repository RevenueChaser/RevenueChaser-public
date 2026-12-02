"""Audit Analytics badges on the Fundamentals card (avo, 2 Dec 2026, the mock's rules): a restatement within two
years, a late filing of a periodic report within one, a CEO or CFO change within six months. Display only."""
from __future__ import annotations

from datetime import date

from revenuechaser.module_fundamentals import events, report

TODAY = date(2026, 12, 2)


def _row(ticker, kind, day, form="8-K", flags=(), action=None):
    return {"ticker": ticker, "kind": kind, "file_date": date.fromisoformat(day), "form": form,
            "flags": list(flags), "action": action}


def test_each_kind_counts_inside_its_own_window_only():
    rows = [_row("A", "restatement", "2025-01-10", "10-K", ["accounting", "adverse"]),       # 23 months: in
            _row("A", "restatement", "2024-11-01", "10-Q", ["adverse"]),                     # 25 months: out
            _row("B", "late_filing", "2026-07-15", "NT 10-Q"),                                # in
            _row("B", "late_filing", "2026-06-29", "NT 11-K"),                                # a plan's: never
            _row("C", "officer_change", "2026-08-17", flags=["c_level", "cfo"], action="Appointed"),   # in
            _row("C", "officer_change", "2026-08-01", flags=["board_member"], action="Retired"),       # no officer
            _row("D", "officer_change", "2026-04-01", flags=["ceo"], action="Resigned")]              # 8 months
    got = events.audit_badges(["A", "B", "C", "D"], today=TODAY, rows=rows)
    assert got == {
        "A": [{"kind": "restatement", "date": "2025-01-10", "form": "10-K", "action": None,
               "flags": ["accounting", "adverse"]}],
        "B": [{"kind": "late_filing", "date": "2026-07-15", "form": "NT 10-Q", "action": None, "flags": []}],
        "C": [{"kind": "officer_change", "date": "2026-08-17", "form": "8-K", "action": "Appointed",
               "flags": ["cfo"]}]}


def test_the_card_draws_one_badge_per_kind_and_a_hidden_list():
    html, _ = report._render({"candidates": [{"ticker": "TTC", "name": "Toro", "gates": {}, "audit": [
        {"kind": "officer_change", "date": "2026-07-22", "form": "8-K", "action": "Resigned", "flags": ["ceo"]},
        {"kind": "officer_change", "date": "2026-07-22", "form": "8-K", "action": "Appointed", "flags": ["ceo"]},
        {"kind": "late_filing", "date": "2026-06-29", "form": "NT 10-Q", "action": None, "flags": []}]}]},
        inline=True)
    assert "function toggleAudit" in html and "auLabel" in html and ".a-officer_change" in html
    assert "Resigned" in html and "NT 10-Q" in html                  # the rows ride in the page (inline)
