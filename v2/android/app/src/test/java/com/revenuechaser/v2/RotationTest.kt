package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.ui.DASH
import com.revenuechaser.v2.ui.DESTS
import com.revenuechaser.v2.ui.Dest
import com.revenuechaser.v2.ui.ROTATION_EXTRAS_PATH
import com.revenuechaser.v2.ui.ROTATION_HEAT_PATH
import com.revenuechaser.v2.ui.ROTATION_PATH
import com.revenuechaser.v2.ui.RotAnswer
import com.revenuechaser.v2.ui.RotBox
import com.revenuechaser.v2.ui.RotFrame
import com.revenuechaser.v2.ui.RotHeatAnswer
import com.revenuechaser.v2.ui.RotHeatView
import com.revenuechaser.v2.ui.RotHoldings
import com.revenuechaser.v2.ui.RotLens
import com.revenuechaser.v2.ui.RotMoney
import com.revenuechaser.v2.ui.RotPlace
import com.revenuechaser.v2.ui.RotTrail
import com.revenuechaser.v2.ui.RotationState
import com.revenuechaser.v2.ui.RotationUiState
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.parseRotExtras
import com.revenuechaser.v2.ui.parseRotHeat
import com.revenuechaser.v2.ui.parseRotation
import com.revenuechaser.v2.ui.rotCap
import com.revenuechaser.v2.ui.rotDotWords
import com.revenuechaser.v2.ui.rotFaded
import com.revenuechaser.v2.ui.rotFigures
import com.revenuechaser.v2.ui.rotFixed
import com.revenuechaser.v2.ui.rotHoldingsPath
import com.revenuechaser.v2.ui.rotList
import com.revenuechaser.v2.ui.rotPaths
import com.revenuechaser.v2.ui.rotPct2
import com.revenuechaser.v2.ui.rotPlace
import com.revenuechaser.v2.ui.rotSigned
import com.revenuechaser.v2.ui.rotSquarify
import com.revenuechaser.v2.ui.rotStrength
import com.revenuechaser.v2.ui.rotTick
import com.revenuechaser.v2.ui.rotTrailPath
import com.revenuechaser.v2.ui.rotTrailPaths
import com.revenuechaser.v2.ui.rotView
import com.revenuechaser.v2.ui.rotZoom
import com.revenuechaser.v2.ui.str
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

/** The web's invented week. The numbers below are what the web's functions make of it, and its own tests hold those against v1's page. */
private val SAMPLE: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/rotation/rotation.sample.json").readText()).jsonObject }
private fun body(key: String) = SAMPLE.obj(key)!!.toString().encodeToByteArray()
fun rotAnswer() = parseRotation(body("board"))
/** The same week for a store without one of its weeks: SEDD's path has a hole, and the board says so (#3068). */
const val ROT_GAP_NOTE = "The board stores 12 of the last 13 weekly points; a longer trail draws only those."
fun rotAnswerWithAGap(): RotAnswer {
    val board = SAMPLE.obj("board")!!
    val rows = board.getValue("rows").jsonArray.map { it.jsonObject }.map { row ->
        if (row.str("ticker") != "SEDD") return@map row
        val points = row.getValue("points").jsonArray.mapIndexed { i, p -> if (i == 9) JsonNull else p }
        JsonObject(row + mapOf("points" to JsonArray(points), "weeks_at_least" to JsonPrimitive(true)))
    }
    return parseRotation(JsonObject(board + mapOf("rows" to JsonArray(rows), "trail_note" to JsonPrimitive(ROT_GAP_NOTE))).toString().encodeToByteArray())
}
fun rotExtras() = parseRotExtras(body("extras"))
fun rotHeat() = parseRotHeat(body("heatmap"))
/** The same week with every fund near 100, as the live board had it on 31 Dec 2026: the dots stand close and so would their names. */
fun rotAnswerCrowded(): RotAnswer {
    val board = SAMPLE.obj("board")!!
    fun near(v: JsonElement, by: Double) = JsonPrimitive(100 + ((v as JsonPrimitive).content.toDouble() - 100) * by)
    val rows = board.getValue("rows").jsonArray.map { it.jsonObject }.map { row ->
        val points = row["points"] as? JsonArray ?: return@map row
        JsonObject(row + mapOf("points" to JsonArray(points.mapIndexed { i, p -> if (p !is JsonArray) p else JsonArray(listOf(near(p[0], if (i == points.lastIndex) 0.35 else 1.0), near(p[1], if (i == points.lastIndex) 0.35 else 1.0), p[2])) })))
    }
    return parseRotation(JsonObject(board + mapOf("rows" to JsonArray(rows))).toString().encodeToByteArray())
}
/** The eleven sectors by their size of 31 Dec 2026: the small ones have small tiles and long names. */
fun rotHeatSectors(): RotHeatAnswer {
    val caps = listOf("Technology" to 34, "Financial Services" to 13, "Consumer Cyclical" to 11, "Healthcare" to 10, "Communication Services" to 10, "Industrials" to 8, "Consumer Defensive" to 5, "Energy" to 3, "Utilities" to 2, "Real Estate" to 2, "Basic Materials" to 2)
    val stocks = caps.mapIndexed { i, (name, cap) -> """["S$i","Sample $i","$name","All",$cap.0,-0.7,0.1,0.2,0.3,0.4,0.5]""" }
    return parseRotHeat("""{"ok":true,"map":{"as_of":"2027-03-12","periods":["1D","1W","1M","3M","6M","1Y"],"stops":[3,6,12,25,35,50],"stocks":$stocks,"universes":[{"id":"sp500","name":"S&P 500","idx":${caps.indices.toList()}}]}}""".encodeToByteArray())
}
fun rotTrail() = RotTrail(SAMPLE.obj("trail")!!)
fun rotHoldings(ticker: String) = RotHoldings(SAMPLE.obj("holdings")!!.obj(ticker)!!)

class RotationTest {
    private val board = rotAnswer().board!!
    private val extras = rotExtras()
    private val home = RotPlace()
    private fun money(ticker: String) = extras.funds.getValue(ticker)
    private fun near(v: Double) = Math.round(v * 100) / 100.0
    private fun listed(p: RotPlace, sort: Sort? = null) = rotList(board, p, sort, ::money).map { it.ticker }

    @Test fun readsTheBoard() {
        assertEquals(listOf("2027-03-12", "15 ETFs | vs SPY, total return, completed weeks"), listOf(board.asOf, board.sub))
        assertEquals(mapOf("LEADING" to 2, "IMPROVING" to 3, "WEAKENING" to 2, "LAGGING" to 2), board.counts)
        assertEquals(listOf("SECC") to listOf("SEFF"), board.early.map { it.ticker } to board.breakdowns.map { it.ticker })
        assertEquals("10/24 reached Leading within 8w · hit 42% vs base 36% · Brier 0.31 vs 0.23", extras.earlyNote)
        val rate = board.byTicker.getValue("US10Y")
        assertEquals(listOf(null, false, false), listOf(rate.points, rate.watch, rate.holds))
        assertEquals(listOf("-6 bp", "+12 bp", DASH, "41"), board.macro.first().let { m -> m.changes.map { it.second } + m.pct1y })
        assertEquals(listOf("SEAA" to 52.6), board.upVolume.up.rows.take(1).map { it.first.ticker to it.second })
    }

    @Test fun anEmptyStoreSaysWhyAndAnErrorIsNoBoard() {
        val none = parseRotation("""{"ok":true,"as_of":null,"message":"No Sector Rotation data yet."}""".encodeToByteArray())
        assertNull(none.board)
        assertEquals("No Sector Rotation data yet.", none.message)
        assertEquals("No bars", runCatching { parseRotation("""{"ok":false,"error":"No bars"}""".encodeToByteArray()) }.exceptionOrNull()!!.message)
        assertTrue(runCatching { parseRotation("""{"ok":true}""".encodeToByteArray()) }.isFailure)
    }

    @Test fun aGroupAThemeAndTheIndustryLayer() {
        assertEquals(listOf("SEDD", "SEEE", "SECC", "SEII", "SEBB", "SEFF", "SEGG", "SEAA", "SEHH"), listed(home))
        assertEquals(listOf("THAA", "STAA", "SEAA"), listed(home.copy(group = "industry")))
        assertEquals(listOf("THCC", "THAA", "SEII"), listed(home.copy(theme = "Machines & Robots", group = "yield")))
        assertEquals("A group the snapshot does not hold shows the sectors", listed(home), listed(home.copy(group = "gone")))
        assertEquals("A rate is in the list, not on the map", listOf("US10Y") to 0, home.copy(group = "yield").let { listed(it) to rotPaths(board, it).size })
    }

    @Test fun aMissingValueSortsLastBothWays() {
        assertEquals(listOf("SEFF", "SEEE") to "SEII", listed(home, Sort("rs_3m", true)).let { it.take(2) to it.last() })
        assertEquals(listOf("SEBB", "SECC") to "SEII", listed(home, Sort("rs_3m", false)).let { it.take(2) to it.last() })
        assertEquals("SEAA", listed(home, Sort("flow_1w", true)).first())
        assertEquals(listed(home), listed(home, Sort("quadrant", false)))
    }

    @Test fun theFiguresOfARow() {
        val f = board.byTicker.getValue("SEAA")
        assertEquals(
            listOf("RS 1W +0.5% pos", "RS 1M +0.8% pos", "RS 3M -1.0% neg", "RS-Ratio 99.7 neg", "RS-Mom. 99.7 neg"),
            rotFigures(f, money("SEAA"), "rotation").map { (a, b, c) -> "$a $b $c" },
        )
        assertEquals(
            listOf("Price $44.75 zero", "Flow 1W +1.25% pos", "Flow 4W -3.40% neg", "Holders 1,204 (+31) zero", "$ held $24.6B (+3.1%) zero"),
            rotFigures(f, money("SEAA"), "flows").map { (a, b, c) -> "$a $b $c" },
        )
        assertEquals(listOf("…", DASH), listOf(true, false).map { RotMoney.missing(it).held.text })
    }

    @Test fun roundsAsPythonDoes() {
        assertEquals(listOf("2.2", "2.8", "-0.2", "-0.8", "1.1", "100.2", "0.0", "12.3"), listOf(2.25, 2.75, -0.25, -0.75, 1.15, 100.25, 0.0, 12.34).map { rotFixed(it, 1) })
        assertEquals(listOf("1.12", "1.38", "61.50"), listOf(1.125, 1.375, 61.5).map { rotFixed(it, 2) })
        assertEquals(listOf("0.0%", "0.0%", "-1.2%", DASH), listOf(0.0, -0.03, -1.25, null).map(::rotSigned))
    }

    @Test fun theMapStandsWhereTheWebDrawsIt() {
        val f = RotFrame(rotPaths(board, home), RotLens(), 600.0)
        assertEquals(
            "SEDD 339.6 199.98, SEEE 421.89 261.81, SECC 257.09 223.75, SEII 93.23 276.24, SEBB 309.46 288.77, SEFF 423.07 381.69, SEGG 315.84 467.17, SEAA 264.53 331.21, SEHH 165.82 431.58",
            rotPaths(board, home).joinToString { p -> p.points.last()!!.let { "${p.ticker} ${near(f.x(it.ratio))} ${near(f.y(it.momentum))}" } },
        )
        assertEquals(listOf("98", "99", "100", "101", "102"), f.ticksX.map(::rotTick))
        assertEquals(listOf("LEADING 300.0 34.0", "WEAKENING 300.0 300.0", "LAGGING 34.0 300.0", "IMPROVING 34.0 34.0"), f.fields.map { "${it.quadrant} ${near(it.x)} ${near(it.y)}" })
        val near = RotFrame(rotPaths(board, home), RotLens(2.0, 100.5, 99.5), 600.0)
        assertEquals(listOf("98.5", "99", "99.5", "100", "100.5"), near.ticksY.map(::rotTick))
        val (x, y) = near.at(near.x(100.25), near.y(99.75))
        assertEquals(listOf(100.25, 99.75), listOf(near(x), near(y)))
        assertEquals(1.0, near.perUnit * (near.x(101.0) - near.x(100.0)), 1e-9)
    }

    @Test fun zoomsRoundAPointAndIsWholeAgainAtOne() {
        val to = rotZoom(rotZoom(RotLens(), 1.5), 1.25, 101.0 to 99.0)
        assertEquals(listOf(1.875, 100.2, 99.8), listOf(to.z, to.cx, to.cy).map { Math.round(it * 1e6) / 1e6 })
        assertEquals(RotLens(), rotZoom(to, 0.001))
        assertEquals(12.0, rotZoom(to, 100.0).z, 0.0)
    }

    @Test fun aDotSaysWhatV1Says() {
        assertEquals(
            listOf("SEBB Sample Banks", "Ratio 100.1 · Momentum 100.1", "Improving for 1 wk · vs SPY 4w +4.7% · 12w -6.3%", "position in leading, held by the band"),
            rotDotWords(board.byTicker.getValue("SEBB")),
        )
        assertEquals("Improving for 1 wk · vs SPY 4w — · 12w —", rotDotWords(board.byTicker.getValue("SEII")).last())
        assertEquals(listOf(4, 8, 13), listOf(4, 8, 13).map { rotPaths(board, home.copy(weeks = it)).first().points.size })
    }

    /** #3068: the count stopped at a week that is not stored, so the run may be longer. */
    @Test fun aRunThatEndsAtAMissingWeekIsAtLeastSoLong() {
        val fund = rotAnswerWithAGap().board!!.byTicker.getValue("SEDD")
        assertEquals("Leading for at least 2 wk", rotDotWords(fund)[2].substringBefore(" ·"))
        assertEquals("Leading for 2 wk", rotDotWords(board.byTicker.getValue("SEDD"))[2].substringBefore(" ·"))
    }

    @Test fun theTrailHasADotAWeek() {
        val t = rotTrail()
        val all = rotTrailPaths(t, board, home, emptySet())
        assertEquals(List(9) { 8 }, all.map { it.points.size })
        assertEquals(listOf("SEII"), all.filter { null in it.points }.map { it.ticker })
        assertEquals(listOf("SEAA — Sample Energy", "12 Mar 2027 (W10 2027) · Lagging", "RS-Ratio 99.70 · RS-Momentum 99.74", "RS 1W +0.5% · 1M +0.8% · 3M -1.0%"), all.first().stops!!.last())
        assertFalse("SEAA" in rotTrailPaths(t, board, home, setOf("SEAA")).map { it.ticker })
        assertEquals(listOf(6.0 to 0.9, 1.2 to 0.15), listOf(rotFaded(0), rotFaded(12)))
    }

    @Test fun theHeatmapIsTheWebs() {
        val h = rotHeat().heat!!
        fun said(v: RotHeatView) = rotSquarify(v.groups, RotBox(0.0, 0.0, 1000.0, 640.0)) { it.cap }.map { (g, b) -> "${g.name} ${rotPct2(g.move)} ${near(b.x)} ${near(b.y)} ${near(b.w)} ${near(b.h)}" }
        val day = RotHeatView(h, home, null)
        assertEquals(listOf("Technology −0.05% 0.0 0.0 492.67 640.0", "Financial Services +0.39% 492.67 0.0 507.33 364.67", "Energy +0.21% 492.67 364.67 507.33 275.33"), said(day))
        assertEquals(listOf("−3.0", "−2.0", "−1.0", "0", "+1.0", "+2.0", "+3.0"), day.steps.map { it.second })
        assertEquals("Colour scale fixed at ±3% for 1D (a move past it is full colour).", day.legend)
        assertEquals(listOf(true to 6, true to 42, true to 28, false to 34, false to 39), day.names.take(5).map { rotStrength(it.moves[0], day.stop) })
        val month = RotHeatView(h, home.copy(period = "1M", scale = "by-spread"), null)
        assertEquals("Colour scale ±5.8%: 90 % of the names shown moved less over 1M (a move past it is full colour).", month.legend)
        assertEquals(listOf("−6", "−4", "−2", "0", "+2", "+4", "+6"), month.steps.map { it.second })
        assertEquals(listOf(true to 80, false to 26, false to 84, false to 44, true to 73), month.names.take(5).map { rotStrength(it.moves[2], month.stop) })
        assertEquals(listOf("Chips +0.08% 0.0 0.0 777.63 640.0", "Software −0.51% 777.63 0.0 222.37 640.0"), said(RotHeatView(h, home, "Technology")))
        assertEquals(3, RotHeatView(h, home.copy(universe = "wl:sample"), null).names.size)
        val gap = parseRotHeat("""{"ok":true,"map":{"periods":["1D"],"stops":[3],"stocks":[null,["AAAA","A","S","I",1,2.5]],"universes":[{"id":"u","name":"U","idx":[0,1,7]}]}}""".encodeToByteArray()).heat!!
        assertEquals("A row that is no stock moves nobody else's place", listOf("AAAA"), gap.universes.first().stocks.map { it.ticker })
        assertEquals(listOf("$2.30T", "$12B", "$250M"), listOf(2300.0, 12.4, 0.25).map(::rotCap))
        assertNull(parseRotHeat("""{"ok":true,"map":null}""".encodeToByteArray()).heat)
        assertNull(rotStrength(null, 3.0))
    }

    @Test fun whatAFundHolds() {
        assertEquals(listOf("Drilling", "Drilling", "Pipelines"), rotHoldings("SEAA").rows.map { it.industry })
        val top = rotHoldings("THAA")
        assertEquals(listOf("Weight (16.9%)", "Source: TickerInside, 2027-03-10", "CC BY 4.0"), listOf(top.weightHead, top.source, top.link!!.third))
        assertEquals(listOf(1.2, -3.4, null), top.rows.first().rs)
        assertTrue(rotHoldings("THCC").empty.startsWith("No stored holdings"))
    }

    @Test fun aSavedViewIsTheWebsAndKeepsWhatThisAppDoesNotKnow() {
        assertEquals("""{"sort":null}""", rotView(home, null).toString())
        val web = Json.parseToJsonElement("""{"group":"theme","weeks":13,"scale":"by-spread","tab":"flows","later":"kept","sort":{"key":"rs_3m","direction":"desc"}}""").jsonObject
        val ui = RotationUiState().apply { show(web) }
        assertEquals(RotPlace(group = "theme", weeks = 13, scale = "by-spread", tab = "flows") to Sort("rs_3m", true), ui.place to ui.sort)
        assertEquals(web, ui.capture())
        assertEquals(3, ui.count(board))
        ui.show(null)
        assertEquals(home to null, ui.place to ui.sort)
        assertEquals("Half a range and an unknown number are no choice", home, rotPlace(Json.parseToJsonElement("""{"start":"2027-01-24","weeks":5}""").jsonObject))
        assertEquals("$ROTATION_PATH/trail?start=2027-01-24&end=2027-03-14", rotTrailPath(home.copy(start = "2027-01-24", end = "2027-03-14")))
    }

    @Test fun theBoardIsInMore() {
        assertTrue("Sector Rotation" in DESTS.filterIsInstance<Dest.Group>().first { it.label == "More" }.boards.filter { it.native }.map { it.name })
    }
}

/** The reads against a door that answers like the server. */
class RotationReadsTest {
    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()
    private val served = mutableMapOf<String, String>()
    private val asked = mutableListOf<String>()

    @Before fun start() {
        listOf(ROTATION_PATH to "board", ROTATION_EXTRAS_PATH to "extras", ROTATION_HEAT_PATH to "heatmap").forEach { (path, key) -> served[path] = body(key).decodeToString() }
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.path!!.removePrefix("/")
                synchronized(asked) { asked += path }
                return served[path]?.let { MockResponse().setBody(it) } ?: MockResponse().setResponseCode(503).setBody("{}")
            }
        }
        server.start()
    }

    @After fun stop() = server.shutdown()
    private fun state() = Door(server.url("/"), vpnUp = { true }).let { RotationState(it, Repository(FileStore(tmp.newFolder()), it)) }

    @Test fun theBoardStandsWithoutItsSlowParts() = runTest {
        served.remove(ROTATION_EXTRAS_PATH)
        val s = state()
        s.read()
        assertNotNull(s.board.parsed.value!!.board)
        assertNull(s.extras.parsed.value)
        assertNotNull(s.extras.snapshot.value!!.problem)
        assertNotNull(s.heat.parsed.value!!.heat)
        assertEquals("The board is read first", ROTATION_PATH, asked.first())
    }

    @Test fun anEmptyStoreIsNotAskedForMore() = runTest {
        served[ROTATION_PATH] = """{"ok":true,"as_of":null,"message":"No data yet."}"""
        state().read()
        assertEquals(listOf(ROTATION_PATH), asked)
    }

    @Test fun theTrailAndAnOpenFundAreReadAgainAndStayWhenThatFails() = runTest {
        val (trail, holdings) = "$ROTATION_PATH/trail" to rotHoldingsPath("THAA")
        served[trail] = SAMPLE.obj("trail")!!.toString()
        served[holdings] = SAMPLE.obj("holdings")!!.obj("THAA")!!.toString()
        val s = state()
        s.readTrail(trail)
        s.open("THAA")
        assertEquals(20 to 2, s.trail.value!!.trail!!.weeks.size to s.opened.value!!.holdings!!.rows.size)
        served.remove(trail)
        served.remove(holdings)
        asked.clear()
        s.read()
        assertTrue(asked.containsAll(listOf(trail, holdings)))
        assertEquals("HTTP 503" to "HTTP 503", s.trail.value!!.failed to s.opened.value!!.failed)
        assertEquals(20 to 2, s.trail.value!!.trail!!.weeks.size to s.opened.value!!.holdings!!.rows.size)
        s.close()
        assertNull(s.opened.value)
        s.open("SEAA")
        assertNull("Another fund does not show the one before it", s.opened.value!!.holdings)
    }
}
