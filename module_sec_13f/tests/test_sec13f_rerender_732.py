"""#732 C: a cached 13F page is re-rendered once the board file has not taken the live build or the day, and the
chart route reads one ticker's rows, not the whole board file.
"""
from __future__ import annotations

import pytest

from revenuechaser.core import ownership
from revenuechaser.module_sec_13f import store

Q1, Q2 = "2026-03-31", "2026-06-30"


def _cell(shares, closed=None):
    c = {m: None for m in ownership.SEC13F_METRICS}
    c.update(shares=shares, holders=3, complete=True)
    if closed is not None:
        c["closed"] = closed
    return c


@pytest.fixture
def builder(monkeypatch):
    state = {"totals": {}, "stamp": "build-1", "asked": []}

    def totals(tickers=None):
        state["asked"].append(tickers)
        rows = state["totals"]
        return {t: p for t, p in rows.items() if tickers is None or t in tickers}
    monkeypatch.setattr(ownership, "sec13f_totals", totals)
    monkeypatch.setattr(ownership, "sec13f_filer_breaks", lambda tickers, **_kw: {})
    monkeypatch.setattr(store, "source_stamp", lambda: state["stamp"])
    return state


def test_the_file_is_stale_after_a_new_build_and_not_without_a_store(builder):
    builder["totals"] = {"AAA": {Q1: _cell(100.0)}}
    store.sync()
    assert store.is_stale() is True                       # #2787: the file is new, the page is not drawn yet
    store.mark_drawn("build-1")
    assert store.is_stale() is False
    builder["stamp"] = "build-2"
    assert store.is_stale() is True
    store.sync()
    assert store.is_stale() is True and store.stored_stamp() == "build-2"
    store.mark_drawn("build-1")                           # each stamp keeps its own row
    assert store.stored_stamp() == "build-2" and store.stored_stamp(key=store.PAGE_KEY) == "build-1"
    builder["stamp"] = None                               # no ownership store: never re-render for nothing
    assert store.is_stale() is False


def test_the_chart_reads_one_tickers_rows(builder):
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True)}, "BBB": {Q1: _cell(5.0, closed=True)}}
    store.sync()
    builder["asked"].clear()
    assert store.read_ticker("AAA") == {Q1: builder["totals"]["AAA"][Q1]}
    assert builder["asked"] == []                         # current: the builder is not asked
    builder["stamp"] = "build-2"
    builder["totals"] = {"AAA": {Q1: _cell(999.0), Q2: _cell(120.0)}, "BBB": {Q1: _cell(5.0)}}
    got = store.read_ticker("AAA")
    assert builder["asked"] == [["AAA"]]                  # stale: only AAA from the builder
    assert got[Q1]["shares"] == 100.0 and got[Q2]["shares"] == 120.0     # the closed quarter keeps its rows


def test_a_stale_page_is_dropped_before_it_is_served(monkeypatch, tmp_path):
    from revenuechaser.app import dashboard
    monkeypatch.setattr(store, "is_stale", lambda: True)
    assert dashboard._sec13f_stale() is True

    def boom():
        raise RuntimeError("board file locked")
    monkeypatch.setattr(store, "is_stale", boom)
    assert dashboard._sec13f_stale() is False             # a read error serves the page as it is


def test_a_stale_page_is_rendered_again_in_the_background_once(monkeypatch):
    """One draw takes over 5 minutes (23 Dec 2026), too long inside a request: the old page is served and one
    re-render runs beside it; a second stale load while it runs starts none."""
    import threading
    from revenuechaser.app import dashboard, runners
    started, release, calls = threading.Event(), threading.Event(), []

    def render(_):
        calls.append(1)
        started.set()
        release.wait(5)
    monkeypatch.setattr(runners, "run_sec_13f_latest", render)
    assert dashboard._sec13f_rerender_in_background() is True
    assert started.wait(5)
    assert dashboard._sec13f_rerender_in_background() is False
    release.set()
    for t in threading.enumerate():
        if t.name == "sec13f-rerender":
            t.join(5)
    assert calls == [1] and dashboard._sec13f_rerender_in_background() is True     # free again
    for t in threading.enumerate():
        if t.name == "sec13f-rerender":
            t.join(5)


@pytest.fixture
def slow_draw(monkeypatch, tmp_path):
    """A dashboard with no 13F page, and a draw that waits for ``release`` before it writes one."""
    import threading
    from types import SimpleNamespace
    from revenuechaser.app import dashboard, runners
    page = tmp_path / "sec_13f_latest.html"
    state = SimpleNamespace(page=page, calls=[], started=threading.Event(), release=threading.Event(), error=None)

    def render(_):
        state.calls.append(1)
        state.started.set()
        state.release.wait(30)
        if state.error:
            raise state.error
        page.write_text("<html>drawn</html>", encoding="utf-8")
        return page
    monkeypatch.setattr(runners, "run_sec_13f_latest", render)
    monkeypatch.setattr(runners, "SEC_13F_LATEST", page)
    monkeypatch.setattr(dashboard, "_module_file", lambda mod: page)
    monkeypatch.setattr(dashboard, "_sec13f_stale", lambda: False)
    monkeypatch.setitem(dashboard.app.config, "TESTING", False)
    monkeypatch.setitem(dashboard.app.config, "PROPAGATE_EXCEPTIONS", False)
    state.get = lambda url="/view/module_sec_13f": dashboard.app.test_client().get(url)
    yield state
    state.release.set()
    for t in threading.enumerate():
        if t.name in ("sec13f-rerender", "sec13f-load"):
            t.join(30)                                    # it holds the lock the next test needs


def _in_thread(fn):
    import threading
    out = []
    t = threading.Thread(target=lambda: out.append(fn()), daemon=True, name="sec13f-load")
    t.start()
    return t, out


def test_a_load_during_the_draw_of_a_missing_page_starts_no_second_draw(slow_draw):
    """23 Dec 2026: every load of the missing page started its own draw, and the dashboard died of memory twice."""
    first, got = _in_thread(slow_draw.get)
    assert slow_draw.started.wait(5)
    for url in ("/view/module_sec_13f", "/view/module_sec_13f?refresh=1"):
        second, during = _in_thread(lambda url=url: slow_draw.get(url))
        second.join(3)
        assert during, "the second load waited for the draw"
        assert during[0].status_code == 503 and "being drawn" in during[0].get_data(as_text=True)
        assert during[0].headers["Refresh"] == "20; url=/view/module_sec_13f"     # no refresh=1: that would draw again
    slow_draw.release.set()
    first.join(30)
    assert slow_draw.calls == [1] and "drawn</html>" in got[0].get_data(as_text=True)
    assert "drawn</html>" in slow_draw.get().get_data(as_text=True) and slow_draw.calls == [1]


def test_a_missing_page_starts_no_draw_beside_the_background_one(slow_draw):
    from revenuechaser.app import dashboard
    assert dashboard._sec13f_rerender_in_background() is True
    assert slow_draw.started.wait(5)
    load, got = _in_thread(slow_draw.get)
    load.join(3)
    assert got and "being drawn" in got[0].get_data(as_text=True) and slow_draw.calls == [1]


def test_a_refresh_during_a_draw_keeps_the_page_it_has(slow_draw):
    from revenuechaser.app import dashboard
    slow_draw.page.write_text("<html>older</html>", encoding="utf-8")
    assert dashboard._sec13f_rerender_in_background() is True
    assert slow_draw.started.wait(5)
    load, got = _in_thread(lambda: slow_draw.get("/view/module_sec_13f?refresh=1"))
    load.join(3)
    assert got and "older" in got[0].get_data(as_text=True) and slow_draw.calls == [1]


def test_a_draw_that_starts_as_the_refresh_drops_the_page_waits_2787(slow_draw, monkeypatch):
    """The page is dropped under the draw's lock, so no draw can write its page in between and lose it."""
    from pathlib import Path
    from revenuechaser.app import runners
    slow_draw.page.write_text("<html>older</html>", encoding="utf-8")
    slow_draw.release.set()
    real, held = Path.unlink, []

    def unlink(self, *a, **kw):
        if self == slow_draw.page:
            held.append(runners.SEC13F_DRAW.locked())
        return real(self, *a, **kw)
    monkeypatch.setattr(Path, "unlink", unlink)
    assert "drawn</html>" in slow_draw.get("/view/module_sec_13f?refresh=1").get_data(as_text=True)
    assert held == [True] and slow_draw.calls == [1] and not runners.SEC13F_DRAW.locked()


def test_a_failed_draw_frees_the_lock(slow_draw):
    slow_draw.error = RuntimeError("store locked")
    slow_draw.release.set()
    assert slow_draw.get().status_code == 500
    slow_draw.error = None
    assert "drawn</html>" in slow_draw.get().get_data(as_text=True) and slow_draw.calls == [1, 1]


def test_a_re_render_that_cannot_start_frees_the_lock_2694(monkeypatch):
    import threading
    from revenuechaser.app import dashboard, runners

    def no_thread(self):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr(threading.Thread, "start", no_thread)
    assert dashboard._sec13f_rerender_in_background() is False
    assert not runners.SEC13F_DRAW.locked()
