package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.QuoteHub
import com.revenuechaser.v2.repo.TAILNET_OFF
import com.revenuechaser.v2.repo.pollDaily
import com.revenuechaser.v2.repo.pollStored
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.runTest
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.IOException
import java.net.UnknownHostException
import java.util.concurrent.CopyOnWriteArrayList

/** The pollers stop asking while the tailnet is off, and go on by themselves when it is back (#1766). */
class QuotePollTest {
    private val asked = CopyOnWriteArrayList<String>()
    /** What the door does with a request: throws, or the body it answers. */
    @Volatile private var answer: () -> String = { throw IOException("no route") }
    @Volatile private var code = 200
    private var vpn = true
    /** How often the phone was asked for its VPN. */
    private var looks = 0

    private val door = Door(
        "https://door.test/".toHttpUrl(),
        vpnUp = { looks++; vpn },
        http = OkHttpClient.Builder().addInterceptor { chain ->
            asked += chain.request().url.toString()
            Response.Builder().request(chain.request()).protocol(Protocol.HTTP_1_1).code(code).message("OK").body(answer().toResponseBody()).build()
        }.build(),
    )

    @Before @After fun emptyHub() = QuoteHub.reset()

    /** Lets the pollers run (the clock is the test's own) until [done]. */
    private suspend fun until(done: () -> Boolean) {
        while (!done()) delay(1_000L)
    }

    @Test fun `without a VPN one failed poll is the last until it is back`() = runTest {
        vpn = false
        val poll = launch { QuoteHub.poll(door, list = "mine", board = null, metered = { false }) }
        QuoteHub.reached.first { it }
        assertEquals(TAILNET_OFF, QuoteHub.feed.value.state)
        until { looks >= 30 }
        assertEquals(1, asked.size)
        answer = { """{"seq":7,"feed":{"state":"live","lines_used":"1"},"quotes":{}}""" }
        vpn = true
        QuoteHub.feed.first { it.state == "live" }
        assertTrue(asked[1], "since=0&" in asked[1])   // everything again, or a 204 would leave the line standing
        poll.cancel()
    }

    @Test fun `with a VPN a dead door is asked again, and is not called Tailscale`() = runTest {
        val poll = launch { QuoteHub.poll(door, list = "mine", board = null, metered = { false }) }
        until { asked.size >= 3 }
        assertEquals("down" to "door unreachable", QuoteHub.feed.value.let { it.state to it.lastError })
        // Another VPN is on, but the tailnet's own names are not known.
        answer = { throw UnknownHostException("door.test") }
        QuoteHub.feed.first { it.state == TAILNET_OFF }
        poll.cancel()
    }

    @Test fun `a ticker's bars wait for the VPN too`() = runTest {
        vpn = false
        val heard = CopyOnWriteArrayList<String>()
        val poll = launch { pollStored(door, "bars", "ALDR", 5_000L, { false }) { heard += it; 1.0 } }
        until { looks >= 30 }
        assertEquals(1, asked.size)
        answer = { "bars" }
        vpn = true
        until { heard.isNotEmpty() }
        assertEquals("bars", heard.first())
        poll.cancel()
    }

    @Test fun `the daily candles are read once, and again when the VPN is back`() = runTest {
        val heard = CopyOnWriteArrayList<String>()
        var failed = 0
        vpn = false
        val poll = launch { pollDaily(door, "BRK.B", "&tf=1440&ind=ema:20", { heard += "refused $it" }, { failed += 1 }) { heard += it; true } }
        until { looks >= 30 }
        assertEquals(1, asked.size)
        assertEquals(1, failed)
        answer = { "candles" }
        vpn = true
        until { heard.isNotEmpty() }
        poll.cancel()
        assertEquals("https://door.test/api/v1/proxy/api/live/v2/daily?ticker=BRK.B&tf=1440&ind=ema:20", asked.first())
        assertEquals(listOf("candles"), heard.toList())
        assertEquals(1, failed)
    }

    @Test fun `a refused daily choice says why, and a broken answer is a fault`() = runTest {
        val refused = CopyOnWriteArrayList<String>()
        var failed = 0
        code = 400
        answer = { """{"ok":false,"error":"bad ticker"}""" }
        val poll = launch { pollDaily(door, "A", "", { refused += it }, { failed += 1 }) { true } }
        until { refused.isNotEmpty() }
        poll.cancel()
        assertEquals("bad ticker", refused.first())
        assertEquals(0, failed)
        code = 502
        val again = launch { pollDaily(door, "A", "", { refused += it }, { failed += 1 }) { true } }
        until { failed > 0 }
        again.cancel()
        assertEquals(1, refused.size)
    }

    @Test fun `a chart is asked for with its choice, and says why the door does not take it`() = runTest {
        val heard = CopyOnWriteArrayList<String>()
        val refused = CopyOnWriteArrayList<String>()
        code = 400
        answer = { """{"detail":"ema:1: length is 2 to 400"}""" }
        val poll = launch { pollStored(door, "bars", "ALDR", 5_000L, { false }, "&tf=5&ind=ema:1", { refused += it }) { heard += it; 1.0 } }
        until { refused.isNotEmpty() }
        poll.cancel()
        assertEquals("https://door.test/api/v1/bars/ALDR?since=0&tf=5&ind=ema:1", asked.first())
        assertEquals("ema:1: length is 2 to 400", refused.first())
        assertTrue(heard.isEmpty())
    }
}
