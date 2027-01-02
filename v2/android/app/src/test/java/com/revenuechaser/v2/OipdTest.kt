package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.ui.FilterState
import com.revenuechaser.v2.ui.OIPD_BOARD
import com.revenuechaser.v2.ui.OIPD_FIRST
import com.revenuechaser.v2.ui.OipdAnswer
import com.revenuechaser.v2.ui.OipdExpiry
import com.revenuechaser.v2.ui.OipdFan
import com.revenuechaser.v2.ui.OipdPlace
import com.revenuechaser.v2.ui.OipdState
import com.revenuechaser.v2.ui.OipdUiState
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.oipdAbout
import com.revenuechaser.v2.ui.oipdAway
import com.revenuechaser.v2.ui.oipdCharts
import com.revenuechaser.v2.ui.oipdExpects
import com.revenuechaser.v2.ui.oipdFanChart
import com.revenuechaser.v2.ui.oipdFigures
import com.revenuechaser.v2.ui.oipdFitLine
import com.revenuechaser.v2.ui.oipdGreeks
import com.revenuechaser.v2.ui.oipdOdds
import com.revenuechaser.v2.ui.oipdPath
import com.revenuechaser.v2.ui.oipdQuantiles
import com.revenuechaser.v2.ui.oipdSkewRows
import com.revenuechaser.v2.ui.oipdTab
import com.revenuechaser.v2.ui.oipdTiles
import com.revenuechaser.v2.ui.oipdTitle
import com.revenuechaser.v2.ui.oipdUnreliable
import com.revenuechaser.v2.ui.oipdVisible
import com.revenuechaser.v2.ui.parseOipd
import com.revenuechaser.v2.ui.placesOf
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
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
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.time.LocalDate
import java.util.concurrent.CountDownLatch

/** The web's invented names, written by `module_oipd/tests/`: ALDR fitted, CASK too thin, BRIO without a quote, DUNE without a chain. */
private val SAMPLE: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/oipd/oipd.sample.json").readText()).jsonObject }
private fun body(key: String) = SAMPLE.obj(key)!!.toString()
fun oipdAnswer(key: String) = parseOipd(body(key).encodeToByteArray())

/** The figures below are what `v2/web/src/oipd/data.ts` prints for the same names; `v1.test.ts` holds that file to v1's own script. */
class OipdTest {
    private val aldr = oipdAnswer("aldr")
    private val first = aldr.expiries[0]
    private val flagged = aldr.expiries[2]
    private val day = LocalDate.of(2026, 12, 23)
    private fun figures(e: OipdExpiry) = oipdFigures(e, aldr.spot).map { listOf(it.label, it.value, it.line, it.tone) }

    @Test fun theEightFiguresOfAnExpiryAreV1s() {
        assertEquals("31 Dec · 9d", oipdTab(first))
        assertEquals("2026-12-31 · 9 days · forward 103.53 · 16 strikes", oipdTitle(first))
        assertEquals(
            listOf(
                listOf("Median", "103.35", "50th percentile", "accent"), listOf("9 in 10 outcomes", "93 – 115", "5–95% band", "zero"),
                listOf("Ends lower", "50.4%", "below 103.42", "zero"), listOf("Ends higher", "49.6%", "above 103.42", "zero"),
                listOf("Up 10% or more", "6.4%", "from the share price", "pos"), listOf("Down 10% or more", "5.1%", "from the share price", "neg"),
                listOf("Implied volatility", "40.3%", "at the forward", "zero"), listOf("Fit check (g-min)", "0.077", "butterfly ok", "pos"),
            ),
            figures(first),
        )
    }

    @Test fun aFlaggedExpiryLosesItsColoursAndSaysWhy() {
        assertEquals(listOf("zero", "zero", "zero", "zero", "zero", "zero", "zero", "neg"), figures(flagged).map { it[3] })
        assertEquals(listOf("Fit check (g-min)", "-3.684", "density clipped 118.24%", "neg"), figures(flagged).last())
        assertEquals("density clipped 118.24%: statistics unreliable", oipdUnreliable(flagged))
        assertNull(oipdUnreliable(first))
    }

    private fun tiles(d: OipdAnswer, at: Int = 0) = oipdTiles(d, d.expiries[at]).map { listOf(it.label, it.value) + it.lines }

    /** The words are the web's (`OipdScreen.test.tsx`), for the same invented name. */
    @Test fun theMoveOfTheExpiryPickedAndTheVolatilityOfTheNameStandAboveTheCharts() {
        assertEquals("Options price a move of about ±4.3% by 31 Dec 2026, from $98.97 to $107.87.", oipdExpects(aldr, first))
        val volatility = listOf(listOf("IV30", "38.6%", "close of 22 Dec 2026"), listOf("IV rank", "41", "close of 22 Dec 2026"), listOf("IV30 less realized", "+4.7 pts", "close of 22 Dec 2026"))
        assertEquals(listOf(listOf("Expected move", "±4.3%", "by 31 Dec 2026 · close of 22 Dec 2026")) + volatility, tiles(aldr))
        assertEquals("No expected move by 21 May 2027: no two quotes at the money.", oipdExpects(aldr, flagged))
        assertEquals(listOf(listOf("Expected move", "—", "no two quotes at the money")) + volatility, tiles(aldr, 2))
        assertEquals("Fitted: 4 expiries of 274 contracts, up to 365 days ahead · r = 4.13% · DGS10 21 Dec 2026", oipdFitLine(aldr))
        assertEquals(
            listOf(
                "2026-12-31" to listOf("31 Dec 2026", "41.8%", "39.7%", "+2.1"), "2027-03-20" to listOf("20 Mar 2027", "35.2%", "31.1%", "+4.1"),
                "2027-05-21" to listOf("21 May 2027", "—", "—", "—"), "2027-07-15" to listOf("15 Jul 2027", "33.8%", "34.2%", "-0.4"),
            ),
            oipdSkewRows(aldr),
        )
    }

    @Test fun aStoreThatCouldNotBeReadIsNoMissingQuoteAndAnOlderAnswerKeepsItsBoxes() {
        fun with(options: String?) = JsonObject(SAMPLE.obj("aldr")!!.let { o -> if (options == null) o - "options" - "skew" else o + ("options" to Json.parseToJsonElement(options)) })
            .let { parseOipd(it.toString().encodeToByteArray()) }
        val unread = with("""{"words":"gone","unread":["move","volatility"],"moves":[{"date":"2026-12-31","move":null,"low":null,"high":null}],"iv30":{"value":null,"as_of":null}}""")
        assertNull(oipdExpects(unread, unread.expiries[0]))
        assertEquals(listOf(listOf("Expected move", "—", "could not be read"), listOf("IV30", "—", "could not be read")), tiles(unread).take(2))
        val half = with("""{"words":"gone","unread":["volatility"],"moves":[{"date":"2026-12-31","move":null,"low":null,"high":null}],"iv30":{"value":null,"as_of":null}}""")
        assertEquals("No expected move by 31 Dec 2026: no two quotes at the money.", oipdExpects(half, half.expiries[0]))
        assertEquals(listOf(listOf("Expected move", "—", "no two quotes at the money"), listOf("IV30", "—", "could not be read")), tiles(half).take(2))
        val old = with(null)
        assertEquals(listOf("Ticker", "Share price", "Expiries fitted", "Horizon (days)"), tiles(old).map { it[0] })
        assertNull(oipdExpects(old, old.expiries[0]))
        assertNull("The boxes say it", oipdFitLine(old))
        assertTrue(oipdSkewRows(old).isEmpty())
    }

    @Test fun theQuantilesAndTheGreeksAreV1s() {
        assertEquals(
            listOf("5%" to "93.02", "10%" to "95.25", "25%" to "99.04", "50% (median)" to "103.35", "75%" to "107.82", "90%" to "112.02", "95%" to "114.64", "Forward" to "103.53", "Mean (RND)" to "103.53"),
            oipdQuantiles(first),
        )
        assertEquals(listOf("IV (ATM)" to "40.3%", "Delta (call)" to "0.512", "Gamma" to "0.0609", "Vega /1%" to "0.0648", "Theta /day" to "-0.1446"), oipdGreeks(first))
        assertNull("v1 says so instead", oipdGreeks(OipdExpiry(JsonObject(emptyMap()))))
    }

    @Test fun theOddsOfATypedPriceFollowTheCurveAndItsEnds() {
        val e = aldr.expiries[1]
        assertEquals("Below 100: 41.9% · above 100: 58.1%", oipdOdds(e, " 100 "))
        assertEquals("Below 1: under 0.5% · above 1: over 99.5%", oipdOdds(e, "1"))
        assertEquals("Below 9999: over 99.4% · above 9999: under 0.6%", oipdOdds(e, "9999"))
        assertEquals("A comma is a decimal point on some keyboards", oipdOdds(e, "103.42"), oipdOdds(e, "103,42"))
        for (typed in listOf("", "abc", "NaN")) assertEquals("Enter a price to read the implied odds.", oipdOdds(e, typed))
    }

    @Test fun theFanLeavesTheFlaggedExpiryOutAndNamesItsRanges() {
        val fan = oipdFanChart(aldr.fan!!, aldr.spot)!!
        assertEquals(listOf("9d", "88d", "205d"), fan.labels)
        assertEquals(listOf("5–95%", "25–75%"), fan.bands.map { it.name })
        assertEquals(listOf("median", "spot"), fan.series.map { it.first })
        assertTrue(fan.series[1].second.all { it == 103.42 })
        assertTrue(fan.method, "At 205 days the median is 103.36 and nine in ten outcomes lie between 68.59 and 151.57." in fan.method)
        assertTrue("An expiry stands at its day, not at an equal step", placesOf(fan, 1000f).let { it[1] - it[0] < it[2] - it[1] })
    }

    @Test fun theSmileJoinsItsCurveAndDrawsTheQuotesAsPoints() {
        val (density, cumulative, smile) = oipdCharts(first)
        assertEquals(listOf("Risk-neutral distribution", "Cumulative probability", "SVI volatility smile"), listOf(density.title, cumulative.title, smile.title))
        assertEquals(density.labels, cumulative.labels)
        assertTrue(density.method, "Half of it lies between 99.04 and 107.82." in density.method)
        assertEquals(setOf("Market IV"), smile.points)
        assertTrue(smile.joined)
        val market = smile.series.first { it.first == "Market IV" }.second
        assertEquals(first.market.size, market.count { it != null })
        assertEquals("In percent", first.market[0].second * 100, market.first { it != null }!!, 1e-9)
        assertEquals(smile.across!!.at, smile.across!!.at!!.sorted())
    }

    @Test fun aCurveIsDashedPastTheQuotedStrikesAndTheExpirySaysWhichEndLiesThere() {
        assertNull(first.pastQuotes)
        assertEquals("The 5% point lies below the lowest quoted strike used (76): an estimate of the curve, not something the quotes say.", flagged.pastQuotes)
        for ((panel, whole) in oipdCharts(flagged).take(2).zip(listOf(flagged.pdf, flagged.cdf))) {
            val (inside, outside) = panel.series.map { it.second }
            assertEquals("${panel.name} past the quotes", panel.series[1].first)
            assertEquals(setOf(panel.series[1].first), panel.dashed)
            assertEquals(flagged.prices.map { it in 76.0..132.0 }, inside.map { it != null })
            assertEquals("Both parts together are the whole curve", whole, inside.zip(outside) { a, b -> a ?: b })
            assertEquals("They meet at each end of the quotes", 2, inside.zip(outside).count { (a, b) -> a != null && b != null })
            assertTrue(panel.method, panel.method.endsWith("Dashed: outside the quoted strikes used, 76 to 132, where the curve is an estimate."))
        }
        // An answer kept from an older server has no strikes: one whole line, as before.
        val old = OipdExpiry(Json.parseToJsonElement("""{"curve":{"S":[90,100,110],"pdf":[0.1,0.3,0.1],"cdf":[0.1,0.5,0.9]}}""").jsonObject)
        assertEquals(listOf(1, 1), oipdCharts(old).map { it.series.size })
        assertNull(old.pastQuotes)
    }

    @Test fun theExpiryMapKeepsV1sLeadersTintsAndTotals() {
        assertEquals(listOf("Gamma", "Vega", "Vanna"), aldr.measures.map { it.label })
        val gamma = aldr.measures[0]
        assertEquals("31 Dec" to 9, gamma.expiries[0])
        val (strike, cells) = gamma.rows.first { it.second[0].lead }
        assertEquals("106" to listOf("+478K", 4), strike to listOf(cells[0].text, cells[0].step))
        assertEquals("+1.68M", gamma.totals[0])
        assertEquals("20 of 51 strikes shown, 97% of the exposure · 6 of 6 expiries, 100% of open interest", gamma.shown)
        assertEquals(listOf("Largest leader", "$106", "31 Dec, +478K"), gamma.tiles[0].let { listOf(it.label, it.value) + it.lines })
    }

    @Test fun aNameThatCannotBeFittedGivesV1sReasonAndKeepsItsMap() {
        val thin = oipdAnswer("thin")
        assertTrue(thin.error!!.startsWith("No expiry could be fitted for CASK."))
        assertTrue(thin.expiries.isEmpty() && thin.measures.isNotEmpty())
        val none = oipdAnswer("nochain")
        assertEquals("No stored chain for DUNE yet: the nightly options build stores it after the close.", none.error)
        assertEquals("—", none.sharePrice)
        assertTrue(none.measures.isEmpty())
        val refused = runCatching { parseOipd("""{"ok":false,"message":"The store is locked."}""".encodeToByteArray()) }
        assertEquals("The store is locked", refused.exceptionOrNull()!!.message)
    }

    @Test fun theNamesWithNoFittableExpiryComeLastAndSaySo() {
        assertEquals(listOf("ALDR", "BRIO", "DUNE", "SPY", "CASK", "ECHO"), aldr.names.map { it.ticker })
        assertEquals("Cask Foods · no fittable expiry", oipdAbout(aldr, aldr.names[4]))
        assertEquals("Alder Systems", oipdAbout(aldr, aldr.names[0]))
        fun left(f: FilterState = FilterState(), q: String = "") = oipdVisible(aldr, f, q, day).first.map { it.ticker }
        assertEquals(listOf("BRIO"), left(q = "brio"))
        assertEquals(listOf("BRIO", "CASK"), left(FilterState(index = "Russell 2000")))
    }

    @Test fun aSavedViewIsTheWebsAndKeepsWhatThisAppDoesNotKnow() {
        val ui = OipdUiState().apply { ticker = "ALDR"; query = "sys"; place = OipdPlace("map", "vega"); filters = FilterState(index = "S&P 500") }
        val view = ui.capture()
        assertEquals(setOf("filters", "query", "focal", "tab", "measure"), view.keys)
        assertEquals(listOf("map", "vega", "ALDR", "sys"), listOf("tab", "measure", "focal", "query").map { (view[it] as JsonPrimitive).content })
        val later = JsonObject(view + ("later" to JsonPrimitive(1)))
        val other = OipdUiState().apply { expiry = "2026-12-31"; show(later) }
        assertEquals(later, other.capture())
        assertNull("Another name's expiry is not this one's", other.expiry)
        assertEquals("S&P 500", other.filters.index)
        other.show(null)
        assertEquals(listOf(OIPD_FIRST, OipdPlace(), ""), listOf(other.ticker, other.place, other.query))
        other.show(JsonObject(mapOf("focal" to JsonPrimitive("../x"))))
        assertEquals("Only a ticker goes into the address", OIPD_FIRST, other.ticker)
    }

    @Test fun aViewsNameOpensOnlyWhenItIsListed() {
        fun view(name: String) = JsonObject(mapOf("focal" to JsonPrimitive(name)))
        val ui = OipdUiState().apply { pick("ALDR"); listed(aldr.names) }
        ui.show(view("BRIO"))
        assertEquals("Not before the names are looked at", "ALDR", ui.ticker)
        ui.listed(aldr.names)
        assertEquals("BRIO" to null, ui.ticker to ui.away)
        ui.show(view("ZZZZ"))
        ui.listed(aldr.names)
        assertEquals("The open name stays", "BRIO" to "ZZZZ", ui.ticker to ui.away)
        assertTrue(oipdAway("ZZZZ", aldr).startsWith("ZZZZ is not on the option list"))
        assertEquals("CASK is hidden by your filters.", oipdAway("CASK", aldr))
        ui.pick("ALDR")
        assertNull("The words are for one pick", ui.away)
    }

    /** The server turns a number that is none into null (`module_oipd/v2_split.py`). */
    @Test fun aHoleInAnAnswerIsAGapAndNeverAFault() {
        val e = OipdExpiry(Json.parseToJsonElement("""{"date":"2027-01-15","curve":{"S":[90,null,100,110,120],"pdf":[0.1,0.2,null,0.3],"cdf":[0.1,0.2,null,0.7]},"smile":{"k_mkt":[null,0.1],"iv_mkt":[0.3,null]}}""").jsonObject)
        assertEquals(listOf(90.0, 100.0, 110.0, 120.0), e.prices)
        assertEquals("Between the points that are there", "Below 100: 40.0% · above 100: 60.0%", oipdOdds(e, "100"))
        assertEquals("Below 200: over 70.0% · above 200: under 30.0%", oipdOdds(e, "200"))
        assertEquals("The curve's own ends are on it", "Below 90: 10.0% · above 90: 90.0%", oipdOdds(e, "90"))
        assertEquals("Below 110: 70.0% · above 110: 30.0%", oipdOdds(e, "110"))
        assertEquals(listOf(0.1, null, 0.3, null), oipdCharts(e)[0].values)
        assertTrue(figures(e).all { it[1].startsWith("—") })
        assertEquals("—", oipdOdds(OipdExpiry(JsonObject(emptyMap())), "100"))
        assertNull(oipdFanChart(OipdFan(Json.parseToJsonElement("""{"dte":[null],"quantiles":{"0.50":[1]}}""").jsonObject), 1.0))
    }

    // ── the reads ──

    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()
    private val served = mutableMapOf<String, Pair<Int, String>>()
    private val asked = mutableListOf<String>()
    private var hold: CountDownLatch? = null
    /** So many reads of a name are answered before [hold] holds the next. */
    private var passed = 0

    @Before fun start() {
        served[oipdPath("ALDR")] = 200 to body("aldr")
        served[oipdPath("BRIO")] = 200 to body("noquote")
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.path!!.removePrefix("/")
                synchronized(asked) { asked += path }
                if (synchronized(asked) { asked.count { it == path } } > passed && "ALDR" in path) hold?.await()
                val (code, body) = served[path] ?: (503 to "{}")
                return MockResponse().setResponseCode(code).setBody(body)
            }
        }
        server.start()
    }

    @After fun stop() {
        hold?.countDown()
        server.shutdown()
    }

    private fun state(files: File = tmp.newFolder()) = Door(server.url("/"), vpnUp = { true }).let { OipdState(it, Repository(FileStore(files), it)) }

    @Test fun refreshFitsAnewAndAFailureKeepsTheNumbers() = runTest {
        val s = state()
        s.open("ALDR")
        assertEquals("ALDR" to false, s.read.value!!.let { it.answer!!.ticker to it.reading })
        served[oipdPath("ALDR")] = 503 to """{"ok":false,"message":"The store is locked by the builder.","remedy":"Try again in a minute."}"""
        s.open("ALDR", again = true)
        assertEquals("api/v1/proxy/api/oipd/v2?ticker=ALDR&refresh=1", asked[1])
        val after = s.read.value!!
        assertEquals(Problem.ServerDown, after.snapshot!!.problem)
        assertEquals("The store is locked by the builder. Try again in a minute", after.reason)
        assertNotNull("The numbers of the same name stay", after.answer)
    }

    @Test fun anotherNamesCopyIsNeverShownForThisOne() = runTest {
        val files = tmp.newFolder()
        state(files).open("ALDR")
        val s = state(files)
        s.open("DUNE") // not served: the phone only holds ALDR
        assertNull(s.read.value!!.answer)
        assertEquals(false, s.read.value!!.reading)
        assertEquals("The list of names is the same in every answer", 6, s.names.value!!.names.size)
        served[oipdPath("ALDR")] = 503 to "{}"
        s.open("ALDR")
        assertEquals("Its own copy is", "ALDR", s.read.value!!.answer!!.ticker)
    }

    @Test fun aLateAnswerOfTheNameBeforeIsDropped() = runTest {
        hold = CountDownLatch(1)
        val s = state()
        val late = async { s.open("ALDR") }
        testScheduler.runCurrent()
        assertEquals("ALDR", s.read.value!!.ticker)
        s.open("BRIO")
        hold!!.countDown()
        late.await()
        assertEquals("BRIO" to "BRIO", s.read.value!!.let { it.ticker to it.answer!!.ticker })
    }

    @Test fun aLateReasonOfTheNameBeforeIsDroppedToo() = runTest {
        served[oipdPath("ALDR")] = 503 to """{"ok":false,"message":"The store is locked by the builder."}"""
        hold = CountDownLatch(1)
        passed = 1 // the read is refused, and the question why is still open
        val s = state()
        val late = async { s.open("ALDR") }
        testScheduler.runCurrent()
        withContext(Dispatchers.IO) { kotlinx.coroutines.withTimeout(10_000) { while (synchronized(asked) { asked.size } < 2) kotlinx.coroutines.delay(5) } }
        s.open("BRIO")
        hold!!.countDown()
        late.await()
        assertEquals("BRIO" to "BRIO", s.read.value!!.let { it.ticker to it.answer!!.ticker })
    }

    @Test fun aListThatCouldNotBeReadLeavesTheNamesToPickFrom() = runTest {
        served[oipdPath("BRIO")] = 200 to JsonObject(SAMPLE.obj("noquote")!! + ("universe" to JsonNull)).toString()
        val s = state()
        s.open("ALDR")
        s.open("BRIO")
        assertEquals("BRIO", s.read.value!!.answer!!.ticker)
        assertEquals(6, s.names.value!!.names.size)
    }
}
