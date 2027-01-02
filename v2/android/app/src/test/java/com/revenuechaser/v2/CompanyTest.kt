package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.TickerName
import com.revenuechaser.v2.ui.CompanyAnswer
import com.revenuechaser.v2.ui.CompanyCard
import com.revenuechaser.v2.ui.CompanyFigure
import com.revenuechaser.v2.ui.CompanyLine
import com.revenuechaser.v2.ui.CompanyOptions
import com.revenuechaser.v2.ui.CompanyPage
import com.revenuechaser.v2.ui.CompanyRead
import com.revenuechaser.v2.ui.CompanyShort
import com.revenuechaser.v2.ui.CompanyState
import com.revenuechaser.v2.ui.CompanyTrail
import com.revenuechaser.v2.ui.F13Panel
import com.revenuechaser.v2.ui.FinAnswer
import com.revenuechaser.v2.ui.NewsCall
import com.revenuechaser.v2.ui.StoredNews
import com.revenuechaser.v2.ui.commandTickers
import com.revenuechaser.v2.ui.companyDrawn
import com.revenuechaser.v2.ui.companyPath
import com.revenuechaser.v2.ui.companyValuation
import com.revenuechaser.v2.ui.companyless
import com.revenuechaser.v2.ui.destOf
import com.revenuechaser.v2.ui.finPath
import com.revenuechaser.v2.ui.insiderScope
import com.revenuechaser.v2.ui.newsCallPath
import com.revenuechaser.v2.ui.newsStockPath
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.str
import kotlinx.coroutines.async
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.File
import java.time.Instant
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

private fun web(path: String) = Json.parseToJsonElement(File("../../web/src/$path").readText()).jsonObject
/** What the route itself answers for the invented companies (`app/tests/company_rows.py` `web_sample`). */
private val SAMPLE by lazy { web("ticker/ticker.sample.json") }
/** What the web draws of them (`data.test.ts` holds the web to the same file). */
private val DRAWN by lazy { web("ticker/ticker.drawn.json") }
private val NEWS by lazy { web("news/news.sample.json") }
val companyNow = Instant.parse("2026-12-23T09:00:00Z").toEpochMilli()
fun companyAnswer(key: String) = CompanyAnswer(SAMPLE.obj(key)!!)
fun companyPage(key: String) = companyAnswer(key).let {
    CompanyPage(
        it.ticker, reading = false, CompanyRead(it), CompanyRead(finAnswer("nord")), CompanyRead(StoredNews(NEWS.obj("stock")!!.obj("AAAA")!!)),
        CompanyRead(NewsCall(NEWS.obj("call")!!.obj("AAAA")!!)), callRead = true,
    )
}

class CompanyTest {
    private val full = companyAnswer("full")
    private fun words(lines: List<CompanyLine>) = lines.map { listOf(it.label, it.value, it.tone, it.ticker ?: "") }
    private fun words(lines: JsonElement?) = lines!!.jsonArray.map { l -> l.jsonArray.map { it.jsonPrimitive.content } }
    private fun with(card: CompanyCard, board: String, slice: JsonObject) =
        CompanyCard(JsonObject(mapOf("board" to JsonPrimitive(board), "name" to JsonPrimitive(card.name), "state" to JsonPrimitive("data"), "slice" to slice)))

    @Test fun everyCardSaysWhatTheWebSaysOfTheSameAnswer() {
        val seen = mutableSetOf<String>()
        for ((key, boards) in DRAWN) {
            if (key in setOf("valuation", "analysts", "insiders", "short", "options", "targets", "months")) continue
            val answer = companyAnswer(key)
            assertEquals(key, boards.jsonObject.keys, answer.cards.filter { it.state == "data" }.map { it.board }.toSet())
            for (card in answer.cards.filter { it.state == "data" }) {
                val want = boards.jsonObject[card.board]!!.jsonObject
                val drawn = companyDrawn(card, answer.ticker, companyNow)
                assertEquals("$key ${card.board}", want.str("scope").orEmpty(), drawn.scope.orEmpty())
                assertEquals("$key ${card.board}", words(want["lines"]), words(drawn.lines))
                assertEquals("$key ${card.board}", want["notes"]!!.jsonArray.map { it.jsonPrimitive.content }, drawn.notes)
                seen += card.board
            }
        }
        assertEquals("Every board of the page is compared", full.cards.map { it.board }.toSet(), seen)
        val rated = full.ratings!!.drawn!!
        assertEquals(DRAWN.obj("analysts")!!.str("scope"), rated.scope)
        assertEquals(words(DRAWN.obj("analysts")!!["lines"]), words(rated.lines))
        assertEquals(words(DRAWN["valuation"]), words(companyValuation(finAnswer("nord"))))
        val trades = full.insiders!!.trades(companyNow)
        assertEquals(DRAWN.obj("insiders")!!.str("scope"), insiderScope(trades))
        assertEquals(words(DRAWN.obj("insiders")!!["rows"]), trades.map { listOf(it.side, it.date, it.who, it.role, it.trade, it.notes, it.shares, it.price, it.worth) })
    }

    @Test fun theFiguresOfTheShortInterestSayWhatTheWebSaysEachWithItsDay() {
        fun said(figures: List<CompanyFigure>) = figures.map { listOf(it.label, it.value, it.day) }
        val drawn = full.short!!.figures(companyNow)
        assertEquals(words(DRAWN["short"]), said(drawn))
        assertEquals("One leads", listOf("Short % of float"), drawn.filter { it.lead }.map { it.label })
        val bare = CompanyShort(JsonObject(mapOf("state" to JsonPrimitive("data"), "figures" to JsonObject(emptyMap())))).figures(companyNow)
        assertEquals("Every figure keeps its row", drawn.map { it.label }, bare.map { it.label })
        assertTrue(bare.all { it.value == "—" && it.day.isEmpty() })
        assertNull("An answer kept from an older server has none", CompanyAnswer(JsonObject(SAMPLE.obj("full")!! - "short")).short)
    }

    @Test fun theOptionFiguresSayWhatTheWebSaysAndALevelOnPartOfTheChainIsMarked() {
        fun said(figures: List<CompanyFigure>) = figures.map { listOf(it.label, it.value, it.day) }
        val want = DRAWN.obj("options")!!
        val drawn = full.options!!
        assertEquals(words(want["rows"]), said(drawn.figures(companyNow)))
        assertEquals(want["notes"]!!.jsonArray.map { it.jsonPrimitive.content }, drawn.notes)
        fun level(value: JsonElement) = JsonObject(mapOf("value" to value, "as_of" to JsonPrimitive("2026-12-22"), "partial" to JsonPrimitive(true)))
        val partly = CompanyOptions(JsonObject(mapOf("state" to JsonPrimitive("data"), "figures" to JsonObject(mapOf("put_wall" to level(JsonPrimitive(380)), "gamma_flip" to level(JsonNull))))))
        assertEquals(listOf("Put wall *", "Gamma flip", "Call wall"), partly.figures(companyNow).takeLast(3).map { it.label })
        assertEquals(listOf("—") + listOf("—", "—", "—", "—") + listOf("$380.00", "—", "—"), partly.figures(companyNow).map { it.value })
        assertEquals(2, partly.notes.size)
    }

    @Test fun thePriceTargetsSayWhatTheWebSaysAndStandOnTheirDays() {
        val want = DRAWN.obj("targets")!!
        val targets = full.targets!!
        assertEquals(words(want["tiles"]), targets.tiles(full.price!!.last).map { it.toList() })
        assertEquals(words(want["rows"]), targets.lines(companyNow).map { listOf(it.day, it.firm, it.grade, it.change, it.tone, it.target, it.prior) })
        assertEquals(want["notes"]!!.jsonArray.map { it.jsonPrimitive.content }, targets.notes(companyNow))
        val chart = targets.chart(full.price!!)
        val dots = chart.series.last().second
        assertEquals(words(want["points"]), dots.mapIndexedNotNull { i, v -> v?.let { listOf(chart.labels[i], it.toInt().toString()) } })
        val at = chart.across!!.at!!
        assertEquals("Each point has its own place, from the left to the right", at.distinct().sorted(), at)
        assertEquals("The close of the day stands beside a target", 1, chart.labels.indices.filter { chart.labels[it] == "2026-12-16" }.map { chart.values[it] }.distinct().size)
        assertEquals(listOf("", "", "", "the newest of each, 12 months"), targets.tiles(null).map { it.third })
    }

    @Test fun theReturnsByMonthSayWhatTheWebSays() {
        val want = DRAWN.obj("months")!!
        val months = full.months!!
        assertEquals(words(want["summary"]), months.summary.map { (name, values) -> listOf(name) + values })
        assertEquals(words(want["years"]), months.years.map { y -> listOf(y.year) + y.cells.map { it.text } + y.total })
        assertEquals(words(want["steps"]), months.years.map { y -> y.cells.map { "${it.step}" } })
        assertEquals(want.str("rule"), months.rule)
        assertEquals(want["notes"]!!.jsonArray.map { it.jsonPrimitive.content }, months.notes)
    }

    @Test fun aLookBackThatIsNotThereSaysWhyAndAnOlderAnswerHasNone() {
        assertEquals(listOf("absent", "absent"), companyAnswer("alone").let { listOf(it.targets!!.state, it.months!!.state) })
        assertEquals(listOf("unread", "unread"), companyAnswer("broken").let { listOf(it.targets!!.state, it.months!!.state) })
        assertTrue(companyAnswer("broken").months!!.let { it.notes.isEmpty() && it.years.isEmpty() && it.words.startsWith("Could not be read") })
        val older = CompanyAnswer(JsonObject(SAMPLE.obj("full")!! - "targets" - "months"))
        assertEquals(listOf(null, null), listOf(older.targets, older.months))
    }

    @Test fun theChartMarksTheDaysInsidersBoughtOrSold() {
        val p = full.price!!
        val trades = full.insiders!!.trades(companyNow)
        val year = p.chart("1Y", trades)
        fun marks(panel: F13Panel, name: String) = panel.series.first { it.first == name }.second.mapIndexedNotNull { i, v -> v?.let { panel.labels[i] to it } }
        assertEquals(listOf("2026-01-09" to 152.0, "2026-05-11" to 238.0, "2026-11-05" to 366.0, "2026-12-15" to 394.0), marks(year, "Insider buy ▲"))
        assertEquals(listOf("2026-12-18" to 397.0), marks(p.chart("1M", trades), "Insider sale ▼"))
        assertEquals(mapOf("Insider sale ▼" to false, "Insider buy ▲" to true), year.wedges)
        val buys = year.series.first { it.first == "Insider buy ▲" }.second
        assertEquals("$591K", year.saidAt("Insider buy ▲", buys, null))
        assertEquals("no usable price", year.saidAt("Insider buy ▲", buys, year.labels.indexOf("2026-11-05")))
        assertEquals("—", year.saidAt("Insider buy ▲", buys, year.labels.indexOf("2026-12-18")))
        assertEquals("Without a buy or a sale the line stands alone", 1, p.chart("1Y", trades.filter { it.side.isEmpty() }).series.size)
    }

    @Test fun leapsCountsThePremiumOnlyWhereTheSourceGaveOne() {
        val card = full.cards.first { it.board == "module_leaps" }
        val uw = with(card, card.board, JsonObject(card.slice!! + mapOf("source" to JsonPrimitive("uw"), "prints" to JsonPrimitive(2))))
        val labels = companyDrawn(uw, "NWND", companyNow).lines.map { it.label }
        assertEquals(listOf("Contracts", "Volume", "Premium", "Calls · puts, premium", "Open interest change", "Largest by premium", "Large prints"), labels)
    }

    @Test fun aSliceItsReaderCannotReadAndABoardItDoesNotKnowAreThatCardsFaultAlone() {
        val card = full.cards.first { it.board == "module_comovement" }
        assertEquals(listOf("Co-movement could not be drawn from its file."), companyDrawn(with(card, card.board, JsonObject(mapOf("groups" to JsonNull))), "NWND", companyNow).notes)
        assertEquals(listOf("This app does not know how to draw this board yet."), companyDrawn(with(card, "module_new", JsonObject(emptyMap())), "NWND", companyNow).notes)
    }

    @Test fun whoItIsItsPriceAndTheReturns() {
        assertEquals(listOf("Nasdaq", "Technology", "Semiconductors", "S&P 500", "Nasdaq Composite"), full.chips)
        assertEquals("24 Dec, before open", full.reports)
        val p = full.price!!
        assertEquals("52 weeks", p.rangeName)
        assertEquals(0.25, p.move!!, 0.005)
        assertEquals(listOf("1W", "1M", "3M", "6M", "YTD", "1Y", "3Y", "5Y"), p.returns.map { it.first })
        // The line starts at the close the tile of the same name is measured from.
        val month = p.chart("1M").values
        assertEquals(22, month.size)
        assertEquals(p.returns[1].second!!, (month.last()!! / month.first()!! - 1) * 100, 1e-6)
        assertTrue("all 300 sessions there are" in p.chart("5Y").method)
    }

    @Test fun aCompanyOnNoBoardAnUnknownOneAndBoardsThatCouldNotBeRead() {
        val alone = companyAnswer("alone")
        assertEquals(0, alone.holding)
        assertEquals(alone.cards.size, alone.absent.size)
        assertEquals("No daily bars stored for LONE." to false, alone.noPrice)
        assertEquals("Welcome, Lifecycle, Portfolio, Sector Rotation, On several boards, Volatility, Credit Report, SPX Gamma, VIX, Backtest", companyless(alone))
        assertEquals("absent" to "No analyst rating counts stored.", alone.ratings!!.let { it.state to it.words })
        assertEquals("absent" to "No insider trade stored for the last 12 months.", alone.insiders!!.let { it.state to it.words })
        assertEquals("absent" to "No option figures stored.", alone.options!!.let { it.state to it.words })
        assertEquals("absent" to "No short interest stored.", alone.short!!.let { it.state to it.words })
        assertTrue(companyAnswer("unknown").unknown)
        val broken = companyAnswer("broken")
        assertEquals(true, broken.noPrice?.second)
        assertTrue(broken.shown.filter { it.state != "data" }.all { it.words.isNotEmpty() })
    }

    @Test fun theSearchPutsTheTickerFirstAndOffersOneThatIsOnNoList() {
        val names = listOf(TickerName("ANVL", "Anvil Works"), TickerName("NVDA", "Nvidia"), TickerName("NV", "Nova"), TickerName("XYZ", "Envoy"))
        assertEquals(listOf("NV", "NVDA", "ANVL", "XYZ"), commandTickers("nv", names).map { it.ticker })
        assertEquals(listOf("ANVL"), commandTickers("anvil", names).map { it.ticker })
        assertEquals(listOf("BRK.B"), commandTickers("brk.b", names).map { it.ticker })
        assertEquals(listOf("NV"), commandTickers("nv", emptyList()).map { it.ticker })
        assertEquals(emptyList<TickerName>(), commandTickers("no such company", names))
        assertEquals(emptyList<TickerName>(), commandTickers("", names))
    }

    // ── the reads ──

    private val server = MockWebServer()
    private val served = mutableMapOf<String, String>()
    private val asked = mutableListOf<String>()
    private var hold: CountDownLatch? = null

    @Before fun start() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.path!!.removePrefix("/")
                synchronized(asked) { asked += path }
                if (path == companyPath("NWND")) hold?.await(5, TimeUnit.SECONDS)
                return served[path]?.let { MockResponse().setBody(it) } ?: MockResponse().setResponseCode(502).setBody("""{"ok":false,"error":"the door is away"}""")
            }
        }
        server.start()
        for ((ticker, key) in listOf("NWND" to "full", "LONE" to "alone")) {
            served[companyPath(ticker)] = SAMPLE.obj(key).toString()
            served[finPath(ticker)] = JsonObject(web("financials/financials.sample.json").obj("nord")!! + ("ok" to JsonPrimitive(true))).toString()
            served[newsStockPath(ticker)] = JsonObject(NEWS.obj("stock")!!.obj("AAAA")!! + ("ok" to JsonPrimitive(true))).toString()
            served[newsCallPath(ticker)] = """{"ok":true,"card":null}"""
        }
    }

    @After fun stop() = server.shutdown()

    @Test fun backGoesFromTheBoardToThePageAndFromThePageToWhereItWasOpened() {
        val home = mapOf("Screeners" to "module_fundamentals")
        val page = CompanyTrail().open("NWND", 2, home)
        assertEquals("NWND" to (2 to home), page.shown to page.home)
        val board = page.cover(3)
        assertEquals(null to null, board.shown to board.home)
        assertEquals("On its way to the board the pager still rests on the old one", board, board.settled(2))
        val there = board.settled(3)
        assertEquals(page, there.back())
        assertEquals("A swipe to another board leaves the page", CompanyTrail(), there.settled(1))
        val second = page.open("LONE", 2, home).open("LONE", 2, home)
        assertEquals(listOf("NWND", "LONE") to null, second.companies to second.home)
        assertEquals(page, second.back())
        assertEquals(CompanyTrail(), page.back())
        assertEquals("A company of the covering board starts anew, from that board", 3, there.open("LONE", 3, home).home!!.first)
        assertEquals(listOf(0, 1, 2, 3, -1), listOf("module_welcome", "module_watchlists", "module_swing_potential", "module_sec_13f", "nothing").map(::destOf))
    }

    @Test fun thePageIsFourReadsAndAFailedOneKeepsWhatStood() = runTest {
        val s = CompanyState(Door(server.url("/"), vpnUp = { true }))
        s.open("NWND")
        assertEquals(listOf(companyPath("NWND"), finPath("NWND"), newsCallPath("NWND"), newsStockPath("NWND")).sorted(), asked.sorted())
        val page = s.page.value!!
        assertEquals(9, page.answer.d!!.holding)
        assertTrue("A call that was not read yet is an answer, not a wait", page.callRead && page.call.d == null && page.call.trouble == null)
        s.open("NWND", again = true)
        assertTrue(companyPath("NWND", again = true) in asked && finPath("NWND", again = true) in asked)
        val after = s.page.value!!
        assertEquals("the door is away", after.answer.trouble)
        assertEquals(9, after.answer.d!!.holding)
        assertEquals(page.models.d, after.models.d)
    }

    @Test fun aLateAnswerOfTheLastCompanyDoesNotLandOnTheNextOne() = runTest {
        val s = CompanyState(Door(server.url("/"), vpnUp = { true }))
        hold = CountDownLatch(1)
        val late = async { s.open("NWND") }
        testScheduler.runCurrent()
        s.open("LONE")
        hold!!.countDown()
        late.await()
        assertEquals("LONE", s.page.value!!.ticker)
        assertEquals("LONE", s.page.value!!.answer.d!!.ticker)
    }
}
