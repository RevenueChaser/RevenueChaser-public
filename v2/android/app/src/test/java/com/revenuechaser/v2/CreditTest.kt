package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.ui.CREDIT_DEBTS_PATH
import com.revenuechaser.v2.ui.CreditState
import com.revenuechaser.v2.ui.CreditUiState
import com.revenuechaser.v2.ui.DESTS
import com.revenuechaser.v2.ui.Dest
import com.revenuechaser.v2.ui.creditPath
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.parseCredit
import com.revenuechaser.v2.ui.parseCreditDebts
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

/** The web's invented weeks. */
private val SAMPLE: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/credit/credit.sample.json").readText()).jsonObject }
private fun text(key: String) = SAMPLE.obj(key)!!.toString()
fun creditReport(key: String) = parseCredit(text(key).encodeToByteArray())
fun creditDebts() = parseCreditDebts(text("debts").encodeToByteArray())

class CreditTest {
    private val report = creditReport("report")
    private val debts = creditDebts()

    @Test fun everyWeekStandsInItsLevelAndAClosedLevelShowsTheFourUpToTheShownOne() {
        assertEquals(12, report.levels.size)
        assertTrue(report.levels.all { it.cells.size == report.trendWeeks.size })
        assertEquals(listOf(8, 9, 10, 11), report.near)
        assertNull(report.levels[2].cells[4])
        assertEquals("not shown" to true, report.levels[3].cells[11]!!.let { it.value to it.bad })
        // Another week is shown: the four end there.
        assertEquals(listOf(6, 7, 8, 9), creditReport("older").near)
        assertEquals(emptyList<Int>(), creditReport("none").near)
    }

    @Test fun aRefusedValueSaysWhyAndAnEmptySectionToo() {
        val refused = report.sections[0].rows[2]
        assertEquals("not shown: snippet not on page 2" to true, refused.cell.value to refused.cell.bad)
        assertEquals("This section is not in the reading.", report.sections.last().empty)
        val none = creditReport("none")
        assertTrue(none.late)
        assertEquals("No report has been read yet.", none.age)
    }

    @Test fun aSkippedReportSaysWhyAndWhenItIsTriedAgain() {
        assertEquals(4, report.skipped.size)
        assertEquals("3 reports not shown. A reading pass is started by hand and reads up to 4 reports.", report.skipped[0])
        assertTrue(report.skipped.drop(1).all { "next try" in it })
        assertEquals("Every report is read: no line", emptyList<String>(), creditReport("none").skipped)
    }

    @Test fun theBarsStandOnEachOtherAndTheEndsSayTheirTotal() {
        val chart = debts.ai.chart!!
        assertEquals(listOf("Q1 2030 · $2.00B", "Q2 2031 · $8.40B"), chart.across!!.ticks)
        assertEquals(listOf("Data center", "Ex-miner", "Campus", "GPU cloud"), chart.series.map { it.first })
        // Each part ends where those under it and its own value end; the top one is the whole.
        assertEquals(listOf(3.0e9, 3.8e9, 5.2e9, 8.4e9), chart.drawn.map { it.last()!! })
        assertEquals(1.5e9, chart.drawn[2].first()!!, 0.0)
        assertEquals("$3.2B" to "$0", chart.saidAt("GPU cloud", chart.series[3].second, 5) to chart.saidAt("Campus", chart.series[2].second, 0))
    }

    @Test fun aHolderKeepsEveryFigureAndTheNoteUnderIt() {
        val alpha = debts.ai.rows[0]
        assertEquals("Alpha Compute" to "GPU cloud", alpha.name to alpha.beside)
        assertEquals("Gamma campus · Data center", debts.ai.rows[1].beside)
        assertEquals(listOf("$3.20B", "$2.40B", "$800M", "412", "9.00%"), alpha.figures.map { it.value })
        assertEquals("+23%" to "pos", alpha.figures[0].let { it.note to it.tone })
        assertEquals(25 to 30, debts.own.open to debts.own.rows.size)
        val part = debts.own.rows[2]
        assertEquals("amber", part.figures[1].tone)
        assertEquals("its filing shows debt, but no total we can trust", part.why)
        assertEquals("212 days apart · above the total", debts.own.rows[4].figures[2].note)
        assertTrue(debts.ai.source!!.last().contains("CC BY 4.0"))
    }

    @Test fun aSavedViewKeepsTheOpenFoldsAsTheWebDoes() {
        val ui = CreditUiState().apply { flip("companies"); flip("help"); flip("help") }
        assertEquals("""{"folds":["companies"]}""", ui.capture().toString())
        ui.show(JsonObject(ui.capture() + ("later" to JsonPrimitive(1))))
        assertEquals("What this app does not know of a view is kept", JsonPrimitive(1), ui.capture()["later"])
        ui.show(null)
        assertEquals(emptySet<String>(), ui.folds)
    }

    @Test fun theBoardStandsInTheMenu() =
        assertTrue("Credit Report" in DESTS.filterIsInstance<Dest.Group>().first { it.label == "More" }.boards.filter { it.native }.map { it.name })

    // ── the reads ──

    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()
    private val served = mutableMapOf<String, Pair<Int, String>>()
    private val asked = java.util.concurrent.CopyOnWriteArrayList<String>()

    @Before fun start() {
        served[creditPath()] = 200 to text("report")
        served[CREDIT_DEBTS_PATH] = 200 to text("debts")
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                asked += "${request.method} ${request.path!!.removePrefix("/")}"
                val (code, body) = served[request.path!!.removePrefix("/")] ?: (503 to "{}")
                return MockResponse().setResponseCode(code).setBody(body)
            }
        }
        server.start()
    }

    @After fun stop() = server.shutdown()

    @Test fun anotherWeekIsReadWhenPickedWithoutTheDebtsAndAFailureSaysSo() = runTest {
        val s = Door(server.url("/"), vpnUp = { true }).let { CreditState(it, Repository(FileStore(tmp.newFolder()), it)) }
        s.read()
        assertEquals("2031-08-29", s.board.parsed.value!!.shown)
        assertEquals(30, s.debts.parsed.value!!.own.rows.size)
        assertEquals(setOf("GET ${creditPath()}", "GET $CREDIT_DEBTS_PATH"), asked.toSet())
        asked.clear()
        val week = "2031-08-15"
        served[creditPath(week)] = 503 to """{"ok":false,"message":"The store is locked by the builder.","remedy":"Try again in a minute."}"""
        s.pick(week)
        assertEquals("The store is locked by the builder. Try again in a minute", s.picked.value!!.failed)
        served[creditPath(week)] = 200 to text("report")
        s.pick(week)
        assertEquals("The newest one is not the week that was asked for", "it is not stored", s.picked.value!!.failed)
        served[creditPath(week)] = 200 to text("older")
        s.pick(week)
        assertEquals(week to null, s.picked.value!!.let { it.report!!.shown to it.failed })
        assertEquals(List(3) { "GET ${creditPath(week)}" }, asked.toList())
        // A read that fails keeps what was read, and says so.
        served.clear()
        s.read()
        assertEquals(week, s.picked.value!!.report!!.shown)
        assertEquals("HTTP 503", s.picked.value!!.failed)
        assertEquals(30, s.debts.parsed.value!!.own.rows.size)
        assertTrue(s.debts.snapshot.value!!.problem != null)
        s.pick("2031-08-29")
        assertNull(s.picked.value)
    }
}
