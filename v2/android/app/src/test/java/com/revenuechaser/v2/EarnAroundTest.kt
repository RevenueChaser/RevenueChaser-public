package com.revenuechaser.v2

import com.revenuechaser.v2.ui.EA_CUT
import com.revenuechaser.v2.ui.EA_NO_FUND
import com.revenuechaser.v2.ui.EA_NO_LINE
import com.revenuechaser.v2.ui.EA_PAST_ONLY
import com.revenuechaser.v2.ui.EA_READING
import com.revenuechaser.v2.ui.EaPanel
import com.revenuechaser.v2.ui.EaRead
import com.revenuechaser.v2.ui.EaReport
import com.revenuechaser.v2.ui.eaApart
import com.revenuechaser.v2.ui.eaColumn
import com.revenuechaser.v2.ui.eaDay
import com.revenuechaser.v2.ui.eaEps
import com.revenuechaser.v2.ui.eaEpsTone
import com.revenuechaser.v2.ui.eaNotes
import com.revenuechaser.v2.ui.eaPercent
import com.revenuechaser.v2.ui.eaPoints
import com.revenuechaser.v2.ui.eaScale
import com.revenuechaser.v2.ui.eaTone
import com.revenuechaser.v2.ui.eaWhen
import com.revenuechaser.v2.ui.earnAroundPath
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.parseAround
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** The web's invented answers, written by `module_earnings_radar/tests/around_rows.py`: whole, options, fresh, young and none. */
private val AROUND: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/earnings/around.sample.json").readText()).jsonObject }
fun aroundRead(key: String): EaRead = parseAround(200, AROUND.obj(key)!!.toString())

/** "Moves around earnings" on the phone (C47, #2983): the same lines and the same words as the web's panel (`Around.test.tsx`, `around.test.ts`). */
class EarnAroundTest {
    private fun answer(key: String) = aroundRead(key).answer!!
    private fun panel(key: String, window: Int = 8, sector: Boolean = false, split: Boolean = false) = EaPanel(answer(key), window, sector, split)
    private fun report(o: String) = EaReport(Json.parseToJsonElement(o).jsonObject)

    @Test fun theAnswerIsReadWhole() {
        val a = answer("whole")
        assertEquals(listOf(41, 8, 3, 4, 4, 2), listOf(a.days.size, a.reports.size, a.before.size, a.after.size, a.needs, a.sideNeeds))
        assertEquals("ZQIND" to "Capital Goods", a.sector)
        assertEquals(listOf(0.064, 0.10738, -0.02584), a.implied!!.let { listOf(it.pct, it.up, it.down) })
        for (window in listOf(4, 8)) for (sector in listOf(false, true)) assertEquals(7, a.averages(window, sector).mean.size)
        assertEquals("api/v1/proxy/api/earnings/v2/around?ticker=BRK-B", earnAroundPath("BRK-B"))
    }

    /** The phone does not draw the option days yet (#2963): an answer that holds them is read like one without. */
    @Test fun anAnswerWithOptionDaysIsReadLikeOneWithout() {
        val (with, without) = EaPanel(answer("options"), 8, false, false) to panel("whole")
        assertEquals(listOf(without.past.size, without.leadName, without.pricedName), listOf(with.past.size, with.leadName, with.pricedName))
    }

    @Test fun eightThinLinesOneAverageTheComingReportAndTheBand() {
        val p = panel("whole")
        assertEquals(listOf(8, 1), listOf(p.others.size, p.strong.count { it.mean.line != null }))
        assertEquals(listOf("Average", "7 reports"), p.strong.single().let { listOf(it.name, p.valueOf(it)) })
        assertEquals("Coming report, 24 Dec 2026", p.leadName)
        assertEquals("Options priced ±6.4%", p.pricedName)
        assertEquals("+8.6%", eaPercent(p.strong.single().mean.line!![40]))
        assertEquals(4, panel("whole", window = 4).past.size)
    }

    @Test fun withoutAComingReportTheNewestStandsOutAndIsNotDrawnTwice() {
        val p = panel("fresh")
        assertEquals("Newest report, 9 Dec 2026", p.leadName)
        assertEquals(7, p.others.size)
        assertTrue("From some day fewer reports stand behind the average", p.strong.single().mean.partial != null)
        val out = AROUND.obj("whole")!!.let { w -> JsonObject(w + ("coming" to JsonObject(w.obj("coming")!! + ("out" to Json.parseToJsonElement("true"))))) }
        assertEquals("Report just out, 24 Dec 2026", EaPanel(parseAround(200, out.toString()).answer!!, 4, sector = false, split = false).leadName)
    }

    @Test fun beatAndNotAreTwoAverages() {
        val p = panel("whole", split = true)
        assertEquals(listOf("Beat: 3 reports", "Did not beat: 3 reports, 1 met"), p.strong.map { "${it.name}: ${p.valueOf(it)}" })
        assertEquals(listOf("pos", "neg"), p.strong.map { it.tone })
        assertEquals(listOf("Did not beat: 1 report, an average needs 2."), panel("whole", window = 4, split = true).short)
    }

    @Test fun againstTheSectorHasNoBand() {
        val p = panel("whole", sector = true)
        assertNull(p.priced)
        assertEquals(p.a.coming!!.view(true)!!.line, p.lead)
        assertTrue("The fund's move is taken off", p.lead != p.a.coming!!.view(false)!!.line)
        assertTrue(p.foot.startsWith("The company's move minus the move of ZQIND (Capital Goods) over the same days. Each line starts at 0"))
        assertTrue(p.sentence.startsWith("Against the sector after the report: one day later 4 of 7 stood higher, +0.3% on average;"))
        assertEquals("Average of 7, and how many did better", p.sumHead)
    }

    @Test fun theSentencesAreTheWebs() {
        val p = panel("whole")
        assertEquals("Hour not known for 1 of 7 reports: their +1d holds two sessions, the report day and the next.", p.amber)
        assertEquals("After the report: one day later 4 of 7 stood higher, +0.5% on average; four weeks later 5 of 7 stood higher, +4.3% on average.", p.sentence)
        assertEquals("Each line starts at 0 four weeks before its report. Splits are taken out, dividends are not. Prices to 23 Dec 2026. The shaded move is for the report alone, as far down as up.", p.foot)
        assertEquals("Average of 7, and how many rose", p.sumHead)
        assertEquals("beat by $0.09", eaEps(p.past[0]))
        assertEquals(listOf(1), p.past.indices.filter(p::cutUnder))
        assertEquals("The kind of EPS changes under the last report shown: nothing is below it", emptyList<Int>(), panel("whole", window = 2).let { q -> q.past.indices.filter(q::cutUnder) })
    }

    /** The web keeps these in its panel's file, so they are read there. */
    @Test fun theSentencesWithoutAFigureAreTheWebsToo() {
        val web = File("../../web/src/earnings/Around.tsx").readText()
        for (said in listOf(EA_READING, EA_NO_FUND, EA_NO_LINE, EA_CUT, EA_PAST_ONLY)) assertTrue(said, said in web)
    }

    @Test fun tooFewNoFundFarAwayAndNoneEachSaySo() {
        val p = panel("young", sector = true)
        assertEquals("Without a fund the company's own move is shown", false, p.sector)
        assertEquals(listOf("Average: 3 reports, an average needs 4."), p.short)
        assertEquals("The next report, 18 Feb 2027, is more than four weeks away.", p.a.why)
        assertTrue(p.amber.startsWith("Hour not known for 3 of 3 reports"))
        assertEquals("No past report is stored for this company.", aroundRead("none").instead)
        assertEquals("", aroundRead("young").instead)
        for (end in listOf("", ".")) assertEquals("Moves around earnings could not be read: the stored prices or reports could not be read.", parseAround(503, """{"ok":false,"error":"the stored prices or reports could not be read$end"}""").instead)
        assertEquals("HTTP 502", parseAround(502, "<html>").failed)
        assertEquals("HTTP 200", parseAround(200, "{}").failed)
    }

    @Test fun aFigureReadsAsOnTheWeb() {
        assertEquals(listOf("+4.2", "-4.2", "0.0", "0.0", "—"), listOf(0.0421, -0.0421, 0.0004, -0.0004, null).map(::eaPoints))
        assertEquals(listOf("+10.0%", "—"), listOf(0.1, null).map(::eaPercent))
        assertEquals(listOf("pos", "neg", "", ""), listOf(0.0421, -0.0421, 0.0004, null).map(::eaTone))
        val said = listOf("""{"eps":1.4,"est":1.31,"beat":true}""", """{"eps":1.22,"est":1.25,"beat":false}""", """{"eps":0.504,"est":0.5,"beat":true}""",
            """{"eps":1,"est":1,"beat":false}""", """{"eps":1,"est":null,"beat":null}""", """{"eps":null,"est":1,"beat":null}""").map(::report)
        assertEquals(listOf("beat by $0.09", "missed by $0.03", "beat by $0.004", "met the estimate", "no estimate stored", "EPS not stored"), said.map(::eaEps))
        assertEquals(listOf("pos", "neg", "pos", "", "", ""), said.map(::eaEpsTone))
        assertEquals(listOf("hour not known", "these weeks also hold the report of 1 May 2025", "another source says 10 Apr 2025: not in the averages", "no price from four weeks before: not in the averages"),
            eaNotes(report("""{"known":false,"also":["2025-05-01"],"unsure":"2025-04-10","own":{"line":null,"moves":[]}}""")))
        assertEquals("5 Jan 2026", eaDay("2026-01-05"))
        assertEquals(listOf("4 weeks before", "1 week before", "3 days before", "the last close before the report", "1 day after", "2 weeks after"), listOf(-20, -5, -3, 0, 1, 10).map(::eaWhen))
        assertEquals(listOf("-4w", "-1w", "+1d", "+2w"), listOf(-20, -5, 1, 10).map(::eaColumn))
    }

    @Test fun theScaleHasRoundStepsAndZero() {
        for (values in listOf(listOf(0.12, -0.03), listOf(-0.4), listOf(0.001), listOf(1.7, 0.2), emptyList())) {
            val s = eaScale(values)
            assertTrue("$values", (values + 0.0).all { it in s.lo..s.hi })
            assertTrue("$values", 0.0 in s.ticks && s.ticks.size in 2..8)
        }
        assertEquals("Two end figures keep a line of text between them", listOf(94f, 106f), eaApart(listOf(99f, 101f), 12f))
        assertEquals(listOf(106f, 94f), eaApart(listOf(101f, 99f), 12f))
        assertEquals(listOf(10f, 50f), eaApart(listOf(10f, 50f), 12f))
    }
}
