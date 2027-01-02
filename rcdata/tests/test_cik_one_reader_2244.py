"""One reader of a CIK (#2244 xs2-43-I4, xs2-41-I4, xs2-29-I6): ``core.identity.cik.norm_cik``, and what each caller
answers for a value that is none."""
from __future__ import annotations

from revenuechaser.module_fundamentals import events
from revenuechaser.rcdata import read
from revenuechaser.rcdata.build import cik_history


def test_a_seed_row_whose_cik_is_no_ascii_number_is_left_out_not_an_error(tmp_path, monkeypatch):
    """``"²".isdigit()`` is true and ``int`` refuses it, so such a row stopped every build that reads the pairs."""
    seed = tmp_path / "successor_ciks.csv"
    seed.write_text("successor_cik,predecessor_cik,join,effective_date\n2,²,,\n4,0000000003,,\n6,12345678901,,\n",
                    encoding="utf-8")
    monkeypatch.setattr(cik_history, "SEED_FILE", seed)
    cik_history.seed.cache_clear()
    try:
        assert cik_history.seed() == {"3": "4"}
    finally:
        cik_history.seed.cache_clear()


def test_a_read_of_what_is_no_cik_finds_nothing_and_does_not_raise():
    assert [read._cik(v) for v in ("0000789019", "0000001047127", 789019, "²", "n/a", "", None)] == [
        "789019", "1047127", "789019", "²", "n/a", "", ""]
    assert read.statements("²") == []


def test_the_event_rule_reads_a_cik_as_the_builders_do_and_a_zero_as_none():
    """``int`` also takes ``1_000`` and ``+5``, which are no CIK: they would name another company's events."""
    assert [events._norm_cik(v) for v in ("0001234", 1234, "1_000", "+5", "0000", 0, None)] == [
        "1234", "1234", None, None, None, None, None]
