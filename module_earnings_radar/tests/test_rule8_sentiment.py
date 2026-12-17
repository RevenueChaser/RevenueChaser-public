"""R8 — Sentiment. Table-driven, no network.

Pin: retail call share >65% -> +20 unscaled (momentum; R8_SIGN default +1);
<=65% with a real share is available at 0; no data -> unavailable (None, never
0). LM / small-lot kwargs still score if passed (the backtest replay); the
pipeline passes neither. The LM words come from the Master Dictionary file
(``lm_dictionary``), never a list in the repo (#1868).
"""
import pytest

from revenuechaser.module_earnings_radar.rules import lm_dictionary
from revenuechaser.module_earnings_radar.rules.rule8_sentiment import score


def test_no_data_unavailable_not_zero():
    r = score()
    assert r.available is False
    assert r.score is None
    assert r.coverage == 0


def test_retail_call_share_momentum_unscaled():
    r = score(retail_call_share=0.70)
    assert r.available is True
    assert r.score == 20.0
    assert r.coverage == 1.0
    assert any("extreme retail call buying" in x for x in r.reasons)


def test_retail_below_threshold_no_penalty():
    r = score(retail_call_share=0.40)
    assert r.available is True
    assert r.score == 0.0
    assert r.coverage == 1.0
    assert r.raw_metrics["retail_call_share"] == 0.40


def test_small_lot_call_share_penalty_if_passed():
    r = score(small_lot_call_share=0.70)
    assert r.available is True
    assert r.score == -15.0
    assert any("small-lot call euphoria" in x for x in r.reasons)


def test_combined_retail_and_small_lot_unscaled():
    r = score(retail_call_share=0.70, small_lot_call_share=0.70)
    assert r.available is True
    assert r.score == 5.0
    assert r.coverage == 1.0


def test_prepared_remarks_high_uncertainty(lm_lists):
    r = score(prepared_remarks="uncertain uncertain uncertain")
    assert r.available is True
    assert r.score == -15.0
    assert any("high uncertainty" in x for x in r.reasons)


def test_tone_delta_qa_more_uncertain(lm_lists):
    r = score(prepared_remarks="the business is growing well.",
              qa_section="we may face uncertain uncertain uncertain conditions.")
    assert r.available is True
    assert r.score < 0
    assert any("more uncertain in Q&A" in x for x in r.reasons)


def test_without_the_master_dictionary_the_text_is_not_measured():
    """#1868: no file, no guessed word list -- the text half is absent, never scored with something else."""
    r = score(prepared_remarks="uncertain uncertain uncertain", qa_section="uncertain may could")
    assert r.available is False and r.score is None
    from revenuechaser.module_earnings_radar.rules.rule8_sentiment import text_metrics
    assert text_metrics("uncertain", "uncertain") is None


def test_the_master_dictionary_file_is_read_by_category_and_a_removed_word_is_left_out(lm_lists):
    assert "uncertain" in lm_lists["uncertainty"] and "may" in lm_lists["weak_modal"]
    assert "loss" in lm_lists["negative"] and "strong" in lm_lists["positive"]
    assert "dropped" not in lm_lists["negative"]                    # a negative year means removed again


def test_the_words_the_old_hand_list_miscounted_are_not_sentiment(lm_lists):
    """The measured #1868 hits: "continue", "customer" counted as positive, "just", "demand" as litigious."""
    from revenuechaser.module_earnings_radar.rules.rule8_sentiment import text_metrics
    m = text_metrics("We continue to serve our customer and company.", "Just demand, conference, investment.")
    assert m["prepared_positive"] == 0 and m["qa_litigious"] == 0


def test_text_metrics_give_each_half_its_rates_and_the_tone_delta(lm_lists):
    from revenuechaser.module_earnings_radar.rules.rule8_sentiment import text_metrics
    m = text_metrics("a strong year", "it may be uncertain")
    assert m["prepared_positive"] == round(1 / 3, 4) and m["qa_uncertainty"] == 0.5
    assert m["tone_delta"] == 0.5 and m["prepared_words"] == 3
    assert "tone_delta" not in text_metrics("a strong year", None)


def test_a_file_without_the_category_columns_is_no_dictionary(tmp_path, monkeypatch):
    from revenuechaser.module_earnings_radar.rules import lm_dictionary
    f = tmp_path / "other.csv"
    f.write_text("Word,Score\nGOOD,1\n", encoding="utf-8")
    monkeypatch.setenv(lm_dictionary.ENV, str(f))
    lm_dictionary._load.cache_clear()
    assert lm_dictionary.lists() is None


def test_the_older_edition_with_one_modal_column_is_read_too(tmp_path, monkeypatch):
    """pysentiment2's LM.csv (7 Dec 2026): no Strong_Modal / Weak_Modal, one ``Modal`` column, 1 strong, 3 weak."""
    from revenuechaser.module_earnings_radar.rules import lm_dictionary
    f = tmp_path / "LM.csv"
    f.write_text("Word,Negative,Positive,Uncertainty,Litigious,Constraining,Modal\n"
                 "LOSS,2009,0,0,0,0,0\nMAY,0,0,2009,0,0,3\nMUST,0,0,0,0,0,1\n", encoding="utf-8")
    monkeypatch.setenv(lm_dictionary.ENV, str(f))
    lm_dictionary._load.cache_clear()
    lists = lm_dictionary.lists()
    assert lists["negative"] == {"loss"} and lists["uncertainty"] == {"may"}
    assert lists["weak_modal"] == {"may"} and lists["strong_modal"] == {"must"}


def test_the_default_reason_names_the_inputs_present():
    """ER-R8-F7: a pass without the retail share does not blame the retail share."""
    assert score(small_lot_call_share=0.1).reasons == ["no extreme reading in small_lot_call_share"]
    assert score(retail_call_share=0.1).reasons == ["retail share not extreme"]


def test_a_dictionary_installed_after_a_miss_is_read_without_a_restart(tmp_path, monkeypatch):
    """ER-R8-F10: the missing-file answer is not cached."""
    f = tmp_path / "late.csv"
    monkeypatch.setenv(lm_dictionary.ENV, str(f))
    assert lm_dictionary.lists() is None
    f.write_text("Word,Negative,Positive,Uncertainty,Litigious,Constraining\nLOSS,2009,0,0,0,0\n", encoding="utf-8")
    assert "loss" in lm_dictionary.lists()["negative"]
