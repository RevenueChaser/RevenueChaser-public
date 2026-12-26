"""The nightly IBKR contract list: near expiries are read again within a budget, only new contracts are added."""
from __future__ import annotations

import csv
import datetime as dt
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "options_contracts" / "build_contracts.py"
TODAY = dt.date.today()
NEAR, NEXT, FAR = ((TODAY + dt.timedelta(days=d)).strftime("%Y%m%d") for d in (3, 10, 60))


class Gateway:
    """One name with three expiries; ``strikes`` is what IBKR lists now. It has no ``connect``: ib_async's asks for the
    account's positions and executions."""

    def __init__(self):
        self.strikes = {NEAR: [100, 105], NEXT: [100], FAR: [100]}
        self.asked: list[str] = []
        self.stalled = False
        self.broken = ""             # an expiry IBKR never answers
        self.chains: list[tuple] = []
        self.wrapper = NS(clientId=0)
        self.client = NS(connectAsync=lambda *a: a)
        self.connected: list[tuple] = []

    def run(self, connecting):
        self.connected.append(connecting)

    def disconnect(self): ...

    def qualifyContracts(self, stock):
        stock.conId = 1

    def reqSecDefOptParams(self, *a):
        self.chains.append(a)
        return [NS(exchange="SMART", expirations=list(self.strikes))]

    def reqContractDetails(self, option):
        if self.stalled or option.expiry == self.broken:
            raise TimeoutError("contract service")
        self.asked.append(option.expiry)
        return [NS(contract=NS(conId=int(option.expiry) * 1000 + k, symbol="NVDA", strike=k, right="C",
                               lastTradeDateOrContractMonth=option.expiry, tradingClass="NVDA", multiplier="100"))
                for k in self.strikes[option.expiry]]


@pytest.fixture
def job(monkeypatch, tmp_path):
    gateway = Gateway()
    monkeypatch.setitem(sys.modules, "ib_async", NS(
        IB=lambda: gateway, Stock=lambda *a: NS(conId=0), Index=lambda *a: NS(conId=0), Option=lambda sym, expiry, *a, **kw: NS(expiry=expiry)))
    spec = importlib.util.spec_from_file_location("build_contracts", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for name, file in (("OUT", ""), ("NAMES", "names.csv"), ("CONTRACTS", "contracts_all.csv"), ("DONE", "done_all.csv")):
        monkeypatch.setattr(mod, name, tmp_path / file)
    monkeypatch.setattr(mod, "INDEXES", {})
    mod.NAMES.write_text("symbol,spot\nNVDA,100\n")
    mod.CONTRACTS.write_text(",".join(mod.FIELDS) + "\n" + "".join(
        f"{int(e) * 1000 + 100},NVDA,{e},C,100,NVDA,100,2026-12-01\n" for e in (NEAR, NEXT, FAR)))
    mod.DONE.write_text(f"symbol,expiry,kept,at\nNVDA,{NEAR},1,2026-12-10T00:15:00+00:00\n"
                        f"NVDA,{NEXT},1,2026-12-03T00:15:00+00:00\nNVDA,{FAR},1,2026-12-01T00:15:00+00:00\n")
    return mod, gateway


def ids(mod):
    return [int(r["conId"]) for r in csv.DictReader(open(mod.CONTRACTS))]


def test_a_strike_added_later_enters_the_list_once_and_nothing_is_lost(job):
    mod, gateway = job
    before = ids(mod)
    assert mod.main() == 0
    assert gateway.asked == [NEXT, NEAR]                    # the longest unread first; 60 days away is not read again
    assert ids(mod) == before + [int(NEAR) * 1000 + 105]
    assert mod.main() == 0
    assert ids(mod) == before + [int(NEAR) * 1000 + 105]


def test_the_connection_asks_nothing_of_the_account(job):
    mod, gateway = job
    assert mod.main() == 0 and gateway.connected == [("127.0.0.1", 4001, 90, 30)] and gateway.wrapper.clientId == 90


def test_the_budget_ends_a_night_and_the_next_one_goes_on(job, monkeypatch):
    mod, gateway = job
    monkeypatch.setattr(mod, "REREAD_CONTRACTS", 1)
    assert mod.main() == 0 and gateway.asked == [NEXT]
    assert mod.main() == 0 and gateway.asked == [NEXT, NEAR]


def test_new_expiries_count_in_the_budget(job, monkeypatch):
    mod, gateway = job
    new = (TODAY + dt.timedelta(days=90)).strftime("%Y%m%d")
    gateway.strikes[new] = [100]
    monkeypatch.setattr(mod, "REREAD_CONTRACTS", 1)
    assert mod.main() == 0 and gateway.asked == [new]


def test_one_expiry_that_never_answers_does_not_hold_up_the_others(job):
    mod, gateway = job
    gateway.broken = NEXT
    assert mod.main() == 0 and gateway.asked == [NEAR]


def test_a_stalled_reread_does_not_ask_for_a_gateway_restart(job):
    mod, gateway = job
    gateway.stalled = True
    before = ids(mod)
    assert mod.main() == 0 and ids(mod) == before


def test_a_stall_on_a_new_expiry_still_does(job):
    mod, gateway = job
    gateway.strikes[(TODAY + dt.timedelta(days=90)).strftime("%Y%m%d")] = [100]
    gateway.stalled = True
    assert mod.main() == 3


def test_an_index_is_read_as_an_index_and_for_its_near_expiries_only(job, monkeypatch):
    mod, gateway = job
    monkeypatch.setattr(mod, "INDEXES", {"SPX": "CBOE"})
    monkeypatch.setattr(mod, "INDEX_EXPIRIES", 2)
    monkeypatch.setattr(mod, "REREAD_CONTRACTS", 0)
    assert mod.main() == 0
    assert [a[:3] for a in gateway.chains] == [("NVDA", "", "STK"), ("SPX", "", "IND")]
    assert gateway.asked == [NEAR, NEXT]                    # NVDA's three were read before; SPX's third is left out
    assert [(r["symbol"], r["expiry"]) for r in csv.DictReader(open(mod.DONE))][-2:] == [("SPX", NEAR), ("SPX", NEXT)]


def test_an_index_that_fails_holds_up_nothing(job, monkeypatch):
    mod, gateway = job
    monkeypatch.setattr(mod, "INDEXES", {"SPX": "CBOE"})
    gateway.broken = NEAR
    assert mod.main() == 0 and NEXT in gateway.asked


def test_the_indexes_are_the_apps_own():
    from revenuechaser.core.providers import ibkr_tws
    assert f"INDEXES = {ibkr_tws.INDEXES}".replace("'", '"') in SCRIPT.read_text()
