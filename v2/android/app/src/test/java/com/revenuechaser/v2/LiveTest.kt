package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Feed
import com.revenuechaser.v2.repo.QuoteHub
import com.revenuechaser.v2.repo.TAILNET_OFF
import com.revenuechaser.v2.ui.Bars
import com.revenuechaser.v2.ui.Flow
import com.revenuechaser.v2.ui.FlowTable
import com.revenuechaser.v2.ui.LiveUiState
import com.revenuechaser.v2.ui.barSaid
import com.revenuechaser.v2.ui.barTicks
import com.revenuechaser.v2.ui.barsShown
import com.revenuechaser.v2.ui.expiries
import com.revenuechaser.v2.ui.feedAway
import com.revenuechaser.v2.ui.feedLine
import com.revenuechaser.v2.ui.fiveLabel
import com.revenuechaser.v2.ui.fixed
import com.revenuechaser.v2.ui.flowBanner
import com.revenuechaser.v2.ui.flowGaps
import com.revenuechaser.v2.ui.isOld
import com.revenuechaser.v2.ui.lastFive
import com.revenuechaser.v2.ui.marketOpen
import com.revenuechaser.v2.ui.notLiveText
import com.revenuechaser.v2.ui.parseBars
import com.revenuechaser.v2.ui.parseLiveFlow
import com.revenuechaser.v2.ui.quoteTime
import com.revenuechaser.v2.ui.sameSession
import com.revenuechaser.v2.ui.strikes
import com.revenuechaser.v2.ui.take
import com.revenuechaser.v2.ui.typedTicker
import com.revenuechaser.v2.ui.wholeDay
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.After
import org.junit.Before
import org.junit.Test
import java.io.File
import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime

class LiveTest {
    @Before @After fun emptyHub() = QuoteHub.reset()

    private fun ny(y: Int, m: Int, d: Int, h: Int, min: Int): Long =
        ZonedDateTime.of(y, m, d, h, min, 0, 0, ZoneId.of("America/New_York")).toInstant().toEpochMilli()

    private fun feed(
        state: String = "live",
        since: String = "",
        linesUsed: String = "",
        lastError: String = "",
        notLive: Map<String, String> = emptyMap(),
    ) = Feed(state, since, linesUsed, lastError, notLive)

    private val NOW = Instant.parse("2026-12-18T09:00:30Z").toEpochMilli()

    @Test fun marketOpenIsNewYorkWeekdays0930To1600() {
        // Tue 15 Dec 2026
        assertTrue(marketOpen(ny(2026, 12, 15, 10, 0)))
        assertFalse(marketOpen(ny(2026, 12, 15, 9, 29)))
        assertTrue(marketOpen(ny(2026, 12, 15, 9, 30)))
        assertFalse(marketOpen(ny(2026, 12, 15, 16, 0)))
        // Sat 19 Dec 2026 10:00 New York
        assertFalse(marketOpen(ny(2026, 12, 19, 10, 0)))
        // Sun 20 Dec 2026 10:00 New York
        assertFalse(marketOpen(ny(2026, 12, 20, 10, 0)))
    }

    @Test fun `a half day ends when the door says`() {
        val closes = ny(2026, 12, 24, 13, 0) / 1000
        QuoteHub.applyFrame("""{"seq":1,"feed":{"state":"live","trading_day":true,"closes":$closes},"quotes":{}}""")
        assertEquals(closes, QuoteHub.feed.value.closes)
        assertTrue(marketOpen(ny(2026, 12, 24, 12, 59), closes))
        assertFalse(marketOpen(ny(2026, 12, 24, 13, 0), closes))
        assertFalse(marketOpen(ny(2026, 12, 24, 9, 0), closes))
        QuoteHub.applyFrame("""{"seq":1,"feed":{"state":"live","trading_day":false,"closes":null},"quotes":{}}""")
        assertNull(QuoteHub.feed.value.closes)
    }

    @Test fun feedLineSaysWhatTheFeedIsDoing() {
        assertEquals("muted" to "Connecting to the live feed", feedLine(feed(), false, true, null, NOW))

        assertEquals("amber" to "Feed down · door 502", feedLine(feed("down", lastError = "door 502"), true, true, null, NOW))
        assertEquals("amber" to "Feed down", feedLine(feed("down"), true, true, null, NOW))
        val since = 1700000000L * 1000
        val hhmm = Instant.ofEpochMilli(since).atZone(ZoneId.of("Europe/Amsterdam"))
            .format(java.time.format.DateTimeFormatter.ofPattern("HH:mm"))
        assertEquals("amber" to "Feed down since $hhmm · door 502", feedLine(feed("down", since = "1700000000", lastError = "door 502"), true, true, null, NOW))
        assertEquals("amber" to "Feed down since $hhmm", feedLine(feed("down", since = "1700000000"), true, true, null, NOW))

        assertEquals(
            "amber" to "Feed stale · the ingest stopped answering",
            feedLine(feed("stale"), true, true, null, NOW),
        )

        // The phone's own fault is not the feed's: no "Feed down".
        assertEquals("amber" to "Tailscale is off on this phone", feedLine(feed(TAILNET_OFF), true, true, null, NOW))
        assertEquals("Tailscale is off on this phone.", feedAway(feed(TAILNET_OFF)))
        assertEquals("the live feed is not running. (door 502)", feedAway(feed("down", lastError = "door 502")))

        assertEquals("muted" to "Market closed", feedLine(feed(), true, false, null, NOW))
        val last = Instant.parse("2026-12-18T09:00:00Z").toEpochMilli()
        assertEquals(
            "muted" to "Market closed · last quote 10:00",
            feedLine(feed(), true, false, last, NOW),
        )
        // An older session's quote says its day.
        assertEquals("muted" to "Market closed · last quote 17 Dec 21:59", feedLine(feed(), true, false, Instant.parse("2026-12-17T20:59:00Z").toEpochMilli(), NOW))

        assertEquals("pos" to "Live · 12 lines", feedLine(feed(linesUsed = "12"), true, true, null, NOW))
        assertEquals("pos" to "Live · 0 lines", feedLine(feed(linesUsed = ""), true, true, null, NOW))
    }

    @Test fun quoteTimeIsSecondsUnderAMinuteThenAmsterdamWallTime() {
        val now = Instant.parse("2026-12-18T09:00:30Z").toEpochMilli()
        assertEquals("12s", quoteTime(now / 1000.0 - 12.4, now))
        assertEquals("0s", quoteTime(now / 1000.0 + 5.0, now))
        assertEquals("09:58", quoteTime((now / 1000.0) - 120.0, now))
    }

    @Test fun `a price of an older session says its day`() {
        assertEquals("17 Dec 21:59", quoteTime(Instant.parse("2026-12-17T20:59:00Z").epochSecond.toDouble(), NOW))
        assertTrue(sameSession(NOW, Instant.parse("2026-12-19T03:00:00Z").toEpochMilli()))   // still the 18th in New York
        assertFalse(sameSession(NOW, Instant.parse("2026-12-17T20:59:00Z").toEpochMilli()))
    }

    @Test fun `why a ticker is not live, and what is a ticker`() {
        assertEquals(listOf("not live (line cap)", "not live (options flow)", "not live (IBKR refused)"), listOf("past the 90-line cap", "its line went to the options flow", "200 No security definition").map(::notLiveText))
        assertEquals(listOf("BRK.B", null, null, null), listOf(" brk.b ", "", "two words", ".X").map(::typedTicker))
    }

    /** Redis was emptied and counts again: a lower number with a later time is new, an old empty answer is not. */
    @Test fun `quotes go on after the feed counts from the start again`() {
        fun frame(seq: Int, state: String, quote: String) = QuoteHub.applyFrame("""{"seq":$seq,"feed":{"state":"$state","since":"","lines_used":"1","last_error":"","not_live":{},"trading_day":false},"quotes":{$quote}}""")
        fun quote(last: Double, ts: Int, seq: Int) = """"RSET":{"last":$last,"ts":$ts,"seq":$seq}"""
        frame(900_000, "live", quote(10.0, 1_000, 900_000))
        assertFalse(QuoteHub.feed.value.tradingDay)
        assertFalse(frame(899_999, "live", ""))
        assertEquals(900_000L, QuoteHub.seq.value)
        assertTrue(frame(3, "live", quote(11.0, 1_005, 3)))
        assertEquals(11.0, QuoteHub.currentQuote("RSET")!!.last!!, 0.0)
        assertEquals(3L, QuoteHub.seq.value)
        frame(4, "live", quote(9.0, 1_004, 2))   // older by both: stays out
        assertEquals(11.0, QuoteHub.currentQuote("RSET")!!.last!!, 0.0)
    }

    @Test fun `the option figures go with the switch and with the ticker`() {
        val ui = LiveUiState().apply { open("ALDR"); showFlow(true) }
        val drawn = FlowTable(Flow(1.0, null, true, emptyList(), 0, 0, null), emptyMap())
        ui.table = drawn
        ui.open("ALDR")
        assertEquals(drawn, ui.table)
        ui.showFlow(false)
        assertNull(ui.table)
        ui.table = drawn
        ui.bars = bars(2)
        ui.open("BRIO")
        assertNull(ui.table)
        assertNull(ui.bars)
    }

    // ── the one-minute bars ──

    private fun bars(n: Int, late: Double = 0.0) = Bars(
        List(n) { 1_797_604_200L + 60L * it }, List(n) { 10.0 }, List(n) { 11.0 }, List(n) { 9.0 }, List(n) { 10.0 + it }, List(n) { 1_234.0 }, 1_797_604_200.0 + 60 * n + late, null,
    )

    @Test fun `the bars are read in their columns, or not at all`() {
        val b = parseBars("""{"t":[60,120],"o":[1,2],"h":[3,4],"l":[0.5,1],"c":[2,3],"v":[10,20],"ts":179.5}""")!!
        assertEquals(listOf(60L, 120L), b.t)
        assertEquals(listOf(2.0, 3.0), b.c)
        assertTrue(b.forming(179_900))   // written in the last bar's own minute
        assertTrue(b.forming(184_999))
        assertFalse(b.forming(185_000))  // that minute is over, and after the close nothing newer is written
        assertFalse(bars(2).forming(0))
        assertNull(parseBars("""{"t":[60,120],"o":[1],"h":[3,4],"l":[0.5,1],"c":[2,3],"v":[10,20],"ts":1}"""))
        assertEquals("no security definition", parseBars("""{"t":[],"o":[],"h":[],"l":[],"c":[],"v":[],"ts":1.25,"error":"no security definition"}""")!!.error)
    }

    @Test fun `the chart follows the newest bar until it is dragged`() {
        val b = bars(100)
        assertEquals(70..99, barsShown(b, null, 30))
        assertEquals(21..50, barsShown(b, b.t[50], 30))
        assertEquals(0..29, barsShown(b, b.t[3], 30))   // never past the first
        assertEquals(0..4, barsShown(bars(5), null, 30))
    }

    @Test fun `a minute is said with its figures, and the day once`() {
        val b = bars(3, late = -30.0)
        assertEquals("Minute 18 Dec 15:30: open 10.00, high 11.00, low 9.00, close 10.00, volume 1,234.", barSaid(b, 0, true))
        assertTrue(barSaid(b, 2, true).startsWith("Running minute 18 Dec 15:32"))
        assertTrue(barSaid(bars(3), 2, false).startsWith("Last minute 18 Dec 15:32"))
        assertEquals(listOf("18 Dec 15:30", "15:31", "15:32"), barTicks(b, 0..2))
    }

    // ── the option flow, held to the web's own answers (`flow.sample.json`) ──

    @Test fun `the option flow is the web's`() {
        val sample = Json.parseToJsonElement(File("../../web/src/live/flow.sample.json").readText()).jsonObject
        var table: FlowTable? = null
        sample["steps"]!!.jsonArray.map { it.jsonObject }.forEach { step ->
            val want = step["answer"]!!.jsonObject
            fun said(key: String) = want[key]!!.jsonPrimitive.content
            val next = take(table, parseLiveFlow(step["flow"]!!.toString())!!).also { table = it }
            val f = next.flow
            assertEquals(want["expiries"]!!.jsonArray.map { it.jsonPrimitive.content }, expiries(f))
            assertEquals(said("gaps"), flowGaps(f))
            assertEquals(want["old"]!!.jsonPrimitive.boolean, isOld(f, step["now"]!!.jsonPrimitive.long))
            want["tables"]!!.jsonObject.forEach { (exp, rows) ->
                val got = strikes(f, exp).map { r -> listOf(fixed(r.strike, 2)) + listOf(lastFive(r.call), wholeDay(r.call), wholeDay(r.put), lastFive(r.put)).flatMap { listOf(it.figure, it.detail) } }
                assertEquals(rows.jsonObject["rows"]!!.jsonArray.map { r -> r.jsonArray.map { it.jsonPrimitive.content } }, got)
                assertEquals(rows.jsonObject["five"]!!.jsonPrimitive.content, fiveLabel(next, exp))
            }
        }
    }

    @Test fun `the line over the option table`() {
        fun flow(open: Boolean, behind: Int) = Flow(NOW / 1000.0 - behind, null, open, emptyList(), 0, 0, null)
        assertNull(flowBanner(flow(true, 3), false, NOW))
        assertEquals("Old figures: the last update came at 10:00, 25s ago." to true, flowBanner(flow(true, 25), false, NOW))
        assertEquals("Old figures: the last update came at 09:58, 2m ago." to true, flowBanner(flow(true, 125), false, NOW))
        assertEquals("Options are closed. These are the last figures, from 10:00." to false, flowBanner(flow(false, 25), false, NOW))
        assertEquals("The live feed is not running. These are the last figures, from 10:00." to true, flowBanner(flow(true, 3), true, NOW))
        assertEquals("Tailscale is off on this phone. These are the last figures, from 10:00." to true, flowBanner(flow(true, 3), true, NOW, tailnetOff = true))
    }
}
