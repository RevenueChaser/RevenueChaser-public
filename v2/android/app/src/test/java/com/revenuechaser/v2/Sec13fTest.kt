package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.RefreshState
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.ui.Choice
import com.revenuechaser.v2.ui.DESTS
import com.revenuechaser.v2.ui.Dest
import com.revenuechaser.v2.ui.F13Detail
import com.revenuechaser.v2.ui.F13Live
import com.revenuechaser.v2.ui.F13Rows
import com.revenuechaser.v2.ui.F13Run
import com.revenuechaser.v2.ui.F13UiState
import com.revenuechaser.v2.ui.F13View
import com.revenuechaser.v2.ui.F13_BOARD
import com.revenuechaser.v2.ui.FilterState
import com.revenuechaser.v2.ui.Sec13fState
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.f13EmptiesText
import com.revenuechaser.v2.ui.f13Extras
import com.revenuechaser.v2.ui.f13Filters
import com.revenuechaser.v2.ui.f13Lines
import com.revenuechaser.v2.ui.f13Money
import com.revenuechaser.v2.ui.f13MoreText
import com.revenuechaser.v2.ui.f13Older
import com.revenuechaser.v2.ui.f13Order
import com.revenuechaser.v2.ui.f13Panels
import com.revenuechaser.v2.ui.f13QuarterOf
import com.revenuechaser.v2.ui.f13Quarters
import com.revenuechaser.v2.ui.f13Shares
import com.revenuechaser.v2.ui.f13Sort
import com.revenuechaser.v2.ui.f13Stale
import com.revenuechaser.v2.ui.f13Stats
import com.revenuechaser.v2.ui.f13View
import com.revenuechaser.v2.ui.f13Want
import com.revenuechaser.v2.ui.nextSort
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.parseF13
import com.revenuechaser.v2.ui.parseF13Detail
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
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.time.LocalDate

/** The web's invented SEC 13F run: 14 companies, six in the envelope and the rest in two index parts. */
val F13_SAMPLE: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/sec13f/sec13f.sample.json").readText()).jsonObject }

private fun f13Envelope(data: JsonElement, runId: String) = JsonObject(
    mapOf("run_id" to JsonPrimitive(runId), "data_asof" to JsonPrimitive("2026-12-23T08:20:05Z"), "data" to data),
).toString()

fun f13Run(runId: String = "run-1"): F13Run = parseF13(f13Envelope(F13_SAMPLE.obj("data")!!, runId).encodeToByteArray())!!
fun f13AllRows(run: F13Run) = F13Rows(run, run.first + (0 until run.indexParts).flatMap { f13Lines(F13_SAMPLE.obj("parts")!!.obj(run.indexKey(it))!!) }, run.indexParts)
fun f13Detail(run: F13Run, ticker: String): F13Detail? = parseF13Detail(F13_SAMPLE.obj("parts")!!.obj(run.detailKey(ticker))!!, ticker, run.cols)

/** SEC 13F on the phone (its plan, section 5): what `data.test.ts` holds the web to. */
class Sec13fTest {
    private val run = f13Run()
    private val head = run.head
    private val rows = f13AllRows(run)
    private val now = LocalDate.parse("2026-12-23")
    private val order = (F13_SAMPLE["payload_order"] as JsonArray).map { (it as JsonPrimitive).content }
    private fun line(ticker: String) = rows.lines.first { it.ticker == ticker }
    private fun by(key: String, desc: Boolean) = f13Order(rows.lines, Sort(key, desc), head).map { it.ticker }
    private fun full(ticker: String) = f13Detail(run, ticker)!!
    private fun view(f: FilterState = FilterState(), q: String = "", sort: Sort? = null, empty: Boolean = false, at: F13Rows = rows): F13View =
        f13View(run, at.lines, at.complete, f13Filters(f, q), sort, empty, now)

    @Test fun theRowsComeInTheServersOrderWithWhatV1FiltersOn() {
        assertEquals(order, rows.lines.map { it.ticker })
        assertEquals(listOf("Dune Total Market ETF", "Dune Index Trust Total Market", "Unclassified"), line("DUNE").let { listOf(it.shown, it.row.name, it.sector) })
        assertNull(line("DUNE").row.gics)
        assertNull(line("DUNE").row.marketCap)
        assertEquals(listOf("Technology", "Technology group"), line("IRIS").row.gics)
        assertEquals(listOf("ai", "ai-chips"), line("IRIS").row.themeIds)
        assertEquals(listOf("CASK"), rows.lines.filter { it.mark }.map { it.ticker })
        assertEquals(listOf("MOTH", "NOVA"), rows.lines.filter { it.empty }.map { it.ticker })
    }

    @Test fun aRunFromBeforeThisScreenIsNotReadAsABoard() {
        for (old in listOf("{}", """{"rows":[],"updated":"x"}""", """{"head":{}}"""))
            assertNull(parseF13("""{"run_id":"r","data":$old}""".encodeToByteArray()))
    }

    @Test fun aSortIsTheWebsAndAMissingValueIsLastBothWays() {
        assertEquals(order, by("sh_2026-09-30", true))
        assertEquals(listOf("CASK", "FERN", "DUNE"), by("ch_2026-09-30", true).take(3))
        assertEquals(listOf("HALO.B", "GALE", "JUNO"), by("ch_2026-09-30", false).take(3))
        for (way in listOf(true, false)) assertEquals(listOf("KELP", "LARK", "MOTH", "NOVA"), by("ch_2026-09-30", way).takeLast(4))
        assertEquals(order.sorted(), by("ticker", false))
    }

    @Test fun aFigureOfAnOlderQuarterIsMissingAmongThoseOfTheNewest() {
        assertEquals(listOf("2026 Q1", "2026 Q2", null, null), listOf("KELP", "LARK", "ALDR", "MOTH").map { f13Older(line(it), head)?.label })
        assertEquals(
            listOf("BRIO", "ALDR", "HALO.B", "CASK", "GALE", "IRIS", "JUNO", "DUNE", "ECHO", "FERN", "KELP", "LARK", "MOTH", "NOVA"), by("pct_out", true),
        )
    }

    @Test fun theSortSheetOffersWhatTheWebsHeadersDo() {
        assertEquals(
            listOf("Ticker", "Sector", "2025 Q2", "2025 Q3", "2025 Q3 Δ%", "2025 Q4", "2025 Q4 Δ%"), head.columns.map { it.label }.take(7),
        )
        assertEquals(listOf("2026 Q4*", "2026 Q4* Δ%", "Value ($)", "% Out", "Net flow", "Streak"), head.columns.map { it.label }.takeLast(6))
        assertNull("the board's own order is no sort", f13Sort(Sort("sh_2026-09-30", true), head))
        for (gone in listOf("ch_2025-06-30", "sh_2019-03-31", "holders")) assertNull(f13Sort(Sort(gone, true), head))
        assertNotNull(f13Sort(Sort("sh_2026-09-30", false), head))
    }

    @Test fun aListIsNeverRankedOverAPartOfTheRows() {
        val first = F13Rows(run, run.first, 0)
        assertEquals("the board's own order needs no more than its pages", 12, view(at = first).total)
        assertTrue(view(at = first).ready)
        for (v in listOf(view(sort = Sort("value", true), at = first), view(q = "iris", at = first), view(empty = true, at = first), view(FilterState(index = "S&P 500"), at = first)))
            assertFalse(v.ready)
        assertEquals("one more part until the first page is full", 1, f13Want(run, 0, run.first, whole = false, pages = 1))
        assertEquals(run.indexParts, f13Want(run, 0, run.first, whole = true, pages = 1))
        assertEquals(run.indexParts, f13Want(run, run.indexParts, rows.lines, whole = false, pages = 1))
    }

    @Test fun theFiltersNarrowTheRowsAndAnEarningsOfASavedViewDoesNot() {
        assertEquals(listOf("IRIS"), view(q = "iris").lines.map { it.ticker })
        assertEquals("by the name v1 searches", listOf("DUNE"), view(q = "index trust").lines.map { it.ticker })
        assertTrue(view(FilterState(gics = Choice("Technology", "Technology", 1))).lines.all { it.row.gics?.first() == "Technology" })
        assertTrue("IRIS" in view(FilterState(theme = Choice("ai", "AI", 1))).lines.map { it.ticker })
        assertEquals(12, view(FilterState(earn = "1", earnFilter = true)).total)
        assertEquals(order, view(empty = true).lines.map { it.ticker })
        assertEquals(2, view(sort = Sort("ticker", false)).empties)
    }

    @Test fun pagesInV1sWords() {
        assertEquals("Show 100 more (24,800 left)", f13MoreText(24_800))
        assertEquals("Show 40 more (40 left)", f13MoreText(40))
        assertEquals("Show 2 rows with no 13F shares", f13EmptiesText(false, 2))
        assertEquals("Hide rows with no 13F shares", f13EmptiesText(true, 2))
    }

    @Test fun anOpenedRowIsInItsOwnBucketWithAllThirteenFigures() {
        for (t in order) assertEquals(t, full(t).ticker)
        val (period, stats) = f13Stats(full("CASK"), head)
        assertEquals("as of 2026 Q3", period)
        assertEquals(
            listOf(
                "Value ($): $3.14B", "% Out: 52.4%", "Holders: 300", "New/Exit: +7/−4", "Breadth: 5.00% (+0.12)", "Top10%: 41.2%", "HHI: 612", "Net flow: +7.80%", "Streak: 5",
                "Accel: -403.0pp", "Price Δ: -34.4%", "Short%: 6.4%", "Insider buys 90d: $1.25M · 3 ✱",
            ),
            stats.map { "${it.label}: ${it.text}" },
        )
        val note = stats.associate { it.key to it.note }
        assertEquals(listOf("", "+39,000,000 shares", "FINRA short interest, settlement 2026-12-15; of shares outstanding"), listOf(note["value"], note["netflow"], note["short"]))
    }

    @Test fun aTotalOnCorrectedLinesIsMarkedAndTheOpenedRowListsThem() {
        val lines = f13Lines(f13AllRows(f13), head)
        fun marked(key: String) = lines.filter { key in it.fixed }.map { it.ticker }
        assertEquals(listOf(listOf("BRIO"), listOf("BRIO"), listOf("DUNE")), listOf("sh_2026-09-30", "value", "sh_2026-03-31").map(::marked))
        val list = full("BRIO").corrected.single()
        assertEquals("Corrected lines, 2026 Q3", list.title)
        assertEquals(listOf("Example Capital", "$48.00B", "value", "$780.00M"), list.rows[0])
        assertTrue(full("CASK").corrected.isEmpty())
    }

    @Test fun theQuartersKeepV1sHovers() {
        val quarters = f13Quarters(full("CASK"), head)
        assertEquals(listOf("2026 Q4*", "2026 Q3", "2026 Q2", "2026 Q1", "2025 Q4", "2025 Q3", "2025 Q2"), quarters.map { it.label })
        assertEquals(listOf("262,000,000 shares", "+17.8%", "pos"), quarters[1].let { listOf(it.shares, it.change, it.tone) })
        assertEquals(listOf("40,000,000 shares on today's basis; 80,000,000 as filed, split factor 2.0", ""), quarters[6].let { listOf(it.shares, it.change) })
    }

    @Test fun theChartsAreV1sFourAndSayThatAQuarterIsStillArriving() {
        val cask = f13Panels(full("CASK"), head.mark)
        assertEquals(listOf("CASK — 13F shares (today's share basis)" to true, "Close (same basis)" to false, "Market value held ($)" to true, "Holders" to false), cask.map { it.title to it.bars })
        assertTrue(cask.all { it.partialFrom == null })
        val (bars, price, _, holders) = f13Panels(full("ALDR"), head.mark)
        assertEquals("Shares held by every 13F filer, each quarter on today's share basis. * 2026 Q4 still arriving: filed so far, not a drop.", bars.method)
        assertEquals(listOf("26 Q3", "26 Q4*"), bars.labels.takeLast(2))
        assertEquals(listOf("Shares (filed so far)", "Holders (filed so far)", "Price"), listOf(bars.name, holders.name, price.name))
        assertEquals(listOf<Int?>(6, 6, null), listOf(bars.partialFrom, holders.partialFrom, price.partialFrom))
    }

    @Test fun v1sWordsOfDollarsSharesAndQuarters() {
        assertEquals(listOf("$1.50T", "$2.3B", "$88M", "$900K", "$-3M", "—"), listOf(1.5e12, 2.34e9, 88e6, 900e3, -3e6, null).map(::f13Money))
        assertEquals(listOf("3.0M sh", "1K sh", "40 sh", "", ""), listOf(3e6, 1200.0, 40.0, 0.0, null).map(::f13Shares))
        assertEquals(listOf("2026 Q3", "2026 Q1", ""), listOf("2026-09-30", "2026-01-02", null).map(::f13QuarterOf))
    }

    @Test fun theExtrasAreV1sSectionsInItsWords() {
        val s = f13Extras(F13_SAMPLE.obj("extras")!!)
        assertEquals(
            listOf("5% owners (13D / 13G)", "Short pressure (Reg SHO, fails to deliver)", "Fund swaps (N-PORT)", "Options held (put and call exposure)", "Convertible notes held", "Lobbying spend (LDA)"), s.map { it.title },
        )
        assertEquals("2 holders of 5% or more by their newest filing in three years.", s[0].says.single())
        assertEquals("On the Reg SHO threshold list, 2 list days in a row up to 2026-12-21.", s[1].says.single())
        assertEquals("Levered funds, swap at 50% of net assets or more: $88M long (1 fund).", s[2].says[0])
        assertEquals("Other funds: $3M short (1 fund).", s[2].says[1])
        assertEquals("82% of these dollars are market makers and banks (grey), 18% funds (blue).", s[3].says[1])
        assertEquals("$52M principal across 1 note, 1 filer, 2026 Q3.", s[4].says.single())
        fun row(section: Int, i: Int, list: Int = 0) = s[section].lists[list].second[i].map { listOfNotNull(it.main, it.tag, it.sub).joinToString(" / ") }
        assertEquals(listOf("Harbor Lane Capital / 13G → 13D", "2026-11-20 / 13D: may seek influence", "9.4% / 47,000,000 shares"), row(0, 0))
        assertEquals(listOf("2026-11b / spike", "2,900,000 shares", "0.58%"), row(1, 0))
        assertEquals(listOf("Broad Market Neutral Fund / net assets $900M", "$3M short / 2026-09-30", "0.3%"), row(2, 1))
        assertEquals(listOf("Quill Advisors / read in contracts", "$14M / 1.2M sh", "—"), row(3, 0))
        assertEquals(listOf("Big Market Maker", "$36M / 3.0M sh", "$30M / 2.5M sh"), row(3, 0, list = 1))
        assertEquals(listOf("Convert Partners", "NOTE 1.250% 3/1 / 148000AB1", "$52M / $50M value"), row(4, 0))
    }

    @Test fun lobbyingIsV1sEightQuartersItsStarAndItsFilers() {
        val s = f13Extras(F13_SAMPLE.obj("extras")!!).last()
        assertEquals("$3.10M in 2026 Q2, from the company’s own report.", s.says.single())
        assertEquals(
            listOf("2026 Q3 $980K*", "2026 Q2 $3.10M", "2026 Q1 $2.64M", "2025 Q4 $2.40M", "2025 Q3 $2.48M", "2025 Q2 —", "2025 Q1 $2.10M", "2024 Q4 $1.90M"),
            s.bars.map { "${it.label} ${it.text}" },
        )
        assertEquals(listOf(true, 1.0, 0.0), listOf(s.bars[0].partial, s.bars[1].part, s.bars[5].part))
        assertEquals("* Not complete: not every report is filed or fetched yet, or the company’s own report is missing.", s.underBars)
        assertEquals(
            listOf("CASK SYSTEMS INC / in-house | CASK SYSTEMS INC | $3.10M", "PIER NINE ADVISORS LLC | CASK SYSTEMS INC | $90K / not added", "NORTHGATE PUBLIC POLICY | CASK SYSTEMS INC | $60K / not added"),
            s.lists.single().second.map { cells -> cells.joinToString(" | ") { listOfNotNull(it.main, it.tag, it.sub).joinToString(" / ") } },
        )
        assertTrue(s.note.contains("Source: LDA.gov, retrieved 2026-12-23."))
        assertNull(s.underList)
    }

    @Test fun lobbyingOfOutsideFirmsAloneSaysSoAndSaysHowManyFilersAreShown() {
        val firms = """{"lobbying":{"quarters":[{"quarter":"2026q3","amount":100000,"in_house":false,"partial":false}],"newest":{"quarter":"2026q3","amount":100000,"in_house":false,"partial":false},"filers":[{"filer":"FIRM A","client":"ACME INC","in_house":false,"amount":60000,"counted":true}],"total":12,"retrieved":null}}"""
        val s = f13Extras(Json.parseToJsonElement(firms).jsonObject).single()
        assertEquals("$100K in 2026 Q3, the income its outside firms report.", s.says.single())
        assertEquals("First 1 of 12 filers shown.", s.underList)
        assertNull(s.underBars)
    }

    @Test fun aSectionWithoutRowsIsLeftOut() {
        val none = """{"ok":true,"owners":{"rows":[],"total":0},"options":{"filers":0},"prn":{"rows":[]},"swaps":{"lines":0},"pressure":{"regsho":{"seen":0},"halves":[]},"lobbying":{"quarters":[],"filers":[],"total":0}}"""
        assertTrue(f13Extras(Json.parseToJsonElement(none).jsonObject).isEmpty())
    }

    @Test fun aNewerBuildInTheStoreIsSaid() {
        assertTrue(f13Stale(head, F13Live("newer", false))!!.startsWith("A newer ownership build (or a new day) is in the store."))
        for (live in listOf(null, F13Live(null, false), F13Live(head.stamp, false))) assertNull(f13Stale(head, live))
    }

    @Test fun aSavedViewGoesBothWaysAndKeepsTheTabsPicks() {
        val f = FilterState(gics = Choice("Technology", "Technology", 1), earn = "1")
        val ui = F13UiState().apply { filters = f; query = "iris"; sort = Sort("value", false); showEmpty = true }
        val saved = JsonObject(ui.capture() + mapOf("tab" to JsonPrimitive("investors"), "filer" to JsonPrimitive("77"), "later" to JsonPrimitive("kept")))
        val back = F13UiState().apply { show(saved) }
        assertEquals(saved, back.capture())
        assertEquals(listOf(f, "iris", Sort("value", false), true), listOf(back.filters, back.query, back.sort, back.showEmpty))
        back.show(null)
        assertEquals("RESET keeps the tab", F13UiState().apply { place = place.copy(tab = "Investors") }.capture(), back.capture())
    }

    @Test fun clearKeepsTheEarningsOfASavedView() {
        val ui = F13UiState().apply { filters = FilterState(index = "S&P 500", earn = "1", earnFilter = true); query = "x"; clear() }
        assertEquals(FilterState(earn = "1", earnFilter = true) to "", ui.filters to ui.query)
    }

    /** The sheet starts at the order on screen, so the first press on the newest quarter turns it round. */
    @Test fun theBoardsOwnOrderCanBeTurnedRound() {
        assertEquals(Sort("sh_2026-09-30", false), f13Sort(nextSort(head.order, head.order.key), head))
    }

    @Test fun anotherListStartsAtItsFirstPage() {
        val ui = F13UiState().apply { listed("a"); pages = 3; listed("a") }
        assertEquals(3, ui.pages)
        ui.listed("b")
        assertEquals(1, ui.pages)
    }

    @Test fun theBoardIsInMoreAfterRelatedness() {
        val more = DESTS.filterIsInstance<Dest.Group>().first { it.label == "More" }.boards.map { it.name }
        assertEquals(more.indexOf("Relatedness") + 1, more.indexOf("SEC 13F"))
    }
}

/** The reads against a door that answers like the server. */
class Sec13fStateTest {
    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()
    /** What each address serves now; absent is a 404, an empty text a 502. */
    private val served = mutableMapOf<String, String>()
    private var onRun: () -> Unit = {}
    private val asked = mutableListOf<String>()

    private fun serve(runId: String) {
        served[BOARD] = f13Envelope(F13_SAMPLE.obj("data")!!, runId)
        for ((key, part) in F13_SAMPLE.obj("parts")!!) served["$BOARD/part/$key"] = f13Envelope(part, runId)
    }

    @Before fun start() {
        serve("run-1")
        served["$LIVE/v2/state"] = """{"ok":true,"stamp":"newer","drawing":false}"""
        served["$LIVE/CASK/extras"] = F13_SAMPLE.obj("extras").toString()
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

    private fun state(): Sec13fState {
        val door = Door(server.url("/"), vpnUp = { true })
        return Sec13fState(door, Repository(FileStore(tmp.newFolder()), door), pollMs = 1)
    }
    private fun reads(what: String) = asked.count { it == "GET $what" }

    @Test fun readsOnlyThePartsTheListNeeds() = runTest {
        val s = state().apply { read() }
        assertEquals(6, s.rows.value!!.lines.size)
        assertFalse(asked.any { "/part/" in it })
        s.want(1)
        assertEquals(11, s.rows.value!!.lines.size)
        assertFalse(s.rows.value!!.complete)
        s.want(2)
        assertTrue(s.rows.value!!.complete)
        assertEquals(1, reads("$BOARD/part/ix-000"))
        val before = s.rows.value
        s.read()
        assertSame("the same run keeps what is on screen", before, s.rows.value)
        assertEquals("newer", s.now.value!!.live.stamp)
    }

    @Test fun aPartThatDidNotLoadKeepsTheRowsBeforeItAndIsAskedForAgain() = runTest {
        served["$BOARD/part/ix-001"] = ""
        val s = state().apply { read(); want(2) }
        assertEquals("HTTP 502", s.rows.value!!.failed)
        assertEquals(1, s.rows.value!!.have)
        serve("run-1")
        s.again()
        assertTrue(s.rows.value!!.complete)
        assertNull(s.rows.value!!.failed)
    }

    @Test fun aPartOfANewerRunBringsThatRunIn() = runTest {
        val s = state().apply { read() }
        serve("run-2")
        s.want(2)
        assertEquals("run-2", s.rows.value!!.run.runId)
        assertSame(s.board.parsed.value, s.rows.value!!.run)
        assertTrue(s.rows.value!!.complete)
    }

    @Test fun rowsOfTwoRunsAreNeverInOneList() = runTest {
        served["$BOARD/part/ix-001"] = f13Envelope(F13_SAMPLE.obj("parts")!!.obj("ix-001")!!, "run-2")
        val s = state().apply { read(); want(2) }
        assertEquals("the board is read again once", 2, reads(BOARD))
        assertEquals("the board is being drawn again", s.rows.value!!.failed)
        assertEquals(1, s.rows.value!!.have)
    }

    @Test fun anOpenedRowComesWithItsExtras() = runTest {
        val s = state().apply { read(); open("CASK") }
        assertEquals("Cask Therapeutics", s.opened.value!!.detail!!.name)
        assertEquals(6, s.beside.value!!.sections!!.size)
        s.open("ALDR")
        assertEquals("ALDR", s.opened.value!!.ticker)
        assertNull("no answer is said, not an empty list", s.beside.value!!.sections)
        s.open("ZZZZ")
        assertNull(s.opened.value!!.detail)
        assertNull(s.opened.value!!.failed)
    }

    @Test fun refreshIsV1sDrawOfThePage() = runTest {
        val s = state().apply { read(); want(2) }
        onRun = { serve("run-2") }
        s.press()
        assertEquals(listOf("POST api/v1/proxy/run/module_sec_13f"), asked.filter { it.startsWith("POST") })
        assertEquals(RefreshState.Idle, s.refresh.value)
        assertEquals("run-2", s.rows.value!!.run.runId)
        assertTrue(s.rows.value!!.complete)
    }

    private companion object {
        const val BOARD = "api/v1/boards/$F13_BOARD"
        const val LIVE = "api/v1/proxy/api/sec_13f"
    }
}
