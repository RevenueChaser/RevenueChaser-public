"""#1674: the private-company chip, the registered funds' own mark on an unresolved counterparty.

The rule was argued with Grok (claude-coordinator ``board_value_chain/reviews/2026-12-06_0826_vc1674-xreview``,
rounds 2-4, AGREED) over the 70 served pairs of the M6 note; each case below is one of its rows or rules. The rows
are read through the need ``ownership.fund_private_marks`` from a real (temporary) ownership serving file.
"""
from __future__ import annotations

import duckdb

from revenuechaser.module_value_chain import config, engine
from revenuechaser.rcdata import needs, scaffold, serving

_ROWS = [  # company_key, company_name, funds, value_usd, issuer_names
    ("anthropic", "ANTHROPIC PBC", 108, 15_726e6, "ANTHROPIC PBC | Anthropic PBC SER F-1 CVT PFD PP"),
    ("bytedance", "DOUYIN CO LTD", 58, 1_994e6, "DOUYIN CO LTD"),
    ("brain", "BRAIN CORP", 3, 3e6, "BRAIN CORP COMMON STOCK PRIVATE PLCMT"),
    ("hologic", "HOLOGIC INC", 4, 0.2e6, "HOLOGIC INC"),
    ("newco robotics", "NEWCO ROBOTICS INC", 5, 40e6, "NEWCO ROBOTICS INC SER B PP"),
]


def _store():
    scaffold.create_empty("ownership")
    con = duckdb.connect(str(serving.live_path("ownership")))
    for key, name, funds, value, names in _ROWS:
        con.execute("INSERT INTO fund_private_holding (quarter, company_key, company_name, funds, value_usd, "
                    "period_from, period_to, filed_last, lines, issuer_names) VALUES "
                    "('2026q3', ?, ?, ?, ?, DATE '2026-06-30', DATE '2026-07-31', DATE '2026-08-28', 1, ?)",
                    [key, name, funds, value, names])
    con.close()


def _edge(src, dst_name, snippet, dst_ticker="", relation="supplier"):
    return {"src": src, "dst_name": dst_name, "dst_ticker": dst_ticker, "relation": relation, "snippet": snippet}


def test_the_need_reads_the_table_by_company_key():
    _store()
    ans = needs.ask("ownership.fund_private_marks", keys=["anthropic", "nobody"])
    assert [r["company_key"] for r in ans.rows] == ["anthropic"]
    assert ans.rows[0]["funds"] == 108


def test_an_allowed_name_the_quote_names_gets_the_funds_mark():
    _store()
    edges, review = engine.private_marks([_edge("BNAI", "Anthropic", "models from providers such as Anthropic")])
    mark = edges[0]["private_mark"]
    assert (mark["company_key"], mark["funds"], mark["value_usd"]) == ("anthropic", 108, 15_726e6)
    assert str(mark["period_to"]) == "2026-07-31" and review == []


def test_the_quote_must_name_the_counterparty():
    """Row 5: CRGO's quote never says Anthropic, so the $15.7bn would sit on a sentence about someone else."""
    _store()
    edges, _ = engine.private_marks([_edge("CRGO", "Anthropic", "a company labelled a national security risk")])
    assert "private_mark" not in edges[0]


def test_an_alias_is_matched_by_the_name_the_filing_writes():
    """Row 18: the quote says Douyin, the key is bytedance; the check reads ``dst_name``, not the key."""
    _store()
    edges, _ = engine.private_marks([_edge("GSUN", "Douyin", "platforms, such as Douyin, and others")])
    assert edges[0]["private_mark"]["company_key"] == "bytedance"


def test_a_denied_name_never_gets_a_chip():
    """Row 10: PHVS's BRAIN is BRAIN Biotech; the funds hold Brain Corp."""
    _store()
    assert "brain" in config.PRIVATE_DENIED
    edges, review = engine.private_marks([_edge("PHVS", "BRAIN", "the 2016 BRAIN License")])
    assert "private_mark" not in edges[0] and review == []


def test_a_mark_under_a_million_dollars_says_nothing():
    _store()
    edges, review = engine.private_marks([_edge("GRFS", "Hologic", "Hologic is our partner")])
    assert "private_mark" not in edges[0] and review == []


def test_a_name_off_the_allow_list_waits_for_avos_mark():
    """Round 4 P1, avo's card of 6 Dec 2026 20:51: a new key is listed with its pairs, never chipped."""
    _store()
    assert "newco robotics" not in config.PRIVATE_ALLOWED
    edges, review = engine.private_marks([_edge("ABC", "Newco Robotics, Inc.", "we buy arms from Newco Robotics")])
    assert "private_mark" not in edges[0]
    assert [(r["company_key"], [p["src"] for p in r["pairs"]]) for r in review] == [("newco robotics", ["ABC"])]


def test_a_held_key_that_starts_with_a_chip_companys_key_is_listed_and_not_joined():
    """#3023: a second spelling is for a person to judge; one marked wrong is not listed again."""
    _store()
    con = duckdb.connect(str(serving.live_path("ownership")))
    for key, value in (("anthropic robotics", 7e6), ("anthropical", 8e6)):
        con.execute("INSERT INTO fund_private_holding (quarter, company_key, funds, value_usd) VALUES "
                    "('2026q3', ?, 2, ?)", [key, value])
    con.close()
    assert [(r["chip"], r["company_key"], r["value_usd"]) for r in engine.private_spellings()] == [
        ("anthropic", "anthropic robotics", 7e6)]
    edges, _ = engine.private_marks([_edge("BNAI", "Anthropic", "such as Anthropic")])
    assert edges[0]["private_mark"]["value_usd"] == 15_726e6


def test_a_key_marked_wrong_is_not_listed_as_a_second_spelling(monkeypatch):
    _store()
    monkeypatch.setattr(config, "PRIVATE_ALLOWED", frozenset({"newco"}))
    assert [r["company_key"] for r in engine.private_spellings()] == ["newco robotics"]
    monkeypatch.setitem(config.PRIVATE_DENIED, "newco robotics", "another company")
    assert engine.private_spellings() == []


def test_a_resolved_edge_is_left_alone_and_the_stored_edge_is_not_changed():
    _store()
    listed = _edge("NXPI", "Anthropic", "Anthropic", dst_ticker="ANTH")
    private = _edge("BNAI", "Anthropic", "such as Anthropic")
    edges, _ = engine.private_marks([listed, private])
    assert "private_mark" not in edges[0] and "private_mark" not in private


def test_the_focal_graph_carries_the_mark_to_the_page():
    _store()
    edges, _ = engine.private_marks([_edge("BNAI", "Anthropic", "such as Anthropic")])
    link = engine.focal_graph(edges, "BNAI", depth=1)["links"][0]
    assert link["private_mark"]["company_name"] == "ANTHROPIC PBC"


def test_no_store_means_no_chip():
    edges, review = engine.private_marks([_edge("BNAI", "Anthropic", "such as Anthropic")])
    assert "private_mark" not in edges[0] and review == []


def test_a_company_that_has_listed_gets_no_chip():
    """avo, 6 Dec 2026 23:03: "antropic borsaya girdi yeni". Once the spine names the company, the funds' last
    private mark is no private-company figure any more, even before the edge itself resolves to the ticker."""
    _store()
    scaffold.create_empty("spine")
    con = duckdb.connect(str(serving.live_path("spine")))
    con.execute("INSERT INTO security (ticker, cik, name) VALUES ('ANTH', '0000000001', 'Anthropic, PBC')")
    con.close()
    edges, review = engine.private_marks([_edge("BNAI", "Anthropic", "models from providers such as Anthropic"),
                                          _edge("GSUN", "Douyin", "platforms, such as Douyin")])
    assert "private_mark" not in edges[0] and review == []
    assert edges[1]["private_mark"]["company_key"] == "bytedance", "an unlisted company keeps its chip"
