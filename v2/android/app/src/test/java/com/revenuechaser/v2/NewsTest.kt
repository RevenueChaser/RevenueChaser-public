package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.JOB_PATH
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.ui.Headline
import com.revenuechaser.v2.ui.NEWS_ASK_PATH
import com.revenuechaser.v2.ui.NEWS_NAMES_PATH
import com.revenuechaser.v2.ui.NEWS_PATH
import com.revenuechaser.v2.ui.NewsCall
import com.revenuechaser.v2.ui.NewsPlace
import com.revenuechaser.v2.ui.NewsState
import com.revenuechaser.v2.ui.NewsUiState
import com.revenuechaser.v2.ui.StoredNews
import com.revenuechaser.v2.ui.newsAdded
import com.revenuechaser.v2.ui.newsCallPath
import com.revenuechaser.v2.ui.newsClock
import com.revenuechaser.v2.ui.newsDay
import com.revenuechaser.v2.ui.newsGroups
import com.revenuechaser.v2.ui.newsPolled
import com.revenuechaser.v2.ui.newsSincePath
import com.revenuechaser.v2.ui.newsStockPath
import com.revenuechaser.v2.ui.newsTicker
import com.revenuechaser.v2.ui.newsWhyNot
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.objects
import com.revenuechaser.v2.ui.parseNews
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

/** The web's invented week, written by `module_news/tests/news_rows.py`: Wednesday 10 March 2027, 13:00 in Amsterdam. */
private val SAMPLE: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/news/news.sample.json").readText()).jsonObject }
private val BOARD get() = SAMPLE.obj("board")!!
fun newsAnswer() = parseNews(BOARD.toString().encodeToByteArray())
fun newsStored(ticker: String) = StoredNews(SAMPLE.obj("stock")!!.obj(ticker)!!)
fun newsCall(ticker: String) = SAMPLE.obj("call")!!.obj(ticker)?.let(::NewsCall)

/** The words and the order below are the web's (`NewsScreen.test.tsx`); its `v1.test.ts` holds them to v1's own script. */
class NewsTest {
    private val d = newsAnswer()
    private val now = 1804680000.0
    private fun row(id: String, at: Int, lane: String = "market", group: String = "", runAt: Int? = at) = Headline(buildJsonObject {
        put("headline_id", id); put("published_at", at); put("lane", lane); put("group", group); put("headline", "New $id"); put("run_at", runAt?.let(::JsonPrimitive) ?: JsonNull)
    })

    @Test fun theWeekItsDaysAndWhatComesNext() {
        assertEquals(listOf("US · Calendar", "10 March 2027", "Wednesday · 2 releases and 0 FDA catalysts today", "Data updated at 12:57"), listOf(d.eyebrow, d.title, d.sub, d.updated))
        val cal = d.calendar
        assertEquals(listOf("Mon 8 1 0", "Tue 9 0 1", "Wed 10 2 0", "Thu 11 0 1", "Fri 12 1 0", "Sat 13 0 0", "Sun 14 0 0"), cal.week.map { "${it.weekday} ${it.number} ${it.econ} ${it.fda}" })
        val today = cal.releases.filter { it.day == cal.dayOr(null, d.today) }
        assertEquals(listOf("09:00 Fed ●○○ Sample governor speaks", "14:30 Data ●●● Made-up price index, Y/Y%"), today.map { "${it.time} ${it.kind} ${it.dots} ${it.name}" })
        assertEquals("Forecast" to "3.6%", today[1].first)
        assertTrue(today[0].past && today[1].highlight)
        assertEquals("A day that is no longer in the week gives way to today", "2027-03-10", cal.dayOr("2027-03-03", d.today))
        assertEquals("Made-up price index, Y/Y%" to "14:30", cal.next!!.let { it.second to it.third })
        assertEquals("Outcome: Approved", cal.catalysts[0].sub)
        assertNull(cal.catalysts[0].chip)
        assertEquals(listOf("Q2 2027", "no day yet"), cal.undated.single().let { listOf(it.time, it.chip) })
    }

    @Test fun theClockCountsAsV1s() {
        assertEquals("1:30:00", newsClock(d.calendar.next!!.first, now))
        assertEquals(listOf("0:31", "0:59", "1:00", "9:59", "59:59", "1:00:00", "25:01:01"), listOf(31, 59, 60, 599, 3599, 3600, 90_061).map { newsClock(1000.0 + it, 1000.0) })
        assertEquals(listOf("now", "now", "now"), listOf(1030.0, 1000.0, 900.0).map { newsClock(it, 1000.0) })
    }

    @Test fun earningsAndIposStandAsV1Groups() {
        val cal = d.calendar
        assertEquals(listOf("—", "1 name", "—", "2 names", "—"), cal.earnDays.map { it.count })
        assertEquals("CCCC CCCC Time not published", cal.earnDays[3].rows[1].let { "${it.ticker} ${it.company} ${it.at}" })
        assertEquals(3 to 11, cal.earnNames to cal.ipos)
        assertEquals(listOf("Expected · 10", "Priced, last 30 days · 1", "Filed, last 30 days · 1"), cal.ipoGroups.map { it.first })
        assertEquals("Two stand behind a press", 8, cal.ipoShown)
        assertEquals("2 Mar IPO Late Listing Ltd 9.00 $45M", cal.ipoGroups[0].second[0].let { "${it.time} ${it.kind} ${it.name} ${it.first.second} ${it.second.second}" })
        assertNull(cal.ipoEmpty)
    }

    @Test fun whatThePassesMissedIsSaidInASentenceAndTheErrorStandsApart() =
        assertEquals(listOf("Data incomplete. 2 of 10 Interactive Brokers calls failed. This board may be missing rows — the timer asks again within the hour." to "historicalNews: timeout"), d.missed)

    @Test fun aNewHeadlineTakesItsPlaceByTimeOnceAndTheListKeepsItsLength() {
        var rows = emptyList<Headline>()
        listOf(row("a", 10), row("b", 30), row("c", 20), row("b", 30), row("d", 5), row("e", 40), row("f", 20), row("g", 1)).forEach { rows = newsAdded(rows, listOf(it), 3) }
        assertEquals(listOf("e", "b", "f"), rows.map { it.id })
        var posts = emptyList<Headline>()
        (listOf(row("a", 10, "x", "AAAA"), row("b", 30, "x", "BBBB"), row("m", 99, "x")) + listOf(11, 12, 13).map { row("a$it", it, "x", "AAAA") }).forEach { posts = newsAdded(posts, listOf(it), 3) }
        assertEquals("Each stock has its own length; the posts of no stock are last", listOf("BBBB 1", "AAAA 3", "General 1"), newsGroups(posts).map { "${it.name} ${it.rows.size}" })
    }

    @Test fun aRowOfTheLiveTapeShowsAtOnceAndMovesNothingElse() {
        val none = d.copy(since = 5.0, lanes = d.lanes.mapValues { it.value.copy(freshAt = null, rows = emptyList()) })
        val peeked = row("a", 10, runAt = null)
        val one = newsPolled(none, listOf(peeked))
        assertEquals(listOf(1, null, 5.0), listOf(one.lane("market").rows.size, one.lane("market").freshAt, one.since))
        assertSame("The next poll with it changes nothing", one, newsPolled(one, listOf(peeked)))
        val stored = newsPolled(one, listOf(row("a", 10, runAt = 12)))
        assertEquals(listOf(1, 12.0, 12.0), listOf(stored.lane("market").rows.size, stored.lane("market").freshAt, stored.since))
        assertSame(d, newsPolled(d, emptyList()))
    }

    @Test fun aHeadlinesDotItsLinkAndItsCheck() {
        val (market, stocks, x) = listOf("market", "stocks", "x").map { d.lane(it).rows }
        assertEquals(listOf("positive", null), market.map { it.sentiment })
        assertEquals("Only a web address is a link", listOf(null, "https://example.com/m2"), market.map { it.url })
        assertEquals(listOf("AAAA", "BBBB"), stocks[0].tickers)
        assertEquals(listOf("AAAA", "BBBB", "General"), newsGroups(x).map { it.name })
        assertEquals("2 posts · news, option", newsGroups(x)[0].line)
        assertEquals("ok" to "UW confirmed", x.last().badge!!.let { it.of to it.word })
        assertNull("An X post has no dot", x[0].sentiment)
    }

    @Test fun theStoredHeadlinesOfOneStockInV1sWords() {
        val a = newsStored("AAAA")
        assertEquals("last 7 days · 3 headlines · asked at 11:00", a.meta)
        assertEquals(listOf("All 3", "Briefing 1", "Dow Jones 2"), a.sources.map { it.second })
        assertEquals(listOf("Today", "Yesterday", "6 March"), a.days("", now).map { it.first })
        assertEquals(listOf("s3"), a.days("Briefing", now).flatMap { it.second }.map { it.id })
        assertEquals(listOf("BBBB"), a.rows[0].others)
        assertNull(a.state)
        assertEquals("last 7 days · 1 headlines · not asked yet", newsStored("BBBB").meta)
        val c = newsStored("CCCC")
        assertEquals(true to "IBKR's historical news server is down, so no headline came back. The last stored headlines are below.", c.state)
        assertNull("A script is never a link", c.rows[0].url)
        assertEquals(true to "IBKR does not know this symbol.", newsStored("DDDD").state)
        assertEquals("Could not connect to the IBKR Gateway.", newsWhyNot("no session"))
        assertEquals("IBKR answered: HTTP 500", newsWhyNot("HTTP 500"))
        val empty = JsonObject(mapOf("ticker" to JsonPrimitive("EEEE"), "rows" to JsonArray(emptyList()), "ask" to JsonNull))
        assertEquals(false to "Not asked yet: press 'Get headlines'.", StoredNews(empty).state)
        assertEquals("Today", newsDay(now - 3600, now))
    }

    @Test fun theEarningsCallKeepsEachLineWithItsSource() {
        val call = newsCall("AAAA")!!
        assertEquals(listOf("Raised"), call.head.tags.map { it.text })
        val margin = call.sections[0].second[1]
        assertEquals("Margin Q1 “mid twenties”", margin.parts.joinToString(" ") { it.text })
        assertEquals(listOf("T3" to "margin in the mid twenties"), margin.cites.map { it.source to it.quote })
        assertEquals(2, call.notes.size)
        assertTrue(newsCall("CCCC")!!.notes.single().contains("which is waiting for its audit, so nothing is shown yet."))
        assertNull(newsCall("BBBB"))
    }

    @Test fun aSavedViewHoldsThePageAndTheTabAndKeepsTheRest() {
        val ui = NewsUiState()
        val view = JsonObject(mapOf("page" to JsonPrimitive("x"), "tab" to JsonPrimitive("ipo"), "later" to JsonPrimitive(1)))
        ui.show(view)
        assertEquals(NewsPlace("x", "ipo"), ui.place)
        assertEquals(view, ui.capture())
        ui.show(JsonObject(mapOf("page" to JsonPrimitive("a/b"))))
        assertEquals(NewsPlace(), ui.place)
        assertEquals("BRK.B", newsTicker(" brk.b "))
        assertNull(newsTicker("../x"))
        assertEquals("api/v1/proxy/api/news/headlines?since=1804679825.5", newsSincePath(1804679825.5))
    }

    // ── the reads ──

    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()
    /** Each path's answers in order; the last one stays. */
    private val served = mutableMapOf<String, MutableList<Pair<Int, String>>>()
    private val asked = mutableListOf<String>()
    private var clock = 0L
    private fun serve(path: String, vararg answers: Pair<Int, String>) { served[path] = answers.toMutableList() }
    private val locked = 503 to """{"ok":false,"message":"The store is locked by the builder.","remedy":"Try again in a minute."}"""

    @Before fun start() {
        serve(NEWS_PATH, 200 to BOARD.toString())
        for (t in listOf("AAAA", "BBBB")) {
            serve(newsStockPath(t), 200 to JsonObject(SAMPLE.obj("stock")!!.obj(t)!! + ("ok" to JsonPrimitive(true))).toString())
            serve(newsCallPath(t), 200 to buildJsonObject { put("ok", true); put("card", SAMPLE.obj("call")!!.obj(t) ?: JsonNull) }.toString())
        }
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse = synchronized(asked) {
                val path = request.path!!.removePrefix("/")
                asked += "${request.method} $path ${request.getHeader("X-RC-Panel") ?: ""} ${request.body.readUtf8()}".trim().replace(Regex(" +"), " ")
                val answers = served[path] ?: return MockResponse().setResponseCode(503).setBody("{}")
                val (code, body) = if (answers.size > 1) answers.removeAt(0) else answers[0]
                MockResponse().setResponseCode(code).setBody(body)
            }
        }
        server.start()
    }

    @After fun stop() = server.shutdown()

    private fun state(files: File = tmp.newFolder()) = Door(server.url("/"), vpnUp = { true }).let { NewsState(it, Repository(FileStore(files), it), { clock }, askPauseMs = 1) }

    @Test fun aPollBringsWhatIsNewerAndAFailedOneIsSaid() = runTest {
        val s = state()
        s.read()
        assertEquals("10 March 2027", s.answer.value!!.title)
        val fresh = JsonObject(BOARD.obj("lanes")!!.obj("market")!!.objects("rows")[0] + mapOf("headline_id" to JsonPrimitive("m9"), "published_at" to JsonPrimitive(now), "run_at" to JsonPrimitive(now)))
        serve(newsSincePath(d.since), 200 to buildJsonObject { put("ok", true); put("rows", JsonArray(listOf(fresh))) }.toString())
        s.poll()
        assertEquals("m9", s.answer.value!!.lane("market").rows[0].id)
        assertEquals("The next poll goes on from it", now, s.answer.value!!.since, 0.0)
        s.poll()
        assertEquals("HTTP 503", s.stopped.value)
        assertEquals("The page keeps what it has", 3, s.answer.value!!.lane("market").rows.size)
        serve(newsSincePath(now), 200 to """{"ok":true,"rows":[]}""")
        val questions = asked.size
        s.poll()
        assertEquals("With no answer the next question waits ten seconds", questions, asked.size)
        clock = 10_000
        s.poll()
        assertNull(s.stopped.value)
    }

    @Test fun pastTheReleaseTheBoardIsReadAgainByItselfAndAFailureWaitsAMinute() = runTest {
        val s = state()
        s.read()
        fun reads() = synchronized(asked) { asked.count { it == "GET $NEWS_PATH" } }
        clock = 5_400_999 // the release is 5,400 seconds after the answer
        s.poll()
        assertEquals(1, reads())
        clock = 5_401_000
        serve(NEWS_PATH, locked)
        s.poll()
        assertEquals("One read, and one for its reason", 3, reads())
        assertEquals("The store is locked by the builder. Try again in a minute", s.reason.value)
        assertEquals(Problem.ServerDown, s.snapshot.value!!.problem)
        assertEquals("10 March 2027", s.answer.value!!.title)
        clock += 59_999
        s.poll()
        assertEquals(3, reads())
        serve(NEWS_PATH, 200 to BOARD.toString())
        clock += 1
        s.poll()
        assertNull(s.reason.value)
        assertNull(s.snapshot.value!!.problem)
    }

    @Test fun theKeptCopyFillsAnEmptyPageWhenTheDoorIsShut() = runTest {
        val files = tmp.newFolder()
        state(files).read()
        serve(NEWS_PATH, 503 to "{}")
        val s = state(files)
        s.read()
        assertEquals("10 March 2027" to Problem.ServerDown, s.answer.value!!.title to s.snapshot.value!!.problem)
    }

    @Test fun aPickReadsWhatIsStoredAndAsksIbkrForNothing() = runTest {
        val s = state()
        s.pick("AAAA")
        assertEquals(3 to "Earnings call 2026Q4", s.stock.value!!.let { it.stored!!.rows.size to it.call!!.title })
        assertTrue(asked.none { it.startsWith("POST") })
        serve(newsStockPath("AAAA"), locked)
        s.pick("AAAA")
        assertEquals("Could not read the stored headlines (The store is locked by the builder. Try again in a minute).", s.stock.value!!.trouble)
        serve(NEWS_NAMES_PATH, 200 to """{"ok":true,"names":[]}""", 200 to """{"ok":true,"names":[{"ticker":"AAAA","name":"Example Corp"}]}""")
        s.readNames()
        assertTrue("No list of names: any symbol can be typed", s.names.value!!.unread)
        s.readNames()
        assertEquals("Example Corp", s.names.value!!.rows.single().name)
    }

    @Test fun anAskOfThisVeryStockByTheWebIsNotRepeated() = runTest {
        val s = state()
        s.pick("AAAA")
        val answer = SAMPLE.obj("stock")!!.obj("AAAA")!!
        serve(NEWS_ASK_PATH, 409 to """{"job_id":"webs"}""")
        serve(JOB_PATH + "webs", 200 to """{"job":{"status":"done"}}""")
        serve(newsStockPath("AAAA"), 200 to JsonObject(answer + mapOf("ok" to JsonPrimitive(true), "ask" to buildJsonObject { put("at", now) })).toString())
        s.ask("AAAA")
        assertEquals(1, asked.count { it.startsWith("POST") })
        assertEquals("last 7 days · 3 headlines · asked at 13:00", s.stock.value!!.stored!!.meta)
        assertNull(s.stock.value!!.trouble)
    }

    @Test fun anAnswerOfTheStockBeforeIsDropped() = runTest {
        val s = state()
        s.pick("AAAA")
        serve(NEWS_ASK_PATH, 200 to """{"job_id":"mine"}""")
        serve(JOB_PATH + "mine", 200 to """{"job":{"status":"error","error":"late"}}""")
        s.pick("BBBB")
        s.ask("AAAA")
        assertEquals("BBBB" to null, s.stock.value!!.let { it.ticker to it.trouble })
        assertEquals("Nothing is read for a stock that is not on screen", 1, asked.count { it == "GET ${newsStockPath("AAAA")}" })
    }

    @Test fun getHeadlinesAsksOnceAndABusyOneIsFollowedFirst() = runTest {
        val s = state()
        s.pick("BBBB")
        serve(NEWS_ASK_PATH, 409 to """{"job_id":"old","error":"busy"}""", 200 to """{"job_id":"mine"}""")
        serve(JOB_PATH + "old", 200 to """{"job":{"status":"running"}}""", 200 to """{"job":{"status":"done"}}""")
        serve(JOB_PATH + "mine", 200 to """{"job":{"status":"done"}}""")
        s.ask("BBBB")
        assertEquals(List(2) { """POST $NEWS_ASK_PATH news {"ticker":"BBBB"}""" }, asked.filter { it.startsWith("POST") })
        assertEquals("GET ${newsStockPath("BBBB")}", asked.last())
        assertEquals(emptySet<String>() to null, s.asking.value to s.stock.value!!.trouble)
        serve(NEWS_ASK_PATH, 409 to """{"job_id":"mine"}""")
        s.ask("BBBB")
        assertEquals("IBKR was busy with another stock: press 'Get headlines' again.", s.stock.value!!.trouble)
        serve(NEWS_ASK_PATH, 403 to """{"detail":"a press needs a login"}""")
        s.ask("BBBB")
        assertEquals("a press needs a login", s.stock.value!!.trouble)
        serve(NEWS_ASK_PATH, 200 to """{"job_id":"bad"}""")
        serve(JOB_PATH + "bad", 200 to """{"job":{"status":"error","error":"store is locked"}}""")
        s.ask("BBBB")
        assertEquals("The request failed: store is locked", s.stock.value!!.trouble)
    }
}
