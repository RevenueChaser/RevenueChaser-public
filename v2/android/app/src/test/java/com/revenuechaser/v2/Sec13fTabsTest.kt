package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.ui.F13Congress
import com.revenuechaser.v2.ui.F13Defaults
import com.revenuechaser.v2.ui.F13Drawn
import com.revenuechaser.v2.ui.F13Etf
import com.revenuechaser.v2.ui.F13Filer
import com.revenuechaser.v2.ui.F13Got
import com.revenuechaser.v2.ui.F13Group
import com.revenuechaser.v2.ui.F13Insiders
import com.revenuechaser.v2.ui.F13Kept
import com.revenuechaser.v2.ui.F13Place
import com.revenuechaser.v2.ui.F13Reported
import com.revenuechaser.v2.ui.F13UiState
import com.revenuechaser.v2.ui.F13_BOARD
import com.revenuechaser.v2.ui.Sec13fState
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.f13Flow
import com.revenuechaser.v2.ui.f13FoundEtfs
import com.revenuechaser.v2.ui.f13FoundFilers
import com.revenuechaser.v2.ui.f13Holdings
import com.revenuechaser.v2.ui.f13Managers
import com.revenuechaser.v2.ui.f13Place
import com.revenuechaser.v2.ui.f13Ranked
import com.revenuechaser.v2.ui.f13Reveals
import com.revenuechaser.v2.ui.f13Sectors
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.toView
import com.revenuechaser.v2.ui.withKept
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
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
import java.time.LocalDate

/** The web's invented answers for the tabs. */
val F13_TABS_SAMPLE: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/sec13f/tabs.sample.json").readText()).jsonObject }
fun f13Sample(key: String) = F13_TABS_SAMPLE.obj(key)!!

private class Memory(vararg start: Pair<String, String>) : F13Kept {
    val held = mutableMapOf(*start)
    override fun get(key: String) = held[key]
    override fun set(key: String, value: String) { held[key] = value }
}

/** The Investors, ETFs, Congress and Insiders tabs on the phone: what `tabs.test.ts` holds the web to. */
class Sec13fTabsTest {
    private val now = LocalDate.parse("2026-12-23")
    private val filer = F13Filer(f13Sample("filer"))
    private val etf = F13Etf(f13Sample("etf"))
    private val group = F13Group(f13Sample("type"))
    private val congress = F13Congress(f13Sample("congress"), now)
    private fun F13Drawn.said(label: String) = figures.first { it.label == label }.let { it.text to it.tone }

    // ── where the reader is ──

    @Test fun aPlaceGoesIntoASavedViewWithThePicksOnTheScreenAndComesBack() {
        val place = F13Place("Investors", true, "901", "all", "esg", "VTI", "2026q2", "hale", "brio", true)
        assertEquals(place, f13Place(JsonObject(place.toView(F13Defaults()))))
        val home = F13Place().toView(F13Defaults("7", "DUNE", "esg"))
        assertEquals(listOf("tickers", "filer", "7", "20", "esg", "DUNE", ""), listOf("tab", "mode", "filer", "window", "type", "etf", "congressQuery").map { home.getValue(it).content })
        assertEquals(JsonNull, home["etfQuarter"])
    }

    @Test fun whatDoesNotFitIsLeftAtItsDefault() {
        val odd = mapOf("tab" to "nope", "filer" to "../x", "window" to "7", "etf" to "a/b", "mode" to "x", "type" to "a".repeat(61), "congressQuery" to "a".repeat(61))
        assertEquals(F13Place(congressQuery = "a".repeat(60)), f13Place(JsonObject(odd.mapValues { JsonPrimitive(it.value) })))
        assertEquals(F13Place(), f13Place(null))
    }

    @Test fun theLastPicksOfThisPhoneStandWhereAViewNamesNone() {
        val kept = Memory("filer" to "902", "etf" to "a/b")
        assertEquals(F13Place(filer = "902", type = "esg"), F13Place(type = "esg").withKept(kept))
        val ui = F13UiState(kept).apply { place = place.copy(tab = "ETFs", etfQuarter = "2026q2"); pick("etf", "DUNE") }
        assertEquals("DUNE" to null, ui.place.etf to ui.place.etfQuarter)
        assertEquals("DUNE", kept.held["etf"])
        ui.place = ui.place.copy(congressQuery = "hale")
        ui.show(null)
        assertEquals("RESET puts the picks back, not the reader", F13Place("ETFs", filer = "902", etf = "DUNE"), ui.place)
    }

    // ── the charts ──

    @Test fun holdingsAreAtMostSixLinesThatEndAtTheLastSettledQuarterAndOtherIsSaid() {
        for ((lines, note) in listOf(filer.series!! to filer.note, group.holdings!! to group.note)) {
            val p = f13Holdings(lines, "t", note, "*")!!
            assertEquals(7, lines.lines.size)
            assertEquals(6, p.series.size)
            assertTrue(p.series.none { it.first == "Other" })
            assertEquals(listOf("25 Q2", "25 Q3", "25 Q4", "26 Q1", "26 Q2", "26 Q3"), p.labels)
            assertEquals(lines.lines[0].second.take(6), p.series[0].second)
            val other = lines.lines[6].second[5]
            assertEquals("$note Other is not drawn: $other% in 2026 Q3. The lines end before 2026 Q4.", p.method)
        }
    }

    @Test fun everySectorHasItsOwnChartOnOneScale() {
        val panels = f13Sectors(group.sectors!!, "*")
        assertEquals(group.sectors!!.lines.map { it.first }, panels.map { it.title })
        assertEquals(setOf(group.sectors!!.lines.maxOf { l -> l.second.take(6).maxOf { it!! } } * 1.08), panels.map { it.top }.toSet())
        assertEquals("29.6%", panels[0].said(panels[0].values.last()))
    }

    @Test fun boughtStandsOverSoldAndTheQuarterStillArrivingIsSaid() {
        val (gross, net) = f13Flow(group.flow!!, group.label, "*")
        assertEquals(listOf("Bought", "Sold"), gross.series.map { it.first })
        assertTrue(gross.series[1].second.all { it!! <= 0 })
        assertEquals(listOf("Net"), net.series.map { it.first })
        assertEquals(6, gross.partialFrom)
        assertTrue(gross.method.endsWith("The numbers are those of 2026 Q4, filed so far."))
        assertEquals("$38.0B", gross.said(gross.values.last()))
    }

    // ── one filer ──

    @Test fun v1sTilesAndStyleLinesAndADashWithoutAStyleRow() {
        assertEquals(listOf("13F book, 2026 Q3" to "$81.4B", "Names held" to "34", "Top-10 weight" to "87.3%", "Turnover" to "4.2% / q"), filer.tiles)
        assertEquals(listOf("Turnover 4.2% / q", "Holding period 71.0%", "Concentration 87.3%", "Breadth 34 names"), filer.style.map { "${it.first} ${it.second}" })
        val none = F13Filer(JsonObject(f13Sample("filer") + ("style" to JsonNull)))
        assertEquals(List(4) { "—" }, none.tiles.map { it.second })
        assertTrue(none.style.isEmpty())
    }

    @Test fun aChangeInSharesIsSignedAndUnderATwentiethOfAPercentItIsUnchanged() {
        val said = filer.rows.associate { it.title to it.said("Shares vs prior") }
        assertEquals("+4.3%" to "pos", said["BRIO"])
        assertEquals("-5.3%" to "neg", said["CASK"])
        assertEquals("unchanged", said["GALE"]!!.first)
        assertEquals("—" to "zero", said["KELP"])
    }

    @Test fun aHoldingTheBuildCorrectedSaysWhatWasFiled() {
        val filed = filer.rows.associate { r -> r.title to r.figures.mapNotNull { it.filed } }.filterValues { it.isNotEmpty() }
        assertEquals(mapOf("ECHO" to listOf("filed $140.0B"), "JUNO" to listOf("7.6M sh, filed 76.0M sh")), filed)
    }

    @Test fun aSortRanksTheWholeListAndAMissingValueIsLastEitherWay() {
        assertEquals("KELP", f13Ranked(filer.rows, Sort("change", true)).last().title)
        assertEquals("KELP", f13Ranked(filer.rows, Sort("change", false)).last().title)
        assertEquals("ALDR", f13Ranked(filer.rows, Sort("ticker", false)).first().title)
        assertEquals("MOTH", f13Ranked(filer.rows, Sort("ticker", true)).first().title)
    }

    // ── one ETF ──

    @Test fun tilesAgainstTheQuarterBeforeAndADashForTheFirstQuarterHeld() {
        assertEquals(listOf("Report date: 2026-09-30", "Stock positions: 44", "Stock value: $26.2B", "New / sold out vs 2026q2: +1 / −2"), etf.tiles.map { "${it.first}: ${it.second}" })
        val first = F13Etf(f13Sample("etf_first"))
        assertEquals("New / sold out vs quarter before" to "—", first.tiles[3])
        assertEquals("—", first.holdings[0].said("Change in shares").first)
    }

    @Test fun aNewHoldingANewCusipAChangeAndAHoldingWithNoUsTicker() {
        assertEquals(listOf("−25,000", "0", "+25,000", "new", "0", "+25,000", "−25,000", "new CUSIP"), etf.holdings.take(8).map { it.said("Change in shares").first })
        assertEquals("all its shares were bought", 47_000_000.0, etf.holdings[3].value("change"))
        assertNull(etf.holdings[7].value("change"))
        val abroad = etf.holdings[5]
        assertNull(abroad.symbol)
        assertEquals(listOf("Overseas Works 5", "no ticker", "XX0000000005 · NL"), listOf(abroad.title, abroad.tag, abroad.sub))
        assertEquals("6.00%", etf.holdings[0].said("Weight").first)
        assertEquals(2, etf.sold.size)
        assertEquals(listOf("Value before"), etf.sold[0].figures.map { it.label })
    }

    // ── Congress ──

    @Test fun anOptionHasNoToneAndADateAfterItsFilingIsUnreadable() {
        val rows = congress.rows
        assertEquals("Buy" to "pos", rows[0].said("Trade"))
        assertEquals("option" to ("Buy" to "zero"), rows[1].tag to rows[1].said("Trade"))
        assertEquals("unreadable", rows[2].said("Traded").first)
        assertEquals("", rows[2].after)
        assertEquals("Nov 26", rows[1].said("Traded").first)
        assertEquals("filed Dec 17" to " · 21 d", rows[1].link!!.first to rows[1].after)
        assertNull("no address, no link", rows[0].link!!.second)
        assertEquals("Imani Ortega · House · TX-05 · spouse", rows[1].foot)
    }

    @Test fun thePriceSinceTheTradeStandsOverSpysAndOnlyABoughtShareHasATone() {
        val since = congress.rows.map { r -> r.figures.single { it.label == "Price since" }.let { Triple(it.text, it.tone, it.under) } }
        assertEquals(Triple("+12.4%", "pos", "SPY +2.6%"), since[0])
        assertEquals(Triple("-22.8%", "neg", "SPY +3.4%"), since[8])
        assertEquals("an option", Triple("-6.3%", "zero", "SPY +2.7%"), since[1])
        assertEquals("a sale: the price rose, no gain to who sold", Triple("+15.7%", "zero", "SPY +3.1%"), since[5])
        assertEquals("zero", since[4].second)
        assertEquals("it left the exchange", "SPY +3.2% · to Dec 4", since[6].third)
        assertEquals("not listed", Triple("—", "zero", null), since[7])
        assertEquals("HALO.B", f13Ranked(congress.rows, Sort("since", false)).first().title)
        assertNull(f13Ranked(congress.rows, Sort("since", false)).last().value("since"))
        assertTrue(F13Congress(JsonObject(f13Sample("congress") + ("priced_to" to JsonNull)), now).caption(60, "").endsWith("The prices could not be read, so Price since is empty."))
    }

    @Test fun searchesTickerCompanyAndMemberAndCountsWhatIsShownAndWhatIsNot() {
        assertEquals(20, congress.matching(" hale ").size)
        assertEquals(5, congress.matching("brio holdings").size)
        assertEquals(
            "60 trades reported in the last 365 days, newest report first (Dec 18). Not listed: 1 whose asset we could not match to a US ticker (such as municipal and Treasury bonds). 1 repeated on a later report, shown once. " +
                "Price since: the share's move from the close of the trade day to Dec 22, without dividends, and SPY's over the same days.",
            congress.caption(60, ""),
        )
        assertTrue(congress.caption(20, "hale").startsWith("20 of 60 trades reported"))
        assertEquals("No trade matches.", congress.caption(0, "zz"))
        assertEquals("No trade to list.", F13Congress(JsonObject(f13Sample("congress") + ("rows" to JsonArray(emptyList()))), now).caption(0, ""))
    }

    // ── Insiders ──

    @Test fun aTradeSaysWhatItWasAndOnlyTheOpenMarketHasATone() {
        val insiders = F13Insiders(f13Sample("insiders"), now)
        fun of(who: String, trade: String) = insiders.rows.first { (it.value("insider") as String).startsWith(who) && it.said("Trade").first == trade }
        val buy = of("Ortega Imani", "Buy")
        assertEquals(listOf("Buy" to "pos", "$206K" to "zero", "5,000 at $41.17" to "zero", "Dec 21" to "zero"), buy.figures.map { it.text to it.tone })
        assertEquals("Ortega Imani · Director" to "filed Dec 22", buy.foot to buy.link!!.first)
        assertEquals("neg" to " · 10b5-1 plan", of("Hale Rowan", "Sale").let { it.said("Trade").second to it.after })
        assertEquals("zero", of("Verne Sol", "Shares kept for tax").said("Trade").second)
        assertEquals("a grant has no price", "3,400" to "—", of("Marsh Dana", "Grant").let { it.said("Shares").first to it.said("Value").first })
        assertEquals("Harbor Lane Capital LP and 2 more", of("Harbor Lane", "Buy").value("insider"))
    }

    @Test fun theOpenMarketComesFirstAndTheCaptionCountsWhatIsShown() {
        val insiders = F13Insiders(f13Sample("insiders"), now)
        val sided = insiders.matching("", false)
        assertEquals(62 to 58, insiders.rows.size to sided.size)
        assertEquals(listOf("Buy", "Shares kept for tax"), insiders.matching(" brio foods ", true, mapOf("BRIO" to "Brio Foods Holding")).map { it.said("Trade").first })
        assertEquals("Filed in the last 30 days, newest first (Dec 22): 14 buys and 44 sales on the open market.", insiders.caption(sided, ""))
        assertTrue(insiders.caption(insiders.rows, "").endsWith("on the open market, 4 other trades."))
        assertEquals("No trade matches.", insiders.caption(emptyList(), "zz"))
        assertEquals("No trade filed in the last 30 days.", insiders.caption(emptyList(), ""))
        assertEquals("ALDR", f13Ranked(sided, Sort("value", true)).first().title)
        val cut = F13Insiders(JsonObject(f13Sample("insiders") + ("total" to JsonPrimitive(12345))), now)
        assertTrue(cut.caption(cut.rows, "").endsWith("4 other trades. Listed: the newest 62 of 12,345 trades."))
        assertEquals("No trade matches among the newest 62 of 12,345 trades.", cut.caption(emptyList(), "zz"))
    }

    // ── the cards and the pickers ──

    @Test fun theFilersAnotherManagerReportsForAndTheLateReveals() {
        val d = F13Reported(f13Sample("reported_by"))
        assertEquals("2 filers in 2026 Q3 file a combination report or name other managers.", d.caption(""))
        assertEquals("Quill Advisors, Moss & Vale LLC, Alder Bank +1 more", d.rows[0][1].main)
        assertEquals("partial", d.rows[0][0].tag)
        assertEquals("not named", f13Managers(emptyList()))
        val none = F13Reported(JsonObject(emptyMap()))
        assertEquals("No filer or manager matches." to "Nothing stored yet.", none.caption("zz") to none.caption(""))
        val (first, second) = f13Reveals(f13Sample("reveals"))
        assertEquals(listOf("Biggest: ALDER INSTRUMENTS", "2026-11-20 · 98 days late", "1 name"), first.map { it.sub })
        assertEquals("903" to null, second[0].main to second[0].sub)
    }

    @Test fun aPickerNamesWhatItFound() {
        assertEquals(listOf(Triple("901", "Harbor Lane Capital", "$81.4B"), Triple("902", "CIK 902", "$1.2B")), f13FoundFilers(f13Sample("filers")))
        assertEquals(listOf(Triple("DUNE", "DUNE — Dune Total Market ETF", "$58.0B"), Triple("DUNX", "DUNX", "—")), f13FoundEtfs(f13Sample("etfs")))
    }
}

/** The tabs' reads against a door that answers like the server. */
class Sec13fTabsStateTest {
    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()
    private val served = mutableMapOf<String, Pair<Int, String>>()
    private val asked = mutableListOf<String>()
    private fun envelope(data: JsonObject, run: String) = 200 to JsonObject(mapOf("run_id" to JsonPrimitive(run), "data" to data)).toString()

    @Before fun start() {
        served["api/v1/boards/$F13_BOARD"] = envelope(F13_SAMPLE.obj("data")!!, "run-1")
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse = synchronized(asked) {
                val path = request.path!!.removePrefix("/")
                asked += path
                val (code, body) = served[path] ?: (404 to "{}")
                MockResponse().setResponseCode(code).setBody(body)
            }
        }
        server.start()
    }

    @After fun stop() = server.shutdown()

    private fun state() = Door(server.url("/"), vpnUp = { true }).let { Sec13fState(it, Repository(FileStore(tmp.newFolder()), it), pollMs = 1) }

    @Test fun anAnswerNoneAndNoAnswerAreThreeThings() = runTest {
        served["$LIVE/reveals"] = 200 to f13Sample("reveals").toString()
        served["$LIVE/etfs/BAD"] = 400 to "{}"
        served["$LIVE/congress"] = 502 to ""
        val s = state()
        assertEquals(f13Sample("reveals"), (s.ask("reveals") as F13Got.Ready).body)
        assertNull((s.ask("etfs/NONE") as F13Got.Ready).body)
        assertNull((s.ask("etfs/BAD") as F13Got.Ready).body)
        assertEquals("HTTP 502", (s.ask("congress") as F13Got.Failed).detail)
    }

    @Test fun anInvestorTypeIsAPartOfTheRunAndANewerOneBringsThatRunIn() = runTest {
        val part = "api/v1/boards/$F13_BOARD/part/type-value_investor"
        served[part] = envelope(f13Sample("type"), "run-1")
        val s = state().apply { read() }
        val run = s.board.parsed.value!!
        assertEquals(f13Sample("type"), (s.type(run, "value_investor") as F13Got.Ready).body)
        assertNull((s.type(run, "nobody") as F13Got.Ready).body)
        served[part] = envelope(f13Sample("type"), "run-2")
        served["api/v1/boards/$F13_BOARD"] = envelope(F13_SAMPLE.obj("data")!!, "run-2")
        assertTrue(s.type(run, "value_investor") is F13Got.Failed)
        val next = s.board.parsed.value!!
        assertEquals("run-2", next.runId)
        assertTrue(s.type(next, "value_investor") is F13Got.Ready)
    }

    @Test fun theNamesAreReadOnceAndAgainAfterAFailure() = runTest {
        val path = "api/v1/proxy/api/settings/tickers"
        val s = state()
        assertTrue(s.names().isEmpty())
        served[path] = 200 to """{"tickers":[{"ticker":"BRIO","name":"Brio Holdings Inc"}]}"""
        repeat(2) { assertEquals(mapOf("BRIO" to "Brio Holdings Inc"), s.names()) }
        assertEquals(2, asked.count { it == path })
    }

    private companion object {
        const val LIVE = "api/v1/proxy/api/sec_13f"
    }
}
