package com.revenuechaser.v2

import com.revenuechaser.v2.ui.Choice
import com.revenuechaser.v2.ui.FilterRow
import com.revenuechaser.v2.ui.FilterState
import com.revenuechaser.v2.ui.MC_PRESET
import com.revenuechaser.v2.ui.Mc
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.ThemeMeta
import com.revenuechaser.v2.ui.UNTHEMED
import com.revenuechaser.v2.ui.barFilters
import com.revenuechaser.v2.ui.childrenOf
import com.revenuechaser.v2.ui.compareValues
import com.revenuechaser.v2.ui.earnKey
import com.revenuechaser.v2.ui.factOf
import com.revenuechaser.v2.ui.filterContext
import com.revenuechaser.v2.ui.filterMeta
import com.revenuechaser.v2.ui.sortTargets
import com.revenuechaser.v2.ui.sortFor
import com.revenuechaser.v2.ui.filtersApply
import com.revenuechaser.v2.ui.gicsKeys
import com.revenuechaser.v2.ui.gicsNodes
import com.revenuechaser.v2.ui.nextSort
import com.revenuechaser.v2.ui.parsePart
import com.revenuechaser.v2.ui.parseScreener
import com.revenuechaser.v2.ui.passAll
import com.revenuechaser.v2.ui.passEarnings
import com.revenuechaser.v2.ui.passGics
import com.revenuechaser.v2.ui.passIndex
import com.revenuechaser.v2.ui.passMc
import com.revenuechaser.v2.ui.passRules
import com.revenuechaser.v2.ui.passSearch
import com.revenuechaser.v2.ui.passTheme
import com.revenuechaser.v2.ui.pathTo
import com.revenuechaser.v2.ui.scopeSentence
import com.revenuechaser.v2.ui.sortLabel
import com.revenuechaser.v2.ui.sortRows
import com.revenuechaser.v2.ui.themeNodes
import com.revenuechaser.v2.ui.toDay
import com.revenuechaser.v2.ui.weekLabel
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset

/** The phone's filters and sort (plan F11, W6, W20): the web's `filters.test.ts` case tables, on the invented fixture
 * rows (ALFA, BRVO, CHRL, DLTX), one table per filter, one for their AND, and the sort with missing values sinking. */
class FiltersTest {
    private val board = parseScreener(fixture("fundamentals.json"), Instant.parse("2026-12-10T00:00:00Z").toEpochMilli())!!
    private val facts = board.tabs[0].rows.map { factOf(it.payload) }
    private val meta = filterMeta(parsePart(fixture("fund-head.json")))
    private val now = LocalDate.of(2026, 12, 10)   // a Thursday; its week starts Monday 7 Dec
    private val all = listOf("ALFA", "BRVO", "CHRL", "DLTX")

    private fun kept(test: (FilterRow) -> Boolean) = facts.filter(test).map { it.ticker }

    @Test fun factsFromThePayload() {
        assertEquals(all, facts.map { it.ticker })
        assertEquals(mapOf("rule_of_40" to "pass", "quality" to "fail", "momentum" to "pass"), facts[0].rules)
        assertEquals(mapOf("rule_of_40" to "pass", "quality" to "unknown", "momentum" to "fail"), facts[1].rules)
        assertEquals(setOf("unknown"), facts[3].rules.values.toSet())   // no gates: unknown on every rule
        assertEquals(LocalDate.of(2026, 12, 9), facts[0].earnings)
        assertEquals(now, meta.now)
        assertEquals(listOf("S&P 500", "Russell 2000"), meta.indexes)
    }

    @Test fun rulesPassEveryTickedOneAndUnknownIsNotAPass() {
        listOf(
            emptySet<String>() to all,
            setOf("rule_of_40") to listOf("ALFA", "BRVO"),
            setOf("quality") to emptyList(),
            setOf("momentum") to listOf("ALFA"),
            setOf("rule_of_40", "momentum") to listOf("ALFA"),
        ).forEach { (ticked, expected) -> assertEquals("$ticked", expected, kept { passRules(it, FilterState(rules = ticked)) }) }
    }

    @Test fun index() {
        listOf("all" to all, "S&P 500" to listOf("ALFA"), "Russell 2000" to listOf("CHRL"), "Dow Jones" to emptyList())
            .forEach { (index, expected) -> assertEquals(index, expected, kept { passIndex(it, FilterState(index = index)) }) }
    }

    @Test fun marketCapBucketsOrAndRangeBothHold() {
        listOf(
            Mc() to all,
            Mc(b = setOf("mega")) to listOf("ALFA"),
            Mc(b = setOf("mid")) to listOf("BRVO"),
            Mc(b = setOf("small", "mid")) to listOf("BRVO", "CHRL"),
            Mc(min = 1e9) to listOf("ALFA", "BRVO"),
            Mc(max = 2.345678901e9) to listOf("CHRL"),   // max is exclusive
            MC_PRESET to listOf("BRVO", "CHRL"),
            Mc(b = setOf("mega"), min = 500e9) to emptyList(),
        ).forEach { (mc, expected) -> assertEquals("$mc", expected, kept { passMc(it, FilterState(mc = mc)) }) }
        val bare = facts[3]
        assertTrue(passMc(bare, FilterState()))
        assertFalse(passMc(bare, FilterState(mc = Mc(b = setOf("micro")))))
        assertFalse(passMc(bare, FilterState(mc = Mc(min = 0.0))))
    }

    @Test fun sectorKeepsEveryNameUnderThePick() {
        listOf(
            "Technology" to listOf("ALFA"),
            "Technology›Software & Services" to listOf("ALFA"),
            "Industrials" to listOf("CHRL"),
            "Unclassified" to listOf("DLTX"),
            "Energy" to emptyList(),
        ).forEach { (key, expected) -> assertEquals(key, expected, kept { passGics(it, FilterState(gics = Choice(key, key, 1))) }) }
        assertEquals(listOf("Industrials", "Industrials›Trucking"), gicsKeys(facts[2]))   // no path: sector › industry
        assertEquals(listOf("Unclassified"), gicsKeys(FilterRow("X", "")))
        assertEquals(listOf("Technology"), gicsKeys(FilterRow("X", "", sector = "Technology", industry = "")))
        val tree = gicsNodes(facts)
        assertEquals(listOf("Healthcare", "Industrials", "Technology", "Unclassified"), childrenOf(tree, ""))   // Unclassified last
        assertEquals(
            listOf("Technology", "Technology›Software & Services", "Technology›Software & Services›Application Software"),
            pathTo(tree, "Technology›Software & Services›Application Software"),
        )
        assertEquals(3, tree.getValue("Technology›Software & Services›Application Software").level)
    }

    @Test fun themeIdOrUnthemed() {
        listOf("t1" to listOf("ALFA"), "t1a" to listOf("CHRL"), UNTHEMED to listOf("BRVO", "DLTX"), "t9" to emptyList())
            .forEach { (key, expected) -> assertEquals(key, expected, kept { passTheme(it, FilterState(theme = Choice(key, key, 1))) }) }
        val tree = themeNodes(meta.themes + ("t5" to ThemeMeta("Lost", "fine", "gone")))
        assertEquals(2, tree.getValue("t1a").level)
        assertEquals("t1", tree.getValue("t1a").parent)
        assertEquals("", tree.getValue("t5").parent)   // a parent outside the catalog makes a root
        assertEquals(listOf("t2", "t5", "t1"), childrenOf(tree, ""))   // Cloud, Lost, Robotics
    }

    @Test fun earningsInCalendarWeeksFromThisMonday() {
        listOf("any" to all, "0" to listOf("ALFA"), "1" to listOf("BRVO"), "2" to emptyList(), "4" to listOf("CHRL"), "unknown" to listOf("DLTX"))
            .forEach { (earn, expected) -> assertEquals(earn, expected, kept { passEarnings(it, FilterState(earn = earn), now) }) }
        assertEquals("past", earnKey(LocalDate.of(2026, 12, 6), now))
        assertEquals("0", earnKey(LocalDate.of(2026, 12, 13), now))   // Sunday closes the week
        assertEquals(4, kept { passEarnings(it, FilterState(earn = "0"), now, "mark") }.size)   // mark mode marks, never removes
        assertEquals(listOf("ALFA"), kept { passEarnings(it, FilterState(earn = "0", earnFilter = true), now, "mark") })
        assertEquals("This week · W50 (from Dec 7)", weekLabel("0", now))
        assertEquals("In 2 wk · W52 (from Dec 21)", weekLabel("2", now))
        assertEquals("In 4+ weeks · W1+ (from Jan 4)", weekLabel("4", now))
        assertEquals("Date unknown", weekLabel("unknown", now))
    }

    @Test fun datesAsV1ReadsThem() {
        assertEquals(LocalDate.of(2027, 2, 2), toDay(JsonPrimitive(1801526400), ZoneOffset.UTC))       // unix seconds
        assertEquals(LocalDate.of(2027, 2, 2), toDay(JsonPrimitive(1801526400000.0), ZoneOffset.UTC))  // milliseconds
        assertEquals(LocalDate.of(2026, 12, 9), toDay(JsonPrimitive("2026-12-09")))
        assertEquals(null, toDay(JsonPrimitive("")))
    }

    // "al" also hits "Bravo MedicAL": the name is searched as well as the ticker.
    @Test fun searchTickerOrCompanyCaseIgnored() {
        listOf("" to all, "   " to all, "al" to listOf("ALFA", "BRVO"), "MEDICAL" to listOf("BRVO"), "zzz" to emptyList())
            .forEach { (q, expected) -> assertEquals("'$q'", expected, kept { passSearch(it, q) }) }
    }

    @Test fun everyFilterAtOnceIsTheirAnd() {
        val base = FilterState(rules = setOf("rule_of_40"), mc = Mc(b = setOf("mega", "mid")))
        listOf(
            base to listOf("ALFA", "BRVO"),
            base.copy(gics = Choice("Technology", "Technology", 1)) to listOf("ALFA"),
            base.copy(gics = Choice("Technology", "Technology", 1), earn = "1") to emptyList(),
            base.copy(q = "bravo") to listOf("BRVO"),
            base.copy(theme = Choice(UNTHEMED, "Unthemed", 1)) to listOf("BRVO"),
            base.copy(index = "S&P 500", theme = Choice("t1", "Robotics", 1), earn = "0") to listOf("ALFA"),
            FilterState() to all,
        ).forEach { (f, expected) -> assertEquals("$f", expected, kept { passAll(it, f, now) }) }
    }

    @Test fun theWordsOnTheBar() {
        assertEquals("4 candidates of the 5,123-name scanned universe", scopeSentence(4, 5123))
        assertEquals("1,204 candidates", scopeSentence(1204, null))
        val off = barFilters(FilterState(), meta, now)
        assertEquals(listOf("Rules", "Index", "Market cap", "Sector", "Theme (10-K)", "Earnings", "Search"), off.map { it.label })
        assertTrue(off.none { it.on })
        assertEquals("4 candidates; no filter is on.", filterContext("4 candidates", off))
        val on = barFilters(
            FilterState(rules = setOf("momentum", "rule_of_40"), index = "S&P 500", mc = Mc(b = setOf("mega"), min = 50e6),
                gics = Choice("Technology", "Technology", 1), theme = Choice(UNTHEMED, "Unthemed", 1), earn = "0", q = " al "),
            meta.copy(indexLabels = mapOf("S&P 500" to "S&P 500 members")), now,
        )
        assertEquals(
            listOf("Rule of 40 + Momentum", "S&P 500 members", "Mega + \$50M–∞", "Technology · sector", "Unthemed", "This week", "“al”"),
            on.filter { it.on }.map { it.value },
        )
        assertEquals("4 candidates; 1 filter is on — Rules Rule of 40.", filterContext("4 candidates", barFilters(FilterState(rules = setOf("rule_of_40")), meta, now)))
        assertEquals("This week (marked)", barFilters(FilterState(earn = "0"), meta.copy(earningsMode = "mark"), now)[5].value)
    }

    @Test fun sortSinksMissingValuesEitherWay() {
        val rows = board.tabs[0].rows
        fun order(s: Sort?) = sortRows(rows, s).map { it.id }
        assertEquals(all, order(null))                                               // v1's order
        assertEquals(listOf("ALFA", "BRVO", "CHRL", "DLTX"), order(Sort("ro40", true)))
        assertEquals(listOf("CHRL", "BRVO", "ALFA", "DLTX"), order(Sort("ro40", false)))
        assertEquals(listOf("CHRL", "BRVO", "ALFA", "DLTX"), order(Sort("market_cap", false)))
        assertEquals(listOf("BRVO", "ALFA", "CHRL", "DLTX"), order(Sort("fcf_margin", false)))
        assertEquals(listOf("ALFA", "BRVO", "CHRL", "DLTX"), order(Sort("quality_score", true)))   // "4/5" is text
        assertEquals(listOf("DLTX", "CHRL", "BRVO", "ALFA"), order(Sort("ticker", true)))
        val turn = board.tabs[1].rows
        assertEquals(listOf("ECHO", "FXTR"), sortRows(turn, Sort("ebit_margin_fy0", false)).map { it.id })
        assertEquals(listOf("FXTR", "ECHO"), sortRows(turn, Sort("ebit_margin_fy0", true)).map { it.id })
        assertEquals(1, compareValues(null, 1.0, true))
        assertEquals(1, compareValues(null, 1.0, false))
        assertEquals(-1, compareValues("2025", null, false))
        assertEquals(-1, compareValues("9", "10", false))   // numbers by value, not as text
    }

    @Test fun firstTapDescendsSecondReverses() {
        assertEquals(Sort("ro40", true), nextSort(null, "ro40"))
        assertEquals(Sort("ro40", false), nextSort(Sort("ro40", true), "ro40"))
        assertEquals(Sort("ro40", true), nextSort(Sort("ro40", false), "ro40"))
        assertEquals(Sort("roic", true), nextSort(Sort("ro40", false), "roic"))
        val cols = board.tabs[0].columns
        assertEquals("Sort", sortLabel(cols, null))
        assertEquals("Sort: Ro40 ↓", sortLabel(cols, Sort("ro40", true)))
        assertEquals(listOf("ticker", "rev_growth_ttm", "fcf_margin", "price", "market_cap", "roic", "ro40", "quality_score", "momentum_score"),
            cols.filter { it.sortable }.map { it.key })   // Period is not a ranking column
    }

    @Test fun priceSortsByItsOneDayAndOneWeekToo() {
        // Contract §11 and avo D2: 1D and 1W under the price are sort targets of their own, as on the web.
        val cols = board.tabs[0].columns
        val keys = sortTargets(cols).map { it.first }
        assertEquals(listOf("price", "d1", "w1"), keys.subList(keys.indexOf("price"), keys.indexOf("price") + 3))
        assertEquals("Sort: Price · 1D ↓", sortLabel(cols, Sort("d1", true)))
        assertEquals(listOf("ALFA", "BRVO", "CHRL", "DLTX"), sortRows(board.tabs[0].rows, Sort("d1", true)).map { it.id })   // CHRL, DLTX: no 1D
    }

    @Test fun aSortTheNextTabLacksIsDropped() {
        assertEquals(null, sortFor(Sort("ro40", true), board.tabs[1].columns))
        assertEquals(Sort("market_cap", false), sortFor(Sort("market_cap", false), board.tabs[1].columns))
    }

    @Test fun onlyTheFirstTableIsFiltered() {
        assertTrue(filtersApply(board, board.tabs[0]))
        assertFalse(filtersApply(board, board.tabs[1]))
        assertFalse(filtersApply(board, board.tabs[0].copy(id = "elsewhere")))
    }

    @Test fun preV6HasNoRulesControl() {
        assertEquals(listOf("index", "mc", "gics", "theme", "earnings", "search"), barFilters(FilterState(), meta, now, rules = false).map { it.id })
    }
}
