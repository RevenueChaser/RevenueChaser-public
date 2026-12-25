package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.PrivateLane
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.ui.PF_LARGEST
import com.revenuechaser.v2.ui.PfRow
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.parsePortfolio
import com.revenuechaser.v2.ui.pfChart
import com.revenuechaser.v2.ui.pfFooter
import com.revenuechaser.v2.ui.pfGroups
import com.revenuechaser.v2.ui.pfMoney
import com.revenuechaser.v2.ui.pfRow
import com.revenuechaser.v2.ui.pfShare
import com.revenuechaser.v2.ui.pfTiles
import com.revenuechaser.v2.ui.portfolioPath
import kotlinx.coroutines.joinAll
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.runTest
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
import org.junit.Test
import java.io.File
import java.time.Instant
import java.util.concurrent.TimeUnit

/** The web's own invented report: no account, holding or amount in it is anybody's. */
val PORTFOLIO_SAMPLE: ByteArray by lazy { File("../../web/src/portfolio/portfolio.sample.json").readBytes() }

/** Portfolio parity with `v2/web/src/portfolio/` (#1818): the figures are those of the web's `PortfolioScreen.test.tsx`. */
class PortfolioTest {
    private val now = Instant.parse("2026-12-24T09:20:00Z").toEpochMilli()
    private val report = parsePortfolio(PORTFOLIO_SAMPLE).report!!
    private val server = MockWebServer()

    @Before fun start() = server.start()
    @After fun stop() = server.shutdown()

    private fun row(title: String): PfRow = pfGroups(report, PF_LARGEST).flatMap { g -> g.mapIndexed { i, p -> pfRow(report, p, i > 0, now) } }.first { it.title == title }
    private fun PfRow.said() = figures.map { it.text + (it.note?.let { note -> " / $note" } ?: "") }

    @Test fun `the five figures, each with what it is compared to`() {
        assertEquals(
            listOf(
                "Account value: €147,272 / +€1,956 since 22 Dec, deposits included", "Cash: €15,120 / 10.3% of the account", "Unrealised profit / loss: +€22,873 / +18.2% on its cost",
                "Largest position: 23.0% / NVDA", "Next option expiry: 22 days / NVDA 200 Call · 15 Jan 2027",
            ),
            pfTiles(report, now).map { "${it.label}: ${it.value} / ${it.lines.joinToString()}" },
        )
        assertEquals("IBKR Flex report · as of 23 Dec · 1d ago · read 08:55", pfFooter(report, now))
        assertEquals("IBKR Flex report · as of 23 Dec · 2d ago · read 24 Dec 08:55", pfFooter(report, now + 86_400_000))
    }

    @Test fun `the largest first, an option under its share, a short where its size puts it`() {
        val groups = pfGroups(report, PF_LARGEST).map { g -> g.mapIndexed { i, p -> pfRow(report, p, i > 0, now).title } }
        assertEquals(
            listOf(
                listOf("NVDA", "200 Call · 15 Jan 2027"), listOf("VOO"), listOf("MSFT"), listOf("BRK-B"), listOf("ASML HOLDING NV"), listOf("SPX 6,400 Put · 19 Mar 2027"),
                listOf("US TREASURY 4 1/4 11/15/34"), listOf("TSLA"),
            ),
            groups,
        )
        assertEquals(listOf("200 / +20 since Tue 22 Dec", "$121.30", "$188.40", "+$13,420 / +55.3%", "24 Feb 2027"), row("NVDA").said())
        assertEquals("NVIDIA Corporation · Technology", row("NVDA").about)
        assertEquals("On Fundamentals, Swing Potential, Asymmetric Growth", row("NVDA").boards)
        assertEquals("Option · 22 days left", row("200 Call · 15 Jan 2027").about)
        assertEquals(listOf("€10,865", "7.4%"), row("ASML HOLDING NV").let { listOf(it.value, it.share) })
        assertEquals(listOf("-$6,180", "-3.8%"), row("TSLA").let { listOf(it.value, it.share) })
        assertEquals("neg", row("BRK-B").figures.first { it.label == "Profit / loss" }.tone)
    }

    @Test fun `another order keeps an option with its share, and a missing value sinks either way`() {
        fun first(sort: Sort) = pfGroups(report, sort).map { it[0].called }
        assertEquals(listOf("NVDA", "ASML HOLDING NV"), pfGroups(report, Sort("pnl_share", true)).take(2).map { g -> g[0].ticker ?: g[0].name })
        assertEquals("SPX", first(Sort("pnl_share", false))[0])
        for (desc in listOf(true, false)) assertNull(pfGroups(report, Sort("next_report", desc)).last()[0].nextReport)
    }

    @Test fun `two dollars in one report are told apart`() {
        assertEquals("$", report.symbol("USD"))
        val two = parsePortfolio(PORTFOLIO_SAMPLE.decodeToString().replaceFirst(Regex("\"currency\":\\s*\"EUR\""), "\"currency\":\"CAD\"").toByteArray()).report!!
        assertEquals(listOf("US$", "C$", "€", "CHF "), listOf("USD", "CAD", "EUR", "CHF").map(two::symbol))
    }

    @Test fun `a zero has no sign and a missing value is a dash`() {
        assertEquals(listOf("€0", "-€1", "+€1", "—"), listOf(-0.4, -0.5, 0.5, null).map { pfMoney(it, "€", signed = true) })
        assertEquals(listOf("0.0%", "-0.1%", "—"), listOf(-0.0004, -0.0005, null).map { pfShare(it, signed = true) })
    }

    @Test fun `a half is rounded as it is written, as on the web`() {
        assertEquals("$121.31", pfMoney(121.305, "$", 2))
        assertEquals("€1,234.57", pfMoney(1234.565, "€", 2))
    }

    @Test fun `the range counts back from the newest day`() {
        val month = pfChart(report, "1M", now)!!
        assertEquals("23 Dec", month.labels.last())
        assertTrue(month.across!!.at!!.let { it.last() - it.first() } in 25.0..30.0)
        assertEquals("Account value, €", month.title)
        assertTrue(pfChart(report, "1Y", now)!!.method.endsWith("+€54,376 since 6 Jan."))
    }

    @Test fun `without a report there is a sentence and no figure`() {
        val none = parsePortfolio("""{"ok":true,"state":"no_key","message":"Waiting for the IBKR key.","warnings":[],"accounts":[]}""".toByteArray())
        assertNull(none.report)
        assertEquals("Waiting for the IBKR key.", none.message)
    }

    // ── what is kept: nothing ──

    private fun lane() = PrivateLane(Door(server.url("/"), vpnUp = { true }), ::parsePortfolio) { now }

    @Test fun `a read leaves no byte beside what is on screen, and asks for no copy to compare with`() = runTest {
        val lane = lane()
        repeat(2) { server.enqueue(MockResponse().setBody(PORTFOLIO_SAMPLE.decodeToString()).setHeader("Cache-Control", "no-store").setHeader("ETag", "\"never\"")) }
        repeat(2) { lane.run(portfolioPath(0)) }
        assertNotNull(lane.parsed.value)
        assertNull(lane.snapshot.value!!.body)
        assertEquals(now, lane.snapshot.value!!.savedAtMs)
        repeat(2) { server.takeRequest().let { assertNull(it.getHeader("If-None-Match")); assertEquals("/api/v1/proxy/api/portfolio/v2", it.path) } }
    }

    /** The lane has no way to a file: neither it nor its board's code names the store the other boards are kept in. */
    @Test fun `no code of the board reaches the phone's disk`() {
        val code = listOf("repo/PrivateLane.kt", "ui/Portfolio.kt", "ui/PortfolioScreen.kt").map { File("src/main/java/com/revenuechaser/v2/$it").readText().replace(Regex("/\\*[\\s\\S]*?\\*/"), "") }
        for (word in listOf("FileStore", "Repository", "java.io", "SharedPreferences", "rememberSaveable", "android.util.Log")) assertFalse(word, code.any { word in it })
        val app = File("src/main/java/com/revenuechaser/v2/MainActivity.kt").readText()
        assertTrue("val portfolio = PrivateLane(" in app)
        assertTrue("addFlags(WindowManager.LayoutParams.FLAG_SECURE)" in app)
    }

    @Test fun `another login gets the refusal, and a failed read keeps the figures and quotes nothing`() = runTest {
        val refused = lane()
        server.enqueue(MockResponse().setResponseCode(403).setBody("""{"ok":false,"error":"This board opens with its owner's login only."}"""))
        refused.run(portfolioPath(0))
        assertNull(refused.parsed.value)
        assertEquals("This board opens with its owner's login only." to Problem.Refused, refused.snapshot.value!!.let { it.said to it.problem })

        val lane = lane()
        server.enqueue(MockResponse().setBody(PORTFOLIO_SAMPLE.decodeToString()))
        lane.run(portfolioPath(0))
        server.enqueue(MockResponse().setBody("""{"ok":true,"state":"ok","value":789"""))
        lane.run(portfolioPath(1))
        assertNotNull(lane.parsed.value)
        assertEquals(Problem.Unreadable, lane.snapshot.value!!.problem)
        assertFalse("789" in lane.snapshot.value!!.detail!!)
        assertEquals(now, lane.snapshot.value!!.savedAtMs)
        // The login lost its right: the figures go.
        server.enqueue(MockResponse().setResponseCode(403).setBody("{}"))
        lane.run(portfolioPath(0))
        assertNull(lane.parsed.value)
    }

    @Test fun `of two reads at once the account asked for last is shown`() = runTest {
        val lane = lane()
        fun of(account: Int) = PORTFOLIO_SAMPLE.decodeToString().replaceFirst("\"account\":0", "\"account\":$account")
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest) =
                if (request.path!!.endsWith("account=1")) MockResponse().setBody(of(1)) else MockResponse().setBody(of(0)).setHeadersDelay(400, TimeUnit.MILLISECONDS)
        }
        val slow = launch { lane.run(portfolioPath(0)) }
        val quick = launch { lane.run(portfolioPath(1)) }
        listOf(slow, quick).joinAll()
        assertEquals(1, lane.parsed.value!!.report!!.account)
        assertFalse(lane.refreshing.value)
    }
}
