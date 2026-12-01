"""The countries a filer's region member stands for, as ISO 3166-1 alpha-2 sets (#1351, avo's decision 3 of
26 Nov 2026: compare our region rows against Compustat's ``seg_geo`` country rows summed up into the same region).

Source: UN Statistics Division, *Standard country or area codes for statistical use (M49)*,
https://unstats.un.org/unsd/methodology/m49/overview/, read 1 Dec 2026: 248 areas (the English table, the one
whose global name is ``World``). Antarctica (``AQ``) has no M49 region and is in no set. The counts match the
read of 26 Nov 2026 on the #1351 thread (Europe 51, Asia 50, Africa 60, Americas 57, Oceania 29).

Six labels take an M49 region as it is; five are conventions, one defensible reading each, so a disagreement on
them is weaker evidence than one on a plain region (``CONVENTIONS``). ``us-gaap:NonUsMember`` is not a set but
"everything except the US" (``NON_US``), and ``us-gaap:EuropeanUnionMember`` depends on the period end
(the United Kingdom left on 31 Jan 2020).
"""
from __future__ import annotations

from datetime import date

EUROPE = frozenset((
    "AD AL AT AX BA BE BG BY CH CZ DE DK EE ES FI FO FR GB GG GI GR HR HU IE IM IS IT JE LI LT LU LV MC "
    "MD ME MK MT NL NO PL PT RO RS RU SE SI SJ SK SM UA VA "
).split())
ASIA = frozenset((
    "AE AF AM AZ BD BH BN BT CN CY GE HK ID IL IN IQ IR JO JP KG KH KP KR KW KZ LA LB LK MM MN MO MV MY "
    "NP OM PH PK PS QA SA SG SY TH TJ TL TM TR UZ VN YE "
).split())
AFRICA = frozenset((
    "AO BF BI BJ BW CD CF CG CI CM CV DJ DZ EG EH ER ET GA GH GM GN GQ GW IO KE KM LR LS LY MA MG ML MR "
    "MU MW MZ NA NE NG RE RW SC SD SH SL SN SO SS ST SZ TD TF TG TN TZ UG YT ZA ZM ZW "
).split())
AMERICAS = frozenset((
    "AG AI AR AW BB BL BM BO BQ BR BS BV BZ CA CL CO CR CU CW DM DO EC FK GD GF GL GP GS GT GY HN HT JM "
    "KN KY LC MF MQ MS MX NI PA PE PM PR PY SR SV SX TC TT US UY VC VE VG VI "
).split())
OCEANIA = frozenset((
    "AS AU CC CK CX FJ FM GU HM KI MH MP NC NF NR NU NZ PF PG PN PW SB TK TO TV UM VU WF WS "
).split())
WESTERN_ASIA = frozenset((
    "AE AM AZ BH CY GE IL IQ JO KW LB OM PS QA SA SY TR YE "
).split())
NORTHERN_AMERICA = frozenset((
    "BM CA GL PM US "
).split())
LATIN_AMERICA_CARIBBEAN = frozenset((
    "AG AI AR AW BB BL BO BQ BR BS BV BZ CL CO CR CU CW DM DO EC FK GD GF GP GS GT GY HN HT JM KN KY LC "
    "MF MQ MS MX NI PA PE PR PY SR SV SX TC TT UY VC VE VG VI "
).split())
SOUTH_AMERICA = frozenset((
    "AR BO BR BV CL CO EC FK GF GS GY PE PY SR UY VE "
).split())

PLAIN: dict[str, frozenset[str]] = {
    "srt:EuropeMember": EUROPE,
    "srt:AsiaMember": ASIA,
    "srt:AfricaMember": AFRICA,
    "srt:AmericasMember": AMERICAS,
    "srt:SouthAmericaMember": SOUTH_AMERICA,
    "srt:AsiaPacificMember": ASIA | OCEANIA,
}
#: Conventions: M49 has no region of the name, so one reading is written down to be argued with.
CONVENTIONS: dict[str, frozenset[str]] = {
    "us-gaap:MiddleEastMember": WESTERN_ASIA,                      # includes AM AZ GE CY; excludes EG and IR
    "srt:NorthAmericaMember": NORTHERN_AMERICA,                    # M49 leaves Mexico out (Central America)
    "us-gaap:EMEAMember": EUROPE | WESTERN_ASIA | AFRICA,
    "srt:LatinAmericaMember": LATIN_AMERICA_CARIBBEAN,
}
NON_US = "us-gaap:NonUsMember"
EUROPEAN_UNION = "us-gaap:EuropeanUnionMember"
EU27 = frozenset("AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK".split())
BREXIT = date(2020, 1, 31)        # the last day the United Kingdom was a member


def members(label: str, period_end: date, countries: frozenset[str] | set[str] = frozenset()) -> frozenset[str] | None:
    """The ISO countries ``label`` stands for at ``period_end``, or None for a label that is no region of this list
    (a country member, a filer's own member). ``countries`` is the company-period's own country set, read only by
    ``NON_US``, whose peer is every country of it but the United States."""
    if label in PLAIN:
        return PLAIN[label]
    if label in CONVENTIONS:
        return CONVENTIONS[label]
    if label == NON_US:
        return frozenset(countries) - {"US"}
    if label == EUROPEAN_UNION:
        return EU27 | {"GB"} if period_end <= BREXIT else EU27
    return None
