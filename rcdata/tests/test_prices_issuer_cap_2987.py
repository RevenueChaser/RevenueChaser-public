"""#2987: ``issuer_market_cap`` counts the issuer's common stock only. Every listed class with a cap was in the sum, so
MSTR read 38.5 bn instead of 26.5 (four preferreds), and an ADR whose own cap is unknown (PSNY) read its warrant's."""
from __future__ import annotations

import pytest

from revenuechaser.rcdata import serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.prices import actions, bars

from .prices_fixture import write_spine
from .test_prices_serving import (  # noqa: F401 (``env`` is autouse)
    ALL, DAYS, RAW, WEEK_SPINE, _bars_answer, _q, _shares_and_floats, env, seed_tpci)

CIKS = {"500001": "5000001", "500002": "5000002", "500003": "5000003"}
#: id: (ticker, the spine's type or "" for a class the spine lacks, Compustat's tpci, close, shares)
LISTED = {
    "500001:01": ("MSTX", "common", "0", 100.0, 1_000_000),
    "500001:02": ("MSTX-PA", "preferred", "1", 90.0, 200_000),
    "500001:03": ("MSTX-PB", "", "1", 80.0, 300_000),            # a preferred only Compustat has
    "500001:04": ("MSTXL", "etp", "R", 25.0, 400_000),           # a listed note, which the spine types etp
    "500001:05": ("MSTX-PC", "preferred", "0", 70.0, 500_000),       # the spine's type wins over Compustat's
    "500001:06": ("MSTX-X", "", None, 60.0, 600_000),              # nobody has a type for it
    "500002:01": ("PSNX", "adr", "F", 1.0, 2_000_000_000),
    "500002:02": ("PSNXW", "", "2", 0.1, 20_000_000),            # its warrant: the only class with a cap
    "500003:01": ("DUAX", None, "0", 10.0, 5_000_000),           # untyped in the spine: Compustat's type decides
    "500003:02": ("DUAX-B", "common", None, 11.0, 6_000_000),    # typed in the spine: Compustat need not know it
    "500003:03": ("DUAX-PA", "preferred", "1", 20.0, 1_000_000),
}


@pytest.fixture
def cap(http_mock):
    serving.live_path("spine").unlink()                          # the autouse fixture wrote the plain spine
    write_spine(WEEK_SPINE + [
        {"ticker": t, "cik": CIKS[sid[:6]], "name": t, "exchange": "NYSE", "tier": "A", "security_type": kind,
         "gvkey": sid[:6], "iid": sid[7:], "composite_figi": None}
        for sid, (t, kind, *_) in LISTED.items() if kind != ""])
    series = {t: [close] * len(DAYS) for t, _, _, close, _ in LISTED.values()}
    _bars_answer(http_mock, {**RAW, **series}, {**ALL, **series})
    _shares_and_floats(extra={sid: (t, [(d, close) for d in DAYS], shares)
                              for sid, (t, _, _, close, shares) in LISTED.items()})
    seed_tpci({sid: tpci for sid, (_, _, tpci, *_) in LISTED.items() if tpci})
    base.run_request({"dataset": actions.NAME, "params": {"as_of": "2026-10-27"}})
    base.run_request({"dataset": bars.NAME, "params": {"as_of": "2026-10-27"}})
    return {r["security_id"]: r for r in _q("SELECT * FROM market_cap_daily WHERE session_date = ?", [DAYS[-1]])}


def test_only_the_common_stock_is_in_the_issuer_cap(cap):
    ids = [sid for sid in LISTED if sid.startswith("500001:")]
    assert {sid: cap[sid]["issuer_market_cap"] for sid in ids} == {sid: pytest.approx(100e6) for sid in ids}
    # Nothing is dropped (S18): the others keep their rows and their own caps.
    assert [cap[sid]["market_cap"] for sid in ids] == [pytest.approx(v) for v in (100e6, 18e6, 24e6, 10e6, 35e6, 36e6)]


def test_an_adr_with_no_cap_does_not_take_its_warrants(cap):
    assert cap["500002:02"]["market_cap"] == pytest.approx(2e6)
    assert cap["500002:01"]["issuer_market_cap"] is None and cap["500002:02"]["issuer_market_cap"] is None


def test_two_common_classes_are_summed_by_the_spines_type_or_compustats(cap):
    both = pytest.approx(10.0 * 5_000_000 + 11.0 * 6_000_000)
    assert cap["500003:01"]["issuer_market_cap"] == both and cap["500003:02"]["issuer_market_cap"] == both
