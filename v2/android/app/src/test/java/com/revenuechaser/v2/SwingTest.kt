package com.revenuechaser.v2

import com.revenuechaser.v2.ui.DASH
import com.revenuechaser.v2.ui.FilterState
import com.revenuechaser.v2.ui.RECLAIM_NOTE
import com.revenuechaser.v2.ui.SWING_KIT
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.applyScreenerView
import com.revenuechaser.v2.ui.arr
import com.revenuechaser.v2.ui.barFilters
import com.revenuechaser.v2.ui.barOf
import com.revenuechaser.v2.ui.caption
import com.revenuechaser.v2.ui.captureScreenerView
import com.revenuechaser.v2.ui.factOf
import com.revenuechaser.v2.ui.filterMeta
import com.revenuechaser.v2.ui.filtersApply
import com.revenuechaser.v2.ui.hasSlider
import com.revenuechaser.v2.ui.levelsAt
import com.revenuechaser.v2.ui.levelsLine
import com.revenuechaser.v2.ui.num
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.parseDetail
import com.revenuechaser.v2.ui.parseScreener
import com.revenuechaser.v2.ui.passAll
import com.revenuechaser.v2.ui.rangeShare
import com.revenuechaser.v2.ui.sortRows
import com.revenuechaser.v2.ui.str
import com.revenuechaser.v2.ui.swingAbout
import com.revenuechaser.v2.ui.swingFooter
import com.revenuechaser.v2.ui.swingOutdated
import com.revenuechaser.v2.ui.swingProblems
import com.revenuechaser.v2.ui.swingRail
import com.revenuechaser.v2.ui.swingTiles
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset

/** The web's invented Swing rows with the strings both clients print; one file, so the two ports cannot drift apart. */
val SWING_SAMPLE: JsonObject by lazy {
    Json.parseToJsonElement(File("../../web/src/screener/swing.sample.json").readText()).jsonObject
}

/** The same envelope with the Reclaim list the job writes beside the rows (#1834 N2). */
val SWING_RECLAIM_BODY: ByteArray by lazy {
    val e = SWING_SAMPLE.obj("envelope")!!
    val r = SWING_SAMPLE.obj("reclaim")!!
    val layout = e.obj("layout")!!
    JsonObject(
        e + ("layout" to JsonObject(layout + ("panels" to JsonArray(layout.arr("panels") + r["panel"]!!)))) +
            ("data" to JsonObject(e.obj("data")!! + ("reclaims" to r["rows"]!!))),
    ).toString().encodeToByteArray()
}

/** Swing Potential on the phone (Swing plan step 8): the kit's figures and sentences against v1's forms. */
class SwingTest {
    private val now = Instant.parse("2026-12-10T09:00:00Z").toEpochMilli()
    private val head = SWING_SAMPLE.obj("head")!!
    private val said = SWING_SAMPLE.obj("expected")!!
    private val board = parseScreener(SWING_SAMPLE.obj("envelope").toString().encodeToByteArray(), now)!!
    private val tab = board.tabs.single()
    private fun row(id: String) = tab.rows.first { it.id == id }
    private fun o(s: String) = Json.parseToJsonElement(s).jsonObject
    private fun rules(id: String) = SWING_SAMPLE.obj("parts")!!.obj("swing-gates-000")!!.obj("tickers")!!.obj(id)
    /** The shared sample may still have v1's own form of these three. */
    private fun plain(text: String) = text.replace("Scanned Universe", "Scanned universe").replace("Avg Quality", "Average quality").replace("$-", "-$")
    private fun strings(l: List<JsonElement>) = l.map { (it as JsonPrimitive).content }

    @Test fun cellsAndLevelsPrintWhatTheWebPrints() {
        assertEquals(listOf("NWND", "ADVT", "CNTS", "FBRK"), tab.rows.map { it.id })
        for (r in tab.rows) {
            val cells = said.obj("cells")!!.obj(r.id)!!
            val shown = r.lines.associate { it.key to it.value.ifEmpty { DASH } }
            assertEquals(r.id, cells.keys.associateWith { cells.str(it) }, cells.keys.associateWith { shown[it] })
            assertEquals(said.obj("caption")!!.str(r.id), caption(r.payload))
            assertEquals(said.obj("levels")!!.str(r.id), levelsLine(levelsAt(r.payload)))
        }
    }

    @Test fun theReclaimListPrintsWhatTheWebPrintsAndCountsNames() {
        val both = parseScreener(SWING_RECLAIM_BODY, now)!!
        val list = both.tabs[1]
        val cells = SWING_SAMPLE.obj("reclaim")!!.obj("cells")!!
        assertEquals(cells.keys.toList(), list.rows.map { it.id })
        for (r in list.rows) {
            val want = cells.obj(r.id)!!
            val shown = r.lines.associate { it.key to it.value.ifEmpty { DASH } }
            assertEquals(r.id, want.keys.associateWith { want.str(it) }, want.keys.associateWith { shown[it] })
            assertEquals(listOf("above_sma50", "price", "market_cap"), r.face.map { it.key })
        }
        assertFalse(filtersApply(both, list))
        assertEquals(RECLAIM_NOTE, SWING_KIT.sideLists[list.rowsFrom]!!.note)
        assertNull(SWING_KIT.sideLists[both.tabs[0].rowsFrom])
        assertTrue(swingFooter(2, 2, "2026-12-08", now, "sample0000ab", ZoneOffset.UTC, list.rowsFrom).startsWith("2 of 2 names · "))
    }

    @Test fun theCardHasQualityPriceAndCapWithItsThreeGates() {
        val a = row("ADVT")
        assertEquals(listOf("Quality 89", "Price $12.50", "Mkt cap $412.3M"), a.face.map { "${it.label} ${it.value}" })
        assertEquals("+3.1% | -4.6%", a.lines.first { it.key == "price" }.detail)       // 1D and 1W, from their own keys
        assertEquals(listOf("M 7/8" to "pass", "W 2/5" to "fail", "Q 6/7" to "pass"), a.gates.map { it.label to it.state })
        // A name with an old or a suspect price carries the mark on its price.
        assertEquals(listOf(false, true, true, false), tab.rows.map { r -> r.lines.first { it.key == "price" }.partial })
    }

    @Test fun theSliderMovesTheTargetAsV1() {
        val c = row("NWND").payload
        for (at in said.arr("slider").map { it.jsonObject }) {
            assertEquals(at.str("levels"), levelsLine(levelsAt(c, at.num("r"))))
            assertEquals(at.str("caption"), caption(c, at.num("r")))
        }
        assertTrue(hasSlider(c))
        assertEquals(false, hasSlider(row("FBRK").payload))
        assertNull(barOf(levelsAt(row("FBRK").payload)))
        val bar = barOf(levelsAt(c))!!
        assertEquals(1f / 3f, rangeShare(bar.low, bar.high, bar.value)!!, 0.001f)
        assertEquals(listOf(0f, 1f, null, null), listOf(rangeShare(1.0, 2.0, 0.5), rangeShare(1.0, 2.0, 9.0), rangeShare(1.0, 2.0, null), rangeShare(2.0, 2.0, 2.0)))
    }

    @Test fun theSheetListsEachGatesRulesFromTheRowsOwnPart() {
        assertEquals("swing-gates-000", SWING_KIT.detailPart!!(row("NWND").payload))
        val rail = swingRail(row("NWND").payload, rules("NWND"), head)
        assertEquals(said.obj("rules")!!.mapValues { (k, _) -> strings(said.obj("rules")!!.arr(k)).map(::plain) }, rail.gates.associate { it.name to it.rules })
        assertEquals(listOf("PASS 8/8", "PASS 5/5", "PASS 7/7"), rail.gates.map { "${it.verdict} ${it.head}" })
        assertEquals("Industrials · Machinery", rail.sector)
        assertEquals("Direction ✓" to "pass", rail.direction to rail.directionState)
        assertEquals(listOf("Robotics", "Defence", "Space", "S&P 500"), rail.tags)
        assertTrue(rail.flags.isEmpty() && rail.holders == null)
        // Without the part the titles and scores stand, and no rule.
        assertEquals(listOf(0, 0, 0), swingRail(row("NWND").payload, null, null).gates.map { it.rules.size })
        assertEquals(listOf("✓ new_rule ·  · 3"),
            swingRail(row("NWND").payload, o("""{"minervini":[{"id":"new_rule","passed":true,"actual":3}]}"""), head).gates[0].rules)
        assertEquals("Direction ?", swingRail(o("{}"), null, null).direction)
    }

    @Test fun theFlagsSayWhy() {
        assertEquals(listOf("Check price" to "Price not moving (5+ identical closes in the last 60 sessions)"), swingRail(row("ADVT").payload, null, head).flags)
        assertEquals(listOf("Old price" to "No bar of the latest session: price and levels are from an older day"), swingRail(row("CNTS").payload, null, head).flags)
        assertEquals("13F · 1,204 holders · $3.21B (+$120.0M)" to "13F, quarter ending 2026-09-30; no % for an ETF, its units change daily",
            swingRail(row("FBRK").payload, null, head).holders)
    }

    @Test fun aPartOfAnotherRunIsNotShown() {
        val part = parseDetail("""{"run_id":"a","data":{"tickers":{}}}""".encodeToByteArray())!!
        assertNotNull(part.of("a"))
        assertNull(part.of("b"))
        assertNull(parseDetail("nonsense".encodeToByteArray()))
    }

    @Test fun opensWithMinerviniTickedAndEveryTickedMethodMustPass() {
        val today = LocalDate.of(2026, 12, 10)
        fun shown(f: FilterState) = tab.rows.filter { passAll(factOf(it.payload, SWING_KIT), f, today, "filter") }.map { it.id }
        val start = SWING_KIT.rules.start()
        assertEquals(listOf("NWND", "ADVT"), shown(start))
        assertEquals(listOf("NWND"), shown(start.copy(rules = setOf("minervini", "weinstein"))))
        assertEquals(4, shown(start.copy(rules = emptySet())).size)
        assertEquals("Methods Minervini", barFilters(start, filterMeta(head), today, chips = SWING_KIT.rules).first().let { "${it.label} ${it.value}" })
        // A row from before the `methods` key is never hidden.
        assertTrue(passAll(factOf(o("""{"ticker":"OLD"}"""), SWING_KIT), start, today, "filter"))
    }

    @Test fun savedViewsKeepTheBoardsOwnStart() {
        val chips = SWING_KIT.rules
        assertEquals(setOf("minervini"), applyScreenerView(null, chips).filters.rules)
        assertEquals(setOf("minervini", "weinstein"), applyScreenerView(o("""{"filters":{"rules":{"weinstein":true}}}"""), chips).filters.rules)
        val none = captureScreenerView("Setups", Sort("quality", true), FilterState(), "", null, chips)
        assertEquals(emptySet<String>(), applyScreenerView(none, chips).filters.rules)
        assertEquals(emptySet<String>(), applyScreenerView(null).filters.rules)
    }

    @Test fun sortsGatesByTheRulesPassedAndPriceMovesByTheirOwnKeys() {
        fun by(key: String) = sortRows(tab.rows, Sort(key, true), SWING_KIT).map { it.id }
        assertEquals(listOf("NWND", "ADVT", "FBRK", "CNTS"), by("minervini"))
        assertEquals("ADVT", by("d1").first())
        assertEquals("ADVT", by("w1").last())
    }

    @Test fun scanPanelAndFoldInV1Words() {
        assertEquals(strings(said.arr("tiles")).map(::plain), swingTiles(head).map { "${it.label} ${it.value} | ${it.comparison}" })
        assertEquals("82.0", swingTiles(o("""{"avg_quality":82}""")).last().value)
        assertEquals(List(5) { DASH }, swingTiles(null).map { it.value })
        assertEquals(emptyList<String>(), swingProblems(head))
        assertEquals(strings(said.arr("problems")), swingProblems(o("""{"summary":{"stale_ohlc":1234,"spy_missing":true}}""")))
        val about = swingAbout(head)
        assertTrue(about.contains(said.str("summary")))
        assertTrue(about.containsAll(strings(said.arr("methodology"))))
        assertTrue(about.contains(head.str("scan_line")))
        assertTrue(about.any { it.startsWith("Universe: identity spine") && it.endsWith("SEC file of 2026-12-08 · built 2026-12-09 04:10 UTC") })
    }

    @Test fun oldPayloadAndFooter() {
        assertNull(swingOutdated(null))
        assertNull(swingOutdated(head))
        for (v in listOf("{}", """{"selection_version":"3"}""", """{"selection_version":"v5"}""")) assertTrue(swingOutdated(o(v))!!.startsWith("Scored before v4"))
        assertEquals(
            "2 of 4 setups · identity spine (names) · daily bars and market caps (prices store) · 1D: previous close to last close · " +
                "1W: five trading days · 1M: 21 trading days · as of 8 Dec · 2 days ago · build sample00",
            swingFooter(2, 4, "2026-12-08", now, "sample0000ab", ZoneOffset.UTC),
        )
    }
}
