"""#3321: ``issuer_market_cap`` counts the whole company, also a class that does not trade but has a claim on it (Dell's
Class A and B, the units an Up-C exchanges for its Class A), and leaves out one that only votes (DraftKings' Class B)."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.rcdata import ops, read
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.prices import actions, bars, cover_shares, serving as prices_serving, stage

from .test_prices_serving import (  # noqa: F401 (``env`` is autouse)
    DAYS, FLG, _q, _shares_and_floats, env)
from .test_prices_sources import GOOG_URL, TUE, _ctx, _sec_routes

A, B, C = (f"us-gaap:CommonClass{x}Member" for x in "ABC")
COMMON = "us-gaap:CommonStockMember"
BASIC = "WeightedAverageNumberOfSharesOutstandingBasic"
YEAR = ("2025-01-01", "2025-12-31")


def _facts(shares: dict, title="Class A Common Stock", titles=None, symbols=None, per_share=(), owned=()) -> dict:
    return {"shares": [{"class_member": m, "shares": n} for m, n in shares.items()], "symbols": symbols or {},
            "titles": titles or {"": title}, "per_share": [[n, m, *YEAR, v] for n, m, v in per_share],
            "owned": list(owned)}


def _said(facts: dict) -> dict:
    return {m: (c["listed"], c["per_share"], c["proof"], c["partner"]) for m, c in cover_shares.class_claims(facts).items()}


LISTED = (True, None, None, None)
UNPROVEN = (False, None, None, None)


# The counts and numbers are the companies' own, of their annual reports for 2025 (millions).
@pytest.mark.parametrize("facts, want", [
    # Levi: the weighted count is both classes together
    (_facts({A: 103.7, B: 286.7}, per_share=[(BASIC, "", 395.5)]), {A: LISTED, B: (False, 1.0, "total", False)}),
    # TKO, an Up-C: only the diluted count holds the units
    (_facts({A: 77.97, B: 116.16}, per_share=[(BASIC, "", 80.8), (cover_shares.WEIGHTED[1], "", 194.0)]),
     {A: LISTED, B: (False, 1.0, "total", True)}),
    # Ryan Specialty, an Up-C: no count, the parent owns 49.1 % of the partnership
    (_facts({A: 129.68, B: 134.51}, per_share=[(BASIC, A, 127.3)], owned=[0.491, 0.509]),
     {A: LISTED, B: (False, 1.0, "owned", True)}),
    # Hershey: Class B earns less a share (its dividend is lower) and converts one for one
    (_facts({COMMON: 148.1, B: 54.6}, title="Common Stock, one dollar par value",
            per_share=[("EarningsPerShareBasic", COMMON, 4.50), ("EarningsPerShareBasic", B, 4.20)]),
     {COMMON: LISTED, B: (False, 1.0, "eps", False)}),
    # Visa: a Class C share is four Class A shares
    (_facts({A: 1687.6, C: 8.9}, titles={A: "Class A common stock"},
            per_share=[("EarningsPerShareBasic", A, 10.22), ("EarningsPerShareBasic", C, 40.88)]),
     {A: LISTED, C: (False, pytest.approx(4.0), "eps", False)}),
    # DraftKings: Class B only votes, and no number counts it
    (_facts({A: 493.0, B: 393.0}, per_share=[(BASIC, "", 495.0)]), {A: LISTED, B: UNPROVEN}),
    # Dell lists its Class C
    (_facts({C: 318.4, A: 276.7, B: 50.6}, title="Class C Common Stock, par value of $0.01 per share",
            per_share=[(BASIC, "", 668.0)]),
     {C: LISTED, A: (False, 1.0, "total", False), B: (False, 1.0, "total", False)}),
    # a title that names no class is Class A's when every member names one (Dick's)
    (_facts({A: 65.5, B: 23.6}, title="Common Stock, $0.01 par value", per_share=[(BASIC, "", 88.0)]),
     {A: LISTED, B: (False, 1.0, "total", False)}),
    # the filer's member for both classes together is no class (Zeta)
    (_facts({"zeta:CommonClassAAndCommonClassBMember": 244.12, A: 220.48, B: 23.64}, per_share=[(BASIC, "", 243.0)]),
     {"zeta:CommonClassAAndCommonClassBMember": (False, None, "no share class", None), A: LISTED,
      B: (False, 1.0, "total", False)}),
    # a warrant is no class, whatever a count says
    (_facts({COMMON: 100.0, "x:PreFundedWarrantsMember": 40.0}, title="Common Stock", per_share=[(BASIC, "", 140.0)]),
     {COMMON: LISTED, "x:PreFundedWarrantsMember": (False, None, "no share class", None)}),
    # a class too small to tell from noise in the count
    (_facts({A: 100.0, B: 3.0}, per_share=[(BASIC, "", 103.0)]), {A: LISTED, B: UNPROVEN}),
])
def test_which_class_trades_and_which_other_has_a_claim(facts, want):
    assert _said(facts) == want


def test_a_class_read_by_hand_has_a_claim_and_the_one_that_only_votes_beside_it_has_none():
    """Rumble: its Class C stands for shares exchangeable one for one, its Class D "not entitled to receive dividends"."""
    facts = _facts({A: 215.7, C: 123.7, "rum:ClassDCommonStockMember": 95.8}, titles={A: "Class A common stock"})
    got = {m: (c["per_share"], c["proof"]) for m, c in cover_shares.class_claims(facts, "1830081").items()}
    assert got == {A: (None, None), C: (1.0, "read"), "rum:ClassDCommonStockMember": (None, None)}
    assert _said(facts)[C] == UNPROVEN                       # another company's Class C


def test_a_filing_read_before_its_titles_were_kept_says_nothing():
    facts = _facts({A: 1.0, B: 1.0})
    del facts["titles"]
    assert cover_shares.class_claims(facts) == {}
    assert cover_shares.class_claims(_facts({A: 1.0})) == {}


def _instance(eps: str = "") -> bytes:
    """Alphabet's 10-Q with a 12(b) title and the facts ``eps`` adds after the cover's."""
    from .prices_fixture import goog_instance
    return goog_instance().replace(b"</xbrli:xbrl>", (
        f'<dei:Security12bTitle contextRef="d-0">Class A Common Stock</dei:Security12bTitle>{eps}</xbrli:xbrl>').encode())


EPS_B = ('<us-gaap:EarningsPerShareBasic contextRef="d-0" unitRef="x">2.5</us-gaap:EarningsPerShareBasic>'
         '<us-gaap:EarningsPerShareBasic contextRef="d-1" unitRef="x">2.5</us-gaap:EarningsPerShareBasic>'
         '<us-gaap:MinorityInterestOwnershipPercentageByParent contextRef="sub" unitRef="x">0.9'
         '</us-gaap:MinorityInterestOwnershipPercentageByParent>')


def test_the_instance_gives_the_titles_the_per_share_facts_and_the_percentages():
    facts = cover_shares.cover_facts(_instance(EPS_B))
    assert facts["titles"] == {A: "Class A Common Stock"} and facts["owned"] == [0.9]
    assert facts["per_share"] == [["EarningsPerShareBasic", m, "2026-01-01", "2026-06-30", 2.5] for m in (A, B)]
    assert _said(facts)[B] == (False, 1.0, "eps", False)


def test_a_filing_stored_before_is_read_again_once_and_the_annual_report_asked_for_once(http_mock, monkeypatch):
    monkeypatch.setattr(cover_shares, "FILL_PER_RUN", 0)
    _sec_routes(http_mock)
    raws = cover_shares.DATASET.fetch(_ctx(cover_shares.NAME), TUE)
    [raw] = raws                                                 # as a run before #3321 left it
    body = base.read_raw_json(raw)
    for key in ("titles", "per_share", "owned"):
        del body["facts"][key]
    body["fetched_at"] -= 1
    base.write_raw_json(raw, body)
    [path] = cover_shares.DATASET.to_parquet_all(_ctx(cover_shares.NAME), raws)
    assert {r["listed"] for r in stage.read_rows(path)} == {None}
    http_mock.routes.insert(0, (GOOG_URL, _instance(EPS_B), 200, {}))      # the first route that fits answers

    before = len(http_mock.requests)
    raws = cover_shares.DATASET.fetch(_ctx(cover_shares.NAME, "r2"), TUE)
    assert [p.name for p in raws] == [raw.name]
    cover_shares.DATASET.to_parquet_all(_ctx(cover_shares.NAME, "r2"), raws)
    got = {r["class_member"]: (r["listed"], r["per_share"], r["proof"], r["partner"]) for r in stage.read_rows(path)}
    assert got == {A: LISTED, "goog:CapitalClassCMember": LISTED, B: (False, 1.0, "eps", False)}
    assert len(http_mock.requests) == before + 2                 # the submissions file (no 10-K in it) and the filing

    assert cover_shares.DATASET.fetch(_ctx(cover_shares.NAME, "r3"), TUE) == []
    assert len(http_mock.requests) == before + 2


# ── The cap ──────────────────────────────────────────────────────────────────────────────────────────────────

def _cover(cik: str, accession: str, classes, as_of=date(2026, 8, 1), filed=date(2026, 10, 20), form="10-Q",
           partner=False) -> None:
    """Cover rows of one filing. ``classes``: ``(member, symbol, shares, listed, per_share, proof)``."""
    base.upsert_partition([{"cik": cik, "accession": accession, "form": form, "filed": filed, "period_end": None,
                            "class_member": m, "symbol": s, "shares": n, "as_of": as_of, "listed": listed,
                            "per_share": per, "proof": proof, "partner": per and partner, "source_as_of": date(2026, 10, 27), "fetched_at": 2.0,
                            "run_id": "claims"} for m, s, n, listed, per, proof in classes],
                          cover_shares.SCHEMA, cover_shares.KEY, cover_shares.partition_path(2026))


GOOG_CLASSES = [(A, "GOOGL", 5.8e9, True, None, None), ("goog:CapitalClassCMember", "GOOG", 5.45e9, True, None, None)]


def _build() -> None:
    base.run_request({"dataset": actions.NAME, "params": {"as_of": "2026-10-27"}})
    row = base.run_request({"dataset": bars.NAME, "params": {"as_of": "2026-10-27"}})
    assert row["result"] != "failed", row


def _caps(security_id: str) -> dict:
    return {r["session_date"]: r for r in _q("SELECT * FROM market_cap_daily WHERE security_id = ?", [security_id])}


def _unproven() -> list[str]:
    return [i["key"] for i in ops.open_issues_of_kind(prices_serving.NAME, "unlisted_class_unproven")]


def test_a_proven_class_counts_at_the_price_of_the_largest_listed_one():
    _shares_and_floats()
    _cover("1652044", "0001652044-26-000071", [*GOOG_CLASSES, (B, None, 0.86e9, False, 1.0, "eps")], as_of=date(2026, 7, 17))
    _build()
    listed, unlisted = 255.0 * 5.8e9 + 256.0 * 5.45e9, 255.0 * 0.86e9
    for sid in ("160329:01", "160329:03"):
        row = _caps(sid)[DAYS[-1]]
        assert row["unlisted_market_cap"] == pytest.approx(unlisted)
        assert row["issuer_market_cap"] == pytest.approx(listed + unlisted)
    assert _caps("160329:01")[DAYS[-1]]["partner_market_cap"] is None
    assert _caps("160329:01")[DAYS[-1]]["market_cap"] == pytest.approx(255.0 * 5.8e9)      # the class's own is its own
    got = read.latest_market(["GOOGL", "AAPL"])
    assert got["GOOGL"]["unlisted_market_cap"] == pytest.approx(unlisted) and got["AAPL"]["unlisted_market_cap"] is None
    assert _unproven() == []


def test_an_unproven_class_stays_out_and_is_named():
    _shares_and_floats()
    _cover("1652044", "0001652044-26-000071", [*GOOG_CLASSES, (B, None, 0.86e9, False, None, None),
                                               ("goog:WarrantsMember", None, 5e9, False, None, "no share class")],
           as_of=date(2026, 7, 17))
    _build()
    row = _caps("160329:01")[DAYS[-1]]
    assert row["issuer_market_cap"] == pytest.approx(255.0 * 5.8e9 + 256.0 * 5.45e9) and row["unlisted_market_cap"] is None
    assert _unproven() == [f"1652044:{B}"]


def test_a_class_proven_by_the_annual_report_counts_on_a_later_cover_that_says_nothing():
    _shares_and_floats()
    _cover("1652044", "0001652044-26-000010", [*GOOG_CLASSES, (B, None, 0.9e9, False, 2.0, "eps")],
           as_of=date(2026, 1, 20), filed=date(2026, 2, 1), form="10-K")
    _cover("1652044", "0001652044-26-000071", [*GOOG_CLASSES, (B, None, 0.86e9, False, None, None)],
           as_of=date(2026, 7, 17))
    _build()
    assert _caps("160329:01")[DAYS[-1]]["unlisted_market_cap"] == pytest.approx(2.0 * 0.86e9 * 255.0)
    assert _unproven() == []


def test_the_count_moves_over_a_split_as_the_listed_class_does():
    """Flagstar's 1-for-3 of the 22nd: a cover of 2 August counts the unlisted class in the old shares."""
    _shares_and_floats()
    _cover("910073", "0000910073-26-000011", [(A, "FLG", 1.245e9, True, None, None), (B, None, 0.3e9, False, 1.0, "total")],
           as_of=date(2026, 8, 2))
    _build()
    caps = _caps(FLG)
    assert caps[DAYS[1]]["unlisted_market_cap"] == pytest.approx(0.3e9 * 12.1)
    assert caps[DAYS[-1]]["unlisted_market_cap"] == pytest.approx(0.1e9 * 37.5)
    assert caps[DAYS[-1]]["issuer_market_cap"] == pytest.approx((0.415e9 + 0.1e9) * 37.5)


def test_a_cover_whose_listed_count_is_not_the_stored_one_adds_nothing():
    """Half of the class behind the listed cap: the cover is of another basis, so its unlisted count is not added."""
    _shares_and_floats()
    _cover("1652044", "0001652044-26-000080", [(A, None, 2.9e9, True, None, None), (B, None, 0.86e9, False, 1.0, "eps")],
           as_of=date(2026, 9, 1), filed=date(2026, 10, 21))
    _build()
    row = _caps("160329:01")[DAYS[-1]]
    assert row["unlisted_market_cap"] is None and row["issuer_market_cap"] == pytest.approx(255.0 * 5.8e9 + 256.0 * 5.45e9)


def test_a_later_cover_without_the_class_stops_counting_it():
    _shares_and_floats()
    _cover("1652044", "0001652044-26-000071", [*GOOG_CLASSES, (B, None, 0.86e9, False, 1.0, "eps")], as_of=date(2026, 7, 17))
    _cover("1652044", "0001652044-26-000090", GOOG_CLASSES, as_of=DAYS[3], filed=DAYS[4])
    _build()
    caps = _caps("160329:01")
    assert caps[DAYS[2]]["unlisted_market_cap"] == pytest.approx(252.0 * 0.86e9)
    assert caps[DAYS[3]]["unlisted_market_cap"] is None


def test_the_units_of_a_partnership_are_told_apart():
    """An Up-C's units are in the cap, and named: the company's net income leaves their part out."""
    _shares_and_floats()
    _cover("1652044", "0001652044-26-000071", [*GOOG_CLASSES, (B, None, 0.86e9, False, 1.0, "owned")],
           as_of=date(2026, 7, 17), partner=True)
    _build()
    row = read.latest_market(["GOOGL"])["GOOGL"]
    assert row["partner_market_cap"] == row["unlisted_market_cap"] == pytest.approx(255.0 * 0.86e9)
