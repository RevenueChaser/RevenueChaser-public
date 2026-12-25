"""A Fetch keeps the page it replaces, and the board can go back to it (#2873; avo, 25 Dec 2026). On 24 Dec 2026 a Fetch of one
day replaced a page of 83 companies with one of 1, and nothing could bring the 83 back."""
from __future__ import annotations

import os
import time
from datetime import date
from unittest import mock

import pytest

from revenuechaser.app import dashboard, jobs, runners
from revenuechaser.app.jobs import JobMessage
from revenuechaser.module_earnings_radar import report, stored_inputs
from revenuechaser.module_earnings_radar.tests import radar_rows as rows

DAY, OTHER = date(2026, 12, 24), date(2026, 12, 28)
PANEL = {"X-RC-Panel": "v2"}


@pytest.fixture
def board(tmp_path, monkeypatch):
    """The board's page, and a Fetch that finds ``board.finds`` companies and writes as many."""
    path = tmp_path / "earnings_radar_latest.html"
    monkeypatch.setattr(runners, "EARNINGS_LATEST", path)
    monkeypatch.setattr(runners, "OUTPUT_DIR", tmp_path)

    class Board:
        page, finds, fails, runs = path, 0, False, 0

        def fetch(self, n):
            self.finds = n
            return runners.run_earnings_range(None, dates=[DAY])

        def kept(self):
            return sorted((tmp_path / "earnings_radar" / "kept").glob("*.html"))

    class Run:
        _filter_stats, input_sources = {}, {}

        def __init__(self, tickers, *a, **k):
            self.n = len(tickers)

        def run(self, use_preselect=True):
            return rows.cards()[:self.n]

    b = Board()
    monkeypatch.setattr(runners, "_fetch_calendar_days", lambda days: (
        [{"ticker": f"ZQ{i}", "earnings_date": DAY} for i in range(b.finds)], {}))
    monkeypatch.setattr(runners, "EarningsPipeline", Run)
    monkeypatch.setattr(runners, "_compute_nrc_results", lambda cards: {})
    monkeypatch.setattr("revenuechaser.module_sector_rotation.engine.rotation_quadrant_map", lambda *a, **k: {})
    real = report.export_html

    def export(cards, *a, **k):
        if b.fails:
            raise ValueError("a card broke the page")
        with mock.patch.object(report, "export_html", real):        # ``write_page`` calls it by its name
            page = rows.write_page(path, cards)
        b.runs += 1
        path.write_text(f"{page}<!-- run {b.runs} -->", encoding="utf-8")       # no two runs write the same page
    monkeypatch.setattr(report, "export_html", export)
    return b


def _full_page(board, at: int = 1_780_000_000) -> bytes:
    board.fetch(4)
    os.utime(board.page, (at, at))
    return board.page.read_bytes()


def _press(page) -> str:
    with pytest.raises(JobMessage) as exc:
        runners.put_back_earnings(None, page=page.stem)
    return exc.value.message


def test_a_smaller_fetch_keeps_the_full_page_and_putting_it_back_gives_the_same_bytes(board):
    full = _full_page(board)
    board.fetch(1)
    small = board.page.read_bytes()
    assert small != full
    [kept] = board.kept()
    assert kept.read_bytes() == full
    message = _press(kept)
    assert board.page.read_bytes() == full and board.page.stat().st_mtime == 1_780_000_000
    assert "with 4 companies" in message and "The page it replaced is kept." in message
    [kept] = board.kept()                 # a second press undoes the first
    assert kept.read_bytes() == small
    _press(kept)
    assert board.page.read_bytes() == small


def test_a_day_without_a_report_writes_nothing(board):
    full = _full_page(board)
    with pytest.raises(JobMessage) as exc:
        board.fetch(0)
    assert exc.value.message == "No earnings events scheduled for 2026-12-24. The board was left as it was, with 4 companies."
    assert board.page.read_bytes() == full and board.kept() == []


def test_seven_pages_are_kept_and_no_other_file_is_touched(board, tmp_path):
    folder = tmp_path / "earnings_radar" / "kept"
    folder.mkdir(parents=True)
    (folder / "mine.html").write_text("x")
    board.fetch(4)
    seen = []
    for i in range(9):
        os.utime(board.page, (1_780_000_000 + i,) * 2)
        board.fetch(1 + i % 3)
        seen.append(1_780_000_000 + i)
    kept = [p for p in board.kept() if p.name != "mine.html"]
    assert [p.stat().st_mtime for p in kept] == seen[-7:]
    assert (folder / "mine.html").exists()
    _press(kept[-1])
    assert len(board.kept()) == 8 and board.page.stat().st_mtime == seen[-1], "putting one back drops none"


def test_the_page_just_replaced_comes_back_first_even_when_it_is_the_older_one(board):
    """After a step back the board shows an old page. The next Fetch replaces that one, so that one is offered."""
    _full_page(board)
    board.fetch(1)
    _press(board.kept()[-1])
    board.fetch(2)
    assert board.kept()[-1].stat().st_mtime == 1_780_000_000


def test_a_page_that_cannot_be_kept_is_not_replaced(board, monkeypatch):
    from revenuechaser.module_earnings_radar import kept
    full = _full_page(board)

    def no_room(*a):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(kept, "_write_atomic", no_room)
    with pytest.raises(RuntimeError, match="could not be kept .*so nothing was written"):
        board.fetch(1)
    assert board.page.read_bytes() == full


def test_a_fetch_that_fails_after_the_copy_does_not_offer_the_page_that_stands(board):
    from revenuechaser.module_earnings_radar import kept
    full = _full_page(board)
    board.fetch(1)
    offered = kept.newest(board.page)["id"]
    board.fails = True
    for _ in range(9):
        with pytest.raises(ValueError):
            board.fetch(2)
    assert kept.newest(board.page)["id"] == offered, "a copy of the standing page is offered, or the full page was pushed out"
    board.fails = False
    _press(next(p for p in board.kept() if p.stem == offered))
    assert board.page.read_bytes() == full


def test_a_clock_that_went_back_changes_no_order(board, tmp_path):
    full = _full_page(board)
    ahead = tmp_path / "earnings_radar" / "kept" / "20991231T000000000000Z.html"
    ahead.parent.mkdir(parents=True)
    ahead.write_text("an older page")
    board.fetch(1)
    assert board.kept()[-1].read_bytes() == full


def test_a_failed_step_back_loses_no_page(board, monkeypatch):
    from revenuechaser.module_earnings_radar import kept
    full = _full_page(board)
    board.fetch(1)
    small, [copy], write = board.page.read_bytes(), board.kept(), kept._write_atomic

    def only_copies(path, data):
        if path == board.page:
            raise OSError(28, "No space left on device")
        return write(path, data)
    monkeypatch.setattr(kept, "_write_atomic", only_copies)
    with pytest.raises(OSError):
        kept.put_back(board.page, copy.stem)
    assert board.page.read_bytes() == small and copy.read_bytes() == full
    assert kept.newest(board.page)["id"] == copy.stem, "the same page is still the one that comes back"


# ── what the Fetch window asks ──────────────────────────────────────────────────────────────────────────────────────

def _served(monkeypatch):
    def items(days, today=None):
        names = {DAY: ["ZQAA", "ZQBB"], OTHER: ["ZQBB", "ZQCC"]}
        return {(d, s): [{"symbol": t} for t in names[d]] if s == "premarket" else []
                for d in days if d in names for s in ("premarket", "afterhours")}, DAY
    monkeypatch.setattr(stored_inputs, "av_calendar_items", items)


def test_the_window_reads_what_stands_what_would_come_and_what_can_come_back(board, monkeypatch):
    _served(monkeypatch)
    board.fetch(4)
    monkeypatch.setattr(jobs, "submit", lambda *a, **k: pytest.fail("a question started a job"))
    monkeypatch.setitem(runners._CALENDAR_SOURCES, "av", 7)
    client = dashboard.app.test_client()
    got = client.get("/api/earnings/v2/before-fetch?dates=2026-12-28,2026-12-24,2027-03-01").get_json()
    assert got == {"ok": True, "board": {"names": 4, "last_sync": "Thursday, December 24, 2026 06:35 ET"}, "kept": None,
                   "picked": {"days": 3, "names": 3, "days_not_covered": 1}}
    assert runners._CALENDAR_SOURCES["av"] == 7, "a run's own record"
    board.fetch(1)
    got = client.get("/api/earnings/v2/before-fetch?dates=2026-12-24").get_json()
    assert got["board"]["names"] == 1 and got["picked"]["names"] == 2
    assert got["kept"] == {"id": board.kept()[0].stem, "names": 4, "last_sync": "Thursday, December 24, 2026 06:35 ET"}
    for bad in ("", "?dates=", "?dates=soon", "?dates=2026-12-24,", "?dates=" + ",".join(
            date.fromordinal(DAY.toordinal() + i).isoformat() for i in range(201))):
        assert client.get("/api/earnings/v2/before-fetch" + bad).status_code == 400, bad
    assert client.get("/api/earnings/v2/before-fetch?dates=2026-12-24", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_a_page_is_put_back_by_a_job_and_only_the_page_the_screen_offered(board, monkeypatch):
    sent = []
    monkeypatch.setattr(jobs, "submit", lambda module, params: sent.append((module, params)) or "j1")
    monkeypatch.setattr(jobs, "active_id", lambda modules: None)
    client = dashboard.app.test_client()

    def press(page):
        r = client.post("/run/earnings/put-back", data={"page": page}, headers=PANEL)
        return r.status_code, r.get_json().get("error", "")
    board.fetch(4)
    board.fetch(1)
    offered = board.kept()[-1].stem
    assert press(offered)[0] == 202 and sent == [("earnings_put_back", {"page": offered})]
    time.sleep(0.001)
    board.fetch(2)                                             # another Fetch, after the screen was read
    assert press(offered) == (409, runners.EARNINGS_KEPT_MOVED)
    assert press("../earnings_radar_latest")[0] == 400 and press("")[0] == 400
    monkeypatch.setattr(jobs, "active_id", lambda modules: "j0" if "earnings" in modules else None)
    status, why = press(board.kept()[-1].stem)
    assert status == 409 and "queued or running" in why
    assert len(sent) == 1
    page = board.page.read_bytes()
    with pytest.raises(JobMessage) as exc:                     # and the job asks again, for a Fetch queued in between
        runners.put_back_earnings(None, page=offered)
    assert exc.value.message == runners.EARNINGS_KEPT_MOVED and board.page.read_bytes() == page
