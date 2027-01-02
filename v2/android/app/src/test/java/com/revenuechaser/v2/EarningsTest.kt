package com.revenuechaser.v2

import com.revenuechaser.v2.ui.DESTS
import com.revenuechaser.v2.ui.Dest
import com.revenuechaser.v2.ui.EARN_HEAD
import com.revenuechaser.v2.ui.EarningsUiState
import com.revenuechaser.v2.ui.earnBeforePath
import com.revenuechaser.v2.ui.FilterState
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.SpxBlock
import com.revenuechaser.v2.ui.earnBar
import com.revenuechaser.v2.ui.earnBody
import com.revenuechaser.v2.ui.earnColumns
import com.revenuechaser.v2.ui.earnEps
import com.revenuechaser.v2.ui.earnLead
import com.revenuechaser.v2.ui.earnMonths
import com.revenuechaser.v2.ui.parseEarnBefore
import com.revenuechaser.v2.ui.earnPath
import com.revenuechaser.v2.ui.earnReach
import com.revenuechaser.v2.ui.earnRevenue
import com.revenuechaser.v2.ui.earnShown
import com.revenuechaser.v2.ui.earnTicks
import com.revenuechaser.v2.ui.earnUnderLead
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.objects
import com.revenuechaser.v2.ui.parseEarnings
import com.revenuechaser.v2.ui.plainCell
import com.revenuechaser.v2.ui.toggled
import com.revenuechaser.v2.ui.told
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.time.LocalDate

/** The web's invented page, written by `module_earnings_radar/tests/radar_rows.py`: six names in three tiers. */
private val SAMPLE: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/earnings/earnings.sample.json").readText()).jsonObject }
fun earningsAnswer(key: String) = parseEarnings(SAMPLE.obj(key)!!.toString().encodeToByteArray())
private val NOW = LocalDate.of(2026, 12, 24)

/** The figures are the server's; `module_earnings_radar/tests/test_radar_v2.py` holds them to v1's page. The words are the web's (`words.test.ts`). */
class EarningsTest {
    private val page = earningsAnswer("page").page!!
    private fun name(ticker: String) = page.names.first { it.ticker == ticker }
    private fun shown(f: FilterState = FilterState(), sort: Sort? = null) = earnShown(page, f, sort, NOW)

    /** The page with its names in one section, so that an order can show. */
    private val one = SAMPLE.obj("page")!!.let { o ->
        val rows = o.objects("sections").flatMap { it.objects("rows") }
        parseEarnings(JsonObject(o + ("sections" to JsonArray(listOf(JsonObject(mapOf("title" to JsonPrimitive("All"), "rows" to JsonArray(rows))))))).toString().encodeToByteArray()).page!!
    }
    private fun order(key: String, desc: Boolean) = earnShown(one, FilterState(), Sort(key, desc), NOW).single().names.map { it.ticker.takeLast(1) }.joinToString("")

    // ── the page ──

    @Test fun theSectionsKeepV1sOrderAndEveryColumnHasACell() {
        assertEquals(listOf("ZQAA", "ZQDD", "ZQCC", "ZQEE", "ZQFF", "ZQBB"), page.names.map { it.ticker })
        assertEquals(listOf("Tier B, watchlist" to "2", "Tier C, emerging" to "3", "Ignore" to "1"), shown().map { it.title to it.count })
        page.names.forEach { n -> assertEquals(n.ticker, page.columns.map { it.id }.toSet(), n.cells.keys) }
        assertEquals("v1's 25 and the last four reactions", 26, page.columns.size)
        assertEquals("Every column stands under one of v1's groups", 26, page.groups.keys.sumOf { g -> page.columns.count { it.group == g } })
    }

    @Test fun heldBackRevenueSaysWhy() = assertEquals(listOf("Not shown: no quarter is read once the report is filed.", ""), listOf("ZQCC", "ZQAA").map { name(it).card.noRevenue })

    @Test fun aViewSaysEveryColumnOfV1Once() {
        page.tabs.forEach { (tab, _) ->
            val v1 = page.views.getValue(tab)
            assertEquals(tab, v1.toSet(), earnBody(page, tab).map { it.id }.toSet() + v1.filter { it in EARN_HEAD })
        }
        assertEquals(listOf("insiderBuys", "score", "acceleration", "expMove", "reactions", "gex"), earnBody(page, "scan").map { it.id })
        assertTrue("The day and the last day to trade before it stand in every card's head (#2383)", setOf("datetime", "tradeBy").all { it in EARN_HEAD })
        assertTrue(earnBody(page, "full").none { it.id == "tradeBy" })
    }

    @Test fun aCellKeepsItsWordsItsDrawingAndWhatV1ShowsUnderThePointer() {
        val a = name("ZQAA").cells
        assertEquals(Triple("62%", "pos", 62.0), a.getValue("cov").let { Triple(it.text, it.tone, it.fill) })
        assertEquals(Triple(8, 9, ""), a.getValue("score").let { Triple(it.pips, it.of, it.lit) })
        assertEquals(listOf("+18%", "-6%", "+31%", "+4%"), a.getValue("surprises").bars.map { it.text })
        assertEquals("The move on each of the last four reports, the oldest left (#2382)", listOf("-2%", "+11%", "+6%", "-13%"), a.getValue("reactions").bars.map { it.text })
        assertEquals("P F M S C", a.getValue("gex").levels.joinToString(" ") { it.key })
        assertEquals("\$40.0 5 Nov" to "\$45.0 23 Dec", a.getValue("sinceEr").line!!.let { it.from to it.now })
        assertEquals(setOf("surprises", "reactions", "beatMiss", "sinceEr", "gex"), a.filterValues { it.drawn }.keys)
        assertEquals("Binary risk", a.getValue("ticker").marks.single().text)
        assertEquals("Each once, the cell's own first", 9, a.getValue("beatMiss").tips.size)
        assertTrue(a.getValue("beatMiss").tips.first().startsWith("EPS surprise %, last 8 quarters (non-GAAP); a line stands where the EPS numbers change basis"))
        assertEquals("One line, before the first quarter on the newest basis", listOf(6), a.getValue("beatMiss").chips.mapIndexedNotNull { i, chip -> i.takeIf { chip.cut } })
        assertEquals("—" to null, name("ZQCC").cells.getValue("liquidity").let { it.text to it.fill })
    }

    @Test fun theHelpHoldsWhatV1ShowsOnTheHeadsAndTheFoldsAreRead() {
        assertTrue(page.help.startsWith("One row per company reporting earnings"))
        page.columns.filter { it.tip.isNotEmpty() }.forEach { assertTrue(it.id, "${it.label}: ${it.tip}" in page.help) }
        assertEquals(listOf("Scoring formulas (Rotation + tier score)", "Methodology"), page.folds.map { it.first })
        assertEquals("No block is left out", SAMPLE.obj("page")!!.objects("folds").sumOf { it.objects("blocks").size }, page.folds.sumOf { it.second.size })
        assertEquals("Option volume", page.folds[1].second.filterIsInstance<SpxBlock.Table>().first().rows[0][0].text)
    }

    @Test fun aRunWithoutACardAndAPageThatIsNotThereSayWhatComesNext() {
        assertEquals("No earnings events scheduled for 2026-12-24.", earningsAnswer("empty").message)
        assertEquals("Generated 2026-12-24 11:35 UTC", earningsAnswer("empty").lastSync)
        assertTrue(earningsAnswer("bare").let { it.page!!.names.isEmpty() && it.message.startsWith("No card in this Fetch") })
        listOf("none", "old").forEach { key ->
            assertNull(key, earningsAnswer(key).page)
            assertTrue(key, "Fetch" in earningsAnswer(key).hint)
        }
        assertTrue(runCatching { parseEarnings("""{"ok":false,"message":"no"}""".encodeToByteArray()) }.isFailure)
    }

    // ── v1's words made plain (#3266), as the web's `words.test.ts` ──

    @Test fun noCodeNameAndNoBareMonthDayIsLeft() {
        val said = page.names.flatMap { n -> n.cells.values.flatMap { c -> listOf(c.text, c.sub) + listOfNotNull(c.line?.from, c.line?.now) } + n.card.tiles.map { it.value } }
        val texts = said + page.sections.map { it.title } + page.columns.map { it.label }
        assertTrue(texts.size > 100)
        assertEquals(emptyList<String>(), texts.filter { Regex("""[A-Z]+_[A-Z]+|\b\d\d/\d\d\b""").containsMatchIn(it) })
    }

    @Test fun aCellSaysV1sWordPlainlyAndAnUnknownWordStays() {
        fun said(id: String, vararg cell: Pair<String, String>) = plainCell(id, JsonObject(cell.toMap().mapValues { JsonPrimitive(it.value) }))
            .let { c -> listOf("t", "sub", "call").joinToString("|") { (c[it] as? JsonPrimitive)?.content.orEmpty() } }
        assertEquals("24 Dec, after close, unconfirmed||", said("datetime", "t" to "12/24 PM unconfirmed"))
        assertEquals("9 Dec, time unknown||", said("datetime", "t" to "12/09 —"))
        assertEquals("Trade, bullish|Direction +34, needs ±18|pos", said("action", "t" to "TRADE_BULL", "sub" to "dir +34 ≥18"))
        assertEquals("Trade, bearish|Direction -20, needs ±18|neg", said("action", "t" to "TRADE_BEAR", "sub" to "dir -20 ≥18"))
        assertEquals("Watch, thin evidence|Coverage 22, needs 50|", said("action", "t" to "WATCH_LOW_COVERAGE", "sub" to "coverage 22 <50"))
        assertEquals("NEW_CALL|some new reason|", said("action", "t" to "NEW_CALL", "sub" to "some new reason"))
        assertEquals("1.27x|Realized 8.1%\nImplied 6.4%|", said("edge", "t" to "1.27x", "sub" to "real 8.1% / imp 6.4%"))
        assertEquals("None||", said("insiderBuys", "t" to "—"))
        assertEquals("—||", said("insiderBuys", "t" to "N/A"))
        assertEquals("-2%|Last report 16 Dec|", said("surprises", "t" to "-2%", "sub" to "-1E from 12/16"))
        assertEquals("Watch||", said("action", "t" to "WATCH_ONLY", "sub" to "|dir| < 12"))
        assertEquals("2.7% above flip 40.10", name("ZQAA").cells.getValue("gex").text)
        val old = plainCell("gex", Json.parseToJsonElement("""{"t":"-0.2% vs flip · 12/15","tone":"neg","levels":[{"kind":"flip","strike":"238.01"}]}""").jsonObject)
        assertEquals(listOf("15 Dec: 0.2% below flip 238.01", "muted"), listOf("t", "tone").map { (old[it] as JsonPrimitive).content })
        val since = plainCell("sinceEr", Json.parseToJsonElement("""{"t":"-11.6%","line":{"at":"12-17 M","to":"12-24 M"}}""").jsonObject)
        assertEquals(listOf("17 Dec", "24 Dec"), listOf("at", "to").map { (since.obj("line")!![it] as JsonPrimitive).content })
    }

    @Test fun aSentenceOfV1LosesItsCodeNamesAndIssueNumbers() {
        mapOf(
            "OptVol" to "Option volume", "OI (Open Interest)" to "Open interest", "\$Vol (call)" to "Option premium (call)",
            "No flow data, waiting for ThetaData (#2018 flow)" to "No flow data, waiting for ThetaData",
            "R2, R3 and R7 have no vote (0%), R5 is a tag" to "EPS, Financials and Accounting have no vote (0%), Positioning is a tag",
            "levels of the evening of 2026-12-16" to "levels of the evening of 16 Dec 2026",
            "the NRC score and its tier" to "the tier score and its tier", "card.rule_audit (R2)" to "The result of the EPS rule", "2026-09-30: 1.2 vs 1.1 (alphavantage/earnings)" to "30 Sep 2026: 1.2 vs 1.1",
            "|dir| ≥ 18 and coverage ≥ 50%. Options or shares is not said: no test showed a way to choose." to "Direction strength ≥ 18 and coverage ≥ 50%. Options or shares is not said: no test showed a way to choose.",
            "score WATCH_LOW_COVERAGE below 50" to "score Watch, thin evidence below 50", "N/A (Advanced+ feeds est)" to "—",
        ).forEach { (from, to) -> assertEquals(to, told(from)) }
        val card = name("ZQAA").card
        val texts = card.rules.flatMap { listOf(it.rule, it.role, it.why) } + card.radar.map { it.first } + card.tiles.map { it.note } + page.names.flatMap { n -> n.cells.values.flatMap { it.tips } } + page.help + page.gates.flatten().map { it.text }
        assertEquals(emptyList<String>(), texts.filter { Regex("""[A-Z]+_[A-Z]+|\bR[1-8]\b|\bNRC\b|\bOptVol\b|\bOI\b|[$]Vol|#\d{3}""").containsMatchIn(it) })
    }

    @Test fun thePageSaysTheTradeCallsFirstAndWhoWasLeftOut() {
        assertEquals("2 of 6 companies have a trade call", earnLead(page.names))
        assertEquals("None of the 4 companies has a trade call", earnLead(page.names.filter { it.cells.getValue("action").call.isEmpty() }))
        assertEquals("The one company here has no trade call", earnLead(listOf(name("ZQCC"))))
        assertEquals("2 bullish, 1 bearish, 3 neutral, 2 on a watch list. 41 report, 35 were left out (22 on option volume, 13 on open interest).", earnUnderLead(page))
    }

    // ── which names, in which order ──

    @Test fun theChipsAndTheFourFiltersNarrowTheRowsAndTheCounts() {
        fun left(f: FilterState) = shown(f).flatMap { it.names }.map { it.ticker }
        assertEquals(listOf("ZQAA", "ZQDD"), left(FilterState(rules = setOf("score6"))))
        assertEquals(listOf("ZQAA"), left(FilterState(rules = setOf("score6", "wl"))))
        assertEquals(listOf("ZQAA", "ZQEE"), left(FilterState(index = "SP500")))
        assertEquals(listOf("ZQBB"), left(FilterState(q = "bramble")))
        assertEquals(listOf("2/2", "0/3", "0/1"), shown(FilterState(rules = setOf("score6"))).map { it.count })
    }

    @Test fun aSectionV1FoldsIsClosedUntilASearchFindsANameInIt() {
        val sections = SAMPLE.obj("page")!!.objects("sections").mapIndexed { i, s -> if (i == 5) JsonObject(s + ("closed" to JsonPrimitive(true))) else s }
        val p = parseEarnings(JsonObject(SAMPLE.obj("page")!! + ("sections" to JsonArray(sections))).toString().encodeToByteArray()).page!!
        fun closed(q: String) = earnShown(p, FilterState(q = q), null, NOW).map { it.closed }
        assertEquals(listOf(false, false, true), closed(""))
        assertEquals("ZQBB stands in it", List(3) { false }, closed("bramble"))
        assertEquals(listOf(false, false, true), closed("nothing"))
        assertTrue("No section of the page is folded without v1's word", shown().none { it.closed })
    }

    @Test fun anEarningsWeekFromASavedViewIsNotReadHere() {
        val week = FilterState(earn = "0", earnFilter = true)
        assertEquals(listOf("2", "3", "1"), shown(week).map { it.count })
        assertTrue(earnBar(page, week, NOW).none { it.on || it.id == "earnings" })
    }

    @Test fun aSortGoesByV1sNumbersAndAMissingOneIsLastEitherWay() {
        assertEquals("ADEBFC", order("score", desc = true))
        assertEquals("FBEDAC", order("score", desc = false))
        assertEquals("ADB", order("edge", desc = true).take(3))
        assertEquals("FEDCBA", order("ticker", desc = true))
        assertEquals("A column v1 does not sort by leaves its order", "ADCEFB", order("sector", desc = true))
        assertTrue("sector" !in earnColumns(page).map { it.key } && "datetime" in earnColumns(page).map { it.key })
    }

    // ── an open name ──

    @Test fun anOpenNameHasV1sDrawer() {
        val a = name("ZQAA").card
        assertEquals(listOf("Action", "Direction", "Confidence"), a.tiles.map { it.label })
        assertEquals("EPS Financials Volatility Positioning Macro Accounting Sentiment", a.rules.joinToString(" ") { it.rule })
        assertEquals("Positioning is a tag and Macro a warning: they stand at 0", listOf(0.0, 0.0), a.radar.filter { it.first.substringBefore(" ") in setOf("Positioning", "Macro") }.map { it.second })
        assertEquals(setOf("4", "8"), a.figures.keys)
        assertEquals("Over-implied rate", a.figures.getValue("8").move.last().first)
        assertTrue(name("ZQCC").card.let { it.radar.isEmpty() && it.quarters.isEmpty() })
        assertEquals("A name without quarters lists its averages, as v1", listOf("—", "not stored", "Insufficient history"), name("ZQCC").card.figures.getValue("8").move.map { it.second })
    }

    @Test fun theChartsHoldTheQuartersAndAnAwaitedRevenueIsNoBar() {
        val q = name("ZQDD").card.quarters
        val revenue = earnRevenue(q)
        assertEquals(listOf("Actual", "Consensus"), revenue.series.map { it.first })
        assertNull(revenue.values.last())
        assertEquals("A figure is the server's: \$1.50B, not \$1.5B", "\$1.50B", revenue.saidAt("Actual", revenue.values, null))
        assertEquals("No estimate, no second series", listOf("Actual"), earnRevenue(name("ZQAA").card.quarters).series.map { it.first })
        assertEquals("\$1.33" to 1.33, q.last().said("eps") to earnEps(q).values.last())
        assertEquals("pos" to true, q.last().let { it.moveTone to it.over })
        assertEquals("An even quarter has no colour", "", q[3].moveTone)
    }

    @Test fun theMoveChartHasV1sSteps() {
        assertEquals(listOf(-10.0, -5.0, 0.0, 5.0, 10.0), earnTicks(12.0))
        assertEquals(listOf(-1.0, -0.5, 0.0, 0.5, 1.0), earnTicks(1.15))
        assertEquals(1.15 * 12.5, earnReach(name("ZQAA").card.quarters), 1e-9)
        assertEquals("Never a scale of nothing", 1.15, earnReach(emptyList()), 1e-9)
    }

    // ── the days of a Fetch ──

    @Test fun theFetchOffersV1sWeeksAndAWholeMonthAtAPress() {
        val months = earnMonths(LocalDate.parse("2026-12-24"))
        assertEquals(listOf("2026-09", "2026-10", "2026-11", "2026-12", "2027-01", "2027-02"), months.map { it.first.toString() })
        val december = months[3].second
        assertEquals("Tuesday the first stands second in its week", listOf(null, "2026-12-01"), december.first().take(2).map { it?.toString() })
        val days = december.flatten().filterNotNull()
        assertEquals(23, days.size)
        val one = toggled(emptySet(), days.take(1))
        val all = toggled(one, days)
        assertEquals(listOf(1, 23, 22, 0), listOf(one.size, all.size, toggled(all, days.take(1)).size, toggled(all, days).size))
    }

    /** The web's sentences (`earnings/FetchDays.tsx`), on the same answers as its test. */
    @Test fun theFetchWindowSaysWhatStandsAndWhatWouldStandAfter() {
        fun answer(names: String, picked: Int, uncovered: Int = 0, kept: String = "null") = parseEarnBefore(
            200, """{"ok":true,"board":{"names":$names,"last_sync":"Thursday 06:35 ET"},"kept":$kept,"picked":{"days":1,"names":$picked,"days_not_covered":$uncovered}}""",
        )
        val one = answer("83", 1, kept = """{"id":"20261224T140205123456Z","names":80,"last_sync":""}""")
        assertEquals("On the board now: 83 companies, last sync Thursday 06:35 ET.", one.stands)
        assertEquals("A Fetch for today replaces them with at most 1 company.", one.comes("today"))
        assertEquals(listOf(true, "80 companies", "20261224T140205123456Z"), listOf(one.loses, one.kept!!.said, one.kept!!.id))
        assertEquals("A Fetch for the 2 picked days replaces them with at most 90 companies.", answer("83", 90).comes("the 2 picked days"))
        val none = answer("83", 0, uncovered = 1)
        assertEquals("The stored calendar has no report for today. A Fetch leaves the board as it is. The stored calendar does not reach 1 of these days.", none.comes("today"))
        assertEquals(listOf(false, null), listOf(none.loses, none.kept))
        assertEquals("The board shows no company now.", answer("0", 3).stands)
        assertTrue(answer("null", 3).let { it.loses && "a page of an older version" in it.stands })
        assertEquals(listOf("the store is locked", "HTTP 502"), listOf(parseEarnBefore(500, """{"ok":false,"error":"the store is locked"}""").down, parseEarnBefore(502, "<html>").down))
        assertEquals("api/v1/proxy/api/earnings/v2/before-fetch?dates=2026-12-28,2026-12-29", earnBeforePath(listOf("2026-12-28", "2026-12-29")))
    }

    // ── the saved view and the place in the app ──

    @Test fun aSavedViewKeepsWhatOnlyTheWebKnows() {
        val saved = Json.parseToJsonElement(
            """{"tab":"full","page":"gex","window":"4","hidden":["oi"],"sort":{"key":"score","direction":"asc"},"filters":{"index":"SP500","rules":{"bull":true},"q":"forge"}}""",
        ).jsonObject
        val ui = EarningsUiState().apply { show(saved) }
        assertEquals(listOf("full", 4, Sort("score", desc = false), FilterState(rules = setOf("bull"), index = "SP500", q = "forge")), listOf(ui.tab, ui.window, ui.sort, ui.filters))
        val back = ui.capture()
        listOf("tab", "page", "window", "hidden", "sort").forEach { assertEquals(it, saved[it], back[it]) }
        ui.show(null)
        assertEquals(listOf("scan", 8, null, FilterState()), listOf(ui.tab, ui.window, ui.sort, ui.filters))
        assertTrue("page" !in ui.capture())
    }

    @Test fun theBoardIsInMoreAndNoPathStartsARun() {
        assertTrue("Earnings Radar" in DESTS.filterIsInstance<Dest.Group>().first { it.label == "More" }.boards.filter { it.native }.map { it.name })
        assertEquals(listOf("api/v1/proxy/api/earnings/v2", "api/v1/proxy/api/earnings/v2?refresh=1"), listOf(earnPath(), earnPath(again = true)))
    }
}
