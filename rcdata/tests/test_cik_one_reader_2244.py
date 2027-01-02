"""One reader of a CIK (#2244 xs2-43-I4, xs2-41-I4, xs2-29-I6): ``core.identity.cik.norm_cik``, and what each caller
answers for a value that is none."""
from __future__ import annotations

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
    assert [read._cik(v) for v in ("0000789019", 789019, "²", "n/a", "", None)] == [
        "789019", "789019", "²", "n/a", "", ""]
    assert read.statements("²") == []
