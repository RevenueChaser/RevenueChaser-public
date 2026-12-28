"""The Dashboard widgets' parts (#1788), over real rows of the six live envelopes (the web app's fixture, whose
`_source` names the runs). The Python ranking must be the widget's own: the same rows in the same order."""
from __future__ import annotations

import gzip
import json
from pathlib import Path

from revenuechaser.core import v2_envelope
from revenuechaser.core import v2_widget_parts as wp

FIXTURE = json.loads((Path(__file__).resolve().parents[2] / "v2/web/src/hub/widgets.fixture.json").read_text("utf-8"))


def test_each_part_keeps_the_rows_its_widget_ranks_first():
    assert [c["ticker"] for c in wp.asymmetric_growth(FIXTURE["module_asymmetric_growth"])["ag-top"]["cards"]][0] == "ZS"
    assert [r["ticker"] for r in wp.swing(FIXTURE["module_swing_potential"])["swing-top"]["rows"]] == ["ETON", "LIND", "REPL"]
    assert [r["ticker"] for r in wp.fundamentals(FIXTURE["module_fundamentals"])["fund-top"]["rows"]] == ["PLTR", "ETON", "ARQT"]
    assert list(wp.comovement(FIXTURE["module_comovement"])["comove-top"]["groups"])[0] == "60:14"
    assert [r[0] for r in wp.sec_13f(FIXTURE["module_sec_13f"])["13f-value"]["rows"]] == ["NVDA", "AAPL", "AMZN"]


def test_relatedness_part_holds_the_counted_themes_and_a_missing_cap_adds_nothing():
    themes = wp.relatedness(FIXTURE["module_relatedness"])["rel-themes"]["themes"]
    assert len(themes) == 4
    media = next(t for t in themes if t["theme"] == "Technology Media and Telecom")
    assert media == {"theme": "Technology Media and Telecom", "count": 1, "mcap": 0}


def test_a_catchall_cluster_is_left_out_and_a_missing_figure_sinks():
    groups = dict(FIXTURE["module_comovement"]["groups"])
    groups["60:14"] = {**groups["60:14"], "catchall": True}
    assert "60:14" not in wp.comovement({"groups": groups})["comove-top"]["groups"]
    rows = [{"ticker": "NONE", "ro40": None}, {"ticker": "NEG", "ro40": -5}]
    assert [r["ticker"] for r in wp.fundamentals({"rows": rows})["fund-top"]["rows"]] == ["NEG", "NONE"]


def test_a_cluster_that_is_the_same_at_two_levels_is_one_row_with_the_level_s_word():
    """#3074: eight refiners stood on Welcome as "120-day cut" and as "250-day cut"; both are group counts."""
    def group(cut, corr):
        return {"cut": cut, "cluster_id": cut, "mean_corr": corr, "significant": True, "catchall": False}
    payload = {"groups": {"250:9": group("250", 0.77), "120:4": group("120", 0.77), "250:7": group("250", 0.6),
                          "60:1": group("60", 0.5)},
               "members": [[g, n, True] for g, names in (("250:9", (1, 2, 3)), ("120:4", (3, 2, 1)), ("250:7", (4, 5)),
                                                         ("60:1", (1, 2, 3, 4, 5))) for n in names]}
    groups = wp.comovement(payload)["comove-top"]["groups"]
    assert {k: g["cut_word"] for k, g in groups.items()} == {"120:4": "Medium", "250:7": "Fine", "60:1": "Coarse"}
    assert list(groups) == ["120:4", "250:7", "60:1"]


def test_at_most_twelve_rows_and_the_13f_history_is_left_behind():
    many = {"rows": [{"ticker": f"T{i}", "rs_rating": i} for i in range(40)]}
    assert len(wp.swing(many)["swing-top"]["rows"]) == wp.TOP
    assert all(len(row) == 4 for row in wp.sec_13f(FIXTURE["module_sec_13f"])["13f-value"]["rows"])


def test_an_empty_or_missing_board_gives_an_empty_part_not_an_error():
    for fn in (wp.asymmetric_growth, wp.swing, wp.fundamentals, wp.relatedness, wp.comovement, wp.sec_13f):
        (part,) = fn(None).values()
        assert all(not v for k, v in part.items() if k != "cols")


def test_every_part_is_inside_the_widget_budget():
    for board, fn in [("module_asymmetric_growth", wp.asymmetric_growth), ("module_swing_potential", wp.swing),
                      ("module_fundamentals", wp.fundamentals), ("module_relatedness", wp.relatedness),
                      ("module_comovement", wp.comovement), ("module_sec_13f", wp.sec_13f)]:
        for key, data in fn(FIXTURE[board]).items():
            size = len(gzip.compress(json.dumps(data, **v2_envelope.JSON_ARGS).encode()))
            assert v2_envelope.part_verdict(key, size) == v2_envelope.OK, (key, size)


def test_ag_part_from_the_packed_payload_ranks_the_same_cards():
    """The runner writes the AG payload packed (#1815), which has no ``cards`` list, so it hands the part the
    unpacked cards (``payload_cards``); read raw, the packed payload would give an empty widget."""
    from revenuechaser.module_asymmetric_growth import report
    cards = FIXTURE["module_asymmetric_growth"]["cards"]
    packed = {"schema": report.PAYLOAD_SCHEMA, "asof": "", **report.pack_cards(cards)}
    assert wp.asymmetric_growth(packed)["ag-top"]["cards"] == []
    tickers = [c["ticker"] for c in wp.asymmetric_growth({"cards": report.payload_cards(packed)})["ag-top"]["cards"]]
    assert tickers == [c["ticker"] for c in wp.asymmetric_growth({"cards": cards})["ag-top"]["cards"]]
    assert tickers[0] == "ZS"
