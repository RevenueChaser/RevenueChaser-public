"""#1753: the AI infrastructure debt section. Every borrower, number and data set here is invented (F34: nothing
read from TickerInside goes into this public repository).

The section reads the builder's ``ai_debt`` rows through ``market.ai_debt``; these tests hand it the rows the
builder's own ``rows_of`` makes from an invented file, so the board is tested against the shape the builder serves.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.module_credit_report import ai_debt, board
from revenuechaser.rcdata.build import tickerinside_ai_debt as builder


def _snap(dataset="2031q2", total=3.0e9, alpha=2.0e9, beta=1.0e9):
    return {"dataset": dataset, "value_usd": total, "funds": 12, "periods_ended": ["2031-04-30", "2031-06-30"],
            "borrower_kinds": [{"borrower_kind_key": "gpu", "borrowers": 1, "value_usd": alpha,
                                "convertible_share": 0.25, "typical_rate": 9.0},
                               {"borrower_kind_key": "dc", "borrowers": 1, "value_usd": beta,
                                "convertible_share": 0.0, "typical_rate": 5.5}],
            "borrowers": [{"borrower": "Beta Racks (Gamma campus)", "slug": "beta", "borrower_kind_key": "dc",
                           "value_usd": beta, "convertible_share": 0.0, "funds": 4, "typical_rate": 5.5},
                          {"borrower": "Alpha Compute", "slug": "alpha", "borrower_kind_key": "gpu",
                           "value_usd": alpha, "convertible_share": 0.25, "funds": 9, "typical_rate": 9.0}]}


def _hist(dataset="2031q2"):
    old = [{"dataset": f"2030q{q}", "value_usd": 1.0e9, "borrower_kinds": [{"borrower_kind_key": "dc",
                                                                           "value_usd": 1.0e9}],
            "by_borrower": [{"slug": "beta", "value_usd": 1.0e9}]} for q in (2, 3, 4)]
    q1 = {"dataset": "2031q1", "value_usd": 2.0e9, "borrower_kinds": [{"borrower_kind_key": "dc", "value_usd": 1.0e9},
                                                                     {"borrower_kind_key": "gpu", "value_usd": 1.0e9}],
          "by_borrower": [{"slug": "beta", "value_usd": 1.0e9}, {"slug": "alpha", "value_usd": 1.0e9}]}
    now = {"dataset": dataset, "value_usd": 3.0e9, "borrower_kinds": [{"borrower_kind_key": "dc", "value_usd": 1.0e9},
                                                                     {"borrower_kind_key": "gpu", "value_usd": 2.0e9}],
           "by_borrower": []}
    return {"data_sets": old + [q1, now]}


def _served(snap, hist) -> list[dict]:
    """What ``ai_debt`` serves for these files: a data set's snapshot rows where it has them, else its history's."""
    out = []
    for label, by_source in builder.rows_of(snap, hist).items():
        source = "snapshot" if "snapshot" in by_source else "history"
        out += [{"dataset": label, **r, "source": source} for r in by_source[source]]
    return out


@pytest.fixture
def serve(monkeypatch):
    monkeypatch.setattr(ai_debt, "_spread", lambda sid, today: None)

    def _serve(rows):
        monkeypatch.setattr(ai_debt, "_rows", lambda today: rows)
    return _serve


def _html():
    return ai_debt.render(ai_debt.payload(date(2031, 9, 1)))


def _row(html, name):
    cut = html[html.index(f"<b>{name}</b>"):]
    return cut[:cut.index("</tr>")]


def test_the_section_splits_straight_from_convertible_and_says_q_q(serve, monkeypatch):
    serve(_served(_snap(), _hist()))
    monkeypatch.setattr(ai_debt, "_spread", lambda sid, today: {"value": 3.5, "date": date(2031, 8, 29),
                                                               "low": 2.5, "high": 3.75} if sid == "BAMLH0A0HYM2" else None)
    html = _html()
    alpha = _row(html, "Alpha Compute")
    assert "$2.00B" in alpha and "+100%" in alpha                        # held, and against 2031q1
    assert alpha.index(">$1.50B<") < alpha.index(">$500M<")              # straight, then convertible
    beta = html[html.index("<b>Beta Racks</b>"):]
    assert "Gamma campus" in beta and ">0%<" in beta[:beta.index("</tr>")]
    assert html.index("Alpha Compute") < html.index("Beta Racks")       # largest first
    assert "+50% q/q" in html and "+200% y/y" in html                    # 2.0bn -> 3.0bn, and 1.0bn four sets back
    assert "3.50% · —" in html and "1y 2.50–3.75%" in html               # IG not in the store is a dash
    assert "$500M" in html and "16.7% of held" in html                   # convertible total and share
    assert 'href="https://tickerinside.com/ai-infrastructure-debt/"' in html and "CC BY 4.0" in html


def test_nothing_served_is_the_empty_state(serve, rawstore_tmp_db):
    serve([])
    page = board.render_html(board.payload(), today=date(2031, 9, 1))
    assert "AI infrastructure debt" in page and "Not built yet" in page


def test_only_history_rows_are_not_a_section_yet(serve):
    rows = [r for r in _served(_snap(), _hist()) if r["source"] == "history"]
    serve(rows)
    assert ai_debt.payload(date(2031, 9, 1)) is None


def test_change_words():
    assert ai_debt.change(1.0, None) == ("new", "k")
    assert ai_debt.change(1.004, 1.0) == ("0%", "k")
    assert ai_debt.change(0.5, 1.0) == ("-50%", "neg")


def test_y_y_and_q_q_are_picked_by_label_and_a_missing_quarter_is_a_dash(serve):
    hist = _hist()
    hist["data_sets"] = [s for s in hist["data_sets"] if s["dataset"] != "2031q1"]   # one quarter not published
    serve(_served(_snap(), hist))
    html = _html()
    assert "— q/q · +200% y/y" in html                                    # 2030q2 is still four quarters back
    assert ">—</span>" in _row(html, "Alpha Compute")                     # no earlier set: a dash, not "new"


def test_a_borrower_absent_a_quarter_back_is_new(serve):
    hist = _hist()
    hist["data_sets"][3]["by_borrower"] = [{"slug": "beta", "value_usd": 1.0e9}]
    serve(_served(_snap(), hist))
    assert ">new</span>" in _row(_html(), "Alpha Compute")


def test_the_chart_has_a_bar_for_the_snapshot_set_even_when_the_history_ends_before_it(serve):
    hist = _hist()
    hist["data_sets"] = hist["data_sets"][:-1]
    serve(_served(_snap(), hist))
    assert ">31q2</text>" in _html()


def test_a_row_of_an_unforeseen_shape_costs_the_section_not_the_page(serve, rawstore_tmp_db):
    rows = _served(_snap(), _hist())
    next(r for r in rows if r["dataset"] == "2031q2" and r["row_kind"] == "total")["value_usd"] = "not a number"
    serve(rows)
    page = board.render_html(board.payload(), today=date(2031, 9, 1))
    assert "The stored file could not be drawn" in page and "No report has been read yet." in page


def test_a_read_that_fails_costs_the_section_not_the_page(monkeypatch, rawstore_tmp_db):
    def boom(today):
        raise RuntimeError("market file unreadable")
    monkeypatch.setattr(ai_debt, "_rows", boom)
    page = board.render_html(board.payload(), today=date(2031, 9, 1))
    assert "The stored file could not be drawn" in page and "No report has been read yet." in page


def test_shift():
    assert ai_debt.shift("2026q3", 4) == "2025q3" and ai_debt.shift("2026q1", 1) == "2025q4"
    assert ai_debt.shift("bad", 1) is None


def test_the_spread_is_the_newest_point_and_its_one_year_range_and_a_bad_point_is_a_dash(monkeypatch):
    from revenuechaser.rcdata import needs
    asked = {}

    class Ans:
        rows = [{"series_id": "S", "obs_date": date(2031, 8, 1), "value": 4.0},
                {"series_id": "S", "obs_date": date(2031, 8, 29), "value": 3.5},
                {"series_id": "S", "obs_date": date(2031, 3, 1), "value": 2.5}]

    def ask(need, **kw):
        asked.update(kw, need=need)
        return Ans
    monkeypatch.setattr(needs, "ask", ask)
    got = ai_debt._spread("S", date(2031, 9, 1))
    assert got == {"value": 3.5, "date": date(2031, 8, 29), "low": 2.5, "high": 4.0}
    assert asked["need"] == "market.series" and asked["series_ids"] == ["S"]
    assert (asked["start"], asked["end"]) == (date(2030, 8, 31), date(2031, 9, 1))      # one year back
    Ans.rows = [{"series_id": "S", "obs_date": date(2031, 8, 29), "value": "n/a"}]
    assert ai_debt._spread("S", date(2031, 9, 1)) is None


def test_money_never_says_zero_for_a_holding():
    assert ai_debt.money(0.2e6) == "<$1M" and ai_debt.money(1.25e9) == "$1.25B" and ai_debt.money(None) == "—"


def test_money_reads_its_branch_on_the_rounded_millions():
    # #2254 BC-CRED-F1: 999.6M rounds to 1000M, so it is written in billions, never "$1000M"
    assert ai_debt.money(999.6e6) == "$1.00B" and ai_debt.money(-999.6e6) == "$-1.00B"
    assert ai_debt.money(999.4e6) == "$999M"


@pytest.mark.parametrize("label", ["2026q5", "2026q0"])
def test_shift_refuses_a_label_that_is_not_a_quarter(label):
    # #2254 BC-CRED-F2: "2026q5" used to be shifted as if quarter 5 existed
    assert ai_debt.shift(label, 1) is None


def test_a_borrower_with_no_convertible_share_has_no_split_and_stays_out_of_the_convertible_total(serve):
    # #2254 BC-CRED-F8: an unknown share is a dash, never "all straight"
    rows = _served(_snap(), _hist())
    for r in rows:
        if r["dataset"] == "2031q2" and r["row_kind"] == "borrower" and r["row_key"] == "beta":
            r["convertible_share"] = None
    serve(rows)
    html = _html()
    beta = _row(html, "Beta Racks")
    straight = beta[beta.index('data-h="Straight"'):]
    assert straight.startswith('data-h="Straight">—<') and 'data-h="Convertible">—<' in beta
    assert "25.0% of held" in html          # alpha's 500M over alpha's 2.0B: beta's 1.0B is not in the base


def test_a_set_with_snapshot_rows_is_whole_even_when_its_total_row_is_from_history(serve):
    # #2254 BC-CRED-M2: the set's source came from its total row alone
    rows = _served(_snap(), _hist())
    for r in rows:
        if r["dataset"] == "2031q2" and r["row_kind"] == "total":
            r["source"] = "history"
    serve(rows)
    p = ai_debt.payload(date(2031, 9, 1))
    assert p is not None and p["snapshot"]["dataset"] == "2031q2"


def test_rows_asks_the_served_ai_debt_need_for_the_day(monkeypatch):
    """The one wiring the fake ``_rows`` above skips: the need's name and the day (xs3-25.2-I1)."""
    from types import SimpleNamespace
    from revenuechaser.rcdata import needs
    asked = []
    monkeypatch.setattr(needs, "ask", lambda name, **kw: asked.append((name, kw)) or SimpleNamespace(rows=["r"]))
    assert ai_debt._rows(date(2031, 9, 1)) == ["r"]
    assert asked == [("market.ai_debt", {"as_of": date(2031, 9, 1)})]
