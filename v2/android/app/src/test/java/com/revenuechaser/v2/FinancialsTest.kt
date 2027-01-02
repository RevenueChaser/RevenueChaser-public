package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.ui.FIN_FIRST
import com.revenuechaser.v2.ui.FIN_NAMES_PATH
import com.revenuechaser.v2.ui.FilterState
import com.revenuechaser.v2.ui.FinAnswer
import com.revenuechaser.v2.ui.FinBlock
import com.revenuechaser.v2.ui.FinNames
import com.revenuechaser.v2.ui.FinState
import com.revenuechaser.v2.ui.FinUiState
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.finAway
import com.revenuechaser.v2.ui.finColumns
import com.revenuechaser.v2.ui.finPath
import com.revenuechaser.v2.ui.finPeers
import com.revenuechaser.v2.ui.finRows
import com.revenuechaser.v2.ui.finVisible
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.parseFinancials
import kotlinx.coroutines.async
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

/** The web's invented companies, written by `module_financials/tests/`: NORD whole, BNKX a bank, LOSS with losses, THNQ too thin, NOSC without statements. */
private val SAMPLE: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/financials/financials.sample.json").readText()).jsonObject }
private fun body(key: String) = SAMPLE.obj(key)!!.toString()
fun finAnswer(key: String) = parseFinancials(body(key).encodeToByteArray())
fun finNames() = FinNames(SAMPLE.obj("names")!!)

/** The figures below are the server's own words; `module_financials/tests/test_financials_v2.py` holds them to v1's page. */
class FinancialsTest {
    private val nord = finAnswer("nord")
    private val names = finNames()
    private val day = LocalDate.of(2026, 9, 29)
    private fun blocks(a: FinAnswer, key: String) = a.sections.first { it.key == key }.blocks
    private inline fun <reified T : FinBlock> one(a: FinAnswer, key: String) = blocks(a, key).filterIsInstance<T>().first()

    @Test fun theHeaderAndTheModelsKeepV1sWordsAndOrder() {
        assertEquals(listOf("Technology", "$84.20", "$11.79B", "$12.16B"), nord.facts.map { it.value })
        assertEquals(listOf("cap + debt − cash, newest FY"), nord.facts[3].lines)
        assertEquals(emptyList<String>(), nord.facts[0].lines)
        assertEquals(listOf("DCF Valuation", "Three Statement Model", "Comps Analysis", "Credit Capacity", "Sensitivity — WACC × Growth (Per Share)"), nord.sections.map { it.title })
        assertEquals(listOf("2026-07-30", "2026-09-28"), listOf(nord.filed, nord.asOf))
        assertEquals("Every block of the answer has a form here", SAMPLE.obj("nord")!!["sections"].toString().split("\"kind\":").size - 1, nord.sections.sumOf { it.blocks.size })
    }

    @Test fun quickRemarksKeepTheScoreTheTagsAndAnUnknownLine() {
        val r = nord.remarks
        assertEquals("6 / 9", r.score)
        assertEquals(listOf("neg", "pos", ""), r.tags.map { it.second })
        val growth = r.signals[0]
        assertEquals("Accelerated Growth 1/3", growth.title)
        assertEquals(listOf(false, false, true), growth.lines.map { it.passed })
        assertEquals("11.0% ≥ 20%", growth.lines[0].value)
        assertTrue("A line the store does not know is no failure", r.signals.any { s -> s.lines.any { it.passed == null } })
        assertEquals(false to "— / 9", finAnswer("loss").remarks.let { it.scored to it.score })
    }

    /** The web draws a year a row; here a year is a column, and every figure is the same. */
    @Test fun aProjectionIsTheWebsTableTurned() {
        val dcf = one<FinBlock.Table>(nord, "dcf")
        assertEquals(listOf("Y1", "Y2", "Y3", "Y4", "Y5"), dcf.years)
        assertEquals(listOf("Revenue", "EBITDA", "EBIT", "NOPAT", "D&A", "Capex", "ΔNWC", "FCFF", "PV"), dcf.rows.map { it.first })
        assertEquals("$4.37B" to "$5.42B", dcf.rows[0].second.let { it.first() to it.last() })
        assertEquals("$500.60M" to "$451.04M", dcf.rows[8].second.let { it.first() to it.last() })
        val three = one<FinBlock.Table>(nord, "three_statement")
        assertEquals("Assets" to "$7.31B", three.rows.last().let { it.first to it.second.last() })
        assertEquals("Balanced", one<FinBlock.Check>(nord, "three_statement").word)
    }

    /** Cell [growth][WACC] of the web is cell [WACC][growth] here, and the base stays the base. */
    @Test fun theSensitivityGridIsTheWebsTurned() {
        val g = one<FinBlock.Grid>(nord, "sensitivity")
        assertEquals(listOf("1.5%", "2.5%", "3.5%"), g.growth)
        assertEquals(listOf("7.1%", "8.1%", "9.1%", "10.1%", "11.1%"), g.rows.map { it.first })
        assertEquals(listOf("$79.44" to 2, "$94.10" to 3, "$116.89" to 4), g.rows[0].second.map { it.text to it.step })
        assertEquals("$64.48", g.base!!.let { (row, column) -> g.rows[row].second[column].text })
        assertTrue("base value of $64.48 (WACC 9.1%, growth 2.5%)" in g.rule)
        val none = one<FinBlock.Grid>(finAnswer("loss"), "sensitivity")
        assertEquals("-$354.34", none.rows[2].second[0].text)
        assertTrue("No base value, so no colour", none.rows.all { line -> line.second.all { it.step == 0 } })
    }

    @Test fun thePeersStandInV1sOrderUntilTheyAreSortedAndAMissingFigureIsLast() {
        val b = one<FinBlock.Peers>(nord, "comps")
        fun order(sort: Sort?) = finPeers(b, sort).map { it.ticker }
        assertEquals(listOf("ALDR", "BRIK", "CEDR", "DUNE", "ELMS"), order(null))
        assertEquals(listOf("ticker" to "Ticker", "0" to "Market Cap", "1" to "EV/EBITDA", "2" to "EV/Revenue", "3" to "P/E"), finColumns(b).map { it.key to it.label })
        assertEquals(listOf("BRIK", "ALDR", "CEDR", "DUNE", "ELMS"), order(Sort("3", desc = true)))
        assertEquals(listOf("CEDR", "ALDR", "BRIK", "DUNE", "ELMS"), order(Sort("3", desc = false)))
        assertEquals(listOf("ELMS", "DUNE", "CEDR", "BRIK", "ALDR"), order(Sort("ticker", desc = true)))
        assertEquals("not stored" to "nothing stored for this company, so it is in no percentile", b.rows[4].marks[1])
        assertEquals("NM", b.rows[3].cells[3])
    }

    @Test fun aMissingValueSaysWhyAndEachRatioHasItsGrade() {
        val gordon = blocks(finAnswer("loss"), "dcf").filterIsInstance<FinBlock.Pairs>().flatMap { it.rows }.first { it.note != null }
        assertEquals("— (g ≥ WACC)" to "Gordon value not defined: terminal growth 2.50% is not below WACC 2.10%", gordon.value to gordon.note)
        fun grades(key: String) = blocks(finAnswer(key), "credit").filterIsInstance<FinBlock.Pairs>().flatMap { it.rows }.mapNotNull { it.grade }
        assertEquals(listOf("healthy", "healthy", "healthy"), grades("nord"))
        assertEquals(listOf("stressed", "stressed", "stressed"), grades("loss"))
    }

    @Test fun aModelThatDoesNotFitOrCouldNotRunKeepsItsPlace() {
        val bank = finAnswer("bnkx")
        assertEquals(listOf("dcf", "credit", "sensitivity"), bank.sections.filter { it.note != null }.map { it.key })
        assertTrue(finAnswer("thnq").sections.first { it.key == "three_statement" }.note!!.startsWith("This model could not run"))
        val none = finAnswer("nosc")
        assertTrue(none.sections.isEmpty() && "no SEC data" in none.warnings[0])
        val refused = runCatching { parseFinancials("""{"ok":false,"message":"The store is locked."}""".encodeToByteArray()) }
        assertEquals("The store is locked", refused.exceptionOrNull()!!.message)
    }

    /** What the charts hold is the server's (`test_statement_history.py`); here it keeps its place, its unit and its gaps. */
    @Test fun theStatementsAreTheServersChartsByYearAndByQuarter() {
        assertEquals(listOf("Annual", "Quarterly"), nord.statements.map { it.first })
        val (year, quarter) = nord.statements.map { it.second }
        assertEquals("FY2025: revenue $4.05B, up 11.0% on the year before; net income $523.00M.", year.lead)
        assertEquals(
            listOf("Revenue and net income, US dollars", "Margins, % of revenue", "Cash made, US dollars", "Cash spent, US dollars"), year.charts.map { it.title },
        )
        assertEquals(listOf("Revenue", "Net income"), year.charts[0].series.map { it.first })
        assertEquals("$4.0B", year.charts[0].said(year.charts[0].values.last()))
        assertEquals("62.0%", year.charts[1].said(year.charts[1].values.last()))
        assertEquals(listOf("Revenue", "Cost of revenue", "Gross profit", "Operating expenses", "Operating income", "Interest, tax and other", "Net income"), year.bridge.map { it.label })
        assertEquals("A quarter that is not stored is a gap", null, quarter.charts[0].values[quarter.labels.indexOf("—")])
        assertTrue(quarter.notes.any { it.startsWith("Sep 2026: from the earnings release") })
        assertEquals(listOf("Annual"), finAnswer("thnq").statements.map { it.first })
        assertTrue(finAnswer("nosc").statements.isEmpty())
        assertTrue("An answer kept from an older server has none", FinAnswer(JsonObject(SAMPLE.obj("nord")!! - "history")).statements.isEmpty())
        assertEquals("Margins below zero keep zero on the axis", 0.0, finAnswer("loss").statements[0].second.charts[1].top!!, 0.0)
    }

    @Test fun theNamesGetTheirThemesAndTheOpenCompanyIsAlwaysAmongThem() {
        assertEquals(listOf("BNKX", "LOSS", "NORD", "THNQ"), names.rows.map { it.ticker })
        assertEquals(listOf("t1"), names.rows[2].themeIds)
        assertEquals("filter", names.meta.earningsMode)
        val rows = finRows(names, "NOSC", "Noscale Corp")
        assertEquals("NOSC" to "Noscale Corp", rows[0].let { it.ticker to it.name })
        assertEquals(names.rows, finRows(names, "NORD", ""))
        fun left(f: FilterState = FilterState(), q: String = "") = finVisible(rows, f, q, day).first.map { it.ticker }
        assertEquals(listOf("LOSS", "THNQ"), left(FilterState(index = "Russell 2000")))
        assertEquals(listOf("NORD"), left(q = "nordl"))
    }

    @Test fun aSavedViewIsTheWebsAndItsCompanyOpensOnlyWhenItIsListed() {
        val ui = FinUiState().apply { pick("NORD"); query = "nor"; filters = FilterState(index = "S&P 500") }
        val view = ui.capture()
        assertEquals(setOf("filters", "query", "focal"), view.keys)
        val later = JsonObject(view + ("later" to JsonPrimitive(1)))
        val other = FinUiState().apply { show(later) }
        assertEquals(later, other.capture())
        other.listed(names.rows)
        fun ask(name: String) = other.show(JsonObject(mapOf("focal" to JsonPrimitive(name))))
        ask("LOSS")
        assertEquals("Not before the names are looked at", "NORD", other.ticker)
        other.listed(names.rows)
        assertEquals("LOSS" to null, other.ticker to other.away)
        ask("ZZZZ")
        other.listed(names.rows)
        assertEquals("The open company stays", "LOSS" to "ZZZZ", other.ticker to other.away)
        assertEquals("ZZZZ is not among this board's names.", finAway("ZZZZ", names))
        assertEquals("BNKX is hidden by your filters.", finAway("BNKX", names))
        assertEquals("Only a ticker goes into the address", FIN_FIRST, FinUiState().apply { show(JsonObject(mapOf("focal" to JsonPrimitive("../x")))) }.ticker)
    }

    @Test fun aViewOfTheOpenCompanyKeepsItAlsoUnderFiltersThatHideIt() {
        val ui = FinUiState().apply { pick("NORD"); listed(names.rows) }
        ui.show(JsonObject(mapOf("focal" to JsonPrimitive("NORD"))))
        ui.listed(names.rows.filter { it.ticker != "NORD" })
        assertEquals("NORD" to null, ui.ticker to ui.away)
    }

    @Test fun aHoleInAnAnswerIsADashAndNeverAFault() {
        fun of(block: String) = parseFinancials("""{"ok":true,"ticker":"X","sections":[{"key":"k","blocks":[$block]}]}""".encodeToByteArray()).sections[0].blocks
        val t = of("""{"kind":"table","title":"","head":["Year","Revenue","EBIT"],"rows":[["1","$1"],[]]}""")[0] as FinBlock.Table
        assertEquals(listOf("Revenue" to listOf("$1", "—"), "EBIT" to listOf("—", "—")), t.rows)
        val g = of("""{"kind":"grid","title":"","wacc":["7%","8%"],"growth":["2%"],"cells":[[null]]}""")[0] as FinBlock.Grid
        assertEquals(listOf("—", "—"), g.rows.map { it.second.single().text })
        assertNull(g.base)
        assertTrue("A kind that is not known yet", of("""{"kind":"later"}""").isEmpty())
    }

    // ── the reads ──

    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()
    private val served = mutableMapOf<String, Pair<Int, String>>()
    private val asked = mutableListOf<String>()
    private var hold: CountDownLatch? = null

    @Before fun start() {
        served[finPath("NORD")] = 200 to body("nord")
        served[finPath("LOSS")] = 200 to body("loss")
        served[FIN_NAMES_PATH] = 200 to body("names")
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.path!!.removePrefix("/")
                synchronized(asked) { asked += path }
                if ("NORD" in path) hold?.await()
                val (code, body) = served[path] ?: (503 to """{"ok":false,"message":"The store is locked by the builder.","remedy":"Try again in a minute."}""")
                return MockResponse().setResponseCode(code).setBody(body)
            }
        }
        server.start()
    }

    @After fun stop() {
        hold?.countDown()
        server.shutdown()
    }

    private fun state(files: File = tmp.newFolder()) = Door(server.url("/"), vpnUp = { true }).let { FinState(it, Repository(FileStore(files), it)) }

    @Test fun refreshComputesAgainAndAFailureKeepsTheNumbers() = runTest {
        val s = state()
        s.open("NORD")
        assertEquals("NORD" to false, s.read.value!!.let { it.answer!!.ticker to it.reading })
        served.remove(finPath("NORD"))
        s.open("NORD", again = true)
        assertEquals("api/v1/proxy/api/financials/v2?ticker=NORD&refresh=1", asked[1])
        val after = s.read.value!!
        assertEquals(Problem.ServerDown, after.snapshot!!.problem)
        assertEquals("The store is locked by the builder. Try again in a minute", after.reason)
        assertNotNull("The numbers of the same company stay", after.answer)
    }

    @Test fun anotherCompanysCopyIsNeverShownForThisOne() = runTest {
        val files = tmp.newFolder()
        state(files).open("NORD")
        val s = state(files)
        s.open("BNKX") // not served: the phone only holds NORD
        assertNull(s.read.value!!.answer)
        assertEquals(false, s.read.value!!.reading)
    }

    @Test fun aLateAnswerOfTheCompanyBeforeIsDropped() = runTest {
        hold = CountDownLatch(1)
        val s = state()
        val late = async { s.open("NORD") }
        testScheduler.runCurrent()
        s.open("LOSS")
        hold!!.countDown()
        late.await()
        assertEquals("LOSS" to "LOSS", s.read.value!!.let { it.ticker to it.answer!!.ticker })
    }

    @Test fun theNamesAreReadOnceAndAFailedReadSaysWhy() = runTest {
        val s = state()
        served.remove(FIN_NAMES_PATH)
        s.readNames()
        assertEquals(null to "The store is locked by the builder. Try again in a minute", s.names.value to s.unread.value)
        served[FIN_NAMES_PATH] = 200 to body("names")
        s.readNames()
        s.readNames()
        assertEquals("Opening the next company reads no names", 2, asked.size)
        assertEquals(4 to null, s.names.value!!.rows.size to s.unread.value)
        s.readNames(again = true)
        assertEquals(3, asked.size)
    }
}
