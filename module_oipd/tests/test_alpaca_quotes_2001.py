"""Issue #2001: Implied Probability Alpaca ``option_quote`` mapper, quote-time filter and source texts."""
from __future__ import annotations

import math
from datetime import date

import numpy as np
import pytest

from revenuechaser.module_oipd import engine, opd_math, report, uw_chain

# Tuesday 8 Dec 2026: EST (UTC-5), so 16:00 NY = 21:00:00Z and 16:15 NY = 21:15:00Z.
_ASOF = "2026-12-08"
_EXPIRY = "2027-01-15"
_SPOT = 100.0
_R = 0.04
_IV = 0.25
_STOCK_CUTOFF = "2026-12-08T16:00:00-05:00"
_ETF_CUTOFF = "2026-12-08T16:15:00-05:00"


def _occ(root: str, cp: str, strike: float, expiry: str = _EXPIRY) -> str:
    return f"{root}{expiry[2:4]}{expiry[5:7]}{expiry[8:10]}{cp}{int(round(strike * 1000)):08d}"


def _qrow(root: str, cp: str, strike: float, bid: float, ask: float, *,
          quote_at: str | None, quote_cutoff: str, quote_stale: bool = False,
          open_interest: int | None = 100, oi_date: str = "2026-12-07", spot: float = _SPOT) -> dict:
    return {
        "option_symbol": _occ(root, cp, strike),
        "bid": bid,
        "ask": ask,
        "last_price": (bid + ask) / 2.0,
        "iv": _IV,
        "open_interest": open_interest,
        "oi_date": oi_date,
        "volume": 5,
        "delta": 0.5 if cp == "C" else -0.5,
        "quote_at": quote_at,
        "quote_cutoff": quote_cutoff,
        "quote_stale": quote_stale,
        "spot": spot,
    }


def _alpaca_chain(root: str, cutoff: str, quote_at: str, *, strikes=np.arange(80.0, 121.0, 2.0),
                  missing_oi_every: int = 0) -> list[dict]:
    d = (date.fromisoformat(_EXPIRY) - date.fromisoformat(_ASOF)).days
    T = d / 365.0
    F = _SPOT * math.exp(_R * T)
    raw = []
    for idx, K in enumerate(strikes):
        for cp in ("C", "P"):
            p = opd_math.black76_price(F, float(K), T, _R, _IV, cp)
            oi = None if (missing_oi_every and idx % missing_oi_every == 0) else 100
            raw.append(_qrow(root, cp, float(K), round(p * 0.99, 4), round(p * 1.01, 4),
                             quote_at=quote_at, quote_cutoff=cutoff, open_interest=oi))
    return uw_chain.map_quote_rows(raw)


def test_map_quote_rows_reads_alpaca_fields_and_preserves_null_oi():
    rows = uw_chain.map_quote_rows([
        _qrow("AAPL", "C", 100.0, 4.0, 4.4, quote_at="2026-12-08T20:59:00Z",
              quote_cutoff=_STOCK_CUTOFF, open_interest=None),
    ])
    assert len(rows) == 1
    c = rows[0]
    assert c["bid"] == 4.0 and c["ask"] == 4.4 and c["mid"] == pytest.approx(4.2)
    assert c["open_interest"] is None
    assert c["oi_date"] == "2026-12-07" and c["spot"] == _SPOT
    assert c["quote_at"] == "2026-12-08T20:59:00Z" and c["quote_cutoff"] == _STOCK_CUTOFF
    assert c["quote_source"] == "alpaca"


def test_quote_time_filter_with_parquet_utc_strings():
    spy_1610 = _qrow("SPY", "C", 100.0, 4.0, 4.2, quote_at="2026-12-08T21:10:00Z", quote_cutoff=_ETF_CUTOFF)
    aapl_1610 = _qrow("AAPL", "C", 100.0, 4.0, 4.2, quote_at="2026-12-08T21:10:00Z", quote_cutoff=_STOCK_CUTOFF)
    aapl_exact = _qrow("AAPL", "C", 102.0, 3.0, 3.2, quote_at="2026-12-08T21:00:00Z", quote_cutoff=_STOCK_CUTOFF)
    aapl_closing_second = _qrow("AAPL", "C", 104.0, 2.0, 2.2, quote_at="2026-12-08T21:00:00.999999999Z",
                                quote_cutoff=_STOCK_CUTOFF)
    aapl_next_second = _qrow("AAPL", "C", 116.0, 2.0, 2.2, quote_at="2026-12-08T21:00:01Z",
                             quote_cutoff=_STOCK_CUTOFF)
    aapl_stale_ok = _qrow("AAPL", "C", 106.0, 1.5, 1.7, quote_at="2026-12-08T19:30:00Z",
                          quote_cutoff=_STOCK_CUTOFF, quote_stale=True)
    aapl_prev_day = _qrow("AAPL", "C", 108.0, 1.0, 1.2, quote_at="2026-12-07T20:59:00Z", quote_cutoff=_STOCK_CUTOFF)
    aapl_missing = _qrow("AAPL", "C", 110.0, 1.0, 1.2, quote_at=None, quote_cutoff=_STOCK_CUTOFF)
    aapl_bad = _qrow("AAPL", "C", 112.0, 1.0, 1.2, quote_at="not-a-timestamp", quote_cutoff=_STOCK_CUTOFF)
    aapl_naive = _qrow("AAPL", "C", 114.0, 1.0, 1.2, quote_at="2026-12-08T15:55:00", quote_cutoff=_STOCK_CUTOFF)

    mapped = uw_chain.map_quote_rows([
        spy_1610, aapl_1610, aapl_exact, aapl_closing_second, aapl_stale_ok,
        aapl_prev_day, aapl_missing, aapl_bad, aapl_naive, aapl_next_second,
    ])
    kept = uw_chain.filter_session_quotes(mapped, _ASOF)
    assert [(c["root"], c["strike"]) for c in kept] == [
        ("SPY", 100.0),      # 16:10 NY <= 16:15 NY ETF cutoff -> kept
        ("AAPL", 102.0),     # 21:00:00Z == 16:00:00 NY exact stock cutoff -> kept
        ("AAPL", 104.0),     # 16:00:00.999999999 NY: the closing second is the close -> kept (16:00:01 is not)
        ("AAPL", 106.0),     # quote_stale=True but 14:30 NY <= 16:00 NY -> kept
    ]


def test_filter_applies_before_both_infer_forward_and_fit_inputs():
    good = _alpaca_chain("AAPL", _STOCK_CUTOFF, "2026-12-08T20:59:59Z")
    # Post-cutoff poisoned quotes at 16:10 NY would move both put-call parity forward and SVI smile if not dropped.
    poisoned = uw_chain.map_quote_rows([
        _qrow("AAPL", "C", k, 60.0, 60.5, quote_at="2026-12-08T21:10:00Z", quote_cutoff=_STOCK_CUTOFF)
        for k in (96.0, 98.0, 100.0, 102.0, 104.0)
    ] + [
        _qrow("AAPL", "P", k, 0.05, 0.06, quote_at="2026-12-08T21:10:00Z", quote_cutoff=_STOCK_CUTOFF)
        for k in (96.0, 98.0, 100.0, 102.0, 104.0)
    ])
    entry, err = engine._fit_expiry(_EXPIRY, good + poisoned, _SPOT, _R, _ASOF, quote_filter=True)
    assert err is None and entry is not None
    T = (date.fromisoformat(_EXPIRY) - date.fromisoformat(_ASOF)).days / 365.0
    expected_f = _SPOT * math.exp(_R * T)
    assert entry["forward"] == pytest.approx(expected_f, rel=1e-2)
    assert entry["atm_iv"] == pytest.approx(_IV, abs=0.01)


def test_source_text_and_rendered_page_match_each_source():
    stock_contracts = _alpaca_chain("AAPL", _STOCK_CUTOFF, "2026-12-08T20:59:00Z",
                                    strikes=np.arange(90.0, 106.0, 2.0), missing_oi_every=4)
    stock_src = engine._source_meta(stock_contracts)
    assert "Alpaca indicative quotes; spot is the 16:00 close" in stock_src["source"]
    assert "option quotes to 16:15" not in stock_src["source"]
    assert "2026-12-07" in stock_src["source"] and "25.0% without OI" in stock_src["source"]
    stock_html = report.render_oipd_dashboard({
        "ticker": "AAPL", "asof": _ASOF, "spot": _SPOT, "n_contracts": len(stock_contracts),
        "horizon_days": 365, "risk_free": _R, "error": None, "warnings": [], "expiries": [], **stock_src,
    })
    assert "Alpaca indicative quotes; spot is the 16:00 close" in stock_html
    assert "2026-12-07" in stock_html and "25.0% without OI" in stock_html
    assert "option quotes to 16:15" not in stock_html
    assert "Unusual Whales" not in stock_html

    etf_contracts = _alpaca_chain("SPY", _ETF_CUTOFF, "2026-12-08T21:10:00Z",
                                  strikes=np.arange(90.0, 106.0, 2.0))
    etf_src = engine._source_meta(etf_contracts)
    assert "Alpaca indicative quotes; spot is the 16:00 close" in etf_src["source"]
    assert "option quotes to 16:15" in etf_src["source"]
    assert "2026-12-07" in etf_src["source"] and "0.0% without OI" in etf_src["source"]
    etf_html = report.render_oipd_dashboard({
        "ticker": "SPY", "asof": _ASOF, "spot": _SPOT, "n_contracts": len(etf_contracts),
        "horizon_days": 365, "risk_free": _R, "error": None, "warnings": [], "expiries": [], **etf_src,
    })
    assert "option quotes to 16:15" in etf_html and "Unusual Whales" not in etf_html

    uw_src = engine._source_meta([{"option_symbol": _occ("AAPL", "C", 100.0)}])
    assert "Unusual Whales" in uw_src["source"]
    uw_html = report.render_oipd_dashboard({
        "ticker": "AAPL", "asof": _ASOF, "spot": _SPOT, "n_contracts": 10,
        "horizon_days": 365, "risk_free": _R, "error": None, "warnings": [], "expiries": [], **uw_src,
    })
    assert "Unusual Whales" in uw_html and "Alpaca" not in uw_html


def test_thetadata_session_is_named_thetadata_not_alpaca():
    """#2012: a session ``thetadata/option_chain`` wrote to ``option_quote`` is labelled ThetaData, and its quotes go
    through the same quote-time filter (``quote_at`` is the cutoff asked for, so every row passes it)."""
    raw = []
    for K in (96.0, 98.0, 100.0, 102.0, 104.0):
        for cp in ("C", "P"):
            row = _qrow("AAPL", cp, K, 1.0, 1.2, quote_at=_STOCK_CUTOFF, quote_cutoff=_STOCK_CUTOFF)
            row["source"] = "thetadata"
            raw.append(row)
    mapped = uw_chain.map_quote_rows(raw)
    assert {c["quote_source"] for c in mapped} == {"thetadata"}
    assert len(uw_chain.filter_session_quotes(mapped, _ASOF)) == len(mapped)
    src = engine._source_meta(mapped)
    assert src["chain_source"] == "thetadata"
    assert "ThetaData quotes at the close cutoff; spot is the 16:00 close" in src["source"]
    assert "Alpaca" not in src["source"]
    html = report.render_oipd_dashboard({
        "ticker": "AAPL", "asof": _ASOF, "spot": _SPOT, "n_contracts": len(mapped),
        "horizon_days": 365, "risk_free": _R, "error": None, "warnings": [], "expiries": [], **src,
    })
    assert "ThetaData quotes at the close cutoff" in html
    assert "Alpaca" not in html and "Unusual Whales" not in html
    assert "16:00 close" in html


def _check_words(asof, cutoff, close, longer):
    row = _qrow("AAPL", "C", 100.0, 1.0, 1.2, quote_at=f"{asof}T{cutoff}:00-05:00", quote_cutoff=f"{asof}T{cutoff}:00-05:00")
    src = engine._source_meta(uw_chain.map_quote_rows([{**row, "source": "thetadata"}]))
    payload = {"ticker": "AAPL", "asof": asof, "spot": _SPOT, **src}
    price = next(b for b in report.banner(payload) if b[1] == "Share price")
    assert price[2] == f"{close} close · {asof}"
    for text in (src["source"], report.help_body(payload)):
        assert f"spot is the {close} close" in text
        assert (f"option quotes to {longer}" in text) if longer else ("option quotes to" not in text)


def test_the_words_name_the_sessions_real_close():
    """#2867: 24 Dec 2026 closed at 13:00, and the board said 16:00 in the source line, the price box and the help.
    The full day before it is in the same test: alone it passes without the fix (``scripts/red_on_base.py``)."""
    _check_words("2026-12-24", "13:00", "13:00", None)
    _check_words("2026-12-24", "13:15", "13:00", "13:15")
    _check_words("2026-12-23", "16:00", "16:00", None)
    _check_words("2026-12-23", "16:15", "16:00", "16:15")
