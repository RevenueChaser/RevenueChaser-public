"""``sec/cover_shares``: the shares outstanding per class from the cover page of each new 10-K and 10-Q.

The cover's ``dei:EntityCommonStockSharesOutstanding`` is a dimensioned fact for an issuer with several classes (one
context per ``us-gaap:StatementClassOfStockAxis`` member), and the SEC's company facts leave dimensioned facts out,
so it is read from the filing's own XBRL instance: ``<primary document stem>_htm.xml`` in the filing's folder, the
instance EDGAR extracts from an inline XBRL filing. Each class's ``dei:TradingSymbol`` (a fact of the 12(b) table
in a context with the same class member) names the symbol it trades under; a class with no symbol (Alphabet's Class
B) is kept, unlisted. A fact with any other dimension (``dei:LegalEntityAxis``, a co-registrant) is not the issuer's.

**Which filings.** A run reads the SEC's daily index (``daily-index/<year>/QTR<n>/master.<YYYYMMDD>.idx``) of every
weekday of the ``LOOKBACK`` days before ``as_of`` and takes the ``FORMS`` filings of Tier A CIKs. Until every Tier A
CIK has one filing, a run also fills ``FILL_PER_RUN`` CIKs that have none (by CIK), with the newest ``FORMS`` filing
their submissions file names. Each filing needs its submissions file (``data.sec.gov``; the primary document's name
and whether it is inline XBRL) and the instance: two requests, through the box's shared SEC bucket
(``core/sec_throttle.py``), or ``SEC_INTERVAL_S`` apart when it cannot be used (``sec_throttle.FALLBACK_RATE``, this
process's share of the SEC's 10), with the builder's User-Agent.

**Raw**: ``raw/sec/daily_index/master.<YYYYMMDD>.idx.gz`` (a ``.missing`` marker for a day with no index, two days
past, and only when EDGAR's closure explains it: ``base.MissingStreak``), and ``raw/sec/cover_shares/cik=<CIK>/<accession>.json.gz``, the cover facts only (an instance runs to
megabytes); ``<accession>.none.json.gz`` for a filing with no instance to read, ``_asked.json.gz`` for a CIK whose
submissions file has no ``FORMS`` filing. A filing that has a raw file is never asked again.

**Parquet**: ``parquet/sec/cover_shares/year=<year filed>/part-0.parquet`` keyed ``(accession, class_member)``
(``class_member`` empty for a single class). ``as_of`` is the cover's date (the context's instant), ``filed`` the
filing date, ``period_end`` the period the filing reports.

**The claim of an unlisted class** (#3321). A cover counts every class, also one that does not trade: Meta's Class B,
or the voting Class C an Up-C pairs with the units its holders exchange for Class A. Such a class is part of the
company's market cap only when it has a claim on the company, and a class that only votes (DraftKings' Class B) has
none. So for a filing with two or more counts the raw also keeps what the same instance says about it: the 12(b)
titles, the per-share facts and weighted counts of the newest period, and the ownership percentages of a parent and its
noncontrolling owners. ``class_claims`` reads from them which class is listed (``listed``) and, for one that is not,
how many listed shares one of its shares stands for (``per_share``, NULL when no number of the filing shows a claim)
and which number showed it (``proof``): the class has earnings per share of its own (``eps``), the company's weighted
count, basic or diluted, holds the class beside the listed ones (``total``), its ownership percentage is the listed part
of all classes (``owned``), or the filing says in words that the class turns into the listed one and was read by hand (``read``,
:data:`READ`). ``partner`` says the claim is on the partnership below the company (an Up-C's units), so the company's
own net income and equity leave its part out: the basic count does not hold it. :data:`VOTES_ONLY` names the classes a
number seems to prove and the text denies. :data:`UNITS` counts the partnership units that stand on no cover (#3338). ``rule`` is the version of this file that read the row: a row of another one
is typed again from its raw. Filings read before this are asked again, ``REREAD_PER_RUN`` a run, the newest first, and a company
whose covers hold no annual report gets its newest one, because many state the ownership percentage only there.

**The cover count history** (13F plan decision L, 16 Nov 2026): the covers above start in 2024 and hold about one
filing per company, so a past quarter has no count. ``sec/companyfacts`` (fundamentals) already stores each company's
whole facts answer, and its ``dei:EntityCommonStockSharesOutstanding`` is every past cover's count, undimensioned (the
issuer's whole count: right for a single class, a sum or one class's for several). A run of this dataset types the
newest company facts raw of each company whose file is missing or older than that raw (no request) into
``parquet/sec/cover_shares_dei/cik=<CIK>/part-0.parquet``; ``prices/serving`` serves it for single-class issuers only.
"""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from itertools import combinations
from pathlib import Path

import duckdb

from ....core import calendar, sec_throttle
from .. import base, company_index
from . import KIND, Spacer, spine_rows, stage

NAME = "sec/cover_shares"
PROVIDER = "sec"
FORMS = ("10-K", "10-Q", "20-F", "40-F", "10-KT", "10-QT")
LOOKBACK = timedelta(days=7)
ANNUAL = ("10-K", "10-KT", "20-F", "40-F")
FILL_PER_RUN = 500
REREAD_PER_RUN = 1500
SEC_INTERVAL_S = 1 / sec_throttle.FALLBACK_RATE   # this process's share of the SEC's 10/s when the bucket falls back
# A day's index that is still missing this many days later is a day with no index (a holiday): it is not asked again.
MISSING_AFTER = timedelta(days=2)
CLASS_AXIS = "StatementClassOfStockAxis"
EXCHANGE_AXIS = "EntityListingsExchangeAxis"     # on the title and symbol of a class listed on two exchanges
SCHEMA = [("cik", "TEXT"), ("accession", "TEXT"), ("form", "TEXT"), ("filed", "DATE"), ("period_end", "DATE"),
          ("class_member", "TEXT"), ("symbol", "TEXT"), ("shares", "DOUBLE"), ("as_of", "DATE"),
          ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT"),
          ("listed", "BOOLEAN"), ("per_share", "DOUBLE"), ("proof", "TEXT"), ("partner", "BOOLEAN"),
          ("rule", "TEXT")]
#: The rule a row's claim was read with, so that a change of ``READ`` or ``class_claims`` reaches the stored filings.
RULE = hashlib.sha1(Path(__file__).read_bytes()).hexdigest()[:12]
KEY = ["accession", "class_member"]
#: The facts ``class_claims`` reads: earnings per share, the weighted counts behind them, and the ownership percentages.
EPS = ("EarningsPerShareBasic", "EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted")
WEIGHTED = ("WeightedAverageNumberOfSharesOutstandingBasic", "WeightedAverageNumberOfDilutedSharesOutstanding",
            "WeightedAverageNumberOfShareOutstandingBasicAndDiluted")
DILUTED = WEIGHTED[1]
OWNED = ("MinorityInterestOwnershipPercentageByParent", "MinorityInterestOwnershipPercentageByNoncontrollingOwners")
#: A cover member that is no share of the company: a preferred, a warrant, a note, a fully diluted total.
NOT_SHARES = re.compile(r"(?i)preferred|warrant|note|debt|bond|dilut|depositary|right|purchase|unitseach")
#: A member name that says "common" and is still not the class that trades.
UNLISTED = re.compile(r"(?i)non-?voting|limited")
#: Unlisted classes smaller than this part of the listed ones cannot be told from noise in a count or a percentage.
CLAIM_MIN = 0.05
#: Options and stock awards alone make a diluted count larger than the listed classes, so it proves only a larger class.
DILUTED_MIN = 0.25
TOTAL_WITHIN = 0.08         # a weighted average count against the cover's count of a later day
OWNED_WITHIN = 0.015        # an ownership percentage against the cover's, in parts of one
#: An earnings per share this near the listed class's is one for one: Hershey's Class B earns 0.93 of the common stock
#: because its dividend is lower (Village's 0.72), and converts share for share. Visa's Class C (4.0) and B-1 (1.56) do not.
ONE_FOR_ONE = (0.6, 1.34)

#: Classes whose claim stands in the text of a filing and in no number of it, read by hand (#3321, 29 and 30 Dec 2026):
#: ``{(CIK, member letter or name): the (annual report that says one share, with its unit where it has one, turns into one
#: listed share, whether it is such a unit (``partner``), the listed shares of one share when not one)}``. Never for a class that only votes: DraftKings' Class B, Rumble's Class D, Accenture's Class X.
READ = {
    ("1321655", "B"): ("0001321655-26-000011", False),  # Palantir
    ("1321655", "F"): ("0001321655-26-000011", False),  # Palantir
    ("1717115", "B"): ("0001193125-26-066961", False),  # Tempus AI
    ("1823945", "C"): ("0001823945-26-000009", True),  # Blue Owl
    ("1823945", "D"): ("0001823945-26-000009", True),  # Blue Owl
    ("1692787", "C"): ("0001692787-26-000048", True),  # Kinetik
    ("1592386", "C"): ("0001592386-26-000009", True),  # Virtu
    ("1592386", "D"): ("0001592386-26-000009", True),  # Virtu
    ("2064947", "B"): ("0001193125-26-106541", True),  # WaterBridge
    ("2065636", "B"): ("0001193125-26-124117", True),  # SOLV Energy
    ("1796022", "B"): ("0001628280-26-038446", True),  # StepStone
    ("1781755", "B"): ("0001781755-26-000018", True),  # Baldwin
    ("2052568", "B"): ("0002052568-26-000008", True),  # Legence
    ("1866581", "B"): ("0001866581-26-000006", True),  # Dutch Bros
    ("1866581", "C"): ("0001866581-26-000006", True),  # Dutch Bros
    ("1795586", "B"): ("0001795586-26-000013", False),  # Chime
    ("1876042", "B"): ("0001876042-26-000062", False),  # Circle
    ("37996", "B"): ("0000037996-26-000015", False),  # Ford
    ("1697500", "B"): ("0001628280-26-012501", True),  # Solaris
    ("1699136", "B"): ("0001628280-26-012377", True),  # Cactus
    ("1844452", "C"): ("0001628280-26-019865", True),  # Intuitive Machines
    ("1639723", "B"): ("0001628280-26-023250", False),  # Navan
    ("1031308", "A"): ("0001031308-26-000007", False),  # Bentley Systems
    ("2012383", "blk:ExchangeableUnitsMember"): ("0001193125-26-071966", True),  # BlackRock
    ("1324424", "B"): ("0001324424-26-000008", False),  # Expedia
    ("1830081", "C"): ("0001213900-26-024099", False),  # Rumble
    ("1141391", "B"): ("0001141391-26-000013", False),  # Mastercard
    ("872589", "A"): ("0000872589-26-000008", False),  # Regeneron
    ("1693736", "B"): ("0001628280-26-019656", False),  # EquipmentShare
    ("1840856", "B"): ("0001840856-26-000006", False),  # SoundHound
    ("18255", "B"): ("0001562762-26-000041", False),  # Cato
    ("1835856", "C"): ("0001628280-26-017747", False),  # Better Home & Finance
    ("1830214", "B"): ("0001628280-26-012346", False),  # Ginkgo
    ("1880661", "us-gaap:NonvotingCommonStockMember"): ("0001880661-26-000011", False),  # TPG: the dividend of Class A
    ("2046386", "B"): ("0002046386-26-000009", True),  # Medline
    ("1618756", "qsr:PartnershipsExchangeableUnitsMember"): ("0001618756-26-000017", True),  # Restaurant Brands
    ("1769628", "B"): ("0001769628-26-000104", False),  # CoreWeave
    ("1690820", "B"): ("0001690820-26-000009", True),  # Carvana
    ("2063196", "B"): ("0001193125-26-135011", False),  # Netskope
    ("1673743", "B"): ("0001628280-26-013808", False),  # Hinge Health
    ("1568651", "B"): ("0001568651-26-000011", False),  # Oscar Health
    ("1579878", "B"): ("0001628280-26-009228", False),  # Figma
    ("2064124", "B"): ("0002064124-26-000009", False),  # Figure Technology
    ("1811935", "B"): ("0001811935-26-000013", False),  # Pattern
    ("1920406", "B"): ("0001628280-26-019879", False),  # Strive
    ("1997350", "B"): ("0001997350-26-000003", False),  # Accelerant
    ("1693256", "B"): ("0001104659-26-017085", True),  # Select Water
    ("1866364", "B"): ("0001213900-26-041653", False),  # Webull
    ("1514416", "B"): ("0001514416-26-000017", False),  # Bandwidth
    ("1538379", "B"): ("0001628280-26-011838", False),  # Ibotta
    ("1237831", "B"): ("0001628280-26-011209", False),  # Globus Medical
    ("1703056", "B"): ("0001703056-26-000022", False),  # ADT
    ("103730", "B"): ("0000103730-26-000019", False),  # Vishay
    ("876523", "B"): ("0000876523-25-000094", False),  # EZCORP
    ("2070849", "B"): ("0002070849-26-000017", False),  # BillionToOne
    ("1567683", "B"): ("0001628280-26-010952", True),  # Clearway
    ("1567683", "D"): ("0001628280-26-010952", True),  # Clearway
    ("96223", "us-gaap:NonvotingCommonStockMember"): ("0000096223-26-000009", False),  # Jefferies: the dividend of the listed stock
    ("1788451", "B"): ("0001193125-26-108887", False),  # Ethos
    ("1730430", "B"): ("0001104659-26-019168", False),  # Kiniksa
    ("1176948", "us-gaap:NonvotingCommonStockMember"): ("0001628280-26-011413", False),  # Ares: Class A's economic rights
    ("1644378", "B2"): ("0001644378-25-000043", True),  # RMR
    ("1665988", "B"): ("0001665988-26-000011", True),  # Bioventus
    ("2024218", "B"): ("0002024218-26-000017", True),  # Summit Midstream
    ("2079999", "B"): ("0001193125-26-120014", True),  # Cardinal Infrastructure
    ("1856725", "B"): ("0001193125-26-126417", True),  # Rani
    ("1838615", "B"): ("0001628280-26-022450", True),  # AlTi
    ("1819404", "B"): ("0001819404-26-000015", True),  # Nerdy
    ("1802156", "B"): ("0001802156-26-000016", True),  # Xponential
    ("922621", "B"): ("0001628280-26-010666", False, 2400.0),  # Erie: one share converts into 2,400 of Class A
    ("1518715", "B"): ("0001518715-26-000026", False, 10.0),  # Mechanics: one share counts as ten of Class A
    ("1653653", "B"): ("0001653653-26-000004", True, 0.908),  # Red Rock: the exchange ratio at 31 Dec 2025
    ("1816815", "B"): ("0001493152-26-003270", False, 0.04),  # Bon Natural Life: 25 shares convert into one of Class A
}
#: Partnership units on no cover (#3338, 30 Dec 2026), read by hand like :data:`READ` when others than the company hold at
#: least ``CLAIM_MIN`` of its listed shares: ``{CIK: (annual report, day of the count, units others hold, the company's
#: listed shares then, the listed shares of one unit when not one)}``. A unit exchanged since is a listed share now, so
#: ``serving`` takes what the listed count grew by off the units. An LTIP unit counts when the filing says it is vested or
#: does not tell it apart; one the filing tells apart without saying what is vested does not. ``partner_units_old`` asks for
#: a new reading after a newer annual report, when the count is older than the last day a next one is due (a foreign
#: issuer may have no typed cover), or when the newest cap leaves more than ``UNITS_EATEN`` of the units out.
UNITS_EATEN = 0.3
UNITS_MAX_AGE_DAYS = 600
UNITS = {
    "1381197": ("0001381197-26-000062", "2025-12-31", 1_250_737_416, 445_612_825),  # Interactive Brokers
    "1393818": ("0001193125-26-082531", "2025-12-31", 445_586_312, 748_688_068),  # Blackstone
    "1063761": ("0001104659-26-019419", "2025-12-31", 55_689_714, 325_223_870),  # Simon Property
    "1533232": ("0001533232-26-000011", "2025-12-31", 194_487_939, 305_987_962),  # Brookfield Renewable: the redeemable/exchangeable units
    "1562401": ("0001562401-26-000010", "2025-12-31", 50_476_980, 366_021_665),  # American Homes 4 Rent
    "74208": ("0000074208-26-000013", "2025-12-31", 22_600_000, 328_273_044),  # UDR, with its DownREIT units
    "1360901": ("0001628280-26-010273", "2025-12-31", 2_600_000, 38_522_790),  # Evercore: the vested units
    "1037540": ("0001037540-26-000006", "2026-02-20", 18_829_527, 158_629_124),  # BXP
    "1868159": ("0001868159-26-000012", "2025-12-31", 22_134_752, 226_967_652),  # Lineage, with its 406,238 vested LTIP units
    "899689": ("0000899689-26-000009", "2025-12-31", 16_650_713, 190_666_367),  # Vornado
    "1581990": ("0001581990-26-000012", "2025-12-31", 35_096_306, 197_904_124),  # Plains GP
    "1476204": ("0001476204-26-000005", "2025-12-31", 12_700_000, 125_788_000),  # Phillips Edison
    "1626115": ("0001193125-26-076969", "2025-12-31", 14_973_506, 24_313_885),  # PJT
    "1040971": ("0001628280-26-008669", "2025-12-31", 4_877_891, 71_158_530),  # SL Green
    "1596967": ("0001193125-26-076747", "2025-12-31", 6_396_846, 73_420_907),  # Moelis
    "1845840": ("0001213900-26-028638", "2025-12-31", 36_159_646, 14_730_782),  # Telesat
    "1611547": ("0001611547-26-000022", "2026-02-06", 7_257_997, 125_956_087),  # Urban Edge
    "1690680": ("0001628280-26-013160", "2025-12-31", 66_578_662, 160_656_704, 0.9264),  # Newmark: the exchange ratio at 31 Dec 2025
    "1585389": ("0001193125-26-082573", "2025-12-31", 3_478_757, 55_359_250),  # SmartStop: the mean of the year
    "1603145": ("0001603145-26-000007", "2025-12-31", 98_600_000, 93_966_346),  # XPLR: from its 48.8 %
    "1364250": ("0001364250-26-000011", "2025-12-31", 38_200_000, 167_500_000),  # Douglas Emmett
    "1500217": ("0001500217-26-000008", "2025-12-31", 16_181_537, 61_390_936),  # American Assets
    "1541401": ("0001541401-26-000008", "2025-12-31", 107_225_000, 169_523_000),  # Empire State Realty
    "798359": ("0000798359-26-000014", "2025-12-31", 920_000, 16_761_000),  # Centerspace
    "907254": ("0000907254-26-000006", "2025-12-31", 11_085_511, 24_551_168),  # Saul Centers
    "1689796": ("0001104659-26-016450", "2025-12-31", 13_100_000, 59_527_000),  # JBG Smith
    "1497645": ("0001497645-26-000015", "2025-12-31", 13_009_276, 108_798_686),  # Summit Hotel
    "1759774": ("0001628280-26-011212", "2025-12-31", 5_384_016, 26_849_381),  # Postal Realty, without its LTIP units
    "1782430": ("0001493152-26-011682", "2025-12-31", 42_347_555, 13_257_425),  # Strawberry Fields
    "1569187": ("0001569187-26-000019", "2026-02-20", 21_209_375, 80_176_689),  # Armada Hoffler, without its LTIP units
    "1562528": ("0001562528-26-000008", "2025-12-31", 8_385_951, 80_843_557),  # Franklin BSP
    "1533615": ("0001104659-26-021956", "2025-12-31", 1_152_000, 13_234_830),  # Chiron Real Estate: from its 92.0 %
    "1988494": ("0001193125-26-072181", "2025-12-31", 5_766_866, 22_111_165),  # FrontView
    "1786248": ("0001193125-26-134672", "2025-12-31", 4_186_109, 18_574_000),  # NexPoint Real Estate Finance
    "922864": ("0001193125-26-085547", "2026-02-27", 9_055_834, 143_870_326),  # Aimco
    "1861795": ("0001193125-26-076782", "2025-12-31", 38_339_076, 104_020_957),  # Definitive Healthcare
    "1253986": ("0001253986-26-000019", "2025-12-31", 16_169_858, 195_491_855),  # Arbor
    "1828937": ("0001628280-26-017692", "2025-12-31", 8_381_821, 7_899_344),  # Finance of America
    "1649096": ("0001437749-26-005856", "2025-12-31", 26_317_396, 16_146_546),  # Clipper
    "1847874": ("0001437749-26-007063", "2026-02-27", 4_289_227, 41_200_000),  # Mobile Infrastructure
    "1903382": ("0001104659-26-021568", "2025-12-31", 8_866_000, 4_047_114),  # Bluerock Homes: 7,365,404 and its vested LTIP units, from their 11.34 %
    "1654595": ("0001104659-26-022253", "2025-12-31", 1_111_021, 1_110_000),  # Medalist
    "82473": ("0001493152-26-024361", "2026-01-31", 2_823_355, 9_331_544),  # InnSuites
}
#: Classes with no claim although a number of the filing looks like one: ``{(CIK, member letter): the filing that says so}``.
VOTES_ONLY = {
    ("2070457", "B"): "0001213900-26-037460",  # Twenty One: "no economic rights", yet tagged with Class A's loss a share
    ("1559720", "H"): "0001559720-26-000004",  # Airbnb: all held by its own subsidiary
    ("2002236", "B"): "0001213900-26-048587",  # Springview: "no right to any share of the dividends"
}


def _www() -> str:
    from ....core.providers import sec_edgar
    return sec_edgar.SEC_WWW_BASE.rstrip("/")


def _data() -> str:
    from ....core.providers import sec_edgar
    return sec_edgar.SEC_DATA_BASE.rstrip("/")


def index_url(day: date) -> str:
    return f"{_www()}/Archives/edgar/daily-index/{day.year}/QTR{(day.month - 1) // 3 + 1}/master.{day:%Y%m%d}.idx"


def submissions_url(cik: str) -> str:
    return f"{_data()}/submissions/CIK{int(cik):010d}.json"


def instance_url(cik: str, accession: str, primary_document: str) -> str:
    stem = primary_document.rsplit(".", 1)[0]
    return f"{_www()}/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{stem}_htm.xml"


def index_path(day: date) -> Path:
    return base.raw_root() / "sec" / "daily_index" / f"master.{day:%Y%m%d}.idx.gz"


def cik_dir(cik: str) -> Path:
    return base.raw_root() / "sec" / "cover_shares" / f"cik={cik}"


def filing_path(cik: str, accession: str) -> Path:
    return cik_dir(cik) / f"{accession}.json.gz"


def none_path(cik: str, accession: str) -> Path:
    return cik_dir(cik) / f"{accession}.none.json.gz"


def partition_path(year: int) -> Path:
    return base.parquet_root() / "sec" / "cover_shares" / f"year={year}" / "part-0.parquet"


#: The ``source`` of the ``shares_class`` rows the company facts history gives.
DEI_SOURCE = "sec/companyfacts"
DEI_SCHEMA = [("cik", "TEXT"), ("accession", "TEXT"), ("form", "TEXT"), ("filed", "DATE"), ("as_of", "DATE"),
              ("shares", "DOUBLE"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]


def dei_dir() -> Path:
    return base.parquet_root() / "sec" / "cover_shares_dei"


def dei_path(cik: str) -> Path:
    return dei_dir() / f"cik={cik}" / "part-0.parquet"


def dei_rows(body: dict, cik: str) -> list[dict]:
    """Every cover count of a company facts answer: its ``dei:EntityCommonStockSharesOutstanding`` values, ``{cik,
    accession, form, filed, as_of, shares}``; a value with no date or no number is left out."""
    fact = (((body or {}).get("facts") or {}).get("dei") or {}).get("EntityCommonStockSharesOutstanding") or {}
    out = []
    for v in (fact.get("units") or {}).get("shares") or []:
        try:
            as_of, shares = date.fromisoformat(v["end"]), float(v["val"])
            filed = date.fromisoformat(v["filed"]) if v.get("filed") else None
        except (KeyError, TypeError, ValueError):
            continue
        out.append({"cik": cik, "accession": v.get("accn"), "form": v.get("form"), "filed": filed, "as_of": as_of,
                    "shares": shares})
    return out


def parse_index(text: str) -> list[dict]:
    """The rows of a daily ``master`` index: ``{cik, company, form, filed, accession}``."""
    out, body = [], False
    for line in text.splitlines():
        if line.startswith("---"):
            body = True
            continue
        parts = line.split("|")
        if not body or len(parts) != 5 or not parts[0].strip().isdigit():
            continue
        cik, company, form, filed, filename = (p.strip() for p in parts)
        acc = filename.rsplit("/", 1)[-1].removesuffix(".txt")
        out.append({"cik": str(int(cik)), "company": company, "form": form, "filed": filed, "accession": acc})
    return out


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _dei(tag: str) -> bool:
    return tag.startswith("{") and "xbrl.sec.gov/dei" in tag.split("}", 1)[0]


def _us_gaap(tag: str) -> bool:
    return tag.startswith("{") and "/us-gaap/" in tag.split("}", 1)[0]


def cover_facts(xml: bytes) -> dict:
    """The cover facts of an XBRL instance: ``{document_type, period_end, symbols: {member: symbol}, shares: [{
    class_member, symbol, shares, as_of}]}``, the shares in document order. A fact with a dimension other than the
    class axis is left out (a title or symbol may name its exchange too). With two or more counts also ``titles: {member: 12(b) title}``, ``per_share: [[fact,
    member, start, end, value]]`` of the newest period and ``owned``, the newest ownership percentages (of any
    dimension: they are tagged on the subsidiary), for ``class_claims``."""
    root = ET.fromstring(xml)
    contexts: dict[str, tuple[dict, str | None, str | None]] = {}
    for c in root:
        if _local(c.tag) != "context":
            continue
        members, day, start = {}, None, None
        for el in c.iter():
            name = _local(el.tag)
            if name == "explicitMember":
                members[str(el.get("dimension") or "")] = (el.text or "").strip()
            elif name in ("instant", "endDate"):
                day = (el.text or "").strip()
            elif name == "startDate":
                start = (el.text or "").strip()
        contexts[c.get("id")] = (members, day, start)

    def member_of(ref: str, beside: tuple[str, ...] = ()) -> tuple[bool, str | None]:
        members = contexts.get(ref, ({}, None))[0]
        other = [d for d in members if not d.endswith((CLASS_AXIS, *beside))]
        cls = [m for d, m in members.items() if d.endswith(CLASS_AXIS)]
        return not other, (cls[0] if cls else None)

    out = {"document_type": None, "period_end": None, "symbols": {}, "shares": []}
    raw_shares, titles, per_share, owned = [], {}, [], []
    for el in root:
        if _us_gaap(el.tag) and _local(el.tag) in EPS + WEIGHTED + OWNED:
            name, (_, day, start) = _local(el.tag), contexts.get(el.get("contextRef"), ({}, None, None))
            own, member = member_of(el.get("contextRef"))
            try:
                value = float((el.text or "").strip())
            except ValueError:                                       # nil
                continue
            if name in OWNED:
                owned.append((day or "", value))
            elif own:
                per_share.append([name, member or "", start, day or "", value])
            continue
        if not _dei(el.tag) or (el.get("{http://www.w3.org/2001/XMLSchema-instance}nil") == "true"):
            continue
        name, text, ref = _local(el.tag), (el.text or "").strip(), el.get("contextRef")
        own, member = member_of(ref, (EXCHANGE_AXIS,) if name in ("TradingSymbol", "Security12bTitle") else ())
        if not own:
            continue
        if name == "DocumentType":
            out["document_type"] = text
        elif name == "DocumentPeriodEndDate":
            out["period_end"] = text
        elif name == "TradingSymbol" and text:
            out["symbols"].setdefault(member or "", text.upper())
        elif name == "Security12bTitle" and text:
            titles.setdefault(member or "", text)
        elif name == "EntityCommonStockSharesOutstanding" and text:
            try:
                raw_shares.append((member, float(text), contexts.get(ref, ({}, None))[1]))
            except ValueError:
                continue
    single = next(iter(out["symbols"].values())) if len(set(out["symbols"].values())) == 1 else None
    for member, shares, day in raw_shares:
        symbol = out["symbols"].get(member or "") or (single if member is None else None)
        out["shares"].append({"class_member": member, "symbol": symbol, "shares": shares, "as_of": day})
    if len(out["shares"]) > 1:
        newest = max((f[3] for f in per_share), default="")
        day = max((d for d, _ in owned), default="")
        out.update(titles=titles, per_share=[f for f in per_share if f[3] == newest],
                   owned=sorted({v for d, v in owned if d == day}))
    return out


def _letter(text: str) -> str | None:
    """The class a member or a 12(b) title names: ``A`` of ``us-gaap:CommonClassAMember`` and of "Class A Common Stock",
    ``B1`` of ``CommonClassB1Member``; None when it names none."""
    m = re.search(r"(?:[Cc]lass|CLASS|[Ss]eries|SERIES)[\s-]*([A-Z]\d?)(?![a-z0-9])", text)
    return m.group(1) if m else None


def class_claims(facts: dict, cik: str = "") -> dict[str, dict]:
    """``{class member: {listed, per_share, proof, partner}}`` of a filing's facts (``cover_facts``), for a filing with two or more
    counts that was read with its titles; ``{}`` for any other. See the module's text for what each proof is."""
    counts = {f.get("class_member") or "": float(f["shares"]) for f in facts.get("shares") or [] if f["shares"] > 0}
    if len(facts.get("shares") or []) < 2 or "titles" not in facts:
        return {}
    whole = sum(counts.values())
    # A member that counts the others together (Zeta's "Class A and Class B") is no class.
    shares = {m: n for m, n in counts.items() if not NOT_SHARES.search(m) and abs(whole - 2 * n) > 0.001 * n}
    if len(counts) == 2 and not any(NOT_SHARES.search(m) for m in counts):
        shares = counts                                # two equal classes, not a class and its total
    out = {m: {"listed": False, "per_share": None, "proof": None if m in shares else "no share class", "partner": None}
           for m in counts}
    titles, symbols = facts["titles"], facts.get("symbols") or {}
    if not titles and not symbols:
        return out                                     # nothing says which class trades
    listed = {m for m in shares if m and (m in titles or m in symbols)}
    if not listed:
        # One registered class: its title and symbol have no member. A title that names no class ("Common Stock") is
        # the member that names none either, else Class A.
        named = _letter(titles.get("", ""))
        plain = {m for m in shares if _letter(m) is None and "common" in m.lower() and not UNLISTED.search(m)}
        listed = ({m for m in shares if _letter(m) == named} or {m for m in shares if _letter(m) is None} if named
                  else plain or {m for m in shares if _letter(m) == "A"})
        if len(listed) != 1:
            return out                                 # it is not known which class trades
    for m in listed:
        out[m]["listed"] = True
    # A count with no member beside counts with one is a total or a repeat, never a class of its own.
    rest = sorted(m for m in shares if m and m not in listed)
    traded = sum(shares[m] for m in listed)
    facts_of = facts.get("per_share") or []
    lead = max(listed, key=shares.get)
    for m in rest:
        key = (cik, _letter(m) or m)
        if key in VOTES_ONLY:
            continue
        if key in READ:
            out[m].update(per_share=READ[key][2] if len(READ[key]) > 2 else 1.0, proof="read", partner=READ[key][1])
            continue
        pairs = [(f[4], g[4]) for f in facts_of for g in facts_of if f[0] in EPS and f[1] == m and g[1] == lead
                 and f[0] == g[0] and f[2] == g[2] and f[4] * g[4] > 0]
        # Under ten cents the rounding makes the ratio: there only an equal amount says something.
        ratios = sorted(a / b for a, b in pairs if abs(b) >= 0.1) or [1.0 for a, b in pairs if abs(a - b) <= 0.01]
        if ratios:
            ratio = ratios[len(ratios) // 2]
            out[m].update(per_share=1.0 if ONE_FOR_ONE[0] <= ratio <= ONE_FOR_ONE[1] else ratio, proof="eps",
                          partner=False)
    rest = [m for m in rest if (cik, _letter(m) or m) not in VOTES_ONLY]

    def counted(diluted: bool, held: frozenset = frozenset()) -> tuple[set[str], bool]:
        """The classes of ``rest`` that bring the listed ones and ``held`` nearest to the filing's own weighted count (basic or
        diluted), and whether that count shows them."""
        facts_w = [f for f in facts_of if f[0] in WEIGHTED and f[4] > 0]
        said = [f for f in facts_w if (f[0] == DILUTED) == diluted and f[1] not in rest]
        if not said and not diluted:                   # a company with a loss may give one count, under the diluted name
            said = [f for f in facts_w if f[1] == ""]
        if not said:
            return set(), False
        name, member, start, _, n = max(said, key=lambda f: (f[2] or "", f[1] == ""))   # the shortest period
        parts = {f[1]: f[4] for f in facts_w if f[0] == name and f[2] == start and f[1] in shares}
        if member == "" and lead in parts and abs(sum(parts.values()) / n - 1) <= 0.01:
            return {m for m in parts if m in rest}, True                # the company's count, given class by class
        base_, free = traded + sum(shares[m] for m in held), [m for m in rest if m not in held]
        some = min((c for k in range(len(free) + 1) for c in combinations(free, k)),
                   key=lambda c: abs(base_ + sum(shares[m] for m in c) - n))
        whole = base_ + sum(shares[m] for m in some)
        least = DILUTED_MIN if diluted else CLAIM_MIN
        return set(some), whole > base_ * (1 + least) and abs(n / whole - 1) <= TOTAL_WITHIN

    basic, shown = counted(diluted=False)
    company = basic if shown else set()
    units, shown = counted(True, frozenset(company))
    proof = {m: "total" for m in company | (units if shown else set())}
    others = set(rest) - set(proof)
    # A foreign issuer's percentages are of its subsidiaries: an Up-C's units sit below a company that files a 10-K.
    foreign = (facts.get("document_type") or "").startswith(("20-F", "40-F"))
    if others and not foreign and not (shown and units):
        # The parent's part of a partnership is its own shares over them and the units together.
        own = traded + sum(shares[m] for m in company)
        whole = own + sum(shares[m] for m in others)
        if whole > own * (1 + CLAIM_MIN) and any(0 < v < 1 and min(abs(v - own / whole), abs(1 - v - own / whole))
                                                 <= OWNED_WITHIN for v in facts.get("owned") or []):
            proof.update(dict.fromkeys(others, "owned"))
    for m, why in proof.items():
        if out[m]["per_share"] is None:
            out[m].update(per_share=1.0, proof=why, partner=m not in basic and not foreign)
    return out


def _recent(body: dict) -> dict[str, dict]:
    """``{accession: {form, filed, report_date, primary_document, inline}}`` of a submissions file's recent filings."""
    r = ((body or {}).get("filings") or {}).get("recent") or {}
    accs = r.get("accessionNumber") or []

    def col(name, i):
        values = r.get(name) or []
        return values[i] if i < len(values) else None
    return {a: {"accession": a, "form": col("form", i), "filed": col("filingDate", i),
                "report_date": col("reportDate", i), "primary_document": col("primaryDocument", i),
                "inline": bool(col("isInlineXBRL", i))} for i, a in enumerate(accs)}


class MissingObject(base.SourceError):
    """The host answered that it holds no object for the URL: a 404, or the ``/Archives/`` bucket's 403
    ``AccessDenied`` (``base.is_missing``). A plain 403 is the SEC refusing and stays a ``SourceError``, because
    writing a day or a filing off under a refusal would never ask for it again.

    ``status`` is that answer's own: a 404 (``data.sec.gov``, ``/files/``) says the key is not there and nothing
    else, while the bucket's 403 is also what a path refusing everything answers, so only the 403 is counted
    against ``base.MissingObjects``."""

    def __init__(self, message: str, status: int = 403) -> None:
        super().__init__(message)
        self.status = status


class SecCoverShares:
    name = NAME
    parquet_reads = ("sec/cover_shares_dei",)          # stg_sec_dei (dirty.read_dirs)
    kind = KIND
    providers = (PROVIDER,)
    tables = ("shares_class",)
    feeds = ("market_cap_daily",)                      # a class count times the close is the cap
    cadence = "daily"
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def _getter(self, ctx: base.RunContext):
        from ....core import sec_throttle
        spacer = Spacer(SEC_INTERVAL_S, ctx.clock, ctx.sleep)

        def get(url: str):
            if not sec_throttle.pace():          # the bucket paced it; else this run's fallback share
                spacer.wait()
            r = base.http_get(ctx, PROVIDER, url, accept=(403, 404))
            if base.is_missing(r):
                raise MissingObject(f"{PROVIDER} {url}: HTTP {r.status_code} (the host holds no such object)",
                                    r.status_code)
            if r.status_code >= 400:
                # ``accept`` means ``http_get`` returned instead of raising, so it counted no failure for this one.
                ctx.count(PROVIDER, failures=1)
                raise base.SourceError(f"{PROVIDER} {url}: HTTP {r.status_code}{base.refusal_note()}")
            return r
        return get

    def _index(self, ctx: base.RunContext, day: date, as_of: date, get,
               streak: base.MissingStreak | None = None) -> str | None:
        path = index_path(day)
        missing = path.with_name(path.name.removesuffix(".gz") + ".missing")
        if path.exists():
            return base.read_raw(path).decode("latin-1")
        if missing.exists():
            return None
        try:
            content = get(index_url(day)).content
        except base.CapReached:
            raise
        except MissingObject:
            try:
                # #2075: the day's company index lists the same filings when the master one is not there.
                content = company_index.company_as_master(get(company_index.company_index_url(index_url(day))).content)
                ctx.notes.append(f"{day}: no daily master index, read the company index instead")
            except base.CapReached:
                raise
            except MissingObject:
                # The archive answers the same for an index it does not hold and for a path that refuses
                # everything, so a day is written off only when EDGAR's closure explains it; a stretch of open
                # weekdays raises instead.
                if as_of - day >= MISSING_AFTER and (streak or base.MissingStreak("daily index")).missing(ctx, day):
                    base.write_raw(missing, b"")
                return None
        base.write_raw(path, content)
        return content.decode("latin-1")

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        tier_a = sorted({str(r["cik"]) for r in spine_rows() if r.get("tier") == "A" and r.get("cik")}, key=int)
        if not tier_a:
            raise base.SourceError("the spine holds no Tier A CIK (spine.duckdb not built?): nothing to read")
        get = self._getter(ctx)
        wanted: dict[str, set[str]] = {}
        known = set(tier_a)
        day = as_of - LOOKBACK
        # A path refusing everything answers each index and each filing with the same ``AccessDenied``, so both
        # walks hold their write-offs back: the days by the calendar (``base.MissingStreak``) and the filings by
        # how many came in a row (``base.MissingObjects``). The day walk alone is not enough, because in steady
        # state the days of the window are already stored and this run asks for none of them.
        streak = base.MissingStreak("daily index")
        gone = base.MissingObjects("filing instance")
        while day < as_of:
            if day.weekday() < 5:
                for row in parse_index(self._index(ctx, day, as_of, get, streak) or ""):
                    if row["cik"] in known and row["form"] in FORMS:
                        wanted.setdefault(row["cik"], set()).add(row["accession"])
            day += timedelta(days=1)
        fill = [c for c in tier_a if c not in wanted and not cik_dir(c).is_dir()][:FILL_PER_RUN]
        reread, annual, retype = self._unread(known)
        out: list[Path] = []
        for cik in sorted(set(wanted) | set(fill) | annual, key=int):
            todo = sorted(a for a in wanted.get(cik, ()) if not filing_path(cik, a).exists()
                          and not none_path(cik, a).exists())
            if cik in wanted and not todo and cik not in annual:
                continue
            try:
                filings = _recent(get(submissions_url(cik)).json())
            except base.CapReached:
                raise
            except (base.SourceError, ValueError) as e:
                if isinstance(e, base.SourceError) and not isinstance(e, MissingObject):
                    raise
                ctx.issue("submissions_missing", cik, str(e)[-160:])
                base.write_raw_json(cik_dir(cik) / "_asked.json.gz", {"as_of": as_of.isoformat(), "error": str(e)})
                continue
            if cik in annual:
                last = max((f for f in filings.values() if f["form"] in ANNUAL),
                           key=lambda f: (f["filed"] or "", f["accession"]), default=None)
                if last and last["accession"] not in todo and not none_path(cik, last["accession"]).exists():
                    todo.append(last["accession"])
            elif cik not in wanted:
                newest = [f for f in filings.values() if f["form"] in FORMS]
                if not newest:
                    base.write_raw_json(cik_dir(cik) / "_asked.json.gz", {"as_of": as_of.isoformat(), "forms": []})
                    continue
                todo = [max(newest, key=lambda f: (f["filed"] or "", f["accession"]))["accession"]]
            for acc in todo:
                f = filings.get(acc)
                if f is None:
                    ctx.issue("filing_not_in_submissions", f"{cik}:{acc}", "the daily index names it; the "
                              "submissions file's recent filings do not")
                    continue
                path = self._filing(ctx, cik, f, as_of, get, gone)
                if path is not None:
                    out.append(path)
            if cik in annual:                          # after the report itself: a run cut off before it asks again
                base.write_raw_json(cik_dir(cik) / "_annual.json.gz", {"as_of": as_of.isoformat()})
        for cik, acc in reread:
            path = self._filing(ctx, cik, base.read_raw_json(filing_path(cik, acc)), as_of, get, gone)
            if path is not None:
                out.append(path)
        gone.release(ctx)
        return out + [p for p in dict.fromkeys(self._untyped() + retype) if p not in out]

    @staticmethod
    def _unread(known: set[str]) -> tuple[list[tuple[str, str]], set[str], list[Path]]:
        """What ``class_claims`` still lacks of the companies ``known``: the ``(cik, accession)`` filings with two or
        more counts read before it (the ``REREAD_PER_RUN`` newest), and the companies with such a filing and no annual
        report, each asked for its newest one once. Last, the stored raws whose rows another ``RULE`` read: typed again,
        no request."""
        parts = [f for _, f in stage.partitions(base.parquet_root() / "sec" / "cover_shares", "year")]
        if not parts:
            return [], set(), []
        con = base.scratch_con()
        try:
            src = base.with_all(con, SCHEMA, f"read_parquet([{', '.join(base.sql_path(p) for p in parts)}], "
                                             "union_by_name = true)")
            rows = con.execute(f"""SELECT cik, accession, count(rule) = 0, count(*) > 1, any_value(form), max(rule)
                                   FROM {src} GROUP BY cik, accession ORDER BY max(filed) DESC, accession""").fetchall()
        finally:
            con.close()
        unread = [(cik, acc) for cik, acc, missing, multi, _, _ in rows
                  if missing and multi and cik in known and filing_path(cik, acc).exists()
                  and not none_path(cik, acc).exists()]
        several = {cik for cik, _, _, multi, _, _ in rows if multi and cik in known}
        have = {cik for cik, _, _, _, form, _ in rows if form in ANNUAL}
        return unread[:REREAD_PER_RUN], {c for c in several - have
                                              if not (cik_dir(c) / "_annual.json.gz").exists()}, [
            filing_path(cik, acc) for cik, acc, _, multi, _, rule in rows
            if multi and rule not in (None, RULE) and filing_path(cik, acc).exists()]

    def _filing(self, ctx: base.RunContext, cik: str, f: dict, as_of: date, get,
                gone: base.MissingObjects | None = None) -> Path | None:
        acc, doc = f["accession"], f.get("primary_document") or ""
        meta = {"cik": cik, **f, "as_of": as_of.isoformat(), "run_id": ctx.run_id}
        if not f.get("inline") or not doc.lower().endswith((".htm", ".html")):
            ctx.issue("no_inline_xbrl", f"{cik}:{acc}", f"{f.get('form')} {doc}: not inline XBRL, no instance")
            base.write_raw_json(none_path(cik, acc), {**meta, "why": "not inline XBRL"})
            return None
        url = instance_url(cik, acc, doc)
        try:
            facts = cover_facts(get(url).content)
        except base.CapReached:
            raise
        except (base.SourceError, ET.ParseError) as e:
            if isinstance(e, base.SourceError) and not isinstance(e, MissingObject):
                raise
            run = gone if gone is not None else base.MissingObjects("filing instance")
            ctx.issue("instance_unreadable", f"{cik}:{acc}", f"{type(e).__name__}: {str(e)[-160:]}")
            mark = {**meta, "why": f"{type(e).__name__}"}
            if isinstance(e, MissingObject) and e.status == 403:
                # Held, not written: a stretch of these raises, and then none of them has been written off.
                run.gone(f"{cik}:{acc}", lambda: base.write_raw_json(none_path(cik, acc), mark))
            else:
                run.answered()                  # the archive handed over a body, unreadable as it was
                base.write_raw_json(none_path(cik, acc), mark)
            return None
        if gone is not None:
            gone.answered()
        return base.write_raw_json(filing_path(cik, acc), {**meta, "url": url, "facts": facts,
                                                           "fetched_at": calendar._now().timestamp()})

    def _untyped(self) -> list[Path]:
        """Raw filings no Parquet row holds yet (a run cut off between its fetch and its typing)."""
        root = base.raw_root() / "sec" / "cover_shares"
        files = [p for p in root.glob("cik=*/*.json.gz") if not p.name.startswith("_")
                 and not p.name.endswith(".none.json.gz")] if root.is_dir() else []
        parts = sorted((base.parquet_root() / "sec" / "cover_shares").glob("year=*/part-0.parquet"))
        if not files or not parts:
            return sorted(files)
        con = base.scratch_con()
        try:
            have = {r[0] for r in con.execute("SELECT DISTINCT accession FROM read_parquet(["
                                              + ", ".join(base.sql_path(p) for p in parts) + "])").fetchall()}
        finally:
            con.close()
        return sorted(p for p in files if p.name.removesuffix(".json.gz") not in have)

    def backfill(self, ctx: base.RunContext, start, end: date) -> None:
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        years: dict[int, list[dict]] = {}
        for raw in raws:
            p = base.read_raw_json(raw)
            facts = p.get("facts") or {}
            filed = date.fromisoformat(p["filed"]) if p.get("filed") else None
            if filed is None:
                continue
            claims = class_claims(facts, str(p["cik"]))
            for f in facts.get("shares") or []:
                years.setdefault(filed.year, []).append({
                    "cik": p["cik"], "accession": p["accession"], "form": p.get("form"), "filed": filed,
                    "period_end": facts.get("period_end") or p.get("report_date") or None,
                    "class_member": f.get("class_member") or "", "symbol": f.get("symbol"), "shares": f["shares"],
                    "as_of": f.get("as_of"), "source_as_of": p["as_of"], "fetched_at": p["fetched_at"],
                    "run_id": p["run_id"], "rule": RULE if "titles" in facts else None, **claims.get(f.get("class_member") or "", {})})
        out = [base.upsert_partition(rows, SCHEMA, KEY, partition_path(y)) for y, rows in sorted(years.items())]
        return out + self.dei_to_parquet(ctx)

    @staticmethod
    def dei_to_parquet(ctx: base.RunContext) -> list[Path]:
        """The cover count history: type the newest company facts raw of every company whose ``dei_path`` is
        missing or older than it (mtime, as ``companyfacts._untyped``). The first run reads every company (about
        ten minutes, measured 16 Nov 2026: 5,312 raws), later ones only the companies re-read since."""
        if base.raw_only():
            return []
        from ..fundamentals import common as fcommon, companyfacts
        root = fcommon.raw_dir(companyfacts.NAME)
        written, failed = [], []
        for folder in sorted(root.iterdir()) if root.is_dir() else ():
            raws = sorted(folder.glob("*.json.gz"))
            out = dei_path(folder.name)
            if not raws or (out.exists() and out.stat().st_mtime >= raws[-1].stat().st_mtime):
                continue
            try:
                meta = base.read_raw_json(fcommon.meta_path(raws[-1]))
                stamps = {"source_as_of": date.fromisoformat(meta["as_of"]), "fetched_at": float(meta["fetched_at"]),
                          "run_id": meta["run_id"]}
                rows = dei_rows(base.read_raw_json(raws[-1]), folder.name)
            except Exception as e:  # noqa: BLE001 - one unreadable raw must not stop the other companies
                failed.append(folder.name)
                ctx.issue("dei_type_failed", folder.name, f"{raws[-1].name}: {type(e).__name__}: {e}"[:400])
                continue
            written.append(stage.write_rows([{**r, **stamps} for r in rows], DEI_SCHEMA, out, "as_of, accession"))
        if written:
            ctx.notes.append(f"cover count history: {len(written)} company facts file(s) typed")
        if failed:
            ctx.notes.append(f"cover count history: {len(failed)} company(ies) not typed: " + ", ".join(failed[:5]))
        return written

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        from ..fundamentals import common as fcommon
        stage.create(con, "stg_sec_cover", SCHEMA,
                     [f for _, f in stage.partitions(base.parquet_root() / "sec" / "cover_shares", "year")],
                     added_later=("listed", "per_share", "proof", "partner", "rule"))
        fcommon.stage_glob(con, "stg_sec_dei", DEI_SCHEMA, dei_dir(), "cik=*/part-0.parquet")
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        cols = ["security_id", "measure", "as_of", "value", "source"]
        added, removed = stage.compare_live(con, "shares_class", cols, f"source = '{NAME}'")
        tier_a = {str(r["cik"]) for r in spine_rows() if r.get("tier") == "A" and r.get("cik")}
        have = {r[0] for r in con.execute("SELECT DISTINCT cik FROM stg_sec_cover").fetchall()}
        as_of = ctx.as_of or self.default_as_of()
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": as_of.isoformat(), "rows": stage.count(con, "stg_sec_cover"), "added": added,
                "removed": removed, "coverage": round(len(tier_a & have) / len(tier_a), 4) if tier_a else None}


DATASET = SecCoverShares()
