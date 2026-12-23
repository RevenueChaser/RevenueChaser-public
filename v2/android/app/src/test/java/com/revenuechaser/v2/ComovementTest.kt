package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.RefreshState
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.ui.CO_CATCH_TAIL
import com.revenuechaser.v2.ui.CO_LOOSE_NOTE
import com.revenuechaser.v2.ui.CO_NO_MATCH
import com.revenuechaser.v2.ui.CO_RULES
import com.revenuechaser.v2.ui.Choice
import com.revenuechaser.v2.ui.CoGroup
import com.revenuechaser.v2.ui.CoHead
import com.revenuechaser.v2.ui.CoMember
import com.revenuechaser.v2.ui.CoRun
import com.revenuechaser.v2.ui.CoSetting
import com.revenuechaser.v2.ui.CoState
import com.revenuechaser.v2.ui.FilterRow
import com.revenuechaser.v2.ui.FilterState
import com.revenuechaser.v2.ui.applyScreenerView
import com.revenuechaser.v2.ui.arr
import com.revenuechaser.v2.ui.coBar
import com.revenuechaser.v2.ui.coBetaWarning
import com.revenuechaser.v2.ui.coCatch
import com.revenuechaser.v2.ui.coChips
import com.revenuechaser.v2.ui.coComposition
import com.revenuechaser.v2.ui.coCount
import com.revenuechaser.v2.ui.coFind
import com.revenuechaser.v2.ui.coFoot
import com.revenuechaser.v2.ui.coFoundText
import com.revenuechaser.v2.ui.coGroupOf
import com.revenuechaser.v2.ui.coJoined
import com.revenuechaser.v2.ui.coLevel
import com.revenuechaser.v2.ui.coLooseText
import com.revenuechaser.v2.ui.coMarked
import com.revenuechaser.v2.ui.coMove
import com.revenuechaser.v2.ui.coMoveAgainst
import com.revenuechaser.v2.ui.coMovesWith
import com.revenuechaser.v2.ui.coNameLines
import com.revenuechaser.v2.ui.coNoise
import com.revenuechaser.v2.ui.coOosText
import com.revenuechaser.v2.ui.coPartPath
import com.revenuechaser.v2.ui.coPass
import com.revenuechaser.v2.ui.coPlural
import com.revenuechaser.v2.ui.coPressed
import com.revenuechaser.v2.ui.coR
import com.revenuechaser.v2.ui.coRoute
import com.revenuechaser.v2.ui.coSettingFrom
import com.revenuechaser.v2.ui.coStability
import com.revenuechaser.v2.ui.coTick
import com.revenuechaser.v2.ui.coViewState
import com.revenuechaser.v2.ui.coWhy
import com.revenuechaser.v2.ui.coWords
import com.revenuechaser.v2.ui.filterMeta
import com.revenuechaser.v2.ui.filtersFromJson
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.parseCo
import com.revenuechaser.v2.ui.str
import com.revenuechaser.v2.ui.truthy
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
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
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.time.LocalDate

/** The web's invented Co-movement runs; `v1` is what v1's own page printed for them. */
val CO_SAMPLE: JsonObject by lazy {
    Json.parseToJsonElement(File("../../web/src/comovement/comovement.sample.json").readText()).jsonObject
}

/** One of the sample's runs in the door's envelope. */
fun coEnvelope(run: String, runId: String = "run-1"): String = JsonObject(
    mapOf("run_id" to JsonPrimitive(runId), "data_asof" to JsonPrimitive("2026-12-22T21:00:00Z"), "data" to CO_SAMPLE.obj("runs")!!.obj(run)!!),
).toString()

fun coRunOf(run: String): CoRun = parseCo(coEnvelope(run).encodeToByteArray())!!

private fun strings(l: List<JsonElement>) = l.map { (it as JsonPrimitive).content }

/** Co-movement on the phone (its plan, PR C): every text of v1's page, at every level and under every sample filter. */
class ComovementTest {
    private val now = LocalDate.parse("2026-12-23")
    private val filters = CO_SAMPLE.obj("filters")!!.mapValues { (_, patch) -> filtersFromJson(patch, CO_RULES) }
    private fun v1(run: String) = CO_SAMPLE.obj("v1")!!.obj(run)!!
    private fun o(s: String) = Json.parseToJsonElement(s).jsonObject
    private fun J(vararg items: String) = JsonArray(items.map(::JsonPrimitive))
    private fun orNull(s: String?) = if (s == null) JsonNull else JsonPrimitive(s)

    /** A group as v1's card says it, from the phone's own functions. */
    private fun card(g: CoGroup, head: CoHead, state: FilterState, only: Boolean): JsonObject {
        val residual = head.residual
        val pass = coPass(state, now)
        val held = coStability(g.persist, head.lockReason != null)
        val chips = coChips(g, pass, only)
        val segments = coComposition(g.members)
        val stats = buildList {
            add(J("Tightness", "${coR(g)} | ${coNoise(g, residual)}"))
            if (residual && g.catchPct != null) add(J("Catch-all", coCatch(g) + CO_CATCH_TAIL))
            if (residual) add(J("Stability", listOfNotNull(held.badge, held.text).joinToString(" ")))
            g.last?.let { add(J("Last ${head.setting.horizon}d", "${coMove(it)} ${coMoveAgainst(head)}")) }
        }
        return JsonObject(
            mapOf(
                "label" to JsonPrimitive(g.label),
                "n" to JsonPrimitive(coPlural(g.members.size, "name")),
                "match" to orNull(pass?.let { p -> "${g.members.count { p(it.row) }} of ${g.members.size} match filters" }),
                "tight" to JsonPrimitive(residual && g.mean != null && g.mean >= head.tightR),
                "segs" to J(*segments.map { it.text }.toTypedArray()),
                "panels" to JsonArray(
                    segments.map { s ->
                        J(s.title, *s.industries.map { i -> "${i.name} · ${i.rows.size}: ${i.rows.joinToString(", ") { "${it.ticker} ${it.name}" }}" }.toTypedArray())
                    },
                ),
                "bar" to JsonPrimitive("${Math.round(coBar(g.mean) * 100)}%"),
                "tick" to orNull(coTick(g, residual)?.let { "${Math.round(it * 100)}%" }),
                "stats" to JsonArray(stats),
                "chips" to J(
                    *chips.map { c ->
                        listOfNotNull(
                            c.member.row.ticker, if (coJoined(c.member, g, residual)) "fringe" else null, if (c.dim) "dim" else null,
                            if (coMarked(c.member.row, state, now)) "earn" else null,
                        ).joinToString(" ")
                    }.toTypedArray(),
                ),
                "more" to orNull(if (chips.size > 18) "show all ${chips.size} names" else null),
                "foot" to J(*coFoot(g, state, residual).toTypedArray()),
            ),
        )
    }

    @Test fun theBoardSaysWhatV1sPageSays() {
        var states = 0
        for (run in listOf("residual", "raw", "short")) {
            val view = coRunOf(run).view!!
            val head = view.head
            val said = v1(run).arr("cards").map { it.jsonObject }
            for (state in v1(run).arr("states").map { it.jsonObject }) {
                val at = "$run, level ${state.str("cut")}, filter ${state.str("filter")}, only ${state.truthy("only")}"
                val f = filters.getValue(state.str("filter")!!)
                val level = coLevel(view, state.str("cut")!!, coPass(f, now))
                assertEquals(at, state.str("count"), coCount(level))
                assertEquals(at, state.str("warn"), coBetaWarning(level.shown, head))
                assertEquals(at, state.str("oos"), coOosText(head, state.str("cut")!!))
                assertEquals(at, state.str("empty"), if (level.groups == 0) CO_NO_MATCH else null)
                val want = state.arr("cards").map { said[(it as JsonPrimitive).content.toInt()] }
                val drawn = level.shown.map { card(it, head, f, state.truthy("only")) }
                assertEquals(at, want.filter { "quiet" !in it }, drawn)
                val quiet = want.firstOrNull { "quiet" in it }
                assertEquals(at, quiet != null, level.loose.isNotEmpty())
                if (quiet != null) {
                    assertEquals(at, quiet.str("quiet"), coLooseText(level.loose.size, head.etf))
                    assertEquals(at, quiet.str("note"), CO_LOOSE_NOTE)
                    assertEquals(at, strings(quiet.arr("chips")), level.loose.map { it.row.ticker })
                }
                states++
            }
        }
        assertTrue("$states states", states > 20)
    }

    @Test fun findsANameWithItsGroupAndTheNamesItMovesWith() {
        for (run in listOf("residual", "raw", "short")) {
            val view = coRunOf(run).view!!
            for ((ticker, said) in v1(run).obj("finds")!!) {
                val row = view.names.first { it.ticker == ticker }
                val group = coGroupOf(view, view.head.cuts[1], ticker)!!
                assertEquals(strings((said as JsonArray).toList()), listOf(coFoundText(row, group, view.head.cutWords[1]), coMovesWith(view, ticker)))
            }
        }
    }

    @Test fun saysEachNamesTooltip() {
        val view = coRunOf("residual").view!!
        val themes = filterMeta(view.head.filters).themes
        val members = view.groups.filter { it.cut == view.head.cuts[1] }.flatMap { it.members }
        assertEquals(
            v1("residual").obj("names")!!.mapValues { (_, lines) -> strings((lines as JsonArray).toList()) },
            members.associate { it.row.ticker + (if (it.core == false) "*" else "") to coNameLines(it, themes, now) },
        )
    }

    @Test fun anEmptyRunAndARunWithoutAHeadAreNotErrors() {
        val empty = coRunOf("empty").view!!
        assertEquals(0, empty.names.size)
        assertEquals(strings(v1("empty").values.toList()), listOf(empty.head.emptyText))
        assertNull(parseCo("""{"run_id":"r","data":{"clusters":[]}}""".encodeToByteArray())!!.view)
        assertNull(parseCo("""{"error":"no envelope"}""".encodeToByteArray()))
    }

    @Test fun findListsThePassingNamesAndCountsTheHiddenOnes() {
        val view = coRunOf("residual").view!!
        val semis = coPass(filters.getValue("semis"), now)
        assertEquals(emptyList<String>() to listOf("No matches", "1 more match but are hidden by your filters"), coFind(view, semis, "gold"))
        assertEquals("PRSW", coFind(view, null, " PRSW ").first.first().ticker)
        assertEquals(emptyList<FilterRow>() to emptyList<String>(), coFind(view, null, " "))
    }

    private fun group(id: String, n: Int) = CoGroup(
        id, "1", id, 0.4, null, null, false, null, null,
        List(n) { CoMember(FilterRow("$id$it", "", emptyList(), null, null, null, null, emptyList(), null, emptyMap()), true) },
    )

    @Test fun warnsAboveFortyPercentNotAtIt() {
        val raw = coRunOf("raw").view!!.head
        assertNull(coBetaWarning(listOf(group("a", 4), group("b", 3), group("c", 3)), raw))
        assertTrue(coBetaWarning(listOf(group("a", 5), group("b", 4), group("c", 3)), raw)!!.contains("a holds 5 of 12 names (42%)"))
        assertNull(coBetaWarning(listOf(group("a", 9)), coRunOf("residual").view!!.head))
    }

    @Test fun explainsANameThatWasEarnedAndANumberThatWasNot() {
        assertEquals("Named Gold 67%, ×9.0: the share and ×lift in the name are against all grouped names at this level (BH q < 0.01).", coWhy("Gold 67%, ×9.0"))
        assertTrue(coWhy("Cluster 3").contains("keeps a neutral number"))
    }

    @Test fun aSettingIsAPartARouteAndWords() {
        val s = CoSetting("stock", "spy", 5, 252)
        assertEquals("api/v1/boards/module_comovement/part/co-v-stock-spy-5-252", coPartPath(s))
        assertEquals("module_comovement/variant/stock/spy/5/252", coRoute(s))
        assertEquals("Stocks · S&P 500 SPY · 5d · 1y", coWords(s, coRunOf("residual").view!!.head.controls))
        assertEquals(s.copy(benchmark = "off"), coPressed(s, "market", "off", 126))
        assertEquals(s.copy(view = "etf"), coPressed(s, "view", "etf", 126))
        assertEquals(s.copy(window = 126), coPressed(s, "window", "126", 126))
        assertEquals(s.copy(horizon = 1, window = 42), coPressed(s, "window", "42", 126))
    }

    @Test fun aSavedViewGoesBothWaysAndABadSettingIsRefused() {
        val s = CoSetting("stock", "spy", 5, 252)
        val f = FilterState(gics = Choice("Technology", "Technology", 1))
        val saved = coViewState(f, s, 2, true)
        assertEquals(setOf("filters", "setting", "level", "only", "sort"), saved.keys)
        assertEquals(s, coSettingFrom(saved["setting"]))
        assertEquals(f, applyScreenerView(saved, CO_RULES).filters)
        assertNull(coSettingFrom(coViewState(f, null, 0, false)["setting"]))
        for (bad in listOf(
            "{}", """{"view":"../x","benchmark":"spy","horizon":5,"window":252}""", """{"view":"stock","benchmark":"spy","horizon":1.5,"window":252}""",
            """{"view":"stock","benchmark":"spy","horizon":5,"window":-1}""", """{"view":"stock","benchmark":"SPY","horizon":5,"window":252}""",
        )) assertNull(bad, coSettingFrom(o(bad)))
    }
}

/** The setting flow against a door that answers like the server: a part of the run, or a job that writes it. */
class ComovementStateTest {
    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()
    private val raw = CoSetting("stock", "off", 5, 252)

    /** The run each address serves now; absent is a 404. [onRun] is what the job writes when it is done. */
    private val served = mutableMapOf<String, String>()
    private var onRun: () -> Unit = {}
    private var refusal: String? = null
    private val asked = mutableListOf<String>()

    @Before fun start() {
        served[BOARD] = coEnvelope("residual")
        server.dispatcher = object : Dispatcher() {
            private var polls = 0
            override fun dispatch(request: RecordedRequest): MockResponse = synchronized(asked) {
                val path = request.path!!.removePrefix("/")
                asked += "${request.method} $path"
                when {
                    request.method == "POST" && refusal != null -> MockResponse().setResponseCode(409).setBody("""{"ok":false,"error":"$refusal"}""")
                    request.method == "POST" -> MockResponse().setResponseCode(202).setBody("""{"ok":true,"job_id":"j1"}""").also { polls = 0 }
                    "api/job/" in path && polls++ == 0 -> MockResponse().setBody("""{"ok":true,"job":{"status":"running"}}""")
                    "api/job/" in path -> MockResponse().setBody("""{"ok":true,"job":{"status":"done"}}""").also { onRun() }
                    else -> served[path]?.let { MockResponse().setBody(it) } ?: MockResponse().setResponseCode(404).setBody("{}")
                }
            }
        }
        server.start()
    }

    @After fun stop() = server.shutdown()

    private fun state(): CoState {
        val door = Door(server.url("/"), vpnUp = { true })
        return CoState(door, Repository(FileStore(tmp.newFolder()), door), pollMs = 1)
    }

    private fun posts() = asked.count { it.startsWith("POST") }
    private fun CoState.shown() = pick.value.shown(board.parsed.value)!!.head.setting

    @Test fun aSettingWithAPartIsShownWithoutAJob() = runTest {
        served[PART] = coEnvelope("raw")
        val s = state().apply { read() }
        s.compute(raw)
        assertEquals(raw, s.shown())
        assertEquals(0, posts())
        // Its own setting again asks for nothing.
        val before = asked.size
        s.compute(s.board.parsed.value!!.view!!.head.setting)
        assertEquals("spy", s.shown().benchmark)
        assertEquals(before, asked.size)
    }

    @Test fun aPressWithoutAPartRunsTheJobThenShowsIt() = runTest {
        onRun = { served[PART] = coEnvelope("raw") }
        val s = state().apply { read() }
        s.compute(raw)
        assertEquals(listOf("GET $BOARD", "GET $PART", "POST api/v1/proxy/run/${coRoute(raw)}", JOB, JOB, "GET $PART"), asked)
        assertEquals(raw, s.shown())
        assertNull(s.pick.value.job)
        assertNull(s.pick.value.note)
    }

    @Test fun aRefusedPressSaysWhyAndLeavesTheBoard() = runTest {
        refusal = "a build is running"
        val s = state().apply { read() }
        s.compute(raw)
        assertEquals("Compute refused: a build is running", s.pick.value.note)
        assertEquals("spy", s.shown().benchmark)
        assertNull(s.pick.value.job)
    }

    @Test fun aSavedViewWithoutAPartSaysSoAndStartsNothing() = runTest {
        val s = state().apply { read() }
        s.want(raw)
        s.read()
        assertEquals(raw to "run-1", s.pick.value.missing)
        assertEquals("spy", s.shown().benchmark)
        assertEquals(0, posts())
        assertEquals("the part is asked for once a run", 1, asked.count { it == "GET $PART" })
        s.want(null)
        assertNull(s.pick.value.missing)
    }

    @Test fun aPartOfANewerRunBringsThatRunIn() = runTest {
        val s = state().apply { read() }
        served[PART] = coEnvelope("raw", "run-2")
        served[BOARD] = coEnvelope("residual", "run-2")
        s.compute(raw)
        assertEquals("run-2", s.board.parsed.value!!.runId)
        assertEquals(raw, s.shown())
        assertEquals(0, posts())
    }

    @Test fun aPartOfAnOlderRunIsNotDrawn() = runTest {
        served[PART] = coEnvelope("raw", "run-0")
        val s = state().apply { read() }
        s.want(raw)
        assertEquals("spy", s.shown().benchmark)
        assertEquals(raw to "run-1", s.pick.value.missing)
        assertEquals("the board is read again once", 2, asked.count { it == "GET $BOARD" })
    }

    @Test fun refreshDropsThePartOfTheOldRun() = runTest {
        served[PART] = coEnvelope("raw")
        val s = state().apply { read() }
        s.compute(raw)
        served.remove(PART)
        onRun = { served[BOARD] = coEnvelope("residual", "run-2") }
        s.press()
        assertTrue("POST api/v1/proxy/run/module_comovement/refresh" in asked)
        assertEquals(RefreshState.Idle, s.refresh.value)
        assertEquals("run-2", s.board.parsed.value!!.runId)
        assertEquals("spy", s.shown().benchmark)
        assertEquals(raw to "run-2", s.pick.value.missing)
    }

    @Test fun aPartThatCannotBeReadIsNamed() = runTest {
        served[PART] = "{}"
        val s = state().apply { read() }
        s.want(raw)
        assertNotNull(s.pick.value.unread)
        assertTrue(s.pick.value.unread!!.startsWith("Could not read Stocks · "))
        assertEquals("spy", s.shown().benchmark)
    }

    @Test fun theReadAgainKeepsTheOpenBoard() = runTest {
        val s = state().apply { read() }
        val before = s.board.parsed.value
        s.read()
        assertSame(before, s.board.parsed.value)
    }

    @Test fun aViewPickedDuringTheJobStays() = runTest {
        val s = state().apply { read() }
        // The board's own setting is picked while the job runs: the same setting as before the press.
        onRun = { served[PART] = coEnvelope("raw"); runBlocking { s.want(null) } }
        s.compute(raw)
        assertEquals("spy", s.shown().benchmark)
        assertNull(s.pick.value.job)
    }

    @Test fun aPartWithoutAHeadIsWrittenAgain() = runTest {
        served[PART] = """{"run_id":"run-1","data":{}}"""
        onRun = { served[PART] = coEnvelope("raw") }
        val s = state().apply { read() }
        s.compute(raw)
        assertEquals(1, posts())
        assertEquals(raw, s.shown())
    }

    private companion object {
        const val BOARD = "api/v1/boards/module_comovement"
        const val PART = "api/v1/boards/module_comovement/part/co-v-stock-off-5-252"
        const val JOB = "GET api/v1/proxy/api/job/j1"
    }
}
