package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.ui.OIPD_ODDS_PATH
import com.revenuechaser.v2.ui.OipdOddsState
import com.revenuechaser.v2.ui.OipdPlace
import com.revenuechaser.v2.ui.OipdUiState
import com.revenuechaser.v2.ui.oipdOddsRows
import com.revenuechaser.v2.ui.parseOipdOdds
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Test
import java.io.File

/** The web's invented contracts, in the words of `module_oipd/odds.py`. */
private val SAMPLE: String by lazy { File("../../web/src/oipd/odds.sample.json").readText() }
fun oipdOddsAnswer() = parseOipdOdds(SAMPLE)

/** The "Fed & CPI" view of Implied Probability (#1819). */
class OipdOddsTest {
    private val server = MockWebServer()
    private fun state() = OipdOddsState(Door(server.url("/"), vpnUp = { true }))
    private fun answer(code: Int, body: String) = server.enqueue(MockResponse().setResponseCode(code).setBody(body))

    @Before fun start() = server.start()
    @After fun stop() = server.shutdown()

    @Test fun everyBlockAndEveryColumnIsThere() {
        val d = oipdOddsAnswer()
        assertEquals(listOf("Fed decision", "Fed decision", "CPI, 12 months", "Core CPI, 12 months"), d.blocks.map { it.title.substringBefore(" · ") })
        val cut = oipdOddsRows(d, d.blocks[0])[1]
        assertEquals(listOf("Cut by 25 points", "12%"), listOf(cut.label, cut.value))
        assertEquals("Bid 11¢ · Ask 13¢ · 7 days ago 11%\nVolume 222,000 · Open interest 111,000", cut.note)
        assertEquals("Even odds between 2.4% and 2.5%", d.blocks[2].line)
    }

    @Test fun aFailedReadSaysWhyAndKeepsTheNumbers() = runTest {
        val s = state()
        answer(503, """{"ok":false,"message":"The store is locked by the builder.","remedy":"Try again in a minute."}""")
        s.open()
        assertEquals("The store is locked by the builder. Try again in a minute", s.read.value!!.failed)
        assertNull(s.read.value!!.answer)
        answer(200, SAMPLE)
        s.open()
        assertEquals(null to false, s.read.value!!.let { it.failed to it.reading })
        answer(502, "<html>")
        s.open()
        assertEquals("HTTP 502", s.read.value!!.failed)
        assertNotNull(s.read.value!!.answer)
        assertEquals("/$OIPD_ODDS_PATH", server.takeRequest().path)
    }

    @Test fun anotherLoginIsRefusedAndKeepsNoNumbers() = runTest {
        val s = state()
        answer(200, SAMPLE)
        s.open()
        // the board's own refusal, then the door's, which says it in "detail"
        for ((key, why) in listOf("error" to "This view opens with its owner's login only", "detail" to "login required: no Tailscale-User-Login")) {
            answer(403, """{"$key":"$why."}""")
            s.open()
            assertEquals(why to true, s.read.value!!.let { it.failed to it.refused })
            assertNull(s.read.value!!.answer)
        }
    }

    @Test fun theViewIsKeptInASavedView() {
        val view = OipdUiState().apply { place = OipdPlace("odds") }.capture()
        assertEquals("odds", (view["tab"] as JsonPrimitive).content)
        assertEquals("odds", OipdUiState().apply { show(view) }.place.tab)
        assertEquals("prob", OipdUiState().apply { show(JsonObject(mapOf("tab" to JsonPrimitive("later")))) }.place.tab)
    }
}
