"""The Settings / Data control board's two writes and one read (design v28, 30 Oct 2026).

**Apply** saves the universe the board's presses ask for: a press on a tier set only drafts, and Apply posts the
draft to the boards' settings route (Karar 86 A), which stores it and re-renders the Settings card store-only. It
saves a choice and fetches nothing. **Refresh the example rows** (Karar 90 A) reads five rows of one serving table
again, read-only, and calls no provider.
"""
from __future__ import annotations

import threading

import pytest

from revenuechaser.core import board_settings as bs
from revenuechaser.core import rawstore
from revenuechaser.core.tests.panel_client import panel_test_client


@pytest.fixture
def client(rawstore_tmp_db, monkeypatch):
    from revenuechaser.app import dashboard
    submitted = []
    monkeypatch.setattr(dashboard.jobs, "submit",
                        lambda module, params=None: submitted.append((module, params)) or "job7")
    dashboard.app.config["TESTING"] = True
    c = panel_test_client(dashboard.app)
    c.submitted = submitted
    return c






# --- Refresh the example rows: one read-only SELECT of a serving table, no cache, no provider ------------------------

import duckdb  # noqa: E402

from revenuechaser.module_settings import newdata  # noqa: E402
from revenuechaser.rcdata import serving  # noqa: E402
from revenuechaser.rcdata.build.prices import serving as prices_serving  # noqa: E402
from revenuechaser.rcdata.tests.conftest import market_roots  # noqa: E402,F401 - market roots per test


def _bars(days):
    path = serving.live_path("prices")
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    try:
        cols = ", ".join(f'"{c}" {t}' for c, t in prices_serving.SCHEMAS["price_bar_daily"])
        con.execute(f"CREATE TABLE price_bar_daily ({cols})")
        for i, day in enumerate(days):
            con.execute("INSERT INTO price_bar_daily (security_id, session_date, close, source) VALUES "
                        "(?, ?, ?, 'alpaca/bars')", [f"S{i}", day, float(i)])
    finally:
        con.close()


@pytest.fixture
def reads(monkeypatch):
    """Every serving file the route opens."""
    opened = []
    real = serving.open_read
    monkeypatch.setattr(serving, "open_read", lambda kind: opened.append(kind) or real(kind))
    newdata.clear_sample_cache()
    yield opened
    newdata.clear_sample_cache()


def _get(client, table):
    """GET the sample route with every DuckDB file it opens held to read-only."""
    connect = duckdb.connect

    def guarded(path=":memory:", read_only=False, **kw):
        assert read_only, f"the sample route opened {path} for writing"
        return connect(path, read_only=read_only, **kw)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(duckdb, "connect", guarded)
        return client.get(f"/api/settings/sample/{table}")


def test_refresh_reads_the_newest_five_rows_read_only(client, market_roots, reads):
    days = [f"2026-10-{d:02d}" for d in range(20, 29)]
    _bars(days)
    r = _get(client, "price_bar_daily")
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert body["ok"] is True and body["table"] == "price_bar_daily"
    names = [c["name"] for c in body["columns"]]
    assert names == [c for c, _ in prices_serving.SCHEMAS["price_bar_daily"]]
    day = names.index("session_date")
    assert [row[day] for row in body["rows"]] == sorted(days, reverse=True)[:newdata.SAMPLE_ROWS]
    assert reads == ["prices"], "one read-only handle on the table's own file, nothing else"
    assert client.submitted == [], "a read queues no job"


def test_refresh_reads_again_rather_than_answering_from_the_hourly_cache(client, market_roots, reads, monkeypatch):
    _bars(["2026-10-27", "2026-10-28"])
    monkeypatch.setattr(newdata, "_sample_key", lambda table, now: "this hour")
    stale = {"columns": [{"name": "close", "type": "DOUBLE"}], "rows": [[0.5]]}
    assert newdata._cached_sample("price_bar_daily", None, lambda t: stale) is stale
    fresh = _get(client, "price_bar_daily").get_json()
    assert len(fresh["rows"]) == 2, "the press reads the file, not the page's hourly sample"
    assert newdata._cached_sample("price_bar_daily", None, lambda t: stale)["rows"] == fresh["rows"], \
        "and the next render shows what the press read"




def test_a_file_never_built_is_409_and_says_so(client, market_roots, reads):
    r = _get(client, "price_bar_daily")
    assert r.status_code == 409
    assert r.get_json() == {"ok": False, "error": "the prices file has not been built yet"}


def test_a_table_missing_from_its_built_file_is_409(client, market_roots, reads):
    path = serving.live_path("prices")
    path.parent.mkdir(parents=True, exist_ok=True)
    duckdb.connect(str(path)).close()
    r = _get(client, "price_bar_daily")
    assert r.status_code == 409 and "price_bar_daily" in r.get_json()["error"]


def test_a_file_that_cannot_be_read_right_now_is_503_not_a_crash(client, market_roots, reads, monkeypatch):
    """Review S5: a press during a serving swap (the file locked or half-written) says so; it is not a 500."""
    _bars(["2026-10-28"])

    def locked(kind):
        raise duckdb.IOException("Could not set lock on file")
    monkeypatch.setattr(serving, "open_read", locked)
    r = _get(client, "price_bar_daily")
    assert r.status_code == 503
    body = r.get_json()
    assert body["ok"] is False and "could not be read right now" in body["error"] and "lock" in body["error"]


def test_a_blocks_first_open_answers_this_hours_sample_without_opening_the_file(client, market_roots, reads,
                                                                                monkeypatch):
    _bars(["2026-10-27", "2026-10-28"])
    monkeypatch.setattr(newdata, "_sample_key", lambda table, now: "this hour")
    hourly = {"columns": [{"name": "close", "type": "DOUBLE"}], "rows": [[0.5]]}
    newdata._cached_sample("price_bar_daily", None, lambda t: hourly)
    body = client.get("/api/settings/sample/price_bar_daily?cached=1").get_json()
    assert body["rows"] == [[0.5]] and reads == [], "the page already read it this hour"


def test_a_long_text_cell_is_cut_in_the_example():
    long = "x" * 5000
    assert newdata._cell(long) == "x" * newdata.SAMPLE_CELL_CHARS + "… (5,000 characters)"
    assert newdata._cell("short") == "short" and newdata._cell(3) == 3


def test_the_lookup_names_come_from_their_own_route(client, monkeypatch):
    from revenuechaser.module_settings import inventory
    monkeypatch.setattr(inventory, "_universe_tickers", lambda: ([{"ticker": "AAA", "name": "A Co"}], None))
    assert client.get("/api/settings/tickers").get_json() == {"ok": True, "tickers": [{"ticker": "AAA", "name": "A Co"}]}
    monkeypatch.setattr(inventory, "_universe_tickers", lambda: ([], "IOException: locked"))
    r = client.get("/api/settings/tickers")
    assert r.status_code == 503 and r.get_json()["ok"] is False


def _fresh_flow_cache(monkeypatch, tmp_path):
    import threading

    from revenuechaser.app import dashboard
    monkeypatch.setattr(dashboard, "_FLOW_FILE", tmp_path / "settings_flow.json", raising=False)
    monkeypatch.setattr(dashboard, "_FLOW_CACHE", {"at": 0.0, "model": None, "built_at": None, "error": None,
                                                    "thread": None})
    monkeypatch.setattr(dashboard, "_FLOW_LOCK", threading.Lock())
    return dashboard


def _flow(client):
    body = client.get("/api/settings/flow").get_json()
    return body["flow"], body["stale"], body["error"]


def test_the_data_flow_is_served_as_json_and_only_the_first_request_waits_for_it(client, monkeypatch, tmp_path):
    """#1318: v2 Settings reads the flow the v1 page draws. A first build that fails is a 503 and is never cached;
    after that a request answers the model in hand and an old one is rebuilt behind the answer."""
    from revenuechaser.module_settings import report
    dashboard = _fresh_flow_cache(monkeypatch, tmp_path)
    calls = []

    def broken():
        calls.append("broken")
        raise RuntimeError("the new data system was not read")

    monkeypatch.setattr(report, "flow_model", broken)
    r = client.get("/api/settings/flow")
    assert r.status_code == 503 and "not read" in r.get_json()["error"]

    def model():
        calls.append("built")
        return {"flow": {"files": []}, "board_cards": []}

    monkeypatch.setattr(report, "flow_model", model)
    for _ in range(2):
        body = client.get("/api/settings/flow").get_json()
        assert body["ok"] is True and body["flow"] == {"files": []} and body["board_cards"] == []
        assert body["stale"] is False and body["error"] is None
        assert body["built_at"].endswith("+00:00"), "the panel writes the data's age from built_at"
    assert calls == ["broken", "built"], "the model was rebuilt inside the minute, or a failure was cached"

    # over a minute old: the request answers the model it has at once and rebuilds behind the answer
    dashboard._FLOW_CACHE["at"] -= dashboard.FLOW_CACHE_S + 1
    import threading
    go = threading.Event()   # the rebuild is held until the request has answered, so the order is not a race
    monkeypatch.setattr(report, "flow_model",
                        lambda: go.wait(timeout=10) and {"flow": {"files": ["new"]}, "board_cards": []})
    assert _flow(client)[0] == {"files": []}
    go.set()
    dashboard._FLOW_CACHE["thread"].join(timeout=10)
    assert _flow(client) == ({"files": ["new"]}, False, None)


def test_a_rebuild_that_fails_keeps_the_old_model_and_says_stale_with_the_error(client, monkeypatch, tmp_path):
    from revenuechaser.module_settings import report
    dashboard = _fresh_flow_cache(monkeypatch, tmp_path)
    monkeypatch.setattr(report, "flow_model", lambda: {"flow": {"files": ["good"]}, "board_cards": []})
    assert _flow(client) == ({"files": ["good"]}, False, None)
    built_at = dashboard._FLOW_CACHE["built_at"]

    dashboard._FLOW_CACHE["at"] -= dashboard.FLOW_CACHE_S + 1
    monkeypatch.setattr(report, "flow_model", lambda: (_ for _ in ()).throw(OSError("locked")))
    assert client.get("/api/settings/flow").status_code == 200
    dashboard._FLOW_CACHE["thread"].join(timeout=5)
    flow, stale, error = _flow(client)
    assert flow == {"files": ["good"]} and stale is True and error == "OSError: locked"
    assert dashboard._FLOW_CACHE["built_at"] == built_at, "the age is the good model's, not the failed rebuild's"
    # the failed try waits its minute too: the requests above did not start another one
    failed = dashboard._FLOW_CACHE["thread"]
    _flow(client)
    assert dashboard._FLOW_CACHE["thread"] is failed, "a request right after a failed rebuild started a new one"


def test_twenty_requests_on_an_old_model_start_one_rebuild(client, monkeypatch, tmp_path):
    import threading

    from revenuechaser.module_settings import report
    dashboard = _fresh_flow_cache(monkeypatch, tmp_path)
    monkeypatch.setattr(report, "flow_model", lambda: {"flow": {"n": 0}, "board_cards": []})
    _flow(client)

    go, builds = threading.Event(), []

    def slow():
        builds.append(1)
        assert go.wait(timeout=10)
        return {"flow": {"n": len(builds)}, "board_cards": []}

    monkeypatch.setattr(report, "flow_model", slow)
    dashboard._FLOW_CACHE["at"] -= dashboard.FLOW_CACHE_S + 1
    for _ in range(20):
        assert _flow(client)[0] == {"n": 0}, "a request waited for the rebuild"
    go.set()
    dashboard._FLOW_CACHE["thread"].join(timeout=10)
    assert builds == [1], f"{len(builds)} rebuilds for 20 requests"
    assert _flow(client)[0] == {"n": 1}


def test_the_first_request_after_a_restart_answers_the_saved_model_and_does_not_wait(client, monkeypatch, tmp_path):
    """#1318: the build costs about 3 s on the box, over the 2 s a request may take. A restarted dashboard answers
    the model the last process saved, with that model's own ``built_at``, and rebuilds behind the answer."""
    import threading

    from revenuechaser.module_settings import report
    dashboard = _fresh_flow_cache(monkeypatch, tmp_path)
    monkeypatch.setattr(report, "flow_model", lambda: {"flow": {"n": "before"}, "board_cards": []})
    built_at = client.get("/api/settings/flow").get_json()["built_at"]

    go = threading.Event()
    monkeypatch.setattr(report, "flow_model", lambda: go.wait(timeout=10) and {"flow": {"n": "after"}, "board_cards": []})
    # the restart: a new process has no model in memory, only the file
    dashboard._FLOW_CACHE.update(at=0.0, model=None, built_at=None, error=None, thread=None)
    body = client.get("/api/settings/flow").get_json()
    assert body["flow"] == {"n": "before"} and body["built_at"] == built_at and body["stale"] is False, \
        "the first request after a restart waited for the build"
    go.set()
    dashboard._FLOW_CACHE["thread"].join(timeout=10)
    assert _flow(client)[0] == {"n": "after"}

    # a saved model that cannot be read, or has the wrong shape, is ignored and the model is built as before
    for text in ("{not json", '{"model": {"flow": {}}, "built_at": "x"}', '{"model": [], "built_at": "x"}'):
        dashboard._FLOW_FILE.write_text(text, encoding="utf-8")
        dashboard._FLOW_CACHE.update(at=0.0, model=None, built_at=None, error=None, thread=None)
        assert _flow(client) == ({"n": "after"}, False, None)


def test_the_llm_writers_are_served_as_json_with_names_and_no_values(client, monkeypatch):
    """#1318: one row a job. The card names a missing credential by its variable; no value may travel."""
    from revenuechaser.core import credentials
    fake = "sk-not-a-real-key-0123456789"
    monkeypatch.setenv("LITELLM_RC_KEY", fake)
    monkeypatch.setattr(credentials, "key_for", lambda slug: fake)   # present, however this box reads it
    r = client.get("/api/settings/llm-writers")
    body, text = r.get_json(), r.get_data(as_text=True)
    assert r.status_code == 200 and body["ok"] is True
    assert body["jobs"], "no LLM job in the card"
    assert {"job", "label", "provider", "model", "paid"} <= set(body["jobs"][0])
    writers = body["jobs"][0]["writers"]
    assert writers and all(w["available"] is True and w["missing"] is None for w in writers)
    # present is all it says: not the value, not a piece of it, not its length
    assert fake not in text and fake[:6] not in text and fake[-6:] not in text
    assert all(set(w) == {"provider", "label", "models", "paid", "available", "missing", "selectable"} for w in writers)

    monkeypatch.setattr(credentials, "key_for", lambda slug: None)
    writers = client.get("/api/settings/llm-writers").get_json()["jobs"][0]["writers"]
    assert {w["missing"] for w in writers} == {"LITELLM_RC_KEY"}, "an absent credential is named by its variable"

    from revenuechaser.module_settings import boards
    monkeypatch.setattr(boards, "llm_writers_card", lambda: (_ for _ in ()).throw(OSError("locked")))
    r = client.get("/api/settings/llm-writers")
    assert r.status_code == 503 and r.get_json()["error"] == "OSError: locked"


def test_the_flow_model_makes_no_housekeeping_write(monkeypatch):
    """The door forwards the route as a Read, so it must not run the page render's ``fail_dead_requests``."""
    from revenuechaser.module_settings import newdata, report
    from revenuechaser.rcdata import ops
    monkeypatch.setattr(ops, "fail_dead_requests", lambda: (_ for _ in ()).throw(AssertionError("a write")))
    monkeypatch.setattr(newdata, "collect", lambda: {"marker": 1})
    monkeypatch.setattr(report, "_control_view", lambda nd, payload: {"flow": nd, "board_cards": [], "error": None})
    # #2190: the lower parts are built from the same view, in the same pass
    monkeypatch.setattr(report, "settings_extras", lambda view: {"from": view["flow"]})
    assert report.flow_model() == {"flow": {"marker": 1}, "board_cards": [], "extras": {"from": {"marker": 1}}}
    monkeypatch.setattr(report, "_control_view", lambda nd, payload: {"error": "KeyError: x"})
    try:
        report.flow_model()
    except RuntimeError as exc:
        assert "KeyError" in str(exc)
    else:
        raise AssertionError("an unbuilt model answered")


def test_reading_the_flow_leaves_the_build_queue_as_it_was(client, market_roots, monkeypatch, tmp_path):
    """The real model, read through the route: the queue reads the same before and after (no housekeeping write)."""
    from revenuechaser.rcdata import ops
    _fresh_flow_cache(monkeypatch, tmp_path)
    ops.enqueue("market_series", None, by="cli")
    before = ops.read_queue(finished=20)
    assert client.get("/api/settings/flow").status_code in (200, 503)
    assert ops.read_queue(finished=20) == before


# --- #338: every served table the board draws the button for answers it, none is "unknown table" ---------------

from revenuechaser.rcdata.build import DATASETS as _DATASETS  # noqa: E402
from revenuechaser.rcdata.build.fundamentals import tables as fundamentals_tables  # noqa: E402

SERVED_TABLES = sorted({t for ds in _DATASETS.values() for t in ds.tables})


def test_every_served_table_answers_the_refresh_and_is_never_unknown(client, market_roots, reads):
    """The board draws "Refresh the example rows" for every table a dataset serves, so pressing it must never
    answer 404 "unknown table" (#338: seven tables did). With no serving file built the honest answer is 409.

    One test over the whole set rather than a case per table: the question is whether *any* served table is
    unknown to the route, and the set grows with the build registry.
    """
    assert SERVED_TABLES, "no dataset serves a table: the registry did not load"
    unknown = {t: _get(client, t).status_code for t in SERVED_TABLES}
    assert {t: code for t, code in unknown.items() if code != 409} == {}, \
        "a served table the route does not know: 404 is the board's button answering 'unknown table'"


def _peers(rows):
    path = serving.live_path("fundamentals")
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    try:
        cols = ", ".join(f'"{c}" {t}' for c, t in fundamentals_tables.SCHEMAS["peer_group"])
        con.execute(f"CREATE TABLE peer_group ({cols})")
        for cik, ticker in rows:
            con.execute("INSERT INTO peer_group (cik, ticker, peer_cik, peer_ticker, rank, level) VALUES "
                        "(?, ?, '99', 'ZZZ', 1, 'gsubind')", [cik, ticker])
    finally:
        con.close()


def test_a_served_table_no_column_dates_is_read_unordered_and_not_refused(client, market_roots, reads):
    """``peer_group`` is rebuilt whole and carries no day: the press reads it with no ORDER BY, rather than 404."""
    _peers([("1", "AAA"), ("2", "BBB")])
    r = _get(client, "peer_group")
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert body["ok"] is True and len(body["rows"]) == 2
    assert [c["name"] for c in body["columns"]] == [c for c, _ in fundamentals_tables.SCHEMAS["peer_group"]]
    assert reads == ["fundamentals"]


def test_the_lower_database_parts_come_from_the_flow_cache_and_not_with_the_flow(client, monkeypatch, tmp_path):
    """#2190: the need catalog and the Board inputs are built in the flow model's pass and served by their own
    routes; the flow route does not carry them; a part that failed is its own 503, the others still answer."""
    from revenuechaser.module_settings import report
    _fresh_flow_cache(monkeypatch, tmp_path)
    extras = {"needs": {"catalog": [{"need": "prices.daily"}], "routes": []},
              "boards": {"error": "OSError: locked"}}
    monkeypatch.setattr(report, "flow_model", lambda: {"flow": {"files": []}, "board_cards": [], "extras": extras})
    flow = client.get("/api/settings/flow").get_json()
    assert "extras" not in flow and flow["flow"] == {"files": []}
    needs = client.get("/api/settings/needs")
    assert needs.status_code == 200
    body = needs.get_json()
    assert body["ok"] is True and body["catalog"] == [{"need": "prices.daily"}] and body["stale"] is False
    boards = client.get("/api/settings/board-inputs")
    assert boards.status_code == 503 and boards.get_json() == {"ok": False, "error": "OSError: locked"}


def test_a_flow_model_saved_before_the_lower_parts_answers_503_for_them(client, monkeypatch, tmp_path):
    """#2190: a model from before this change (no ``extras``) is a 503 for the parts until its rebuild."""
    from revenuechaser.module_settings import report
    _fresh_flow_cache(monkeypatch, tmp_path)
    monkeypatch.setattr(report, "flow_model", lambda: {"flow": {"files": []}, "board_cards": []})
    r = client.get("/api/settings/board-inputs")
    assert r.status_code == 503 and "not built yet" in r.get_json()["error"]


def test_the_need_catalog_part_never_reads_the_request_log(monkeypatch):
    """#2190 (Grok): the catalog is built with an empty log reader, so ``ops.need_reads`` is not called and no
    ``log`` key is served."""
    from revenuechaser.module_settings import needs_tab, report
    from revenuechaser.rcdata import ops

    def refuse(*_a, **_k):
        raise AssertionError("need_reads was called")

    monkeypatch.setattr(ops, "need_reads", refuse)
    monkeypatch.setattr(needs_tab, "_catalog_rows", lambda _summarize: ([], None))
    part = report._needs_catalog()
    assert "log" not in part and set(part) == {"read_at", "catalog", "counts", "readers_error", "routes"}


def test_one_lower_part_that_fails_is_its_own_error_line(monkeypatch):
    """#2190: a part that raises is ``{"error": ...}``; the other part and the flow build go on."""
    from datetime import date

    from revenuechaser.module_settings import boards, report
    monkeypatch.setattr(report, "_needs_catalog", lambda: (_ for _ in ()).throw(OSError("locked")))
    monkeypatch.setattr(boards, "board_cards", lambda: [{"key": "w", "as_of": date(2026, 12, 13), "ops_tables": ["watchlist_stock"]}])
    got = report.settings_extras()
    assert got["needs"] == {"error": "OSError: locked"}
    card = got["boards"]["boards"][0]
    assert card["as_of"] == "2026-12-13", "a date reaches the cache file and the route as its text"
    assert card["reads"] == [{"from": "You (Opt / Stk)", "name": "Stock watch list", "table": "watchlist_stock",
                              "to": "ops.sqlite", "planned": False, "note": None}]


def test_the_fetch_part_is_served_from_the_flow_cache(client, monkeypatch, tmp_path):
    """#2190: the part under the Fetch/Health frame comes from the same cache; the flow route does not carry it."""
    from revenuechaser.module_settings import report
    _fresh_flow_cache(monkeypatch, tmp_path)
    fetch = {"fill_enabled": False, "universe": {"sets": []}, "files": [], "calendars": {}}
    monkeypatch.setattr(report, "flow_model", lambda: {"flow": {}, "board_cards": [], "extras": {"fetch": fetch}})
    body = client.get("/api/settings/fetch-extras").get_json()
    assert body["ok"] is True and body["fill_enabled"] is False and body["files"] == []
    assert "fetch" not in client.get("/api/settings/flow").get_json()


def test_the_files_and_the_control_lines_are_served_from_the_flow_cache(client, monkeypatch, tmp_path):
    from revenuechaser.module_settings import report
    _fresh_flow_cache(monkeypatch, tmp_path)
    extras = {"files": {"files": [], "builds": {"rows": []}}, "control": {"error": "OSError: locked"}}
    monkeypatch.setattr(report, "flow_model", lambda: {"flow": {}, "board_cards": [], "extras": extras})
    files = client.get("/api/settings/files").get_json()
    assert files["ok"] is True and files["builds"] == {"rows": []} and files["built_at"]
    control = client.get("/api/settings/control")
    assert control.status_code == 503 and control.get_json() == {"ok": False, "error": "OSError: locked"}
    assert client.submitted == []


def test_a_press_that_changes_the_page_makes_the_next_read_build_a_newer_model(client, monkeypatch, tmp_path):
    """A stock filter or a folder recount inside the cache's minute: the answer says that a newer model is on its way."""
    from revenuechaser.app import runners
    from revenuechaser.module_settings import report
    from revenuechaser.rcdata import ops
    dashboard = _fresh_flow_cache(monkeypatch, tmp_path)
    built = []
    go = threading.Event()
    monkeypatch.setattr(report, "flow_model", lambda: built.append(1) or (len(built) == 1 or go.wait(timeout=10)) and {
        "flow": {"n": len(built)}, "board_cards": []})
    first = client.get("/api/settings/flow").get_json()
    assert first["flow"] == {"n": 1} and first["rebuilding"] is False
    client.get("/api/settings/flow")
    assert len(built) == 1, "nothing changed: the minute stands"

    assert client.post(f"/api/build/switch/{ops.STOCK_FILTER_SWITCHES[0]}", json={"on": True}).status_code == 200
    behind = client.get("/api/settings/flow").get_json()
    assert behind["flow"] == {"n": 1} and behind["rebuilding"] is True
    go.set()
    dashboard._FLOW_CACHE["thread"].join(timeout=10)
    after = client.get("/api/settings/flow").get_json()
    assert after["flow"] == {"n": 2} and after["rebuilding"] is False

    monkeypatch.setattr(runners, "run_storage_picture", lambda uw: (_ for _ in ()).throw(dashboard.jobs.JobMessage("2 folders walked")))
    with pytest.raises(dashboard.jobs.JobMessage):
        dashboard._run_storage_picture()
    client.get("/api/settings/flow")
    dashboard._FLOW_CACHE["thread"].join(timeout=10)
    assert client.get("/api/settings/flow").get_json()["flow"] == {"n": 3}


def test_the_gateways_login_address_is_answered_at_the_press_and_only_when_it_is_set(client, monkeypatch):
    from revenuechaser.module_settings import inventory
    monkeypatch.setattr(inventory, "_ibkr_login_url", lambda: "https://gateway.invalid/login")
    assert client.post("/api/settings/ibkr-login").get_json() == {"ok": True, "url": "https://gateway.invalid/login"}
    assert client.get("/api/settings/ibkr-login").status_code == 405
    for unset in ("", "javascript:alert(1)"):
        monkeypatch.setattr(inventory, "_ibkr_login_url", lambda value=unset: value)
        r = client.post("/api/settings/ibkr-login")
        assert r.status_code == 404 and r.get_json() == {"ok": False, "error": "RC_IBKR_LOGIN_URL is not set"}


def test_the_flow_model_hands_the_gateways_state_and_a_failed_read_of_it_on(monkeypatch):
    """v1's page lists a gateway state that could not be read under "Some queries failed"; v2 gets the same line."""
    from revenuechaser.core import ibkr_login
    from revenuechaser.module_settings import newdata, report
    seen = []
    monkeypatch.setattr(newdata, "collect", dict)
    monkeypatch.setattr(report, "_control_view", lambda nd, payload: seen.append(payload) or {"flow": {}, "board_cards": [], "error": None})
    monkeypatch.setattr(report, "settings_extras", lambda view: view["read_errors"])
    monkeypatch.setattr(ibkr_login, "collect", lambda: {"state": "up"})
    assert report.flow_model()["extras"] == [] and seen[0]["ibkr_login_state"] == {"state": "up"}
    monkeypatch.setattr(ibkr_login, "collect", lambda: (_ for _ in ()).throw(OSError("locked")))
    assert report.flow_model()["extras"] == [{"table": "ibkr", "where": "ibkr_login.collect", "error": "OSError: locked"}]
    assert seen[1]["ibkr_login_state"] is None


def test_the_fetch_part_leaves_out_what_grafana_draws_and_keeps_only_datasets_with_a_fill(monkeypatch):
    """#2190 (Fable B1): no coverage, problems, runs or gateway; a file with no Fill or Backfill is left out."""
    from revenuechaser.module_settings import control_render, report
    monkeypatch.setattr(control_render, "client", lambda view: {"today": "2026-12-13", "calendars": {"alpaca_bars": {}}})
    filled = {"dataset": "alpaca/bars", "providers": ["alpaca"], "calendar": True, "coverage": {"share": 0.9},
              "issues_open": 3, "fill": {"cells": [{"key": "A", "label": "A", "n": 5, "picked": True}], "why": None,
                                         "calendar": True}}
    plain = {"dataset": "sec/forms", "providers": [], "calendar": False, "coverage": None, "issues_open": 0,
             "fill": {"cells": [], "why": "no tier"}}
    view = {"read_at_iso": "2026-12-13T11:00:00+00:00", "fill_enabled": False, "fill_off_why": "off",
            "gateway": {"login": "https://x"}, "universe": {"sets": [], "include": [], "tickers": {"E": ["SPY"]}, "filled_session": "2026-12-11"},
            "files": [{"name": "prices", "color": "#1", "datasets": [filled]},
                      {"name": "sec_forms", "color": "#2", "datasets": [plain]}]}
    got = report.fetch_extras(view)
    assert [f["name"] for f in got["files"]] == ["prices"]
    assert set(got["files"][0]["datasets"][0]) == {"dataset", "providers", "fill", "calendar"}
    assert "gateway" not in got and got["universe"]["tickers"] == {"E": ["SPY"]} and got["spine"] is None
    assert got["universe"]["filled_session"] == "2026-12-11", "the bar count names its session"
