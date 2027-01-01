"""ThetaData client (plan step 0): slots, codes, circuit, parsing. Every response body here is invented (F38)."""
from __future__ import annotations

import contextlib
from datetime import datetime

import httpx
import pytest

from revenuechaser.rcdata.build import base, thetadata

CSV = 'symbol,expiration,strike,right,timestamp\n"ABC","2027-01-15",10.000,"PUT",2026-12-08T16:00:00.000\n\n'


@pytest.fixture(autouse=True)
def theta_env(market_roots, tmp_path, monkeypatch):
    ssd, _ = market_roots
    ssd.mkdir(parents=True, exist_ok=True)
    slots = tmp_path / "slots"
    slots.mkdir()
    monkeypatch.setenv(thetadata.SLOT_ENV, str(slots))
    monkeypatch.setenv(thetadata.BASE_ENV, "http://theta.test/v3")
    return slots


@contextlib.contextmanager
def _ctx(handler):
    sleeps: list[float] = []
    ctx = base.RunContext(run_id="run-1", dataset="thetadata/test", sleep=sleeps.append)
    ctx._http = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        yield ctx, sleeps
    finally:
        ctx.close()


def _answers(*statuses, body=CSV):
    seen: list[httpx.Request] = []
    it = iter(statuses)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        status = next(it, statuses[-1])
        return httpx.Response(status, text=body if status == 200 else "")

    return handler, seen


def test_200_rows_counted_and_csv_asked():
    handler, seen = _answers(200)
    with _ctx(handler) as (ctx, _):
        r = thetadata.get(ctx, "option/history/eod", {"symbol": "ABC"})
        assert ctx.calls["thetadata"][0] == 1
    assert thetadata.rows(r) == [{"symbol": "ABC", "expiration": "2027-01-15", "strike": "10.000", "right": "PUT",
                                  "timestamp": "2026-12-08T16:00:00.000"}]
    assert seen[0].url.params["format"] == "csv" and "exclusive" not in seen[0].url.params


def test_trade_quote_pins_exclusive():
    handler, seen = _answers(200)
    with _ctx(handler) as (ctx, _):
        thetadata.get(ctx, "option/history/trade_quote", {"symbol": "ABC"})
    assert seen[0].url.params["exclusive"] == "true"


def test_472_is_empty_not_failure():
    handler, _ = _answers(472)
    with _ctx(handler) as (ctx, sleeps):
        r = thetadata.get(ctx, "option/history/open_interest")
        assert thetadata.rows(r) == [] and sleeps == []
        assert ctx.calls["thetadata"][1] == 0


def test_terminal_blip_ten_474_ends_in_one_ladder_then_probe_stops():
    handler, seen = _answers(*[474] * 10)
    with _ctx(handler) as (ctx, sleeps):
        with pytest.raises(base.SourceError):
            thetadata.get(ctx, "option/history/eod", {"symbol": "A"})
        with pytest.raises(base.ProviderStop):
            thetadata.get(ctx, "option/history/eod", {"symbol": "B"})
    assert sleeps == [5.0, 15.0, 45.0]      # one ladder, then a single probe: 65 s, not 65 s a name
    assert len(seen) == 5


def test_circuit_closes_after_a_good_probe():
    handler, _ = _answers(474, 474, 474, 474, 200, 474, 200)
    with _ctx(handler) as (ctx, sleeps):
        with pytest.raises(base.SourceError):
            thetadata.get(ctx, "x")
        thetadata.get(ctx, "x")                 # the probe answers: circuit closed
        thetadata.get(ctx, "x")                 # a 474 again gets the full ladder, then 200
    assert sleeps == [5.0, 15.0, 45.0, 5.0]


def test_transport_error_retried_like_474():
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) < 3:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200, text=CSV)

    with _ctx(handler) as (ctx, sleeps):
        thetadata.get(ctx, "x")
    assert sleeps == [5.0, 15.0]


@pytest.mark.parametrize("status", [471, 476, 478])
def test_stop_codes_stop_the_pass(status):
    handler, _ = _answers(status)
    with _ctx(handler) as (ctx, _):
        with pytest.raises(base.ProviderStop):
            thetadata.get(ctx, "x")


def test_570_asks_for_a_split():
    handler, _ = _answers(570)
    with _ctx(handler) as (ctx, _):
        with pytest.raises(thetadata.TooLarge):
            thetadata.get(ctx, "option/history/trade_quote")


def test_429_waits_and_retries():
    handler, _ = _answers(429, 429, 200)
    with _ctx(handler) as (ctx, sleeps):
        thetadata.get(ctx, "x")
        assert ctx.calls["thetadata"][2] == 2
    assert sleeps == [thetadata.QUEUE_WAIT_S] * 2


def test_missing_slot_folder_makes_no_call(theta_env, monkeypatch):
    monkeypatch.setenv(thetadata.SLOT_ENV, str(theta_env / "absent"))
    handler, seen = _answers(200)
    with _ctx(handler) as (ctx, _):
        with pytest.raises(base.SourceError, match="no call made"):
            thetadata.get(ctx, "x")
    assert seen == []


def test_failed_jobs_asked_again_do_not_read_as_a_terminal_that_is_down():
    """Two roots that time out one after the other stop a pass otherwise; the flag is closed for the next calls too."""
    handler, _ = _answers(474)
    with _ctx(handler) as (ctx, _):
        ctx.pending[thetadata._CIRCUIT] = True

        def ask(job):
            try:
                thetadata.get(ctx, "option/history/eod", {"symbol": job})
            except base.SourceError as e:
                return str(e)
            return None
        assert set(thetadata.ask_again(ctx, ask, {"AAA": "x", "BBB": "x"})) == {"AAA", "BBB"}
        assert not ctx.pending[thetadata._CIRCUIT]
        ticks = iter((0.0, 0.0, thetadata.AGAIN_S))
        ctx.clock = lambda: next(ticks)
        assert thetadata.ask_again(ctx, lambda job: None, {"AAA": "x", "BBB": "x"}) == {"BBB": "x"}, "out of time"


def test_never_more_than_four_slots(theta_env):
    with contextlib.ExitStack() as held:
        got = {held.enter_context(thetadata.slot(theta_env)) for _ in range(thetadata.SLOTS)}
        assert got == {0, 1, 2, 3}
        with pytest.raises(base.SourceError, match="no free slot"):
            with thetadata.slot(theta_env, wait_s=0):
                pass
    with thetadata.slot(theta_env, wait_s=0) as n:     # released again
        assert n == 0


def test_a_run_that_cannot_get_a_slot_stops_as_a_skip_and_stays_stopped(theta_env, monkeypatch):
    # #2084: another job held every slot; the night build waited call after call and kept the build lock 2 h.
    monkeypatch.setattr(thetadata, "SLOT_RUN_BUDGET_S", 0.2)
    handler, seen = _answers(200)
    with _ctx(handler) as (ctx, _):
        with contextlib.ExitStack() as held:
            for _ in range(thetadata.SLOTS):
                held.enter_context(thetadata.slot(theta_env))
            with pytest.raises(base.ProviderStop, match="another job holds the Terminal") as stop:
                thetadata.get(ctx, "x")
            assert stop.value.failed is False
        # the slots are free again, but this run's budget is spent: no call either
        with pytest.raises(base.ProviderStop):
            thetadata.get(ctx, "x")
    assert seen == []


def test_slot_waits_add_up_within_one_run(theta_env):
    handler, seen = _answers(200)
    with _ctx(handler) as (ctx, _):
        thetadata.get(ctx, "x")
        thetadata.get(ctx, "x")
        assert 0 <= ctx.pending[thetadata._SLOT_WAITED] < thetadata.SLOT_RUN_BUDGET_S
    assert len(seen) == 2


def test_right_and_ny_time():
    assert [thetadata.right(t) for t in ("call", "PUT", "C", "p")] == ["C", "P", "C", "P"]
    with pytest.raises(base.SourceError):
        thetadata.right("X")
    t = thetadata.ny_time("2026-12-08T16:00:00.000")
    assert t.utcoffset().total_seconds() == -5 * 3600
    with pytest.raises(base.SourceError):
        thetadata.ny_time(datetime(2026, 12, 8, 21).isoformat() + "+00:00")


def test_a_stored_answer_is_read_as_a_live_one_and_a_number_it_does_not_have_is_none(tmp_path):
    """#2244 xs2-40-I2: one reader and one number rule for every ThetaData dataset."""
    path = base.write_raw(tmp_path / "a.csv.gz", b'symbol,close\n"AAA",1.5\n,\n')
    assert thetadata.stored_rows(path) == [{"symbol": "AAA", "close": "1.5"}]
    assert thetadata.stored_rows(base.write_raw(tmp_path / "b.csv.gz", b"")) == thetadata.stored_rows(tmp_path / "none.csv.gz") == []
    assert [thetadata.positive(v) for v in ("1.5", "0", "-1", "nan", "", None)] == [1.5, None, None, None, None, None]
