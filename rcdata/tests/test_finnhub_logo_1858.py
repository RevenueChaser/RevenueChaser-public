"""#1858: ``finnhub/logo``, the company marks of the v2 symbol tiles.

A wordmark, a missing logo and a refused name leave the monogram and never an error. Every logo here is drawn by the
test (Finnhub terms N1: nothing of Finnhub's in this repository).
"""
from __future__ import annotations

import io
import json
from datetime import date, timedelta

import pytest
from PIL import Image, ImageDraw

from revenuechaser.core import config
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import DATASETS, finnhub, finnhub_logo as logo

from . import fund_fixture as fx

DAY = "2026-12-01"
HOST = "https://static2.finnhub.io/logos/"


def _png(ink: tuple[int, int, int, int] | None, size=(300, 300)) -> bytes:
    im = Image.new("RGB", size, (10, 20, 30))
    if ink:
        ImageDraw.Draw(im).rectangle(ink, fill="white")
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


SQUARE = _png((50, 50, 250, 250))
WORDMARK = _png((20, 130, 280, 170))


@pytest.fixture
def fh(market_roots, monkeypatch, http_mock, tmp_path):
    monkeypatch.setenv("RC_FINNHUB_BASE", "https://finnhub.test/api/v1")
    monkeypatch.setenv("FINNHUB_API_KEY", "test-finnhub-sentinel-1858-000000")
    monkeypatch.setattr(config, "V2_MARKS_DIR", tmp_path / "v2_marks")
    folder = tmp_path / "pace"
    folder.mkdir()
    now = [1_900_000_000.0]
    pace = finnhub.FilePacer(folder, 1.1, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: pace)
    fx.spine()
    return http_mock


def _serve(mock, images: dict[str, bytes]) -> None:
    """Finnhub's profile of each symbol names a file; ``images`` holds the files that exist."""
    def profile(request):
        symbol = request.url.params["symbol"]
        body = {"ticker": symbol, "logo": f"{HOST}{symbol}.png"} if symbol in images else {}
        return 200, json.dumps(body), {}
    mock.routes.clear()
    mock.requests.clear()
    mock.add("stock/profile2", profile)
    for symbol, data in images.items():
        mock.add(f"{HOST}{symbol}.png", data)


def _versions() -> dict[str, str]:
    return {t: e["v"] for t, e in logo.read_index().items()}


def test_a_mark_is_cut_to_the_tile_and_a_wordmark_is_refused():
    mark = Image.open(io.BytesIO(logo.mark_of(SQUARE)))
    assert mark.format == "PNG" and mark.size == (logo.MARK_PX, logo.MARK_PX)
    assert logo.mark_of(WORDMARK) is None
    assert logo.mark_of(_png((40, 100, 260, 200))) is not None      # 2.2 : 1 exactly is still a tile
    assert logo.mark_of(_png(None)) is None                         # nothing drawn on it
    assert logo.mark_of(b"<svg xmlns='http://www.w3.org/2000/svg'/>") is None


@pytest.mark.parametrize("address, asked", [
    (f"{HOST}A.png", f"{HOST}A.png"),
    (f"{HOST}A.svg", f"{HOST}A.png"),
    ("http://static2.finnhub.io/a.png", None),
    ("https://finnhub.io.example/a.png", None),
    ("https://127.0.0.1/a.png", None),
    ("", None),
    (None, None),
])
def test_only_finnhubs_own_https_files_are_asked(address, asked):
    assert logo.image_url(address) == asked


def test_a_run_writes_one_mark_a_ticker_and_the_rest_keep_their_monogram(fh):
    _serve(fh, {"MSFT": SQUARE, "ORCL": WORDMARK, "HEI": SQUARE})
    assert fx.run(logo.NAME, DAY, no_duckdb=True)["result"] != "failed"
    got = _versions()
    assert {t for t, v in got.items() if v} == {"MSFT", "HEI", "HEI-A"}    # both classes of one company
    assert got["ORCL"] == got["TM"] == ""                                  # a wordmark, and no logo at all
    held = {p.name for p in config.V2_MARKS_DIR.glob("*.png")}
    assert held == {"MSFT.png", "HEI.png", "HEI-A.png"}
    assert not ops.open_issues(logo.NAME, limit=5)[1]


def test_the_key_never_goes_to_the_file_host(fh):
    _serve(fh, {"MSFT": SQUARE})
    fx.run(logo.NAME, DAY, no_duckdb=True)
    files = fh.calls(HOST)
    assert files and all("x-finnhub-token" not in r.headers for r in files)


def test_a_company_is_asked_again_only_when_due_and_a_cleared_cache_is_refilled_offline(fh):
    _serve(fh, {"MSFT": SQUARE})
    fx.run(logo.NAME, DAY, no_duckdb=True)
    before = _versions()
    for p in config.V2_MARKS_DIR.iterdir():
        p.unlink()
    fh.requests.clear()
    fx.run(logo.NAME, "2026-12-02", no_duckdb=True)
    assert not fh.requests
    assert _versions() == before and (config.V2_MARKS_DIR / "MSFT.png").exists()


ASSET = "https://img.logo.dev/assets/sealed"


@pytest.mark.parametrize("icon", [SQUARE, WORDMARK])      # a square icon with a short word on it (VISA) is a mark too
def test_a_wordmark_is_replaced_by_logodevs_square_logo(fh, monkeypatch, icon):
    monkeypatch.setenv("LOGO_DEV_SECRET_KEY", "sk_test-logodev-sentinel-1858")
    _serve(fh, {"MSFT": SQUARE, "ORCL": WORDMARK})
    fh.add("api.logo.dev", json.dumps({"data": {"url": ASSET}}))
    fh.add(ASSET, icon)
    fx.run(logo.NAME, DAY, no_duckdb=True)
    assert _versions()["ORCL"] and _versions()["TM"]                       # TM: Finnhub has no logo of it
    asked = fh.calls("api.logo.dev")
    assert "MSFT" not in {r.url.params["ticker"] for r in asked}           # a logo that fits costs no credit
    assert all("authorization" not in r.headers for r in fh.calls(ASSET))


def test_without_credit_the_wordmark_waits_a_month_and_the_run_goes_on(fh, monkeypatch):
    monkeypatch.setenv("LOGO_DEV_SECRET_KEY", "sk_test-logodev-sentinel-1858")
    _serve(fh, {"MSFT": SQUARE, "ORCL": WORDMARK, "HEI": WORDMARK})
    fh.add("api.logo.dev", b"{}", 402)
    assert fx.run(logo.NAME, DAY, no_duckdb=True)["result"] != "failed"
    assert len(fh.calls("api.logo.dev")) == 1                              # the first 402 stops the asking
    got = _versions()
    assert got["MSFT"] and not got["ORCL"] and not got["HEI"]
    names, day = logo.companies(), date.fromisoformat(DAY)
    later = {names[c][0] for c in logo.due(day + timedelta(days=logo.LATER_DAYS), names)}
    assert {"ORCL", "HEI"} <= later and "MSFT" not in later


def test_a_fund_wears_its_issuers_logo_and_finnhub_is_not_asked(fh, monkeypatch):
    monkeypatch.setenv("LOGO_DEV_SECRET_KEY", "sk_test-logodev-sentinel-1858")
    monkeypatch.setattr(logo, "companies", lambda: {"789019": ["MSFT"], "fund-QQQ": ["QQQ"], "1373715": ["NOW"]})
    _serve(fh, {"MSFT": SQUARE, "NOW": SQUARE})
    fh.add("api.logo.dev", json.dumps({"data": {"url": ASSET}}))
    fh.add(ASSET, SQUARE)
    fx.run(logo.NAME, DAY, no_duckdb=True)
    got = _versions()
    assert got["QQQ"] and got["MSFT"] and not got["NOW"]                   # NOW keeps its letters
    assert "QQQ" not in {r.url.params.get("symbol") for r in fh.calls("stock/profile2")}
    monkeypatch.setattr(logo, "companies", lambda: {"789019": ["MSFT"]})
    fx.run(logo.NAME, "2026-12-02", no_duckdb=True)
    assert set(_versions()) == {"MSFT"} and not (config.V2_MARKS_DIR / "QQQ.png").exists()


def test_the_public_icon_set_goes_before_logodev(fh, monkeypatch):
    monkeypatch.setenv("LOGO_DEV_SECRET_KEY", "sk_test-logodev-sentinel-1858")
    monkeypatch.setattr(logo, "companies", lambda: {"1": ["ORCL"], "2": ["BRK-B"], "fund-QQQ": ["QQQ"]})
    _serve(fh, {"ORCL": WORDMARK})
    fh.add("ticker_icons/BRKB.png", SQUARE)
    fh.add("api.logo.dev", b"{}", 404)
    fx.run(logo.NAME, DAY, no_duckdb=True)
    got = _versions()
    assert got["BRK-B"] and not got["ORCL"]
    assert {r.url.params["ticker"] for r in fh.calls("api.logo.dev")} == {"ORCL", "QQQ"}
    assert not fh.calls("ticker_icons/QQQ")


def _logodev(fh, monkeypatch, names: dict) -> None:
    monkeypatch.setenv("LOGO_DEV_SECRET_KEY", "sk_test-logodev-sentinel-1858")
    monkeypatch.setattr(logo, "companies", lambda: names)
    _serve(fh, {})
    fh.add("api.logo.dev", json.dumps({"data": {"url": ASSET}}))
    fh.add(ASSET, WORDMARK)                                                 # a mark only because Logo.dev gave it


def test_a_refresh_without_credit_keeps_the_logos_we_hold(fh, monkeypatch):
    _logodev(fh, monkeypatch, {"1": ["ORCL"], "fund-QQQ": ["QQQ"]})
    fx.run(logo.NAME, DAY, no_duckdb=True)
    before = _versions()
    assert before["ORCL"] and before["QQQ"]
    fh.routes.insert(0, ("api.logo.dev", b"{}", 402, {}))
    fh.routes.insert(0, ("ticker_icons/", _png((20, 145, 280, 165)), 200, {}))      # a long word does not replace it
    day = date.fromisoformat(DAY) + timedelta(days=logo.DUE_DAYS)
    for again in (day, day + timedelta(days=logo.LATER_DAYS)):
        fx.run(logo.NAME, again.isoformat(), no_duckdb=True)
        assert _versions() == before
        assert len(fh.calls("stock/profile2")) == 2                         # the week after asks Logo.dev alone


def test_a_long_word_is_the_mark_until_logodev_has_a_square_one(fh, monkeypatch):
    long = _png((20, 145, 280, 165))                                        # 13 : 1
    _logodev(fh, monkeypatch, {"1": ["ORCL"], "2": ["HEI"]})
    fh.routes.insert(0, ("ticker_icons/", long, 200, {}))
    fh.routes.insert(0, ("api.logo.dev", b"{}", 402, {}))
    fx.run(logo.NAME, DAY, no_duckdb=True)
    word = _versions()
    assert word["ORCL"] and word["HEI"]
    fh.routes.pop(0)
    fh.routes.insert(0, ("ticker=HEI", b"{}", 404, {}))                    # Logo.dev has none of HEI
    fx.run(logo.NAME, (date.fromisoformat(DAY) + timedelta(days=logo.LATER_DAYS)).isoformat(), no_duckdb=True)
    got = _versions()
    assert got["HEI"] == word["HEI"] and got["ORCL"] and got["ORCL"] != word["ORCL"]
    assert len(fh.calls("ticker_icons/")) == 2


def test_a_watched_name_in_neither_list_is_asked_and_stays_when_the_lists_cannot_be_read(fh, monkeypatch):
    from revenuechaser.rcdata import read
    monkeypatch.setattr("revenuechaser.rcdata.build.finnhub_news.names", lambda: ["MSFT", "QRVO", "^VIX", "BRK/B"])
    _serve(fh, {"MSFT": SQUARE, "QRVO": SQUARE})
    fx.run(logo.NAME, DAY, no_duckdb=True)
    assert _versions()["QRVO"]
    assert {p.name for p in logo.raw_dir().glob("watch-*")} == {"watch-QRVO.json.gz", "watch-QRVO.img"}

    def locked():
        raise read.JobListUnreadable("locked")
    monkeypatch.setattr("revenuechaser.rcdata.build.finnhub_news.names", locked)
    fx.run(logo.NAME, "2026-12-02", no_duckdb=True)
    assert _versions()["QRVO"]


def test_an_empty_spine_prunes_no_mark_and_asks_no_watched_name(fh, monkeypatch):
    monkeypatch.setattr("revenuechaser.rcdata.build.finnhub_news.names", lambda: ["MSFT"])
    _serve(fh, {"MSFT": SQUARE, "HEI": SQUARE})
    fx.run(logo.NAME, DAY, no_duckdb=True)
    before = _versions()
    assert before["HEI"]
    fh.requests.clear()
    monkeypatch.setattr("revenuechaser.rcdata.build.fundamentals.common.universe", lambda: [])
    fx.run(logo.NAME, "2026-12-02", no_duckdb=True)
    assert _versions() == before and not fh.requests


def test_an_icon_set_that_is_down_spends_no_credit(fh, monkeypatch):
    _logodev(fh, monkeypatch, {"1": ["ORCL"]})
    fh.routes.insert(0, ("ticker_icons/", b"", 503, {}))
    fx.run(logo.NAME, DAY, no_duckdb=True)
    assert not fh.calls("api.logo.dev")
    fh.routes.pop(0)
    fx.run(logo.NAME, (date.fromisoformat(DAY) + timedelta(days=logo.LATER_DAYS)).isoformat(), no_duckdb=True)
    assert len(fh.calls("ticker_icons/")) == 2 and _versions()["ORCL"]


def test_logodevs_picture_host_down_stops_the_lookups(fh, monkeypatch):
    _logodev(fh, monkeypatch, {f"fund-X{n}": [f"X{n}"] for n in range(9)})
    fh.routes.insert(0, (ASSET, b"", 503, {}))
    fx.run(logo.NAME, DAY, no_duckdb=True)
    assert len(fh.calls("api.logo.dev")) == logo.FAIL_STREAK


def test_a_picture_too_large_is_not_kept(fh, monkeypatch):
    _logodev(fh, monkeypatch, {"fund-QQQ": ["QQQ"]})
    monkeypatch.setattr(logo, "MAX_BYTES", len(WORDMARK) - 1)
    fx.run(logo.NAME, DAY, no_duckdb=True)
    assert not _versions()["QQQ"] and not list(logo.raw_dir().glob("*.img"))


def test_a_white_logo_on_no_ground_gets_a_dark_one():
    im = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((40, 40, 160, 160), fill="white")
    out = io.BytesIO()
    im.save(out, "PNG")
    mark = Image.open(io.BytesIO(logo.mark_of(out.getvalue())))
    assert mark.getpixel((0, 0)) == logo.DARK and mark.getpixel((39, 39)) == (255, 255, 255)


def test_logodev_down_is_left_alone_after_a_few_faults_and_the_run_goes_on(fh, monkeypatch):
    monkeypatch.setenv("LOGO_DEV_SECRET_KEY", "sk_test-logodev-sentinel-1858")
    monkeypatch.setattr(logo, "companies", lambda: {f"fund-X{n}": [f"X{n}"] for n in range(9)})
    _serve(fh, {})
    fh.add("api.logo.dev", b"", 503)
    assert fx.run(logo.NAME, DAY, no_duckdb=True)["result"] != "failed"
    assert len(fh.calls("api.logo.dev")) == logo.FAIL_STREAK
    assert not any(_versions().values())


def test_a_watched_share_class_goes_first_though_its_list_writes_a_dot(monkeypatch, market_roots):
    monkeypatch.setattr("revenuechaser.rcdata.build.finnhub_news.names", lambda: ["BRK.B"])
    assert logo.due(date(2026, 12, 1), {"1": ["AAA"], "2": ["BRK-B"]}) == ["2", "1"]


def test_an_outage_leaves_the_name_due(fh):
    _serve(fh, {"MSFT": SQUARE})
    fh.routes.insert(0, (f"{HOST}MSFT.png", b"", 503, {}))
    fx.run(logo.NAME, DAY, no_duckdb=True)
    assert "MSFT" not in _versions()
    fh.routes.pop(0)
    fx.run(logo.NAME, "2026-12-02", no_duckdb=True)
    assert _versions()["MSFT"]


def test_the_dataset_starts_by_hand_and_serves_no_table():
    ds = DATASETS[logo.NAME]
    assert ds.starts_by_hand and ds.tables == () and ds.providers == ("finnhub",)
