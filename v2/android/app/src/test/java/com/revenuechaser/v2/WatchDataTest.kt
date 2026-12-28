package com.revenuechaser.v2

import com.revenuechaser.v2.repo.FIRST_LIST
import com.revenuechaser.v2.repo.Feed
import com.revenuechaser.v2.repo.Quote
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
import com.revenuechaser.v2.repo.heldRow
import com.revenuechaser.v2.repo.liveChgp
import com.revenuechaser.v2.repo.sessionDay
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.heldMark
import com.revenuechaser.v2.ui.openedLabel
import com.revenuechaser.v2.ui.sortTargets
import com.revenuechaser.v2.ui.watchSortColumns
import com.revenuechaser.v2.ui.watchSorted
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.time.Instant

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

    /** #3136: only a list avo asked for can be missing; the app's own "first" is no such list. */
    @Test fun onlyAnUnknownListIsSaidToBeMissing() {
        fun asked(id: String) =
            parseWatchBoard(body.decodeToString().replace("\"asked\":null", "\"asked\":\"$id\"").toByteArray())!!.payload.asked
        assertNull(asked(FIRST_LIST))
        assertEquals("gone", asked("gone"))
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

    // ── the change beside a live price (#3038): the web's cases (`closes.test.ts`) ──

    /** A close of 100 on [day], 25 % over the session before it. */
    private fun close(day: String, split: String? = null) =
        Json.parseToJsonElement("""{"t":"AAA","last":100.0,"chgp":25.0,"day":"$day","split":${split?.let { "\"$it\"" }}}""") as JsonObject
    private fun quote(last: Double, at: String) = Quote(last, null, null, null, Instant.parse(at).epochSecond.toDouble(), 1)
    /** The feed on [today], null when New York does not trade, with the two sessions before it. */
    private fun calendar(last: String, before: String, today: String?) =
        Feed("live", "", "", "", emptyMap(), today != null, today?.let { Instant.parse("${it}T21:00:00Z").epochSecond }, last to before)
    /** Wednesday 23 December; 16:00Z is 11:00 in New York. */
    private val wednesday = calendar("2026-12-22", "2026-12-21", "2026-12-23")
    private val thursday = calendar("2026-12-23", "2026-12-22", "2026-12-24")

    @Test fun `a live price is measured from the close of the session before`() {
        assertEquals(-20.0, liveChgp(close("2026-12-22"), quote(80.0, "2026-12-23T16:00:00Z"), wednesday)!!, 0.001)
        // Friday's price against Thursday's close, read on Saturday.
        assertEquals(-4.0, liveChgp(close("2026-12-17"), quote(96.0, "2026-12-18T20:59:00Z"), calendar("2026-12-18", "2026-12-17", null))!!, 0.001)
    }

    @Test fun `a price of the stored session stands by that session's own move`() {
        assertEquals(25.0, liveChgp(close("2026-12-23"), quote(99.0, "2026-12-23T23:00:00Z"), wednesday)!!, 0.0)
        // A ticker without a new price today keeps yesterday's, and yesterday's move.
        assertEquals(25.0, liveChgp(close("2026-12-22"), quote(99.0, "2026-12-22T20:59:00Z"), wednesday)!!, 0.0)
        assertEquals(25.0, liveChgp(close("2026-12-22"), null, wednesday)!!, 0.0)
    }

    @Test fun `before the opening bell and on a holiday it is the last session's move`() {
        assertEquals(25.0, liveChgp(close("2026-12-23"), quote(99.0, "2026-12-24T14:29:00Z"), thursday)!!, 0.0)
        assertEquals(-1.0, liveChgp(close("2026-12-23"), quote(99.0, "2026-12-24T14:30:00Z"), thursday)!!, 0.001)
        assertEquals(-4.0, liveChgp(close("2026-12-22"), quote(96.0, "2026-12-24T10:00:00Z"), thursday)!!, 0.001)   // its close is not stored yet
        assertEquals(25.0, liveChgp(close("2026-12-24"), quote(99.0, "2026-12-25T16:00:00Z"), calendar("2026-12-24", "2026-12-23", null))!!, 0.0)
        // A price the feed sent on Saturday, still held on Monday morning.
        assertEquals(25.0, liveChgp(close("2026-12-18"), quote(100.0, "2026-12-19T17:00:00Z"), calendar("2026-12-18", "2026-12-17", "2026-12-21"))!!, 0.0)
    }

    @Test fun `it never spans two sessions, nor a split`() {
        assertNull(liveChgp(close("2026-12-21"), quote(96.0, "2026-12-23T16:00:00Z"), wednesday))   // the store is a day behind
        assertNull(liveChgp(close("2026-12-23"), quote(96.0, "2026-12-22T20:59:00Z"), thursday))    // the price is older than the close
        assertNull(liveChgp(close("2026-12-22", split = "2026-12-23"), quote(50.0, "2026-12-23T16:00:00Z"), wednesday))
        assertEquals(-4.0, liveChgp(close("2026-12-22", split = "2026-12-24"), quote(96.0, "2026-12-23T16:00:00Z"), wednesday)!!, 0.001)
        assertNull(liveChgp(close("2026-12-22"), quote(96.0, "2026-12-23T16:00:00Z"), wednesday.copy(prior = null)))
    }

    @Test fun `the calendar comes with the feed and holds while the door is away`() {
        QuoteHub.reset()
        QuoteHub.applyFrame("""{"seq":1,"feed":{"state":"live","trading_day":false,"prior":["2026-12-24","2026-12-23"]},"quotes":{}}""")
        assertEquals("2026-12-24" to "2026-12-23", QuoteHub.feed.value.prior)
        QuoteHub.applyFailure("door 502")
        assertEquals(Feed("down", "", "", "door 502", emptyMap(), false, null, "2026-12-24" to "2026-12-23"), QuoteHub.feed.value)
        QuoteHub.applyFrame("""{"seq":2,"feed":{"state":"live","trading_day":null,"prior":null},"quotes":{}}""")
        assertNull(QuoteHub.feed.value.prior)
        QuoteHub.reset()
    }

    // ── a name the feed does not follow (#3228) ──

    private val held = wednesday.copy(notLive = mapOf("AAA" to "options flow holds the lines"))
    private fun ms(at: String) = Instant.parse(at).toEpochMilli()

    @Test fun `a session runs from the opening bell, on a day New York trades`() {
        assertEquals("2026-12-23", sessionDay(wednesday, ms("2026-12-23T14:30:00Z")))
        assertNull(sessionDay(wednesday, ms("2026-12-23T14:29:00Z")))
        assertNull(sessionDay(calendar("2026-12-24", "2026-12-23", null), ms("2026-12-25T16:00:00Z")))
        assertNull(sessionDay(wednesday, ms("2026-12-24T16:00:00Z")))   // the feed still speaks of yesterday
    }

    @Test fun `a name the feed does not follow has no change of an earlier day`() {
        val old = quote(96.0, "2026-12-23T15:02:00Z")
        for (q in listOf(null, old)) {
            assertNull(liveChgp(close("2026-12-22"), q, held, "2026-12-23"))
            assertTrue(heldRow(close("2026-12-22"), held, "2026-12-23"))
        }
        assertEquals("close 22 Dec", heldMark(close("2026-12-22"), null, held))
        assertEquals("16:02", heldMark(close("2026-12-22"), old, held))
        assertEquals("22 Dec 21:59", heldMark(close("2026-12-22"), quote(96.0, "2026-12-22T20:59:00Z"), held))
    }

    @Test fun `a missed answer does not bring the old change back`() {
        QuoteHub.reset()
        QuoteHub.applyFrame("""{"seq":1,"feed":{"state":"live","not_live":{"AAA":"over the 90-line cap"},"closes":${ms("2026-12-23T21:00:00Z") / 1000},"prior":["2026-12-22","2026-12-21"]},"quotes":{}}""")
        QuoteHub.applyFailure("door 502")
        assertNull(liveChgp(close("2026-12-22"), null, QuoteHub.feed.value, "2026-12-23"))
        QuoteHub.reset()
    }

    @Test fun `outside a session, with today's close and for a followed name nothing changes`() {
        assertEquals(25.0, liveChgp(close("2026-12-22"), null, held, null)!!, 0.0)
        assertEquals(25.0, liveChgp(close("2026-12-23"), null, held, "2026-12-23")!!, 0.0)
        assertEquals(25.0, liveChgp(close("2026-12-22"), null, wednesday, "2026-12-23")!!, 0.0)
        assertEquals(-4.0, liveChgp(close("2026-12-22"), quote(96.0, "2026-12-23T16:00:00Z"), wednesday, "2026-12-23")!!, 0.001)
    }

    // ── the order of a section ──

    private fun row(t: String, json: String) = Json.parseToJsonElement("""{"sym":"NASDAQ:$t","t":"$t",$json}""") as JsonObject
    private val section = listOf(
        row("ALDR", """"last":100.0,"chgp":10.0,"chg":9.09,"cap":5e9,"next":"2026-12-10 · ibkr""""),
        row("BRIO", """"day":"2026-12-22","last":50.0,"chgp":-2.0,"chg":-1.02,"next":"2026-12-09 · sec""""),
        row("CASK", """"why":"no source""""),
        row("DUNE", """"last":7.5,"chgp":1.0,"chg":0.07,"cap":9e9"""),
    )
    private fun order(key: String, desc: Boolean, values: Map<String, JsonObject> = emptyMap(), last: (String) -> Double? = { null }) =
        watchSorted(section, Sort(key, desc), values, wednesday) { t -> last(t)?.let { quote(it, "2026-12-23T16:00:00Z") } }.map { it["t"]!!.jsonPrimitive.content }

    @Test fun `a sorted section keeps a missing figure last either way`() {
        assertEquals(section, watchSorted(section, null, emptyMap(), wednesday) { null })
        assertEquals(listOf("ALDR", "BRIO", "DUNE", "CASK"), order("last", true))
        assertEquals(listOf("DUNE", "BRIO", "ALDR", "CASK"), order("last", false))
        assertEquals(listOf("DUNE", "ALDR", "BRIO", "CASK"), order("cap", true))
        assertEquals(listOf("DUNE", "CASK", "BRIO", "ALDR"), order("t", true))
        assertEquals(listOf("BRIO", "ALDR", "CASK", "DUNE"), order("next", false))
    }

    @Test fun `it goes by the live figures on screen, and by the tab's own`() {
        // BRIO trades at 55.30 now: 10.6 % over its last close of 50, past ALDR's 10 %; the store says -2 %.
        assertEquals(listOf("BRIO", "ALDR", "DUNE", "CASK"), order("chgp", true) { if (it == "BRIO") 55.3 else null })
        assertEquals(listOf("ALDR", "DUNE", "BRIO", "CASK"), order("chgp", true))
        // The row prints the dollar change as stored, so it stands by that.
        assertEquals(listOf("ALDR", "DUNE", "BRIO", "CASK"), order("chg", true) { if (it == "BRIO") 60.0 else null })
        val trend = mapOf("NASDAQ:CASK" to JsonObject(mapOf("p3M" to JsonPrimitive(4.0))), "DUNE" to JsonObject(mapOf("p3M" to JsonPrimitive(6.0))))
        assertEquals(listOf("DUNE", "CASK", "ALDR", "BRIO"), order("p3M", true, trend))
    }

    @Test fun `a name the feed does not follow is not ranked by an earlier day's move`() {
        val feed = wednesday.copy(notLive = mapOf("ALDR" to "over the 90-line cap"))
        val byMove = watchSorted(section, Sort("chgp", true), emptyMap(), feed, "2026-12-23") { null }
        assertEquals(listOf("DUNE", "BRIO"), byMove.map { it["t"]!!.jsonPrimitive.content }.take(2))
    }

    @Test fun `a tab is sorted by its own columns`() {
        val price = listOf(V1Col("t", "Symbol", null, "sym"), V1Col("last", "Last", "$", "num"), V1Col("chg", "Chg", "$", "signed"))
        assertEquals(listOf("t" to "Symbol", "last" to "Last $", "chg" to "Chg $", "p3M" to "3M"), sortTargets(watchSortColumns(price, "price", false)))
        assertEquals(listOf("t" to "Symbol", "note" to "Short name", "last" to "Last $", "chg" to "Chg $"), sortTargets(watchSortColumns(price, "risk", true)))
    }

    /** An index level is not a price in dollars; its row shares the columns of the stocks (#3069). */
    @Test fun anOpenedMarketSeriesHasNoDollarInItsLabels() {
        val cols = listOf(V1Col("last", "Last", "$", "num"), V1Col("chgp", "Chg%", null, "pct"), V1Col("p1W", "1W", "%", "pct"))
        assertEquals(listOf("Last ($)", "Chg%", "1W (%)"), cols.map { openedLabel(it, series = false) })
        assertEquals(listOf("Last", "Chg%", "1W (%)"), cols.map { openedLabel(it, series = true) })
    }
}
