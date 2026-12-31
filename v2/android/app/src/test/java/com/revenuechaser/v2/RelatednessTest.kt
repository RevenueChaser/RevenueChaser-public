package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.RefreshState
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.ui.Choice
import com.revenuechaser.v2.ui.DESTS
import com.revenuechaser.v2.ui.Dest
import com.revenuechaser.v2.ui.FilterState
import com.revenuechaser.v2.ui.Mc
import com.revenuechaser.v2.ui.REL_BOARD
import com.revenuechaser.v2.ui.REL_RULES
import com.revenuechaser.v2.ui.RelHeadPart
import com.revenuechaser.v2.ui.RelPeer
import com.revenuechaser.v2.ui.RelPeers
import com.revenuechaser.v2.ui.RelRun
import com.revenuechaser.v2.ui.RelState
import com.revenuechaser.v2.ui.RelUiState
import com.revenuechaser.v2.ui.applyScreenerView
import com.revenuechaser.v2.ui.findNames
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.parseRel
import com.revenuechaser.v2.ui.parseRelHead
import com.revenuechaser.v2.ui.parseRelPeers
import com.revenuechaser.v2.ui.relClassLine
import com.revenuechaser.v2.ui.relFigures
import com.revenuechaser.v2.ui.relFocal
import com.revenuechaser.v2.ui.relHeadNote
import com.revenuechaser.v2.ui.relMarks
import com.revenuechaser.v2.ui.relMoreText
import com.revenuechaser.v2.ui.relMoves
import com.revenuechaser.v2.ui.relPartPath
import com.revenuechaser.v2.ui.relPass
import com.revenuechaser.v2.ui.relPicks
import com.revenuechaser.v2.ui.relViewState
import com.revenuechaser.v2.ui.str
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.time.LocalDate

/** The web's invented Relatedness run; `v1` is what v1's own page printed for it. */
val REL_SAMPLE: JsonObject by lazy {
    Json.parseToJsonElement(File("../../web/src/relatedness/relatedness.sample.json").readText()).jsonObject
}

private fun envelope(data: JsonElement, runId: String) = JsonObject(
    mapOf("run_id" to JsonPrimitive(runId), "data_asof" to JsonPrimitive("2026-12-20T21:20:05Z"), "data" to data),
).toString()

fun relEnvelope(runId: String = "run-1") = envelope(REL_SAMPLE.obj("data")!!, runId)
fun relHeadBody(runId: String = "run-1") = envelope(REL_SAMPLE.obj("head")!!, runId)
/** Every company's part, as the door names it. */
fun relParts(runId: String = "run-1"): Map<String, String> =
    REL_SAMPLE.obj("parts")!!.entries.associate { (key, part) -> "api/v1/boards/$REL_BOARD/part/$key" to envelope(part, runId) }

fun relRun(): RelRun = parseRel(relEnvelope().encodeToByteArray())!!
fun relHead(): RelHeadPart = parseRelHead(relHeadBody().encodeToByteArray())!!
fun relPeers(run: RelRun, ticker: String): RelPeers =
    RelPeers(run, ticker, relParts()[relPartPath(ticker, run.shards)]?.let { parseRelPeers(it, ticker).second }.orEmpty())

private fun strings(e: JsonElement?) = (e as JsonArray).map { (it as JsonPrimitive).content }

/** Relatedness on the phone (its plan, PR C): the words and figures of v1's page. */
class RelatednessTest {
    private val run = relRun()
    private val head = relHead().head!!
    private val now = LocalDate.parse("2026-12-23")
    private fun marks(ticker: String) = relMarks(run.byTicker[ticker], head.writer, run.allStale)
    private fun visible(f: FilterState, q: String = "") = run.rows.filter(relPass(f, q, now)).map { it.ticker }

    /** A company's rows in v1's words, from the phone's own figures. */
    private fun said(peers: List<RelPeer>) = peers.map { p ->
        val figures = relFigures(p).toMap()
        val moves = relMoves(p, head.beyondH)
        val (beyond, days) = moves.partition { it.first.startsWith("beyond") }
        listOfNotNull(
            p.ticker, "— ${p.name}", *marks(p.ticker).toTypedArray(),
            "${figures["Score"]} · p${figures["Percentile"]!!.removeSuffix(".0")}${figures["Shared"]?.let { " · $it shared" } ?: ""}",
            if (moves.isEmpty()) null
            else "move  ${days.joinToString("   ") { "${it.first} ${it.second}" }}${beyond.joinToString("") { "     beyond SPY ${it.second} (${head.beyondH}d)" }}",
        ) + p.shared
    }

    @Test fun theOpenRowsAndThenAllOfThemSayWhatV1Says() {
        val v1 = REL_SAMPLE.obj("v1")!!
        val peers = relPeers(run, "ALDR").list!!
        val open = said(peers.take(head.visiblePeers)).toMutableList()
        open[9] = open[9] + relMoreText(peers.size, 10)
        assertEquals((v1.obj("first")!!["body"] as JsonArray).map(::strings), open)
        assertEquals((v1.obj("all")!!["body"] as JsonArray).map(::strings), said(peers))
    }

    @Test fun eachCompanyHasItsTitleItsBadgesItsLineAndItsPeers() {
        for ((ticker, snap) in REL_SAMPLE.obj("v1")!!.obj("focals")!!) {
            val n = run.byTicker.getValue(ticker)
            assertEquals(strings((snap as JsonObject)["title"]), listOf("Most related to $ticker", "— ${n.row.name}") + marks(ticker))
            assertEquals(snap.str("line"), relClassLine(n))
            assertEquals((snap["body"] as JsonArray).map(::strings), said(relPeers(run, ticker).list!!).ifEmpty { listOf(listOf("No peers.")) })
        }
    }

    @Test fun findsThePartOfACompanyAsTheJobNamesIt() {
        for ((ticker, key) in REL_SAMPLE.obj("keys")!!)
            assertEquals("api/v1/boards/$REL_BOARD/part/${(key as JsonPrimitive).content}", relPartPath(ticker, 512))
    }

    @Test fun givesTheSparseRowsBackWhole() {
        val brio = run.byTicker.getValue("BRIO")
        assertEquals(listOf("S&P 500", "Russell 1000"), brio.row.index)
        assertEquals(listOf("Financial Services", "Credit Services", "402020", "40202010"), brio.row.gics)
        assertEquals("studio/reader-2", brio.writer)
        assertTrue(brio.stale)
        assertEquals("desk/writer-1", run.byTicker.getValue("DUNE").writer)
        assertNull(run.byTicker.getValue("MOSS").row.marketCap)
    }

    @Test fun staleOnEveryCompanyIsSaidOnce() {
        val n = run.byTicker.getValue("BRIO")
        assertFalse(run.allStale)
        assertEquals(listOf("stale"), relMarks(n, head.writer, allStale = false))
        assertEquals(emptyList<String>(), relMarks(n, head.writer, allStale = true))
        assertTrue(RelRun("r", null, listOf(n, n), null, 512, emptyList()).allStale)
    }

    @Test fun theFiltersNarrowTheCompaniesAndAThemeDoesNothing() {
        // The counts are the web's (`RelatednessScreen.test.tsx`).
        assertEquals(13, visible(FilterState(theme = Choice("t1", "Chips", 1))).size)
        assertEquals(8, visible(FilterState(index = "Russell 2000")).size)
        assertEquals(2, visible(FilterState(mc = Mc(b = setOf("small")))).size)
        assertEquals(7, visible(FilterState(gics = Choice("Technology", "Technology", 1))).size)
        assertEquals(1, visible(FilterState(earn = "1")).size)
        assertEquals(listOf("DUNE"), visible(FilterState(), "dune"))
        assertEquals(listOf("BRIO"), visible(FilterState(gics = Choice("Financial Services", "Financial Services", 1))))
    }

    @Test fun aHiddenCompanyGivesWayToTheFirstThatPasses() {
        assertEquals("ALDR", relFocal(run.rows, null))
        assertEquals("MOSS", relFocal(run.rows, "MOSS"))
        assertEquals("BRIO", relFocal(run.rows.filter { it.ticker == "BRIO" }, "MOSS"))
        assertNull(relFocal(emptyList(), "MOSS"))
        val none = relPass(FilterState(), "zzz", now)
        assertEquals(listOf("No matches", "1 more match but are hidden by your filters"), findNames(run.rows, none, "aldr").second)
    }

    /** #3053: one row per company; its other share class finds it. */
    @Test fun aSearchForAnotherShareClassFindsTheCompany() {
        val brk = parseRel("""{"run_id":"r","data":{"companies":[{"ticker":"BRK-A","name":"Berkshire Hathaway","also":["BRK-B"]}]}}""".encodeToByteArray())!!
        assertEquals(listOf(1, 1, 0), listOf("brk-b", "hathaway", "BRK-C").map { q -> brk.rows.count(relPass(FilterState(), q, now)) })
        fun typed(q: String) = relPicks(brk.rows, brk.rows, { true }, q).first.map { it.ticker }
        assertEquals("The box on the board", listOf(listOf("BRK-A"), listOf("BRK-A"), emptyList()), listOf("brk-b", "k-b", "brk-c").map(::typed))
        val two = parseRel("""{"run_id":"r","data":{"companies":[{"ticker":"ALDR","name":"Alder Systems"},{"ticker":"BRK-A","name":"Berkshire Hathaway","also":["BRK-B"]}]}}""".encodeToByteArray())!!
        assertEquals("Opened from the other class's page", "BRK-A", relFocal(two.rows, "BRK-B"))
        assertTrue("The line under the name still names it", relClassLine(brk.names.single()).contains("also BRK-B"))
    }

    private val twoClasses = parseRel("""{"run_id":"r","data":{"companies":[{"ticker":"BRK-A","name":"Berkshire Hathaway","also":["BRK-B"]},{"ticker":"BRK-B","name":"Berkshire Hathaway"}]}}""".encodeToByteArray())!!.rows

    @Test fun theSearchPutsTheClassWithItsOwnRowFirst() =
        assertEquals(listOf("BRK-B", "BRK-A"), relPicks(twoClasses, twoClasses, { true }, "brk-b").first.map { it.ticker })

    @Test fun aClassWithItsOwnRowOpensThatRow() = assertEquals("BRK-B", relFocal(twoClasses, "BRK-B"))

    @Test fun saysWhyTheTotalsAreNotThere() {
        val stored = "The totals of this run are not stored. Press Refresh to write them."
        assertNull(relHeadNote(run, relHead(), "run-1", null))
        assertNull("still on its way", relHeadNote(run, null, null, null))
        assertEquals(stored, relHeadNote(run, null, "run-1", Problem.NoEnvelope))
        assertEquals(stored, relHeadNote(run, parseRelHead("""{"run_id":"run-1","data":{"tiles":[]}}""".encodeToByteArray()), "run-1", null))
        assertEquals("The totals of this run did not load.", relHeadNote(run, RelHeadPart("run-0", head), "run-1", Problem.ServerDown))
    }

    @Test fun aSavedViewGoesBothWays() {
        val f = FilterState(gics = Choice("Technology", "Technology", 1))
        val saved = relViewState(f, "grid", "ALDR", true)
        assertEquals(setOf("filters", "query", "focal", "allPeers", "sort"), saved.keys)
        assertEquals("ALDR", saved.str("focal"))
        val back = applyScreenerView(saved, REL_RULES)
        assertEquals("grid", back.query)
        assertEquals(f.gics, back.filters.gics)
    }

    @Test fun aViewOpensAsItWasSavedAndGivesTheWebsSortBack() {
        val sort = Json.parseToJsonElement("""{"key":"d5","direction":"asc"}""")
        val theme = Choice("t1", "Chips", 1)
        val saved = relViewState(FilterState(theme = theme), "grid", "BRIO", true, sort)
        val ui = RelUiState().apply { opened("ALDR"); show(saved) }
        assertEquals("BRIO" to "BRIO", ui.picked to ui.allFor)
        ui.opened("BRIO")
        assertEquals(saved, ui.capture())
        ui.show(relViewState(FilterState(), "", null, true))
        assertEquals("a view without a company leaves the open one", "BRIO" to "BRIO", ui.picked to ui.allFor)
        ui.show(null)
        assertNull(ui.picked)
        assertNull(ui.allFor)
        assertEquals("", ui.query)
    }

    @Test fun theCompanyThatTookAHiddenOnesPlaceStaysAndANewOneOpensShort() {
        val ui = RelUiState().apply { picked = "MOSS"; allFor = "MOSS"; opened("MOSS") }
        ui.opened(relFocal(run.rows.filter { it.ticker == "BRIO" }, ui.picked))
        assertEquals("BRIO", relFocal(run.rows, ui.picked))
        ui.opened("MOSS")
        assertNull(ui.allFor)
        ui.opened(null)
        assertEquals("an empty list keeps the company for later", "MOSS", ui.picked)
    }

    @Test fun beforeAnythingIsTypedTheFirstNamesAreListed() {
        val all = relPass(FilterState(), "", now)
        val (names, foot) = relPicks(run.rows, run.rows, all, " ")
        assertEquals(run.rows.take(8), names)
        assertEquals(listOf("Showing 8 of 13 — type to narrow"), foot)
        assertEquals(run.rows.take(2) to emptyList<String>(), relPicks(run.rows, run.rows.take(2), all, ""))
        assertEquals("BRIO", relPicks(run.rows, run.rows, all, "brio").first.first().ticker)
    }

    @Test fun aPeerWithoutANameOrTwiceIsOneRow() {
        val body = """{"run_id":"r","data":{"tickers":{"A":{"peers":[{"score":1},{"peer":"B","score":0.5},{"peer":"B","score":0.4}]}}}}"""
        assertEquals(listOf("B"), parseRelPeers(body, "A").second.map { it.ticker })
    }

    @Test fun theBoardIsInMoreAfterCoMovement() {
        val more = DESTS.filterIsInstance<Dest.Group>().first { it.label == "More" }.boards.map { it.name }
        assertEquals(more.indexOf("Co-movement") + 1, more.indexOf("Relatedness"))
    }
}

/** The reads against a door that answers like the server. */
class RelatednessStateTest {
    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()
    /** What each address serves now; absent is a 404, an empty text a 502. */
    private val served = mutableMapOf<String, String>()
    private var onRun: () -> Unit = {}
    private val asked = mutableListOf<String>()

    private fun serve(runId: String) {
        served[BOARD] = relEnvelope(runId)
        served["$BOARD/part/rel-head"] = relHeadBody(runId)
        served += relParts(runId)
    }

    @Before fun start() {
        serve("run-1")
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse = synchronized(asked) {
                val path = request.path!!.removePrefix("/")
                asked += "${request.method} $path"
                val body = served[path]
                when {
                    request.method == "POST" -> MockResponse().setResponseCode(202).setBody("""{"ok":true,"job_id":"j1"}""")
                    "api/job/" in path -> MockResponse().setBody("""{"ok":true,"job":{"status":"done"}}""").also { onRun() }
                    body == null -> MockResponse().setResponseCode(404).setBody("{}")
                    body.isEmpty() -> MockResponse().setResponseCode(502)
                    else -> MockResponse().setBody(body)
                }
            }
        }
        server.start()
    }

    @After fun stop() = server.shutdown()

    private fun state(): RelState {
        val door = Door(server.url("/"), vpnUp = { true })
        return RelState(door, Repository(FileStore(tmp.newFolder()), door), pollMs = 1)
    }
    private fun boards() = asked.count { it == "GET $BOARD" }
    private fun RelState.list() = peers.value?.list?.map { it.ticker }

    @Test fun readsTheBoardItsTotalsAndTheOpenCompany() = runTest {
        val s = state().apply { read(); open("BRIO") }
        assertEquals(listOf("ALDR", "JUNO"), s.list())
        assertEquals("run-1", s.head.parsed.value!!.runId)
        assertEquals("run-1", s.headAsked.value)
        val before = s.peers.value
        s.read()
        assertSame("the same run keeps what is on screen", before, s.peers.value)
    }

    @Test fun aCompanyWithoutAPartHasNoPeers() = runTest {
        served.remove(ALDR)
        assertEquals(emptyList<String>(), state().apply { read(); open("ALDR") }.list())
    }

    @Test fun peersOfANewerRunBringThatRunIn() = runTest {
        val s = state().apply { read() }
        serve("run-2")
        s.open("ALDR")
        assertEquals("run-2", s.board.parsed.value!!.runId)
        assertSame(s.board.parsed.value, s.peers.value!!.run)
        assertEquals(12, s.list()!!.size)
    }

    @Test fun peersOfAnotherRunAreNotDrawnUntilTryAgainFindsThatRun() = runTest {
        served[ALDR] = relParts("run-2").getValue(ALDR)
        val s = state().apply { read(); open("ALDR") }
        assertNull(s.list())
        assertEquals("the board is read again once", 2, boards())
        serve("run-2")
        s.again()
        assertEquals(12, s.list()!!.size)
    }

    @Test fun peersThatDidNotLoadCanBeAskedForAgain() = runTest {
        served[ALDR] = ""
        val s = state().apply { read(); open("ALDR") }
        assertEquals("ALDR", s.peers.value!!.ticker)
        assertNull(s.list())
        assertEquals(1, boards())
        served += relParts()
        s.again()
        assertEquals(12, s.list()!!.size)
    }

    @Test fun refreshAsksOnlyForTheStoreOnlyRun() = runTest {
        val s = state().apply { read(); open("ALDR") }
        onRun = { serve("run-2") }
        s.press()
        assertEquals(listOf("POST api/v1/proxy/run/module_relatedness/refresh"), asked.filter { it.startsWith("POST") })
        assertEquals(RefreshState.Idle, s.refresh.value)
        assertEquals("run-2", s.peers.value!!.run.runId)
    }

    private companion object {
        const val BOARD = "api/v1/boards/module_relatedness"
        val ALDR = relPartPath("ALDR", 512)
    }
}
