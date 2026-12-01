"""Region members as ISO country sets from UN M49 (#1351): the counts read on 26 Nov and again on 1 Dec 2026."""
from __future__ import annotations

from datetime import date

from revenuechaser.rcdata.build.fundamentals import regions

DAY = date(2025, 12, 31)


def test_the_plain_regions_have_m49s_own_sizes():
    sizes = {label: len(regions.members(label, DAY)) for label in regions.PLAIN}
    assert sizes == {"srt:EuropeMember": 51, "srt:AsiaMember": 50, "srt:AfricaMember": 60,
                     "srt:AmericasMember": 57, "srt:SouthAmericaMember": 16, "srt:AsiaPacificMember": 79}


def test_the_conventions_are_written_down_as_read():
    assert regions.members("us-gaap:MiddleEastMember", DAY) >= {"TR", "SA", "AE", "IL"}   # Türkiye kept (#1351)
    assert not regions.members("us-gaap:MiddleEastMember", DAY) & {"EG", "IR"}
    assert regions.members("srt:NorthAmericaMember", DAY) == {"BM", "CA", "GL", "PM", "US"}  # no Mexico in M49
    assert len(regions.members("us-gaap:EMEAMember", DAY)) == 129
    assert "MX" in regions.members("srt:LatinAmericaMember", DAY)


def test_non_us_is_the_companys_own_countries_but_the_us():
    assert regions.members(regions.NON_US, DAY, {"US", "DE", "JP"}) == {"DE", "JP"}


def test_the_european_union_follows_the_period_end():
    assert "GB" in regions.members(regions.EUROPEAN_UNION, date(2019, 12, 31))
    assert "GB" not in regions.members(regions.EUROPEAN_UNION, date(2020, 12, 31))
    assert len(regions.members(regions.EUROPEAN_UNION, date(2020, 12, 31))) == 27


def test_a_country_or_a_filers_own_member_is_no_region():
    assert regions.members("country:DE", DAY) is None
    assert regions.members("veco:RestOfWorldMember", DAY) is None
