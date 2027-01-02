package com.revenuechaser.v2

import com.revenuechaser.v2.ui.F13Across
import com.revenuechaser.v2.ui.F13Panel
import com.revenuechaser.v2.ui.VixPanel
import com.revenuechaser.v2.ui.nearest
import com.revenuechaser.v2.ui.parseVix
import com.revenuechaser.v2.ui.placesOf
import com.revenuechaser.v2.ui.vixExpiryLabel
import com.revenuechaser.v2.ui.vixHeadline
import com.revenuechaser.v2.ui.vixIndex
import com.revenuechaser.v2.ui.vixPositioning
import com.revenuechaser.v2.ui.vixTerm
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** The web's own invented envelope; the sentences below are what `v2/web/src/vix/data.ts` prints for it. */
val VIX_SAMPLE: ByteArray by lazy { File("../../web/tests/fixtures/vix-sample.json").readBytes() }

/** VIX parity with `v2/web/src/vix/`. */
class VixTest {
    private val run = parseVix(VIX_SAMPLE)!!
    private fun panels(expiry: Int) = vixPositioning(run, run.expiries[expiry])
    private fun VixPanel.values(series: Int) = chart!!.series[series].second

    @Test fun `the head names the session and the day the open interest is of`() {
        assertEquals("VIX 17.39 · session 2026-12-18 · open interest at the close of 2026-12-17", vixHeadline(run))
        assertEquals(listOf("23 Dec · 5d", "30 Dec · 12d", "6 Jan · 19d"), run.expiries.map { vixExpiryLabel(it.expiry, it.dte) })
    }

    @Test fun `open interest stands per strike, calls above and puts below, with VIX between its strikes`() {
        val oi = panels(0)[0]
        assertEquals("Open interest by strike", oi.title)
        assertEquals("Calls 84,000 · Puts 100,100 contracts.", oi.says)
        assertEquals(listOf("12", "13", "14", "15"), oi.chart!!.labels.take(4))
        assertEquals(listOf(4200.0, 5100.0, 6800.0, 9400.0), oi.values(0).take(4))
        assertTrue(oi.values(1).all { it!! <= 0 })
        // A put is drawn below the line and said without a sign.
        assertEquals("9,400", oi.chart!!.said(-9400.0))
        val (at, said) = oi.chart!!.across!!.marker!!
        assertEquals(5.39, at, 1e-9)
        assertEquals("VIX 17.39", said)
    }

    @Test fun `the change keeps its sign and is counted`() {
        val change = panels(0)[1]
        assertEquals("Change in open interest since 2026-12-16", change.title)
        assertEquals("Net change: Calls +3,284 · Puts -2,657 contracts.", change.says)
        assertEquals("-264", change.chart!!.said(change.values(1)[3]))
        assertEquals("Net change: Calls +2,004 · Puts -1,463 contracts.", panels(1)[1].says)
    }

    @Test fun `a new expiry has no comparison`() {
        val change = panels(2)[1]
        assertNull(change.chart)
        assertNull(change.says)
        assertEquals("New expiry: no prior session to compare.", change.none)
    }

    @Test fun `the marker is not drawn off the axis`() {
        val strikes = listOf(12.0, 13.0, 15.0)
        assertEquals(1.0, vixIndex(strikes, 13.0)!!, 0.0)
        assertEquals(1.5, vixIndex(strikes, 14.0)!!, 0.0)
        assertEquals(0.0, vixIndex(strikes, 12.0)!!, 0.0)
        assertNull(vixIndex(strikes, 11.0))
        assertNull(vixIndex(strikes, 16.0))
    }

    @Test fun `the term structure says its own numbers`() {
        val term = vixTerm(run)
        assertEquals(
            listOf(
                "Front expiry 23 Dec: ATM IV 81.2% · farthest expiry 17 Mar: 75.2%.",
                "All expiries: Calls 242,700 · Puts 268,100 contracts.",
                "Session 2026-12-18: front-month Calls 114,011 contracts.",
                "Last close: VIX 15.53 on 2026-12-18.",
            ),
            term.map { it.says },
        )
        // The IV stands against days, not side by side, and an expiry without one is a gap.
        assertEquals(listOf(5.0, 12.0, 19.0, 33.0, 61.0, 89.0), term[0].chart!!.across!!.at)
        assertEquals(listOf("5d", "47d", "89d"), term[0].chart!!.across!!.ticks)
        assertTrue("the last point is the farthest expiry, not today's (#3452)", term[0].chart!!.across!!.names)
        assertNull(term[0].values(0)[2])
        assertEquals("81.2%", term[0].chart!!.said(term[0].values(0)[0]))
    }

    @Test fun `the farthest expiry with an IV is named as that, and the last close skips a gap`() {
        val text = VIX_SAMPLE.decodeToString().replace(Regex("\"atm_iv\":\\s*0\\.752"), "\"atm_iv\": null").replace(Regex("15\\.53(\\s*])"), "null$1")
        val term = vixTerm(parseVix(text.toByteArray())!!)
        assertEquals("Front expiry 23 Dec: ATM IV 81.2% · farthest expiry with an IV 17 Feb: 74.1%.", term[0].says)
        assertEquals("Last close: VIX 15.55 on 2026-12-17.", term[3].says)
    }

    @Test fun `a chart's places are shares of the width, or values`() {
        val strikes = placesOf(panels(1)[0].chart!!, 1200f)
        assertEquals(12, strikes.size)
        assertEquals(50f, strikes[0], 0.01f)
        assertEquals(150f, strikes[1], 0.01f)
        assertEquals(1, nearest(strikes, 120f))
        // 5 days at the left end and 89 at the right: 47 days would stand in the middle, so 33 days stand left of it.
        val days = placesOf(vixTerm(run)[0].chart!!, 1000f)
        assertEquals(listOf(20f, 980f), listOf(days.first(), days.last()))
        assertEquals(340f, days[3], 0.01f)
        assertEquals(3, nearest(days, 400f))
        // One expiry alone.
        val one = F13Panel("t", "n", false, listOf("a"), listOf(1.0), null, 0, "", across = F13Across(at = listOf(5.0)))
        assertEquals(1, placesOf(one, 1000f).size)
    }

    @Test fun `a strike without a number takes its figures with it`() {
        val e = parseVix("""{"data":{"positioning":{"expiries":[{"expiry":"2026-12-23","strikes":[12,null,14],"call_oi":[1,2,3],"put_oi":[4,5]}]}}}""".toByteArray())!!.expiries[0]
        assertEquals(listOf(12.0, 14.0), e.strikes)
        assertEquals(listOf(1.0, 3.0), e.calls)
        assertEquals(listOf(4.0, null), e.puts)
    }

    @Test fun `the year stands on its dates`() {
        val across = vixTerm(run)[3].chart!!.across!!
        assertEquals(run.sessions.size, across.at!!.size)
        assertEquals(run.sessions.last(), across.ticks!!.last())
    }

    @Test fun `an envelope without a session is empty, not an error`() {
        val none = parseVix("""{"run_id":"r","data_asof":null,"data":{"session":null,"spot":null,"positioning":{"expiries":[]},"term":{"expiries":[]},"history":{"sessions":[],"front_call_oi":[],"vix_close":[]}}}""".toByteArray())!!
        assertNull(none.session)
        assertTrue(none.expiries.isEmpty() && vixTerm(none).isEmpty())
    }
}
