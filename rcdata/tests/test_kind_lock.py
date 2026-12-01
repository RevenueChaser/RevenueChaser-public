"""One lock per serving kind (avo, 1 Dec 2026: "parquetler store bazinda bekleyebilir, ama bir duckdb kurulumu varsa
diger duckdb kurulumlari bunu beklemeli").

A build holds ``rcdata_kind_<kind>`` while it builds and swaps, on top of ``rcdata_build``. A pack of a few kinds
(home-server ``rc-github-rebuild send``) takes only those kinds' locks: it holds off a build of those kinds, and
neither a build of another kind nor the builder's start gate.
"""
from __future__ import annotations

import pytest

from revenuechaser.core import job_lock
from revenuechaser.rcdata.build import base


def test_a_build_waits_for_its_kinds_lock_and_fails_when_it_stays_held(monkeypatch):
    monkeypatch.setattr(base, "KIND_LOCK_WAIT_S", 0.0)
    built = []
    monkeypatch.setattr(base, "_build_kind_many", lambda kind, members, lead: built.append(kind) or {})
    with job_lock.acquire(base.kind_lock_name("market")) as got:
        assert got
        with pytest.raises(base.SourceError, match="rcdata_kind_market"):
            base.build_kind_many("market", [], lead=None)
    assert built == [], "nothing is built while another holder packs the kind"
    assert base.build_kind_many("market", [], lead=None) == {} and built == ["market"]


def test_a_build_of_another_kind_does_not_wait(monkeypatch):
    monkeypatch.setattr(base, "KIND_LOCK_WAIT_S", 0.0)
    monkeypatch.setattr(base, "_build_kind_many", lambda kind, members, lead: {"kind": kind})
    with job_lock.acquire(base.kind_lock_name("ownership")) as got:
        assert got
        assert base.build_kind_many("market", [], lead=None) == {"kind": "market"}


def test_a_kind_lock_is_no_start_gate_for_the_builder():
    assert job_lock.writes_of(base.kind_lock_name("prices")) == ()
    with job_lock.acquire(base.kind_lock_name("prices")) as got:
        assert got
        assert job_lock.blocking_holders(base.BUILDER_LOCK) == []
