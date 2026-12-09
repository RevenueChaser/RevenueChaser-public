"""Finnhub provider base (#1854): shared file pacer, HTTP boundary stops, key handling and retry pacing.

Acceptance rows A1-A8 of the #1854 plan. Every HTTP response body in this file is invented (terms N1).
"""
from __future__ import annotations

import contextlib
import json
import logging
import multiprocessing
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pytest

from revenuechaser.core import calendar, credentials
from revenuechaser.rcdata import caps, ops
from revenuechaser.rcdata.build import DATASETS, base, due, finnhub

FIXED_NOW = datetime(2026, 12, 9, 17, 0, tzinfo=timezone.utc)      # 12:00 New York, Wednesday 9 Dec 2026
FIXED_DAY = date(2026, 12, 9)
SENTINEL_KEY = "test-finnhub-sentinel-0000000000"


@pytest.fixture(autouse=True)
def finnhub_env(market_roots, monkeypatch):
    ssd, _ = market_roots
    ssd.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("FINNHUB_API_KEY", SENTINEL_KEY)
    monkeypatch.setattr(calendar, "_now", lambda: FIXED_NOW)


def _fake_clock(start: float = 1_700_000_000.0):
    now = [start]
    sleeps: list[float] = []

    def clock() -> float:
        return now[0]

    def sleep(dt: float) -> None:
        sleeps.append(dt)
        now[0] += dt

    return now, clock, sleep, sleeps


@contextlib.contextmanager
def _ctx_with_transport(handler, *, dataset: str = "finnhub/test", run_id: str = "run-1", sleep=None):
    ctx = base.RunContext(
        run_id=run_id,
        dataset=dataset,
        sleep=sleep or (lambda dt: None),
    )
    ctx._http = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        yield ctx
    finally:
        ctx.close()


def _pace_worker(folder_str: str, spacing_s: float, count: int, barrier, out_queue) -> None:
    try:
        pacer = finnhub.FilePacer(Path(folder_str), spacing_s)
        barrier.wait(timeout=15)
        times = [pacer.wait() for _ in range(count)]
        out_queue.put(("ok", times))
    except BaseException as exc:  # noqa: BLE001 - report worker failure without waiting for queue timeout
        out_queue.put(("err", f"{type(exc).__name__}: {exc}"))
        raise


class _FinnhubTestDataset:
    """Minimal builder Dataset that calls ``finnhub.get`` in a loop swallowing ``SourceError``."""

    kind = "market"
    providers = ("finnhub",)
    tables = ()
    cadence = "daily"
    starts_by_hand = False

    def __init__(self, name: str, handler, *, paths: tuple[str, ...] = ("/item/0", "/item/1", "/item/2"),
                 write_raw: bool = False, starts_by_hand: bool = False):
        self.name = name
        self._handler = handler
        self._paths = paths
        self._write_raw = write_raw
        self.starts_by_hand = starts_by_hand
        self.written_paths: list[Path] = []

    def default_as_of(self) -> date:
        return FIXED_DAY

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        ctx._http = httpx.Client(transport=httpx.MockTransport(self._handler))
        raws: list[Path] = []
        folder = base.raw_root() / "finnhub" / self.name.replace("/", "_")
        for idx, path in enumerate(self._paths):
            try:
                response = finnhub.get(ctx, path)
            except base.SourceError:
                continue
            if self._write_raw:
                dest = base.write_raw(folder / f"item_{idx}.json", response.content)
                self.written_paths.append(dest)
                raws.append(dest)
        return raws

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        return []

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        return None

    def build(self, ctx: base.RunContext, con) -> dict[str, int]:
        return {}

    def check(self, ctx: base.RunContext, con) -> dict:
        return {"dataset": self.name, "result": "changed"}


# ── A1: shared file pacer lock across OS processes and spacing from caps.WINDOWS ───────────────────────────────

def test_a1_two_processes_share_lock_with_no_gap_under_spacing(tmp_path):
    """A1: two OS processes, 20 waits each, real flock and real clock; every gap is at least spacing_s."""
    pytest.importorskip("fcntl")
    pace_dir = tmp_path / "pace"
    pace_dir.mkdir()
    spacing_s = 0.05
    per_proc = 20

    # spawn, not fork: pytest's process has threads, and a forked child of one can deadlock (Python 3.14 warns)
    mp_ctx = multiprocessing.get_context("spawn")
    barrier = mp_ctx.Barrier(2)
    queue = mp_ctx.Queue()
    procs = [
        mp_ctx.Process(target=_pace_worker, args=(str(pace_dir), spacing_s, per_proc, barrier, queue))
        for _ in range(2)
    ]
    for proc in procs:
        proc.start()

    collected: list[float] = []
    errors: list[str] = []
    try:
        for _ in procs:
            tag, payload = queue.get(timeout=20)
            if tag == "ok":
                collected.extend(payload)
            else:
                errors.append(payload)
    finally:
        for proc in procs:
            proc.join(timeout=10)
            if proc.is_alive():
                proc.terminate()
                proc.join(timeout=5)

    assert not errors, f"worker failed: {errors}"
    assert all(proc.exitcode == 0 for proc in procs)
    assert len(collected) == 2 * per_proc
    collected.sort()
    gaps = [b - a for a, b in zip(collected, collected[1:])]
    assert all(gap >= spacing_s for gap in gaps), f"shortest gap {min(gaps):.6f}s < {spacing_s}s"


def test_a1_spacing_from_caps_window_and_minute_ceiling(tmp_path, monkeypatch):
    """A1: 1.1 s spacing for (60, 60.0) holds a 60 s window to 55 passes; (120, 60.0) gives 0.55 s."""
    assert finnhub.PROVIDER == "finnhub"
    assert caps.WINDOWS["finnhub"] == (60, 60.0)

    ctx_default = base.RunContext(run_id="a1-default", dataset="finnhub/test")
    pacer_default = finnhub.pacer(ctx_default)
    assert isinstance(pacer_default, finnhub.FilePacer)
    assert pacer_default.spacing_s == pytest.approx(1.1)

    # At 1.1 s spacing, at most 55 passes fit in a 60.0 s span (0.0, 1.1, ..., 59.4; 56th is at 60.5).
    pace_dir = tmp_path / "window"
    pace_dir.mkdir()
    now, clock, sleep, _ = _fake_clock(start=1_700_000_000.0)
    pacer = finnhub.FilePacer(pace_dir, pacer_default.spacing_s, clock=clock, sleep=sleep)
    start = now[0]
    times = [pacer.wait() for _ in range(56)]
    within_minute = [t for t in times if t - start <= 60.0]
    assert len(within_minute) == 55
    assert times[55] - start > 60.0

    monkeypatch.setitem(caps.WINDOWS, "finnhub", (120, 60.0))
    ctx_double = base.RunContext(run_id="a1-double", dataset="finnhub/test")
    assert finnhub.pacer(ctx_double).spacing_s == pytest.approx(0.55)


# ── A2: HTTP 429 stops the same run, a peer pacer, and a peer sleeping in wait() ──────────────────────────────

def test_a2_http_429_stops_same_run_and_peer_pacer_for_60s(tmp_path, monkeypatch):
    """A2: a 429 writes a 60 s stop; neither the same run nor a peer pacer sends until 60 s pass."""
    pace_dir = tmp_path / "pace"
    pace_dir.mkdir()
    now, clock, sleep, _ = _fake_clock()

    sent: list[httpx.Request] = []
    statuses = iter([429, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        code = next(statuses, 200)
        body = {"error": "rate limit"} if code == 429 else {"ok": 1}
        return httpx.Response(code, json=body, request=request)

    pacer_a = finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep)
    pacer_b = finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep)

    with _ctx_with_transport(handler, run_id="run-a") as ctx_a, \
            _ctx_with_transport(handler, run_id="run-b") as ctx_b:
        monkeypatch.setattr(finnhub, "pacer", lambda ctx: pacer_a if ctx is ctx_a else pacer_b)

        with pytest.raises(base.ProviderStop) as exc_first:
            finnhub.get(ctx_a, "/stock/test")
        assert exc_first.value.failed is False
        assert len(sent) == 1

        now[0] += 10.0
        with pytest.raises(base.ProviderStop) as exc_same:
            finnhub.get(ctx_a, "/stock/test")
        assert exc_same.value.failed is False
        assert str(exc_same.value) == str(exc_first.value)
        assert len(sent) == 1

        now[0] += 49.0  # 59 s elapsed: still inside the 60 s stop
        with pytest.raises(base.ProviderStop) as exc_peer:
            finnhub.get(ctx_b, "/stock/test")
        assert exc_peer.value.failed is False
        assert str(exc_peer.value) == str(exc_first.value)
        assert len(sent) == 1

        now[0] += 1.0   # 60 s elapsed: stop has expired
        response = finnhub.get(ctx_b, "/stock/test")
        assert response.status_code == 200
        assert len(sent) == 2


def test_a2_stop_written_while_peer_sleeps_in_wait_sends_nothing(tmp_path, monkeypatch):
    """A2: a peer already sleeping in wait() re-reads the file on wakeup and sends nothing after a stop."""
    pace_dir = tmp_path / "pace"
    pace_dir.mkdir()
    now, clock, sleep_a, _ = _fake_clock()

    sent_a: list[httpx.Request] = []
    sent_b: list[httpx.Request] = []

    def handler_a(request: httpx.Request) -> httpx.Response:
        sent_a.append(request)
        return httpx.Response(200, json={"ok": 1}, request=request)

    def handler_b(request: httpx.Request) -> httpx.Response:
        sent_b.append(request)
        return httpx.Response(200, json={"ok": 2}, request=request)

    pacer_a = finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep_a)
    peer_slept: list[float] = []

    def sleep_b_while_stop_arrives(dt: float) -> None:
        peer_slept.append(dt)
        # While peer B sleeps outside the lock, peer A writes a 429 stop to the shared pace file.
        pacer_a.stop(60, "finnhub answered 429: no call for 60 s", False)
        now[0] += dt

    pacer_b = finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep_b_while_stop_arrives)

    with _ctx_with_transport(handler_a, run_id="run-a") as ctx_a, \
            _ctx_with_transport(handler_b, run_id="run-b") as ctx_b:
        monkeypatch.setattr(finnhub, "pacer", lambda ctx: pacer_a if ctx is ctx_a else pacer_b)

        assert finnhub.get(ctx_a, "/stock/first").status_code == 200
        assert len(sent_a) == 1

        with pytest.raises(base.ProviderStop) as exc_b:
            finnhub.get(ctx_b, "/stock/second")
        assert exc_b.value.failed is False
        assert "429" in str(exc_b.value)
        assert peer_slept == [pytest.approx(1.1)]
        assert sent_b == []


# ── A3: HTTP 401 stops for 900 s, writes KEY_REFUSED failed row, holds due._key_refused ───────────────────────

def test_a3_http_401_stops_run_and_second_dataset_and_holds_due_for_day(tmp_path, monkeypatch):
    """A3: 401 stops the loop on 1 wire request, fails with KEY_REFUSED, and a second dataset inside 900 s
    sends 0 wire requests while keeping due._key_refused true."""
    assert "finnhub" in due.KEY_PROVIDERS
    assert issubclass(base.ProviderStop, BaseException)
    assert not issubclass(base.ProviderStop, Exception)

    pace_dir = tmp_path / "pace"
    pace_dir.mkdir()
    now, clock, sleep, _ = _fake_clock()

    sent: list[httpx.Request] = []
    answer_code = [401]

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        body = {"error": "bad key"} if answer_code[0] == 401 else {"ok": 1}
        return httpx.Response(answer_code[0], json=body, request=request)

    ds1 = _FinnhubTestDataset("finnhub/test_one", handler)
    ds2 = _FinnhubTestDataset("finnhub/test_two", handler)
    monkeypatch.setitem(DATASETS, ds1.name, ds1)
    monkeypatch.setitem(DATASETS, ds2.name, ds2)
    monkeypatch.setattr(base, "build_kind", lambda ctx, d: d.check(ctx, None))
    # Fresh FilePacer per call so the two runs coordinate only through the pace file on disk.
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep))

    today = FIXED_DAY.isoformat()
    row1 = base.run_request({"dataset": ds1.name, "params": {}})
    assert len(sent) == 1
    assert row1["result"] == "failed"
    assert base.KEY_REFUSED in (row1["note"] or "")
    assert base.key_refused(row1) is True
    assert due._key_refused(ds1, today) == ("finnhub", ds1.name)
    assert due._key_refused(ds2, today) == ("finnhub", ds1.name)
    is_due_ds2, why_ds2 = due.is_due(ds2)
    assert is_due_ds2 is False and "finnhub" in why_ds2

    # Second dataset inside the 900 s stop: 0 wire requests, still failed with KEY_REFUSED, newest row still holds.
    now[0] += 300.0
    row2 = base.run_request({"dataset": ds2.name, "params": {}})
    assert len(sent) == 1
    assert row2["result"] == "failed"
    assert base.KEY_REFUSED in (row2["note"] or "")
    assert base.key_refused(row2) is True
    assert due._key_refused(ds1, today) == ("finnhub", ds2.name)
    assert due._key_refused(ds2, today) == ("finnhub", ds2.name)

    # Past 900 s with a valid answer: sends again and clears the key-refused hold.
    now[0] += 600.0
    answer_code[0] = 200
    row3 = base.run_request({"dataset": ds2.name, "params": {}})
    assert len(sent) == 4
    assert row3["result"] == "changed"
    assert due._key_refused(ds1, today) is None


# ── A4: HTTP 403 stops for 900 s without KEY_REFUSED, and never relabels a live 401 stop ──────────────────────

def test_a4_http_403_stops_for_900s_without_key_refused_hold(tmp_path, monkeypatch):
    """A4: 403 stops for 900 s, fails both datasets without KEY_REFUSED, and leaves due._key_refused None."""
    pace_dir = tmp_path / "pace"
    pace_dir.mkdir()
    now, clock, sleep, _ = _fake_clock()

    sent: list[httpx.Request] = []
    answer_code = [403]

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        body = {"error": "forbidden"} if answer_code[0] == 403 else {"ok": 1}
        return httpx.Response(answer_code[0], json=body, request=request)

    ds1 = _FinnhubTestDataset("finnhub/test_403_one", handler)
    ds2 = _FinnhubTestDataset("finnhub/test_403_two", handler)
    monkeypatch.setitem(DATASETS, ds1.name, ds1)
    monkeypatch.setitem(DATASETS, ds2.name, ds2)
    monkeypatch.setattr(base, "build_kind", lambda ctx, d: d.check(ctx, None))
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep))

    today = FIXED_DAY.isoformat()
    row1 = base.run_request({"dataset": ds1.name, "params": {}})
    assert len(sent) == 1
    assert row1["result"] == "failed"
    assert base.KEY_REFUSED not in (row1["note"] or "")
    assert base.key_refused(row1) is False
    assert due._key_refused(ds1, today) is None
    assert due._key_refused(ds2, today) is None

    now[0] += 300.0
    row2 = base.run_request({"dataset": ds2.name, "params": {}})
    assert len(sent) == 1
    assert row2["result"] == "failed"
    assert base.KEY_REFUSED not in (row2["note"] or "")
    assert base.key_refused(row2) is False
    assert due._key_refused(ds1, today) is None
    assert due._key_refused(ds2, today) is None

    now[0] += 600.0
    answer_code[0] = 200
    row3 = base.run_request({"dataset": ds2.name, "params": {}})
    assert len(sent) == 4
    assert row3["result"] == "changed"


def test_a4_http_403_or_429_during_live_401_leaves_401_stop_intact(tmp_path):
    """A4: a 403 (even with a later expiry) or a 429 arriving during a live 401 stop must not relabel it."""
    pace_dir = tmp_path / "pace"
    pace_dir.mkdir()
    now, clock, sleep, _ = _fake_clock(start=1_700_000_000.0)
    pacer = finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep)

    why_401 = f"{base.KEY_REFUSED} (finnhub HTTP 401)"
    why_403 = "finnhub HTTP 403: this plan may not read the endpoint; no call for 900 s"
    why_429 = "finnhub answered 429: no call for 60 s"

    pacer.stop(900, why_401, True)
    expected_until = now[0] + 900

    now[0] += 10.0
    # 403 would end at now + 900 = start + 910 (later than 401), yet must leave the live 401 untouched.
    pacer.stop(900, why_403, True)
    pacer.stop(60, why_429, False)

    state = json.loads((pace_dir / "finnhub.pace.json").read_text(encoding="utf-8"))
    assert state["stop_until"] == pytest.approx(expected_until)
    assert state["stop_why"] == why_401
    assert state["stop_failed"] is True

    with pytest.raises(base.ProviderStop) as exc:
        pacer.wait()
    assert exc.value.failed is True
    assert base.KEY_REFUSED in str(exc.value)

    # Once the 401 stop has expired, a new 403 stop is recorded.
    now[0] = expected_until + 1.0
    pacer.stop(900, why_403, True)
    state_after = json.loads((pace_dir / "finnhub.pace.json").read_text(encoding="utf-8"))
    assert state_after["stop_why"] == why_403
    assert state_after["stop_failed"] is True
    assert state_after["stop_until"] == pytest.approx(now[0] + 900)


# ── A5: the run after a 429 skips, keeps staged raw files, and stays due ──────────────────────────────────────

def test_a5_run_after_429_skips_keeps_staged_raw_files_and_stays_due(tmp_path, monkeypatch):
    """A5: 200, 200, 429 -> 3 wire requests, 2 raw files kept, check row skipped; due semantics preserved."""
    pace_dir = tmp_path / "pace"
    pace_dir.mkdir()
    now, clock, sleep, _ = _fake_clock()

    sent: list[httpx.Request] = []
    responses = iter([(200, {"ok": 1}), (200, {"ok": 2}), (429, {"error": "rate limit"}), (200, {"ok": 4})])

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        code, body = next(responses)
        return httpx.Response(code, json=body, request=request)

    ds = _FinnhubTestDataset(
        "finnhub/test_429_stage",
        handler,
        paths=("/item/0", "/item/1", "/item/2", "/item/3"),
        write_raw=True,
    )
    monkeypatch.setitem(DATASETS, ds.name, ds)
    monkeypatch.setattr(base, "build_kind", lambda ctx, d: d.check(ctx, None))
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep))

    # Give the dataset a prior completed build so it represents a dataset past its first run.
    ops.record_check(ds.name, "changed", source_as_of="2026-12-08", next_check_due="2026-12-09")

    row = base.run_request({"dataset": ds.name, "params": {}})
    assert len(sent) == 3
    assert len(ds.written_paths) == 2
    assert all(p.is_file() for p in ds.written_paths)
    assert row["result"] == "skipped"
    assert "429" in (row["note"] or "")
    assert base.key_refused(row) is False
    assert due.is_due(ds)[0] is True

    # A starts_by_hand dataset with no prior build is not due before or after a 429 skip (due.py:267-274).
    now[0] += 120.0
    sent_hand: list[httpx.Request] = []

    def handler_hand(request: httpx.Request) -> httpx.Response:
        sent_hand.append(request)
        return httpx.Response(429, json={"error": "rate limit"}, request=request)

    ds_hand = _FinnhubTestDataset("finnhub/test_429_by_hand", handler_hand, starts_by_hand=True)
    monkeypatch.setitem(DATASETS, ds_hand.name, ds_hand)
    assert due.is_due(ds_hand) == (False, due.BY_HAND_WHY)
    row_hand = base.run_request({"dataset": ds_hand.name, "params": {}})
    assert len(sent_hand) == 1
    assert row_hand["result"] == "skipped"
    assert due.is_due(ds_hand) == (False, due.BY_HAND_WHY)


# ── A6: places the key value appears, token param refusal, and missing key ────────────────────────────────────

@pytest.mark.parametrize("status", [200, 401, 429, 500])
def test_a6_api_key_appears_only_in_header_across_statuses(status, tmp_path, monkeypatch, caplog):
    """A6: sentinel key appears only in X-Finnhub-Token header, never in URL, caplog, ops.log_call or str(err)."""
    pace_dir = tmp_path / f"pace-{status}"
    pace_dir.mkdir()
    _, clock, sleep, _ = _fake_clock()
    pacer = finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep)
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: pacer)

    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        body = {"ok": 1} if status == 200 else {"error": f"status-{status}"}
        return httpx.Response(status, json=body, request=request)

    caplog.set_level(logging.DEBUG)
    raised: BaseException | None = None
    with _ctx_with_transport(handler, run_id=f"a6-{status}") as ctx:
        if status == 200:
            response = finnhub.get(ctx, "/stock/test", params={"symbol": "FAKE"})
            assert response.status_code == 200
        elif status in (401, 429):
            with pytest.raises(base.ProviderStop) as exc_info:
                finnhub.get(ctx, "/stock/test", params={"symbol": "FAKE"})
            raised = exc_info.value
        else:
            with pytest.raises(base.SourceError) as exc_info:
                finnhub.get(ctx, "/stock/test", params={"symbol": "FAKE"})
            raised = exc_info.value

    assert captured, "at least one wire request must have been sent"
    for req in captured:
        assert req.headers.get("X-Finnhub-Token") == SENTINEL_KEY
        assert SENTINEL_KEY not in str(req.url)
        other_headers = {k: v for k, v in req.headers.items() if k.lower() != "x-finnhub-token"}
        assert all(SENTINEL_KEY not in v for v in other_headers.values())

    assert SENTINEL_KEY not in caplog.text
    if raised is not None:
        assert SENTINEL_KEY not in str(raised)
        assert SENTINEL_KEY not in repr(raised)

    ops.read_log.flush()
    log_rows = ops.recent_requests(limit=200)
    assert any("finnhub" in str(r.get("what") or "") for r in log_rows)
    for row in log_rows:
        assert SENTINEL_KEY not in repr(row)


def test_a6_token_param_rejected_before_sending_and_missing_key_raises(tmp_path, monkeypatch):
    """A6: token in params raises ValueError before sending; unset key raises SourceError naming FINNHUB_API_KEY."""
    pace_dir = tmp_path / "pace"
    pace_dir.mkdir()
    _, clock, sleep, _ = _fake_clock()
    pacer = finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep)
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: pacer)

    provider = credentials.get("finnhub")
    assert provider.env_var == "FINNHUB_API_KEY"
    assert provider.label == "Finnhub"
    assert provider.signup_url == "https://finnhub.io/dashboard"
    assert credentials.problem("finnhub") is None
    assert finnhub.headers() == {"X-Finnhub-Token": SENTINEL_KEY}

    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"ok": 1}, request=request)

    with _ctx_with_transport(handler, run_id="a6-token") as ctx:
        with pytest.raises(ValueError) as exc_token:
            finnhub.get(ctx, "/stock/test", params={"symbol": "FAKE", "token": SENTINEL_KEY})
        assert SENTINEL_KEY not in str(exc_token.value)
        assert sent == []

        monkeypatch.delenv("FINNHUB_API_KEY", raising=False)
        assert credentials.problem("finnhub") is not None
        assert "FINNHUB_API_KEY" in (credentials.problem("finnhub") or "")

        with pytest.raises(base.SourceError, match="FINNHUB_API_KEY"):
            finnhub.headers()
        with pytest.raises(base.SourceError, match="FINNHUB_API_KEY"):
            finnhub.get(ctx, "/stock/test")
        assert sent == []


# ── A7: every wire send (retries included) passes the real FilePacer ──────────────────────────────────────────

def test_a7_every_wire_send_including_500_retries_passes_file_pacer(tmp_path, monkeypatch):
    """A7: 500, 500, 200 -> 3 wire requests, real FilePacer + transport record pass, send, pass, send, pass, send."""
    pace_dir = tmp_path / "pace"
    pace_dir.mkdir()
    _, clock, pacer_sleep, pacer_sleeps = _fake_clock()
    events: list[str] = []
    backoff_sleeps: list[float] = []

    class _RecordingFilePacer(finnhub.FilePacer):
        def wait(self):
            stamp = super().wait()
            events.append("pass")
            return stamp

    pacer = _RecordingFilePacer(pace_dir, 1.1, clock=clock, sleep=pacer_sleep)
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: pacer)

    statuses = iter([500, 500, 200])
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        events.append("send")
        sent.append(request)
        code = next(statuses)
        return httpx.Response(code, json={"ok": 1} if code == 200 else {"error": "server"}, request=request)

    with _ctx_with_transport(handler, run_id="a7-retry", sleep=backoff_sleeps.append) as ctx:
        response = finnhub.get(ctx, "/stock/retry")
        assert response.status_code == 200

    assert len(sent) == 3
    assert events == ["pass", "send", "pass", "send", "pass", "send"]
    assert len(pacer_sleeps) == 2 and all(s == pytest.approx(1.1) for s in pacer_sleeps)
    assert backoff_sleeps == [base.HTTP_BACKOFF_S, base.HTTP_BACKOFF_S * 2]


def test_a7_http_get_pacer_runs_before_each_attempt_and_default_is_none(tmp_path):
    """A7 / 2b: base.http_get(..., pacer=) calls pacer.wait() after count and before every wire send;
    default pacer=None leaves existing callers unchanged."""
    pace_dir = tmp_path / "pace"
    pace_dir.mkdir()
    _, clock, pacer_sleep, _ = _fake_clock()
    events: list[str] = []
    counts_seen_at_wait: list[int] = []

    class _RecordingFilePacer(finnhub.FilePacer):
        def wait(self):
            counts_seen_at_wait.append(ctx_ref[0].calls.get("testprov", [0])[0])
            stamp = super().wait()
            events.append("pass")
            return stamp

    pacer = _RecordingFilePacer(pace_dir, 1.1, clock=clock, sleep=pacer_sleep)
    statuses = iter([500, 500, 200, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        events.append("send")
        code = next(statuses)
        return httpx.Response(code, json={"ok": 1}, request=request)

    ctx_ref: list[base.RunContext] = []
    with _ctx_with_transport(handler, run_id="a7-http-get") as ctx:
        ctx_ref.append(ctx)
        r = base.http_get(ctx, "testprov", "https://example.test/data", attempts=3, pacer=pacer)
        assert r.status_code == 200
        assert events == ["pass", "send", "pass", "send", "pass", "send"]
        assert counts_seen_at_wait == [1, 2, 3]

        # Without pacer (default None): sends directly as before.
        events.clear()
        r2 = base.http_get(ctx, "testprov", "https://example.test/plain")
        assert r2.status_code == 200
        assert events == ["send"]


# ── A8: broken pace file or folder (five cases) + defaults / clock-rollback sanity ────────────────────────────

def test_a8_missing_folder_raises_source_error_and_sends_nothing(tmp_path, monkeypatch):
    """A8 (1/5): a missing pace folder raises SourceError naming the path and sends 0 wire requests."""
    missing_dir = tmp_path / "does-not-exist"
    _, clock, sleep, _ = _fake_clock()
    pacer = finnhub.FilePacer(missing_dir, 1.1, clock=clock, sleep=sleep)
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: pacer)

    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"ok": 1}, request=request)

    with _ctx_with_transport(handler, run_id="a8-missing-dir") as ctx:
        with pytest.raises(base.SourceError) as exc_info:
            finnhub.get(ctx, "/stock/test")
    assert str(missing_dir) in str(exc_info.value)
    assert sent == []


def test_a8_corrupt_json_raises_source_error_and_sends_nothing(tmp_path, monkeypatch):
    """A8 (2/5): a pace file that is not valid JSON raises SourceError naming the path and sends 0 wire requests."""
    pace_dir = tmp_path / "bad-json"
    pace_dir.mkdir()
    pace_file = pace_dir / "finnhub.pace.json"
    pace_file.write_text("{not valid json", encoding="utf-8")

    _, clock, sleep, _ = _fake_clock()
    pacer = finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep)
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: pacer)

    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"ok": 1}, request=request)

    with _ctx_with_transport(handler, run_id="a8-bad-json") as ctx:
        with pytest.raises(base.SourceError) as exc_info:
            finnhub.get(ctx, "/stock/test")
    assert str(pace_file) in str(exc_info.value)
    assert sent == []


def test_a8_next_more_than_a_day_ahead_raises_source_error_and_sends_nothing(tmp_path, monkeypatch):
    """A8 (3/5): a pace file with next > now + 86400 raises SourceError naming the path and sends 0 wire requests."""
    pace_dir = tmp_path / "far-next"
    pace_dir.mkdir()
    now, clock, sleep, _ = _fake_clock(start=1_700_000_000.0)
    pace_file = pace_dir / "finnhub.pace.json"
    pace_file.write_text(
        json.dumps({"next": now[0] + 86401.0, "stop_until": 0, "stop_why": "", "stop_failed": False}),
        encoding="utf-8",
    )

    pacer = finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep)
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: pacer)

    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"ok": 1}, request=request)

    with _ctx_with_transport(handler, run_id="a8-far-next") as ctx:
        with pytest.raises(base.SourceError) as exc_info:
            finnhub.get(ctx, "/stock/test")
    assert str(pace_file) in str(exc_info.value)
    assert sent == []


def test_a8_missing_fcntl_raises_source_error_and_sends_nothing(tmp_path, monkeypatch):
    """A8 (4/5): without fcntl (Windows), FilePacer fails closed with SourceError naming the path and 0 sends."""
    pace_dir = tmp_path / "no-fcntl"
    pace_dir.mkdir()
    _, clock, sleep, _ = _fake_clock()
    pacer = finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep)
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: pacer)
    monkeypatch.setitem(sys.modules, "fcntl", None)
    if hasattr(finnhub, "fcntl"):
        monkeypatch.setattr(finnhub, "fcntl", None)

    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"ok": 1}, request=request)

    with _ctx_with_transport(handler, run_id="a8-no-fcntl") as ctx:
        with pytest.raises(base.SourceError) as exc_info:
            finnhub.get(ctx, "/stock/test")
    assert str(pace_dir) in str(exc_info.value)
    assert sent == []


def test_a8_missing_pace_file_is_first_call_and_sends(tmp_path, monkeypatch):
    """A8 (5/5): a missing pace file inside an existing folder is a first call, sends 1 request, and creates state."""
    pace_dir = tmp_path / "fresh"
    pace_dir.mkdir()
    _, clock, sleep, _ = _fake_clock(start=1_700_000_000.0)
    pacer = finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep)
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: pacer)

    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"ok": 1}, request=request)

    with _ctx_with_transport(handler, run_id="a8-first-call") as ctx:
        response = finnhub.get(ctx, "/stock/first")
    assert response.status_code == 200
    assert len(sent) == 1

    pace_file = pace_dir / "finnhub.pace.json"
    lock_file = pace_dir / "finnhub.pace.lock"
    assert pace_file.is_file()
    assert lock_file.is_file()
    state = json.loads(pace_file.read_text(encoding="utf-8"))
    assert set(state) == {"next", "stop_until", "stop_why", "stop_failed"}
    assert state["next"] == pytest.approx(1_700_000_001.1)
    assert state["stop_until"] == 0
    assert state["stop_why"] == ""
    assert state["stop_failed"] is False


def test_a8_missing_json_keys_default_and_clock_rollback_clamps_sleep(tmp_path):
    """Plan 2b: missing keys in finnhub.pace.json default to 0 / '' / False; clock rollback clamps wait to spacing_s."""
    pace_dir = tmp_path / "defaults"
    pace_dir.mkdir()
    pace_file = pace_dir / "finnhub.pace.json"
    pace_file.write_text("{}", encoding="utf-8")

    now, clock, sleep, sleeps = _fake_clock(start=1_700_000_000.0)
    pacer = finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep)
    assert pacer.wait() == pytest.approx(1_700_000_000.0)
    assert sleeps == []

    # Simulate wall clock stepping back by 300 s (under the 1-day corrupt threshold): sleeps at most spacing_s.
    now[0] -= 300.0
    stamp = pacer.wait()
    assert sleeps == [pytest.approx(1.1)]
    assert stamp == pytest.approx(1_700_000_000.0 - 300.0 + 1.1)


# ── Review round: a redirect is not followed, and a stop further ahead than any stop lasts is a broken file ────

def test_a6_redirect_is_not_followed_so_the_key_reaches_no_other_host(tmp_path, monkeypatch):
    """A 302 to another host: 1 wire request, none to the other host, SourceError, no retry."""
    pace_dir = tmp_path / "pace"
    pace_dir.mkdir()
    _, clock, sleep, _ = _fake_clock()
    pacer = finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep)
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: pacer)

    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        if request.url.host == "elsewhere.test":
            return httpx.Response(200, json={"ok": 1}, request=request)
        return httpx.Response(302, headers={"Location": "https://elsewhere.test/taken"}, request=request)

    ctx = base.RunContext(run_id="a6-redirect", dataset="finnhub/test", sleep=lambda dt: None)
    ctx._http = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)   # as RunContext.http
    try:
        with pytest.raises(base.SourceError) as exc_info:
            finnhub.get(ctx, "/stock/test")
    finally:
        ctx.close()
    assert exc_info.value.status == 302
    assert [r.url.host for r in sent] == ["finnhub.io"]
    assert "elsewhere" not in str(exc_info.value) and SENTINEL_KEY not in str(exc_info.value)


def test_a8_stop_further_ahead_than_any_stop_lasts_raises_source_error(tmp_path):
    """A ``stop_until`` written under a wrong wall clock is a broken file, not a stop that holds for hours."""
    pace_dir = tmp_path / "far-stop"
    pace_dir.mkdir()
    now, clock, sleep, _ = _fake_clock()
    pace_file = pace_dir / "finnhub.pace.json"
    pace_file.write_text(json.dumps({"next": 0, "stop_until": now[0] + 901.0, "stop_why": "x", "stop_failed": False}),
                         encoding="utf-8")
    pacer = finnhub.FilePacer(pace_dir, 1.1, clock=clock, sleep=sleep)
    with pytest.raises(base.SourceError) as exc_info:
        pacer.wait()
    assert str(pace_file) in str(exc_info.value)

    now[0] += 1.0     # inside the longest stop again: an ordinary stop
    with pytest.raises(base.ProviderStop):
        pacer.wait()
