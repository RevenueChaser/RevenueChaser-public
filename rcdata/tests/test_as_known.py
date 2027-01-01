"""``rcdata/as_known`` (#3019): a past day read from the raw files, with nothing in it that came later."""
from __future__ import annotations

import copy
import gzip
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from revenuechaser.core.calendar import NY
from revenuechaser.rcdata import as_known
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import common, companyfacts
from revenuechaser.rcdata.build.prices import wrds_history
from revenuechaser.rcdata.build.spine import wrds

from . import fund_fixture as fx

MSFT, CTX = "789019", SimpleNamespace(run_id="t")
FY25, Q1_27 = ("revenue", "annual", date(2025, 6, 30)), ("revenue", "quarterly", date(2026, 9, 30))


def _sidecar(raw: Path, read_at: datetime) -> None:
    base.write_raw_json(common.meta_path(raw), {"fetched_at": read_at.timestamp()})


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=NY)


def _keep_facts(read_at: str, body: dict) -> None:
    raw = companyfacts.cik_dir(MSFT) / f"{read_at[:10]}.json.gz"
    base.write_raw_json(raw, body)
    _sidecar(raw, _at(read_at))


def _known(day: date) -> dict:
    rows = as_known.facts([MSFT], day)[MSFT]
    keys = [(r["field"], r["period_type"], r["period_end"]) for r in rows]
    assert len(keys) == len(set(keys))                                   # one row a key, as the store serves it
    return dict(zip(keys, rows))


def _keep_prices(read_at: str, *rows: tuple, name: str = "", year: int = 2026) -> None:
    keys = ("gvkey", "iid", "datadate", "prccd", "cshoc", "curcdd")
    raw = wrds_history.raw_dir("secd", year) / f"{name or read_at[:10]}{wrds_history.RAW_SUFFIX}"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_bytes(gzip.compress("\n".join(json.dumps(dict(zip(keys, r))) for r in rows).encode()))
    _sidecar(raw, _at(read_at))


def _row(day: str, close: float | None = 10.0, shares: float | None = 100.0, gvkey: str = "000001") -> tuple:
    return gvkey, "01", day, close, shares, "USD"


def _closes(first: date, day: date) -> list[tuple]:
    return [(r["session_date"].isoformat(), r["close"], r["shares_outstanding"])
            for r in as_known.prices(["000001:01"], first, day)["000001:01"]]


# ── facts ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_restated_figure_reads_as_it_stood_before_the_day_opened():
    before = fx.msft_facts()
    after = copy.deepcopy(before)
    after["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0]["val"] = 270_000
    _keep_facts("2026-11-05T19:00", before)
    _keep_facts("2026-11-20T19:00", after)
    assert _known(date(2026, 11, 20))[FY25]["value"] == 281_000          # read that evening: not known at the open
    row = _known(date(2026, 11, 21))[FY25]
    assert (row["value"], row["read_at"]) == (270_000, _at("2026-11-20T19:00"))
    assert Path(row["raw_file"]).name == "2026-11-20.json.gz"


def test_a_day_before_the_first_read_is_cut_by_the_filing_date():
    _keep_facts("2026-11-05T19:00", fx.msft_facts(with_new_quarter=True))      # the quarter was filed on 27 Oct 2026
    assert Q1_27 not in _known(date(2026, 10, 27))
    assert _known(date(2026, 10, 28))[Q1_27]["value"] == 80_000


def test_a_filing_of_the_day_itself_is_not_known_yet():
    _keep_facts("2026-10-27T08:00", fx.msft_facts(with_new_quarter=True))      # filed and read before that open
    assert Q1_27 not in _known(date(2026, 10, 27)) and FY25 in _known(date(2026, 10, 27))


def test_a_bank_known_by_its_sic_code_alone_reads_its_two_lines(monkeypatch):
    body = fx.msft_facts()
    for tag, val in (("InterestIncomeExpenseNet", 200_000), ("NoninterestIncome", 30_000)):
        body["facts"]["us-gaap"][tag] = {"units": {"USD": [
            fx._fact(val, "2025-06-30", fx.K25, "2025-07-30", "10-K", "FY", 2025, "2024-07-01")]}}
    _keep_facts("2026-11-05T19:00", body)
    assert _known(date(2026, 11, 20))[FY25]["value"] == 281_000
    monkeypatch.setattr(companyfacts, "sic", {MSFT: "6141"}.get)
    assert _known(date(2026, 11, 20))[FY25]["value"] == 230_000         # #3222


def test_no_raw_file_and_nothing_filed_yet_are_told_apart():
    _keep_facts("2026-11-05T19:00", fx.msft_facts())
    assert as_known.facts([f"0000{MSFT}", "1"], date(2020, 1, 2)) == {f"0000{MSFT}": [], "1": None}


# ── prices ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_corrected_share_count_reads_as_it_stood_before_the_day_opened():
    _keep_prices("2026-11-04T05:00", _row("2026-10-30"), _row("2026-11-02"), _row("2026-11-03", 11.0),
                 _row("2026-11-04", 12.0), _row("2026-11-03", 5.0, gvkey="000002"))        # 4 Nov: the day itself
    _keep_prices("2026-11-10T09:30", _row("2026-11-02", shares=200.0), _row("2026-11-03", 11.0),
                 _row("2026-11-03", 11.0),                                # sent twice
                 _row("2026-11-09", None, None))                          # a day Compustat has no price for (#423)
    first = date(2026, 11, 1)
    # The file of that morning holds the session before.
    assert _closes(first, date(2026, 11, 4)) == [("2026-11-02", 10.0, 100.0), ("2026-11-03", 11.0, 100.0)]
    # The correction came after 10 Nov opened, so the older file still answers, now with 4 Nov too.
    assert _closes(first, date(2026, 11, 10)) == [("2026-11-02", 10.0, 100.0), ("2026-11-03", 11.0, 100.0),
                                                  ("2026-11-04", 12.0, 100.0)]
    assert _closes(first, date(2026, 11, 11)) == [("2026-11-02", 10.0, 200.0), ("2026-11-03", 11.0, 100.0)]


def test_an_answer_asked_later_under_a_past_days_name_is_not_known_then():
    _keep_prices("2026-12-20T12:00", _row("2026-01-05"), name="2026-01-10")
    with pytest.raises(LookupError, match="2026-12-20"):
        as_known.prices(["000001:01"], date(2026, 1, 1), date(2026, 1, 15))


def test_a_file_with_no_sidecar_fails_the_call():
    _keep_prices("2026-11-04T05:00", _row("2026-11-03"))
    common.meta_path(wrds_history.raw_dir("secd", 2026) / "2026-11-04.jsonl.gz").unlink()
    with pytest.raises(FileNotFoundError):
        as_known.prices(["000001:01"], date(2026, 11, 1), date(2026, 11, 5))


def test_a_new_year_not_read_yet_is_skipped_until_its_first_session_is_over():
    _keep_prices("2026-12-31T05:00", _row("2026-12-30"))
    assert _closes(date(2026, 12, 1), date(2027, 1, 4)) == [("2026-12-30", 10.0, 100.0)]     # the first session
    with pytest.raises(LookupError, match="2027 were never read"):
        as_known.prices(["000001:01"], date(2026, 12, 1), date(2027, 1, 5))


def test_an_empty_span_is_refused():
    with pytest.raises(ValueError, match="no session"):
        as_known.prices(["000001:01"], date(2026, 11, 5), date(2026, 11, 5))


def test_a_file_older_than_the_span_is_not_read_as_no_price():
    """Compustat was asked after 5 Nov opened, so on 5 Nov the file of 4 Nov still counts, and it ends on 3 Nov."""
    _keep_prices("2026-11-04T05:00", _row("2026-11-03"))
    _keep_prices("2026-11-05T10:00", _row("2026-11-03"), _row("2026-11-04"))
    with pytest.raises(LookupError, match="no session from 2026-11-04"):
        as_known.prices(["000001:01"], date(2026, 11, 4), date(2026, 11, 5))
    assert _closes(date(2026, 11, 4), date(2026, 11, 6)) == [("2026-11-04", 10.0, 100.0)]
    _keep_prices("2026-11-09T05:00", _row("2026-11-06"))
    with pytest.raises(LookupError, match="no session from 2026-11-07"):       # a Saturday: its first session is the 9th
        as_known.prices(["000001:01"], date(2026, 11, 7), date(2026, 11, 10))


def test_an_id_without_a_price_is_in_the_answer():
    _keep_prices("2026-11-04T05:00", _row("2026-11-03"))
    assert as_known.prices(["000009:01"], date(2026, 11, 1), date(2026, 11, 5)) == {"000009:01": []}


# ── What it rests on ──────────────────────────────────────────────────────────────────────────────────────────

def test_a_later_read_leaves_the_earlier_raw_files_alone(monkeypatch):
    """The raw files are the only record of a past day: a fetch that overwrote or removed one would lose it."""
    answers = iter([{"facts": {"n": 1}}, {"facts": {"n": 2}}])
    monkeypatch.setattr(common, "sec_get", lambda *a, **k: SimpleNamespace(json=lambda: next(answers)))
    monkeypatch.setattr(companyfacts, "_accessions", lambda body: set())
    first, second = (companyfacts.read_company(CTX, MSFT, date(2026, 11, d)) for d in (5, 6))
    assert [base.read_raw_json(p)["facts"]["n"] for p in (first, second)] == [1, 2]

    lines = iter([b"first", b"second"])
    monkeypatch.setattr(wrds, "query", lambda ctx, sql, raw: raw.write_bytes(next(lines)))
    ask = wrds_history.WrdsPrices()._ask
    first, second = (ask(CTX, "secd", 2026, date(2026, 11, d)) for d in (5, 6))
    assert [p.read_bytes() for p in (first, second)] == [b"first", b"second"]

    # The sidecars the fetches really write are the ones ``as_known`` reads.
    for folder, suffix in ((companyfacts.cik_dir(MSFT), ".json.gz"),
                           (wrds_history.raw_dir("secd", 2026), wrds_history.RAW_SUFFIX)):
        reads = as_known._reads(folder, suffix)
        assert len(reads) == 2 and all(datetime.now(NY) - at < timedelta(minutes=5) for at, _ in reads)


def test_no_board_and_no_build_reads_it():
    root = Path(as_known.__file__).parents[1]
    readers = [str(p.relative_to(root)) for top in ("rcdata", "core", "app", "v2", "scripts", *root.glob("module_*"))
               for p in (root / top).rglob("*.py") if "as_known" in p.read_text(encoding="utf-8")]
    assert sorted(readers) == ["rcdata/as_known.py", "rcdata/tests/test_as_known.py"]
