package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.ui.BacktestState
import com.revenuechaser.v2.ui.DESTS
import com.revenuechaser.v2.ui.Dest
import com.revenuechaser.v2.ui.arr
import com.revenuechaser.v2.ui.backtestPath
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.parseBacktest
import com.revenuechaser.v2.ui.parseBacktestResult
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.double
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
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import kotlin.math.log2

/** The web's invented runs. */
private val SAMPLE: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/backtest/backtest.sample.json").readText()).jsonObject }
private fun text(key: String) = SAMPLE.obj(key)!!.toString()
fun backtestAnswer() = parseBacktest(text("board").encodeToByteArray())
fun backtestResult(key: String) = parseBacktestResult(text(key).encodeToByteArray())

class BacktestTest {
    private val board = backtestAnswer()
    private val held = backtestResult("held")
    private val few = backtestResult("few")

    @Test fun everyTryStandsWithItsWordAndOneThatCouldNotBeJudgedHasNoFigure() {
        assertEquals(5, board.tries.size)
        assertEquals("Held up in the practice years" to "pos", board.tries[0].let { it.word to it.tone })
        val none = board.tries.single { it.word == "Not testable" }
        assertNull(none.gap)
        assertNull(none.t)
        assertNull(few.chart)
        assertNull(few.summary)
        assertTrue(few.numbers.isEmpty() && few.counts.isNotEmpty())
    }

    @Test fun theChartDrawsDoublingsAndSaysTheNumberItself() {
        val chart = held.chart!!
        assertTrue(chart.doubling)
        assertEquals(228, chart.labels.size)
        assertEquals(listOf("This rule after costs", "The whole list"), chart.series.map { it.first })
        val last = SAMPLE.obj("held")!!.obj("chart")!!.arr("rule").last().jsonPrimitive.double
        assertEquals(log2(last), chart.values.last()!!, 1e-9)
        // The said number is the one the web writes behind the name.
        val names = SAMPLE.obj("held")!!.obj("chart")!!["names"].toString()
        chart.series.forEach { (name, values) ->
            val said = chart.saidAt(name, values, null)
            assertTrue("$name, $said is not in $names", "$name, $said" in names)
        }
    }

    @Test fun theBoardStandsInTheMenu() =
        assertTrue("Backtest" in DESTS.filterIsInstance<Dest.Group>().first { it.label == "More" }.boards.filter { it.native }.map { it.name })

    // ── the reads ──

    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()
    private val served = mutableMapOf<String, Pair<Int, String>>()

    @Before fun start() {
        served[backtestPath()] = 200 to text("board")
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val (code, body) = served[request.path!!.removePrefix("/")] ?: (503 to "{}")
                return MockResponse().setResponseCode(code).setBody(body)
            }
        }
        server.start()
    }

    @After fun stop() = server.shutdown()

    @Test fun aPressedRuleIsReadAndAFailureKeepsWhatWasRead() = runTest {
        val s = Door(server.url("/"), vpnUp = { true }).let { BacktestState(it, Repository(FileStore(tmp.newFolder()), it)) }
        s.read()
        assertEquals(5, s.board.parsed.value!!.tries.size)
        assertNull(s.opened.value)
        val key = held.head.key
        served[backtestPath(key)] = 404 to """{"ok":false,"error":"No such run."}"""
        s.open(key)
        assertEquals("No such run" to null, s.opened.value!!.let { it.failed to it.result })
        served[backtestPath(key)] = 200 to text("held")
        s.open(key)
        assertEquals(key to null, s.opened.value!!.let { it.result!!.head.key to it.failed })
        served.clear()
        s.read()
        assertEquals(key to "HTTP 503", s.opened.value!!.let { it.result!!.head.key to it.failed })
        s.open(null)
        assertNull(s.opened.value)
    }
}
