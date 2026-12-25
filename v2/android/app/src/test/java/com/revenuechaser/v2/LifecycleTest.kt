package com.revenuechaser.v2

import com.revenuechaser.v2.ui.DASH
import com.revenuechaser.v2.ui.DESTS
import com.revenuechaser.v2.ui.Dest
import com.revenuechaser.v2.ui.FilterState
import com.revenuechaser.v2.ui.LIFECYCLE_HELP_TEXT
import com.revenuechaser.v2.ui.LIFECYCLE_KIT
import com.revenuechaser.v2.ui.LIFECYCLE_SUB_LINE
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.arr
import com.revenuechaser.v2.ui.businessLines
import com.revenuechaser.v2.ui.chartLines
import com.revenuechaser.v2.ui.factOf
import com.revenuechaser.v2.ui.filtersApply
import com.revenuechaser.v2.ui.lifecycleAbout
import com.revenuechaser.v2.ui.lifecycleFlags
import com.revenuechaser.v2.ui.lifecycleFooter
import com.revenuechaser.v2.ui.lifecycleProblems
import com.revenuechaser.v2.ui.lifecycleTiles
import com.revenuechaser.v2.ui.lifecycleWarning
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.parseScreener
import com.revenuechaser.v2.ui.passAll
import com.revenuechaser.v2.ui.peakLines
import com.revenuechaser.v2.ui.sortRows
import com.revenuechaser.v2.ui.str
import com.revenuechaser.v2.ui.whyLines
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset

/** The web's invented companies with the strings both clients print; one file, so the two ports cannot drift apart. */
val LIFECYCLE_SAMPLE: JsonObject by lazy {
    Json.parseToJsonElement(File("../../web/src/screener/lifecycle.sample.json").readText()).jsonObject
}

/** Lifecycle on the phone (RC-public #65): the kit's figures and sentences against the web's. */
class LifecycleTest {
    private val now = Instant.parse("2026-12-25T09:00:00Z").toEpochMilli()
    private val head = LIFECYCLE_SAMPLE.obj("head")!!
    private val said = LIFECYCLE_SAMPLE.obj("expected")!!
    private val board = parseScreener(LIFECYCLE_SAMPLE.obj("envelope").toString().encodeToByteArray(), now)!!
    private val all = board.tabs[0]
    private fun strings(o: JsonObject, key: String) = o.arr(key).map { (it as JsonPrimitive).content }

    @Test fun everyTextPrintsWhatTheWebPrints() {
        for (r in all.rows) {
            val cells = said.obj("cells")!!.obj(r.id)!!
            val shown = r.lines.associate { it.key to it.value.ifEmpty { DASH } }
            assertEquals(r.id, cells.keys.associateWith { cells.str(it) }, cells.keys.associateWith { shown[it] })
            assertEquals(strings(said.obj("why")!!, r.id), whyLines(r.payload))
            assertEquals(strings(said.obj("peak")!!, r.id), peakLines(r.payload, now))
            assertEquals(strings(said.obj("chart")!!, r.id), chartLines(r.payload))
            assertEquals(strings(said.obj("business")!!, r.id), businessLines(r.payload, now))
            assertEquals(strings(said.obj("flags")!!, r.id), lifecycleFlags(r.payload, now).map { "${it.first}: ${it.second}" })
        }
        assertEquals(strings(said, "tiles"), lifecycleTiles(head).map { "${it.label} ${it.value} | ${it.comparison}" })
        assertEquals(listOf(said.str("warning"), said.str("sub"), said.str("help")), listOf(lifecycleWarning(head), LIFECYCLE_SUB_LINE, LIFECYCLE_HELP_TEXT))
    }

    @Test fun theTabsAreReadOutOfTheOneList() {
        assertEquals(
            listOf(listOf("NWND", "FABK", "CNTS", "ADVW", "TLSP"), listOf("NWND", "FABK"), listOf("CNTS", "ADVW"), listOf("TLSP")),
            board.tabs.map { t -> t.rows.map { it.id } },
        )
    }

    @Test fun theCardHasTwoWordChipsAndThreeFigures() {
        val row = all.rows[2]
        assertEquals(listOf("Turning" to "unknown", "Loss" to "fail"), row.gates.map { it.label to it.state })
        assertEquals(listOf("price", "fall_now", "x_trough"), row.face.map { it.key })
    }

    @Test fun theFiltersHoldOnEveryTab() {
        val today = LocalDate.of(2026, 12, 25)
        fun shown(tab: Int, vararg rules: String) =
            board.tabs[tab].rows.filter { passAll(factOf(it.payload, LIFECYCLE_KIT), FilterState(rules = rules.toSet()), today) }.map { it.id }
        assertTrue(board.tabs.all { filtersApply(board, it, LIFECYCLE_KIT.filterEveryTab) })
        assertEquals(listOf("NWND", "FABK"), shown(0, "profit"))
        assertEquals(listOf("NWND"), shown(1, "fewer"))
        assertEquals(emptyList<String>(), shown(3, "fewer"))
    }

    @Test fun stateSortsTheFurthestTurnedFirst() {
        fun by(key: String, desc: Boolean) = sortRows(all.rows, Sort(key, desc), LIFECYCLE_KIT).map { it.id }
        assertEquals(listOf("NWND", "FABK", "CNTS", "ADVW", "TLSP"), by("column", true))
        assertEquals("TLSP", by("column", false).first())
        assertEquals("NWND", by("stage", true).first())
    }

    @Test fun theFoldSaysEverythingThatIsNotMeasured() {
        assertTrue(lifecycleAbout(head).containsAll(strings(head, "unproven")))
        assertEquals(emptyList<String>(), lifecycleProblems(head))
        assertEquals(1, lifecycleProblems(JsonObject(mapOf("prices_outage" to JsonPrimitive(true)))).size)
    }

    @Test fun theListNeverStandsWithoutItsWarning() {
        assertEquals("A screen, not a tested buy signal.", LIFECYCLE_KIT.warning(null))
        assertTrue(LIFECYCLE_KIT.warning(head)!!.startsWith("A screen, not a tested buy signal. Not measured yet: "))
    }

    @Test fun footerAndMenu() {
        assertEquals(
            "2 of 5 companies · identity spine (names) · daily bars and market caps (prices store) · SEC annual reports · as of 23 Dec · 2 days ago · build testrun0",
            lifecycleFooter(2, 5, "2026-12-23", now, "testrun00000", ZoneOffset.UTC),
        )
        assertTrue("Lifecycle" in DESTS.filterIsInstance<Dest.Group>().first { it.label == "Screeners" }.boards.filter { it.native }.map { it.name })
    }
}
