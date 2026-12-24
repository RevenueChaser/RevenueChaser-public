package com.revenuechaser.v2

import com.revenuechaser.v2.repo.ChangeSet
import com.revenuechaser.v2.repo.KEY_NAMES
import com.revenuechaser.v2.repo.SLIDER_START
import com.revenuechaser.v2.repo.SettingChange
import com.revenuechaser.v2.repo.changeLine
import com.revenuechaser.v2.repo.fmtSetting
import com.revenuechaser.v2.repo.slidersFrom
import com.revenuechaser.v2.ui.FundMatrix
import com.revenuechaser.v2.ui.RULE_SLIDERS
import com.revenuechaser.v2.ui.covers
import com.revenuechaser.v2.ui.fundCount
import com.revenuechaser.v2.ui.fundOwn
import com.revenuechaser.v2.ui.funnelAt
import com.revenuechaser.v2.ui.liveFunnel
import com.revenuechaser.v2.ui.num
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.objects
import com.revenuechaser.v2.ui.parseFundMatrix
import com.revenuechaser.v2.ui.parseScreener
import com.revenuechaser.v2.ui.rulesCoverage
import com.revenuechaser.v2.ui.str
import com.revenuechaser.v2.ui.texts
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.time.ZoneId

/** Invented names with the answers that the web's `fundSelect.ts` gives for each move of the sliders. */
val FUND_RULES_SAMPLE: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/screener/fund-rules.sample.json").readText()).jsonObject }

/** Fundamentals' thresholds, live funnel and rules table against the web's. */
class FundRulesTest {
    private val matrix = FundMatrix(null, FUND_RULES_SAMPLE.obj("matrix")!!)
    private val cards = FUND_RULES_SAMPLE.objects("cards")
    private val answers = FUND_RULES_SAMPLE.objects("answers")
    private fun JsonObject.own() = obj("own")!!.let { o -> o.keys.associateWith { o.num(it)!! } }
    private fun JsonObject.ints(vararg keys: String) = keys.map { num(it)!!.toInt() }

    @Test fun `every move gives the web's exits, cards, counts and table`() {
        assertEquals(7, answers.size)
        for (a in answers) {
            val at = SLIDER_START + a.own()
            val said = a.own().toString()
            val f = funnelAt(matrix, at)
            assertEquals(said, a.obj("exits")!!.ints("k", "m", "j", "n"), listOf('k', 'm', 'j', 'n').map { f.exits[it] })
            assertEquals(said, a.texts("cards"), f.cards.toList())
            a.obj("rules")!!.let { rules ->
                assertEquals(said, rules.keys, f.rules.keys)
                for (id in rules.keys) assertEquals("$said $id", rules.obj(id)!!.ints("pass", "fail", "none", "aside"), f.rules.getValue(id).let { listOf(it.pass, it.fail, it.none, it.aside) })
            }
            for (s in RULE_SLIDERS) assertEquals("$said ${s.id}", a.obj("covers")!!.obj(s.id)!!.ints("pass", "data", "fixed"), covers(cards, s, at).toList())
            val table = rulesCoverage(cards, at, SLIDER_START)
            assertEquals(said, a.obj("coverage")!!.objects("passed").map { it.str("gate") to it.num("count")!!.toInt() }, table.map { it.gate to it.passed })
            assertEquals(
                said, a.obj("coverage")!!.objects("rows").map { listOf(it.str("gate"), it.str("label")) + it.ints("pass", "fail", "unknown") },
                table.flatMap { g -> g.rules.values.map { listOf(g.gate, it.label, it.pass, it.fail, it.unknown) } },
            )
        }
    }

    @Test fun `a matrix that does not give the scan's own exits is not used`() {
        assertTrue(matrix.agrees(SLIDER_START))
        assertFalse(matrix.agrees(SLIDER_START + ("ro40" to 5.0)))
        assertNotNull(liveFunnel(matrix, null, null))
        val other = parseFundMatrix("""{"run_id":"r1","data":${FUND_RULES_SAMPLE.obj("matrix").toString().replace("kmjnkjk", "kkjnkjk")}}""".toByteArray())!!
        assertEquals("r1", other.runId)
        assertNull(liveFunnel(other, null, null))
        // Then a moved slider hides nothing.
        assertNull(fundCount(emptyList(), null, SLIDER_START + ("ro40" to 5.0), other).live)
    }

    @Test fun `the names that would enter are those the scan left out`() {
        val live = liveFunnel(matrix, null, SLIDER_START + mapOf("ro40" to 0.0, "rs_6m" to 0.2))!!
        assertEquals(listOf("MOMO", "NONE"), live.entering)
        assertTrue(liveFunnel(matrix, null, null)!!.entering.isEmpty())
    }

    /** The scan ran at a saved setting: the sliders start there and "moved" is measured from there. */
    @Test fun `the scan's own saved thresholds are the start`() {
        val head = Json.parseToJsonElement("""{"thresholds":{"RO40_MIN":35,"DIST_52W_MAX":0.2}}""").jsonObject
        val start = slidersFrom(head.obj("thresholds"))
        assertEquals(listOf(35.0, 0.8), listOf(start["ro40"], start["near_52w_high"]))
        assertNull(fundOwn(start, head))
        assertNotNull(fundOwn(SLIDER_START, head))
        val rows = parseScreener(fixture("fundamentals.json"), 0)!!.tabs[0].rows
        val names = Json.parseToJsonElement(FUND_RULES_SAMPLE.obj("matrix").toString().replace("CARD", rows[0].ticker!!).replace("NETC", rows[1].ticker!!)).jsonObject
        fun shown(own: Map<String, Double>?) = fundCount(rows, head, own, FundMatrix(null, names)).let { at -> rows.filter(at.shows).map { it.ticker } }
        assertEquals(rows.map { it.ticker }, shown(null))
        assertEquals(rows.map { it.ticker }, shown(start))
        // The Rule of 40 at 40 again: the second name has 38 and fails Quality at a ROIC of 18%.
        assertEquals(listOf(rows[0].ticker), shown(start + mapOf("ro40" to 40.0, "roic" to 0.18)))
    }

    @Test fun `a saved change says who, when, from and to`() {
        val h = ChangeSet(1, 1_797_000_000.0, "avo", listOf(SettingChange("RO40_MIN", 40.0, 35.0, false), SettingChange("GM_MIN", 0.35, 0.3, true)))
        assertEquals("11 Dec 2026, 15:40 · avo: ${KEY_NAMES["RO40_MIN"]} ${fmtSetting("RO40_MIN", 40.0)} → ${fmtSetting("RO40_MIN", 35.0)}, ${KEY_NAMES["GM_MIN"]} ${fmtSetting("GM_MIN", 0.35)} → ${fmtSetting("GM_MIN", 0.3)} (default)", changeLine(h, ZoneId.of("Europe/Amsterdam")))
    }

    @Test fun `a slider stands on its steps, and the scan's own values are no thresholds of the reader`() {
        val by = RULE_SLIDERS.associateBy { it.id }
        assertEquals(0.35, by.getValue("growth").at(0.3512), 0.0)
        assertEquals(1.0, by.getValue("near_52w_high").at(1.3), 0.0)
        assertEquals(-0.5, by.getValue("rs_6m").at(-0.9), 0.0)
        assertEquals(listOf("40", "20%", "3.5×"), listOf(by.getValue("ro40").text(40.0), by.getValue("growth").text(0.2), by.getValue("net_debt_ebitda").text(3.5)))
        assertNull(fundOwn(SLIDER_START, null))
        // Each slider's start is on its step, so a press away and back ends where the scan was.
        for (s in RULE_SLIDERS) assertEquals(s.id, SLIDER_START.getValue(s.id), s.at(s.at(SLIDER_START.getValue(s.id) + s.step) - s.step), 0.0)
    }
}
