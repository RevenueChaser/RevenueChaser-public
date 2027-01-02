package com.revenuechaser.v2

import com.revenuechaser.v2.ui.ALL_WIDGETS
import com.revenuechaser.v2.ui.BOARDS_WIDGET
import com.revenuechaser.v2.ui.BREADTH_WIDGET
import com.revenuechaser.v2.ui.CALENDAR_WIDGET
import com.revenuechaser.v2.ui.CURVE_WIDGET
import com.revenuechaser.v2.ui.MACRO_WIDGETS
import com.revenuechaser.v2.ui.NO_CARDS
import com.revenuechaser.v2.ui.RISK_WIDGET
import com.revenuechaser.v2.ui.SERIES_WIDGET
import com.revenuechaser.v2.ui.asofDated
import com.revenuechaser.v2.ui.asofOf
import com.revenuechaser.v2.ui.widgetsNow
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Test
import java.time.Instant

/** The macro widgets over the Welcome job's real part shapes (`macro.fixture.json`, read 11 Dec 2026). */
class WidgetsTest {
    private val savedClock = widgetsNow

    @Before fun pinClock() {
        widgetsNow = { Instant.parse("2026-12-11T17:00:00Z").toEpochMilli() }
    }

    @After fun restoreClock() {
        widgetsNow = savedClock
    }

    private fun part(json: String): JsonElement = Json.parseToJsonElement(json)

    /** As `widgets.test.ts`: a part whose own date is null has no dated figure, so not the board's date (#2689). */
    @Test fun aPartWithoutADateOfItsOwnShowsNone() {
        fun asof(json: String) = asofOf(part(json).jsonObject)
        assertEquals("2026-12-01", asof("""{"part":"macro-stress","data_asof":"2026-12-04","data":{"as_of":"2026-12-01"}}"""))
        assertEquals(null, asof("""{"part":"macro-risk","data_asof":"2026-12-04","data":{"as_of":null}}"""))
        assertEquals("2026-12-04", asof("""{"part":"ag-top","data_asof":"2026-12-04","data":{"cards":[]}}"""))
    }

    private val breadth = """
        {"as_of":"2026-12-10","source":"prices store","universe":5325,"names":5299,
         "advancers":798,"decliners":4381,"above_50d":1458,"above_50d_of":5257,
         "pct_above_50d":27.7,"near_high":297,"near_high_of":4974,"pct_near_high":6.0,
         "line":{"session_date":["2026-12-09","2026-12-10"],
                 "pct_above_50d":[35.3,27.7],"ad_net":[799,-3583]}}
    """.trimIndent()

    private val series = """
        {"as_of":"2026-12-10","source":"market store (FRED, Yahoo)","tiles":[
         {"series":"DGS2","label":"US 2-year yield","unit":"%","value":4.78,"change":-0.04999999999999982,"as_of":"2026-12-09"},
         {"series":"US10Y","label":"US 10-year yield","unit":"%","value":4.92,"change":-0.08999999999999986,"as_of":"2026-12-09"},
         {"series":"DGS30","label":"US 30-year yield","unit":"%","value":5.31,"change":-0.07000000000000028,"as_of":"2026-12-09"},
         {"series":"T10YIE","label":"10-year breakeven inflation","unit":"%","value":2.11,"change":-0.020000000000000018,"as_of":"2026-12-09"},
         {"series":"BAMLH0A0HYM2","label":"High-yield OAS","unit":"%","value":3.65,"change":0.04999999999999982,"as_of":"2026-12-09"},
         {"series":"BAMLC0A0CM","label":"Investment-grade OAS","unit":"%","value":0.95,"change":0.0,"as_of":"2026-12-09"},
         {"series":"MORTGAGE30US","label":"30-year mortgage rate","unit":"%","value":7.23,"change":0.020000000000000462,"as_of":"2026-12-10"},
         {"series":"WALCL","label":"Fed balance sheet","unit":"USD mn","value":6743107.0,"change":5334.0,"as_of":"2026-12-09"},
         {"series":"RRPONTSYD","label":"Overnight reverse repo","unit":"USD bn","value":2.645,"change":2.364,"as_of":"2026-12-10"},
         {"series":"DCOILWTICO","label":"WTI crude","unit":"USD","value":84.21,"change":0.6299999999999955,"as_of":"2026-12-08"},
         {"series":"MOVE","label":"MOVE (bond volatility)","unit":"","value":86.0886001586914,"change":-2.651397705078125,"as_of":"2026-12-10"}
        ]}
    """.trimIndent()

    @Test fun breadthDrawsFourTilesWithCountsBehindEachShareAndTheMoveInPoints() {
        val body = BREADTH_WIDGET.select(part(breadth))
        assertEquals(
            listOf("% above 50-day average", "Advancers − decliners", "Within 5% of 52-week high", "Names with a bar"),
            body.tiles.map { it.label },
        )
        val (above, ad, near, coverage) = body.tiles
        assertEquals("27.7%", above.value)
        // 35.3 on 9 Dec, 27.7 on 10 Dec: a fall of 7.6 points, said in points, not as a percent change.
        assertEquals("1,458 of 5,257 names · −7.6 pp vs prior session", above.sub)
        assertEquals(-1, above.tone)
        assertEquals("−3,583", ad.value)
        assertEquals("798 up · 4,381 down", ad.sub)
        assertEquals("6.0%", near.value)
        assertEquals("5,299 of 5,325", coverage.value)
    }

    /** #3074: the level of detail stands under the cluster by the board's own word, as on the web; 250 is a count of groups, not of days. */
    @Test fun aClusterSaysItsLevelByTheBoardsWord() {
        val top = ALL_WIDGETS.single { it.id == "comove-top" }
        fun details(more: String) = top.select(part("""{"groups":{"250:7":{"cluster_id":"250:7","cluster_label":"Refiners","cut":"250"$more,"cluster_n":8,"mean_corr":0.77,"significant":true,"catchall":false}}}""")).rows.map { it.detail }
        assertEquals(listOf("Fine"), details(""","cut_word":"Fine""""))
        assertEquals("An older answer has no word", listOf(null), details(""))
    }

    @Test fun breadthKeepsTheFourTilesEachMissingBeforeThePartIsIn() {
        val body = BREADTH_WIDGET.select(JsonNull)
        assertEquals(listOf("—", "—", "—", "—"), body.tiles.map { it.value })
        assertEquals(4, body.tiles.size)
    }

    @Test fun seriesDrawsElevenTilesInJobOrderEachInItsOwnUnitAndDay() {
        val body = SERIES_WIDGET.select(part(series))
        assertEquals(
            listOf(
                "US 2-year yield", "US 10-year yield", "US 30-year yield", "10-year breakeven inflation",
                "High-yield OAS", "Investment-grade OAS", "30-year mortgage rate", "Fed balance sheet",
                "Overnight reverse repo", "WTI crude", "MOVE (bond volatility)",
            ),
            body.tiles.map { it.label },
        )
        val by = body.tiles.associateBy { it.label }
        assertEquals("4.78%", by.getValue("US 2-year yield").value)
        assertEquals("−0.05 pp vs prior print · 9 Dec", by.getValue("US 2-year yield").sub)
        assertEquals("$6.7T", by.getValue("Fed balance sheet").value)       // 6,743,107 USD mn
        assertEquals("$2.6B", by.getValue("Overnight reverse repo").value) // 2.645 USD bn
        assertEquals("$84.21", by.getValue("WTI crude").value)
        assertEquals("+$0.63 vs prior print · 8 Dec", by.getValue("WTI crude").sub)
        assertEquals("86.1", by.getValue("MOVE (bond volatility)").value)
    }

    @Test fun seriesKeepsATileThePartDoesNotCarryInItsPlace() {
        val root = part(series).jsonObject
        val kept = root.getValue("tiles").jsonArray.filter {
            it.jsonObject.getValue("series").jsonPrimitive.content != "T10YIE"
        }
        val without = SERIES_WIDGET.select(JsonObject(root + ("tiles" to JsonArray(kept))))
        assertEquals(11, without.tiles.size)
        assertEquals("10-year breakeven inflation", without.tiles[3].label)
        assertEquals("—", without.tiles[3].value)
    }

    @Test fun seriesKeepsAllElevenTilesMissingBeforeThePartIsIn() {
        val tiles = SERIES_WIDGET.select(JsonNull).tiles
        assertEquals(List(11) { "—" }, tiles.map { it.value })
        assertEquals("Fed balance sheet", tiles[7].label)
    }

    /** Invented figures in the shape `module_welcome/risk.py` writes. */
    private fun risk(composite: String, regime: String, reasons: String, inputs: String) = part(
        """
        {"as_of":"2026-12-10","composite":$composite,"regime":"$regime","degraded_reasons":[$reasons],
         "regimes":[{"regime":"Risk-off","below":40},{"regime":"Mixed","below":60},{"regime":"Risk-on","below":null}],
         "inputs":[$inputs]}
        """.trimIndent(),
    )

    @Test fun aRunOfAnotherDaySaysItsDayInAmsterdam() {
        val now = Instant.parse("2026-12-22T23:00:00Z").toEpochMilli()
        assertEquals("20 Dec 22:20", asofDated("2026-12-20T21:20:05Z", now))
        assertEquals("the day turns in Amsterdam", "21 Dec 00:10", asofDated("2026-12-20T23:10:00+00:00", now))
        assertEquals("10 Dec", asofDated("2026-12-10", now))
        assertEquals("unknown", asofDated(null, now))
    }

    private fun input(id: String, value: Double) = """{"input":"$id","what":"reading of $id","value":$value,"as_of":"2026-12-10","stale":false}"""

    @Test fun riskDrawsTheScoreFirstThenItsFiveRowsAndTheWordFollowsThePrintedFigure() {
        val inputs = listOf(
            input("trend", 60.0), input("vix", 39.4), input("credit", 39.6), input("audjpy", 59.4), input("copper_gold", 1.6),
        ).joinToString(",")
        val body = RISK_WIDGET.select(risk("40", "Mixed", "", inputs))
        assertEquals(listOf("score", "trend", "vix", "credit", "audjpy", "copper_gold"), body.rows.map { it.id })
        assertEquals(listOf("40", "60", "39", "40", "59", "2"), body.rows.map { it.cells["value"] })
        assertEquals(
            listOf("Mixed", "Risk-on", "Risk-off", "Mixed", "Mixed", "Risk-off"), body.rows.map { it.cells["reads"] },
        )
        assertEquals("10 Dec", body.rows[0].cells["asof"])
        assertEquals(listOf("mean of the five", "reading of trend"), body.rows.take(2).map { it.detail })
    }

    @Test fun riskWithholdsTheNumberWithItsReasonAndKeepsAMissingRowInItsPlace() {
        val body = RISK_WIDGET.select(
            risk("null", "DEGRADED", "\"VIX: newest value 2026-12-01\",\"AUD/JPY: no rows\"", input("trend", 60.0)),
        )
        assertEquals("—", body.rows[0].cells["value"])
        assertEquals("DEGRADED", body.rows[0].cells["reads"])
        assertEquals("VIX: newest value 2026-12-01; AUD/JPY: no rows", body.rows[0].detail)
        assertEquals("audjpy", body.rows[4].id)
        assertEquals(listOf("AUD/JPY", "—", "—", "—"), body.rows[4].cells.values.toList())
        assertEquals(null, body.rows[4].detail)
    }

    @Test fun riskGivesItsColumnsAndNoRowBeforeThePartIsInAndStandsAfterTheVix() {
        val body = RISK_WIDGET.select(JsonNull)
        assertEquals(listOf("Input", "0-100", "Reads", "Day"), body.cols.map { it.label })
        assertEquals(0, body.rows.size)
        assertEquals(
            listOf("macro-breadth", "macro-boards", "macro-vix", "macro-risk", "macro-curve", "macro-series", "macro-calendar"),
            MACRO_WIDGETS.map { it.id },
        )
    }

    @Test fun aTileKeepsItsHistoryAndARiseInYieldsReadsAsBad() {
        assertEquals(listOf(listOf(35.3, 27.7), listOf(799.0, -3583.0), null, null), BREADTH_WIDGET.select(part(breadth)).tiles.map { it.line })
        val tiles = SERIES_WIDGET.select(part(series.replaceFirst("\"as_of\":\"2026-12-09\"}", "\"as_of\":\"2026-12-09\",\"line\":[4.83,null,4.78]}"))).tiles.associateBy { it.label }
        assertEquals("a fall of a yield is good", 1, tiles.getValue("US 2-year yield").tone)
        assertEquals("a wider spread is bad", -1, tiles.getValue("High-yield OAS").tone)
        assertEquals(1, tiles.getValue("WTI crude").tone)
        assertEquals("a calmer bond market is good", 1, tiles.getValue("MOVE (bond volatility)").tone)
        assertEquals("the gap is left out", listOf(4.83, 4.78), tiles.getValue("US 2-year yield").line)
    }

    @Test fun theRadarTileSaysWhyItHasNoNumberAndTheOthersDoNot() {
        val tiles = BOARDS_WIDGET.select(part("""{"as_of":"2026-12-10","tiles":{}}""")).tiles
        assertEquals(listOf(NO_CARDS), tiles.mapNotNull { it.sub })
        assertEquals("Earnings Radar", tiles.single { it.sub != null }.label.take(14))
    }

    @Test fun everyMaturityTakesTheSameWidth() {
        val body = CURVE_WIDGET.select(part("""{"as_of":"2026-12-10","tenors":[
            {"tenor":"1M","months":1,"value":4.5,"date":"2026-12-10"},{"tenor":"3M","months":3,"value":4.6,"date":"2026-12-10"},{"tenor":"10Y","months":120,"value":4.9,"date":"2026-12-10"}],"spreads":{}}"""))
        assertEquals(listOf(0.0, 1.0, 2.0), body.rows.map { it.line!![0] })
        assertEquals(true, body.note!!.contains("one step per maturity"))
    }

    @Test fun aReleaseStandsOnceWholeWithItsRestOnTheLineUnderIt() {
        val body = CALENDAR_WIDGET.select(part("""{"events":[
            {"ts":1797336000.0,"event":"Speech - Vice Chair for Supervision Michelle W. Bowman","type":"fed-speaker","importance":2,"forecast":null,"prev":null,"period":"Payments"},
            {"ts":1797346800.0,"event":"CPI","type":"us","importance":3,"forecast":"3.6%","prev":"3.7%","period":"Nov"}]}"""))
        assertEquals(listOf("Speech - Vice Chair for Supervision Michelle W. Bowman", "CPI"), body.rows.map { it.cells["event"] })
        val (speech, cpi) = body.rows.map { it.detail!! }
        assertEquals(true, speech.endsWith(" · Payments · importance 2"))
        assertEquals(true, cpi.endsWith(" · Nov · importance 3 · forecast 3.6% · prior 3.7%"))
    }
}
