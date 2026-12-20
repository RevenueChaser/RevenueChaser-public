package com.revenuechaser.v2

import com.revenuechaser.v2.repo.QuoteHub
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
}
