"""#2354 (LA1-I1), #2266 LA1-F2 and LA1-F3: ``company.profile`` party quotes are checked against the message sent, and
one company whose text changed under the run is skipped, not the run.

Muse's audit found 29 of 200 profiles with a customer or supplier quote the filing does not hold. The check empties
such a quote and keeps the party's name and share; a quote from the context lines (ENB) or a kept 300-character
prefix (MNST) is in the message and stays.
"""
from __future__ import annotations

import json
from dataclasses import replace

from revenuechaser.rcdata import sec_profile
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.sec_reads import asker, company_profile, questions, reads

from .test_sec_reads import TEXT, chat, env, parse, run  # noqa: F401 - env is the autouse fixture

MESSAGE = ("Company: ACME\nCustomers named in the filing: Walmart accounted for 25% of net sales.\n"
           "Our largest supplier is Foxconn, which assembles our devices.")


def _profile(customers=(), suppliers=()) -> dict:
    return sec_profile.parse(json.dumps({"summary": "ACME makes devices.", "customers": list(customers),
                                         "suppliers": list(suppliers)}))


def test_a_party_quote_not_in_the_message_is_emptied_and_the_party_stays():
    prof = _profile(customers=[{"name": "Walmart", "share": 0.25, "quote": "Walmart accounted for 25% of net sales"},
                               {"name": "Target", "share": 0.1, "quote": "Target accounted for 10% of net sales"}],
                    suppliers=[{"name": "Foxconn", "quote": "Our largest supplier is Foxconn"}])
    got = sec_profile.check(prof, MESSAGE)
    assert [(c["name"], c["share"], c["quote"]) for c in got["customers"]] == [
        ("Walmart", 0.25, "Walmart accounted for 25% of net sales"), ("Target", 0.1, "")]
    assert got["suppliers"][0]["quote"] == "Our largest supplier is Foxconn"
    assert got["quotes_dropped"] == 1


def test_a_profile_whose_quotes_all_hold_is_unchanged():
    prof = _profile(suppliers=[{"name": "Foxconn", "quote": "Our largest supplier is Foxconn"}])
    assert sec_profile.check(prof, MESSAGE) == prof


def test_the_merge_carries_the_count_over_the_chunks():
    a = {**_profile(customers=[{"name": "Target", "quote": ""}]), "quotes_dropped": 1}
    b = {**_profile(suppliers=[{"name": "Foxconn", "quote": ""}]), "quotes_dropped": 2}
    merged, _labels = sec_profile.merge_chunks([(a, 100), (b, 100)])
    assert merged["quotes_dropped"] == 3


def test_the_profile_question_runs_the_check():
    assert company_profile.PROFILE.check is sec_profile.check


def test_a_company_whose_text_is_gone_is_skipped_and_the_run_goes_on(http_mock):
    http_mock.add("/chat/completions", chat('{"products": ["Azure"]}'))

    def fill(cik, inp):
        if cik == "320193":
            raise base.SourceError(f"cik {cik} has no text any more")
        return replace(inp, text=TEXT[cik], messages=(f"Company {cik}: {TEXT[cik]}",))

    q = questions.register(questions.Question(
        id="test.gone", owner="test", system="List the products as JSON.", prompt_version="t1",
        scope=lambda: ["789019", "320193"],
        inputs=lambda wanted: {c: questions.Input(f"acc-{c}", f"{c}.htm", None, "", "ours-2", hash=f"h-{c}")
                               for c in wanted},
        parse=parse, fill=fill))
    check = run()
    assert "cik 320193 skipped this run" in check["note"]
    assert {k[2]: r["status"] for k, r in reads.held(q.id).items()} == {"789019": "ok"}


def test_a_source_error_for_many_companies_stops_the_run(http_mock):
    http_mock.add("/chat/completions", chat('{"products": ["Azure"]}'))
    ciks = [str(100 + i) for i in range(asker.TRANSIENT_STOP + 1)]

    def fill(cik, inp):
        raise base.SourceError("the forms table is gone")

    questions.register(questions.Question(
        id="test.gone.all", owner="test", system="List the products as JSON.", prompt_version="t1",
        scope=lambda: ciks,
        inputs=lambda wanted: {c: questions.Input(f"acc-{c}", f"{c}.htm", None, "", "ours-2", hash=f"h-{c}")
                               for c in wanted},
        parse=parse, fill=fill))
    check = run()
    assert check["result"] == "failed" and reads.held("test.gone.all") == {}


def test_a_long_quote_is_cut_on_a_whole_word_and_the_check_keeps_it():
    """#2414 SC057-T1-I2-p1: a quote over ``MAX_QUOTE`` ended mid-word; it now ends on the last whole word."""
    long_quote = "Walmart accounted for " + "a large part of our net sales in every region " * 8
    assert len(long_quote) > sec_profile.MAX_QUOTE
    prof = _profile(customers=[{"name": "Walmart", "share": 0.25, "quote": long_quote}])
    quote = prof["customers"][0]["quote"]
    assert len(quote) <= sec_profile.MAX_QUOTE and long_quote.startswith(quote)
    assert long_quote[len(quote)] == " "                   # the next character is a space: no word was cut
    assert sec_profile.check(prof, "Company: ACME\n" + long_quote)["customers"][0]["quote"] == quote
