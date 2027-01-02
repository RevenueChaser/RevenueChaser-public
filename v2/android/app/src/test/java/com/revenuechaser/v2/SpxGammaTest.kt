package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.ui.DESTS
import com.revenuechaser.v2.ui.Dest
import com.revenuechaser.v2.ui.SPX_DAYS_PATH
import com.revenuechaser.v2.ui.SPX_NEAREST
import com.revenuechaser.v2.ui.SpxBar
import com.revenuechaser.v2.ui.SpxBlock
import com.revenuechaser.v2.ui.SpxDay
import com.revenuechaser.v2.ui.SpxExpiry
import com.revenuechaser.v2.ui.SpxPage
import com.revenuechaser.v2.ui.SpxRung
import com.revenuechaser.v2.ui.SpxState
import com.revenuechaser.v2.ui.SpxText
import com.revenuechaser.v2.ui.SpxUiState
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.objects
import com.revenuechaser.v2.ui.parseSpxGamma
import com.revenuechaser.v2.ui.spxBars
import com.revenuechaser.v2.ui.spxBetween
import com.revenuechaser.v2.ui.spxColumnName
import com.revenuechaser.v2.ui.spxColumns
import com.revenuechaser.v2.ui.spxFound
import com.revenuechaser.v2.ui.spxLadder
import com.revenuechaser.v2.ui.spxLayer
import com.revenuechaser.v2.ui.spxMonths
import com.revenuechaser.v2.ui.spxOutside
import com.revenuechaser.v2.ui.spxPath
import com.revenuechaser.v2.ui.spxRound
import com.revenuechaser.v2.ui.spxScale
import com.revenuechaser.v2.ui.spxSaid
import com.revenuechaser.v2.ui.spxSpread
import com.revenuechaser.v2.ui.spxStock
import com.revenuechaser.v2.ui.spxStockPath
import kotlinx.coroutines.async
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.util.concurrent.CountDownLatch

/** The web's invented days, written by `module_spx_gamma/tests/spx_rows.py`: uw the newest, later the one before, chain a ThetaData day. */
private val SAMPLE: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/spxgamma/spxgamma.sample.json").readText()).jsonObject }
private fun body(key: String) = SAMPLE.obj(key)!!.toString()
fun spxAnswer(key: String) = parseSpxGamma(body(key).encodeToByteArray())
/** The web's invented stocks, written by `module_spx_gamma/tests/stock_rows.py`: whole, partial, none (no chain), ask (no name yet). */
private val STOCKS: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/spxgamma/stock.sample.json").readText()).jsonObject }
fun spxStockSample(key: String, ticker: String) = spxStock(ticker, STOCKS.obj(key)!!)
fun spxDays() = SAMPLE.obj("days")!!.objects("days").map(::SpxDay)

/** Every block of a page, also the ones inside a card or a fold. */
private fun all(blocks: List<SpxBlock>): List<SpxBlock> = blocks.flatMap { b ->
    listOf(b) + when (b) { is SpxBlock.Fold -> all(b.blocks); is SpxBlock.Cards -> b.cards.flatMap { all(it.blocks) }; else -> emptyList() }
}
private inline fun <reified T : SpxBlock> SpxPage.first(group: String) = all(groups.first { it.id == group }.blocks).filterIsInstance<T>().first()

/** The words and figures below are the server's; `module_spx_gamma/tests/test_spx_v2.py` holds them to v1's page. */
class SpxGammaTest {
    private val uw = spxAnswer("uw").page!!
    private val chain = spxAnswer("chain").page!!

    @Test fun theGroupsKeepV1sOrderAndItsClosedOnes() {
        assertEquals(listOf("g1", "g2", "g3", "g4", "g5", "g5b", "g5c", "g6", "g6b", "g7", "g8", "g9", "g10", "g11"), uw.groups.map { it.id })
        assertEquals(listOf("g6b", "g7", "g8", "g9", "g10", "g11"), uw.groups.filter { it.fold }.map { it.id })
        assertEquals(listOf("2026-08-14", "2026-08-14", "stored snapshot"), listOf(uw.day, uw.newest, uw.builtFrom))
        assertEquals(SpxText("● Short gamma · spot < HVL", "neg"), uw.chips[0])
        assertTrue(chain.banners.single().startsWith("Data unavailable: CFTC, VIX."))
    }

    @Test fun everyBlockOfTheAnswerHasAFormHere() = listOf("uw", "later", "chain").forEach { key ->
        assertEquals(key, SAMPLE.obj(key)!!["groups"].toString().split("\"kind\":").size - 1, spxAnswer(key).page!!.groups.sumOf { all(it.blocks).size })
    }

    @Test fun aFigureKeepsItsToneAndWhatV1PrintsAfterIt() {
        val gex = uw.first<SpxBlock.Pairs>("g2").rows[1]
        assertEquals(SpxText("+597", "pos") to " · +247 / +247", gex.value to gex.more)
        assertEquals(listOf(0.35f, 0.30f), uw.first<SpxBlock.Odds>("g4").rows.take(2).map { it.part })
        assertEquals("ABOVE FLIP LEVEL" to "Positive Gamma Zone → Volatility Suppressed (Calm)", all(uw.groups.last().blocks).filterIsInstance<SpxBlock.Rules>().single().rows[0])
        assertEquals(listOf("Current / Spot", "Gamma Flip (all-tenor)"), uw.first<SpxBlock.Map>("g6b").let { m -> listOf(m.levels[0].label, m.levels[4].label) })
    }

    @Test fun theLevelsStandInPriceOrderWithSpotAmongThem() {
        fun said(b: SpxBlock.Levels) = spxLadder(b).map { "${it.label} ${it.value}" }
        assertEquals(listOf("Call wall · Magnet 7,900", "HVL (flip) 7,821", "Spot 7,784", "Put wall 7,500"), said(uw.first("g2")))
        assertEquals("Two at one price are one rung", listOf("Call wall 6,900", "Spot 6,800", "HVL (flip) 6,786", "Put wall · Magnet 6,700"), said(chain.first("g2")))
        assertEquals("+116.0 · largest |GEX|", spxLadder(uw.first("g2"))[0].note)
        val none = SpxBlock.Levels(7784.0, listOf(SpxRung("Put wall", "N/A", "", null), SpxRung("Call wall", "N/A", "", null), SpxRung("Magnet", "7,900", "", 7900.0)))
        assertEquals("A level without a price stands last, under its own name", listOf("Magnet 7,900", "Spot 7,784", "Put wall N/A", "Call wall N/A"), said(none))
    }

    @Test fun theExpiriesStandOnOneScaleWithZeroInItAndTheNextOneIsMarked() {
        val sent = chain.first<SpxBlock.Expiries>("g5b")
        assertEquals(listOf("gone tonight", ""), sent.rows.map { it.mark })
        assertEquals("+700.0K", sent.total)
        val both = SpxBlock.Expiries(listOf(SpxExpiry("a", -100.0, "-100", ""), SpxExpiry("b", 300.0, "+300", "")), "+200")
        assertEquals(listOf(0f, 0.25f, 1f), listOf(-100.0, 0.0, 300.0).map(both::at))
        assertEquals("No bar, no fault", 0f, SpxBlock.Expiries(emptyList(), "").at(0.0))
    }

    @Test fun theStrikesByExpiryKeepTheirTintsTheirLargestAndTheirSums() {
        val grid = chain.first<SpxBlock.Grid>("g5c")
        assertEquals(listOf("11 Dec · 1d", "15 Jan · 36d", "All expiries"), grid.columns.map(::spxColumnName))
        assertEquals(listOf("+350.0K", "+350.0K", "+700.0K"), grid.totals)
        val put = grid.rows.first { it.strike == "6,700" }
        assertEquals(listOf("-900.0K" to -4, "-900.0K" to -4, "-1.8M" to 0), put.cells.map { it.text to it.step })
        assertTrue(put.cells.all { it.lead })
        assertEquals(listOf("Over 7,000", "Under 6,600"), grid.rows.filter { it.outside }.map { it.strike })
        assertEquals("Spot 6,800" to listOf("6,825", "6,800"), grid.spot to listOf(grid.rows[grid.spotAt - 1], grid.rows[grid.spotAt]).map { it.strike })
        assertEquals("No option chain by strike and expiry is stored for this day.", uw.first<SpxBlock.Note>("g5c").text)
    }

    @Test fun noDayIsASentenceAndARefusalIsItsReason() {
        val none = parseSpxGamma("""{"ok":true,"day":null,"message":"No SPX Gamma day is stored yet."}""".encodeToByteArray())
        assertEquals(null to "No SPX Gamma day is stored yet.", none.page to none.message)
        val refused = runCatching { parseSpxGamma("""{"ok":false,"message":"The store is locked."}""".encodeToByteArray()) }
        assertEquals("The store is locked", refused.exceptionOrNull()!!.message)
    }

    // ── a table's row under its first cell ──

    @Test fun figuresStandBesideEachOtherAndSentencesUnderThem() {
        fun columns(head: List<String>, vararg cells: String) = spxColumns(SpxBlock.Table(head, listOf(cells.map { SpxText(it) }), "")).let { Triple(it.beside, it.perLine, it.under) }
        assertEquals(Triple(listOf(1, 2, 3), 3, emptyList<Int>()), columns(listOf("Expiry", "DTE", "IV", "Implied move"), "2026-08-21", "7.0", "11.8%", "+1.31%"))
        assertEquals("A longer name takes two to a line", Triple(listOf(1, 2), 2, emptyList<Int>()), columns(listOf("DTE Band", "Put Wall", "Put Wall Net GEX"), "0-30", "7,775", "+14"))
        assertEquals(Triple(listOf(1), 3, listOf(2)), columns(listOf("Method", "Flip", "Note"), "UW flip", "7,821", "UW gex-levels source=oi, the one that decides"))
        val short = SpxBlock.Table(listOf("Expiry", "DTE", "IV"), listOf(listOf("2026-08-21", "7.0", "11.8%", "more").map { SpxText(it) }), "")
        assertEquals("A card has room for two, and a cell without a name is kept", 2 to listOf(1, 2, 3), spxColumns(short, narrow = true).let { it.perLine to it.beside })
    }

    // ── the drawings ──

    @Test fun theTornadoOpensWithTheStrikesNearestSpotAndItsLevelsStandAmongThem() {
        val t = uw.first<SpxBlock.Tornado>("g6b")
        val near = spxBars(t, all = false)
        val strikes = near.filterIsInstance<SpxBar.Strike>()
        assertEquals(SPX_NEAREST, strikes.size)
        assertEquals(strikes.sortedByDescending { it.strike }.map { it.strike }, strikes.map { it.strike })
        assertTrue(strikes.first().strike > 7784 && strikes.last().strike < 7784)
        val spot = near.indexOfFirst { it is SpxBar.Mark && "Spot 7,784" in it.text }
        assertEquals(listOf(7800.0, 7775.0), listOf(near[spot - 1], near[spot + 1]).map { (it as SpxBar.Strike).strike })
        assertEquals("What stands at none of them is said under them", listOf("Put Support", "Charm Peak"), spxOutside(t, near).map { it.label })
        val whole = spxBars(t, all = true)
        assertTrue(spxOutside(t, whole).isEmpty())
        assertEquals(t.strikes.size, whole.filterIsInstance<SpxBar.Strike>().size)
        assertEquals("Every level once", t.levels.size, whole.filterIsInstance<SpxBar.Mark>().sumOf { it.levels.size })
        val wall = whole.indexOfFirst { it is SpxBar.Mark && "Call Wall 7,900" in it.text }
        assertEquals("A level on a strike stands right above it", 7900.0, (whole[wall + 1] as SpxBar.Strike).strike, 0.0)
    }

    @Test fun fixedCutsTheScaleWhereV1DoesAndFitTakesTheLongestBar() {
        val t = uw.first<SpxBlock.Tornado>("g6b")
        val whole = spxBars(t, all = true)
        assertEquals(t.range, spxScale(t, whole, fit = false), 0.0)
        assertEquals(t.values.maxOf { kotlin.math.abs(it) }, spxScale(t, whole, fit = true), 0.0)
        assertEquals("No strike, no fault", 1.0, spxScale(SpxBlock.Tornado(JsonObject(emptyMap())), emptyList(), fit = true), 0.0)
        assertTrue(spxBars(SpxBlock.Tornado(JsonObject(emptyMap())), all = false).isEmpty())
    }

    @Test fun theLiquidityLayerIsMarkedWhereItCrossesZero() {
        val c = uw.first<SpxBlock.Cumulative>("g6b")
        val p = spxLayer(c)
        val (at, said) = p.across!!.marker!!
        assertEquals("Zero crossing 7,976", said)
        assertEquals("7,975", p.labels[at.toInt()])
        assertEquals(c.values, p.values)
    }

    @Test fun aPlaceBetweenUnevenStrikesGoesByItsDistance() {
        val strikes = listOf(100.0, 110.0, 150.0)
        assertEquals(listOf(0.0, 0.5, 1.25, 2.0), listOf(90.0, 105.0, 120.0, 200.0).map { spxBetween(strikes, it) })
    }

    @Test fun labelsThatWouldMeetStandApartInTheirOrder() {
        assertEquals(listOf(10.0, 20.0, 30.0), spxSpread(listOf(10.0, 11.0, 12.0), 10.0, 0.0, 100.0))
        assertEquals("Inside the drawing", listOf(80.0, 100.0, 90.0), spxSpread(listOf(97.0, 99.0, 98.0), 10.0, 0.0, 100.0))
        assertEquals(listOf(7500.0, 7600.0, 7700.0, 7800.0, 7900.0, 8000.0), spxRound(7460.0, 8040.0))
    }

    // ── one stock ──

    @Test fun aStockKeepsItsCentsAndEveryBlockHasAFormHere() {
        val page = spxStockSample("whole", "DEMO").page!!
        assertEquals(STOCKS.obj("whole")!!["groups"].toString().split("\"kind\":").size - 1, page.groups.sumOf { all(it.blocks).size })
        assertEquals(listOf("Close" to "393.52", "Call wall" to "400.00", "Put wall" to "390.00", "Gamma flip" to "370.44"), page.first<SpxBlock.Tiles>("levels").tiles.map { it.tile.label to it.tile.value })
        assertTrue(page.banners.first().startsWith("Untested"))
        val t = page.first<SpxBlock.Tornado>("strikes")
        assertEquals("Close 393.52 · Call wall 400 · Put wall 390 · Gamma flip 370.44", spxSaid(t, t.levels))
        val near = spxBars(t, all = false)
        val close = near.indexOfFirst { it is SpxBar.Mark && it.text == "Close 393.52" }
        assertEquals("The strikes shown are the ones nearest the close", listOf(395.0, 392.5), listOf(near[close - 1], near[close + 1]).map { (it as SpxBar.Strike).strike })
        assertEquals(listOf("Gamma flip"), spxOutside(t, near).map { it.label })
        assertNull("The index chart keeps its own words", uw.first<SpxBlock.Tornado>("g6b").unit)
    }

    @Test fun aNameWithoutAChainIsASentenceAndTheSearchPutsTheFirstLettersFirst() {
        val none = spxStockSample("none", "NEW")
        assertNull(none.page)
        assertTrue(none.message.startsWith("No option chain is stored for NEW yet"))
        assertEquals(listOf("DEMO", "NEW", "THIN"), none.names.map { it.ticker })
        assertEquals(listOf("NEW"), none.names.filter { it.day == null }.map { it.ticker })
        assertEquals(listOf("NEW", "DEMO"), spxFound(none.names, " ne ").map { it.ticker } + spxFound(none.names, "em").map { it.ticker })
        assertEquals("THIN starts with it, no other has it", listOf("THIN"), spxFound(none.names, "t").map { it.ticker })
    }

    // ── the calendar and the saved view ──

    @Test fun theCalendarIsMonthsOfWeeks() {
        val months = spxMonths(spxDays())
        assertEquals(listOf("2026-06", "2026-07", "2026-08"), months.map { it.first })
        assertTrue(months.all { (_, weeks) -> weeks.all { it.size == 5 } })
        assertEquals("30 June 2026 is a Tuesday", listOf(null, "2026-06-30", null, null, null), months[0].second.single().map { it?.day })
        assertEquals(spxDays().size, months.sumOf { (_, weeks) -> weeks.sumOf { w -> w.count { it != null } } })
    }

    @Test fun aSavedViewKeepsTheOpenGroupsAndNeverTheDay() {
        val saved = JsonObject(SpxUiState().apply { folds = setOf("g8") }.capture() + ("later" to JsonPrimitive(1)))
        assertEquals("""{"folds":["g8"],"later":1}""", saved.toString())
        val ui = SpxUiState().apply { show(saved) }
        assertEquals(setOf("g8") to saved, ui.folds to ui.capture())
        ui.show(null)
        assertEquals("""{"folds":[]}""", ui.capture().toString())
    }

    @Test fun theBoardIsInMoreAndDrawnByTheApp() {
        assertTrue("SPX Gamma" in DESTS.filterIsInstance<Dest.Group>().first { it.label == "More" }.boards.filter { it.native }.map { it.name })
    }

    // ── the reads ──

    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()
    private val served = mutableMapOf<String, Pair<Int, String>>()
    private val asked = mutableListOf<String>()
    @Volatile private var hold: CountDownLatch? = null

    @Before fun start() {
        served[spxPath()] = 200 to body("uw")
        served[spxPath(rebuild = true)] = 200 to body("uw")
        served[spxPath("2026-08-13")] = 200 to body("later")
        served[spxPath("2026-08-13", rebuild = true)] = 200 to body("later")
        served[SPX_DAYS_PATH] = 200 to body("days")
        for ((ticker, key) in listOf("" to "ask", "DEMO" to "whole", "NEW" to "none")) served[spxStockPath(ticker)] = 200 to STOCKS.obj(key)!!.toString()
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.path!!.removePrefix("/")
                synchronized(asked) { asked += path }
                if ("day=" in path || "ticker=" in path) hold?.await()
                val (code, body) = served[path] ?: (404 to """{"ok":false,"message":"This day is not stored."}""")
                return MockResponse().setResponseCode(code).setBody(body)
            }
        }
        server.start()
    }

    @After fun stop() {
        hold?.countDown()
        server.shutdown()
    }

    private fun state() = Door(server.url("/"), vpnUp = { true }).let { SpxState(it, Repository(FileStore(tmp.newFolder()), it)) }

    @Test fun onlyAPressBuildsTheOpenDayAgain() = runTest {
        val s = state()
        s.read()
        assertEquals("2026-08-14", s.board.parsed.value!!.page!!.day)
        assertEquals(spxDays().size to null, s.days.value!!.size to s.unread.value)
        s.read()
        s.read(again = true)
        assertEquals(listOf("api/v1/proxy/api/spxgamma/v2", "api/v1/proxy/api/spxgamma/v2", "api/v1/proxy/api/spxgamma/v2?rebuild=1"), asked.filter { it != SPX_DAYS_PATH })
        s.pick("2026-08-13")
        assertEquals("2026-08-13" to false, s.picked.value!!.let { it.page!!.day to it.reading })
        asked.clear()
        s.read()
        assertEquals("An older day is not read again on its own", listOf(spxPath(), SPX_DAYS_PATH), asked)
        s.read(again = true)
        assertEquals("api/v1/proxy/api/spxgamma/v2?day=2026-08-13&rebuild=1", asked.last())
        s.pick("2026-08-14")
        assertNull("The newest day is the board itself", s.picked.value)
    }

    @Test fun aPressWithNoDayOpenOnlyAsksAgain() = runTest {
        served[spxPath()] = 200 to """{"ok":true,"day":null,"message":"No SPX Gamma day is stored yet."}"""
        val s = state()
        s.read()
        s.read(again = true)
        assertTrue(asked.none { "rebuild" in it })
    }

    @Test fun aDayThatCannotBeReadLeavesTheOneBeforeOpen() = runTest {
        val s = state()
        s.read()
        s.pick("2026-08-12")
        val p = s.picked.value!!
        assertEquals(Triple("2026-08-14", false, "This day is not stored"), Triple(p.page!!.day, p.reading, p.failed))
        s.read(again = true)
        assertEquals("A press asks for that day again", spxPath("2026-08-12", rebuild = true), asked.last())
    }

    @Test fun aLateDayIsDroppedWhenAnotherWasPicked() = runTest {
        val s = state()
        s.read()
        hold = CountDownLatch(1)
        val late = async { s.pick("2026-08-13") }
        testScheduler.runCurrent()
        s.pick(null)
        hold!!.countDown()
        late.await()
        assertNull(s.picked.value)
    }

    @Test fun aFailedCalendarSaysWhyAndTheBoardStays() = runTest {
        served.remove(SPX_DAYS_PATH)
        val s = state()
        s.read()
        assertEquals(null to "This day is not stored", s.days.value to s.unread.value)
        served.remove(spxPath())
        s.read()
        assertEquals("2026-08-14" to true, s.board.parsed.value!!.page!!.day to (s.board.snapshot.value!!.problem != null))
    }

    @Test fun aStockIsReadOnItsOwnAndOnlyAPressReadsItAgain() = runTest {
        val s = state()
        s.read()
        s.openStock("")
        assertEquals(3 to null, s.stock.value!!.names.size to s.stock.value!!.page)
        s.openStock("DEMO")
        assertEquals("DEMO" to false, s.stock.value!!.page!!.title to s.stock.value!!.reading)
        asked.clear()
        s.read()
        assertTrue("Not on its own", asked.isEmpty())
        s.read(again = true)
        assertEquals("The index day is not built again behind it", listOf("api/v1/proxy/api/spxgamma/v2/stock?ticker=DEMO"), asked)
        s.openStock("NEW")
        assertNull(s.stock.value!!.page)
        s.openStock(null)
        assertEquals(null to "2026-08-14", s.stock.value to s.board.parsed.value!!.page!!.day)
    }

    @Test fun aStockThatCannotBeReadLeavesTheOneBeforeOpenAndIsAskedAgain() = runTest {
        val s = state()
        s.openStock("DEMO")
        s.openStock("THIN")
        val p = s.stock.value!!
        assertEquals(listOf("THIN", "DEMO", "This day is not stored", 3), listOf(p.ticker, p.page!!.title, p.failed, p.names.size))
        asked.clear()
        s.read()
        assertEquals(listOf(spxStockPath("THIN")), asked)
    }

    @Test fun aLateStockIsDroppedWhenTheIndexWasOpened() = runTest {
        val s = state()
        s.openStock("")
        hold = CountDownLatch(1)
        val late = async { s.openStock("DEMO") }
        testScheduler.runCurrent()
        s.openStock(null)
        hold!!.countDown()
        late.await()
        assertNull(s.stock.value)
    }

    private val job = "api/v1/proxy/api/job/j1"
    private val run = "api/v1/proxy/run/spxgamma"

    @Test fun aFetchedDayIsOpenAtTheEnd() = runTest {
        val missing = spxDays().first { !it.stored }.day
        served[run] = 202 to """{"ok":true,"job_id":"j1"}"""
        served[job] = 200 to """{"ok":true,"job":{"status":"done"}}"""
        val s = state()
        s.read()
        s.fetchDay(missing, pollMs = 1)
        assertEquals("The chain holds no session of that day", "The stored option chain has no session of $missing, so the Fetch built the last one before it.", s.fetch.state.value.said)
        assertNull(s.picked.value)
        asked.clear()
        s.fetchDay("2026-08-13", pollMs = 1)
        assertEquals("2026-08-13" to null, s.picked.value!!.page!!.day to s.fetch.state.value.said)
        assertEquals(listOf(run, job), asked.take(2))
    }

    @Test fun aFetchThatEndsInTheStockViewReadsTheCalendarFirst() = runTest {
        val day = "2026-08-13"
        val before = body("days").replace(Regex(""""day":"$day"[^}]*""")) { it.value.replace("\"stored\":true", "\"stored\":false") }
        assertTrue("The day is not stored yet", before != body("days"))
        served[SPX_DAYS_PATH] = 200 to before
        served[run] = 202 to """{"ok":true,"job_id":"j1"}"""
        served[job] = 200 to """{"ok":true,"job":{"status":"done"}}"""
        val s = state()
        s.read()
        s.openStock("DEMO")
        served[SPX_DAYS_PATH] = 200 to body("days")
        s.fetchDay(day, pollMs = 1)
        assertEquals(day to null, s.picked.value!!.page!!.day to s.fetch.state.value.said)
        assertEquals("The stock stays open", "DEMO", s.stock.value!!.ticker)
    }

    @Test fun aRefusedFetchLeavesTheBoardAndReadsNothing() = runTest {
        served[run] = 409 to """{"ok":false,"error":"Another job or a store build is running."}"""
        val s = state()
        s.read()
        asked.clear()
        s.fetchDay("2026-08-13", pollMs = 1)
        assertEquals("Fetch refused: Another job or a store build is running.", s.fetch.state.value.said)
        assertEquals(listOf(run) to null, asked.toList() to s.picked.value)
    }
}
