"""#1753: the AI infrastructure debt section. Every borrower, number and data set here is invented (F34: nothing
read from TickerInside goes into this public repository)."""
from __future__ import annotations

import json
from datetime import date

from revenuechaser.core import rawstore
from revenuechaser.module_credit_report import ai_debt, board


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


def _get(snap, hist):
    def get(url):
        return json.dumps(hist if url.endswith("history.json") else snap).encode()
    return get


def _held():
    return rawstore.query("SELECT dataset FROM credit_report_ai_debt ORDER BY dataset", db="credit_report")


def test_fetch_keeps_one_row_a_data_set_and_a_reread_replaces_it(rawstore_tmp_db):
    assert ai_debt.fetch(_get(_snap(), _hist())) == "AI debt: data set 2031q2, 2 borrowers"
    ai_debt.fetch(_get(_snap(total=3.5e9), _hist()))
    ai_debt.fetch(_get(_snap("2031q3"), _hist("2031q3")))
    assert [r["dataset"] for r in _held()] == ["2031q2", "2031q3"]
    assert ai_debt.payload(date(2031, 9, 1))["snapshot"]["dataset"] == "2031q3"


def test_a_file_of_another_shape_is_a_note_and_the_row_held_stays(rawstore_tmp_db):
    ai_debt.fetch(_get(_snap(), _hist()))
    bad = _snap("2031q3")
    del bad["borrowers"][0]["value_usd"]
    note = ai_debt.fetch(_get(bad, _hist("2031q3")))
    assert note.startswith("AI debt: not read (ValueError") and [r["dataset"] for r in _held()] == ["2031q2"]


def test_a_failed_request_is_a_note_never_a_raise(rawstore_tmp_db):
    def get(url):
        raise OSError("refused")
    assert ai_debt.fetch(get) == "AI debt: not read (OSError: refused)" and _held() == []


def test_the_section_splits_straight_from_convertible_and_says_q_q(rawstore_tmp_db, monkeypatch):
    monkeypatch.setattr(ai_debt, "_spread", lambda sid, today: {"value": 3.5, "date": date(2031, 8, 29),
                                                               "low": 2.5, "high": 3.75} if sid == "BAMLH0A0HYM2" else None)
    ai_debt.fetch(_get(_snap(), _hist()))
    html = ai_debt.render(ai_debt.payload(date(2031, 9, 1)))
    alpha = html[html.index("<b>Alpha Compute</b>"):]
    alpha = alpha[:alpha.index("</tr>")]
    assert "$2.00B" in alpha and "+100%" in alpha                        # held, and against 2031q1
    assert ">$1.50B<" in alpha and ">$500M<" in alpha                    # straight and convertible apart
    beta = html[html.index("<b>Beta Racks</b>"):]
    assert "Gamma campus" in beta and ">0%<" in beta[:beta.index("</tr>")]
    assert html.index("Alpha Compute") < html.index("Beta Racks")       # largest first
    assert "+50% q/q" in html and "+200% y/y" in html                    # 2.0bn -> 3.0bn, and 1.0bn four sets back
    assert "3.50% · —" in html and "1y 2.50–3.75%" in html               # IG not in the store is a dash
    assert "$500M" in html and "16.7% of held" in html                   # convertible total and share
    assert 'href="https://tickerinside.com/ai-infrastructure-debt/"' in html and "CC BY 4.0" in html


def test_the_board_page_shows_the_empty_state_before_the_first_fetch(rawstore_tmp_db):
    page = board.render_html(board.payload(), today=date(2031, 9, 1))
    assert "AI infrastructure debt" in page and "Not read yet" in page


def test_change_words():
    assert ai_debt.change(1.0, None) == ("new", "k")
    assert ai_debt.change(1.004, 1.0) == ("0%", "k")
    assert ai_debt.change(0.5, 1.0) == ("-50%", "neg")


def test_y_y_and_q_q_are_picked_by_label_and_a_missing_quarter_is_a_dash(rawstore_tmp_db, monkeypatch):
    monkeypatch.setattr(ai_debt, "_spread", lambda sid, today: None)
    hist = _hist()
    hist["data_sets"] = [s for s in hist["data_sets"] if s["dataset"] != "2031q1"]   # one quarter not published
    ai_debt.fetch(_get(_snap(), hist))
    html = ai_debt.render(ai_debt.payload(date(2031, 9, 1)))
    assert "— q/q · +200% y/y" in html                                    # 2030q2 is still four quarters back
    alpha = html[html.index("<b>Alpha Compute</b>"):]
    assert ">—</span>" in alpha[:alpha.index("</tr>")]                     # no earlier set: a dash, not "new"


def test_a_borrower_absent_a_quarter_back_is_new(rawstore_tmp_db, monkeypatch):
    monkeypatch.setattr(ai_debt, "_spread", lambda sid, today: None)
    hist = _hist()
    hist["data_sets"][3]["by_borrower"] = [{"slug": "beta", "value_usd": 1.0e9}]
    ai_debt.fetch(_get(_snap(), hist))
    alpha = ai_debt.render(ai_debt.payload(date(2031, 9, 1)))
    alpha = alpha[alpha.index("<b>Alpha Compute</b>"):]
    assert ">new</span>" in alpha[:alpha.index("</tr>")]


def test_a_history_behind_the_snapshot_says_so(rawstore_tmp_db, monkeypatch):
    monkeypatch.setattr(ai_debt, "_spread", lambda sid, today: None)
    hist = _hist()
    hist["data_sets"] = hist["data_sets"][:-1]
    ai_debt.fetch(_get(_snap(), hist))
    assert "The history file ends before data set 2031q2" in ai_debt.render(ai_debt.payload(date(2031, 9, 1)))


def test_a_row_of_an_unforeseen_shape_costs_the_section_not_the_page(rawstore_tmp_db, monkeypatch):
    monkeypatch.setattr(ai_debt, "_spread", lambda sid, today: None)
    snap = _snap()
    snap["borrowers"][0]["funds"] = None
    snap["borrower_kinds"] = "not a list"
    ai_debt.fetch(_get(snap, _hist()))
    page = board.render_html(board.payload(), today=date(2031, 9, 1))
    assert "The stored file could not be drawn" in page and "No report has been read yet." in page


def test_shift():
    assert ai_debt.shift("2026q3", 4) == "2025q3" and ai_debt.shift("2026q1", 1) == "2025q4"
    assert ai_debt.shift("bad", 1) is None
