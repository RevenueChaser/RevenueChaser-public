"""``sec/adv`` (#1653): the SEC's monthly Form ADV files, read for our own 13F institution labels, and each 13F
filer's own CRD from its cover page (never another manager's)."""
from __future__ import annotations

import zipfile
from datetime import date

from revenuechaser.rcdata.build.ownership import adv
from revenuechaser.rcdata.tests.ownership_fixture import f13_primary, submission

PAGE = ('<a href="/files/investment/data/other/x/ia120126-exempt.zip">Exempt</a>'
        '<a href="/files/investment/data/other/x/ia120126.zip">Registered</a>'
        '<a href="/files/investment/data/other/x/ia11022026-exempt.zip">old</a>'
        '<a href="/files/investment/data/other/x/ia110226-registered.zip">old</a>')
HEAD = ("Organization CRD#,SEC#,CIK#,Primary Business Name,Latest ADV Filing Date,Any Hedge Funds,"
        "Total number of Hedge funds,Any PE Funds,Count of Private Funds - 7B(1),Total Gross Assets of Private Funds,"
        "5F(2)(c)\n")


def test_the_newest_link_of_each_kind_wins():
    got = adv.links(PAGE, "https://www.sec.gov/data-research/x")
    assert got == {"exempt": ("ia120126-exempt.zip", "https://www.sec.gov/files/investment/data/other/x/ia120126-exempt.zip"),
                   "registered": ("ia120126.zip", "https://www.sec.gov/files/investment/data/other/x/ia120126.zip")}


def test_an_adviser_row_keeps_its_ids_flags_and_sums(tmp_path):
    path = tmp_path / "ia120126.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("ROSTER.CSV", (HEAD + '000105496,801-12345,0001067983,"SOME CAPITAL, LLC",11/03/2026,Y,4,N,6,'
                                  '"$1,234,000",9876543210\n,801-1,,NO CRD,,Y,1,N,1,,\n').encode("latin-1"))
    rows = adv.read_advisers(path, exempt=False)
    assert len(rows) == 1
    r = rows[0]
    assert (r["crd"], r["sec_number"], r["cik"], r["firm"], r["adv_filed"]) == \
        ("105496", "801-12345", "1067983", "SOME CAPITAL, LLC", date(2026, 11, 3))
    assert (r["hedge"], r["private_equity"], r["n_hedge"], r["n_private"], r["private_gav"], r["raum"]) == \
        (True, False, 4.0, 6.0, 1234000.0, 9876543210.0)
    assert r["exempt"] is False and r["file"] == "ia120126.zip"


def test_the_filers_own_crd_not_another_managers():
    xml = f13_primary().replace(
        "<reportType>13F HOLDINGS REPORT</reportType>",
        "<reportType>13F HOLDINGS REPORT</reportType><crdNumber>000105496</crdNumber>"
        "<secFileNumber>801-12345</secFileNumber><otherManagersInfo><otherManager><crdNumber>999</crdNumber>"
        "</otherManager></otherManagersInfo>")
    text = submission("0000000001-26-000001", "13F-HR", "2026-11-10", [("FILER", 1067983, "SOME CAPITAL LLC")],
                      [("13F-HR", "primary_doc.xml", xml)]).decode()
    assert adv.cover_ids(text) == ("105496", "801-12345")
    bare = submission("0000000001-26-000002", "13F-HR", "2026-11-10", [("FILER", 1, "X")],
                      [("13F-HR", "primary_doc.xml", f13_primary())]).decode()
    assert adv.cover_ids(bare) == (None, None)
