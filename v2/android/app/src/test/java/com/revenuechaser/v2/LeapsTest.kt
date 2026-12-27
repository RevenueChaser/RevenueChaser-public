package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.ui.LEAPS_ANY
import com.revenuechaser.v2.ui.LeapsCard
import com.revenuechaser.v2.ui.LeapsPlace
import com.revenuechaser.v2.ui.LeapsSession
import com.revenuechaser.v2.ui.LeapsState
import com.revenuechaser.v2.ui.LeapsUiState
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.WatchList
import com.revenuechaser.v2.ui.leapsBar
import com.revenuechaser.v2.ui.leapsCards
import com.revenuechaser.v2.ui.leapsColumns
import com.revenuechaser.v2.ui.leapsListed
import com.revenuechaser.v2.ui.leapsPath
import com.revenuechaser.v2.ui.leapsPlace
import com.revenuechaser.v2.ui.leapsShare
import com.revenuechaser.v2.ui.leapsSort
import com.revenuechaser.v2.ui.leapsView
import com.revenuechaser.v2.ui.leapsWhys
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.objects
import com.revenuechaser.v2.ui.parseLeaps
import com.revenuechaser.v2.ui.str
import com.revenuechaser.v2.ui.texts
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

/** The web's invented sessions, and the cards that v1's own page script prints for them. */
private fun webFile(name: String) = Json.parseToJsonElement(File("../../web/src/leaps/$name").readText()).jsonObject
private val SAMPLE: JsonObject by lazy { webFile("leaps.sample.json") }
fun leapsAnswer(key: String) = parseLeaps(SAMPLE.obj(key)!!.toString().encodeToByteArray())

/** The newest session with MSFT's row as the builder stores one whose own day has no open interest: marked stale (#3063). */
fun leapsWithoutOwnInterest() = parseLeaps(SAMPLE.obj("newest")!!.let { s ->
    JsonObject(s + ("rows" to JsonArray(s.objects("rows").map { if (it.str("t") == "MSFT" && it.str("st") == "stale") JsonObject(it + ("oi" to JsonNull)) else it })))
}.toString().encodeToByteArray())

class LeapsTest {
    private val newest = leapsAnswer("newest").session!!
    private val uw = leapsAnswer("uw").session!!
    private val lists = listOf(WatchList("core", "Core", listOf("AAPL", "SPY")), WatchList("funds", "Funds", listOf("TQQQ")))
    private fun at(place: LeapsPlace, d: LeapsSession = newest) = leapsListed(d, place, lists)

    /** Every text of a card but the forms this phone changed: v1 says "Opened" where the bar is, and sums a missing premium to $0. */
    private fun said(card: LeapsCard, d: LeapsSession, place: LeapsPlace): List<String> =
        listOf(card.symbol, card.con) + card.figures.flatMap { listOfNotNull(if (it.label == "Premium" && place.tab == "Names" && d !== uw) "$0" else it.text, it.under) } +
            card.figures.filter { place.tab != "Prints" && it.label != "Premium" }.map { listOfNotNull(it.label, it.text, it.under).joinToString(" ") } +
            listOfNotNull(card.sides, card.why?.short, card.share?.let(::leapsShare)) + card.flags.map { it.first }

    @Test fun theCardsOfEveryPickAreV1sInV1sOrder() {
        val picks = webFile("leaps.v1.json").objects("picks")
        assertEquals(26, picks.size)
        for (p in picks) {
            val d = if (p.str("session") == "uw") uw else newest
            val pick = p.obj("pick")!!
            val place = leapsPlace(pick)
            val cards = leapsCards(d, at(place, d), leapsSort(d, place.tab, pick.str("sort")?.let { Sort(it, true) }))
            val theirs = p.texts("cards")
            assertEquals("$pick", theirs.size, cards.size)
            cards.zip(theirs).forEach { (mine, v1) -> said(mine, d, place).forEach { assertTrue("$it in $v1", " $it " in " $v1 ") } }
        }
    }

    @Test fun aSearchThatFindsNothingInThePickedGroupMovesToTheGroupThatHasIt() {
        assertEquals("etfs" to true, at(LeapsPlace(query = "SPY")).let { it.product to it.moved })
        assertEquals("stocks" to false, at(LeapsPlace(query = "ZZZ")).let { it.product to it.moved })
        assertEquals("Without a search an empty group stays: its choice was pressed", "index", at(LeapsPlace(product = "index", list = "core")).product)
    }

    @Test fun theListsNarrowAndALeveragedFundIsHiddenUntilItIsAskedFor() {
        fun names(place: LeapsPlace) = at(place).rows.map { it.t }.toSet()
        assertEquals(setOf("SPY"), names(LeapsPlace(product = "etfs")))
        assertEquals(setOf("SPY", "TQQQ"), names(LeapsPlace(product = "etfs", leveraged = true)))
        assertEquals(setOf("TQQQ"), names(LeapsPlace(product = "etfs", query = "TQ")))
        assertEquals(setOf("AAPL"), names(LeapsPlace(list = LEAPS_ANY)))
    }

    @Test fun theStripCountsTheRowsListedAndAnEmptyListSaysWhy() {
        val l = at(LeapsPlace())
        assertEquals(listOf("8 contracts", "3 names", "5 matched", "1 waiting for open interest", "2 stale or missing"), l.strip.map { "${it.n} ${it.label}" })
        assertTrue(l.strip.last().warn)
        assertEquals(mapOf("stocks" to 3, "etfs" to 1, "index" to 2), at(LeapsPlace("Names")).counts)
        assertEquals("Nothing matches the search or the list in this group.", at(LeapsPlace(query = "ZZZ")).empty)
        assertTrue(at(LeapsPlace("Prints")).empty!!.startsWith("Prints came from Unusual Whales and end with its last session"))
        assertEquals("No print this large in this group for this session.", at(LeapsPlace("Prints", product = "index"), uw).empty)
        assertEquals("No contract in this group for this session.", at(LeapsPlace(product = "index"), uw).empty)
    }

    @Test fun aRowWithoutItsOwnOpenInterestSaysThatAndIsNotCalledStale() {
        val d = leapsWithoutOwnInterest().session!!
        val listed = at(LeapsPlace(), d)
        val why = leapsCards(d, listed, Sort("vol", true)).single { it.symbol == "MSFT" && it.why != null }.why!!
        assertEquals("No open interest that day", why.short)
        assertEquals("No open interest for this day from the provider, so no share is shown.", why.long)
        assertEquals(false, why.warn)
        assertEquals("Every contract is in one count", listOf("1 waiting for open interest", "1 without open interest that day", "1 stale or missing"), listed.strip.takeLast(3).map { "${it.n} ${it.label}" })
        assertEquals(listOf(false, false, true), listed.strip.takeLast(3).map { it.warn })
    }

    @Test fun aSessionWithoutAnyPrintSaysSo() {
        val none = LeapsSession(JsonObject(SAMPLE.obj("uw")!! + ("prints" to JsonArray(emptyList()))))
        assertEquals("No prints are stored for this session.", at(LeapsPlace("Prints"), none).empty)
        assertEquals("A search does not hide that", "No prints are stored for this session.", at(LeapsPlace("Prints", query = "SPY"), none).empty)
    }

    @Test fun theShareIsRankedOnlyWhenItIsCollectedAndTested() {
        assertTrue(leapsColumns(newest, "Contracts").none { it.key == "share" || it.key == "prem" })
        assertEquals(Sort("vol", true), leapsSort(newest, "Contracts", Sort("share", true)))
        assertEquals(Sort("prem", true), leapsSort(uw, "Contracts", null))
        val tested = LeapsSession(JsonObject(SAMPLE.obj("newest")!! + mapOf("collecting" to JsonPrimitive(false), "tested" to JsonPrimitive(true))))
        assertEquals(Sort("share", true), leapsSort(tested, "Contracts", Sort("share", true)))
    }

    @Test fun theSentencesNameTheSourceAndTheBarStandsInTheMiddle() {
        assertTrue(leapsWhys("ibkr").getValue("pending").long.endsWith("(IBKR, from 16:15 New York)."))
        assertTrue(leapsWhys("thetadata").getValue("pending").long.endsWith("(ThetaData, from 17:20 New York)."))
        assertEquals(0.5f to 0.5f, leapsBar(2.1))
        assertEquals(0.25f to 0.25f, leapsBar(-0.5))
    }

    @Test fun aPlaceIsKeptAsTheWebKeepsItAndWhatDoesNotFitIsLeftOut() {
        val place = LeapsPlace("Prints", "etfs", "P", true, "core", 100_000, "SPY")
        val view = leapsView(place, Sort("prem", false))
        assertEquals(place, leapsPlace(view))
        assertEquals("""{"tab":"names","side":"all","leveraged":false,"query":"","sort":null}""", leapsView(LeapsPlace("Names"), null).toString())
        val odd = mapOf("tab" to "x", "product" to "x", "side" to "x", "list" to "../x", "floor" to "x", "query" to " spy ")
        assertEquals(LeapsPlace(query = "SPY"), leapsPlace(JsonObject(odd.mapValues { JsonPrimitive(it.value) })))
        val ui = LeapsUiState().apply { show(JsonObject(view + ("later" to JsonPrimitive(1)))) }
        assertEquals("What this app does not know of a view is kept", JsonObject(view + ("later" to JsonPrimitive(1))), ui.capture())
        ui.show(null)
        assertEquals(LeapsPlace() to null, ui.place to ui.sort)
    }

    @Test fun noSessionYetGivesV1sSentences() {
        val none = leapsAnswer("nothing")
        assertNull(none.session)
        assertEquals("No data yet: the first session is still being collected.", none.message)
        assertTrue(none.hint.contains("The first session appears once that sweep has run."))
    }

    // ── the reads ──

    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()
    private val served = mutableMapOf<String, Pair<Int, String>>()

    @Before fun start() {
        served[leapsPath()] = 200 to SAMPLE.obj("newest")!!.toString()
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val (code, body) = served[request.path!!.removePrefix("/")] ?: (503 to "{}")
                return MockResponse().setResponseCode(code).setBody(body)
            }
        }
        server.start()
    }

    @After fun stop() = server.shutdown()

    @Test fun anOlderSessionIsReadWhenPickedAndAFailureSaysSo() = runTest {
        val s = Door(server.url("/"), vpnUp = { true }).let { LeapsState(it, Repository(FileStore(tmp.newFolder()), it)) }
        s.read()
        assertEquals("2026-12-22", s.board.parsed.value!!.session!!.date)
        s.pick("2026-11-30")
        assertEquals("HTTP 503", s.picked.value!!.failed)
        assertNull(s.picked.value!!.session)
        served[leapsPath("2026-11-30")] = 503 to """{"ok":false,"message":"The store is locked by the builder.","remedy":"Try again in a minute."}"""
        s.pick("2026-11-30")
        assertEquals("The store is locked by the builder. Try again in a minute", s.picked.value!!.failed)
        served[leapsPath("2026-11-30")] = served.getValue(leapsPath())
        s.pick("2026-11-30")
        assertEquals("The newest one is not the day that was asked for", "it is not stored", s.picked.value!!.failed)
        served[leapsPath("2026-11-30")] = 200 to SAMPLE.obj("uw")!!.toString()
        s.pick("2026-11-30")
        assertEquals("2026-11-30", s.picked.value!!.session!!.date)
        served.remove(leapsPath("2026-11-30"))
        s.read()
        assertEquals("The rows stay when a later read fails", "2026-11-30" to "HTTP 503", s.picked.value!!.let { it.session!!.date to it.failed })
        s.pick("2026-11-01")
        assertEquals("Another day keeps the rows before it", "2026-11-30", s.picked.value!!.session!!.date)
        s.pick("2026-12-22")
        assertNull(s.picked.value)
    }
}
