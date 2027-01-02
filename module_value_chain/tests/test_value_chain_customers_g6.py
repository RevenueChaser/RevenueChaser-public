"""Value Chain reads ``customer_share`` (G6, build plan PR 20).

The annual report's inline XBRL names its major customers and their share of revenue (``customer_share``, served
by ``sec/filings``). On the fundamentals layer a named customer the alias list knows becomes a ``customer`` edge of
the filer with that share, whatever the Item 1 text says: since #748 the text is not scanned for edges, so a share
sentence or a keyword near the same name changes nothing. An anonymised customer ("Customer A") names no company and
is no edge. Off the layer a filing gives no edge. The selection version moves with what a run's edges carry.
"""
from __future__ import annotations

import pytest

from revenuechaser.core import fundamentals_layer, rawstore
from revenuechaser.core.providers import sec_edgar
from revenuechaser.module_value_chain import engine
from revenuechaser.rcdata.build.fundamentals import companyfacts, filings
from revenuechaser.rcdata.tests import fund_fixture as fx
from revenuechaser.rcdata.tests.conftest import http_mock, market_roots  # noqa: F401  (fixtures)


def _ten_k_naming_apple() -> str:
    """The fixture's inline-XBRL 10-K with Apple (12% of revenue) and an anonymised Customer B (11%)."""
    html = fx.ixbrl_10k().replace("msft:CustomerAMember", "msft:AppleIncMember")
    return html.replace('contextRef="c-cust24"', 'contextRef="c-custb25"').replace(
        "</ix:resources>", fx._ctx("c-custb25", "2024-07-01", "2025-06-30",
                                   {**fx.CUSTOMER_DIMS, "srt:MajorCustomersAxis": "msft:CustomerBMember"})
        + "</ix:resources>", 1)


@pytest.fixture
def layer(monkeypatch, http_mock):  # noqa: F811
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    fx.spine()
    fx.sec_routes(http_mock, {"789019": fx.msft_facts()})
    fx.filing_routes(http_mock, {"789019": fx.submissions(789019, fx.MSFT_FILINGS, "MICROSOFT CORP")},
                     {"msft-10k.htm": _ten_k_naming_apple(), "msft-def14a.htm": fx.proxy()})
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-26")
    fx.run(filings.NAME, mode="backfill", to="2026-10-28")
    assert fundamentals_layer.reads_layer()
    assert {r[0] for r in fx.q("SELECT customer FROM customer_share")} == {"Apple Inc", "Customer B"}
    # These tests write the filing's text themselves; the layer's own text is test_value_chain_layer_corpus's.
    monkeypatch.setattr(engine, "_corpus_batches", lambda: iter([rawstore.get_all("chain_filings")]))
    return http_mock


def _filing(text: str) -> None:
    rawstore.write_rows("chain_filings", [{"ticker": "MSFT", "cik": "789019", "form": "10-K", "filed": "2025-07-30",
                                           "accession": fx.K25, "primary_doc": "u", "item_text": text,
                                           "quality": "ok", "fetched_at": 1.0}])


def _customers(edges, relations=("customer", "supplier")):
    """MSFT's edges to Apple in ``relations``."""
    return [e for e in edges if e["src"] == "MSFT" and e["dst_ticker"] == "AAPL" and e["relation"] in relations]


def test_a_named_xbrl_customer_is_an_edge_with_its_share(layer):
    _filing("We build cloud software for enterprises around the world.")
    (edge,) = _customers(engine.build_edges())
    assert edge["relation"] == "customer" and edge["share_pct"] == pytest.approx(12.0)
    assert edge["filed"] == "2025-07-30" and "12%" in edge["snippet"] and "Apple Inc" in edge["snippet"]
    assert not [e for e in engine.build_edges() if "Customer B" in (e.get("dst_name") or "")]


@pytest.mark.parametrize("text", [
    "Sales to Apple and Dell accounted for 20% and 15% of our net sales.",     # a joint sentence
    "Direct sales to Apple accounted for 29.8% of our net sales.",              # a share of Apple's own
])
def test_a_share_sentence_in_the_text_does_not_touch_the_xbrl_edge(layer, text):
    """#748: the filer's tagged 12% is the edge; the sentence path that used to overwrite it is gone."""
    _filing(text)
    (edge,) = _customers(engine.build_edges())
    assert edge["share_pct"] == pytest.approx(12.0) and edge["source"] == "xbrl" and "Annual report XBRL" in edge["snippet"]


def test_a_keyword_guess_gives_way_to_the_xbrl_customer(layer):
    _filing("We compete with suppliers such as Apple in some markets.")
    edges = _customers(engine.build_edges())
    assert [(e["relation"], e["share_pct"]) for e in edges] == [("customer", pytest.approx(12.0))]


def test_off_the_layer_nothing_changes():
    _filing("We build cloud software for enterprises around the world.")
    assert _customers(engine.build_edges(), relations=("customer", "supplier", "other")) == []




def test_a_filing_without_text_still_gives_its_xbrl_customers(layer):
    rawstore.write_rows("chain_filings", [{"ticker": "MSFT", "cik": "0000789019", "form": "10-K", "filed": "",
                                           "accession": "", "primary_doc": "", "item_text": "", "quality": "missing",
                                           "fetched_at": 1.0}])
    (edge,) = _customers(engine.build_edges())
    assert edge["share_pct"] == pytest.approx(12.0)


def test_only_one_named_other_company_is_an_edge_and_the_filings_own_biggest_share_wins():
    rows = [{"customer": "Microsoft Corp", "share": 0.3}, {"customer": "Apple and Dell", "share": 0.25},
            {"customer": "Apple Inc", "share": 0.12, "period_end": "2025-06-30", "source": "wrds/segments"},
            {"customer": "Apple Inc.", "share": 0.10, "source": "sec/filings"}, {"customer": "Apple", "share": 0.08,
             "source": "sec/filings"}, {"customer": "Customer A", "share": 0.4}]
    (edge,) = engine._xbrl_customer_edges("MSFT", rows)
    assert (edge["dst_ticker"], edge["share_pct"], edge["source"]) == ("AAPL", 10.0, "xbrl")      # not Compustat's 12


def test_a_compustat_customer_is_not_called_the_filings_xbrl():
    """#2637: the row says Compustat."""
    rows = [{"customer": "Apple Inc", "customer_type": "COMPANY", "share": 0.12, "period_end": "2025-06-30",
             "source": "wrds/segments"}]
    (edge,) = engine.filing_edges("MSFT", "", "2025-07-30", rows)
    assert (edge["source"], edge["share_pct"]) == ("compustat", 12.0)
    assert edge["snippet"] == ("Compustat customer data: Apple Inc 12% of revenue (fiscal year ending 2025-06-30; "
                               "customer sales over the SEC annual revenue)")


def test_the_filings_confirmed_share_wins_over_compustats_3304():
    """AMT to AT&T: Compustat has 9.92 % and 7.08 %, one row per business line, and the board showed the first; the filing
    says 17 %. A profile only holds shares two sources give alike (#2928). Without one, Compustat's share stays. The same
    figures here with two companies the alias table knows."""
    rows = [{"customer": "Apple Inc", "customer_type": "COMPANY", "share": s, "period_end": "2025-12-31",
             "source": "wrds/segments"} for s in (0.0992, 0.0708)]
    (edge,) = engine.filing_edges("MSFT", "", "2026-02-24", rows)
    assert (edge["dst_ticker"], edge["source"], edge["share_pct"]) == ("AAPL", "compustat", 9.92)
    stated = {**edge, "source": "profile", "share_pct": 17.0, "snippet": "Apple 17%"}
    tagged = {**edge, "source": "xbrl", "share_pct": 16.0}
    named = {**stated, "share_pct": None}
    for profile, want in ((stated, stated), (named, edge)):
        assert engine._one_per_pair(engine.merge_profile([edge], [profile])) == [want]
        assert engine._one_per_pair([edge, profile]) == engine._one_per_pair([profile, edge]) == [want], "two stored rows"
    assert engine._one_per_pair(engine.merge_profile([tagged], [stated])) == [tagged], "the filer's own tag stays first"


def test_a_filers_own_short_name_is_the_company_it_defines_3359():
    """HPK's 10-K defines "Delek" as DK Trading & Supply, LLC, a unit of Delek US; the board showed both with 82 %. Devon
    writes "Delek" for Delek Logistics, so the word alone is nobody's ticker."""
    names = engine.aliases.spine_names([
        {"ticker": "DK", "name": "Delek US Holdings, Inc.", "cik": "1694426", "tier": "A", "security_type": "common"},
        {"ticker": "DKL", "name": "Delek Logistics Partners, LP", "cik": "1552797", "tier": "A", "security_type": "mlp"}])

    def tickers(filer, tagged, said):
        tag = {"customer": tagged, "share": 0.82, "period_end": "2025-12-31", "source": "sec/filings"}
        filed = engine.filing_edges(filer, "", "2026-03-11", [tag], names)
        named = engine.profile_edges(filer, {"customers": [{"name": said, "share": 0.82}]}, "2026-03-11", names)
        return sorted(e["dst_ticker"] for e in engine._one_per_pair(engine.merge_profile(filed, named)))

    assert tickers("HPK", "DK Trading & Supply, LLC", "Delek") == ["DK"]
    assert tickers("DVN", "Delek Logistics Partners, LP", "Delek") == ["DKL"]
    assert tickers("DVN", "DK Trading & Supply, LLC", "Delek") == ["", "DK"]


def test_allisons_daimler_is_the_truck_maker_3521():
    """Allison's tag says "Daimler Ag" and means Daimler Truck, which has no line here: the row keeps its share and
    has no ticker. Magna's is the car maker."""
    names = engine.aliases.spine_names([{"ticker": "MBGAF", "name": "DAIMLER AG", "tier": "C", "security_type": "common"}])
    tag = {"customer": "Daimler Ag", "share": 0.18, "period_end": "2025-12-31", "source": "sec/filings"}
    profile = {"customers": [{"name": "Daimler AG"}]}           # no confirmed share: the 18 % is the tag's
    for filer, ticker in (("ALSN", ""), ("MGA", "MBGAF")):
        (edge,) = engine._one_per_pair(engine.merge_profile(engine.filing_edges(filer, "", "2026-02-20", [tag], names),
                                                            engine.profile_edges(filer, profile, "2026-02-20", names)))
        assert (edge["dst_ticker"], edge["share_pct"], edge["source"]) == (ticker, 18.0, "xbrl")


def test_a_compustat_customer_without_a_ticker_is_not_the_governments_row_3521(monkeypatch):
    """Compustat's Daimler at Allison has no ticker, as its US-government row. A government share the profile states says
    nothing about Daimler, and a Daimler row too old for a share has no figure to compare."""
    def rows(period_end, *companies):
        compustat = {"period_end": period_end, "source": "wrds/segments"}
        return ([{**compustat, "customer": c, "customer_type": "COMPANY", "share": 0.18} for c in companies]
                + [{**compustat, "customer": "U.S. Government", "customer_type": "GOVDOM", "share": 0.08}])

    def board(found):
        stated = {"customers": [{"name": "U.S. Government", "share": 0.08}]}
        named = engine.profile_edges("ALSN", engine._with_shares(stated, [], {}, "ALSN"), "2026-02-20", {})
        edges = engine._one_per_pair(engine.merge_profile(engine._agreed_government(found, named, stated), named))
        return {(e["dst_ticker"], e["dst_name"]): e["share_pct"] for e in edges}

    def filed(*a):
        return engine.filing_edges("ALSN", "", "2026-02-20", rows(*a), {})

    assert board(filed("2025-12-31", "Daimler AG")) == {("", "Daimler AG"): 18.0, ("", "US government"): 8.0}
    assert board(filed("2023-12-31", "Daimler AG")) == {("", "Daimler AG"): None, ("", "U.S. Government"): None}
    monkeypatch.setitem(engine.aliases.FILER_NAMES, ("ALSN", "ACME TRUCK"), None)
    assert set(board(filed("2025-12-31", "Daimler AG", "Acme Truck"))) == {
        ("", "Daimler AG"), ("", "Acme Truck"), ("", "US government")}, "each of two such customers is a row"


def test_tens_petco_is_not_the_pet_shop_3198():
    """The tanker owner's customer has the pet shop's name in Compustat; a pet food maker's customer is the shop."""
    names = {engine.aliases._key("Petco Health and Wellness"): "WOOF"}
    row = {"customer": "Petco Health and Wellness", "customer_type": "COMPANY", "share": 0.12,
           "period_end": "2025-12-31", "source": "wrds/segments"}
    assert engine._xbrl_customer_edges("TEN", [row], names) == []
    (edge,) = engine._xbrl_customer_edges("FRPT", [row], names)
    assert (edge["dst_ticker"], edge["share_pct"]) == ("WOOF", 12.0)
    profile = {"customers": [{"name": "Petco Health and Wellness", "share": 0.0326, "quote": "Petco 3.26 %"}]}
    (own,) = engine.profile_edges("TEN", profile, names=names)
    assert (own["dst_name"], own["dst_ticker"], own["share_pct"]) == ("Petco Health and Wellness", "", 3.26)
    assert engine.profile_edges("FRPT", profile, names=names)[0]["dst_ticker"] == "WOOF"


def test_tens_petco_is_not_the_pet_shop_3198():
    """The tanker owner's customer has the pet shop's name in Compustat; a pet food maker's customer is the shop."""
    names = {engine.aliases._key("Petco Health and Wellness"): "WOOF"}
    row = {"customer": "Petco Health and Wellness", "customer_type": "COMPANY", "share": 0.12,
           "period_end": "2025-12-31", "source": "wrds/segments"}
    assert engine._xbrl_customer_edges("TEN", [row], names) == []
    (edge,) = engine._xbrl_customer_edges("FRPT", [row], names)
    assert (edge["dst_ticker"], edge["share_pct"]) == ("WOOF", 12.0)
    profile = {"customers": [{"name": "Petco Health and Wellness", "share": 0.0326, "quote": "Petco 3.26 %"}]}
    (own,) = engine.profile_edges("TEN", profile, names=names)
    assert (own["dst_name"], own["dst_ticker"], own["share_pct"]) == ("Petco Health and Wellness", "", 3.26)
    assert engine.profile_edges("FRPT", profile, names=names)[0]["dst_ticker"] == "WOOF"


def test_a_share_of_nothing_is_no_edge_and_hides_none():
    zero = {"customer": "Apple Inc.", "share": 0.0, "period_end": "2025-06-30", "source": "sec/filings"}
    assert engine._xbrl_customer_edges("MSFT", [zero]) == []
    (edge,) = engine._xbrl_customer_edges("MSFT", [zero, {**zero, "share": 0.12, "source": "wrds/segments"}])
    assert (edge["source"], edge["share_pct"]) == ("compustat", 12.0)


def test_xbrl_customer_edges_and_filing_edges_carry_the_accession():
    rows = [{"customer": "Apple Inc", "share": 0.12, "period_end": "2025-06-30", "source": "sec/filings",
             "form": "10-K", "accession": "0000789019-25-000001"}]
    (edge,) = engine._xbrl_customer_edges("MSFT", rows)
    assert edge["accession"] == "0000789019-25-000001"
    (filed_edge,) = engine.filing_edges("MSFT", "", "2025-07-30", rows)
    assert filed_edge["accession"] == "0000789019-25-000001"


def test_a_sync_counts_the_customers_a_filing_does_not_name(layer):
    """D (owner, 17 Nov 2026): "Customer B" is no edge, but the sync records it so the row can say so."""
    _filing("We build cloud software for enterprises around the world.")
    info: dict = {}
    engine.build_edges(info)
    assert info["unnamed"] == {"MSFT": ["Customer B"]}


def test_a_sync_never_adds_compustats_unnamed_customers_to_the_filings(layer, monkeypatch):
    """#2637: Compustat's "One customer" is one the filing calls "Customer A" (WDC, DXCM and 20 more)."""
    _filing("We build cloud software for enterprises around the world.")

    def counted(*rows):
        monkeypatch.setattr(engine, "_stored_customers", lambda _rows: {"MSFT": [
            {"customer": n, "share": 0.2, "period_end": "2025-06-30", "source": source} for n, source in rows]})
        info: dict = {}
        engine.build_edges(info)
        return info["unnamed"]["MSFT"]

    compustat = ("One customer", "wrds/segments")
    filing = [("Customer A", "sec/filings"), ("Customer B", "sec/filings")]
    assert counted(compustat, *filing) == ["Customer A", "Customer B"]
    assert counted(compustat, filing[0]) == ["Customer A"]          # a tie: the filing's own label
    assert counted(compustat) == ["One customer"]


def test_an_xbrl_edge_carries_the_corpus_filing_date_not_a_period_end():
    """#2410, #2261 F1: a Compustat row has no document date; its period end (2021) is no filing date."""
    wrds = [{"customer": "Apple Inc", "share": 0.12, "period_end": "2021-12-31", "source": "wrds/segments"}]
    (edge,) = engine.filing_edges("MSFT", "", "2026-03-13", wrds)
    assert edge["filed"] == "2026-03-13" and "year ending 2021-12-31" in edge["snippet"]
    tagged = [{**wrds[0], "document_date": "2026-02-12", "period_end": "2025-12-31"}]
    (edge,) = engine.filing_edges("MSFT", "", "2026-03-01", tagged)
    assert edge["filed"] == "2026-03-01"


def test_a_share_of_an_older_year_goes_and_its_link_stays():
    """#2995: SRRK's 100 % for Gilead was fiscal 2021's, shown in 2026 as today's."""
    def edge(period, source="wrds/segments"):
        (e,) = engine.filing_edges("MSFT", "", "2026-03-13", [
            {"customer": "Apple Inc", "share": 0.12, "period_end": period, "source": source}])
        return e

    for source in ("wrds/segments", "sec/filings"):
        old = edge("2021-12-31", source)
        assert old["share_pct"] is None and old["dst_ticker"] == "AAPL" and "2021-12-31" in old["snippet"]
        assert edge("2025-12-31", source)["share_pct"] == 12.0
        assert edge("2025-02-06", source)["share_pct"] == 12.0, "400 days"
        assert edge("2025-02-05", source)["share_pct"] is None, "401 days"

    profile = {**old, "source": "profile", "share_pct": 30.0, "snippet": "our quote"}
    for pair in ([old, profile], [profile, old]):
        assert engine._one_per_pair(pair) == [profile], "a current share wins over an old row without one"
    assert engine._one_per_pair(engine.merge_profile([old], [profile])) == [profile]


def test_a_share_of_a_part_of_the_revenue_goes_and_its_link_stays():
    """#3086: PPLI tags Google with 99 % of its Search segment, 14 % of the whole."""
    part = {"customer": "Apple Inc", "share": 0.99, "period_end": "2025-12-31", "source": "sec/filings", "form": "10-K",
            "accession": "a", "benchmark": "part of revenue"}
    whole = {**part, "share": 0.14, "benchmark": "revenue"}
    (edge,) = engine.filing_edges("MSFT", "", "2026-03-13", [part])
    assert (edge["dst_ticker"], edge["share_pct"], edge["source"]) == ("AAPL", None, "xbrl")
    assert "99% of a part of the revenue" in edge["snippet"]
    for other in (whole, {**whole, "source": "wrds/segments"}):
        (edge,) = engine.filing_edges("MSFT", "", "2026-03-13", [part, other])
        assert edge["share_pct"] == 14.0
    government = {**part, "customer": "U.S. Government", "member": "x:USGovernmentMember"}
    (edge,) = engine.filing_edges("MSFT", "", "2026-03-13", [government])
    assert (edge["dst_name"], edge["share_pct"]) == ("US government", None)
    (edge,) = engine.filing_edges("MSFT", "", "2026-03-13", [government, {**government, "share": 0.2, "benchmark": "revenue"}])
    assert edge["share_pct"] == 20.0
