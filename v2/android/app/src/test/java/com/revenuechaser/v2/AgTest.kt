package com.revenuechaser.v2

import com.revenuechaser.v2.ui.AG_GROUPS
import com.revenuechaser.v2.ui.AG_KIT
import com.revenuechaser.v2.ui.AG_POINTS
import com.revenuechaser.v2.ui.AG_SLIDERS
import com.revenuechaser.v2.ui.AG_TIERS
import com.revenuechaser.v2.ui.AG_TOGGLES
import com.revenuechaser.v2.ui.DASH
import com.revenuechaser.v2.ui.FilterState
import com.revenuechaser.v2.ui.ScreenRow
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.agAbout
import com.revenuechaser.v2.ui.agAt
import com.revenuechaser.v2.ui.agClean
import com.revenuechaser.v2.ui.agCount
import com.revenuechaser.v2.ui.agFooter
import com.revenuechaser.v2.ui.agOwn
import com.revenuechaser.v2.ui.agProblems
import com.revenuechaser.v2.ui.agRail
import com.revenuechaser.v2.ui.agThresholds
import com.revenuechaser.v2.ui.agTiles
import com.revenuechaser.v2.ui.applyScreenerView
import com.revenuechaser.v2.ui.arr
import com.revenuechaser.v2.ui.barFilters
import com.revenuechaser.v2.ui.captureScreenerView
import com.revenuechaser.v2.ui.earningsText
import com.revenuechaser.v2.ui.factOf
import com.revenuechaser.v2.ui.filterMeta
import com.revenuechaser.v2.ui.hiring
import com.revenuechaser.v2.ui.num
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.parseScreener
import com.revenuechaser.v2.ui.passAll
import com.revenuechaser.v2.ui.sortRows
import com.revenuechaser.v2.ui.str
import com.revenuechaser.v2.ui.thresholdText
import com.revenuechaser.v2.ui.trackValue
import com.revenuechaser.v2.ui.truthy
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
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

/** The web's invented Asymmetric Growth cards; `expected` is what v1's own page script printed for them. */
val AG_SAMPLE: JsonObject by lazy {
    Json.parseToJsonElement(File("../../web/src/screener/ag.sample.json").readText()).jsonObject
}

/** Asymmetric Growth on the phone (its plan, PR C): the packed cards, v1's recount and every text, against v1. */
class AgTest {
    private val now = Instant.parse("2026-12-23T12:00:00Z").toEpochMilli()
    private val head = AG_SAMPLE.obj("head")!!
    private val said = AG_SAMPLE.obj("expected")!!
    private val rows = board(AG_SAMPLE.obj("envelope")!!)
    private fun board(envelope: JsonObject) = parseScreener(envelope.toString().encodeToByteArray(), now)!!.tabs.single().rows
    private fun o(s: String) = Json.parseToJsonElement(s).jsonObject
    private fun strings(l: List<JsonElement>) = l.map { (it as JsonPrimitive).content }
    private fun JsonObject.with(vararg more: Pair<String, JsonElement>) = JsonObject(this + more)
    private fun detail(r: ScreenRow) = AG_SAMPLE.obj("parts")!!.obj(r.payload.str("detail_part")!!)!!.obj("tickers")!!.obj(r.id)
    private fun row(id: String, own: Map<String, Double>? = null) = agCount(rows, head, own).rows.first { it.id == id }
    private fun rail(id: String, own: Map<String, Double>? = null) = row(id, own).let { agRail(it.payload, detail(it), head) }

    @Test fun theRecountIsV1sAtEverySliderSetting() {
        val settings = said.arr("settings").map { it.jsonObject }
        assertEquals(8, settings.size)
        for (s in settings) {
            val own = s.obj("thresholds")!!.let { t ->
                t.keys.associateWith { k -> t.num(k) ?: if (t.truthy(k)) 1.0 else 0.0 }
            }
            val at = agCount(rows, head, own)
            for (r in at.rows) {
                val want = s.obj("cards")!!.obj(r.id)!!
                val sheet = agRail(r.payload, detail(r), head)
                assertEquals("$own ${r.id}", want.str("points"), r.face.first().value)
                assertEquals("$own ${r.id}", strings(want.arr("signals")), sheet.signals.map { (_, line) -> line.replaceFirst(" ", "").replace(" · ", "") })
                assertEquals(want.truthy("breakthrough"), sheet.breakthrough)
                assertEquals(want.truthy("dilution"), sheet.dilution != null)
            }
            assertEquals("$own", strings(s.arr("tiles")), at.tiles.drop(1).map { it.value })
            for ((tabs, tickers) in s.obj("lists")!!) {
                val (tier, points) = tabs.split(":").map { it.toDouble() }
                val tabbed = agCount(rows, head, own + mapOf("tier" to tier, "points" to points))
                assertEquals("$own $tabs", strings((tickers as JsonArray).toList()), tabbed.rows.filter(tabbed.shows).map { it.id })
            }
        }
    }

    @Test fun everyCardsTextsAreV1s() {
        for (id in said.obj("cards")!!.keys) {
            val want = said.obj("cards")!!.obj(id)!!
            val c = row(id).payload
            val sheet = rail(id)
            val cells = row(id).lines.associate { it.key to it.value.ifEmpty { "N/A" } }
            val metrics = sheet.metrics.toMap().mapValues { (_, v) -> if (v == DASH) "N/A" else v }
            assertEquals(id, strings(want.arr("metrics")),
                listOf(cells["rev_growth"], cells["gross_margin"], metrics["P/S"], cells["fcf"], cells["runway_years"], metrics["R&D / Rev"]))
            assertEquals(id, listOfNotNull(want.str("focus"), want.str("earnings")),
                listOfNotNull(sheet.identity.firstOrNull { !it.startsWith("Earnings ") }, earningsText(c, ZoneOffset.UTC)))
            assertEquals(id, want.str("provenance"), sheet.filings)
            assertEquals(id, want.str("warning"), sheet.dilution)
            assertEquals(id, want.str("checks"), sheet.checks)
            assertEquals(id, want.obj("hiring")?.str("text"), sheet.hiring?.let { listOfNotNull("Hiring", it.value, it.change).joinToString(" ") })
            assertEquals(id, want.obj("hiring")?.str("title"), sheet.hiring?.title)
            assertEquals(id, want.str("verdict"), sheet.holders?.let { "Institutional (${it.title}) ${it.verdict}" })
            assertEquals(id, want.arr("institutional").map { strings((it as JsonArray).toList()) }, sheet.holders?.rows.orEmpty().map { it.toList() })
        }
    }

    @Test fun theCardHasPointsTierPriceAndCapWithItsThreeSignals() {
        assertEquals(listOf("NWND", "FBKM", "ADVW", "TLSP", "CNTS", "LTWR", "WNGT", "PRSW", "GRPH"), rows.map { it.id })
        val a = row("NWND")
        assertEquals(listOf("Pts 8/8", "Tier Balanced", "Price $181.23", "Mkt cap $412.50B"), a.face.map { "${it.label} ${it.value}" })
        assertEquals(listOf("G 3/3" to "pass", "S 2/2" to "pass", "M 3/3" to "pass"), a.gates.map { it.label to it.state })
        assertEquals("M 1/3" to "off", row("CNTS").gates.last().let { it.label to it.state })
        assertEquals(listOf("", "", ""), row("GRPH").lines.filter { it.key in setOf("tier", "price", "runway_years") }.map { it.value })
        // Before the head is in, a card has the scan's own points.
        assertEquals(listOf(8, 7, 7, 7, 5, 8, 1, 1, 0), agCount(rows, null, null).rows.map { it.payload.num("total_points")!!.toInt() })
        assertEquals("8/8", rows.first().face.first().value)
    }

    @Test fun aShortCardLosesItsFiguresAndNotTheBoard() {
        val e = AG_SAMPLE.obj("envelope")!!
        val data = e.obj("data")!!
        // The last card's signals and its last field are cut off; the others stay as they are.
        val at = strings(data.arr("keys")).indexOf("signals")
        val columns = data.arr("columns").mapIndexed { j, col ->
            val l = (col as JsonArray).toList()
            when (j) {
                at -> JsonArray(l.dropLast(1) + JsonArray((l.last() as JsonArray).take(2)))
                data.arr("columns").lastIndex -> JsonArray(l.dropLast(1))
                else -> col
            }
        }
        val cut = board(e.with("data" to data.with("columns" to JsonArray(columns))))
        assertEquals(rows.map { it.id }, cut.map { it.id })
        assertEquals(rows.dropLast(1).map { it.payload }, cut.dropLast(1).map { it.payload })
    }

    @Test fun onlyAMegaCapHasAHiringLineAndOnlyWhenTheStoreHoldsTheCounts() {
        assertEquals(listOf(true, true, false), listOf("NWND", "FBKM", "CNTS").map { hiring(row(it).payload) != null })
        val e = AG_SAMPLE.obj("envelope")!!
        val none = board(e.with("data" to JsonObject(e.obj("data")!! - "hiring")))
        assertTrue(none.all { hiring(it.payload) == null })
    }

    @Test fun anUnknownBreakthroughIsNotCounted() {
        fun last(h: JsonObject?) = agCount(rows, h, null).tiles.last().value
        assertEquals(listOf(DASH, DASH), listOf(last(null), last(head.with("thresholds" to o("{}")))))
        assertEquals("4", last(head))
        assertFalse(agRail(row("NWND").payload, null, head).holders != null)
    }

    @Test fun opensOnTheTwoTiersAndOnEveryCardWhileOneIsFromBeforeThem() {
        val open = agCount(rows, head, null)
        assertEquals(listOf("NWND", "FBKM", "ADVW", "TLSP", "CNTS"), open.rows.filter(open.shows).map { it.id })
        val old = head.with("old_rows" to JsonPrimitive(true), "old_rows_text" to JsonPrimitive("Scored before v14."))
        val all = agCount(rows, old, null)
        assertEquals(9, all.rows.count(all.shows))
        assertEquals("Scored before v14.", AG_KIT.outdated(old))
        assertNull(AG_KIT.outdated(head))
        assertEquals(AG_TIERS.lastIndex, agAt(old, null).tier)
    }

    @Test fun aSavedViewKeepsOnlyWhatDiffersAndOnlyWhatTheBoardHas() {
        val start = agThresholds(head)!!
        assertNull(agOwn(start + mapOf("tier" to 0.0, "points" to 0.0), head))
        val own = mapOf("rev_growth" to 0.35, "fcf" to 0.0, "tier" to 4.0)
        assertEquals(own, agOwn(start + own, head))
        assertNull(agClean(o("""{"rev_growth":"x","fcf":2,"tier":9,"points":-1,"other":1}""")))
        assertNull(agClean(JsonNull))
        // Round trip in the web's own form: whole numbers, no Fundamentals slider added.
        val saved = captureScreenerView("Candidates", null, FilterState(), "", own, AG_KIT.rules)
        assertEquals(o("""{"rev_growth":0.35,"fcf":0,"tier":4}"""), saved["thresholds"])
        assertEquals(own, applyScreenerView(saved, AG_KIT.rules, AG_KIT.tuning!!.clean).thresholds)
        assertNull(applyScreenerView(null, AG_KIT.rules, AG_KIT.tuning!!.clean).thresholds)
        assertNotNull(applyScreenerView(saved).thresholds)
    }

    @Test fun everyRuleHasItsControlAndReadsAsV1WritesIt() {
        assertEquals((AG_SLIDERS.map { it.id } + AG_TOGGLES.keys).toSet(), AG_GROUPS.flatMap { it.second }.toSet())
        assertEquals(11, AG_GROUPS.sumOf { it.second.size })
        assertEquals(listOf("2.5y", "2y", "1.4×", "55%"), listOf(thresholdText("runway", 2.5), thresholdText("runway", 2.0), thresholdText("vol_ratio", 1.4), thresholdText("rev_growth", 0.55)))
        assertEquals(55.0, trackValue(AG_SLIDERS.first(), 0.55), 0.0)
        assertEquals(4, AG_POINTS.size)
    }

    @Test fun theFiltersHaveNoRuleAndTheSortReadsTheRecount() {
        val today = LocalDate.of(2026, 12, 23)
        assertEquals(listOf("index", "mc", "gics", "theme", "earnings", "search"), barFilters(FilterState(), filterMeta(head), today, chips = AG_KIT.rules).map { it.id })
        val tech = FilterState(index = "all", q = "nw")
        assertEquals(listOf("NWND"), rows.filter { passAll(factOf(it.payload, AG_KIT), tech, today) }.map { it.id })
        val low = sortRows(agCount(rows, head, mapOf("gross_margin" to 0.75)).rows, Sort("total_points", false), AG_KIT).map { it.face.first().value.substringBefore("/").toInt() }
        assertEquals(low.sorted(), low)
    }

    @Test fun scanPanelFoldAndFooterInV1Words() {
        val tiles = agTiles(head, rows.map { it.payload }, emptyList())
        assertEquals(listOf("Scored", "Balanced", "Strong", "8-7 pts", "6-5 pts", "<5 pts", "Themed", "Technological Breakthrough"), tiles.map { it.label })
        assertEquals("9 | of 20 screened · 26 in universe", tiles[0].let { "${it.value} | ${it.comparison}" })
        assertEquals("Scanned Universe 20", agTiles(head.with("scored" to JsonNull), emptyList(), emptyList())[0].let { "${it.label} ${it.value}" })
        assertEquals(listOf("QA: 2 ticker(s) could not be scored (KeyError x2); see the log."), agProblems(head))
        assertEquals(emptyList<String>(), agProblems(null))
        val about = agAbout(head)
        assertTrue(about.any { it.startsWith("Asymmetric Growth Hunter.") })
        assertTrue(about.contains("Last sync: Wednesday, December 23, 2026 EOD · Prices: session 2026-12-22"))
        assertTrue(about.containsAll(listOf(head.str("methodology_note"), head.str("help"))))
        assertEquals(11, head.arr("methodology").count { m -> about.any { it.endsWith("${m.jsonObject.str("signal")}: ${m.jsonObject.str("criteria")}") } })
        assertFalse(AG_KIT.regime)
        assertEquals(
            "5 of 9 candidates · SEC EDGAR filings · daily bars and market caps (prices store) · SEC Form 13F · " +
                "as of 22 Dec · 1 day ago · build sample00 · For information only, not financial advice.",
            agFooter(5, 9, "2026-12-22", now, "sample0000ag", ZoneOffset.UTC),
        )
    }
}
