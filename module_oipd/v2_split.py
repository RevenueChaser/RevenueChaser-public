"""What v2's Implied Probability screen reads (claude-coordinator ``repos/revenuechaser/_V2plan/plans/
2026-12-24_0230_claude-a_v2-implied-probability-news-plan.md``): v1's own payload, fitted for the ticker asked, with
the words v1's page writes on the server as plain text. No provider call, no write, no file.
"""
from __future__ import annotations

import json

from revenuechaser.core.html_safe import plain
from revenuechaser.core.reporting_common import filters_meta

from . import engine, report

#: v1's help ends with what its Fetch and Refresh do; v2 has one press.
REFRESH_WORDS = "REFRESH fits the stored chain again; the board itself calls no provider."

#: What a test on past data found (avo, 31 Dec 2026; claude-coordinator, test BT03). v1's page is frozen, so v2 alone says it.
CHECKED = ("Checked on SPY, Feb 2017 to Oct 2026, with ranges rebuilt from closing quotes: the 5-95% range a week out held in "
           "452 of 493 weeks (95% interval 88.8 to 94.1%, wider if misses hang together for more than 6 weeks). 16 of 509 "
           "weeks are left out: 14 whose range passed the quoted strikes, 2 without a sound fit. Longer expiries and other "
           "names were not checked.")


def answer(ticker: str | None = None) -> dict:
    payload = engine.build(ticker)
    names, thin = payload.pop("names", None), payload.pop("names_thin", None)
    words = report.map_words(payload)
    payload.pop("expiry_map", None)          # ``map`` says it whole, in words
    if words is not None:
        words["note"] = plain(words["note"])
    out = {
        **payload, "ok": True,
        "sub": report.sub(payload), "sync": report._friendly(payload.get("asof")),
        "share_price": report._share_price(payload.get("spot")),
        "boxes": [{"value": value, "label": label, "line": line} for value, label, line in report.banner(payload)],
        "map": words, "skew": payload.get("skew", []),
        "disclaimer": f"{plain(report.DISCLAIMER)} {CHECKED}", "help": plain(report.help_body(payload, REFRESH_WORDS)),
        # None: the option list could not be read, which ``error`` says.
        "universe": None if names is None else report._filter_universe(names, thin or ()),
        "filters": filters_meta("oipd", earnings_mode="filter", themes=report._theme_catalog()),
    }
    # v1's page script takes a NaN; a JSON answer that holds one cannot be read at all.
    return json.loads(json.dumps(out), parse_constant=lambda _: None)
