"""``ownership/serve``: what the ownership store derives from its sources and the spine, built last of the kind.

**13F totals**, over the filings ``sec/13f`` typed (``status`` ok) and their holdings in Parquet:

- *The amendment rule* (the SEC's Form 13F instructions; the ownership review of 2026-10-02, Q1): per filer and
  report period, in filed order, a holdings report (13F-HR) starts the period's set, a report of amendment type
  ``NEW HOLDINGS`` adds to it (whether or not its form carries the ``/A``: one 13F-HR of 9,501 in a real set does
  not, and read as a new report it replaced the quarter with its few names; 13F review B1, 2026-10-30), and any
  other amendment (``RESTATEMENT``, or none stated) replaces it. An amendment belongs to the period it reports on,
  not to the quarter it was filed in.
- *A repeated report counts once* (#2957: JPMorgan 2025 Q3, 32,846 of 32,847 lines filed again as ``NEW HOLDINGS``,
  $1.57T counted twice). A line is the same with the same CUSIP, count, type and put or call. The reports are taken in
  filed order. An amendment with no line and no name of its own is not added, and one that holds more than ``REPEATED``
  of an earlier report's lines, or all of them at other values, replaces that report.
  So does one that gives the report again with other counts (#3327: Mizuho 2024 Q3, 605 of 615 names, 37 with the same
  count, $4.65bn beside $4.66bn): of the long equity, ``MIN_NAMES`` names at least, more than ``REPEATED`` of the names
  and of the value of each stand in the other and the two totals are within ``SAME``, or the totals are equal to the
  dollar and ``MIN_NAMES`` names, or more than ``REPEATED`` of them, stand in both (GFS Advisors 2026 Q1: $784.68m twice,
  62 CUSIPs of 159 in common). So do its other lines (calls, puts, principal), at any total, but for
  ``ASIDE`` of its value. Where more of it is options or principal that the amendment does not give again, that part of
  the report stays and only its kinds of line given again go (``_given``), each at a total within ``SAME`` of the first's,
  so the shares count once and no option only the first names is lost. Where nothing else is its alone, the newer
  total counts for an option of the same names, however far off: a correction by 1,000 looks the same. An addition with the
  same names seldom has the same total too: none was found on the live store (30 Dec 2026). An addition left out as given again comes back when no report that counts has a name of it: the
  one that gave it again was itself replaced (UBS O'Connor 2021 Q2). The first report filed once more after a corrected
  one is the filer's newest word, and replaces it.
- *Long equity only*: ``sh_type`` ``SH`` and no put or call. Principal amounts and options stay in Parquet.
- *The period is the calendar quarter*: a report period that is not a quarter end (a filer writes 09-29 or 10-01
  for the September quarter) counts in the nearest quarter end (``common.quarter_end``); the filing keeps the
  period as written. Read as written it was a quarter of its own: one filer, breadth 100 %, never paired with the
  filer's other quarters (13F review B2, 2026-10-30).
- *The quarters served*: a quarter whose filing deadline passed before the store's first 13F day (the walk's first
  day, which the data-set fill moves back) is left out: only its late filers and amendments are stored (the sets
  from 2025 hold 852 such filings of 135 filers, back to 2001), so its breadth and totals would mislead. The filings
  stay in ``sec13f_filings`` and Parquet.
- *VALUE off by 1,000* (alsanvolkan/RevenueChaser#208): a filing made from 2023-01-03 reports dollars, but some
  filers kept writing thousands (332 of 8,848 in Q2 2026, T. Rowe Price among them) and one wrote dollars times
  1,000. The 13F's own prices are the reference: per CUSIP and period, the median value per share over the filers
  holding it (``CONSENSUS_FILERS`` or more), each filer counted once by the median of its own lines (#3128). A
  filer whose median ratio to those prices, over ``MIN_NAMES`` or more names, lies inside ``SCALE_BAND`` (1/3000 to
  1/300, the old derive's band, which read closes instead) has its value
  read in thousands (``sec13f_filer_period.value_factor`` 1000), and one inside its inverse (300 to 3000) has it
  divided by 1,000 (0.001). A VALUE 10 or 100 times too high (``DOWN_STEPS``, #934) is divided where more than half of the
  filer's lines lie near their median (#2959). The factor never changes a share count. The test runs on every filing, before the rule
  change too
  (#780): a filer that wrote dollars while the rule still said thousands was read 1,000 times too high, and a few
  of them were enough to put the pre-2023 quarters' total value at $200-360T and AAPL's implied price at 6-41
  times its close. Three more guards (#780, after that fix ran live): a filer off by 1,000,000 (median ratio
  inside the band around it, ``SCALE_STEPS``) is rescaled the same way; a CUSIP's consensus price 300-3,000 times
  off **both** quarters beside it is moved back by 1,000 first (2022 Q3, when most holders already wrote dollars
  that were read as thousands); and one holding 300 times or more (``ROW_BAND``) from its consensus price, after its
  filer's factor, is read at that price (``value_row_replaced`` on the issues board), unless its share count is what
  is wrong or nothing confirms the price (below).
- *A consensus price that is itself wrong* (#2850: MS-PG 2019 Q4 at $25,000 for $25): a name held by a few filers who
  wrote dollars while the rule said thousands. The price is taken once more from the values after the filers' factors,
  and where it then lies 300 times or more elsewhere, that one stands. A price moved by its neighbour quarters stays.
- *A share count that is wrong* (#2850: BAC-PL 2021 Q4, 54.5 million shares of a $1,000 preferred at a filed $79M,
  read as $79B). A holding whose VALUE lies 300 times or more **below** its price has a wrong VALUE or a wrong count,
  and it is read at its price, as above, but where one of these says that the count is wrong:

  - *Swapped columns*: the VALUE field times the price is the share field within 1 % (``SWAP_ROOM``), in ``SWAPS`` or
    more of the filer's lines. They are swapped back, with its other lines that look so at the price of another day
    (``SWAP_WIDE``). A plain error of units looks swapped at a price near $31.6, the root of 1,000 (Feltz 2016 Q2,
    Janus 2022 Q3), so such a line is not one of the three.
  - *The filer's own quarters before and after*, from its lines of the CUSIP that agreed with the price then
    (``AGREE_BAND``): a filed count within ``NEAR`` times of one of them stays (RADX of Stonepine, BC Partners' CHWY),
    and VALUE over price within ``AGREE_BAND`` times of one is the count; the line's own, or that of all the filer's
    lines of the CUSIP. The newest quarter has no quarter after, so it is judged again when the next one comes in.
    shortcut: a wrong line beside a right one stays when the two together are within ``NEAR`` times; upgrade when one
    is seen on a board.
  - *A billion dollars that neither quarter confirms* (``DOUBT_USD``): the count is wrong when the price makes the
    line worth more than the filer's largest cover total, in a filer of ``MIN_NAMES`` priced names or more (#2959:
    Regions' BRK-A 2025 Q3 at $67.6B in a book of $15.5B; with fewer names the total itself can be in thousands), when
    the VALUE is not off by 1,000 or a million, as a wrong unit is (``UNIT_ROOM`` or one unit of the field:
    Castleview's BRK-A 2021 Q4 at $4.5T), or when the filer would hold more shares than all the ``AGREE_HOLDERS`` or
    more whose lines agree with the price (Russell's BAC-PL). The billion is the sum of the filer's low lines of the
    CUSIP. Below it a line is read at its price: of 27 real positions such a guess broke in 18 quarters, 25 were
    smaller.

  The VALUE then stands and the shares are VALUE over price. ``share_row_replaced`` on the issues board. Nothing
  else changes a filed share count but the next rule and a line's units (``LINE_MOVES``). A low line that agrees with
  the price of the
  quarter before or after is left as filed: this quarter's price is what is wrong (a bond at $1,080 for $1.08; a bond
  fund of 2022 Q3 at $697,000 for $6.5, which put $720bn on NISA's book). So is every line of a CUSIP whose price
  is not confirmed (#3128: 40131MAD1, 2026 Q2, $1,256 between $47 and $178): more than half of its filers have it
  (``AGREE_BAND``), or it is near the price more than half have in a quarter beside it. Two of three filers are enough
  here: the quarters beside confirm most such prices.
- *A line 3 to 300 times off its price* (#2959) has one wrong column too. It is corrected where the filer itself says
  which, against a price more than half of the CUSIP's filers agree with:

  - *Its quarters before and after*: its count of the CUSIP there, where its line agreed with a price less than
    ``STEADY`` times away. When each such quarter has the count as filed within ``SAME`` and none has VALUE over price,
    the line is read at its price (AllianceBernstein's KLAC, 2026 Q2: $11.0bn at the quarter before's price, $2.3bn).
    The other way round, the shares are VALUE over price.
  - *The whole report*, where no such quarter is held, nor one over a split: a line its price makes worth more than the report has a wrong
    count (Fosun's KKR-PD, 2026 Q3: 50,700,000 shares at $21.3M), in a filer of ``MIN_NAMES`` names whose median ratio
    is 1 and whose cover total fits its lines.
  - *A quarter on the other side of a split* (#3171), read first, unless a quarter with no split between and a price
    that near has the other column: the filer's count there on this quarter's share basis (RNC's AVGO, 2024 Q3: 40,005
    shares, its count of before the split, at the value of 372,346). The split shows in the holders whose own line
    agrees with the price: three of four of them (``CONSENSUS_FILERS`` at least) moved their count more than ``SAME``
    the same way, and by their median step the two prices are nearer each other than as they stand, and less than
    ``STEADY`` times apart. A price that only fell or rose is no split (SMCI, 2024 Q3).

  - *More than all the others* (#2959: Power Alpha's CERY, 2026 Q3, 1.23m shares at $941m for $48m), where no such
    quarter is held: a VALUE that at the price is more shares than all ``AGREE_HOLDERS`` holders or more whose lines agree
    with it hold together is wrong, and the line is read at its price. Not where those hold less than ``OTHERS_USD``: one
    filer can have more of a small fund than all the others.
  - *Another line of the same issuer* (#2959: Franklin wrote 8 million shares of Bank of America's common stock under the
    CUSIP of its $1,200 preferred, 2025 Q3): VALUE over shares is, within 1 % (``SWAP_ROOM``), the price of the issuer's
    most widely held CUSIP (its first six characters), one of ``AGREE_HOLDERS`` holders or more. Both columns are right
    and the CUSIP is not, so the line is counted under that one (``class``). Only the most widely held: a fund family has
    a hundred lines under one issuer, and some price of theirs is always near. Read before VALUE over price is taken for
    the count, and not where the line can be what its CUSIP says at a wrong price (``TITLE_KIND``, its own title or most
    holders'): a warrant or right is read at its own price (as filed when its own title says share), a unit is not moved, a
    preferred only when the filer has more of it than all the holders whose lines agree, as Franklin has.

  Any other such line stays as filed. Measured over 54 quarters (28 Dec 2026): judged by the quarter before alone, the
  quarter after gave the same answer in 92-94 % of the 13,500 lines where it gave one, and the whole report's answer
  was the neighbours' in 87 of 93.
- *Each CUSIP named*, per report period, by the first source that answers: (0) ``LINE_MOVES``, the CUSIP of a line
  the company replaced (AstraZeneca's ADS, #1749), under the new line's ticker and with its shares in the new line's
  units: ``line_moved``; (1) Compustat's dated identifier
  history (``security_history``, field ``cusip``, the period inside ``valid_from``..``valid_to``) with exactly one
  ticker: ``wrds/sec_idhist``; (2) the spine's current CUSIP of exactly one ticker: ``spine/security``; (2b) when
  (2) is refused or absent, Compustat's owner of the CUSIP in the period (``comp.sec_idhist`` ``efffrom``..``effthru``,
  or a security's own CUSIP with no dates), when exactly one security owns it then and that security is exactly one
  spine ticker: ``compustat/owner`` (#278: a CUSIP Compustat moved to another security after the quarter, or a
  spine row whose own CUSIP differs or is empty); (2c) where (2) is refused and (2b) names nothing, or where no spine
  row holds the CUSIP and OpenFIGI (3) names nothing (#2273 item 11: WBD), that one owner's newest Compustat ``tic``,
  so a renamed company is one name (#3198: SGMO is SGMOQ), else its ``tic`` in force
  in the period (the spine's ``security_history``, a delisted security's rows carry no ticker, #1562 PR 1), each unless
  the symbol is a spine or ETF ticker today (an ETF without a CUSIP too), another gvkey's ``tic`` in the period (for
  a CUSIP no spine row holds: in it or later in the served span, so a symbol's last company has it, #3149), or the
  period gives it to another security too: ``compustat/owner_dated``. Such a ticker has no spine row, so the board shows
  it Unclassified and the biotech label leaves it out of its share (#2452); its flows take the
  split factor of the security the symbol named then
  (#2273 item 18); (3) the spine's OpenFIGI map, when its ticker is a spine ticker:
  ``openfigi/map`` (the map asks the newest two quarters' 13F CUSIPs too, a CINS as ``ID_CINS``). A CUSIP is never
  named from an issuer name.
- *The reused-ticker guard* (#236, on the 13F side): OpenFIGI's ticker is refused when Compustat gives the CUSIP to
  securities (``comp.security`` and the CUSIP items of ``comp.sec_idhist``, every company, not only the linked) and
  the ticker is linked to none of them: an old company's CUSIP whose ticker was later reused. The spine's current
  CUSIP (2), which carries no period, is refused for a period in which Compustat's dated history gives the CUSIP to
  another security, or gives it to one with no dates (review S1, 2026-10-28). A refused row stays in the map
  (``map_source`` ``refused``, ``candidate_ticker``) and is a ``cusip_owner_differs`` issue; nothing is dropped, and
  OpenFIGI is not asked in its place.
- *The metrics*, per ticker and period (summed over its CUSIPs; one holder per filer CIK, except that the top 10 and
  the HHI count a filer family as one: ``family_roots``, #925), as the old derive defines
  them (``module_sec_13f/engine.py`` ``compute_period_metrics``): shares, value, holders, the top 10 holders' share of
  the shares (%), the HHI of the holders' shares, and breadth, the holders as a share of the period's filers (%; a
  filer counts when it has a long-equity row). Against the **calendar quarter before** (``prev_period``), not the
  name's own last stored quarter (module_sec_13f.md: a gap in a name's filings widened the step): new and exited
  holders, buy and sell flow (shares) and ``breadth_chg`` (percentage points). When the store holds no filer for that
  quarter they are unknown (NULL), never 0. An exit need not be a sale (ownership_review.md), so two counts say how
  many may not be: ``exited_confidential``, the filer's report for the quarter left holdings out under confidential
  treatment (``isConfidentialOmitted``; a later ``NEW HOLDINGS`` amendment adds them back), and ``exited_no_filing``,
  the filer has no holdings report for the quarter (not filed yet, a notice that another manager reports them, no
  longer filing, or its whole list left out in confidence, #2958).
- *Continuing filers only* (#732, owner 12 Nov 2026): new and exited holders and the buy and sell flow count only the
  filers with a holdings report in **both** quarters. A filer with no report in the quarter before (a first report,
  or one back after a gap) is not buying, and one with no report in the quarter is not selling: they are counted
  apart, ``started_filers`` and ``started_shares``, and ``exited_no_filing`` with ``stopped_shares``. Before, a filer
  that crossed the reporting threshold read as a new holder and a buy of its whole position. Each such filer, per
  ticker and settled quarter, is a row of ``sec13f_filer_breaks`` (kind ``started`` or ``stopped``, its shares), so
  the board can list where the series broke.
- *A share that becomes reportable is not a buy* (#2664): a share first enters the SEC's 13(f) list in a quarter
  (AstraZeneca's ordinary share, 2026 Q1, once it was listed in New York), and holders of years report it for the
  first time. A share that left the list and comes back is the same (#2849: PNI, 2026 Q1). ``_reportable`` names such a
  ticker and quarter: one of its CUSIPs is on the quarter's list and not on the list of the quarter before,
  ``REPORTABLE_HOLDERS`` or more filers wrote that CUSIP in both quarters before (so the share existed,
  unlike a listing or a CUSIP change; in the second one before is enough when that quarter's list held it), no other
  CUSIP of the ticker on the list of the quarter before was held then (a
  ``LINE_MOVES`` line does not count), the CUSIP's filers grew ``REPORTABLE_GROWTH`` times or more, and the buy that
  reads out of it is ``REPORTABLE_BUY`` or more of the ticker's shares. An old CUSIP no source names then counts as
  none, so its new CUSIP is marked: that flow is as false. Its flow is unknown: new and exited holders, buy, sell and
  ``breadth_chg`` are NULL, the type flows leave the ticker out, and once the quarter is settled
  ``sec13f_filer_breaks`` has one row of kind ``reportable`` for it (no filer, the ticker's shares).
- *A share that leaves the list is not sold* (#2849: Telefonica's ADS, 2026 Q1, 250 filers to 49, once it traded over
  the counter): its holders no longer have to report it. The first quarter off the list is marked in the same way when
  the CUSIP's filers fell to a third or less, the sale that reads out of it is ``REPORTABLE_BUY`` or more, no other
  CUSIP of the ticker is on the list, and the share still exists: it is the spine's own CUSIP of the ticker today, or a
  later list has it again. A share that was taken over leaves the list too, and its exits stay as they are. Prices that
  ended are no sign of a takeover: they took away seven live marks, all warrants, at least four of them suspended by the
  NYSE for their low price on that day (#3171: GROVW, which went on over the counter, BURUW, BODYW, SSTPW).
  shortcut: the spine is today's, so a mark of an old quarter goes at the next whole derive once the share is gone;
  upgrade when the spine keeps the day a security ended.
- *Split-adjusted flows* (#253, owner 16 Nov 2026, decision E): a filer's shares of the quarter before are put on the
  quarter's own share basis before the buy or sell is taken, with the prices store's ``split_factor`` at each quarter
  end (``adj_factor`` read as ``rcdata.read.bars`` reads it, the ticker's security as ``read.security_ids`` finds it).
  A 2-for-1 split between the two quarters is no longer a buy of the pre-split count. A ticker the prices store does
  not place, or no live ``prices.duckdb``, keeps the shares as filed. ``shares`` and the breaks stay as filed; the
  board puts every quarter on today's basis as before (``core/ownership.split_factors_13f``).
- *Completeness*: ``filing_deadline`` is the period end plus 45 days, rolled past weekends and Washington's Birthday
  (``filing_deadline``). ``filed_through`` is its newest filing. A quarter is ``closed`` once the SEC has published
  the 13F data set whose filing window holds its deadline (``sec/13f_sets_listed``; ``sec13f_periods.data_set`` and
  ``data_set_seen`` name it and the day it was first listed; owner, 12 Nov 2026, #732). Before the store has read the
  SEC's data-set page even once, ``closed`` is NULL and a reader falls back to the deadline.

**Tables**: ``sec13f_cusip_map`` (CUSIP and period: its ticker and how, its long-equity value and holders),
``sec13f_filer_period`` (filer and period: its long-equity names and value, ``value_factor``), ``sec13f_ticker_period``
(the metrics), ``sec13f_periods`` (per period: filers, value, value mapped, coverage), ``sec13f_filer_breaks``
(ticker, settled period and filer: a filer that started or stopped reporting, with its shares),
``sec13f_type_holdings`` (investor type and period: its ``TYPE_TOP`` largest names and the rest, #760),
``sec13f_type_sector`` (investor type, period and sector: the value its filers hold there, #788) and
``sec13f_type_flow`` (investor type and period: dollars bought and sold by its continuing filers, #788).

- *Investor types* (#760, owner 12 Nov 2026): a filer's types are the ``tags`` Unusual Whales gives its CIK in the
  newest ``uw_institution`` snapshot (``value_investor``, ``energy``, ``tiger_club``, ...; a filer can carry several),
  together with our own labels (#1653: Form ADV private-fund types, ``public_companies``, ``biotech``,
  ``13d_filer``; served with their origin in ``sec13f_filer_type``), plus ``all`` for every filer. Per type and quarter the type's combined portfolio is the long-equity value of its
  filers' holdings that map to a ticker; each of its ``TYPE_TOP`` largest tickers is a row with its ``share`` (%) of
  that portfolio, and the rest is one row with ``ticker`` NULL. A ticker outside the top in a quarter is in that
  quarter's rest, so every quarter's shares add up to 100. One snapshot types every quarter: a filer's type is what
  UW says it is now, not what it was then.
- *Sector and flow by type* (#788 A2): ``sec13f_type_sector`` splits the same portfolio by the spine's ``sector`` of
  each ticker (today's sector for every quarter; a ticker the spine lacks is ``Unclassified``), so a quarter's shares
  add up to 100. ``sec13f_type_flow`` is the type's split-adjusted buys and sells in dollars: per filer and ticker the
  change in shares against the quarter before, at the quarter's 13F price (value over shares; for a name every holder
  left, the quarter before's on the same basis), over the filers that reported both quarters, as the ticker flows are.
- *A filer family counts once* (#925; avo, 16 Nov 2026 Q17 A / Q18 A, and 21 Nov 2026): ``sec13f_ticker_period``'s
  ``top10_pct`` and ``hhi``, and the ``holders``, ``type_filers`` and ``filers`` counts of ``sec13f_type_holdings``
  and ``sec13f_type_sector``, count one firm once. A family is built from the 13F's List of Other Included Managers
  (guarded by the firm word) and from the firm words of ``FAMILY_FIRMS``, which is what joins two *sibling* filers
  that name each other nowhere. ``sec13f_ticker_period``'s own ``holders``, the breadth, the filer breaks and
  ``sec13f_type_flow`` stay per filer.

**Views** under the old ``raw.duckdb`` names, with the old columns (D4): ``sec13f_totals`` (ticker, ``entry`` JSON
``{period: {shares, value, holders, ...}}``) and ``short_interest``: one row per ticker and session (an IBKR snapshot
session or the day a FINRA settlement date becomes visible, ``FINRA_VISIBLE_DAY``) with the newest FINRA short
interest published before it and that session's IBKR borrow fee, rebate and shares available. ``si_float`` and
``total_float`` have no source here and are NULL.

**When it derives.** A run of any ownership dataset builds the whole kind. The 13F tables are derived on a run of
``sec/13f`` or of this dataset (a spine change reaches them through this dataset's own daily run), or on any run
whose pass brought a ``sec/13f`` or ``sec/13f_list`` file (#1573: the pass is led by its first request), or on any run after this
dataset's own build code changed since the live file was built (``_recoded``: a deploy of this file reaches the
store on the next pass, whoever leads it), and carried over from the live file otherwise, so a FINRA or IBKR run
does not read millions of holdings again.

**Per quarter** (avo, 23 Nov 2026: the whole derive spilled 57 GB and filled the SSD): a ``sec/13f`` run on the live
copy derives again only the quarters its changed filing days reach (``_quarters``) and keeps every other quarter's rows
as the live file has them. A changed quarter Q reaches Q-1 and Q+1 (their consensus prices and wrong share counts are
checked against Q's, ``_consensus_guard`` and #2850) and Q+2 (its flows start from Q+1's positions), a quarter whose
close on the SEC's data set flipped is changed too, and the style window (``STYLE_QUARTERS``) comes whole when any of
it is touched or it moved. Every 13(f) list that arrived since the live file was built (``sec/13f_list``) changes its
own quarter and, by the rule for a returning share, the one after it, once filings for it are held: until then a share
that became reportable reads as a buy (#2664). What those quarters read goes three quarters further back and two
further on (a share count is judged by the quarters around it, #2850, and their prices by the ones around those).
Measured on the live file over 20 Oct-20 Nov 2026: a filing day reaches 2-40 report periods (amendments and late
filers), so a usual day derives 9 of 54 quarters and reads 12. shortcut: a price that one changed quarter moves in the
next (``_consensus_guard``) can move a share count two quarters on or back, and that quarter and its successor's flow
stay until a whole derive. It derives everything instead when the live file has no 13F tables of this shape or no
family map, the spine Parquet it reads changed, this dataset's build code changed, UW has a new snapshot, no SEC
data-set listing is read yet, the first served quarter moved, or a filer family changed in a quarter it keeps
(``FAMILY_TABLE``). Issues are written by a whole derive only. shortcut: a kept quarter keeps the spine's names and the
prices store's split factors of its last derive until this dataset's own run derives everything; upgrade when a spine
change must reach the 13F board within the hour.

**Build issues** (``ISSUE_KINDS``), written once the file is live: ``spine_missing``, ``cusip_owner_differs``,
``cusip_unmapped_large`` (the ``UNMAPPED_TOP`` largest CUSIPs no source names, of the newest complete quarter, as
the plan's counts are, else the newest), ``line_replaced`` (a ticker whose holders all came at once while an unnamed
CUSIP of its issuer lost them: a candidate for ``LINE_MOVES``, #2997),
``filings_unparsed`` (per index day) and ``value_rescaled`` (the ``RESCALED_TOP`` filer-quarters whose rescale moved
the most dollars, keyed ``cik|period``, with the median ratio and the names it rests on) and ``value_suspect`` (the
``RESCALED_TOP`` largest filer-quarters left as filed whose median ratio lies over 3 or under 1/3: their VALUE or their
share counts are wrong, which the prices alone cannot tell; avo, 16 Nov 2026, Q14 of the 13F plan: listed, not changed)
and ``cusip_not_listed`` (per period with a list, ``sec/13f_list``: the CUSIPs and dollars not on the SEC's 13(f) list
for that quarter, with the largest as the example; #926: marked, nothing dropped).
"""
from __future__ import annotations

import re
from datetime import date, timedelta

import duckdb

from ....core import calendar
from ....core.identity.isin import luhn_digit
from ....core.gics_map import UNCLASSIFIED
from ... import ops, serving
from .. import base, dirty, ticker_history
from ..spine import openfigi_map, wrds
from . import KIND, adv, common, sec13f, sec13f_extras, sec13f_list, sec13f_listing, uw_frozen

NAME = "ownership/serve"
SPINE = "spine"
HIST, CURRENT, FIGI, REFUSED = "wrds/sec_idhist", "spine/security", openfigi_map.NAME, "refused"
OWNER = "compustat/owner"
#: #1562: the owner of (2b) has no spine row (a delisted security), and its own dated ``tic`` names it.
DATED = "compustat/owner_dated"
#: #1749: the CUSIP of a line its company replaced by another (an ADS by the ordinary share).
MOVED = "line_moved"
# (old CUSIP, the new line's gvkey, iid, first and last period, old units per new share). The 13F twin of the prices
# build's ``PREDECESSORS`` (#2335, avo 20 Dec 2026 "A"), with the same facts: AstraZeneca's Nasdaq ADS traded to
# 2026-01-30 and the ordinary share is listed on the NYSE since; 1 ADS = 1 share before 2015-07-27, 2 ADS = 1 after.
# A filer that still writes the ADS after the move is left unnamed: its share count can be of either line.
# Teva's NYSE ADS (881624209) became its ordinary share (M8769Q102, iid 03) on 2026-09-14, 1 for 1 (its 8-K and the
# NYSE's Form 25), so no period ends it: a filer that writes the old CUSIP later holds as many of the new line (#2997).
# WOLF's old line is not here: its shares were cancelled in the 2025 restructuring, so its holders did leave.
LINE_MOVES = (("881624209", "014538", "03", date(1900, 1, 1), date(9999, 12, 31), 1.0),
              ("046353108", "028272", "01", date(1900, 1, 1), date(2015, 6, 30), 1.0),
              ("046353108", "028272", "01", date(2015, 9, 30), date(2025, 12, 31), 2.0))
CONSENSUS_FILERS = 3
MIN_NAMES = 5
SCALE_BAND = (1.0 / 3000.0, 1.0 / 300.0)
SCALE_STEPS = (1000.0, 1_000_000.0)      # a filer off by one or two steps of 1,000 (#780: 2014 Q2, 2018 Q2 x1,000,000)
# A filer 10 or 100 times too high (#934: ALPS 2015 Q3, Thornburg 2025 Q1 at exactly 10). Down only: a ratio under 1/3
# can as well be share counts too high, which a larger VALUE would make worse (Castleview 2021 Q4). More than half of its
# lines must lie within ``SAME`` of their own median, whatever the step: one error moves them all by the same, and a filing
# with its dollars beside the wrong names has its middle there by chance (#2959: GFS Advisors 2026 Q2).
DOWN_STEPS = (10.0, 100.0)
# A holding read at its consensus price may exceed its filing's cover total by a filer's thousands (too few names for
# the median test) but not by more (#932).
COVER_ROOM = 1.0 / SCALE_BAND[0]
ROW_BAND = 300.0                         # one holding this far from its consensus price is read at that price (#780)
# When a share count and not the VALUE is wrong (#2850, module doc).
SWAP_ROOM = 1.01
SWAP_WIDE = 1.5
SWAPS = 3
UNIT_ROOM = 0.05
DOUBT_USD = 1e9
AGREE_BAND = 3.0                         # a line this near its consensus price agrees with it
AGREE_HOLDERS = 25                       # measured: 202 or more for the real cases, 0 to 2 where the price was wrong
OTHERS_USD = 1e8                         # #2959: what the others hold proves no value wrong below this (CERY: about $800m)
REPEATED = 0.5                           # an amendment with more of a report's lines or names restates it (#2957, #3327)
ASIDE = 0.05                             # options and principal a report given again may lack or change, of its value
NEAR = 10.0                              # a count this near the filer's next quarter is the same position
SAME = 1.25                              # a count this near the filer's own of a quarter beside it is the same (#2959)
# What a line's title says it is (#2959), the first that fits: a warrant or a right (not a share that comes with one, nor an
# equal-weight fund), a unit (a partnership's common units are its shares), a preferred or the depositary share of one (an
# American depositary share is none); any other title is a share's, and no title says nothing.
WARRANT, UNIT, PREFERRED, SHARE = 1, 2, 3, 0
TITLE_KIND = (r"CASE WHEN coalesce(trim({0}), '') = '' THEN NULL WHEN upper({0}) = 'COM' THEN 0 "
              r"WHEN regexp_matches(upper({0}), '\bWARR|\bWRNT|\bWTS?\b|\bW\W*EXP\b|\bRTS?\b|\bRIGHTS?\b') "
              r"AND NOT regexp_matches(upper({0}), '\bEQ(UA)?L\b|\bW/ ?(RTS?|RIGHTS?|WTS?|WARR)') THEN 1 "
              r"WHEN regexp_matches(upper({0}), '\bUNITS?\b|\bUTS?\b') "
              r"AND NOT regexp_matches(upper({0}), '\bCOM(MON)? UN?I?TS?\b|\bLTD P|PARTN|\bL\.?P\b') THEN 2 "
              r"WHEN regexp_matches(upper({0}), 'PFD|PREF|PERP|%') OR (regexp_matches(upper({0}), '\bDEP\b|DEPOSIT[AO]RY') "
              r"AND NOT regexp_matches(upper({0}), '\bAD[RS]S?\b|\bAMER|SPON')) THEN 3 ELSE 0 END")
AS_FILED = 1.05                          # a value counted this near the filed one is the filed one: no mark (#3167)
STEADY = 2.0                             # a price that moved less than this to that quarter: that quarter can judge
SPLIT = 1.45                             # holders' counts that moved by less (3 for 2, rounded) traded: no split
NEIGHBOUR_DAYS = 100                     # a consensus price is checked against the quarters on either side (#780)
ROWS_TOP = 50
DEADLINE_DAYS = 45
UNMAPPED_TOP = 50
REPLACED_HOLDERS = 50                    # #2997: a line with this many filers that had REPLACED_BEFORE or fewer
REPLACED_BEFORE = 2
RESCALED_TOP = 50
SP500, FUNDS = "sp500", "funds/index_holdings"
PRICES = "prices"
QE = common.quarter_end("period")
PREV = "CAST(date_trunc('quarter', p.period) - INTERVAL 1 DAY AS DATE)"     # the calendar quarter before p's

MAP = [("cusip", "TEXT"), ("period", "DATE"), ("ticker", "TEXT"), ("map_source", "TEXT"),
       ("candidate_ticker", "TEXT"), ("issuer_name", "TEXT"), ("value", "DOUBLE"), ("holders", "INTEGER")]
FILER = [("cik", "TEXT"), ("period", "DATE"), ("filer_name", "TEXT"), ("filings", "INTEGER"), ("cusips", "INTEGER"),
         ("value", "DOUBLE"), ("names", "INTEGER"), ("median_ratio", "DOUBLE"), ("value_factor", "DOUBLE"),
         ("confidential_omitted", "BOOLEAN")]
TICKER = [("ticker", "TEXT"), ("period", "DATE"), ("shares", "DOUBLE"), ("value", "DOUBLE"), ("holders", "INTEGER"),
          ("top10_pct", "DOUBLE"), ("hhi", "DOUBLE"), ("new_holders", "INTEGER"), ("exited_holders", "INTEGER"),
          ("exited_confidential", "INTEGER"), ("exited_no_filing", "INTEGER"), ("buy_flow", "DOUBLE"),
          ("sell_flow", "DOUBLE"), ("started_filers", "INTEGER"), ("started_shares", "DOUBLE"),
          ("stopped_shares", "DOUBLE"), ("breadth", "DOUBLE"), ("breadth_chg", "DOUBLE"),
          ("prev_period", "DATE"), ("filers", "INTEGER"), ("cusips", "INTEGER"), ("filing_deadline", "DATE"),
          ("filed_through", "DATE"), ("closed", "BOOLEAN"), ("source", "TEXT")]
PERIODS = [("period", "DATE"), ("filers", "INTEGER"), ("filings_active", "INTEGER"), ("value_total", "DOUBLE"),
           ("value_mapped", "DOUBLE"), ("coverage", "DOUBLE"), ("unmapped_cusips", "INTEGER"),
           ("refused_value", "DOUBLE"), ("rescaled_filers", "INTEGER"), ("filing_deadline", "DATE"),
           ("filed_through", "DATE"), ("data_set", "TEXT"), ("data_set_seen", "DATE"), ("closed", "BOOLEAN")]
BREAKS = [("ticker", "TEXT"), ("period", "DATE"), ("cik", "TEXT"), ("filer_name", "TEXT"), ("kind", "TEXT"),
          ("shares", "DOUBLE")]
TYPES = [("tag", "TEXT"), ("period", "DATE"), ("ticker", "TEXT"), ("rank", "INTEGER"), ("value", "DOUBLE"),
         ("holders", "INTEGER"), ("share", "DOUBLE"), ("type_value", "DOUBLE"), ("type_filers", "INTEGER"),
         ("snapshot_date", "DATE")]
TYPE_TOP = 25                            # names per investor type and quarter; the rest is one row (#760). The
                                         # board draws six: 25 keeps a name it draws from reading 0 in a quarter
                                         # where it ranked 11th
ALL_TYPE = "all"                         # every filer, whatever UW tags it
# #1653 (avo, 2 Dec 2026, "kendimiz turetelim, zamanla daha iyi hale getiririz"): a filer's types are UW's frozen
# tags (the newest ``uw_institution`` snapshot) together with labels of our own, each row saying where it came from.
# Thresholds were grid-searched against UW's tags on 2 Dec 2026 (derive-results.md), so they are starting points.
FILER_TYPE_TABLE = "sec13f_filer_type"
FILER_TYPE = [("cik", "TEXT"), ("tag", "TEXT"), ("origin", "TEXT"), ("as_of", "DATE")]
ORIGIN_UW, ORIGIN_ADV, ORIGIN_13F, ORIGIN_13D = uw_frozen.ORIGIN, "sec/adv", "derived/13f", "derived/13d"
#: Form ADV Schedule D 7.B.(1) flag (``adv.FLAGS``) to our tag: the adviser runs at least one such private fund.
ADV_TAGS = {"hedge": "hedge_fund", "private_equity": "private_equity", "venture": "venture_capital",
            "real_estate": "real_estate_funds", "securitized": "securitized", "liquidity": "liquidity"}
#: ``hedge_fund`` only where private funds are the adviser's business (avo, 6 Dec 2026 "Tamam daraltalım"): an
#: exempt reporting adviser (it advises private funds only), or private funds' gross assets at least this share of
#: its 5F(2)(c) regulatory assets. Any one hedge fund let UBS AM ($549B), First Trust, Clearbridge, Focus Partners,
#: Harris and Artisan in beside Citadel and Point72 (v8 after-snapshot, 5 Dec 2026). A RAUM that is not given (or 0)
#: does not cut. Hedge only: the other ADV types stay as they are.
HEDGE_PRIVATE_SHARE = 0.5
BIOTECH_SIC = ("2834", "2835", "2836", "8731")
BIOTECH_SHARE = 0.5                      # of the filer's mapped long equity in its newest quarter (P 0.13, R 0.94),
#                                          a compustat/owner_dated name left out (#2452)
BIOTECH_NAMES = 10
PUBLIC_EXCLUDED = "Financial Services"   # a listed bank or insurer filing a 13F is an asset manager (P 0.52, R 0.96)
D13_ISSUERS = 3                          # distinct issuers with a 13D (not 13G) since D13_SINCE: our "13d_filer"
D13_SINCE = date(2021, 1, 1)
D13_TAG = "13d_filer"                    # not UW's "activist", which is no 13D concept (D.E. Shaw has none)
TYPE_SECTOR = [("tag", "TEXT"), ("period", "DATE"), ("sector", "TEXT"), ("value", "DOUBLE"), ("share", "DOUBLE"),
               ("tickers", "INTEGER"), ("filers", "INTEGER"), ("snapshot_date", "DATE")]
TYPE_FLOW = [("tag", "TEXT"), ("period", "DATE"), ("bought", "DOUBLE"), ("sold", "DOUBLE"), ("net", "DOUBLE"),
             ("filers", "INTEGER"), ("snapshot_date", "DATE")]
# #779 B2 (avo, 16 Nov 2026, Q7 and Q12 of the 13F plan): each filer's style over the last ``STYLE_QUARTERS`` settled
# quarters; data only until the single-investor view (#928) shows it.
STYLE = [("cik", "TEXT"), ("period", "DATE"), ("filer_name", "TEXT"), ("quarters", "INTEGER"), ("names", "INTEGER"),
         ("value", "DOUBLE"), ("turnover", "DOUBLE"), ("top10_share", "DOUBLE"), ("held_share", "DOUBLE")]
STYLE_QUARTERS = 8
# The style ratios are sums of doubles whose order follows how many quarters a derive read; rounded, a per-quarter
# derive serves the same digits as a whole one.
STYLE_DIGITS = 10
# #928 (avo, 16 Nov 2026, Q16 of the 13F plan): each filer's largest names per quarter, for one investor's holdings
# over time; the rest of its book is one row with no ticker, so a quarter's weights add up to 100.
FILER_HOLDINGS = [("cik", "TEXT"), ("period", "DATE"), ("ticker", "TEXT"), ("shares", "DOUBLE"), ("value", "DOUBLE"),
                  ("weight", "DOUBLE"), ("rank", "INTEGER")]
FILER_TOP = 25
# #3167 (avo, 29 Dec 2026): what the build corrected in a filer's lines of a ticker (``_far_rows``), beside what was
# filed, so a screen can mark a number that is our reading and not the filing's.
CORRECTED = [("ticker", "TEXT"), ("period", "DATE"), ("cik", "TEXT"), ("filer_name", "TEXT"), ("how", "TEXT"),
             ("shares", "DOUBLE"), ("value", "DOUBLE"), ("filed_shares", "DOUBLE"), ("filed_value", "DOUBLE")]
FAMILY_STOP = {"THE"}                    # a leading word that names no firm
FAMILY_HOPS = 5                          # parent links followed to a family's root (a cycle stops sooner)
# #925 (avo, 21 Nov 2026): firm words whose filers are one family even where no filing names the other. The SEC's
# List of Other Included Managers only links a filer to a manager it names itself, so two *sibling* filers of one
# firm stay apart: measured on the live store 20 Nov 2026, Vanguard moved its 13F to two new CIKs in 2026 Q1
# (VANGUARD CAPITAL MANAGEMENT LLC 2100119 and VANGUARD PORTFOLIO MANAGEMENT LLC 2100121), neither of which
# appears in any of the managers Parquet's 6,540 edges, and AAPL's HHI came out ~70.7 points low because one
# 14.7% holder was counted as 10.1% + 3.5%. The word is curated, not derived, because a first word is not proof
# of one firm on its own (AMERICAN CENTURY and AMERICAN FUNDS are two firms); an entry is added when a split has
# been measured on the live store and written into the issue.
FAMILY_FIRMS = frozenset({"VANGUARD"})
STARTED, STOPPED = "started", "stopped"
REPORTABLE = "reportable"                # a break of the whole ticker: its share entered the 13(f) list, came back or left
REPORTABLE_HOLDERS = 2                   # filers of the CUSIP in both quarters before; one can be a mistyped CUSIP
# ... and the buy that reads out of it is at least this share of the ticker's 13F shares. A CUSIP change whose holders
# carry over buys nothing false (XOM 2026 Q3: 5%). Measured 23 Dec 2026 over 1,172 first listings: the false ones lie
# at 0.41-1.0 (AZN 0.60).
REPORTABLE_BUY = 0.4
# ... and the CUSIP's holders at least tripled. A CUSIP listed a quarter late keeps its holders, and what they bought is
# real (SEAT 2025 Q4: 69 to 78). Measured on the live file, 23 Dec 2026: four such names at 1.05-1.5, the other 58 at 3.7
# or more.
REPORTABLE_GROWTH = 3
SCHEMAS = {"sec13f_cusip_map": MAP, "sec13f_filer_period": FILER, "sec13f_ticker_period": TICKER,
           "sec13f_periods": PERIODS, "sec13f_filer_breaks": BREAKS, "sec13f_type_holdings": TYPES,
           "sec13f_type_sector": TYPE_SECTOR, "sec13f_type_flow": TYPE_FLOW, "sec13f_filer_style": STYLE,
           "sec13f_filer_holdings": FILER_HOLDINGS, "sec13f_corrected": CORRECTED,
           FILER_TYPE_TABLE: FILER_TYPE, **sec13f_extras.SCHEMAS}
TABLES = tuple(SCHEMAS)
# Each filer's family root as the last derive built it (``_family``): what a per-quarter derive checks its kept
# quarters against. Not a served table, so not in ``SCHEMAS``.
FAMILY_TABLE = "sec13f_family_map"
FAMILY = [("cik", "TEXT"), ("family_cik", "TEXT")]
# The old sec13f_totals entry's keys, in its order (module_sec_13f/engine.py compute_period_metrics).
METRICS = ("shares", "value", "holders", "top10_pct", "hhi", "new_holders", "exited_holders", "buy_flow",
           "sell_flow", "breadth", "breadth_chg")
ISSUE_KINDS = {
    "spine_missing": "no live spine.duckdb: no CUSIP is named a ticker",
    "cusip_owner_differs": "the spine's current CUSIP or OpenFIGI names a ticker whose security Compustat does not "
                           "give the CUSIP to in that period (a reused ticker or CUSIP)",
    "cusip_unmapped_large": "one of the newest complete quarter's largest long-equity CUSIPs no spine source names",
    "line_replaced": "a ticker that went from almost no 13F holders to many in the newest complete quarter, while an "
                     "unnamed CUSIP of the same issuer had many the quarter before: its line may have been replaced "
                     "(a candidate for LINE_MOVES)",
    "filings_unparsed": "13F filings of an index day whose documents did not parse",
    "value_rescaled": "one of the largest filer-quarters whose VALUE was off by a factor of 1,000 (or 1,000,000) and "
                      "was rescaled",
    "value_row_replaced": "one of the largest holdings whose value lay 300 times or more from the 13F's own price "
                          "for it, or 3 times and its share count is the one of the filer's quarters beside it, and "
                          "was read at that price",
    "share_row_replaced": "one of the largest holdings whose share count, not its value, was wrong by 3 times or "
                          "more against the 13F's own price for it: read as value over price, or swapped with it",
    "class_row_moved": "one of the largest holdings written under the CUSIP of another line of its issuer: its value per "
                       "share is the price of the issuer's most widely held line, and it is counted there",
    "value_suspect": "one of the largest filer-quarters left as filed whose VALUE per share lies over 3 times above or "
                     "below the 13F's own prices (VALUE or share counts wrong)",
    "cusip_not_listed": "a quarter's CUSIPs and dollars not on the SEC's Official List of Section 13(f) Securities for "
                        "it (a typo, a stale CUSIP or a security that is not a 13(f) one): marked, not dropped",
}

# FINRA publishes a settlement date's short interest on the seventh business day after it (FINRA's equity short
# interest page), after the close, so a session sees it from the eighth (#252: the bridge view read it from the
# settlement date itself, a week early). A business day skips the NYSE's and the federal closures, the later of the
# two readings.
FINRA_VISIBLE_DAY = 8
_CLOSED = ", ".join(f"DATE '{d}'" for d in sorted(set().union(
    *(calendar.market_holidays(y) | calendar.federal_holidays(y) for y in calendar.MARKET_HOLIDAYS))))

VIEWS = {
    "sec13f_totals": (
        # Keyed in period order however the rows are stored (a per-quarter derive merges them back by period).
        "SELECT ticker, CAST(to_json(map_from_entries(list(struct_pack(k := strftime(period, '%Y-%m-%d'), "
        "v := json_object(" + ", ".join(f"'{m}', {m}" for m in METRICS) + ")) ORDER BY period))) AS JSON) AS entry "
        "FROM sec13f_ticker_period GROUP BY ticker"),
    "short_interest": f"""
        WITH f0 AS (
            SELECT ticker, settlement_date, current_short, days_to_cover, fetched_at, run_id
            FROM finra_short_interest WHERE ticker IS NOT NULL AND settlement_date IS NOT NULL
            QUALIFY row_number() OVER (PARTITION BY ticker, settlement_date
                                       ORDER BY (symbol = ticker) DESC, symbol) = 1),
        p AS (
            SELECT settlement_date, CAST(day AS DATE) AS visible_from FROM (
                SELECT settlement_date,
                       unnest(generate_series(CAST(settlement_date AS TIMESTAMP) + INTERVAL 1 DAY,
                                              CAST(settlement_date AS TIMESTAMP) + INTERVAL 31 DAY,
                                              INTERVAL 1 DAY)) AS day
                FROM (SELECT DISTINCT settlement_date FROM f0))
            WHERE isodow(day) <= 5 AND CAST(day AS DATE) NOT IN ({_CLOSED})
            QUALIFY row_number() OVER (PARTITION BY settlement_date ORDER BY day) = {FINRA_VISIBLE_DAY}),
        f AS (SELECT f0.*, p.visible_from FROM f0 JOIN p USING (settlement_date)),
        i AS (
            SELECT ticker, session_date, fee_rate, rebate_rate, available, fetched_at, run_id
            FROM ibkr_shortable WHERE ticker IS NOT NULL AND session_date IS NOT NULL
            QUALIFY row_number() OVER (PARTITION BY ticker, session_date
                                       ORDER BY snapshot_at DESC, fetched_at DESC, (symbol = ticker) DESC,
                                                symbol) = 1),
        k AS (SELECT ticker, session_date FROM i UNION SELECT ticker, visible_from FROM f)
        SELECT k.ticker, k.session_date, f.settlement_date AS market_date,
               CAST(f.current_short AS DOUBLE) AS short_interest, CAST(NULL AS DOUBLE) AS si_float,
               CAST(NULL AS DOUBLE) AS total_float, CAST(f.days_to_cover AS DOUBLE) AS days_to_cover,
               CAST(i.fee_rate AS DOUBLE) AS fee_rate, CAST(i.rebate_rate AS DOUBLE) AS rebate_rate,
               CAST(i.available AS DOUBLE) AS short_shares_available, CAST(NULL AS JSON) AS payload,
               concat_ws('+', CASE WHEN f.ticker IS NOT NULL THEN 'finra/short_interest' END,
                         CASE WHEN i.ticker IS NOT NULL THEN 'ibkr/shortable' END) AS source,
               CAST(list_max([f.fetched_at, i.fetched_at]) AS DOUBLE) AS fetched_at,
               coalesce(i.run_id, f.run_id) AS run_id, CAST(NULL AS DOUBLE) AS run_at
        FROM k
        ASOF LEFT JOIN f ON f.ticker = k.ticker AND k.session_date >= f.visible_from
        LEFT JOIN i ON i.ticker = k.ticker AND i.session_date = k.session_date""",
}


def _washingtons_birthday(year: int) -> date:
    first = date(year, 2, 1)
    return first + timedelta(days=(7 - first.weekday()) % 7 + 14)       # the third Monday of February


def filing_deadline(period: date) -> date:
    """45 days after the period end, moved to the next business day: past a weekend, and past Washington's Birthday,
    the one federal holiday such a move can reach (the deadlines fall on 14-15 February, 15 May, 14 August and
    14 November)."""
    d = period + timedelta(days=DEADLINE_DAYS)
    while d.weekday() >= 5 or d == _washingtons_birthday(d.year):
        d += timedelta(days=1)
    return d


def active_accessions(rows) -> list[str]:
    """The amendment rule over ``rows`` (accession, cik, period, ..., is_amendment, amendment_type), sorted by filer,
    period and filed order: the accessions whose holdings count. A ``NEW HOLDINGS`` report adds whatever its form
    says (adding to an empty set is starting it)."""
    out: list[str] = []
    key, active = None, []
    for acc, cik, period, *_order, is_amendment, kind in rows:
        if (cik, period) != key:
            out += active
            key, active = (cik, period), []
        if kind == "NEW HOLDINGS":
            active.append(acc)
        else:
            active = [acc]
    return out + active


def _repeated(con: duckdb.DuckDBPyConnection, files, rows, active: list[str]) -> set[str]:
    """The accessions of ``active`` left out because another report of the filer's quarter holds their lines again
    (module doc, #2957, #3327). ``rows`` as in ``active_accessions``. ``_given(accession, kind)`` (TEMP): the kinds of line
    of a report that counts which a later one gives again, where too much of the first stands in no later one to leave it
    out: its shares, beside options or principal of its own."""
    _empty(con, "_given", [("accession", "TEXT"), ("kind", "TEXT")])
    of = {r[0]: r[1:3] for r in rows}
    sets: dict[tuple, list[str]] = {}
    for acc in active:
        sets.setdefault(of[acc], []).append(acc)
    pairs = [{"old": a, "new": b} for s in sets.values() for i, b in enumerate(s) for a in s[:i]]
    if not pairs or not files:
        return set()
    common.temp_rows(con, "_twice", [("old", "TEXT"), ("new", "TEXT")], pairs)
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _twice_line AS
        SELECT accession, upper(cusip) AS cusip, shares,
               {sec13f_extras.LINE_KIND} AS kind, count(*) AS n,
               sum(value_usd) AS usd
        FROM {common.files_sql(files)} WHERE accession IN (SELECT old FROM _twice UNION SELECT new FROM _twice)
        GROUP BY ALL""")
    con.execute("""CREATE OR REPLACE TEMP TABLE _twice_name AS
        SELECT accession, kind, cusip, coalesce(sum(usd), 0) AS usd FROM _twice_line GROUP BY ALL""")
    # A kind of line stands again with more than half of the names and of the value of each, the shares at nearly the same
    # total; they must. A total equal to the dollar is the same money, whichever names it was written beside (GFS Advisors
    # 2026 Q2), and then MIN_NAMES names in both are enough (GFS Advisors 2026 Q1: 62 CUSIPs of 159 and 160).
    again, part = set(), {}                                         # part: (old, new) -> the kinds given again
    for old, new, kinds, rest in con.execute(f"""
        WITH s AS (SELECT accession, kind, count(*) AS names, sum(usd) AS usd FROM _twice_name GROUP BY ALL),
             c AS (SELECT t.old, t.new, o.kind, count(*) AS names, sum(o.usd) AS old_usd, sum(w.usd) AS new_usd
                   FROM _twice t JOIN _twice_name o ON o.accession = t.old
                   JOIN _twice_name w ON w.accession = t.new AND w.cusip = o.cusip AND w.kind = o.kind GROUP BY ALL),
             k AS (SELECT t.old, t.new, o.kind, coalesce({_near("w.usd", "o.usd", SAME)}, false) AS alike,
                          o.kind = 'SH/' AND least(o.names, w.names) >= {MIN_NAMES} AS long, o.usd,
                          coalesce((o.usd = w.usd AND o.usd > 0
                                    AND (c.names >= {MIN_NAMES} OR c.names > {REPEATED!r} * greatest(o.names, w.names)))
                                   OR (c.names > {REPEATED!r} * greatest(o.names, w.names)
                                       AND c.old_usd > {REPEATED!r} * o.usd AND c.new_usd > {REPEATED!r} * w.usd
                                       AND (o.kind <> 'SH/' OR greatest(o.usd, w.usd)
                                                               < {SAME!r} * least(o.usd, w.usd))), false) AS again
                   FROM _twice t JOIN s o ON o.accession = t.old
                   LEFT JOIN s w ON w.accession = t.new AND w.kind = o.kind
                   LEFT JOIN c ON c.old = t.old AND c.new = t.new AND c.kind = o.kind)
        SELECT old, new, coalesce(list(kind ORDER BY kind) FILTER (WHERE again AND alike), []),
               coalesce(sum(usd) FILTER (WHERE NOT again), 0) > {ASIDE!r} * sum(usd) FROM k GROUP BY ALL
        HAVING bool_or(long AND again)""").fetchall():
        if rest:
            part[old, new] = kinds
        else:
            again.add((old, new))
    # Line by line (#2957): most of the old report's lines stand in the new one, or all of the new one's in the old one.
    # A line the old report writes twice stands again when the new one writes it once (Price Capital, 2020 Q1), but not the
    # other way round. The same lines at other values are a correction.
    inside = {}                                                     # (old, new) -> the two are equal
    for old, new, most, whole, equal in con.execute(f"""
        WITH n AS (SELECT accession, sum(n) AS n, sum(usd) AS usd FROM _twice_line GROUP BY ALL),
             b AS (SELECT t.old, t.new, sum(o.n) AS again, sum(least(o.n, w.n)) AS both FROM _twice t
                   JOIN _twice_line o ON o.accession = t.old
                   JOIN _twice_line w ON w.accession = t.new AND w.cusip = o.cusip AND w.shares = o.shares
                                     AND w.kind = o.kind GROUP BY ALL)
        SELECT b.old, b.new, b.again > {REPEATED!r} * od.n,
               b.both = nw.n AND (b.both < od.n OR nw.usd IS NOT DISTINCT FROM od.usd), b.both = od.n
        FROM b JOIN n od ON od.accession = b.old JOIN n nw ON nw.accession = b.new""").fetchall():
        if most:
            again.add((old, new))
        if whole:
            inside[old, new] = equal
    shared = {(old, new): whole for old, new, whole in con.execute("""
        SELECT t.old, t.new, count(*) = count(o.cusip) FROM _twice t JOIN _twice_name w ON w.accession = t.new
        LEFT JOIN _twice_name o ON o.accession = t.old AND o.cusip = w.cusip AND o.kind = w.kind
        GROUP BY ALL HAVING count(o.cusip) > 0""").fetchall()}        # a name in common -> every name of the new one
    out: set[str] = set()
    for reports in sets.values():
        kept: list[str] = []
        replaced: set[str] = set()
        for i, new in enumerate(reports):
            # an earlier report filed once more, after another had replaced it: the newest word, it replaces that one
            back = (any(inside.get((old, new)) for old in replaced) and any((old, new) in again for old in kept)
                    and not any((old, new) in inside for old in kept))
            # nothing new: its lines stood in an earlier report, and no name of them went with that one
            if not back and any((old, new) in inside for old in reports[:i]) and any(
                    shared.get((old, new)) for old in kept):
                out.add(new)
                continue
            replaced |= {old for old in kept if (old, new) in again}
            out |= replaced
            kept = [old for old in kept if old not in out] + [new]
        # An addition whose names stand in nothing that counts: the report that gave it again went for one without it
        # (UBS O'Connor, 2021 Q2).
        for acc in reversed(reports):
            if acc in out and not any((acc, k) in shared or (k, acc) in shared for k in kept):
                out.discard(acc)
                kept.append(acc)
    given = {(old, kind) for (old, new), kinds in part.items() if not {old, new} & out for kind in kinds}
    if given:
        con.executemany("INSERT INTO _given VALUES (?, ?)", sorted(given))
    return out


def _closed(con: duckdb.DuckDBPyConnection) -> None:
    """``_closed(period, data_set, data_set_seen, closed)`` (TEMP) for every period of ``_deadline``: the SEC data set
    whose filing window holds the period's deadline, the day it was first listed, and whether the period is closed
    (#732). With no listing read yet (``sec13f_data_sets`` absent or empty) ``closed`` is NULL: unknown, not open."""
    have = {r[0] for r in con.execute("SELECT table_name FROM duckdb_tables() "
                                      "WHERE database_name = current_database()").fetchall()}
    _empty(con, "_sets", sec13f_listing.SCHEMA)
    if sec13f_listing.TABLE in have:
        con.execute(f"INSERT INTO _sets SELECT * FROM {sec13f_listing.TABLE}")
    known, oldest = con.execute("SELECT count(*) > 0, min(first_day) FROM _sets").fetchone()
    # A deadline before the oldest set the page lists is closed by age: the SEC publishes no set that far back.
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _closed AS
        SELECT d.period, min(s.name) AS data_set, min(s.first_seen) AS data_set_seen,
               CASE WHEN {bool(known)} THEN count(s.name) > 0 OR d.deadline < ? END AS closed
        FROM _deadline d LEFT JOIN _sets s ON d.deadline BETWEEN s.first_day AND s.last_day
        GROUP BY d.period, d.deadline""", [oldest])


def _empty(con: duckdb.DuckDBPyConnection, name: str, schema: list[tuple[str, str]]) -> None:
    common.temp_rows(con, name, schema, [])


def _periods_of(con: duckdb.DuckDBPyConnection, table: str) -> list:
    return [r[0] for r in con.execute(f"SELECT DISTINCT period FROM {table} ORDER BY period").fetchall()]


def _factor_sql() -> str:
    """A filer-quarter's ``value_factor`` from its median ratio to the consensus prices: one or two steps of 1,000 up
    or down when the ratio lies inside ``SCALE_BAND`` around that step and rests on ``MIN_NAMES`` names, else 1. A step
    of ``DOWN_STEPS`` needs the lines to agree with each other too (``together``: the part of them near that median)."""
    lo, hi = SCALE_BAND
    arms = []
    for step in SCALE_STEPS:
        arms.append(f"WHEN names >= {MIN_NAMES} AND ratio > {lo * 1000.0 / step!r} AND ratio < {hi * 1000.0 / step!r} "
                    f"THEN {step!r}")
        arms.append(f"WHEN names >= {MIN_NAMES} AND ratio > {step / (hi * 1000.0)!r} "
                    f"AND ratio < {step / (lo * 1000.0)!r} THEN {1.0 / step!r}")
    for step in DOWN_STEPS:
        arms.append(f"WHEN names >= {MIN_NAMES} AND ratio > {step / (hi * 1000.0)!r} "
                    f"AND ratio < {step / (lo * 1000.0)!r} AND together > {REPEATED!r} THEN {1.0 / step!r}")
    return "CASE " + " ".join(arms) + " ELSE 1.0 END"


def _pad_cusips(con: duckdb.DuckDBPyConnection, table: str = "_long") -> None:
    """#937: an all-digit CUSIP of eight characters that lost its leading zero (``37833100``, AAPL's ``037833100``)
    gets it back when the zero makes its check digit right; any other short CUSIP stays as filed, unmapped."""
    short = [r[0] for r in con.execute(f"SELECT DISTINCT cusip FROM {table} "
                                       "WHERE regexp_full_match(cusip, '[0-9]{8}')").fetchall()]
    fixed = [c for c in short if luhn_digit(("0" + c)[:8]) == int(c[-1])]
    if fixed:
        con.execute(f"UPDATE {table} SET cusip = '0' || cusip WHERE cusip IN (SELECT unnest(?::TEXT[]))", (fixed,))


def _root_word(name: str | None) -> str | None:
    """A filer name's first word that names the firm (``BLACKROCK`` of "BlackRock Advisors LLC")."""
    words = [w for w in re.findall(r"[A-Z0-9]+", (name or "").upper()) if w not in FAMILY_STOP]
    return words[0] if words else None


def family_roots(edges, books: dict[str, float], names: dict[str, str] | None = None) -> dict[str, str]:
    """``{cik: family root cik}`` for every filer of a family of two or more (#925; avo, 16 Nov 2026, Q17 A, and
    21 Nov 2026), from two sources:

    - The 13F's included managers. ``edges`` are ``(manager cik, filer cik, manager name, filer name)``, a filer
      naming the manager in its List of Other Included Managers. A pair counts only when both names start with the
      same firm word, because a filer also lists sub-advisers of other firms. A manager named by several filers joins
      the largest (``books``, its largest quarter's value); the links are followed to the top (at most
      ``FAMILY_HOPS``), and a link that would close a cycle is not taken.
    - ``names`` (``{cik: filer name}``, every filer the store holds): filers whose firm word is one of
      ``FAMILY_FIRMS`` are one family, whether a filing names the other or not, and any family the included managers
      already built around one of them joins it. This is what the first source cannot see: two *sibling* filers of
      one firm name each other nowhere (Vanguard's two 2026 CIKs, #925).

    A family's root is its largest filer by ``books`` (ties by cik), so the holder the metrics key on is the firm's
    own largest filer and not whichever small entity a filing happened to name.
    """
    parent: dict[str, str] = {}

    def top(cik: str) -> str:
        for _ in range(FAMILY_HOPS):
            if cik not in parent:
                break
            cik = parent[cik]
        return cik
    for child, par, child_name, par_name in sorted(edges, key=lambda e: (-books.get(e[1], 0.0), e[1], e[0])):
        if child and par and child != par and child not in parent and top(par) != child:
            word = _root_word(child_name)
            if word and word == _root_word(par_name):
                parent[child] = par
    by_root: dict[str, set[str]] = {}
    for cik in parent:
        by_root.setdefault(top(cik), set()).add(cik)
    families: list[set[str]] = [members | {root} for root, members in by_root.items()]
    by_firm: dict[str, set[str]] = {}
    for cik, name in sorted((names or {}).items()):
        word = _root_word(name)
        if word in FAMILY_FIRMS:
            by_firm.setdefault(word, set()).add(cik)
    for firm in sorted(by_firm):
        joined = set(by_firm[firm])
        touching = [f for f in families if f & joined]
        families = [f for f in families if not f & joined] + [joined.union(*touching)]
    out: dict[str, str] = {}
    for family in families:
        if len(family) > 1:
            root = min(family, key=lambda c: (-books.get(c, 0.0), c))
            out.update({cik: root for cik in family})
    return out


def _families(con: duckdb.DuckDBPyConnection) -> int:
    """``_family(cik, family_cik)`` (TEMP) from the managers Parquet (``sec/13f``'s ``managers``, the ``included``
    list) and the filer names (``FAMILY_FIRMS``), named by ``family_roots``. The number of filers in a family.

    Without the managers Parquet only the firm words are left, so a family of sibling filers is still built."""
    files = [f for _, f in sec13f.partitions(sec13f.DATASET.parquet_dir() / "managers", "day")]
    names = {c: n for c, n in con.execute(
        f"SELECT ltrim(cik, '0'), arg_max(filer_name, filed) FROM {sec13f.TABLE} "
        f"WHERE cik IS NOT NULL AND filer_name IS NOT NULL GROUP BY 1").fetchall()}
    edges = []
    if files:
        # The filer's own name where the store holds one, else the name the manager list writes.
        edges = [(child, par, names.get(child, name), names.get(par)) for child, par, name in con.execute(
            f"""SELECT DISTINCT ltrim(manager_cik, '0'), ltrim(cik, '0'), name FROM {common.files_sql(files)}
                WHERE kind = 'included' AND manager_cik IS NOT NULL AND cik IS NOT NULL""").fetchall()]
    books = {c: v for c, v in con.execute(
        "SELECT ltrim(cik, '0'), max(value) FROM sec13f_filer_period GROUP BY 1").fetchall()}
    roots = family_roots(edges, books, names)
    common.temp_rows(con, "_family", FAMILY, [{"cik": c, "family_cik": r} for c, r in roots.items()])
    return len(roots)


def _consensus_guard(con: duckdb.DuckDBPyConnection) -> None:
    """A CUSIP's consensus price for a quarter that lies 300-3,000 times above or below BOTH quarters beside it (each
    within ``NEIGHBOUR_DAYS``) is moved back by 1,000; the moves are kept in ``_pxfix``. Both sides must agree, so a
    clean quarter next to a broken one is never moved, and the first and newest quarters are never moved.

    #780, 2022 Q3: filers could already write dollars while their filings, made before 2023-01-03, were still read
    in thousands; where most holders of a name did, the median price was 1,000 times too high, and a filer who wrote
    thousands as ruled (Sanders Capital) looked 1,000 times too low and was rescaled to $36T."""
    lo, hi = SCALE_BAND
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _pxfix AS
        WITH n AS (
            SELECT cusip, period, px,
                   CASE WHEN period - lag(period) OVER w <= {NEIGHBOUR_DAYS} THEN lag(px) OVER w END AS before,
                   CASE WHEN lead(period) OVER w - period <= {NEIGHBOUR_DAYS} THEN lead(px) OVER w END AS after
            FROM _px WINDOW w AS (PARTITION BY cusip ORDER BY period)),
        r AS (SELECT cusip, period, px, px / before AS rb, px / after AS ra FROM n
              WHERE before > 0 AND after > 0)
        SELECT cusip, period, px AS old_px,
               CASE WHEN rb > {1 / hi!r} THEN px / 1000.0 ELSE px * 1000.0 END AS px
        FROM r
        WHERE (rb > {1 / hi!r} AND rb < {1 / lo!r} AND ra > {1 / hi!r} AND ra < {1 / lo!r})
           OR (rb > {lo!r} AND rb < {hi!r} AND ra > {lo!r} AND ra < {hi!r})""")
    con.execute("UPDATE _px SET px = f.px FROM _pxfix f WHERE _px.cusip = f.cusip AND _px.period = f.period")


# A quarter's (``?``) mapped long-equity value per ticker and filer, its ``family`` (``_family``, its own cik where
# it is in none) and each filer's investor types (``_tag``) plus ``all``: the portfolio ``sec13f_type_holdings`` and
# ``sec13f_type_sector`` split (#760, #788). The two views count families, not filers (#925, avo 21 Nov 2026).
_TYPE_POS = f"""pos AS MATERIALIZED (SELECT m.ticker, h.period, h.cik,
                        coalesce(fm.family_cik, ltrim(h.cik, '0')) AS family, sum(h.value) AS value
                 FROM _held h JOIN sec13f_cusip_map m ON m.cusip = h.cusip AND m.period = h.period
                 LEFT JOIN _family fm ON fm.cik = ltrim(h.cik, '0')
                 WHERE h.period = ? AND m.ticker IS NOT NULL GROUP BY ALL HAVING sum(h.value) > 0),
         tg AS (SELECT cik, tag FROM _tag UNION ALL SELECT DISTINCT cik, '{ALL_TYPE}' FROM pos)"""
# Each ``_pairs`` row with whether the filer has a holdings report in the quarter (``reported``, ``omitted``) and in
# the quarter before (``reported_before``; a successor counts as its predecessor's report there), ``split_ratio``,
# what turns a share count of the quarter before into the quarter's basis (``_split``; 1 where a factor is missing),
# and ``prev_adj``, the shares of the quarter before on that basis.
_PAIRS = f"""
    SELECT p.*, c.cik IS NOT NULL AS reported, c.omitted, cp.cik IS NOT NULL AS reported_before,
           coalesce(CASE WHEN sn.security_id = sp.security_id THEN sn.factor / sp.factor END, 1) AS split_ratio,
           p.prev_s * coalesce(CASE WHEN sn.security_id = sp.security_id THEN sn.factor / sp.factor END, 1)
               AS prev_adj
    FROM _pairs p LEFT JOIN _conf c ON c.cik = p.cik AND c.period = p.period
    LEFT JOIN (SELECT cik, period FROM _conf UNION SELECT DISTINCT successor, {PREV} FROM _succ p) cp
           ON cp.cik = p.cik AND cp.period = {PREV}
    LEFT JOIN _split sn ON sn.ticker = p.ticker AND sn.period = p.period
    LEFT JOIN _split sp ON sp.ticker = p.ticker AND sp.period = {PREV}"""


def _near(a: str, b: str, room: float) -> str:
    return f"{a} BETWEEN {b} / {room!r} AND {b} * {room!r}"


def _successions(con: duckdb.DuckDBPyConnection) -> None:
    """``_succ`` (TEMP): ``predecessor`` and ``successor`` (13F CIKs, as filed) and the ``period`` the successor
    took over its reporting, from UW's newest succession snapshot (frozen since F31, ``uw_frozen``; #775).

    A pair counts only when the filings say the same: the predecessor has a holdings report in the quarter before
    and none in ``period``, and the successor has one in ``period``. A succession whose date does not line up with
    the stop stays a stop, so a real exit and a mis-dated hand-over are never merged silently (#776). Without the
    table (UW not read yet) the set is empty and every stop stays a stop."""
    _empty(con, "_succ", [("predecessor", "TEXT"), ("successor", "TEXT"), ("period", "DATE")])
    table = uw_frozen.SUCCESSION_TABLE
    if not common.has_table(con, table):
        return
    con.execute(f"""INSERT INTO _succ
        WITH u AS (
            SELECT DISTINCT ltrim(predecessor_cik, '0') AS pre, ltrim(successor_cik, '0') AS suc,
                   {common.quarter_end('effective_report_date')} AS period
            FROM {table} WHERE snapshot_date = (SELECT max(snapshot_date) FROM {table})
              AND predecessor_cik IS NOT NULL AND successor_cik IS NOT NULL AND effective_report_date IS NOT NULL),
        k AS (SELECT DISTINCT cik, ltrim(cik, '0') AS bare, period FROM _conf)
        SELECT DISTINCT kp.cik, ks.cik, u.period
        FROM u
        JOIN k kp ON kp.bare = u.pre AND kp.period = CAST(date_trunc('quarter', u.period) - INTERVAL 1 DAY AS DATE)
        JOIN k ks ON ks.bare = u.suc AND ks.period = u.period
        WHERE NOT EXISTS (SELECT 1 FROM k WHERE k.bare = u.pre AND k.period = u.period)""")


def _newly_reportable(con: duckdb.DuckDBPyConnection) -> None:
    """``_reportable(ticker, period)`` (TEMP): the tickers whose share became reportable on Form 13F in the quarter
    (module doc, #2664), or stopped being it (#2849). Empty without the 13(f) list; a quarter is judged only when the
    list of the quarter before is held, so the first list marks nothing. Reads ``_flow`` and ``_tot``."""
    _empty(con, "_reportable", [("ticker", "TEXT"), ("period", "DATE")])
    if not sec13f_list.parquet_path().exists():
        return
    before = "CAST(date_trunc('quarter', {}) - INTERVAL 1 DAY AS DATE)"
    con.execute(f"""INSERT INTO _reportable
        WITH l AS MATERIALIZED (
                 SELECT DISTINCT cusip, last_day(make_date(CAST(left(quarter, 4) AS INTEGER),
                                                           3 * CAST(right(quarter, 1) AS INTEGER), 1)) AS period
                 FROM read_parquet({base.sql_path(sec13f_list.parquet_path())})),
             n AS (SELECT cusip, period, {before.format('period')} AS prev FROM l
                   WHERE {before.format('period')} IN (SELECT period FROM l)
                     AND (cusip, {before.format('period')}) NOT IN (SELECT (cusip, period) FROM l))
        SELECT DISTINCT m.ticker, m.period
        FROM n JOIN sec13f_cusip_map m ON m.cusip = n.cusip AND m.period = n.period
        LEFT JOIN sec13f_cusip_map a ON a.cusip = n.cusip AND a.period = n.prev
        JOIN sec13f_cusip_map b ON b.cusip = n.cusip AND b.period = {before.format('n.prev')}
                               AND b.holders >= {REPORTABLE_HOLDERS}
        JOIN _tot t ON t.ticker = m.ticker AND t.period = m.period
        JOIN _flow fl ON fl.ticker = m.ticker AND fl.period = m.period AND fl.buy >= {REPORTABLE_BUY} * t.shares
        WHERE m.holders >= {REPORTABLE_GROWTH} * coalesce(a.holders, 0)
          -- off the list for one quarter only: the holders of the quarter before it prove the share (#2849)
          AND (a.holders >= {REPORTABLE_HOLDERS} OR (n.cusip, {before.format('n.prev')}) IN (SELECT (cusip, period) FROM l))
          AND NOT EXISTS (SELECT 1 FROM sec13f_cusip_map o JOIN l ON l.cusip = o.cusip AND l.period = o.period
                          WHERE o.ticker = m.ticker AND o.period = n.prev AND o.map_source <> '{MOVED}')
        UNION
        SELECT DISTINCT a.ticker, g.period
        FROM (SELECT cusip, period AS prev, last_day(period + INTERVAL 3 MONTH) AS period FROM l) g
        JOIN sec13f_cusip_map a ON a.cusip = g.cusip AND a.period = g.prev AND a.ticker IS NOT NULL
        LEFT JOIN sec13f_cusip_map m ON m.cusip = g.cusip AND m.period = g.period
        LEFT JOIN _tot t ON t.ticker = a.ticker AND t.period = g.period
        JOIN _flow fl ON fl.ticker = a.ticker AND fl.period = g.period
                     AND fl.sell >= {REPORTABLE_BUY} * (fl.sell + coalesce(t.shares, 0))
        WHERE g.period IN (SELECT period FROM l) AND (g.cusip, g.period) NOT IN (SELECT (cusip, period) FROM l)
          AND a.holders >= {REPORTABLE_GROWTH} * greatest(coalesce(m.holders, 0), 1)
          AND ((a.ticker, g.cusip) IN (SELECT (ticker, cusip) FROM _sp_security WHERE cusip IS NOT NULL)
               OR EXISTS (SELECT 1 FROM l r WHERE r.cusip = g.cusip AND r.period > g.period))
          AND NOT EXISTS (SELECT 1 FROM sec13f_cusip_map o JOIN l ON l.cusip = o.cusip AND l.period = o.period
                          WHERE o.ticker = a.ticker AND o.period = g.period AND o.map_source <> '{MOVED}')""")


def _one_per_key(con: duckdb.DuckDBPyConnection) -> None:
    """#2273 item 1: a second map row for a CUSIP doubles every holding of it in every table after the map."""
    dup = con.execute("SELECT count(*), min(cusip), arg_min(period, cusip) FROM (SELECT cusip, period FROM sec13f_cusip_map "
                      "GROUP BY ALL HAVING count(*) > 1)").fetchone()
    if dup[0]:
        raise base.SourceError(f"sec13f_cusip_map holds {dup[0]} (cusip, period) twice, e.g. {dup[1]} {dup[2]}")


def _by_period(con: duckdb.DuckDBPyConnection, periods: list, table: str, select: str,
               schema: list[tuple[str, str]] | None = None) -> None:
    """``table`` filled by ``select`` (its one ``?`` the period) one quarter at a time, as a TEMP table of ``schema``
    when one is given (else it exists already). Every caller groups or joins by period, so the rows are the same as
    one statement over all quarters; what is not, is the memory: a median's or a DISTINCT's state and a join's build
    side sit partly outside DuckDB's memory_limit, and over every quarter at once the whole build of queue #242 was
    OOM-killed at 7.2 GiB under a 5 GB limit (10 Nov 2026, in the CUSIP map after ``sec13f_filer_period``)."""
    if schema is not None:
        _empty(con, table, schema)
    for p in periods:
        con.execute(f"INSERT INTO {table} {select}", [p] * select.count("?"))


def shift(quarter: date, n: int) -> date:
    """The calendar quarter end ``n`` quarters after ``quarter`` (before it for a negative ``n``)."""
    m = quarter.year * 12 + quarter.month + 3 * n                    # the month after the quarter, counted from 0
    return date(m // 12, m % 12 + 1, 1) - timedelta(days=1)


def _files_for(con: duckdb.DuckDBPyConnection, files, read) -> list:
    """The holdings partitions (``day=<index day>``) that hold a filing of a quarter in ``read``; all of them for
    ``read`` None."""
    if read is None:
        return list(files)
    days = {r[0] for r in con.execute(f"SELECT DISTINCT index_day FROM {sec13f.TABLE} WHERE {QE} IN "
                                      f"(SELECT unnest(?::DATE[]))", [sorted(read)]).fetchall()}
    return [f for f in files if f.parent.name.startswith("day=") and date.fromisoformat(f.parent.name[4:]) in days]


def _merge(con: duckdb.DuckDBPyConnection, table: str, keep: list) -> None:
    """``table`` with its rows of the quarters in ``keep`` as just derived and every other quarter's as the live file
    has them (``_was_<table>``, dropped after)."""
    con.execute(f"DELETE FROM {table} WHERE period NOT IN (SELECT unnest(?::DATE[]))", [keep])
    con.execute(f"INSERT INTO {table} SELECT * FROM _was_{table} WHERE period NOT IN (SELECT unnest(?::DATE[]))",
                [keep])
    con.execute(f"DROP TABLE _was_{table}")


def _store_families(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(f"DROP TABLE IF EXISTS {FAMILY_TABLE}")
    common.create_table(con, FAMILY_TABLE, FAMILY, "SELECT * FROM _family")


def _spine(con: duckdb.DuckDBPyConnection, found: list) -> bool:
    """``_sp_security``, ``_sp_hist``, ``_sp_tic``, ``_sp_sp500`` and ``_sp_sector`` (TEMP) from the live spine,
    attached read-only and detached again; empty, and a ``spine_missing`` issue, without one."""
    _empty(con, "_sp_security", [("ticker", "TEXT"), ("gvkey", "TEXT"), ("iid", "TEXT"), ("cusip", "TEXT")])
    _empty(con, "_sp_sector", [("ticker", "TEXT"), ("sector", "TEXT")])
    _empty(con, "_sp_hist", [("ticker", "TEXT"), ("cusip", "TEXT"), ("valid_from", "DATE"), ("valid_to", "DATE")])
    _empty(con, "_sp_tic", [("gvkey", "TEXT"), ("iid", "TEXT"), ("tic", "TEXT"), ("valid_from", "DATE"),
                            ("valid_to", "DATE")])
    _empty(con, "_sp_sp500", [("ticker", "TEXT")])
    _empty(con, "_sp_tickers", [("ticker", "TEXT")])
    _empty(con, "_sp_issuer", [("cik", "TEXT"), ("ticker", "TEXT"), ("sic", "TEXT"), ("sector", "TEXT")])
    path = serving.live_path(SPINE)
    if not path.exists():
        found.append(("spine_missing", SPINE, ISSUE_KINDS["spine_missing"]))
        return False
    con.execute(f"ATTACH {base.sql_path(path)} AS spine_src (READ_ONLY)")
    try:
        have = {r[0] for r in con.execute(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = 'spine_src'").fetchall()}
        if "security" not in have:
            found.append(("spine_missing", SPINE, "the live spine.duckdb has no security table"))
            return False
        con.execute("INSERT INTO _sp_security SELECT ticker, gvkey, iid, upper(cusip) FROM spine_src.security")
        if common.count(con, "duckdb_columns()", "database_name = 'spine_src' AND table_name = 'etf' "
                                                  "AND column_name = 'cusip'"):
            # #1436: an ETF's own CUSIP (spine 11, #1451) names its 13F lines as a stock's names them; it has no
            # Compustat link, so the owner guard of ``_m_cur`` does not apply to it
            con.execute("INSERT INTO _sp_security SELECT ticker, NULL, NULL, upper(cusip) FROM spine_src.etf "
                        "WHERE cusip IS NOT NULL")
        # every ticker the spine lists today, an ETF with no CUSIP too (561 on 17 Dec 2026): the dated symbol's guard
        con.execute("INSERT INTO _sp_tickers SELECT ticker FROM _sp_security WHERE ticker IS NOT NULL")
        if "etf" in have:
            con.execute("INSERT INTO _sp_tickers SELECT ticker FROM spine_src.etf WHERE ticker IS NOT NULL")
        if common.count(con, "duckdb_columns()", "database_name = 'spine_src' AND table_name = 'security' "
                                                  "AND column_name = 'sector'"):
            con.execute("INSERT INTO _sp_sector SELECT ticker, min(sector) FROM spine_src.security "
                        "WHERE ticker IS NOT NULL AND sector IS NOT NULL GROUP BY ticker")
        if common.count(con, "duckdb_columns()", "database_name = 'spine_src' AND table_name = 'security' "
                                                  "AND column_name IN ('cik', 'sic', 'sector')") == 3:
            # #1653: an issuer's CIK, SIC and sector, for the public-company and biotech labels of a 13F filer
            con.execute("INSERT INTO _sp_issuer SELECT ltrim(cik, '0'), ticker, sic, sector FROM spine_src.security "
                        "WHERE ticker IS NOT NULL")
        if "security_history" in have:
            con.execute("INSERT INTO _sp_hist SELECT ticker, upper(value), valid_from, valid_to "
                        "FROM spine_src.security_history "
                        "WHERE field = 'cusip' AND ticker IS NOT NULL AND value IS NOT NULL")
            # #1562: every security's dated Compustat symbol, a delisted one's (ticker NULL) included, by
            # ``ticker_history``'s noise rule and spelled as ``compustat_ticker`` spells it (BRK.B -> BRK-B)
            con.execute("INSERT INTO _sp_tic SELECT gvkey, iid, upper(replace(trim(value), '.', '-')), valid_from, "
                        "valid_to FROM spine_src.security_history "
                        "WHERE field = 'tic' AND source = ? AND gvkey IS NOT NULL AND trim(value) <> '' "
                        "AND NOT regexp_matches(trim(value), ?) AND NOT regexp_matches(coalesce(iid, ''), ?)",
                        [HIST, ticker_history._NOISE.pattern, ticker_history._NOISE_IID.pattern])
        if "index_membership" in have:
            con.execute(f"INSERT INTO _sp_sp500 SELECT DISTINCT ticker FROM spine_src.index_membership "
                        f"WHERE index_slug = '{SP500}' AND source = '{FUNDS}' AND valid_to IS NULL "
                        f"AND ticker IS NOT NULL")
        return True
    finally:
        con.execute("DETACH spine_src")


def _splits(con: duckdb.DuckDBPyConnection) -> None:
    """``_split(ticker, period, security_id, factor)`` (TEMP): per ticker and quarter of ``_pos``, the live prices
    store's ``split_factor`` at the quarter end (shares of that day ÷ factor = today's basis), attached read-only and detached
    again. The ticker's security is the one ``rcdata.read.security_ids`` gives (its current symbol, the newer bar on
    a tie; a 13F ticker is today's name, so a reused symbol stays today's company), else the one the symbol named at
    the quarter end (``security_symbol``'s ``valid_from``/``valid_to``), else the one security the symbol ever named:
    a renamed ticker's old symbol has no current row and kept factor 1, a phantom flow (#2273 item 18: AMZE). The
    board reads current symbols only (``read.security_ids``), so it shows no flow for such a symbol. The factor is the one ``rcdata.read.bars`` joins (``adj_factor``, ASOF on ``valid_to``). Empty without a
    live prices file: every flow then stays as filed."""
    _empty(con, "_split", [("ticker", "TEXT"), ("period", "DATE"), ("security_id", "TEXT"), ("factor", "DOUBLE")])
    path = serving.live_path(PRICES)
    if not path.exists():
        return
    con.execute(f"ATTACH {base.sql_path(path)} AS prices_src (READ_ONLY)")
    try:
        have = {r[0] for r in con.execute(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = 'prices_src'").fetchall()}
        if not {"security_symbol", "adj_factor", "price_bar_daily"} <= have:
            return
        con.execute("""INSERT INTO _split
            WITH k AS (SELECT DISTINCT ticker, period FROM _pos),
                 c AS (SELECT symbol, security_id, valid_from, valid_to FROM prices_src.security_symbol
                       WHERE symbol IN (SELECT ticker FROM k)),
                 b AS (SELECT security_id, max(session_date) AS last FROM prices_src.price_bar_daily
                       WHERE security_id IN (SELECT security_id FROM c) GROUP BY ALL),
                 one AS (SELECT symbol FROM c GROUP BY 1 HAVING count(DISTINCT security_id) = 1),
                 r AS (SELECT k.ticker, k.period, c.security_id,
                              CASE WHEN c.valid_to IS NULL THEN 0
                                   WHEN (c.valid_from IS NULL OR c.valid_from <= k.period) AND k.period < c.valid_to
                                   THEN 1 WHEN c.symbol IN (SELECT symbol FROM one) THEN 2 END AS step
                       FROM k JOIN c ON c.symbol = k.ticker),
                 q AS (SELECT r.ticker, r.period, r.security_id FROM r LEFT JOIN b USING (security_id)
                       WHERE r.step IS NOT NULL
                       QUALIFY row_number() OVER (PARTITION BY r.ticker, r.period
                                                  ORDER BY r.step, b.last DESC NULLS LAST, r.security_id) = 1)
            SELECT q.ticker, q.period, q.security_id, coalesce(a.split_factor, 1) FROM q
            ASOF LEFT JOIN prices_src.adj_factor a ON a.security_id = q.security_id AND q.period < a.valid_to""")
    finally:
        con.execute("DETACH prices_src")


# One spine row per ticker for a join on the ticker (#2273 item 1): a ticker in both ``security`` and ``etf`` (452 on
# 13 Dec 2026, 166 of them with two different CUSIPs) has two ``_sp_security`` rows, and OpenFIGI's ticker joined to
# both put every such CUSIP in ``sec13f_cusip_map`` twice (SPY 2026-09-30 $870.6bn for $435.3bn). The Compustat-linked
# row wins, as the owner guard needs its gvkey.
SP_TICKER = ("(SELECT * FROM _sp_security WHERE ticker IS NOT NULL "
             "QUALIFY row_number() OVER (PARTITION BY ticker ORDER BY gvkey IS NULL, gvkey, iid, cusip) = 1)")

# ``_owners`` row ``o`` is the spine's security ``s`` itself, or its Canadian or when-issued line (``01C`` of ``01``) that
# alone owns the CUSIP (``_owners``): no other security's claim, so it refuses no name (#3171).
_OWN_LINE = (f"(o.gvkey = s.gvkey AND (o.iid IS NOT DISTINCT FROM s.iid "
             f"OR regexp_replace(o.iid, '{ticker_history._NOISE_IID.pattern}', '') IS NOT DISTINCT FROM s.iid))")

OWNERS = [("cusip", "TEXT"), ("gvkey", "TEXT"), ("iid", "TEXT"), ("efffrom", "DATE"), ("effthru", "DATE")]


def _owners(con: duckdb.DuckDBPyConnection) -> None:
    """``_owners(cusip, gvkey, iid, efffrom, effthru)`` (TEMP): every security Compustat gives each CUSIP, now or
    before, with the dates of its identifier history; a security's own CUSIP with no dated row has none (NULL: any
    period). A Canadian or when-issued line beside another line of the same company (``01C`` beside ``01``) is no owner
    of its own: it made two of one, so 1,787 delisted names stayed unnamed (#3149: PXD, HES, FL, BIPC). One that is the
    company's only line of the CUSIP is an owner (#3171)."""
    security = wrds.parquet_files(wrds.SEC_IDHIST.name, "security")
    history = wrds.parquet_files(wrds.SEC_IDHIST.name, "sec_idhist")
    _empty(con, "_owners", OWNERS)
    if history:
        con.execute(f"INSERT INTO _owners SELECT DISTINCT upper(itemvalue), gvkey, iid, efffrom, effthru "
                    f"FROM {common.files_sql(history)} WHERE upper(item) = 'CUSIP' AND itemvalue IS NOT NULL")
    if security:
        con.execute(f"""INSERT INTO _owners SELECT DISTINCT upper(s.cusip), s.gvkey, s.iid, NULL, NULL
            FROM {common.files_sql(security)} s WHERE s.cusip IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM _owners o WHERE o.cusip = upper(s.cusip) AND o.gvkey = s.gvkey
                                         AND o.iid IS NOT DISTINCT FROM s.iid)""")
    con.execute("""DELETE FROM _owners WHERE regexp_matches(coalesce(iid, ''), $1) AND (cusip, gvkey) IN (
        SELECT (cusip, gvkey) FROM _owners WHERE NOT regexp_matches(coalesce(iid, ''), $1))""",
                [ticker_history._NOISE_IID.pattern])


def _figi(con: duckdb.DuckDBPyConnection) -> None:
    _empty(con, "_figi", [("cusip", "TEXT"), ("ticker", "TEXT")])
    if openfigi_map.partition().exists():
        con.execute(f"INSERT INTO _figi SELECT upper(cusip), ticker FROM read_parquet("
                    f"{base.sql_path(openfigi_map.partition())}) WHERE status = '{openfigi_map.PRESENT}' "
                    f"AND ticker IS NOT NULL")


TEMPS = ("_closed", "_sets", "_sp_security", "_sp_hist", "_sp_tic", "_sp_tickers", "_sp_sp500", "_sp_sector", "_sp_issuer", "_tag_src", "_split", "_owners", "_figi", "_active", "_conf", "_long", "_px", "_ratio",
         "_pxfix", "_fac", "_px2", "_far", "_sure", "_rowfix", "_moved", "_held", "_succ",
         "_cp", "_m_hist", "_m_cur", "_m_owner", "_m_dated", "_m_figi", "_filers", "_filed", "_twice", "_twice_line", "_twice_name", "_given",
         "_deadline", "_tot", "_pos", "_shape",
         "_family",
         "_pairs", "_flow", "_reportable", "_tag", *sec13f_extras.TEMPS)


class OwnershipServe:
    #: #812: a whole rebuild took 2,352-2,540 s with a 22.9-23.8 GB DuckDB spill peak (homesrv, 12 Nov 2026).
    heavy = True
    name = NAME
    kind = KIND
    providers: tuple[str, ...] = ()
    # The spine Parquet it reads (_owners, _figi): dirty.read_dirs packs and tracks it (rc-github-rebuild, 18 Nov 2026).
    parquet_reads = ("wrds/sec_idhist", "openfigi/map")
    tables = TABLES + uw_frozen.TABLES      # and UW's frozen institution map (F31)
    feeds: tuple[str, ...] = ()       # it builds every 13F table itself
    frozen = uw_frozen.TABLES         # served from frozen Parquet, fed by no source (F31)
    cadence = "daily"
    backfill_needs_from = False
    starts_by_hand = True             # the first run is the server thread's, after a backup

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list:
        return []                                   # derived from the kind's other tables and the spine only

    def backfill(self, ctx: base.RunContext, start, end: date) -> None:
        return None

    def to_parquet(self, ctx, raw) -> list:
        return []

    def to_parquet_all(self, ctx, raws) -> list:
        return []

    # ── Build ──────────────────────────────────────────────────────────────────────────────────────────────────

    def dirty(self, ctx: base.RunContext):
        """Everything, as far as the kind's plan goes: what of the 13F tables a run derives again is this dataset's
        own answer (``_quarters``, per quarter on a ``sec/13f`` run on the live copy); on any other run they are the
        live file's own, kept as they are."""
        return dirty.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        on_live = getattr(ctx, "incremental", None) is not None
        # #1573: a pass is led by its first request, so a FINRA run can carry a sec/13f file whose quarters the
        # manifest then marks as built; those quarters are derived whoever leads.
        derive = ctx.dataset in (NAME, sec13f.NAME) or self._filed(ctx) or self._recoded()
        # F31: UW's institution map is frozen Parquet; its two tables are loaded first, as the gone ``uw/institutions``
        # built them before this dataset, so the tags and successions below read them as before.
        frozen = uw_frozen.build(con)
        counts = None
        if not derive:
            counts = self._kept(con) if on_live else self._carry_over(con)
        elif on_live and ctx.dataset != NAME:
            keep, why = self._quarters(ctx, con)
            if keep == []:
                counts = self._kept(con)
                ctx.notes.append("13F: no quarter changed, every one kept from the live file")
            elif keep:
                counts = self._derive_quarters(ctx, con, keep)
                why = "a filer family changed in a quarter it would keep"
            if counts is None:
                ctx.notes.append(f"13F derived whole: {why}")
        if counts is None:
            if on_live:
                for view in VIEWS:
                    con.execute(f"DROP VIEW IF EXISTS {view}")
                for t in SCHEMAS:
                    con.execute(f"DROP TABLE IF EXISTS {t}")
            counts = self._derive(ctx, con)
        for view, sql in VIEWS.items():
            con.execute(f"CREATE OR REPLACE VIEW {view} AS {sql}")
        return {**counts, **frozen} if counts is not None else counts

    def _recoded(self) -> bool:
        """This dataset's own build code differs from what the live file was built by. Without it a pass led by
        another source carried the 13F tables over unchanged after a deploy of this file and then wrote the new
        fingerprint, so the fix never reached the store (5 Dec 2026: #1741 and #1729 deployed, a fresh build at
        18:46 kept every 13F quarter in 4.8 s). A live file with no fingerprints reads as not recoded."""
        held = dirty.live_rules(KIND)
        return held is not None and held.get(NAME) != dirty.dataset_fingerprint(self)

    @staticmethod
    def _filed(ctx: base.RunContext) -> bool:
        """A ``sec/13f`` or ``sec/13f_list`` Parquet file changed since the live file was built. shortcut: an unknown change set reads as
        none, as before; that build is whole and led by hand, upgrade if a scheduled one ever is."""
        root, own = base.parquet_root(), (sec13f.NAME, sec13f_list.NAME)
        return any("/".join(p.relative_to(root).parts[:2]) in own for p in (getattr(ctx, "changed", None) or ()))

    @staticmethod
    def _kept(con: duckdb.DuckDBPyConnection) -> dict[str, int] | None:
        """The 13F tables the live copy already holds, or None when they are not of this shape."""
        cols: dict[str, list[str]] = {}
        for t, c in con.execute("SELECT table_name, column_name FROM duckdb_columns() "
                                "WHERE database_name = current_database() ORDER BY table_name, column_index"
                                ).fetchall():
            cols.setdefault(t, []).append(c)
        if any(cols.get(t) != [c for c, _ in s] for t, s in SCHEMAS.items()):
            return None
        return {t: common.count(con, t) for t in SCHEMAS}

    @staticmethod
    def _carry_over(con: duckdb.DuckDBPyConnection) -> dict[str, int] | None:
        """The 13F tables copied from the live file, or None when it has none of this shape."""
        live = serving.live_path(KIND)
        if not live.exists():
            return None
        con.execute(f"ATTACH {base.sql_path(live)} AS own_live (READ_ONLY)")
        try:
            cols: dict[str, list[str]] = {}
            for t, c in con.execute("SELECT table_name, column_name FROM duckdb_columns() "
                                    "WHERE database_name = 'own_live' ORDER BY table_name, column_index").fetchall():
                cols.setdefault(t, []).append(c)
            if any(cols.get(t) != [c for c, _ in s] for t, s in SCHEMAS.items()):
                return None
            if cols.get(FAMILY_TABLE) == [c for c, _ in FAMILY]:
                common.create_table(con, FAMILY_TABLE, FAMILY, f"SELECT * FROM own_live.{FAMILY_TABLE}")
            return {t: common.create_table(con, t, s, f'SELECT * FROM own_live."{t}"') for t, s in SCHEMAS.items()}
        finally:
            con.execute("DETACH own_live")

    def _quarters(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> tuple[list | None, str]:
        """The quarters a ``sec/13f`` run on the live copy derives again (module doc, *Per quarter*), ``[]`` when
        none changed; or None and why every quarter is derived again."""
        plan = ctx.incremental
        if plan.changed is None or plan.fallback:
            return None, "nothing is known of what changed (or of a partition that is gone)"
        if NAME in plan.recoded:
            return None, "its build code changed"
        if self._kept(con) is None or not common.has_table(con, FAMILY_TABLE):
            return None, "the live file holds no 13F tables of this shape, or no family map"
        root, own = base.parquet_root(), tuple(sec13f.NAME.split("/"))
        days, listed = set(), False
        for p in plan.changed:
            parts = p.relative_to(root).parts
            if "/".join(parts[:2]) in self.parquet_reads:
                return None, f"{'/'.join(parts[:2])} changed"
            listed |= "/".join(parts[:2]) == sec13f_list.NAME
            if parts[:2] == own and len(parts) > 3 and parts[3].startswith("day="):
                days.add(date.fromisoformat(parts[3][4:]))
        con.execute(f"ATTACH {base.sql_path(serving.live_path(KIND))} AS own_live (READ_ONLY)")
        try:
            for table in (uw_frozen.TABLE, uw_frozen.SUCCESSION_TABLE):
                snaps = []
                for db in (con.execute("SELECT current_database()").fetchone()[0], "own_live"):
                    held = common.count(con, "duckdb_tables()", f"database_name = '{db}' AND table_name = '{table}'")
                    snaps.append(con.execute(f"SELECT max(snapshot_date) FROM {db}.{table}").fetchone()[0]
                                 if held else None)
                if snaps[0] != snaps[1]:
                    return None, f"a new {table} snapshot"
            live = con.execute("SELECT period, closed, data_set, data_set_seen FROM own_live.sec13f_periods").fetchall()
            if not live or any(r[1] is None for r in live):
                return None, "no SEC data-set listing read yet"
            _rows, start, _first, _left = self._served(con, sec13f.DATASET.holding_files())
            if start != min(r[0] for r in live):
                return None, "the first served quarter moved"
            changed = {r[0] for r in con.execute(f"""
                SELECT DISTINCT {QE} FROM (SELECT period, index_day FROM {sec13f.TABLE}
                                           UNION ALL SELECT period, index_day FROM own_live.{sec13f.TABLE})
                WHERE period IS NOT NULL AND index_day IN (SELECT unnest(?::DATE[]))""", [sorted(days)]).fetchall()}
            periods = sorted({r[0] for r in live} | {q for q in changed if q >= start})
            common.temp_rows(con, "_deadline", [("period", "DATE"), ("deadline", "DATE")],
                             [{"period": p, "deadline": filing_deadline(p)} for p in periods])
            _closed(con)
            changed |= {r[0] for r in con.execute("""
                SELECT c.period FROM _closed c JOIN own_live.sec13f_periods p USING (period)
                WHERE c.closed IS DISTINCT FROM p.closed OR c.data_set IS DISTINCT FROM p.data_set
                   OR c.data_set_seen IS DISTINCT FROM p.data_set_seen""").fetchall()}
            if listed:
                was = (dirty.live_manifest(KIND) or {}).get(sec13f_list.parquet_path().relative_to(root).as_posix())
                changed |= set(sec13f_list.arrived_after(was[1] if was else 0.0)) & set(periods)
            keep = {shift(q, n) for q in changed if q >= start for n in (-1, 0, 1, 2)}
            as_of = ctx.as_of or self.default_as_of()
            window = [r[0] for r in con.execute("""
                SELECT d.period FROM _deadline d LEFT JOIN _closed c USING (period)
                WHERE coalesce(c.closed, d.deadline < ?) ORDER BY d.period DESC""", [as_of]).fetchall()]
            window = window[:STYLE_QUARTERS]
            styled = con.execute("SELECT max(period) FROM own_live.sec13f_filer_style").fetchone()[0]
            if window and (keep & set(window) or styled != window[0]):
                keep |= set(window)
            return sorted(q for q in keep if start <= q <= periods[-1]), ""
        finally:
            con.execute("DETACH own_live")
            for t in ("_deadline", "_closed", "_sets"):
                con.execute(f"DROP TABLE IF EXISTS {t}")

    def _derive_quarters(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection, keep: list) -> dict | None:
        """The 13F tables with the quarters ``keep`` derived again and the rest as the live copy holds them; None,
        with every table merged, when a filer family changed in a kept quarter (then derive everything)."""
        for view in VIEWS:
            con.execute(f"DROP VIEW IF EXISTS {view}")
        for t in SCHEMAS:
            con.execute(f"ALTER TABLE {t} RENAME TO _was_{t}")
        read = sorted({shift(q, n) for q in keep for n in (-3, -2, -1, 0, 1, 2)})
        counts = self._derive(ctx, con, keep, read)
        if counts is not None:
            served = common.count(con, "sec13f_periods")
            ctx.notes.append(f"13F derived for {len(keep)} quarter(s) ({keep[0]}..{keep[-1]}), read {len(read)}, "
                             f"the rest of {served} kept from the live file")
        return counts

    def _derive(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection, keep: list | None = None,
                read: list | None = None) -> dict[str, int] | None:
        """Every 13F table; with ``keep``, only those quarters' rows from what the quarters ``read`` hold (the rest
        merged from ``_was_<table>``), and None when a filer family changed in a quarter not kept."""
        found: list[tuple[str, str, str]] = []
        summary: dict = {}
        ctx.pending[NAME] = {"found": found, "summary": summary}
        try:
            spine_on = _spine(con, found)
            files = sec13f.DATASET.holding_files()
            left_out = self._held(con, files, read, keep)
            files = _files_for(con, files, read)
            if files:
                _owners(con)
                _figi(con)
            else:
                _empty(con, "_owners", OWNERS)
                _empty(con, "_figi", [("cusip", "TEXT"), ("ticker", "TEXT")])
            counts = {"sec13f_filer_period": common.count(con, "sec13f_filer_period")}
            counts["sec13f_cusip_map"] = self._map(con)
            counts["sec13f_ticker_period"] = self._metrics(con)
            counts["sec13f_periods"] = self._periods(con)
            counts["sec13f_filer_breaks"] = self._breaks(con, ctx.as_of or self.default_as_of())
            snap = self._tags(con, ctx.as_of or self.default_as_of())
            counts[FILER_TYPE_TABLE] = common.count(con, FILER_TYPE_TABLE)
            counts["sec13f_type_holdings"] = self._types(con, snap)
            counts["sec13f_type_sector"] = self._type_sector(con, snap)
            counts["sec13f_type_flow"] = self._type_flow(con, snap)
            counts["sec13f_filer_style"] = self._style(con, ctx.as_of or self.default_as_of())
            counts["sec13f_filer_holdings"] = self._filer_holdings(con)
            counts["sec13f_corrected"] = self._corrected(con)
            counts.update(sec13f_extras.build(con, _pad_cusips, files))
            if keep is not None:
                for t in SCHEMAS:
                    if t == FILER_TYPE_TABLE:                        # no quarters: today's labels, whole each time
                        con.execute(f"DROP TABLE IF EXISTS _was_{t}")
                    elif t != "sec13f_filer_period":                 # merged by ``_held``
                        _merge(con, t, keep)
                if self._families_moved(con, keep):
                    return None
                _store_families(con)
                ctx.pending.pop(NAME)                                # the issues stand until a whole derive
                return {t: common.count(con, t) for t in SCHEMAS}
            _store_families(con)
            found += self._issues(con, ctx.as_of or self.default_as_of())
            summary["rescaled"] = common.count(con, "sec13f_filer_period", "value_factor <> 1")
            summary["px_fixed"] = common.count(con, "_pxfix")
            summary["rows_replaced"] = common.count(con, "_rowfix", "how = 'value'")
            summary["shares_replaced"] = common.count(con, "_rowfix", "how IN ('shares', 'swapped')")
            summary["near_replaced"] = common.count(con, "_rowfix", "starts_with(how, 'near')")
            summary["moved"] = common.count(con, "_rowfix", "how = 'class' AND new_shares > 0")
            summary["succeeded"] = common.count(con, "_succ")
            if left_out:
                summary["left_out"] = left_out
            if spine_on:
                summary.update(self._summary(con, ctx.as_of or self.default_as_of()))
            return counts
        finally:
            for t in TEMPS:
                con.execute(f"DROP TABLE IF EXISTS {t}")

    @staticmethod
    def _families_moved(con: duckdb.DuckDBPyConnection, keep: list) -> list:
        """The quarters outside ``keep`` whose filers ``_family`` groups otherwise than ``FAMILY_TABLE`` (the live
        file's) did. Only the grouping counts: the top 10, the HHI and the type views' holder counts read which filers
        are one holder, never which of them is the root."""
        return [r[0] for r in con.execute(f"""
            WITH f AS (SELECT DISTINCT period, ltrim(cik, '0') AS cik FROM sec13f_filer_period
                       WHERE period NOT IN (SELECT unnest(?::DATE[]))),
                 g AS (SELECT f.period, coalesce(o.family_cik, f.cik) AS was, coalesce(n.family_cik, f.cik) AS now
                       FROM f LEFT JOIN {FAMILY_TABLE} o ON o.cik = f.cik LEFT JOIN _family n ON n.cik = f.cik)
            SELECT period FROM g GROUP BY period
            HAVING count(DISTINCT was) <> count(DISTINCT was || '|' || now)
                OR count(DISTINCT now) <> count(DISTINCT was || '|' || now)
            ORDER BY period""", [keep]).fetchall()]

    @staticmethod
    def _served(con: duckdb.DuckDBPyConnection, files) -> tuple[list, date, date | None, list]:
        """The ok filings in amendment order, the first quarter served, the store's first 13F day, and the filings
        of the quarters left out before it."""
        rows = con.execute(f"SELECT accession, cik, {QE} AS period, filed, coalesce(amendment_no, 0), is_amendment, "
                           f"amendment_type FROM {sec13f.TABLE} WHERE status = 'ok' AND cik IS NOT NULL "
                           f"AND period IS NOT NULL ORDER BY cik, 3, filed, 5, is_amendment, accession").fetchall()
        first = sec13f.DATASET.first_day() or min((r[3] for r in rows), default=None)
        # #935: the walk's first day can lie before the first holdings report (the sets begin 2013-04-01, their first
        # XML information table is of 2013-05-20), and a quarter whose deadline fell in between has a handful of filers.
        held_from = min((date.fromisoformat(f.parent.name[4:]) for f in files if f.parent.name.startswith("day=")),
                        default=None)
        if held_from is not None and (first is None or held_from > first):
            first = held_from
        served = [p for p in sorted({r[2] for r in rows}) if first is None or filing_deadline(p) >= first]
        start = served[0] if served else date.max
        return [r for r in rows if r[2] >= start], start, first, [r for r in rows if r[2] < start]

    def _held(self, con: duckdb.DuckDBPyConnection, files, read: list | None = None,
              keep: list | None = None) -> tuple[int, int, date] | None:
        """``_long`` (the active filings' long-equity rows), ``sec13f_filer_period`` with its VALUE factor, and
        ``_held`` (filer, period and CUSIP: shares and value in dollars); ``(filings, quarters, first 13F day)`` left
        out as quarters whose deadline passed before that day, None when none is. With ``read``, of those quarters
        only (the amendment rule is per filer and quarter, so the active filings are the same), and with ``keep``
        ``sec13f_filer_period`` holds every other quarter as the live file has it, before ``_held`` reads it."""
        rows, _start, first, left = self._served(con, files)
        if read is not None:
            wanted = set(read)
            rows = [r for r in rows if r[2] in wanted]
            files = _files_for(con, files, read)
        active = active_accessions(rows)
        twice = _repeated(con, files, rows, active)
        common.temp_rows(con, "_active", [("accession", "TEXT")], [{"accession": a} for a in active if a not in twice])
        # A filer's holdings report for the period, and whether it left holdings out under confidential treatment. One
        # that left out its whole list is no report yet (#2958: Norges Bank's one blank line where its cover counts 1,490,
        # 2026 Q3), so nothing it held reads as sold. A share of the cover's count would not do: some covers count dollars.
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _conf AS
            SELECT f.cik, {common.quarter_end('f.period')} AS period, bool_or(f.confidential_omitted) AS omitted
            FROM {sec13f.TABLE} f JOIN _active a ON a.accession = f.accession GROUP BY ALL
            HAVING (omitted AND sum(f.holdings) <= 1 AND max(f.entry_total) > 1) IS NOT TRUE""")
        long_cols = [("accession", "TEXT"), ("cik", "TEXT"), ("period", "DATE"), ("cusip", "TEXT"),
                     ("name_of_issuer", "TEXT"), ("shares", "DOUBLE"), ("value_usd", "DOUBLE"),
                     ("value_scale", "INTEGER"), ("filer_name", "TEXT"), ("cover_value", "DOUBLE"), ("kind", "TINYINT")]
        _empty(con, "_long", long_cols)
        if files:
            con.execute(f"""INSERT INTO _long
                SELECT h.accession, h.cik, {common.quarter_end('h.period')}, upper(h.cusip), h.name_of_issuer,
                       h.shares, h.value_usd, f.value_scale, f.filer_name, f.value_total * f.value_scale,
                       {TITLE_KIND.format('h.title_of_class')}
                FROM {common.files_sql(files)} h
                JOIN _active a ON a.accession = h.accession
                JOIN {sec13f.TABLE} f ON f.accession = h.accession
                WHERE upper(h.sh_type) = 'SH' AND coalesce(trim(h.put_call), '') = '' AND h.cusip IS NOT NULL
                  AND h.cik IS NOT NULL AND h.period IS NOT NULL
                  AND h.accession NOT IN (SELECT accession FROM _given WHERE kind = 'SH/')""")
            _pad_cusips(con)
        periods = _periods_of(con, "_long")
        # A filer has one say in a price, however many lines it writes (#3128: one filer's 170 of FLQM's 350 lines, in
        # thousands, moved the median of 170 filers by 1,000): the median of each filer's own median.
        _by_period(con, periods, "_px", f"""
            SELECT cusip, period, median(own) FROM (
                SELECT cusip, period, cik, median(value_usd / shares) AS own FROM _long
                WHERE period = ? AND shares > 0 AND value_usd > 0 GROUP BY ALL)
            GROUP BY ALL HAVING count(*) >= {CONSENSUS_FILERS}""",
                   [("cusip", "TEXT"), ("period", "DATE"), ("px", "DOUBLE")])
        _consensus_guard(con)
        own = "l.value_usd / l.shares / p.px"
        lines = ("FROM _long l JOIN _px p ON p.cusip = l.cusip AND p.period = l.period WHERE l.period = ? AND l.shares > 0 "
                 "AND l.value_usd > 0")
        _by_period(con, periods, "_ratio", f"""
            WITH r AS (SELECT l.cik, l.period, count(DISTINCT l.cusip) AS names, median({own}) AS ratio {lines} GROUP BY ALL),
                 t AS (SELECT l.cik, avg(CAST({_near("l.off", "r.ratio", SAME)} AS INTEGER)) AS together
                       FROM (SELECT l.cik, {own} AS off {lines}) l JOIN r ON r.cik = l.cik
                       WHERE r.ratio > {min(DOWN_STEPS) / (SCALE_BAND[1] * 1000.0)!r} GROUP BY l.cik)
            SELECT r.*, t.together FROM r LEFT JOIN t USING (cik)""",
                   [("cik", "TEXT"), ("period", "DATE"), ("names", "BIGINT"), ("ratio", "DOUBLE"), ("together", "DOUBLE")])
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _fac AS
            SELECT cik, period, names, ratio, {_factor_sql()} AS factor FROM _ratio""")
        # #2850: the prices once more, from the values after the filers' factors.
        _by_period(con, periods, "_px2", f"""
            SELECT cusip, period, median(own) FROM (
                SELECT l.cusip, l.period, l.cik, median(l.value_usd * coalesce(x.factor, 1.0) / l.shares) AS own
                FROM _long l LEFT JOIN _fac x ON x.cik = l.cik AND x.period = l.period
                WHERE l.period = ? AND l.shares > 0 AND l.value_usd > 0 GROUP BY ALL)
            GROUP BY ALL HAVING count(*) >= {CONSENSUS_FILERS}""",
                   [("cusip", "TEXT"), ("period", "DATE"), ("px", "DOUBLE")])
        con.execute(f"""UPDATE _px SET px = n.px FROM _px2 n WHERE _px.cusip = n.cusip AND _px.period = n.period
            AND (n.px > {ROW_BAND!r} * _px.px OR n.px * {ROW_BAND!r} < _px.px)
            AND (_px.cusip, _px.period) NOT IN (SELECT (cusip, period) FROM _pxfix)""")
        self._far_rows(con, periods)
        common.create_table(con, "sec13f_filer_period", FILER, f"""
            SELECT l.cik, l.period, max(l.filer_name) AS filer_name, count(DISTINCT l.accession) AS filings,
                   count(DISTINCT l.cusip) AS cusips, sum(l.value_usd) * coalesce(x.factor, 1) AS value, x.names,
                   round(x.ratio, 6) AS median_ratio, coalesce(x.factor, 1) AS value_factor,
                   c.omitted AS confidential_omitted
            FROM _long l
            LEFT JOIN _fac x ON x.cik = l.cik AND x.period = l.period
            LEFT JOIN _conf c ON c.cik = l.cik AND c.period = l.period
            GROUP BY l.cik, l.period, x.factor, x.names, x.ratio, c.omitted ORDER BY l.period, l.cik""")
        if keep is not None:
            _merge(con, "sec13f_filer_period", keep)
        common.temp_rows(con, "_moved", [("cusip", "TEXT"), ("gvkey", "TEXT"), ("iid", "TEXT"), ("first", "DATE"),
                                         ("last", "DATE"), ("units", "DOUBLE")],
                         [dict(zip(("cusip", "gvkey", "iid", "first", "last", "units"), m)) for m in LINE_MOVES])
        _by_period(con, periods, "_held", """
            SELECT l.cik, l.period, l.cusip, sum(l.shares / coalesce(v.units, 1)), sum(l.value_usd * p.value_factor),
                   min(l.name_of_issuer)
            FROM _long l JOIN sec13f_filer_period p ON p.cik = l.cik AND p.period = l.period
            LEFT JOIN _moved v ON v.cusip = l.cusip AND l.period BETWEEN v.first AND v.last
            WHERE l.period = ? GROUP BY ALL""",
                   [("cik", "TEXT"), ("period", "DATE"), ("cusip", "TEXT"), ("shares", "DOUBLE"),
                    ("value", "DOUBLE"), ("issuer_name", "TEXT")])
        return (len(left), len({r[2] for r in left}), first) if left else None

    @staticmethod
    def _far_rows(con: duckdb.DuckDBPyConnection, periods: list) -> None:
        """One holding 300 times or more (``ROW_BAND``) from its consensus price, where that is confirmed (``_sure``),
        corrected in ``_long`` and listed in ``_rowfix``, and one 3 times or more from it where the filer says which
        column is wrong (#2959): at its price inside a filer whose median is clean (#780: 2018 Q3, a few lines of one
        filer worth $258T) or with too few names for the median test; or, when the share count is what is wrong, its
        shares (module doc, #2850). A line read at its price never exceeds ``COVER_ROOM`` times its filing's own cover
        total (#932: 836 trillion shares put 2017 Q3 at $15,848T, a million times its cover)."""
        _by_period(con, periods, "_far", f"""
            SELECT l.rowid, l.cik, l.period, l.cusip, l.filer_name, l.shares, l.value_usd * coalesce(x.factor, 1.0),
                   p.px, coalesce(x.factor, 1.0), l.value_scale, l.cover_value * coalesce(x.factor, 1.0), x.names
            FROM _long l JOIN _px p ON p.cusip = l.cusip AND p.period = l.period
            LEFT JOIN _fac x ON x.cik = l.cik AND x.period = l.period
            WHERE l.period = ? AND l.shares > 0 AND l.value_usd > 0
              AND (l.value_usd * coalesce(x.factor, 1.0) > {ROW_BAND!r} * l.shares * p.px
                   OR l.value_usd * coalesce(x.factor, 1.0) * {ROW_BAND!r} < l.shares * p.px)""",
                   [("rid", "BIGINT"), ("cik", "TEXT"), ("period", "DATE"), ("cusip", "TEXT"), ("filer_name", "TEXT"),
                    ("shares", "DOUBLE"), ("value", "DOUBLE"), ("px", "DOUBLE"), ("factor", "DOUBLE"),
                    ("scale", "INTEGER"), ("cover", "DOUBLE"), ("names", "BIGINT")])
        # the prices more than half of their CUSIP's filers have (#3128)
        _by_period(con, periods, "_sure", f"""
            SELECT l.cusip, l.period FROM _long l JOIN _px p ON p.cusip = l.cusip AND p.period = l.period
            LEFT JOIN _fac x ON x.cik = l.cik AND x.period = l.period
            WHERE l.period = ? AND l.shares > 0 AND l.value_usd > 0 AND l.cusip IN (SELECT cusip FROM _far)
            GROUP BY ALL HAVING 2 * count(DISTINCT l.cik) FILTER (
                WHERE l.value_usd * coalesce(x.factor, 1.0) / l.shares / p.px
                      BETWEEN {1 / AGREE_BAND!r} AND {AGREE_BAND!r}) > count(DISTINCT l.cik)""",
                   [("cusip", "TEXT"), ("period", "DATE")])
        before = "CAST(date_trunc('quarter', CAST(? AS DATE)) - INTERVAL 1 DAY AS DATE)"
        after = "last_day(CAST(? AS DATE) + INTERVAL 3 MONTH)"
        _by_period(con, periods, "_rowfix", f"""
            WITH f AS (SELECT *, sum(shares) FILTER (WHERE value < shares * px)
                                     OVER (PARTITION BY cik, cusip) AS low_shares
                       FROM _far WHERE period = ?),
                 mine AS (SELECT l.cik, l.cusip, sum(l.shares) AS shares,
                                 sum(greatest(l.value_usd, 0) * coalesce(x.factor, 1.0)) AS value
                          FROM _long l LEFT JOIN _fac x ON x.cik = l.cik AND x.period = l.period
                          WHERE l.period = ? AND l.shares > 0 AND (l.cik, l.cusip) IN (SELECT (cik, cusip) FROM f)
                          GROUP BY ALL),
                 book AS (SELECT l.cik, max(l.cover_value * coalesce(x.factor, 1.0)) AS total
                          FROM _long l LEFT JOIN _fac x ON x.cik = l.cik AND x.period = l.period
                          WHERE l.period = ? AND l.cik IN (SELECT cik FROM f) GROUP BY ALL),
                 agree AS (SELECT l.cusip, sum(l.shares) AS shares, count(DISTINCT l.cik) AS holders
                           FROM _long l JOIN _px p ON p.cusip = l.cusip AND p.period = l.period
                           LEFT JOIN _fac x ON x.cik = l.cik AND x.period = l.period
                           WHERE l.period = ? AND l.shares > 0 AND l.cusip IN (SELECT cusip FROM f)
                             AND l.value_usd * coalesce(x.factor, 1.0) / l.shares / p.px
                                 BETWEEN {1 / AGREE_BAND!r} AND {AGREE_BAND!r} GROUP BY ALL),
                 near AS (SELECT l.cik, l.cusip, l.period, sum(l.shares) AS shares
                          FROM _long l JOIN mine m ON m.cik = l.cik AND m.cusip = l.cusip
                          JOIN _px p ON p.cusip = l.cusip AND p.period = l.period
                          LEFT JOIN _fac x ON x.cik = l.cik AND x.period = l.period
                          WHERE l.period IN ({before}, {after}) AND l.shares > 0
                            AND l.value_usd * coalesce(x.factor, 1.0) / l.shares / p.px
                                BETWEEN {1 / AGREE_BAND!r} AND {AGREE_BAND!r} GROUP BY ALL),
                 seen AS (SELECT f.rid, min(least(abs(ln(f.shares / n.shares)), abs(ln(m.shares / n.shares))))
                                     AS off_filed,
                                 min(least(abs(ln(f.value / f.px / n.shares)), abs(ln(m.value / f.px / n.shares))))
                                     AS off_priced
                          FROM f JOIN near n USING (cik, cusip) JOIN mine m USING (cik, cusip) GROUP BY ALL),
                 u AS (SELECT f.*, f.value < f.shares * f.px AS low,
                              list_bool_or([abs(f.shares * f.px / z - f.value)
                                            <= {UNIT_ROOM!r} * f.value + f.factor * f.scale
                                            FOR z IN [1e3, 1e6, 1e-3, 1e-6]]) AS unit,
                              CASE WHEN {_near("f.value / f.factor / f.scale * f.px", "f.shares", SWAP_WIDE)}
                                     THEN f.value / f.factor / f.scale
                                   WHEN low AND {_near("f.value * f.px", "f.shares", SWAP_WIDE)}
                                     THEN f.value END AS held,
                              held IS NOT NULL AND NOT unit AND {_near("held * f.px", "f.shares", SWAP_ROOM)} AS swap,
                              f.low_shares > a.shares AND a.holders >= {AGREE_HOLDERS} AS too_many,
                              seen.off_filed, seen.off_priced, book.total,
                              -- most filers have the price, or it is near one that most have in a quarter beside
                              f.cusip IN (SELECT cusip FROM _sure WHERE period = ?)
                                  OR (f.cusip IN (SELECT cusip FROM _sure WHERE period = {before})
                                      AND {_near("f.px", "b.px", AGREE_BAND)})
                                  OR (f.cusip IN (SELECT cusip FROM _sure WHERE period = {after})
                                      AND {_near("f.px", "d.px", AGREE_BAND)}) AS sure,
                              low AND ({_near("f.value / f.shares", "b.px", AGREE_BAND)}
                                       OR {_near("f.value / f.shares", "d.px", AGREE_BAND)}) AS as_around
                       FROM f LEFT JOIN agree a USING (cusip) LEFT JOIN book ON book.cik = f.cik
                       LEFT JOIN seen ON seen.rid = f.rid
                       LEFT JOIN _px b ON b.cusip = f.cusip AND b.period = {before}
                       LEFT JOIN _px d ON d.cusip = f.cusip AND d.period = {after}),
                 w AS (SELECT *, {SWAPS} <= count(*) FILTER (WHERE swap) OVER (PARTITION BY cik) AS swapper FROM u),
                 k AS (SELECT *, CASE WHEN swapper AND held IS NOT NULL THEN 'swapped'
                                      WHEN low AND off_filed <= ln({NEAR!r}) THEN 'value'
                                      WHEN low AND off_priced <= ln({AGREE_BAND!r}) THEN 'shares'
                                      WHEN low AND low_shares * px >= {DOUBT_USD!r}
                                           AND (too_many OR NOT unit
                                                OR (names >= {MIN_NAMES} AND low_shares * px > total)) THEN 'shares'
                                      ELSE 'value' END AS how
                       FROM w WHERE sure AND as_around IS NOT TRUE)
            SELECT rid, cik, period, cusip, filer_name, value, factor, shares, how,
                   CASE how WHEN 'swapped' THEN shares WHEN 'shares' THEN value ELSE shares * px END,
                   CASE how WHEN 'swapped' THEN held WHEN 'shares' THEN value / px ELSE shares END
            FROM k WHERE how <> 'value' OR cover IS NULL OR shares * px <= cover * {COVER_ROOM!r}""",
                   [("rid", "BIGINT"), ("cik", "TEXT"), ("period", "DATE"), ("cusip", "TEXT"), ("filer_name", "TEXT"),
                    ("old_value", "DOUBLE"), ("factor", "DOUBLE"), ("old_shares", "DOUBLE"), ("how", "TEXT"),
                    ("new_value", "DOUBLE"), ("new_shares", "DOUBLE")])
        fix = ("UPDATE _long SET value_usd = r.new_value / r.factor, shares = r.new_shares FROM _rowfix r "
               "WHERE _long.rowid = r.rid AND r.how <> 'class'")
        con.execute(fix)
        # #2959: a line 3 to 300 times off, where the filer's own quarters or its report's total say which column it is, or
        # the price is the one of the issuer's main line: that is two rows, gone from the CUSIP filed and added to the other.
        _by_period(con, periods, "_rowfix", f"""
            WITH g AS (SELECT l.rowid AS rid, l.cik, l.cusip, l.filer_name, l.kind, l.shares, p.px, x.names,
                              coalesce(x.factor, 1.0) AS factor, l.value_usd * coalesce(x.factor, 1.0) AS value,
                              x.ratio * coalesce(x.factor, 1.0) AS ratio, value / l.shares / p.px AS off
                       FROM _long l JOIN _px p ON p.cusip = l.cusip AND p.period = l.period
                       LEFT JOIN _fac x ON x.cik = l.cik AND x.period = l.period
                       WHERE l.period = ? AND l.shares > 0 AND l.value_usd > 0),
                 m AS (SELECT * FROM g WHERE off BETWEEN {1 / ROW_BAND!r} AND {ROW_BAND!r}
                                         AND off NOT BETWEEN {1 / AGREE_BAND!r} AND {AGREE_BAND!r}),
                 sure AS (SELECT cusip, count(DISTINCT cik) FILTER (WHERE off BETWEEN {1 / AGREE_BAND!r} AND {AGREE_BAND!r})
                                     AS holders,
                                 sum(shares) FILTER (WHERE off BETWEEN {1 / AGREE_BAND!r} AND {AGREE_BAND!r}) AS held
                          FROM g WHERE cusip IN (SELECT cusip FROM m) GROUP BY cusip
                          HAVING holders >= greatest({CONSENSUS_FILERS}, floor(count(DISTINCT cik) / 2) + 1)),
                 mine AS (SELECT cik, cusip, sum(shares) AS filed, sum(value) / any_value(px) AS priced FROM g
                          WHERE (cik, cusip) IN (SELECT (cik, cusip) FROM m) GROUP BY ALL),
                 -- a split between the two quarters: three of four holders moved their count the same way and the two
                 -- prices bear it out (#3171); a line that is itself in doubt has no say
                 step AS (SELECT b.cusip, b.period, median(n.shares / b.shares) AS split
                          FROM (SELECT cik, cusip, sum(shares) AS shares FROM g WHERE cusip IN (SELECT cusip FROM m)
                                AND off BETWEEN {1 / AGREE_BAND!r} AND {AGREE_BAND!r} GROUP BY ALL) n
                          JOIN (SELECT l.cik, l.cusip, l.period, sum(l.shares) AS shares FROM _long l
                                JOIN _px p ON p.cusip = l.cusip AND p.period = l.period
                                LEFT JOIN _fac x ON x.cik = l.cik AND x.period = l.period
                                WHERE l.period IN ({before}, {after}) AND l.shares > 0 AND l.cusip IN (SELECT cusip FROM m)
                                  AND l.value_usd * coalesce(x.factor, 1.0) / l.shares / p.px
                                      BETWEEN {1 / AGREE_BAND!r} AND {AGREE_BAND!r} GROUP BY ALL) b USING (cik, cusip)
                          JOIN _px p ON p.cusip = b.cusip AND p.period = b.period
                          JOIN _px t ON t.cusip = b.cusip AND t.period = ? GROUP BY ALL
                          HAVING count(*) >= {CONSENSUS_FILERS}
                             AND abs(ln(median(n.shares / b.shares))) > ln({SPLIT!r})
                             AND {_near("any_value(p.px)", "any_value(t.px) * median(n.shares / b.shares)", STEADY)}
                             AND abs(ln(any_value(p.px) / any_value(t.px) / median(n.shares / b.shares)))
                                 < abs(ln(any_value(p.px) / any_value(t.px)))
                             AND 4 * greatest(count(*) FILTER (WHERE n.shares / b.shares > {SAME!r}),
                                              count(*) FILTER (WHERE n.shares / b.shares < 1 / {SAME!r})) >= 3 * count(*)),
                 -- the filer's own count beside it, and over a split the same on this quarter's share basis
                 near AS (SELECT l.cik, l.cusip, l.period, sum(l.shares) AS shares, sum(l.shares * s.split) AS turned,
                                 any_value({_near("p.px", "t.px", STEADY)} AND s.split IS NULL) AS steady
                          FROM _long l JOIN mine USING (cik, cusip)
                          LEFT JOIN step s ON s.cusip = l.cusip AND s.period = l.period
                          JOIN _px p ON p.cusip = l.cusip AND p.period = l.period
                          JOIN _px t ON t.cusip = l.cusip AND t.period = ?
                          LEFT JOIN _fac x ON x.cik = l.cik AND x.period = l.period
                          WHERE l.period IN ({before}, {after}) AND l.shares > 0
                            AND ({_near("p.px", "t.px", STEADY)} OR s.split IS NOT NULL)
                            AND l.value_usd * coalesce(x.factor, 1.0) / l.shares / p.px
                                BETWEEN {1 / AGREE_BAND!r} AND {AGREE_BAND!r} GROUP BY ALL),
                 seen AS (SELECT cik, cusip,
                                 bool_and({_near("priced", "n.shares", SAME)}) FILTER (WHERE steady) AS all_priced,
                                 bool_or({_near("priced", "n.shares", SAME)}) FILTER (WHERE steady) AS any_priced,
                                 bool_and({_near("filed", "n.shares", SAME)}) FILTER (WHERE steady) AS all_filed,
                                 bool_or({_near("filed", "n.shares", SAME)}) FILTER (WHERE steady) AS any_filed,
                                 bool_and({_near("priced", "n.turned", SAME)}) AS turned_priced,
                                 bool_or({_near("priced", "n.turned", SAME)}) AS turned_any_priced,
                                 bool_and({_near("filed", "n.turned", SAME)}) AS turned_filed,
                                 bool_or({_near("filed", "n.turned", SAME)}) AS turned_any_filed
                          FROM mine JOIN near n USING (cik, cusip) GROUP BY ALL),
                 book AS (SELECT l.cik, max(l.cover_value * coalesce(x.factor, 1.0)) AS cover,
                                 sum(l.value_usd * coalesce(x.factor, 1.0)) AS value
                          FROM _long l LEFT JOIN _fac x ON x.cik = l.cik AND x.period = l.period
                          WHERE l.period = ? AND l.cik IN (SELECT cik FROM m) GROUP BY ALL),
                 main AS (SELECT left(cusip, 6) AS issuer, cusip AS main, any_value(px) AS main_px FROM g
                          WHERE left(cusip, 6) IN (SELECT left(cusip, 6) FROM m)
                            AND off BETWEEN {1 / AGREE_BAND!r} AND {AGREE_BAND!r}
                          GROUP BY cusip HAVING count(DISTINCT cik) >= {AGREE_HOLDERS}
                          QUALIFY row_number() OVER (PARTITION BY issuer ORDER BY count(DISTINCT cik) DESC, cusip) = 1),
                 -- what most holders' titles say a CUSIP is
                 title AS (SELECT cusip, kind FROM g WHERE kind IS NOT NULL AND left(cusip, 6) IN (SELECT issuer FROM main)
                           GROUP BY cusip, kind QUALIFY row_number() OVER (
                               PARTITION BY cusip ORDER BY count(DISTINCT cik) DESC, kind DESC) = 1),
                 -- the lines at the price of their issuer's main share: what the title says, or else the CUSIP's; the
                 -- shares of a filer in all such lines of the CUSIP
                 other AS (SELECT m.rid, main.main, m.kind AS own, sum(m.shares) OVER (PARTITION BY m.cik, m.cusip) AS lot,
                                  CASE WHEN {WARRANT} IN (m.kind, t.kind) THEN {WARRANT} WHEN {UNIT} IN (m.kind, t.kind) THEN {UNIT}
                                       WHEN {PREFERRED} IN (m.kind, t.kind) THEN {PREFERRED} ELSE {SHARE} END AS kind
                           FROM m JOIN main ON main.issuer = left(m.cusip, 6) AND main.main <> m.cusip
                                           AND {_near("m.value / m.shares", "main.main_px", SWAP_ROOM)}
                           LEFT JOIN title t ON t.cusip = m.cusip
                           WHERE main.main NOT IN (SELECT cusip FROM title WHERE kind <> {SHARE})),
                 k AS MATERIALIZED (SELECT m.*, o.main, CASE
                              -- the filer's own count first, over a split before the one as it stands; then the price of
                              -- the issuer's main share, which fits VALUE over price by less chance than another count does
                              WHEN s.turned_filed AND NOT s.turned_any_priced AND s.any_priced IS NOT TRUE
                                   THEN 'near value'
                              WHEN s.all_filed AND NOT s.any_priced THEN 'near value'
                              -- a warrant at the share's price; one titled as a share can be either, and stays
                              WHEN o.kind = {WARRANT} AND o.own IS DISTINCT FROM {SHARE} THEN 'near value'
                              WHEN o.kind = {SHARE} OR (o.kind = {PREFERRED} AND o.lot > sure.held) THEN 'class'
                              WHEN s.turned_priced AND NOT s.turned_any_filed AND s.any_filed IS NOT TRUE
                                   THEN 'near shares'
                              WHEN s.all_priced AND NOT s.any_filed THEN 'near shares'
                              WHEN s.cik IS NULL AND m.off < 1 AND m.names >= {MIN_NAMES}
                                   AND {_near("m.ratio", "1.0", SAME)} AND {_near("b.cover", "b.value", SWAP_WIDE)}
                                   AND m.shares * m.px > greatest(b.cover, b.value) THEN 'near shares'
                              WHEN s.cik IS NULL AND m.off > 1 AND sure.holders >= {AGREE_HOLDERS}
                                   AND sure.held * m.px >= {OTHERS_USD!r} AND m.value / m.px > sure.held THEN 'near value'
                              END AS how
                       FROM m JOIN sure USING (cusip) LEFT JOIN seen s ON s.cik = m.cik AND s.cusip = m.cusip
                       LEFT JOIN book b ON b.cik = m.cik LEFT JOIN other o ON o.rid = m.rid)
            SELECT rid, cik, CAST(? AS DATE), cusip, filer_name, value, factor, shares, how,
                   CASE how WHEN 'near shares' THEN value WHEN 'class' THEN 0 ELSE shares * px END,
                   CASE how WHEN 'near shares' THEN value / px WHEN 'class' THEN 0 ELSE shares END
            FROM k WHERE how IS NOT NULL
            UNION ALL
            SELECT rid, cik, CAST(? AS DATE), main, filer_name, 0, factor, 0, how, value, shares FROM k WHERE how = 'class'""")
        con.execute(fix)
        con.execute("UPDATE _long SET cusip = r.cusip FROM _rowfix r WHERE _long.rowid = r.rid AND r.how = 'class' "
                    "AND r.new_shares > 0")

    @staticmethod
    def _map(con: duckdb.DuckDBPyConnection) -> int:
        periods = _periods_of(con, "_held")
        # The name is the filers' most common spelling of the CUSIP, ties to the higher text; ``min`` took the
        # alphabetically first, so one filer's typo named JPMorgan "IQVIA HLDGS INC COM" (#1832). ``_held`` has one
        # name per filer, so the holders of each spelling add up to the CUSIP's holders.
        _by_period(con, periods, "_cp", """
            SELECT cusip, period, sum(v), CAST(sum(k) AS BIGINT), arg_max(issuer_name, (issuer_name IS NOT NULL, k, issuer_name))
            FROM (SELECT cusip, period, issuer_name, sum(value) AS v, count(DISTINCT cik) AS k FROM _held
                  WHERE period = ? GROUP BY ALL)
            GROUP BY cusip, period""",
                   [("cusip", "TEXT"), ("period", "DATE"), ("value", "DOUBLE"), ("holders", "BIGINT"),
                    ("issuer_name", "TEXT")])
        _by_period(con, periods, "_m_hist", """
            SELECT c.cusip, c.period, min(h.ticker) FROM _cp c
            JOIN _sp_hist h ON h.cusip = c.cusip AND (h.valid_from IS NULL OR h.valid_from <= c.period)
                           AND (h.valid_to IS NULL OR c.period < h.valid_to)
            WHERE c.period = ? GROUP BY ALL HAVING count(DISTINCT h.ticker) = 1""",
                   [("cusip", "TEXT"), ("period", "DATE"), ("ticker", "TEXT")])
        # The current CUSIP has no period of its own: it is refused for a period in which Compustat's dated history
        # gives the CUSIP to another security (or gives it with no dates), as a reused CUSIP would be (#236).
        _by_period(con, periods, "_m_cur", f"""SELECT * FROM (
            WITH s AS (SELECT cusip, min(ticker) AS ticker, min(gvkey) AS gvkey, min(iid) AS iid FROM _sp_security
                       WHERE cusip IS NOT NULL GROUP BY ALL HAVING count(DISTINCT ticker) = 1)
            SELECT c.cusip, c.period, s.ticker,
                   s.gvkey IS NOT NULL AND EXISTS (
                       SELECT 1 FROM _owners o WHERE o.cusip = c.cusip
                       AND NOT {_OWN_LINE}
                       AND (o.efffrom IS NULL OR o.efffrom <= c.period)
                       AND (o.effthru IS NULL OR c.period <= o.effthru)) AS refused
            FROM _cp c JOIN s ON s.cusip = c.cusip WHERE c.period = ?)""",
                   [("cusip", "TEXT"), ("period", "DATE"), ("ticker", "TEXT"), ("refused", "BOOLEAN")])
        # #278: the one security Compustat gives the CUSIP to in the period, when it is exactly one spine ticker.
        _by_period(con, periods, "_m_owner", """
            SELECT c.cusip, c.period, min(s.ticker) FROM _cp c
            JOIN _owners o ON o.cusip = c.cusip AND (o.efffrom IS NULL OR o.efffrom <= c.period)
                          AND (o.effthru IS NULL OR c.period <= o.effthru)
            LEFT JOIN _sp_security s ON s.gvkey = o.gvkey AND s.iid IS NOT DISTINCT FROM o.iid
            WHERE c.period = ? GROUP BY ALL
            HAVING count(DISTINCT o.gvkey || '/' || coalesce(o.iid, '')) = 1 AND count(DISTINCT s.ticker) = 1""",
                   [("cusip", "TEXT"), ("period", "DATE"), ("ticker", "TEXT")])
        # #1562: where (2) is refused, the period's one owner (the same ``_owners`` set as ``_m_owner``) and its one
        # dated symbol then, kept only when it can name no other security: no spine or ETF ticker today, no other
        # gvkey's symbol in the period, and no other security under it in the same period. Ticker is the sum key.
        # #2273 item 11: also where no spine row holds the CUSIP today at all, a delisted security's own CUSIP (WBD,
        # 934423104: unnamed 2023q1-2026q2, about $51-53bn and 1,330 holders a quarter on the live file of 16 Dec 2026).
        _by_period(con, periods, "_m_dated", """SELECT cusip, period, tic FROM (
            WITH w AS (SELECT c.cusip, c.period, min(o.gvkey) AS gvkey, min(o.iid) AS iid,
                              bool_or(b.cusip IS NULL) AS no_cur FROM _cp c
                       LEFT JOIN _m_cur b ON b.cusip = c.cusip AND b.period = c.period
                       JOIN _owners o ON o.cusip = c.cusip AND (o.efffrom IS NULL OR o.efffrom <= c.period)
                                     AND (o.effthru IS NULL OR c.period <= o.effthru)
                       WHERE c.period = ? AND coalesce(b.refused, true) GROUP BY ALL
                       HAVING count(DISTINCT o.gvkey || '/' || coalesce(o.iid, '')) = 1),
                 span AS (SELECT max(period) AS hi FROM sec13f_filer_period),
                 d AS (SELECT w.cusip, w.period, w.gvkey, w.iid, w.no_cur, min(t.tic) AS tic FROM w
                       JOIN _sp_tic t ON t.gvkey = w.gvkey AND t.iid IS NOT DISTINCT FROM w.iid
                                     AND (t.valid_from IS NULL OR t.valid_from <= w.period)
                                     AND (t.valid_to IS NULL OR w.period < t.valid_to)
                       GROUP BY ALL HAVING count(DISTINCT t.tic) = 1),
                 -- #3198: a renamed security is one name over its whole history, the newest of the served span, as a
                 -- listed one is; its symbol of the period only where the newest is refused below (SGMO, SGMOQ)
                 newest AS (SELECT gvkey, iid, arg_max(tic, (coalesce(valid_from, DATE '1900-01-01'), tic)) AS tic
                            FROM _sp_tic, span WHERE valid_from IS NULL OR valid_from <= span.hi GROUP BY gvkey, iid),
                 c AS (SELECT cusip, period, gvkey, iid, no_cur, tic, false AS renamed FROM d
                       UNION ALL
                       SELECT d.cusip, d.period, d.gvkey, d.iid, d.no_cur, n.tic, true
                       FROM d JOIN newest n ON n.gvkey = d.gvkey AND n.iid IS NOT DISTINCT FROM d.iid AND n.tic <> d.tic)
            SELECT d.cusip, d.period, arg_max(d.tic, d.renamed) AS tic FROM c d, span
            WHERE d.tic NOT IN (SELECT ticker FROM _sp_tickers)
              -- unheld CUSIP: no other gvkey's symbol then or later in the served span, as the ticker key would join
              -- two companies' quarters (MON, DCT, DTV). The symbol's last company keeps it (#3149: UTZ, once Coca-Cola
              -- Hellenic's; VAL and ITGR); an earlier one is refused here, so the two never share it.
              AND NOT EXISTS (SELECT 1 FROM _sp_tic x WHERE x.tic = d.tic AND x.gvkey <> d.gvkey
                              AND (x.valid_from IS NULL OR x.valid_from <= CASE WHEN d.no_cur OR d.renamed THEN span.hi
                                                                                 ELSE d.period END)
                              AND (x.valid_to IS NULL OR d.period < x.valid_to))
              -- another security's symbol of the period goes before this one's newest
              AND NOT EXISTS (SELECT 1 FROM c y WHERE y.tic = d.tic AND y.period = d.period AND (d.renamed OR NOT y.renamed)
                              AND (y.gvkey <> d.gvkey OR y.iid IS DISTINCT FROM d.iid))
            GROUP BY d.cusip, d.period)""",
                   [("cusip", "TEXT"), ("period", "DATE"), ("ticker", "TEXT")])
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _m_figi AS
            SELECT f.cusip, f.ticker, s.gvkey, s.iid,
                   s.gvkey IS NOT NULL AND EXISTS (SELECT 1 FROM _owners o WHERE o.cusip = f.cusip)
                   AND NOT EXISTS (SELECT 1 FROM _owners o WHERE o.cusip = f.cusip AND {_OWN_LINE}) AS refused
            FROM (SELECT cusip, min(ticker) AS ticker FROM _figi WHERE ticker IN (SELECT ticker FROM _sp_security)
                  GROUP BY cusip HAVING count(DISTINCT ticker) = 1) f
            JOIN {SP_TICKER} s ON s.ticker = f.ticker""")
        common.create_table(con, "sec13f_cusip_map", MAP)
        _by_period(con, periods, "sec13f_cusip_map", f"""
            SELECT c.cusip, c.period,
                   -- #2273 item 11: with no spine row, OpenFIGI's present-day name goes before the dated symbol
                   coalesce(v.ticker, a.ticker, CASE WHEN NOT b.refused THEN b.ticker END, o.ticker,
                            CASE WHEN b.refused THEN d.ticker END,
                            CASE WHEN b.ticker IS NULL AND NOT f.refused THEN f.ticker END,
                            CASE WHEN b.ticker IS NULL THEN d.ticker END) AS ticker,
                   CASE WHEN v.ticker IS NOT NULL THEN '{MOVED}'
                        WHEN a.ticker IS NOT NULL THEN '{HIST}' WHEN NOT b.refused THEN '{CURRENT}'
                        WHEN o.ticker IS NOT NULL THEN '{OWNER}' WHEN b.refused AND d.ticker IS NOT NULL THEN '{DATED}'
                        WHEN b.refused THEN '{REFUSED}' WHEN NOT f.refused THEN '{FIGI}'
                        WHEN d.ticker IS NOT NULL THEN '{DATED}' WHEN f.refused THEN '{REFUSED}' END AS map_source,
                   CASE WHEN v.ticker IS NOT NULL THEN NULL
                        WHEN a.ticker IS NULL AND o.ticker IS NULL AND d.ticker IS NULL AND b.refused THEN b.ticker
                        WHEN a.ticker IS NULL AND o.ticker IS NULL AND d.ticker IS NULL AND b.ticker IS NULL
                             AND f.refused THEN f.ticker
                        END AS candidate_ticker,
                   c.issuer_name, c.value, c.holders
            FROM _cp c
            LEFT JOIN (SELECT m.cusip, m.first, m.last, min(s.ticker) AS ticker FROM _moved m
                       JOIN _sp_security s ON s.gvkey = m.gvkey AND s.iid = m.iid GROUP BY ALL
                       HAVING count(DISTINCT s.ticker) = 1) v
                   ON v.cusip = c.cusip AND c.period BETWEEN v.first AND v.last
            LEFT JOIN _m_hist a ON a.cusip = c.cusip AND a.period = c.period
            LEFT JOIN _m_cur b ON b.cusip = c.cusip AND b.period = c.period
            LEFT JOIN _m_owner o ON o.cusip = c.cusip AND o.period = c.period
            LEFT JOIN _m_dated d ON d.cusip = c.cusip AND d.period = c.period
            LEFT JOIN _m_figi f ON f.cusip = c.cusip
            WHERE c.period = ? ORDER BY c.cusip""")
        _one_per_key(con)
        return common.count(con, "sec13f_cusip_map")

    @staticmethod
    def _metrics(con: duckdb.DuckDBPyConnection) -> int:
        held = _periods_of(con, "_held")
        _by_period(con, held, "_filers", "SELECT period, count(DISTINCT cik) FROM _held WHERE period = ? GROUP BY ALL",
                   [("period", "DATE"), ("filers", "BIGINT")])
        con.execute(f"CREATE OR REPLACE TEMP TABLE _filed AS SELECT {QE} AS period, max(filed) AS filed_through "
                    f"FROM {sec13f.TABLE} WHERE status = 'ok' AND period IS NOT NULL GROUP BY ALL")
        periods = sorted({r[0] for r in con.execute("SELECT period FROM _filers UNION SELECT period FROM _filed")
                          .fetchall()})
        common.temp_rows(con, "_deadline", [("period", "DATE"), ("deadline", "DATE")],
                         [{"period": p, "deadline": filing_deadline(p)} for p in periods])
        _closed(con)
        # One position per ticker, period and filer (a ticker's CUSIPs summed).
        _by_period(con, held, "_pos", """
            SELECT m.ticker, h.period, h.cik, sum(h.shares)
            FROM _held h JOIN sec13f_cusip_map m ON m.cusip = h.cusip AND m.period = h.period
            WHERE h.period = ? AND m.ticker IS NOT NULL GROUP BY ALL""",
                   [("ticker", "TEXT"), ("period", "DATE"), ("cik", "TEXT"), ("shares", "DOUBLE")])
        _by_period(con, held, "_tot", """
            SELECT m.ticker, h.period, sum(h.shares), sum(h.value), count(DISTINCT h.cik), count(DISTINCT h.cusip),
                   CAST(date_trunc('quarter', h.period) - INTERVAL 1 DAY AS DATE)
            FROM _held h JOIN sec13f_cusip_map m ON m.cusip = h.cusip AND m.period = h.period
            WHERE h.period = ? AND m.ticker IS NOT NULL GROUP BY m.ticker, h.period""",
                   [("ticker", "TEXT"), ("period", "DATE"), ("shares", "DOUBLE"), ("value", "DOUBLE"),
                    ("holders", "BIGINT"), ("cusips", "BIGINT"), ("prev_period", "DATE")])
        # Top 10 and HHI count a filer family as one holder (#925; avo, 16 Nov 2026, Q18 A, and 21 Nov 2026): two
        # Vanguard filers are one Vanguard there, and in the type views' holder counts. The ticker's own ``holders``,
        # breadth and the flows stay per filer.
        _families(con)
        _by_period(con, held, "_shape", """
            SELECT p.ticker, p.period, sum(p.shares) FILTER (WHERE p.rn <= 10),
                   sum(CASE WHEN t.shares > 0 THEN pow(p.shares / t.shares, 2) END)
            FROM (SELECT *, row_number() OVER (PARTITION BY ticker, period ORDER BY shares DESC, holder) AS rn
                  FROM (SELECT x.ticker, x.period, coalesce(f.family_cik, ltrim(x.cik, '0')) AS holder,
                               sum(x.shares) AS shares
                        FROM _pos x LEFT JOIN _family f ON f.cik = ltrim(x.cik, '0')
                        WHERE x.period = ? GROUP BY ALL)) p
            JOIN _tot t ON t.ticker = p.ticker AND t.period = p.period GROUP BY ALL""",
                   [("ticker", "TEXT"), ("period", "DATE"), ("top10", "DOUBLE"), ("h", "DOUBLE")])
        _successions(con)
        # Each filer's position against its position in the calendar quarter before (FULL JOIN: new and exited),
        # per quarter a pair lands in: a quarter held, or the one after it. A filer succeeded in a quarter (``_succ``)
        # is its successor in the quarter before, so the two are one filer across the hand-over (#776).
        nxt = "CAST(date_trunc('quarter', period) + INTERVAL 6 MONTH - INTERVAL 1 DAY AS DATE)"
        pairs = sorted({r[0] for r in con.execute(f"SELECT period FROM _pos UNION SELECT {nxt} FROM _pos").fetchall()})
        _by_period(con, pairs, "_pairs", f"""
            SELECT coalesce(a.ticker, b.ticker), coalesce(a.period, b.next_period), coalesce(a.cik, b.cik),
                   a.shares, b.shares
            FROM (SELECT * FROM _pos WHERE period = ?) a
            FULL OUTER JOIN (SELECT ticker, coalesce(s.successor, q.cik) AS cik, sum(q.shares) AS shares,
                                    q.next_period
                             FROM (SELECT ticker, cik, shares, {nxt} AS next_period FROM _pos) q
                             LEFT JOIN _succ s ON s.predecessor = q.cik AND s.period = q.next_period
                             WHERE q.next_period = ? GROUP BY ALL) b
              ON a.ticker = b.ticker AND a.cik = b.cik AND a.period = b.next_period""",
                   [("ticker", "TEXT"), ("period", "DATE"), ("cik", "TEXT"), ("now_s", "DOUBLE"), ("prev_s", "DOUBLE")])
        # An exit may not be a sale: the filer left holdings out under confidential treatment, or has no holdings
        # report for the quarter (not filed yet, a notice that another manager reports them, or no longer filing).
        # Only a filer with a holdings report in both quarters trades (#732): ``c`` is its report of the quarter,
        # ``cp`` of the quarter before; a filer missing one of them started or stopped reporting.
        # The buys and sells take the quarter before on this quarter's share basis (#253, ``_split``).
        _splits(con)
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _flow AS
            SELECT p.ticker, p.period,
                   count(*) FILTER (WHERE p.prev_s IS NULL AND p.reported_before) AS new_holders,
                   count(*) FILTER (WHERE p.now_s IS NULL AND p.reported) AS exited_holders,
                   count(*) FILTER (WHERE p.now_s IS NULL AND p.omitted) AS exited_confidential,
                   count(*) FILTER (WHERE p.now_s IS NULL AND NOT p.reported) AS exited_no_filing,
                   coalesce(sum(greatest(coalesce(p.now_s, 0) - coalesce(p.prev_adj, 0), 0))
                            FILTER (WHERE p.reported AND p.reported_before), 0) AS buy,
                   coalesce(sum(greatest(coalesce(p.prev_adj, 0) - coalesce(p.now_s, 0), 0))
                            FILTER (WHERE p.reported AND p.reported_before), 0) AS sell,
                   count(*) FILTER (WHERE p.prev_s IS NULL AND NOT p.reported_before) AS started_filers,
                   coalesce(sum(p.now_s) FILTER (WHERE p.prev_s IS NULL AND NOT p.reported_before), 0)
                       AS started_shares,
                   coalesce(sum(p.prev_s) FILTER (WHERE p.now_s IS NULL AND NOT p.reported), 0) AS stopped_shares
            FROM ({_PAIRS}) p GROUP BY ALL""")
        _newly_reportable(con)
        return common.create_table(con, "sec13f_ticker_period", TICKER, f"""
            SELECT t.ticker, t.period, t.shares, t.value, t.holders,
                   CASE WHEN t.shares > 0 THEN round(s.top10 / t.shares * 100, 2) END AS top10_pct,
                   CASE WHEN t.shares > 0 THEN round(s.h * 10000, 1) END AS hhi,
                   CASE WHEN pf.filers IS NOT NULL AND nr.ticker IS NULL THEN fl.new_holders END AS new_holders,
                   CASE WHEN pf.filers IS NOT NULL AND nr.ticker IS NULL THEN fl.exited_holders END AS exited_holders,
                   CASE WHEN pf.filers IS NOT NULL THEN fl.exited_confidential END AS exited_confidential,
                   CASE WHEN pf.filers IS NOT NULL THEN fl.exited_no_filing END AS exited_no_filing,
                   CASE WHEN pf.filers IS NOT NULL AND nr.ticker IS NULL THEN round(fl.buy, 1) END AS buy_flow,
                   CASE WHEN pf.filers IS NOT NULL AND nr.ticker IS NULL THEN round(fl.sell, 1) END AS sell_flow,
                   CASE WHEN pf.filers IS NOT NULL THEN fl.started_filers END AS started_filers,
                   CASE WHEN pf.filers IS NOT NULL THEN round(fl.started_shares, 1) END AS started_shares,
                   CASE WHEN pf.filers IS NOT NULL THEN round(fl.stopped_shares, 1) END AS stopped_shares,
                   round(t.holders * 100.0 / f.filers, 4) AS breadth,
                   CASE WHEN pf.filers IS NOT NULL AND nr.ticker IS NULL
                        THEN round(round(t.holders * 100.0 / f.filers, 4)
                        - round(coalesce(pt.holders, 0) * 100.0 / pf.filers, 4), 4) END AS breadth_chg,
                   t.prev_period, f.filers, t.cusips, d.deadline AS filing_deadline, fd.filed_through,
                   cl.closed, '{NAME}' AS source
            FROM _tot t
            JOIN _shape s ON s.ticker = t.ticker AND s.period = t.period
            JOIN _filers f ON f.period = t.period
            LEFT JOIN _filers pf ON pf.period = t.prev_period
            LEFT JOIN _tot pt ON pt.ticker = t.ticker AND pt.period = t.prev_period
            LEFT JOIN _flow fl ON fl.ticker = t.ticker AND fl.period = t.period
            LEFT JOIN _reportable nr ON nr.ticker = t.ticker AND nr.period = t.period
            LEFT JOIN _deadline d ON d.period = t.period
            LEFT JOIN _filed fd ON fd.period = t.period
            LEFT JOIN _closed cl ON cl.period = t.period
            ORDER BY t.ticker, t.period""")

    @staticmethod
    def _periods(con: duckdb.DuckDBPyConnection) -> int:
        return common.create_table(con, "sec13f_periods", PERIODS, f"""
            SELECT f.period, f.filers, a.filings_active, v.value_total, coalesce(v.value_mapped, 0) AS value_mapped,
                   CASE WHEN v.value_total > 0 THEN round(coalesce(v.value_mapped, 0) / v.value_total, 4)
                   END AS coverage,
                   v.unmapped_cusips, v.refused_value, r.rescaled_filers, d.deadline AS filing_deadline,
                   fd.filed_through, cl.data_set, cl.data_set_seen, cl.closed
            FROM _filers f
            LEFT JOIN (SELECT period, count(DISTINCT accession) AS filings_active FROM _long GROUP BY ALL) a
                   ON a.period = f.period
            LEFT JOIN (SELECT period, sum(value) AS value_total,
                              sum(value) FILTER (WHERE ticker IS NOT NULL) AS value_mapped,
                              count(*) FILTER (WHERE ticker IS NULL) AS unmapped_cusips,
                              coalesce(sum(value) FILTER (WHERE map_source = '{REFUSED}'), 0) AS refused_value
                       FROM sec13f_cusip_map GROUP BY ALL) v ON v.period = f.period
            LEFT JOIN (SELECT period, count(*) FILTER (WHERE value_factor <> 1) AS rescaled_filers
                       FROM sec13f_filer_period GROUP BY ALL) r ON r.period = f.period
            LEFT JOIN _deadline d ON d.period = f.period
            LEFT JOIN _filed fd ON fd.period = f.period
            LEFT JOIN _closed cl ON cl.period = f.period
            ORDER BY f.period""")

    @staticmethod
    def _types(con: duckdb.DuckDBPyConnection, snap: str) -> int:
        """``sec13f_type_holdings``: per investor type and quarter, the type's ``TYPE_TOP`` largest tickers by the
        value its filers hold, each with its share of the type's mapped portfolio, and the rest as one row with
        ``ticker`` NULL (#760). The types are the newest ``uw_institution`` snapshot's tags, matched on the CIK with
        its zeros dropped (UW pads to ten digits, a 13F filing does not), plus ``all``; without the table only
        ``all`` is served (``_tags``)."""
        common.create_table(con, "sec13f_type_holdings", TYPES)
        _by_period(con, _periods_of(con, "_held"), "sec13f_type_holdings", f"""
            WITH {_TYPE_POS},
                 v AS (SELECT tg.tag, pos.period, pos.ticker, sum(pos.value) AS value,
                              count(DISTINCT pos.family) AS holders
                       FROM pos JOIN tg ON tg.cik = pos.cik GROUP BY ALL),
                 t AS (SELECT tg.tag, sum(pos.value) AS type_value, count(DISTINCT pos.family) AS type_filers
                       FROM pos JOIN tg ON tg.cik = pos.cik GROUP BY ALL),
                 r AS (SELECT *, row_number() OVER (PARTITION BY tag ORDER BY value DESC, ticker) AS rn FROM v),
                 o AS (SELECT tag, period, ticker, rn, value, holders FROM r WHERE rn <= {TYPE_TOP}
                       UNION ALL
                       SELECT tag, min(period), NULL, NULL, sum(value), NULL FROM r WHERE rn > {TYPE_TOP}
                       GROUP BY tag)
            SELECT o.tag, o.period, o.ticker, o.rn, o.value, o.holders, round(o.value / t.type_value * 100, 4),
                   t.type_value, t.type_filers, {snap}
            FROM o JOIN t ON t.tag = o.tag""")
        return common.count(con, "sec13f_type_holdings")

    @staticmethod
    def _type_sector(con: duckdb.DuckDBPyConnection, snap: str) -> int:
        """``sec13f_type_sector``: per investor type, quarter and the spine's sector of each ticker (today's;
        ``Unclassified`` where the spine has none), the value the type's filers hold there and its share (%) of the
        type's mapped portfolio, the same portfolio ``sec13f_type_holdings`` splits by name (#788 A2)."""
        common.create_table(con, "sec13f_type_sector", TYPE_SECTOR)
        _by_period(con, _periods_of(con, "_held"), "sec13f_type_sector", f"""
            WITH {_TYPE_POS},
                 v AS (SELECT tg.tag, pos.period, coalesce(s.sector, '{UNCLASSIFIED}') AS sector,
                              sum(pos.value) AS value, count(DISTINCT pos.ticker) AS tickers,
                              count(DISTINCT pos.family) AS filers
                       FROM pos JOIN tg ON tg.cik = pos.cik LEFT JOIN _sp_sector s ON s.ticker = pos.ticker
                       GROUP BY ALL)
            SELECT tag, period, sector, value, round(value / sum(value) OVER (PARTITION BY tag) * 100, 4), tickers,
                   filers, {snap}
            FROM v""")
        return common.count(con, "sec13f_type_sector")

    @staticmethod
    def _type_flow(con: duckdb.DuckDBPyConnection, snap: str) -> int:
        """``sec13f_type_flow``: per investor type and quarter, the dollars its filers bought and sold (#788 A2).
        Per filer and ticker the change in shares against the quarter before, split-adjusted as the ticker flows
        are (``_PAIRS``), times the quarter's 13F price of the ticker (value over shares); a name every holder left
        takes the quarter before's price, put on the quarter's basis. Only filers that reported both quarters trade
        (#732); ``filers`` counts them. A ticker that became reportable in the quarter, or stopped being it, adds no
        dollars (#2664, #2849). A quarter whose quarter before the store does not hold has no row."""
        common.create_table(con, "sec13f_type_flow", TYPE_FLOW)
        _by_period(con, _periods_of(con, "_pairs"), "sec13f_type_flow", f"""
            WITH d AS MATERIALIZED (
                     SELECT p.period, p.cik, CASE WHEN nr.ticker IS NULL THEN
                                   (coalesce(p.now_s, 0) - coalesce(p.prev_adj, 0))
                                   * coalesce(t.value / nullif(t.shares, 0),
                                              pt.value / nullif(pt.shares, 0) / p.split_ratio)
                                   END AS usd
                     FROM ({_PAIRS}) p
                     LEFT JOIN _tot t ON t.ticker = p.ticker AND t.period = p.period
                     LEFT JOIN _tot pt ON pt.ticker = p.ticker AND pt.period = {PREV}
                     LEFT JOIN _reportable nr ON nr.ticker = p.ticker AND nr.period = p.period
                     WHERE p.period = ? AND p.reported AND p.reported_before),
                 tg AS (SELECT cik, tag FROM _tag UNION ALL SELECT DISTINCT cik, '{ALL_TYPE}' FROM d)
            SELECT tg.tag, d.period, round(coalesce(sum(d.usd) FILTER (WHERE d.usd > 0), 0), 1),
                   round(coalesce(-sum(d.usd) FILTER (WHERE d.usd < 0), 0), 1),
                   round(coalesce(sum(d.usd), 0), 1), count(DISTINCT d.cik), {snap}
            FROM d JOIN tg ON tg.cik = d.cik GROUP BY tg.tag, d.period""")
        return common.count(con, "sec13f_type_flow")

    @staticmethod
    def _tags(con: duckdb.DuckDBPyConnection, as_of: date) -> str:
        """``_tag(cik, tag)`` (TEMP, one row per filer and tag) and the served ``sec13f_filer_type`` (each row with
        its ``origin``) from UW's newest ``uw_institution`` snapshot together with our own labels (#1653): Form ADV
        private-fund types (``sec/adv``), ``public_companies`` and ``biotech`` from the 13F book and the spine, and
        ``13d_filer`` from Schedule 13D. Returns UW's snapshot day as a SQL literal (NULL without the table), which
        the type tables carry as before."""
        _empty(con, "_tag_src", [("cik", "TEXT"), ("tag", "TEXT"), ("origin", "TEXT")])
        filers = "(SELECT DISTINCT cik, ltrim(cik, '0') AS bare FROM sec13f_filer_period)"
        table, snapshot = uw_frozen.TABLE, None
        if common.has_table(con, table):
            snapshot = con.execute(f"SELECT max(snapshot_date) FROM {table}").fetchone()[0]
        if snapshot is not None:
            con.execute(f"""INSERT INTO _tag_src
                SELECT DISTINCT k.cik, u.tag, '{ORIGIN_UW}'
                FROM (SELECT ltrim(cik, '0') AS bare, unnest(tags) AS tag FROM {table}
                      WHERE snapshot_date = ? AND tags IS NOT NULL) u
                JOIN {filers} k ON k.bare = u.bare
                WHERE u.tag IS NOT NULL AND u.tag <> '{ALL_TYPE}'""", [snapshot])
        if adv.adviser_path().exists() and adv.filer_path().exists():
            # The filer's adviser: by the CRD on its cover page, else its SEC number there, else the ADV's CIK#.
            narrow = {"hedge": f" AND (coalesce(a.exempt, false) OR coalesce(a.raum, 0) = 0 "
                               f"OR coalesce(a.private_gav, 0) >= {HEDGE_PRIVATE_SHARE} * a.raum)"}
            flags = " UNION ALL ".join(f"SELECT m.cik, '{tag}' FROM m JOIN a ON a.crd = m.crd "
                                       f"WHERE a.{flag}{narrow.get(flag, '')}" for flag, tag in ADV_TAGS.items())
            con.execute(f"""INSERT INTO _tag_src
                WITH a AS (SELECT * FROM read_parquet({base.sql_path(adv.adviser_path())})),
                     f AS (SELECT * FROM read_parquet({base.sql_path(adv.filer_path())})),
                     by_sec AS (SELECT sec_number, min(crd) AS crd FROM a WHERE sec_number IS NOT NULL GROUP BY 1),
                     by_cik AS (SELECT cik, min(crd) AS crd FROM a WHERE cik IS NOT NULL GROUP BY 1),
                     m AS (SELECT k.cik, coalesce(a1.crd, s.crd, c.crd) AS crd FROM {filers} k
                           LEFT JOIN f ON f.cik = k.bare LEFT JOIN a a1 ON a1.crd = f.crd
                           LEFT JOIN by_sec s ON s.sec_number = f.sec_number LEFT JOIN by_cik c ON c.cik = k.bare)
                SELECT DISTINCT cik, tag, '{ORIGIN_ADV}' FROM ({flags}) x(cik, tag)""")
        # Per issuer, not per spine row: a bank's preferred, ETN or note line carries no sector, and one such row let
        # JPM, BAC, GS and BMO through (26 filers, $5.70T of the tag's $6.02T on 2026-06-30, v8 after-snapshot).
        con.execute(f"""INSERT INTO _tag_src
            SELECT DISTINCT k.cik, 'public_companies', '{ORIGIN_13F}' FROM {filers} k
            JOIN (SELECT cik FROM _sp_issuer GROUP BY cik
                  HAVING NOT bool_or(coalesce(sector, '') = '{PUBLIC_EXCLUDED}')) i ON i.cik = k.bare""")
        sics = ", ".join(f"'{s}'" for s in BIOTECH_SIC)
        # #2273 item 23: the filer's newest quarter is read from ``sec13f_filer_period`` (merged, every quarter), not
        # from ``_held``, which a per-quarter derive fills with the quarters it reads only; a filer whose newest quarter
        # is not read keeps the label the live file gave it (shortcut: its SIC share is the one of that derive).
        con.execute(f"""INSERT INTO _tag_src
            WITH last AS (SELECT cik, max(period) AS period FROM sec13f_filer_period GROUP BY cik),
                 book AS (SELECT h.cik, m.ticker, sum(h.value) AS value FROM _held h
                          JOIN last l ON l.cik = h.cik AND l.period = h.period
                          JOIN sec13f_cusip_map m ON m.cusip = h.cusip AND m.period = h.period
                          -- #2452: a delisted symbol named by Compustat's dated owner has no spine row, so no SIC:
                          -- it would sit in the share's denominator only (v13 named 233,922 such rows, 6 labels went)
                          WHERE m.ticker IS NOT NULL AND m.map_source IS DISTINCT FROM '{DATED}'
                          GROUP BY ALL HAVING sum(h.value) > 0),
                 bio AS (SELECT b.cik, sum(b.value) FILTER (WHERE s.sic IN ({sics})) AS bio_value,
                                count(DISTINCT b.ticker) FILTER (WHERE s.sic IN ({sics})) AS bio_names,
                                sum(b.value) AS value
                         FROM book b LEFT JOIN (SELECT ticker, min(sic) AS sic FROM _sp_issuer GROUP BY 1) s
                              ON s.ticker = b.ticker GROUP BY b.cik)
            SELECT cik, 'biotech', '{ORIGIN_13F}' FROM bio
            WHERE bio_names >= {BIOTECH_NAMES} AND bio_value >= {BIOTECH_SHARE} * value""")
        if common.has_table(con, f"_was_{FILER_TYPE_TABLE}"):
            con.execute(f"""INSERT INTO _tag_src
                SELECT DISTINCT w.cik, 'biotech', '{ORIGIN_13F}' FROM _was_{FILER_TYPE_TABLE} w
                JOIN (SELECT cik, max(period) AS period FROM sec13f_filer_period GROUP BY cik) l ON l.cik = w.cik
                WHERE w.tag = 'biotech' AND w.origin = '{ORIGIN_13F}'
                  AND l.period NOT IN (SELECT DISTINCT period FROM _held)""")
        if common.has_table(con, "beneficial_ownership"):
            con.execute(f"""INSERT INTO _tag_src
                SELECT DISTINCT k.cik, '{D13_TAG}', '{ORIGIN_13D}' FROM {filers} k
                JOIN (SELECT ltrim(filer_cik, '0') AS bare FROM beneficial_ownership
                      WHERE form LIKE '%13D%' AND filed >= DATE '{D13_SINCE}' AND issuer_cik IS NOT NULL
                      GROUP BY 1 HAVING count(DISTINCT issuer_cik) >= {D13_ISSUERS}) d ON d.bare = k.bare""")
        _empty(con, "_tag", [("cik", "TEXT"), ("tag", "TEXT")])
        con.execute("INSERT INTO _tag SELECT DISTINCT cik, tag FROM _tag_src")
        snap = f"DATE '{snapshot}'" if snapshot is not None else "CAST(NULL AS DATE)"
        con.execute(f"DROP TABLE IF EXISTS {FILER_TYPE_TABLE}")
        common.create_table(con, FILER_TYPE_TABLE, FILER_TYPE, f"""
            SELECT cik, tag, origin, CASE WHEN origin = '{ORIGIN_UW}' THEN {snap} ELSE DATE '{as_of}' END AS as_of
            FROM _tag_src ORDER BY cik, tag, origin""")
        return snap

    @staticmethod
    def _breaks(con: duckdb.DuckDBPyConnection, as_of: date) -> int:
        """``sec13f_filer_breaks``: per ticker and **settled** quarter (closed: the SEC data set holding its deadline
        is listed, ``_closed``; where no listing is read yet, its deadline is before ``as_of``. The one rule the
        reader's ``complete`` follows, #732 F3. A quarter still arriving has every filer not yet filed in it), each filer holding the ticker that started reporting (no
        holdings report in the quarter before, one now) or stopped (one before, none now), with its shares. Only a
        quarter whose quarter before is in the store: before the store's first quarter nothing is known (#732).
        A ticker of ``_reportable`` has one row more, of kind ``reportable`` with no filer (#2664)."""
        common.create_table(con, "sec13f_filer_breaks", BREAKS)
        con.execute(f"""INSERT INTO sec13f_filer_breaks
            SELECT p.ticker, p.period, p.cik, coalesce(fn.filer_name, fb.filer_name),
                   CASE WHEN p.prev_s IS NULL THEN '{STARTED}' ELSE '{STOPPED}' END, coalesce(p.now_s, p.prev_s)
            FROM _pairs p
            JOIN _filers f ON f.period = p.period
            JOIN _filers pf ON pf.period = {PREV}
            JOIN _deadline d ON d.period = p.period
            LEFT JOIN _closed cl ON cl.period = p.period
            LEFT JOIN _conf c ON c.cik = p.cik AND c.period = p.period
            LEFT JOIN (SELECT cik, period FROM _conf
                       UNION SELECT DISTINCT successor, {PREV} FROM _succ p) cp
                   ON cp.cik = p.cik AND cp.period = {PREV}
            LEFT JOIN sec13f_filer_period fn ON fn.cik = p.cik AND fn.period = p.period
            LEFT JOIN sec13f_filer_period fb ON fb.cik = p.cik AND fb.period = {PREV}
            WHERE coalesce(cl.closed, d.deadline < ?)
              AND ((p.prev_s IS NULL AND cp.cik IS NULL) OR (p.now_s IS NULL AND c.cik IS NULL))
            UNION ALL
            SELECT r.ticker, r.period, '', NULL, '{REPORTABLE}', t.shares
            FROM _reportable r JOIN _tot t ON t.ticker = r.ticker AND t.period = r.period
            JOIN _deadline d ON d.period = r.period
            LEFT JOIN _closed cl ON cl.period = r.period
            WHERE coalesce(cl.closed, d.deadline < ?)
            ORDER BY 1, 2, 5, 6 DESC, 3""", [as_of, as_of])
        return common.count(con, "sec13f_filer_breaks")

    @staticmethod
    def _replaced_lines(con: duckdb.DuckDBPyConnection, as_of: date) -> list[tuple[str, str, str]]:
        """``line_replaced`` (#2997: TEVA read as 588 million shares bought), by the first word of the issuer's name.
        The old line must have lost nine in ten of its holders and the new one have about as many (TEVA: 680 to 24, and
        590): the first word alone listed New Gold for TDAY. It only reports; nothing is joined without LINE_MOVES."""
        word = "regexp_extract(regexp_replace(upper(issuer_name), '^THE ', ''), '[A-Z0-9]+')"
        return [("line_replaced", ticker,
                 f"{period}: {holders} holder(s) after {before or 0}, and {cusip} ({issuer}), which no source names, had "
                 f"{old} the quarter before: if one replaced the other, add it to LINE_MOVES")
                for ticker, period, holders, before, cusip, issuer, old in con.execute(f"""
                WITH q AS (SELECT coalesce(max(period) FILTER (WHERE filing_deadline < ?), max(period)) AS period
                           FROM sec13f_periods),
                     p AS (SELECT period, {PREV} AS prev FROM q p),
                     n AS (SELECT t.ticker, t.period, p.prev, t.holders, b.holders AS before
                           FROM sec13f_ticker_period t JOIN p ON p.period = t.period
                           LEFT JOIN sec13f_ticker_period b ON b.ticker = t.ticker AND b.period = p.prev
                           WHERE t.holders >= {REPLACED_HOLDERS} AND coalesce(b.holders, 0) <= {REPLACED_BEFORE}),
                     w AS (SELECT DISTINCT n.*, {word} AS word FROM n JOIN sec13f_cusip_map m
                           ON m.ticker = n.ticker AND m.period = n.period),
                     o AS (SELECT m.cusip, m.period, m.issuer_name, m.holders, {word.replace("issuer", "m.issuer")} AS word
                           FROM sec13f_cusip_map m JOIN p ON p.prev = m.period
                           LEFT JOIN sec13f_cusip_map k ON k.cusip = m.cusip AND k.period = p.period
                           WHERE m.ticker IS NULL AND m.holders >= {REPLACED_HOLDERS}
                             AND coalesce(k.holders, 0) <= m.holders / 10)
                SELECT w.ticker, w.period, w.holders, w.before, o.cusip, o.issuer_name, o.holders
                FROM w JOIN o ON o.period = w.prev AND o.word = w.word
                WHERE w.word <> '' AND w.holders BETWEEN o.holders / 2 AND o.holders * 2
                QUALIFY row_number() OVER (PARTITION BY w.ticker ORDER BY o.holders DESC, o.cusip) = 1
                ORDER BY w.ticker""", [as_of]).fetchall()]

    @staticmethod
    def _issues(con: duckdb.DuckDBPyConnection, as_of: date) -> list[tuple[str, str, str]]:
        found = []
        # The owners named are the other securities that refused it: for the current CUSIP those holding it in a
        # refused period, for OpenFIGI's ticker every holder Compustat gives (that refusal carries no period).
        for cusip, ticker, periods, value, owners, gvkey, iid, current in con.execute(f"""
                WITH r AS (SELECT m.cusip, m.period, m.value, m.candidate_ticker, s.gvkey, s.iid,
                                  coalesce(b.refused, false) AS cur
                           FROM sec13f_cusip_map m LEFT JOIN {SP_TICKER} s ON s.ticker = m.candidate_ticker
                           LEFT JOIN _m_cur b ON b.cusip = m.cusip AND b.period = m.period
                           WHERE m.map_source = '{REFUSED}'),
                     w AS (SELECT r.cusip, string_agg(DISTINCT o.gvkey || '/' || coalesce(o.iid, '?'), ', '
                                                      ORDER BY 1) AS owners
                           FROM r JOIN _owners o ON o.cusip = r.cusip
                            AND NOT (o.gvkey = r.gvkey AND o.iid IS NOT DISTINCT FROM r.iid)
                            AND (NOT r.cur OR ((o.efffrom IS NULL OR o.efffrom <= r.period)
                                               AND (o.effthru IS NULL OR r.period <= o.effthru)))
                           GROUP BY r.cusip)
                SELECT r.cusip, any_value(r.candidate_ticker), count(DISTINCT r.period), sum(r.value),
                       any_value(w.owners), any_value(r.gvkey), any_value(r.iid), bool_or(r.cur)
                FROM r LEFT JOIN w ON w.cusip = r.cusip GROUP BY r.cusip ORDER BY r.cusip""").fetchall():
            names = "the spine's current CUSIP names" if current else "OpenFIGI names"
            when = " in those periods" if current else ""
            found.append(("cusip_owner_differs", cusip,
                          f"{names} {ticker} ({gvkey}/{iid}); Compustat gives the CUSIP to {owners}{when}: "
                          f"{periods} period(s), ${value or 0:,.0f} kept unnamed"))
        for cusip, period, issuer, value, holders in con.execute(f"""
                SELECT cusip, period, issuer_name, value, holders FROM sec13f_cusip_map
                WHERE period = (SELECT coalesce(max(period) FILTER (WHERE filing_deadline < ?), max(period))
                                FROM sec13f_periods) AND map_source IS NULL
                ORDER BY value DESC NULLS LAST, cusip LIMIT {UNMAPPED_TOP}""", [as_of]).fetchall():
            found.append(("cusip_unmapped_large", cusip,
                          f"{period}: {issuer or '?'}, ${value or 0:,.0f} held by {holders} filer(s); "
                          f"no spine source names it"))
        found += OwnershipServe._replaced_lines(con, as_of)
        for cik, period, name, factor, ratio, names, value in con.execute(f"""
                SELECT cik, period, filer_name, value_factor, median_ratio, names, value FROM sec13f_filer_period
                WHERE value_factor <> 1 ORDER BY abs(value - value / value_factor) DESC, cik, period
                LIMIT {RESCALED_TOP}""").fetchall():
            how = (f"read in {'thousands' if factor < 1e6 else 'millions'}" if factor > 1
                   else f"read as {1 / factor:,.0f} times too high")
            found.append(("value_rescaled", f"{cik}|{period}",
                          f"{name or cik}, {period}: VALUE {how} (median ratio {ratio:g} to the 13F's own prices over "
                          f"{names} names): ${value / factor:,.0f} read as ${value:,.0f}"))
        for cik, period, name, ratio, names, value in con.execute(f"""
                SELECT cik, period, filer_name, median_ratio, names, value FROM sec13f_filer_period
                WHERE value_factor = 1 AND names >= {MIN_NAMES} AND (median_ratio > 3 OR median_ratio < 1.0 / 3)
                ORDER BY value DESC, cik, period LIMIT {RESCALED_TOP}""").fetchall():
            found.append(("value_suspect", f"{cik}|{period}",
                          f"{name or cik}, {period}: VALUE per share at {ratio:g} times the 13F's own prices over "
                          f"{names} names, left as filed (${value:,.0f}): VALUE or share counts wrong"))
        for cik, period, cusip, name, old, new in con.execute(f"""
                SELECT cik, period, cusip, filer_name, old_value, new_value FROM _rowfix
                WHERE how IN ('value', 'near value')
                ORDER BY abs(old_value - new_value) DESC, cik, period, cusip LIMIT {ROWS_TOP}""").fetchall():
            found.append(("value_row_replaced", f"{cik}|{period}|{cusip}",
                          f"{name or cik}, {period}, {cusip}: ${old:,.0f} read at the 13F's own price, ${new:,.0f}"))
        for cik, period, cusip, name, old, new, value in con.execute(f"""
                SELECT cik, period, cusip, filer_name, old_shares, new_shares, new_value FROM _rowfix
                WHERE how NOT IN ('value', 'near value', 'class')
                ORDER BY old_shares / new_shares * new_value DESC, cik, period, cusip LIMIT {ROWS_TOP}""").fetchall():
            found.append(("share_row_replaced", f"{cik}|{period}|{cusip}",
                          f"{name or cik}, {period}, {cusip}: {old:,.0f} shares read as {new:,.0f} (${value:,.0f})"))
        for cik, period, cusip, name, other, shares, value in con.execute(f"""
                SELECT a.cik, a.period, a.cusip, a.filer_name, b.cusip, b.new_shares, b.new_value
                FROM _rowfix a JOIN _rowfix b USING (rid) WHERE a.how = 'class' AND a.new_shares = 0 AND b.new_shares > 0
                ORDER BY b.new_value DESC, a.cik, a.period, a.cusip, b.new_shares LIMIT {ROWS_TOP}""").fetchall():
            found.append(("class_row_moved", f"{cik}|{period}|{cusip}",
                          f"{name or cik}, {period}, {cusip}: {shares:,.0f} shares (${value:,.0f}) at the price of {other}, "
                          f"the issuer's main line: counted there"))
        listed = base.sql_path(sec13f_list.parquet_path())
        if sec13f_list.parquet_path().exists():
            for period, quarter, n, cusips, value, total, cusip, issuer in con.execute(f"""
                    -- an option's own CUSIP (a row of its own since 2026 Q1) is not the share's (#2849)
                    WITH l AS (SELECT DISTINCT quarter, cusip FROM read_parquet({listed})
                               WHERE coalesce(description, '') NOT IN ('CALL', 'PUT')),
                         m AS (SELECT period, strftime(period, '%Y') || 'q' || CAST(quarter(period) AS TEXT) AS quarter,
                                      cusip, issuer_name, coalesce(value, 0) AS value FROM sec13f_cusip_map)
                    SELECT m.period, m.quarter, count(*) FILTER (WHERE l.cusip IS NULL), count(*),
                           sum(m.value) FILTER (WHERE l.cusip IS NULL), sum(m.value),
                           arg_max(m.cusip, m.value) FILTER (WHERE l.cusip IS NULL),
                           arg_max(m.issuer_name, m.value) FILTER (WHERE l.cusip IS NULL)
                    FROM m LEFT JOIN l ON l.quarter = m.quarter AND l.cusip = m.cusip
                    WHERE m.quarter IN (SELECT quarter FROM l)
                    GROUP BY m.period, m.quarter ORDER BY m.period""").fetchall():
                if n:
                    found.append(("cusip_not_listed", str(period),
                                  f"{period}: {n:,} of {cusips:,} CUSIP(s), ${value or 0:,.0f} of ${total or 0:,.0f} "
                                  f"({(value or 0) / total * 100 if total else 0:.2f}%), not on the 13(f) list "
                                  f"{quarter}; the largest {cusip} ({issuer or '?'})"))
        for day, n, acc, why in con.execute(f"""
                SELECT index_day, count(*), min(accession), any_value(detail) FROM {sec13f.TABLE}
                WHERE status = 'unparsed' GROUP BY index_day ORDER BY index_day""").fetchall():
            found.append(("filings_unparsed", str(day), f"{n} 13F filing(s) unparsed, e.g. {acc}: {why}"))
        return found

    @staticmethod
    def _filer_holdings(con: duckdb.DuckDBPyConnection) -> int:
        """``sec13f_filer_holdings``: per filer and quarter its ``FILER_TOP`` largest named tickers by value (a
        ticker's CUSIPs summed), each with its ``weight`` in percent of the filer's whole long-equity book, and one
        row with no ticker for the rest of the book (unnamed CUSIPs included), so the weights add up to 100 (#928)."""
        common.create_table(con, "sec13f_filer_holdings", FILER_HOLDINGS)
        _by_period(con, _periods_of(con, "_held"), "sec13f_filer_holdings", f"""
            WITH v AS (SELECT h.cik, h.period, m.ticker, sum(h.shares) AS shares, sum(h.value) AS value
                       FROM _held h LEFT JOIN sec13f_cusip_map m ON m.cusip = h.cusip AND m.period = h.period
                       WHERE h.period = ? AND h.value > 0 GROUP BY ALL),
                 b AS (SELECT cik, period, sum(value) AS book FROM v GROUP BY ALL),
                 r AS (SELECT *, row_number() OVER (PARTITION BY cik ORDER BY value DESC, ticker) AS rk
                       FROM v WHERE ticker IS NOT NULL),
                 top AS (SELECT * FROM r WHERE rk <= {FILER_TOP}),
                 rest AS (SELECT b.cik, b.period, b.book - coalesce(sum(top.value), 0) AS value, b.book
                          FROM b LEFT JOIN top ON top.cik = b.cik GROUP BY b.cik, b.period, b.book)
            SELECT top.cik, top.period, top.ticker, top.shares, top.value, top.value * 100 / b.book, top.rk
            FROM top JOIN b ON b.cik = top.cik
            UNION ALL
            SELECT cik, period, NULL, NULL, value, value * 100 / book, NULL FROM rest WHERE value > book * 1e-9
            ORDER BY 1, 2, 7 NULLS LAST""")
        return common.count(con, "sec13f_filer_holdings")

    @staticmethod
    def _corrected(con: duckdb.DuckDBPyConnection) -> int:
        """``sec13f_corrected``: per ticker, quarter and filer the lines ``_far_rows`` corrected, summed: ``shares`` and
        ``value`` as every other table counts them, ``filed_shares`` and ``filed_value`` as the filing had them, and
        ``how``, each rule that read them (#3167). The filer's own factor alone is no correction of a line: the filed VALUE
        is read with it or as it stands in the filing, whichever is nearer the value counted, and a line in dollars of a
        filer read in thousands goes back to what was filed, so it has no row where the two are within ``AS_FILED``. A line
        counted under another CUSIP (``class``) is 0 now under the one filed, and was 0 under the other."""
        return common.create_table(con, "sec13f_corrected", CORRECTED, f"""
            SELECT m.ticker, r.period, r.cik, max(r.filer_name) AS filer_name,
                   string_agg(DISTINCT r.how, ', ' ORDER BY r.how) AS how,
                   sum(r.new_shares / coalesce(v.units, 1)) AS shares, sum(r.new_value) AS value,
                   sum(r.old_shares / coalesce(v.units, 1)) AS filed_shares,
                   sum(CASE WHEN r.how = 'class' THEN r.old_value        -- one of the two is 0
                            WHEN abs(ln(r.old_value / r.factor / r.new_value)) < abs(ln(r.old_value / r.new_value))
                            THEN r.old_value / r.factor ELSE r.old_value END) AS filed_value
            FROM _rowfix r JOIN sec13f_cusip_map m ON m.cusip = r.cusip AND m.period = r.period
            LEFT JOIN _moved v ON v.cusip = r.cusip AND r.period BETWEEN v.first AND v.last
            WHERE m.ticker IS NOT NULL
              AND NOT (r.new_shares = r.old_shares AND {_near("r.new_value", "r.old_value / r.factor", AS_FILED)})
            GROUP BY m.ticker, r.period, r.cik ORDER BY 1, 2, 3""")

    @staticmethod
    def _style(con: duckdb.DuckDBPyConnection, as_of: date) -> int:
        """``sec13f_filer_style``: per filer of the newest settled quarter holding ``MIN_NAMES`` or more names, over
        that quarter and the ``STYLE_QUARTERS`` - 1 before it: ``turnover``, the median over its quarter pairs of
        half the summed change of each name's weight in its book (weights of value, so a split moves nothing);
        ``top10_share``, its ten largest names' share of its value; ``held_share``, the share of its value in names it
        held in every quarter of the window it reported. Measured 16 Nov 2026 over the 500 largest: value investors
        turn 7.6% a quarter with 56% in ten names, activists 23% and 57%, all filers 9.5% and 33% (#779)."""
        common.create_table(con, "sec13f_filer_style", STYLE)
        rows = con.execute("""SELECT p.period FROM sec13f_periods p LEFT JOIN _closed cl ON cl.period = p.period
            JOIN _deadline d ON d.period = p.period WHERE coalesce(cl.closed, d.deadline < ?)
            ORDER BY p.period DESC""", [as_of]).fetchall()
        window = [r[0] for r in rows[:STYLE_QUARTERS]]
        if not window:
            return 0
        common.temp_rows(con, "_sw", [("period", "DATE")], [{"period": q} for q in window])
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _swt AS
            WITH h AS (SELECT cik, period, cusip, value FROM _held WHERE period IN (SELECT period FROM _sw)
                       AND value > 0),
                 b AS (SELECT cik, period, sum(value) AS book FROM h GROUP BY ALL)
            SELECT h.cik, h.period, h.cusip, h.value / b.book AS wt FROM h JOIN b USING (cik, period)""")
        common.temp_rows(con, "_sturn", [("cik", "TEXT"), ("period", "DATE"), ("turn", "DOUBLE")], [])
        for prev, now in zip(window[1:], window):           # one quarter pair at a time (the derive's memory rule)
            con.execute("""INSERT INTO _sturn
                WITH a AS (SELECT cik, cusip, wt FROM _swt WHERE period = ?),
                     b AS (SELECT cik, cusip, wt FROM _swt WHERE period = ?),
                     both_ AS (SELECT DISTINCT cik FROM a INTERSECT SELECT DISTINCT cik FROM b)
                SELECT coalesce(a.cik, b.cik), ?, sum(abs(coalesce(a.wt, 0) - coalesce(b.wt, 0))) / 2
                FROM a FULL JOIN b ON a.cik = b.cik AND a.cusip = b.cusip
                WHERE coalesce(a.cik, b.cik) IN (SELECT cik FROM both_) GROUP BY 1""", [now, prev, now])
        newest = window[0]
        con.execute(f"""INSERT INTO sec13f_filer_style
            WITH n AS (SELECT cik, cusip, value, row_number() OVER (PARTITION BY cik ORDER BY value DESC, cusip) AS rk
                       FROM _held WHERE period = ? AND value > 0),
                 q AS (SELECT cik, count(DISTINCT period) AS quarters FROM _swt GROUP BY cik),
                 k AS (SELECT s.cik, s.cusip FROM _swt s JOIN q ON q.cik = s.cik GROUP BY s.cik, s.cusip, q.quarters
                       HAVING count(DISTINCT s.period) = q.quarters),
                 tm AS (SELECT cik, median(turn) AS turn FROM _sturn GROUP BY cik)
            SELECT n.cik, ?, max(f.filer_name), any_value(q.quarters), count(*), sum(n.value),
                   round(any_value(tm.turn), {STYLE_DIGITS}),
                   round(sum(n.value) FILTER (WHERE n.rk <= 10) / sum(n.value), {STYLE_DIGITS}),
                   round(sum(n.value) FILTER (WHERE k.cusip IS NOT NULL) / sum(n.value), {STYLE_DIGITS})
            FROM n JOIN q ON q.cik = n.cik
            LEFT JOIN tm ON tm.cik = n.cik
            LEFT JOIN k ON k.cik = n.cik AND k.cusip = n.cusip
            LEFT JOIN sec13f_filer_period f ON f.cik = n.cik AND f.period = ?
            GROUP BY n.cik HAVING count(*) >= {MIN_NAMES} ORDER BY n.cik""", [newest, newest, newest])
        for t in ("_sw", "_swt", "_sturn"):
            con.execute(f"DROP TABLE IF EXISTS {t}")
        return common.count(con, "sec13f_filer_style")

    @staticmethod
    def _summary(con: duckdb.DuckDBPyConnection, as_of: date) -> dict:
        """The plan's two counts, for the newest complete quarter (its deadline passed), else the newest one."""
        rows = con.execute("SELECT period, filing_deadline, coverage FROM sec13f_periods "
                           "ORDER BY period DESC").fetchall()
        if not rows:
            return {}
        period, _deadline, coverage = next((r for r in rows if r[1] is not None and r[1] < as_of), rows[0])
        held, members = con.execute(
            "SELECT count(*) FILTER (WHERE EXISTS (SELECT 1 FROM sec13f_ticker_period t "
            "WHERE t.ticker = s.ticker AND t.period = ?)), count(*) FROM _sp_sp500 s", [period]).fetchone()
        return {"period": period, "coverage": coverage, "sp500_held": held, "sp500": members}

    # ── Check and issues ───────────────────────────────────────────────────────────────────────────────────────

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        table = "sec13f_ticker_period"
        added, removed = base.compare_with_live(con, KIND, table, ["ticker", "period", "shares", "holders"])
        summary = (ctx.pending.get(NAME) or {}).get("summary") or {}
        if summary.get("period"):
            p = summary["period"].isoformat()
            ctx.notes.append(f"S&P 500 names with 13F holders in {p}: {summary['sp500_held']} of {summary['sp500']}")
            if summary["coverage"] is not None:
                ctx.notes.append(f"13F value mapped in {p}: {summary['coverage'] * 100:.2f}%")
        elif not common.count(con, table):
            ctx.notes.append("no 13F totals: no holdings yet, or no spine to name them")
        if summary.get("rescaled"):
            ctx.notes.append(f"{summary['rescaled']} filer-quarters' VALUE off by a factor of 1,000 against the 13F's "
                             "own prices: rescaled")
        if summary.get("px_fixed"):
            ctx.notes.append(f"{summary['px_fixed']} consensus prices 1,000 times off the quarters beside them: moved back")
        if summary.get("rows_replaced"):
            ctx.notes.append(f"{summary['rows_replaced']} holdings 300 times or more from the 13F's own price: read at "
                             "that price")
        if summary.get("shares_replaced"):
            ctx.notes.append(f"{summary['shares_replaced']} holdings whose share count was wrong by 300 times or more: "
                             "read as value over price, or swapped back")
        if summary.get("near_replaced"):
            ctx.notes.append(f"{summary['near_replaced']} holdings 3 to 300 times from the 13F's own price: the column "
                             "the filer's other quarters or its report's total show to be wrong read again")
        if summary.get("moved"):
            ctx.notes.append(f"{summary['moved']} holdings at the price of their issuer's main line: counted under its CUSIP")
        if summary.get("succeeded"):
            ctx.notes.append(f"{summary['succeeded']} filers succeeded by another (UW's successions): counted as their "
                             "successor across the hand-over, not as a stop")
        if summary.get("left_out"):
            n, quarters, first = summary["left_out"]
            ctx.notes.append(f"{n} filings of {quarters} quarters whose filing deadline passed before the first 13F "
                             f"day ({first}) left out")
        newest = con.execute("SELECT max(filed_through) FROM sec13f_periods").fetchone()[0]
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (newest or ctx.as_of or self.default_as_of()).isoformat(),
                "rows": common.count(con, table), "added": added, "removed": removed,
                "coverage": summary.get("coverage")}

    def after_swap(self, ctx: base.RunContext) -> None:
        pending = ctx.pending.get(NAME)
        if pending is None:
            return                                  # the 13F tables were carried over: their issues stand
        ops.sync_issues(NAME, ISSUE_KINDS, pending["found"], run_id=ctx.run_id)


DATASET = OwnershipServe()
