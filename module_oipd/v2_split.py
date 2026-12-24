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
        "map": words,
        "disclaimer": plain(report.DISCLAIMER), "help": plain(report.help_body(payload, REFRESH_WORDS)),
        # None: the option list could not be read, which ``error`` says.
        "universe": None if names is None else report._filter_universe(names, thin or ()),
        "filters": filters_meta("oipd", earnings_mode="filter", themes=report._theme_catalog()),
    }
    # v1's page script takes a NaN; a JSON answer that holds one cannot be read at all.
    return json.loads(json.dumps(out), parse_constant=lambda _: None)
