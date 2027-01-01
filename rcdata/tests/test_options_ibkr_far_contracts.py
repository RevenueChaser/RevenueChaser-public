"""``ibkr/far_contracts`` (#746 step 6): the evening IBKR snapshot of every far-dated contract of the contract list,
and the ``option_far_contract`` rows it makes with #746's opened-share rule. The gateway is the fake socket of
``ibkr_fixture``; no real socket is opened."""
from __future__ import annotations

import csv
from datetime import date, datetime, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.core.providers import ibkr_tws as ibkr
from revenuechaser.module_leaps import board
from revenuechaser.rcdata import read, serving
from revenuechaser.rcdata.build import DATASETS, base
from revenuechaser.rcdata.build.options import ibkr_far_contracts as far
from revenuechaser.rcdata.build.options import ibkr_iv

from .ibkr_fixture import FakeGateway
from .options_fixture import SESSION

# SESSION is Monday 26 Oct 2026; New York is UTC-4 until 1 Nov 2026.
EVENING = datetime(2026, 10, 26, 21, 0, tzinfo=timezone.utc)          # 17:00 New York, D's evening
MORNING = datetime(2026, 10, 27, 12, 0, tzinfo=timezone.utc)          # 08:00 New York, no evening open
NEXT_EVENING = datetime(2026, 10, 27, 21, 0, tzinfo=timezone.utc)     # 17:00 New York on the next session
AFTER_NEXT = datetime(2026, 10, 28, 12, 0, tzinfo=timezone.utc)       # the next session's evening has passed
NEXT = date(2026, 10, 27)
FAR_EXPIRY = "20280121"


def at(monkeypatch, when: datetime) -> None:
    monkeypatch.setattr(calendar, "_now", lambda: when)


@pytest.fixture(autouse=True)
def evening(monkeypatch):
    at(monkeypatch, EVENING)


@pytest.fixture
def gateway(monkeypatch):
    gw = FakeGateway(last_bar=SESSION)
    monkeypatch.setattr(ibkr, "CONNECT", gw.connect)
    return gw


@pytest.fixture
def contracts(tmp_path, monkeypatch):
    """Writes the contract list (the CSV the IBKR contract build writes) and points the dataset at it."""
    path = tmp_path / "contracts_all.csv"
    monkeypatch.setenv(far.CONTRACTS_ENV, str(path))

    def write(rows):
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["conId", "symbol", "expiry", "right", "strike", "tradingClass", "multiplier", "added"])
            for r in rows:
                w.writerow([r[0], r[1], r[2], r[3], r[4], r[5] if len(r) > 5 else r[1], "100", "2026-12-03"])
    return write


def run():
    return base.run_request({"dataset": far.NAME, "params": {}}, sleep=lambda s: None)


def rows_of(session: date) -> dict[str, dict]:
    with serving.open_read("options") as con:
        cur = con.execute("SELECT * FROM option_far_contract WHERE session_date = ?", [session])
        cols = [d[0] for d in cur.description]
        return {r["option_symbol"]: r for r in (dict(zip(cols, row)) for row in cur.fetchall())}


# ── the client ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_client_reads_an_options_volume_and_open_interest_then_cancels(gateway):
    gateway.option_ticks = {11: {"volume": 1000, "oi": 100, "close": 2.5}, 12: {"volume": 7, "oi": 40}}
    call = ibkr.OptionContract(11, "NVDA", FAR_EXPIRY, 110.0, "C", "NVDA")
    put = ibkr.OptionContract(12, "NVDA", FAR_EXPIRY, 90.0, "P", "NVDA")
    gone = ibkr.OptionContract(13, "NVDA", FAR_EXPIRY, 80.0, "P", "NVDA")
    with ibkr.TWSClient("127.0.0.1", 4001, client_id=far.CLIENT_ID) as c:
        got = c.option_quotes(5, [call, put, gone], 1.0)
    assert got[11] == {"volume": 1000.0, "oi": 100.0, "close": 2.5, "error": None}
    assert got[12]["oi"] == 40.0, "a put's open interest is tick 28, a call's 27"
    assert got[13] == {"volume": None, "oi": None, "close": None, "error": 200}
    asked = [f for f in gateway.sent if f[0] == "1"]
    assert [f[2] for f in asked] == ["5", "6", "7"] and {f[5] for f in asked} == {"OPT"}
    assert {f[-4] for f in asked} == {"101"}, "generic tick 101: option open interest"
    assert sorted(f[2] for f in gateway.sent if f[0] == "2") == ["5", "6", "7"], "every subscription is cancelled"
    assert set(gateway.message_ids()) <= {"71", "1", "2"}, "market data only: no account, position or order message"


def test_the_snapshot_has_a_client_id_no_other_ibkr_job_uses():
    assert far.CLIENT_ID not in (ibkr.CLIENT_ID, 92), "73 is iv_history's, 92 the 6 Dec trial's"


# ── the snapshot ───────────────────────────────────────────────────────────────────────────────────────────────

def test_the_evening_snapshot_asks_every_far_contract_of_the_list_in_batches_of_90(gateway, contracts):
    contracts([(1000 + i, f"N{i % 7}", FAR_EXPIRY, "C", 100 + i) for i in range(200)]
              + [(5, "NEAR", "20261120", "C", 10)])
    gateway.option_ticks = {1000 + i: {"volume": i, "oi": 10} for i in range(200)}
    row = run()
    assert row["result"] != "failed", row["note"]
    asked = [f for f in gateway.sent if f[0] == "1"]
    assert len(asked) == 200 and "5" not in {f[3] for f in asked}, "a contract under 183 days is not asked"
    start_api = next(f for f in gateway.sent if f[0] == "71")
    assert start_api[2] == str(far.CLIENT_ID)
    assert far.done_path(SESSION).exists() and len(far.read_snapshot(SESSION)) == 200
    assert far.BATCH == 90


def test_no_snapshot_outside_the_evening(gateway, contracts, monkeypatch):
    contracts([(11, "NVDA", FAR_EXPIRY, "C", 110)])
    gateway.option_ticks = {11: {"volume": 5, "oi": 1}}
    at(monkeypatch, MORNING)
    run()
    assert gateway.connects == 0 and not far.snapshot_path(SESSION).exists(), "volume is only the evening's"


def test_a_gateway_down_is_a_skip_that_stays_due(gateway, contracts):
    contracts([(11, "NVDA", FAR_EXPIRY, "C", 110)])
    gateway.down = True
    row = run()
    assert row["result"] == "skipped" and "IBKR gateway" in row["note"]


LIVE_LOGIN = (10197, "No market data during competing live session")


def test_a_gateway_wide_refusal_writes_nothing_and_the_session_stays_due(gateway, contracts):
    """#1778 review note 1: a 10197 on every contract is not a read; the session must not end ``done`` on it."""
    contracts([(11, "NVDA", FAR_EXPIRY, "C", 110), (12, "NVDA", FAR_EXPIRY, "P", 90)])
    gateway.option_refusals = {11: LIVE_LOGIN, 12: LIVE_LOGIN}
    row = run()
    assert row["result"] == "skipped" and "10197" in row["note"]
    assert far.read_snapshot(SESSION) == {} and not far.done_path(SESSION).exists()
    gateway.option_refusals = {}
    gateway.option_ticks = {11: {"volume": 5, "oi": 1}, 12: {"volume": 3, "oi": 2}}
    assert run()["result"] != "failed"
    assert set(far.read_snapshot(SESSION)) == {11, 12} and far.done_path(SESSION).exists(), "read on the next run"


def test_a_contract_the_gateway_refused_stays_due_while_the_rest_is_written(gateway, contracts):
    contracts([(11, "NVDA", FAR_EXPIRY, "C", 110), (12, "NVDA", FAR_EXPIRY, "P", 90), (13, "GONE", FAR_EXPIRY, "C", 1)])
    gateway.option_ticks = {11: {"volume": 5, "oi": 1}}
    gateway.option_refusals = {12: (354, "Requested market data is not subscribed")}
    row = run()
    assert row["result"] != "failed" and "refused" in row["note"]
    assert set(far.read_snapshot(SESSION)) == {11, 13}, "an unknown contract (200) is a read; a 354 is not"
    assert not far.done_path(SESSION).exists(), "a refused contract keeps the session open"
    gateway.option_refusals = {}
    gateway.option_ticks[12] = {"volume": 0, "oi": 7}
    run()
    assert far.done_path(SESSION).exists() and set(far.read_snapshot(SESSION)) == {11, 12, 13}
    assert [f[3] for f in gateway.sent if f[0] == "1"][-1:] == ["12"], "the second run asks only the refused one"


def test_a_notice_beside_an_empty_contract_is_a_read(gateway, contracts):
    """10090 and 10167 are notices (``ibkr_spx_chain.NOTICES``), here as in the SPX reader (#2241 xs2-40-I5): a
    contract with no value and only a notice was asked again in every run."""
    contracts([(11, "NVDA", FAR_EXPIRY, "C", 110), (12, "NVDA", FAR_EXPIRY, "P", 90)])
    gateway.option_ticks = {11: {"volume": 5, "oi": 1}}
    gateway.option_refusals = {12: (10090, "Part of requested market data is not subscribed")}
    assert run()["result"] != "failed"
    assert set(far.read_snapshot(SESSION)) == {11, 12} and far.done_path(SESSION).exists()


def test_a_whole_batch_of_notices_and_no_value_is_not_a_read(gateway, contracts):
    contracts([(11, "NVDA", FAR_EXPIRY, "C", 110), (12, "NVDA", FAR_EXPIRY, "P", 90)])
    notice = (10090, "Part of requested market data is not subscribed")
    gateway.option_refusals = {11: notice, 12: notice}
    row = run()
    assert row["result"] == "skipped" and "10090" in row["note"]
    assert far.read_snapshot(SESSION) == {} and not far.done_path(SESSION).exists()


# ── one session, one source ────────────────────────────────────────────────────────────────────────────────────

def _uw_row(session: date, symbol: str, ticker: str = "NVDA") -> dict:
    from revenuechaser.rcdata.build.options import tables
    row = {c: None for c in tables.OPTION_FAR_CONTRACT.columns}
    row.update({"session_date": session, "option_symbol": symbol, "ticker": ticker, "option_type": "call",
                "expiry": date(2028, 1, 21), "strike": 110.0, "volume": 900, "open_interest": 5, "premium": 1e6,
                "oi_status": "pending", "source": "uw", "source_as_of": session, "fetched_at": 9e9,
                "run_id": "uw-run", "observed": True})
    return row


def test_a_session_ibkr_read_is_served_from_ibkr_alone(gateway, contracts):
    """#1778 review note 2: both sources share the key; a UW row of an IBKR session (even a newer one) is not served,
    and a session only UW holds stays."""
    from revenuechaser.rcdata.build.options import tables
    older = date(2026, 10, 23)
    tables.upsert(tables.FAR_CONTRACT_SOURCE, tables.OPTION_FAR_CONTRACT,
                  [_uw_row(SESSION, "NVDA280121C00110000"), _uw_row(SESSION, "UWONLY280121C00010000", "UWONLY"),
                   _uw_row(older, "NVDA280121C00110000")])
    contracts([(11, "NVDA", FAR_EXPIRY, "C", 110)])
    gateway.option_ticks = {11: {"volume": 50, "oi": 10}}
    assert run()["result"] != "failed"
    got = rows_of(SESSION)
    assert set(got) == {"NVDA280121C00110000"}, "the UW-only contract of an IBKR session is not served"
    assert got["NVDA280121C00110000"]["source"] == "ibkr", "IBKR wins its session even against a newer fetched_at"
    assert [r["source"] for r in rows_of(older).values()] == ["uw"], "a UW-only session stays as UW's"


# ── the rows: #746's rule, unchanged ───────────────────────────────────────────────────────────────────────────

def two_evenings(gateway, contracts, monkeypatch, first: dict, second: dict, rows) -> None:
    contracts(rows)
    gateway.option_ticks = first
    assert run()["result"] != "failed"
    at(monkeypatch, NEXT_EVENING)
    gateway.option_ticks = second
    assert run()["result"] != "failed"


def test_opened_share_is_the_next_sessions_open_interest_change_over_the_days_volume(gateway, contracts, monkeypatch):
    rows = [(11, "NVDA", "20290119", "C", 110), (12, "NVDA", "20271217", "C", 100), (13, "AAA", FAR_EXPIRY, "P", 40),
            (14, "SPX", "20280121", "P", 5000, "SPXW"), (15, "QUIET", FAR_EXPIRY, "C", 10)]
    two_evenings(gateway, contracts, monkeypatch,
                 {11: {"volume": 3000, "oi": 130}, 12: {"volume": 3000, "oi": 15725}, 13: {"volume": 500, "oi": 1000},
                  14: {"volume": 100, "oi": 10}, 15: {"volume": 0, "oi": 50}},
                 {11: {"volume": 0, "oi": 3584}, 12: {"volume": 0, "oi": 14567}, 13: {"volume": 0, "oi": 1300},
                  14: {"volume": 0, "oi": 60}, 15: {"volume": 0, "oi": 50}}, rows)
    got = rows_of(SESSION)
    assert set(got) == {"NVDA290119C00110000", "NVDA271217C00100000", "AAA280121P00040000", "SPXW280121P05000000"}, \
        "one row per contract with volume, keyed by the OCC symbol (the trading class for SPXW)"
    far_leg = got["NVDA290119C00110000"]
    assert (far_leg["oi_status"], far_leg["open_interest"], far_leg["oi_next"], far_leg["oi_change"]) == \
        ("matched", 130, 3584, 3454)
    assert far_leg["opened_share"] == pytest.approx(3454 / 3000) and far_leg["out_of_range"] is True
    assert got["AAA280121P00040000"]["opened_share"] == pytest.approx(0.6)
    assert got["AAA280121P00040000"]["out_of_range"] is False
    assert all(r["source"] == "ibkr" and r["session_date"] == SESSION for r in got.values())
    assert far_leg["ticker"] == "NVDA" and far_leg["option_type"] == "call" and far_leg["days_to_expiry"] >= 183
    near = got["NVDA271217C00100000"]
    assert near["opened_share"] == pytest.approx(-1158 / 3000)
    assert (near["roll"], near["roll_partner"]) == (True, "NVDA290119C00110000"), "the roll flag of uw/far_contracts"


def test_the_newest_session_waits_for_the_next_evening(gateway, contracts):
    contracts([(11, "NVDA", FAR_EXPIRY, "C", 110)])
    gateway.option_ticks = {11: {"volume": 50, "oi": 10}}
    assert run()["result"] != "failed"
    assert rows_of(SESSION)["NVDA280121C00110000"]["oi_status"] == "pending"


def test_a_contract_the_next_snapshot_read_without_open_interest_is_missing(gateway, contracts, monkeypatch):
    two_evenings(gateway, contracts, monkeypatch, {11: {"volume": 50, "oi": 10}}, {},
                 [(11, "NVDA", FAR_EXPIRY, "C", 110)])
    assert rows_of(SESSION)["NVDA280121C00110000"]["oi_status"] == "missing"


def test_a_session_whose_next_evening_passed_unread_is_stale(gateway, contracts, monkeypatch):
    contracts([(11, "NVDA", FAR_EXPIRY, "C", 110)])
    gateway.option_ticks = {11: {"volume": 50, "oi": 10}}
    assert run()["result"] != "failed"
    at(monkeypatch, AFTER_NEXT)
    assert run()["result"] != "failed"
    row = rows_of(SESSION)["NVDA280121C00110000"]
    assert row["oi_status"] == "stale" and row["opened_share"] is None
    assert [(s["stale"], s["no_own"]) for s in read.far_contract_sessions() if s["session_date"] == SESSION] == [(1, 0)]


def test_a_contract_without_open_interest_on_its_own_day_is_counted_apart(gateway, contracts):
    contracts([(11, "NVDA", FAR_EXPIRY, "C", 110)])
    gateway.option_ticks = {11: {"volume": 50}}
    assert run()["result"] != "failed"
    assert [(s["stale"], s["no_own"]) for s in read.far_contract_sessions()] == [(1, 1)], "#3063: no late read"


# ── the wiring ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_dataset_is_registered_starts_by_hand_and_builds_the_table():
    ds = DATASETS[far.NAME]
    assert ds.starts_by_hand is True and ds.kind == "options" and ds.providers == ("ibkr",)
    assert ds.tables == ("option_far_contract",)
    assert DATASETS["uw/far_contracts"].tables == (), "one builder per table: UW only adds its Parquet now"
    assert ibkr_iv.NAME != far.NAME


def test_the_board_counts_the_ibkr_session_toward_the_twenty(gateway, contracts, monkeypatch):
    two_evenings(gateway, contracts, monkeypatch, {11: {"volume": 50, "oi": 10}}, {11: {"volume": 0, "oi": 30}},
                 [(11, "NVDA", FAR_EXPIRY, "C", 110)])
    data = board.payload(SESSION)
    assert (data["stored"], data["collecting"]) == (1, True)


def test_a_fetch_only_run_stopped_by_its_budget_stays_due_the_same_session(gateway, contracts, monkeypatch):
    # #1966: the hourly fetch pass runs with --no-duckdb, so check() is not called; the evening must stay due
    contracts([(11, "NVDA", FAR_EXPIRY, "C", 110), (12, "NVDA", FAR_EXPIRY, "P", 90)])
    gateway.option_ticks = {11: {"volume": 5, "oi": 1}, 12: {"volume": 3, "oi": 2}}
    monkeypatch.setattr(far.uw, "RUN_BUDGET_S", 0)
    row = base.run_request({"dataset": far.NAME, "params": {"no_duckdb": True}}, sleep=lambda s: None)
    assert not far.done_path(SESSION).exists()
    assert str(row["next_check_due"])[:10] == SESSION.isoformat(), "the next pass goes on where this one stopped"
    monkeypatch.setattr(far.uw, "RUN_BUDGET_S", 3600)
    row = base.run_request({"dataset": far.NAME, "params": {"no_duckdb": True}}, sleep=lambda s: None)
    assert far.done_path(SESSION).exists() and len(far.read_snapshot(SESSION)) == 2
    assert str(row["next_check_due"])[:10] > SESSION.isoformat(), "a done list waits for the next session"


def test_a_resumed_run_reads_the_snapshot_file_once_not_once_per_contract(gateway, contracts, monkeypatch):
    # #1966, 8 Dec 2026: 112k contracts against a 10,800-record snapshot spun at 100 % CPU for over an hour
    contracts([(1000 + i, "NVDA", FAR_EXPIRY, "C", 100 + i) for i in range(6)])
    gateway.option_ticks = {1000 + i: {"volume": 1, "oi": 1} for i in range(6)}
    far.snapshot_path(SESSION).parent.mkdir(parents=True, exist_ok=True)
    import gzip, json
    with gzip.open(far.snapshot_path(SESSION), "wt") as f:
        f.write(json.dumps({"conId": 1000, "symbol": "NVDA", "tradingClass": "NVDA", "expiry": FAR_EXPIRY,
                            "right": "C", "strike": 100.0, "volume": 1, "oi": 1}) + "\n")
    real, calls = far.read_snapshot, []
    monkeypatch.setattr(far, "read_snapshot", lambda d: calls.append(d) or real(d))
    base.run_request({"dataset": far.NAME, "params": {"no_duckdb": True}}, sleep=lambda s: None)
    assert len(real(SESSION)) == 6
    assert len(calls) < 6, f"read {len(calls)} times for 6 contracts: once per contract"
