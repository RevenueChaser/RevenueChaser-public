package com.revenuechaser.v2

import com.revenuechaser.v2.repo.QuoteHub
import com.revenuechaser.v2.repo.V1Col
import com.revenuechaser.v2.repo.cellText
import com.revenuechaser.v2.repo.parseTabValues
import com.revenuechaser.v2.repo.parseWatchBoard
import com.revenuechaser.v2.repo.toneOf
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import com.revenuechaser.v2.repo.liveChgp
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.sortTargets
import com.revenuechaser.v2.ui.watchSortColumns
import com.revenuechaser.v2.ui.watchSorted
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive

class WatchDataTest {
    private val body = """
        {"ok":true,
         "payload":{
           "lists":[{"id":"mine","name":"Mine","symbols":2,"job":false,"fed":""},
                    {"id":"jobs.stock","name":"Jobs","symbols":1,"job":true,"fed":""}],
           "list":{"id":"mine","name":"Mine","description":"My names","job":"","fed":"","map":false,"served":null},
           "sections":[
             {"id":"unsorted","name":"Unsorted","rows":[
               {"sym":"NASDAQ:AAA","t":"AAA","nm":"Alpha Inc","cov":"us_equity","last":123.4,"chgp":1.5}]},
             {"id":"ideas","name":"Ideas","rows":[
               {"sym":"NYSE:BBB","t":"BBB","nm":"Beta Corp","cov":"us_equity","last":null,"chgp":null}]}],
           "counts":{"symbols":2,"sections":2,"unsupported":0},
           "session":"2026-12-17",
           "tabs":[{"key":"price","label":"Price"},{"key":"performance","label":"Performance"}],
           "tab":"price","asked":null},
         "columns":{
           "price":[["t","Symbol",null,"sym"],["last","Last","$","num"],["chgp","Chg%",null,"pct"]],
           "performance":[["t","Symbol",null,"sym"],["p1W","1W","%","pct"]]}}
    """.trimIndent().toByteArray()

    @Test fun boardParsesSectionsRowsAndColumns() {
        val board = parseWatchBoard(body)
        assertNotNull(board)
        val p = board!!.payload
        assertEquals("mine", p.listId)
        assertEquals("Mine", p.listName)
        assertEquals("My names", p.description)
        assertEquals("2026-12-17", p.session)
        assertEquals(listOf("price" to "Price", "performance" to "Performance"), p.tabs)
        assertEquals(2, p.sections.size)
        assertEquals(listOf("AAA", "BBB"), p.sections.flatMap { it.rows }.map { it["t"].toString().trim('"') })
        assertEquals(listOf("t", "last", "chgp"), board.columns["price"]!!.map { it.key })
        assertEquals("$", board.columns["price"]!![1].unit)
        assertEquals("pct", board.columns["price"]!![2].kind)
        assertEquals(listOf("mine", "jobs.stock"), p.lists.map { it.id })
    }

    @Test fun cellsFollowV1NumberForms() {
        assertEquals("−12.30%", cellText("pct", JsonPrimitive(-12.3)))
        assertEquals("1,234.50", cellText("num", JsonPrimitive(1234.5)))
        assertEquals("1.23M", cellText("big", JsonPrimitive(1_234_567.0)))
        assertEquals("—", cellText("num", null))
        assertEquals("—", cellText("pct", JsonNull))
        assertEquals("Strong buy", cellText("rating", JsonPrimitive("strong_buy")))
        assertEquals(1, toneOf("pct", JsonPrimitive(2.0)))
        assertEquals(-1, toneOf("signed", JsonPrimitive(-2.0)))
        assertEquals(0, toneOf("pct", JsonPrimitive(0.0)))
    }

    @Test fun tabValuesParse() {
        val values = parseTabValues("""{"ok":true,"tab":"performance","values":{"AAA":{"p1W":2.5}}}""".toByteArray())
        assertEquals(2.5, (values!!["AAA"]!!["p1W"] as JsonPrimitive).content.toDouble(), 0.0)
    }

    @Test fun quoteFrameUpdatesFeedAndOneSymbolAndIgnoresGarbage() {
        val frame = """
            {"seq":12,"feed":{"state":"live","since":"","lines_used":"42","last_error":"","not_live":{"BBB":"line cap"}},
             "quotes":{"AAA":{"last":190.5,"bid":190.4,"ask":190.6,"vol":1000,"ts":1766000000.5,"seq":12}}}
        """.trimIndent()
        assertTrue(QuoteHub.applyFrame(frame))
        assertEquals(12L, QuoteHub.seq.value)
        assertEquals("live", QuoteHub.feed.value.state)
        assertEquals("42", QuoteHub.feed.value.linesUsed)
        assertEquals("line cap", QuoteHub.feed.value.notLive["BBB"])
        val q = QuoteHub.quote("AAA").value!!
        assertEquals(190.5, q.last!!, 0.0)
        assertEquals(12L, q.seq)
        assertTrue(QuoteHub.reached.value)

        assertFalse(QuoteHub.applyFrame("{not json"))
        assertEquals(12L, QuoteHub.seq.value)
        assertEquals("live", QuoteHub.feed.value.state)
        assertEquals(190.5, QuoteHub.quote("AAA").value!!.last!!, 0.0)
    }

    @Test fun `a live last gets the session move from the implied previous close`() {
        // Stored last 100 over a 90 close is +11.11 %; live 80 is −11.11 % from that same close.
        assertEquals(-11.111, liveChgp(100.0, 100.0 / 90 * 100 - 100, 80.0)!!, 0.001)
        assertEquals(5.0, liveChgp(100.0, 5.0, null)!!, 0.0)
        assertNull(liveChgp(null, 5.0, 80.0))
    }

    // ── the order of a section ──

    private fun row(t: String, json: String) = Json.parseToJsonElement("""{"sym":"NASDAQ:$t","t":"$t",$json}""") as JsonObject
    private val section = listOf(
        row("ALDR", """"last":100.0,"chgp":10.0,"chg":9.09,"cap":5e9,"next":"2026-12-10 · ibkr""""),
        row("BRIO", """"last":50.0,"chgp":-2.0,"chg":-1.02,"next":"2026-12-09 · sec""""),
        row("CASK", """"why":"no source""""),
        row("DUNE", """"last":7.5,"chgp":1.0,"chg":0.07,"cap":9e9"""),
    )
    private fun order(key: String, desc: Boolean, values: Map<String, JsonObject> = emptyMap(), last: (String) -> Double? = { null }) =
        watchSorted(section, Sort(key, desc), values, last).map { it["t"]!!.jsonPrimitive.content }

    @Test fun `a sorted section keeps a missing figure last either way`() {
        assertEquals(section, watchSorted(section, null, emptyMap()) { null })
        assertEquals(listOf("ALDR", "BRIO", "DUNE", "CASK"), order("last", true))
        assertEquals(listOf("DUNE", "BRIO", "ALDR", "CASK"), order("last", false))
        assertEquals(listOf("DUNE", "ALDR", "BRIO", "CASK"), order("cap", true))
        assertEquals(listOf("DUNE", "CASK", "BRIO", "ALDR"), order("t", true))
        assertEquals(listOf("BRIO", "ALDR", "CASK", "DUNE"), order("next", false))
    }

    @Test fun `it goes by the live figures on screen, and by the tab's own`() {
        // BRIO trades at 60 now: 17.6% over its last close of 51.02, where the store says -2%.
        assertEquals(listOf("BRIO", "ALDR", "DUNE", "CASK"), order("chgp", true) { if (it == "BRIO") 60.0 else null })
        assertEquals(listOf("ALDR", "DUNE", "BRIO", "CASK"), order("chgp", true))
        // The row prints the dollar change as stored, so it stands by that.
        assertEquals(listOf("ALDR", "DUNE", "BRIO", "CASK"), order("chg", true) { if (it == "BRIO") 60.0 else null })
        val trend = mapOf("NASDAQ:CASK" to JsonObject(mapOf("p3M" to JsonPrimitive(4.0))), "DUNE" to JsonObject(mapOf("p3M" to JsonPrimitive(6.0))))
        assertEquals(listOf("DUNE", "CASK", "ALDR", "BRIO"), order("p3M", true, trend))
    }

    @Test fun `a tab is sorted by its own columns`() {
        val price = listOf(V1Col("t", "Symbol", null, "sym"), V1Col("last", "Last", "$", "num"), V1Col("chg", "Chg", "$", "signed"))
        assertEquals(listOf("t" to "Symbol", "last" to "Last $", "chg" to "Chg $", "p3M" to "3M"), sortTargets(watchSortColumns(price, "price", false)))
        assertEquals(listOf("t" to "Symbol", "note" to "Short name", "last" to "Last $", "chg" to "Chg $"), sortTargets(watchSortColumns(price, "risk", true)))
    }
}
