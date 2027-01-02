package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.repo.parseAutomations
import com.revenuechaser.v2.repo.parseNeeds
import com.revenuechaser.v2.ui.settings.ControlPart
import com.revenuechaser.v2.ui.settings.FilesPart
import com.revenuechaser.v2.ui.settings.HealthRun
import com.revenuechaser.v2.ui.settings.PART_PRESSES
import com.revenuechaser.v2.ui.settings.PartAge
import com.revenuechaser.v2.ui.settings.clock
import com.revenuechaser.v2.ui.settings.loginAddress
import com.revenuechaser.v2.ui.settings.parseControlPart
import com.revenuechaser.v2.ui.settings.parseFilesPart
import com.revenuechaser.v2.ui.settings.parseSample
import com.revenuechaser.v2.ui.settings.samplePath
import com.revenuechaser.v2.ui.settings.seenIn
import com.revenuechaser.v2.ui.settings.stale
import com.revenuechaser.v2.ui.settings.switchRefusal
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.time.Instant

/** The dashboard's two Settings parts, cut to a few files; `test_v2_parts.py` holds its keys to the parts the server builds. */
private val SAMPLE: JsonObject by lazy { Json.parseToJsonElement(File("../../web/src/settings/parts.sample.json").readText()).jsonObject }

private fun answer(part: String, vararg head: Pair<String, JsonPrimitive>) =
    JsonObject(mapOf("ok" to JsonPrimitive(true), "built_at" to JsonPrimitive("2026-10-30T17:31:00+00:00")) + head + SAMPLE.getValue(part).jsonObject).toString().toByteArray()

fun filesSample(): FilesPart = parseFilesPart(answer("files"))!!
fun controlSample(): ControlPart = parseControlPart(answer("control"))!!

class PartsTest {
    private val built = Instant.parse("2026-10-30T17:31:00Z").toEpochMilli()

    @Test fun servingBuildsSayTheModeTheAuditAndTheKeysOwed() {
        val p = filesSample()
        assertEquals("1 of 2 files built on a copy of the live one · 3 key(s) owed a rebuild", p.buildsLine)
        val (prices, spine) = p.builds
        assertEquals("on the live file", prices.mode)
        assertEquals("50 keys · 2026-10-30 03:00", prices.audit)
        assertEquals("2 differ", prices.auditFound)
        assertTrue(prices.differs)
        assertEquals("3", prices.owed)
        assertEquals("built whole · no mode on record", spine.mode)
        assertNull(spine.owed)
    }

    @Test fun servedFileHasItsStepsItsReadersAndItsTables() {
        val f = filesSample().files.first { it.name == "prices.duckdb" }
        assertEquals("8. Price history and actions (WRDS: Compustat, CRSP)", f.steps[0].title)
        assertEquals("WRDS", f.steps[0].from)
        assertEquals("step 8", f.steps[2].from)
        assertEquals("—", f.steps[2].writes)
        assertEquals("checked — · source as of 27 Oct", f.steps[0].checked)
        assertEquals(listOf(false, true), f.readers.map { it.planned })
        assertEquals("asymmetric_growth.duckdb", f.readers[1].alsoReads)
        val (bars, cap) = f.tables
        assertTrue(bars.sampled && bars.built)
        assertEquals(listOf("spine", "Alpaca", null), bars.columns.map { it.from })
        assertFalse(cap.sampled)
        assertEquals(listOf("security_id", "market_cap"), cap.columns.map { it.name })
        val lists = filesSample().boardFiles.first { it.name == "watchlists.duckdb" }
        assertEquals(listOf("Settings"), lists.also)
        assertEquals("text", lists.tables[0].columns[0].type)
    }

    @Test fun controlHasTheGatewayTheFiltersAndEachFilesHealth() {
        val p = controlSample()
        assertEquals("ibkr_login.collect", p.errors.single().where)
        assertTrue(p.gateway.ok && p.gateway.login)
        assertEquals(listOf(true, false, null), p.filters.map { it.on })
        val (never, bars) = p.files[1].datasets
        assertNull(never.coverage!!.share)
        assertNull(never.coverage!!.ok)
        assertEquals(0.97f, bars.coverage!!.share!!, 0f)
        assertEquals(listOf("gap: no bar for 2026-10-27 · XYZW · since 28 Oct"), bars.issues)
        assertEquals(
            listOf(
                HealthRun("2026-10-29 · loaded · as of 2026-10-28 · +5,600 / −2 rows · 12 calls · one session", null),
                HealthRun("2026-10-28 · failed · as of — · — rows · 3 calls", "swap failed: SwapRefused: price_bar_daily has 9.5% fewer rows than the live file"),
            ),
            bars.runs,
        )
        assertNull(parseControlPart("""{"ok":false,"error":"no model"}""".toByteArray()))
        assertNull(parseFilesPart("""{"files":[]}""".toByteArray()))
    }

    @Test fun ageIsTheModelsOwnAndTheStripComesAfterAnHour() {
        val age = filesSample().age!!
        assertEquals("18:31", age.clock(built))
        assertFalse(age.stale(built + 59 * 60_000L))
        assertTrue(age.stale(built + 60 * 60_000L))
        assertFalse("a newer model is on its way", age.copy(rebuilding = true).stale(built + 120 * 60_000L))
        val failed = parseControlPart(answer("control", "stale" to JsonPrimitive(true), "error" to JsonPrimitive("OSError: locked")))!!.age
        assertEquals(PartAge(built, false, "OSError: locked"), failed)
    }

    /** #3069: no newer model comes to a copy that the dashboard could not be asked about. */
    @Test fun aStoredAnswerIsOldAfterAnHourWhateverItsRebuildMarkSays() {
        val age = PartAge(built, true, null)
        val hour = 60 * 60_000L
        val lost = Snapshot(ByteArray(0), built, Problem.TailnetOff, checked = true)
        assertTrue(age.seenIn(lost).stale(built + hour))
        assertTrue(age.seenIn(lost).stale(built + 24 * hour))
        assertFalse(age.seenIn(lost).stale(built + hour - 1))
        assertFalse("a fresh answer keeps its mark", age.seenIn(Snapshot(ByteArray(0), built + 2 * hour, checked = true)).stale(built + 2 * hour))
        assertFalse("and so does the copy while it is being asked about", age.seenIn(Snapshot(ByteArray(0), built)).stale(built + 2 * hour))
    }

    @Test fun aTimeOfAnotherDayHasItsDate() {
        val age = PartAge(built, false, null)
        fun at(now: String) = age.clock(Instant.parse(now).toEpochMilli())
        assertEquals("18:31", at("2026-10-30T22:59:00Z"))
        assertEquals("the day turns in Amsterdam", "30 Oct 18:31", at("2026-10-30T23:00:00Z"))
        assertEquals("30 Oct 2026 18:31", at("2027-01-02T09:00:00Z"))
    }

    @Test fun exampleRowsReadAsWordsAndARefusalSaysWhy() {
        val got = parseSample(200, """{"ok":true,"columns":[{"name":"a"},{"name":"b"}],"rows":[["x",null],[1.5,{"k":1}]]}""").getOrThrow()
        assertEquals(listOf("a", "b"), got.columns)
        assertEquals(listOf(listOf("x", "—"), listOf("1.5", """{"k":1}""")), got.rows)
        assertEquals("the file is locked", parseSample(503, """{"error":"the file is locked"}""").exceptionOrNull()?.message)
        assertEquals("HTTP 504", parseSample(504, "").exceptionOrNull()?.message)
        assertTrue(samplePath("etf", true).endsWith("/sample/etf?cached=1"))
        assertTrue(samplePath("etf", false).endsWith("/sample/etf"))
    }

    @Test fun pressesAreThreeOpenRoutesAndTheLoginOpensOnlyAWebAddress() {
        assertEquals(
            listOf("api/v1/proxy/api/build/switch/{name}", "api/v1/proxy/run/storage-picture", "api/v1/proxy/api/settings/ibkr-login"),
            PART_PRESSES.map { it.path },
        )
        assertTrue(PART_PRESSES.all { it.method == "POST" && it.panel == "v2" })
        assertEquals("https://gateway.invalid/login", loginAddress(200, """{"ok":true,"url":"https://gateway.invalid/login"}""").getOrNull())
        assertTrue(loginAddress(200, """{"ok":true,"url":"intent:#Intent;end"}""").isFailure)
        assertEquals("no login address is set", loginAddress(404, """{"ok":false,"error":"no login address is set"}""").exceptionOrNull()?.message)
        assertNull(switchRefusal(200, """{"ok":true}"""))
        assertEquals("the ops store is busy", switchRefusal(503, """{"ok":false,"error":"the ops store is busy"}"""))
        assertEquals("HTTP 401", switchRefusal(401, ""))
    }

    @Test fun automationKeepsItsLogAndARouteItsExample() {
        val row = parseAutomations(
            """{"ok":true,"available":true,"rows":[{"name":"T","state":"enabled","settings":"catches up a missed run","unit":"rc-t","managed":"system",
               "offpeak_gated":true,"missed_runs":2,"log_path":"/l/T.log","log_tail":["start","done"]}]}""".toByteArray(),
        )!!.rows.single()
        assertEquals(listOf("start", "done"), row.logTail)
        assertEquals("catches up a missed run", row.conditions)
        assertEquals(2, row.missedRuns)
        assertTrue(row.offpeak)
        val needs = parseNeeds("""{"catalog":[],"routes":[{"method":"GET","path":"/needs","what":"the catalog","example":"/needs"}]}""".toByteArray())!!
        assertEquals("/needs", needs.routes.single().example)
    }
}
