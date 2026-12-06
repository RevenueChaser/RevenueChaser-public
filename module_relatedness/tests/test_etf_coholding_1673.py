"""#1673: the peer row's ETF co-holding column (narrow spine funds only; the score does not read it)."""
from __future__ import annotations

from revenuechaser.module_relatedness import config, engine
from revenuechaser.rcdata import read


def _held(monkeypatch, held):
    monkeypatch.setattr(read, "etf_holding_tickers", lambda etfs=None: held)


def test_count_and_jaccard_over_narrow_funds_only(monkeypatch):
    broad = {f"T{i}" for i in range(config.COHOLD_MAX_HOLDINGS)} | {"JPM", "BAC", "NVDA"}   # one over the cap
    _held(monkeypatch, {"KBE": {"JPM", "BAC", "WFC"}, "KRE": {"JPM", "BAC"}, "XLF": {"JPM", "V"},
                        "VTI": broad, "EMPTY": set()})
    peers = {"JPM": [{"peer": "BAC"}, {"peer": "V"}, {"peer": "NVDA"}, {"peer": "AAPL"}]}
    engine._attach_peer_coholding(peers)
    bac, v, nvda, aapl = peers["JPM"]
    assert (bac["etf_coheld"], bac["etf_jaccard"]) == (2, round(2 / 3, 4))   # KBE+KRE of KBE, KRE, XLF
    assert (v["etf_coheld"], v["etf_jaccard"]) == (1, round(1 / 3, 4))
    assert "etf_coheld" not in nvda and "etf_jaccard" not in nvda            # only the broad fund holds both
    assert "etf_coheld" not in aapl                                          # in no fund


def test_a_carried_row_loses_a_stale_value(monkeypatch):
    _held(monkeypatch, {"KBE": {"JPM"}, "SMH": {"BAC"}})
    peers = {"JPM": [{"peer": "BAC", "etf_coheld": 3, "etf_jaccard": 0.5}]}
    engine._attach_peer_coholding(peers)
    assert peers["JPM"] == [{"peer": "BAC"}]


def test_a_failed_read_leaves_the_rows(monkeypatch):
    def boom(etfs=None):
        raise RuntimeError("no spine")
    monkeypatch.setattr(read, "etf_holding_tickers", boom)
    peers = {"JPM": [{"peer": "BAC", "score": 0.5}]}
    engine._attach_peer_coholding(peers)
    assert peers == {"JPM": [{"peer": "BAC", "score": 0.5}]}
