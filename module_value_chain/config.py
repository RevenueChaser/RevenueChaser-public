"""Value Chain board configuration.

The corpus is the latest 10-K (else 20-F) per issuer; edges are supplier /
customer relations stated in Item 1 (10-K) or Item 4 (20-F). See
docs/plan_rest.md.
"""
from __future__ import annotations

from revenuechaser.core.config import OUTPUT_DIR

VALUE_CHAIN_LATEST = OUTPUT_DIR / "value_chain_latest.html"
VALUE_CHAIN_JSON = OUTPUT_DIR / "value_chain" / "value_chain_latest.json"

# First ship is a seed list; the full universe crawl is a later, resumable run.
SEED: tuple[str, ...] = (
    "NVDA", "AMD", "TSM", "ASML", "AAPL", "MSFT", "AVGO", "AMAT", "SNPS",
    "CDNS", "MU", "INTC", "QCOM", "TXN", "LRCX", "KLAC", "MRVL", "ON", "NXPI",
    "ARM", "GOOGL", "META", "AMZN", "ORCL", "CRM", "ADBE", "NOW", "PANW",
    "CRWD", "SNOW", "NET", "DDOG", "ANET", "DELL", "HPQ", "WDC", "STX",
    "TER", "MCHP", "ADI", "SWKS", "QRVO", "MPWR", "ENTG", "AZTA", "COHR",
    "SMCI", "VRT", "ETN", "APH",
)

# The heading patterns and the two length limits moved to ``rcdata/sec_sections.py``, which owns every version of
# the cut (#752). They are re-exported here unchanged, because they are read as ``config.<name>`` from
# ``rcdata/build/fundamentals/filings.py``, ``module_relatedness/config.py`` and ``module_value_chain/history.py``,
# and because this board's own tests assert on the regexes themselves. Their reasoning (a filer writes
# "Item 1 — Business" with any dash, breaks words as "Bus iness", and a 10-K stop needs the section title so a
# cross-reference does not cut the body short, #116 C17) is in that module beside the patterns.
from revenuechaser.rcdata.sec_sections import (  # noqa: F401  (re-exported for this board's callers and tests)
    DASH,
    MAX_ITEM_CHARS,
    MIN_ITEM_CHARS,
    START_PATTERNS,
    STOP_PATTERNS,
    spaced,
)

_DASH = DASH
_spaced = spaced

MAX_HOP2 = 40                 # cap edges followed on the second hop

# The board serves edges read from a Relatedness profile as well as the filings' XBRL customer lines. Read where
# the board is served (``engine._board_payload``), so the stored ``chain_mentions`` keep every edge and the switch
# needs no re-sync; off, the board falls back to the XBRL lines alone.
#
# On since 20 Nov 2026 (#1159). The census of plan v31 section 6 cleared the gate on a **fresh** sample of 200
# served-candidate edges drawn after the wrong-edge filter of #1142: 166 right of 194 markable, 85.6%, Wilson 95%
# lower bound 79.9%, against the section's rule of 0.70. avo's counting rule is the lenient one, in his own words
# "Anladim. Yani gevsek okuma bizim icin daha mantikli." (20 Nov 2026 01:26 Amsterdam): a sales channel,
# distributor, broker, royalty payer or receiver, a research or technology collaboration and a technical
# dependency are each a right link; only an outright wrong relation counts against the gate. He asked for the
# switch on at 02:56 Amsterdam ("Edges ve 92 yan kurulus eslesmesini alalim"). The labels are in
# ``fixtures/labeled_80.json`` and the board shows the rate on its Precision card.
SERVE_PROFILE_EDGES = True
#: The relations the board serves (plan v31 step 1(e)); a competitor is a Relatedness question, not a chain link.
SERVED_RELATIONS = ("customer", "supplier")

# A ticker whose CIK has no usable annual filing (none, or a 40-F) is recorded as
# a ``miss:<TICKER>`` key in ``chain_meta`` and not requested again for this many
# days, or sooner when its CIK changes (#116 C26). 7 days: the daily sync's
# repeat submissions calls drop about 7x, and a newly listed issuer's first
# 10-K still reaches the board within a week. A missing CIK is only counted.
MISS_RETRY_DAYS = 7

# Default corpus = the shared classification universe (>= the universe), so Value Chain,
# Co-movement and Relatedness read the same ticker set (core/universe.py). SEED
# remains an explicit override for tests/demos.
USE_SHARED_UNIVERSE = True

# ── The private-company chip (#1674, avo 6 Dec 2026, option B "özel şirket çipi") ───────────────────────────────
# An unresolved counterparty whose company key (``rcdata.private_names.company_key``) two or more registered funds
# hold gets a chip with the funds' own mark. The rule was argued with Grok (claude-coordinator
# ``board_value_chain/reviews/2026-12-06_0826_vc1674-xreview``, rounds 2-4, AGREED) and measured on the 70 served
# pairs of ``board_value_chain/notes/2026-12-06_1348_vc1674-m6-precision-pairs.md`` (the "row" numbers below).
#
#: Keys that show a chip. A key the funds hold but that is not here is listed for avo to mark, not chipped (round 4
#: P1, avo's card 6 Dec 2026 20:51 Amsterdam: "Evet, onay listesi"). The start is the 28 keys marked right.
PRIVATE_ALLOWED = frozenset({
    "anduril industries", "anthropic", "applied intuition", "bytedance", "canva", "cellares", "crusoe", "databricks",
    "deverra therapeutics", "epic games", "fanatics", "hologic", "mirati therapeutics", "moloco", "openai", "plaid",
    "prognomiq", "rappi", "relativity space", "sifive", "spacex", "stripe", "talon capital sponsor", "third arc bio",
    "ursa major technologies", "vast data", "waymo", "wugen",
})
#: Keys marked wrong: never a chip, whatever the allow list says.
PRIVATE_DENIED = {
    "brain": "row 10: PHVS's BRAIN is BRAIN Biotech AG, the funds hold Brain Corp",
    "tcs": "row 64: NMIH's TCS is Tata Consultancy Services, the funds hold TCS Group Holding (Tinkoff)",
    "openai foundation": "#3023: the nonprofit over OpenAI Group PBC, a legal entity of its own",
}
#: Below this the funds' mark says nothing (taken-private stubs and CVRs at $0, rows 17, 22-25, 35, 37).
PRIVATE_MIN_USD = 1_000_000
