package com.revenuechaser.v2

import androidx.compose.runtime.saveable.SaverScope
import com.revenuechaser.v2.repo.AUTO_BUTTONS
import com.revenuechaser.v2.repo.CalendarInfo
import com.revenuechaser.v2.repo.LLM_CONFIRM_PREFIX
import com.revenuechaser.v2.repo.LLM_RESET_PATH
import com.revenuechaser.v2.repo.LLM_SAVE_PATH
import com.revenuechaser.v2.repo.Level
import com.revenuechaser.v2.repo.LlmAnswer
import com.revenuechaser.v2.repo.NO_BACKUP
import com.revenuechaser.v2.repo.Pick
import com.revenuechaser.v2.repo.SLIDER_START
import com.revenuechaser.v2.repo.SETTINGS_PRESSES
import com.revenuechaser.v2.repo.Saved
import com.revenuechaser.v2.repo.SettingRow
import com.revenuechaser.v2.repo.SettingsRoutes
import com.revenuechaser.v2.repo.activeJobsFirst
import com.revenuechaser.v2.repo.calendarRule
import com.revenuechaser.v2.repo.cells
import com.revenuechaser.v2.repo.changesFor
import com.revenuechaser.v2.repo.countRange
import com.revenuechaser.v2.repo.dayState
import com.revenuechaser.v2.repo.llmSaveBody
import com.revenuechaser.v2.repo.pickProvider
import com.revenuechaser.v2.repo.pickBackup
import com.revenuechaser.v2.repo.backupChoices
import com.revenuechaser.v2.repo.parseFetchExtras
import com.revenuechaser.v2.repo.parseJobs
import com.revenuechaser.v2.repo.parseLlmAnswerText
import com.revenuechaser.v2.repo.parseLlmWriters
import com.revenuechaser.v2.repo.parseLogs
import com.revenuechaser.v2.repo.parseQueue
import com.revenuechaser.v2.repo.parseSourceTest
import com.revenuechaser.v2.repo.picksOf
import com.revenuechaser.v2.repo.queueState
import com.revenuechaser.v2.repo.saveState
import com.revenuechaser.v2.repo.shareWords
import com.revenuechaser.v2.repo.shortDay
import com.revenuechaser.v2.repo.whenWords
import com.revenuechaser.v2.ui.settings.PART_PRESSES
import com.revenuechaser.v2.ui.settings.PicksSaver
import com.revenuechaser.v2.ui.settings.jsonText
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SettingsDataTest {
    @Test fun jobsParseAndActiveFirst() {
        val json = """
            {"ok":true,"jobs":[
              {"id":"j1","module":"module_settings","status":"done","message":"ok","error":null,
               "notes":["one"],"queued_at":"2026-12-18T09:00:00","started_at":"2026-12-18T09:00:01",
               "finished_at":"2026-12-18T09:00:09","phase":null,"cancellable":false,"cancel_requested":false},
              {"id":"j2","module":"module_value_chain","status":"running","message":null,"error":null,
               "notes":[],"queued_at":"2026-12-18T10:00:00","started_at":"2026-12-18T10:00:02",
               "finished_at":null,"phase":"fetch","cancellable":true,"cancel_requested":false},
              {"id":"j3","module":"module_value_chain","status":"queued","message":null,"error":null,
               "notes":[],"queued_at":"2026-12-18T10:01:00","started_at":null,
               "finished_at":null,"phase":null,"cancellable":true,"cancel_requested":false}
            ]}
        """.trimIndent().toByteArray()
        val jobs = parseJobs(json)!!
        assertEquals(listOf("j2", "j3", "j1"), activeJobsFirst(jobs).map { it.id })
        assertTrue(jobs[1].canCancel)
        assertTrue(jobs[2].canCancel)
        assertFalse(jobs[0].canCancel)
        assertEquals(listOf("one"), jobs[0].notes)
        assertEquals("fetch", jobs[1].phase)
        assertNull(parseJobs("""{"jobs":"no"}""".toByteArray()))
    }

    @Test fun queueParsesAndStateWords() {
        val json = """
            {"active":[
              {"id":"q1","dataset":"prices","status":"running","note":null,"requested_at":1766000000.0,
               "requested_by":"ui","params":{"tiers":["A"]}},
              {"id":"q2","dataset":"fundamentals","status":"queued","note":"waiting","requested_at":1766000010.0,
               "requested_by":null,"params":null}
            ],"finished":[
              {"id":"q0","dataset":"prices","status":"done","note":"brought 3 bars","requested_at":1765990000.0,
               "requested_by":"ui","params":{}}
            ]}
        """.trimIndent().toByteArray()
        val q = parseQueue(json)!!
        assertEquals(2, q.active.size)
        assertEquals(1, q.finished.size)
        assertEquals("prices", q.active[0].dataset)

        val running = queueState(q, "q1")
        assertEquals("r", running.tone)
        assertEquals("running", running.text)
        assertTrue(running.again)

        val queued = queueState(q, "q2")
        assertEquals("q", queued.tone)
        assertTrue(queued.text.startsWith("queued"))
        assertTrue(queued.again)

        val done = queueState(q, "q0")
        assertEquals("d", done.tone)
        assertEquals("done · brought 3 bars", done.text)
        assertFalse(done.again)

        assertFalse(queueState(q, "missing").again)
        assertNull(parseQueue("""{"oops":1}""".toByteArray()))
    }

    /** #3217: one reason for 287 keys is one line. */
    @Test fun aQueueNoteSaysAnEqualLineOnce() {
        fun note(text: String) = parseQueue("""{"active":[],"finished":[{"id":"1","dataset":"d","status":"skipped","note":"$text"}]}""".toByteArray())!!.finished[0].note
        val keys = (2..288).joinToString("; ") { "key-$it: its proxy http://127.0.0.1:${8000 + it} is down" }
        assertEquals(
            "nothing new; key-2: its proxy http://127.0.0.1:8002 is down (and 286 more like it); 4 keys resting",
            note("nothing new; $keys; 4 keys resting"),
        )
        assertEquals("brought 3 bars; one name failed", note("brought 3 bars; one name failed"))
        // Days and counts are what such a note says, so they stay.
        val facts = "2026-12-21: no form 4 although EDGAR was open; 2026-12-22: no form 4 although EDGAR was open; T 2019: 2516 rows; T 2020: 0 rows"
        assertEquals(facts, note(facts))
    }

    @Test fun logsParseTail() {
        val json = """
            {"src":"server","run":"current","file":"logs/server.log","exists":true,"size":1832,
             "modified":"2026-12-18T10:00:00","lines":["10:00:00 INFO start","10:00:01 ERROR boom"]}
        """.trimIndent().toByteArray()
        val log = parseLogs(json)!!
        assertEquals("server", log.src)
        assertEquals("current", log.run)
        assertEquals("logs/server.log", log.file)
        assertTrue(log.exists)
        assertEquals(1832L, log.size)
        assertEquals("2026-12-18T10:00:00", log.modified)
        assertEquals(2, log.lines.size)
        assertTrue(log.lines[1].contains("ERROR"))
        assertNull(parseLogs("""{"src":"server"}""".toByteArray()))
    }

    @Test fun llmWritersParseAndSaveFlow() {
        val json = """
            {"ok":true,"paid":["gemini"],"board":"module_settings","jobs":[
              {"job":"news","label":"News","where":"module_news","provider":"ollama","model":"llama3",
               "paid":false,"writer_key":"news.provider","model_key":"news.model","writers":[
                 {"provider":"ollama","label":"Ollama","models":["llama3","qwen3"],"paid":false,
                  "available":true,"missing":null,"selectable":true},
                 {"provider":"gemini","label":"Gemini","models":["gemini-2.5-pro"],"paid":true,
                  "available":false,"missing":"GEMINI_API_KEY","selectable":false}
               ]}
            ]}
        """.trimIndent().toByteArray()
        val card = parseLlmWriters(json)!!
        assertEquals("module_settings", card.board)
        assertEquals(listOf("gemini"), card.paid)
        val job = card.jobs.single()
        assertEquals("news.provider", job.writerKey)
        assertEquals("news.model", job.modelKey)
        assertEquals(2, job.writers.size)
        assertEquals("GEMINI_API_KEY", job.writers[1].missing)

        val picks = picksOf(card.jobs)
        val moved = picks + ("news" to com.revenuechaser.v2.repo.Pick("gemini", "gemini-2.5-pro"))
        val changes = changesFor(card.jobs, moved)
        assertEquals(mapOf("news.provider" to "gemini", "news.model" to "gemini-2.5-pro"), changes)

        val body = llmSaveBody(changes, confirmPaid = false).toString()
        assertTrue(body.contains("\"confirm_paid\":false"))
        assertTrue(body.contains("gemini-2.5-pro"))

        assertNull(parseLlmWriters("""{"ok":false,"error":"no"}""".toByteArray()))
        assertNull(parseLlmWriters("""{"ok":true}""".toByteArray()))
    }

    /** avo, 28 Dec 2026: a second model a job may use while its main one is busy or fails. */
    @Test fun aBackupIsPickedSentAloneAndDroppedWhenTheMainWriterMovesOntoIt() {
        fun writer(id: String) = """{"provider":"$id","label":"$id","models":["$id-1","$id-2"],"paid":false,"available":true,"missing":null,"selectable":true}"""
        val json = """
            {"ok":true,"paid":[],"jobs":[
              {"job":"news","label":"News","where":"module_news","provider":"evren","model":"evren-1","paid":false,
               "writer_key":"NEWS_WRITER","model_key":"NEWS_MODEL","writers":[${writer("evren")},${writer("deepseek")}],
               "backup_provider":"none","backup_model":"none","backup_writers":["evren","deepseek"],
               "backup_writer_key":"NEWS_BACKUP_WRITER","backup_model_key":"NEWS_BACKUP_MODEL","no_backup":""}
            ]}
        """.trimIndent().toByteArray()
        val jobs = parseLlmWriters(json)!!.jobs
        val job = jobs.single()
        val now = picksOf(jobs)["news"]!!
        assertEquals(Pick("evren", "evren-1"), now)
        assertEquals(listOf("deepseek"), backupChoices(job, now).map { it.provider })

        val picked = pickBackup(job, "deepseek", now)
        assertEquals(Pick("evren", "evren-1", "deepseek", "deepseek-1"), picked)
        assertEquals(mapOf("NEWS_BACKUP_WRITER" to "deepseek", "NEWS_BACKUP_MODEL" to "deepseek-1"), changesFor(jobs, mapOf("news" to picked)))
        assertEquals(now, pickBackup(job, NO_BACKUP, picked))
        assertEquals(Pick("deepseek", "deepseek-1"), pickProvider(job, "deepseek", picked))
    }

    @Test fun llmAnswerConfirmAndRefusal() {
        val paidText = "Gemini costs money per token"
        val confirm = parseLlmAnswerText(
            400,
            """{"ok":false,"paid":"$paidText","errors":["$LLM_CONFIRM_PREFIX: news"]}""",
            confirm = false,
        )
        assertTrue(confirm is LlmAnswer.Confirm)
        assertEquals(paidText, (confirm as LlmAnswer.Confirm).paid)

        val withConfirm = parseLlmAnswerText(
            400,
            """{"ok":false,"paid":"$paidText","errors":["$LLM_CONFIRM_PREFIX: news"]}""",
            confirm = true,
        )
        assertTrue(withConfirm is LlmAnswer.Refused)

        val refused = parseLlmAnswerText(500, """{"errors":["door down"]}""", confirm = true)
        assertTrue(refused is LlmAnswer.Refused)
        assertTrue((refused as LlmAnswer.Refused).detail.contains("door down"))

        val saved = parseLlmAnswerText(
            200,
            """{"ok":true,"jobs":[{"job":"news","label":"News","where":"module_news","provider":"gemini",
               "model":"gemini-2.5-pro","paid":true,"writers":[],"writer_key":"news.provider","model_key":"news.model"}]}""",
            confirm = true,
        )
        assertTrue(saved is LlmAnswer.Saved)
        assertEquals("gemini", (saved as LlmAnswer.Saved).jobs.single().provider)
    }

    @Test fun pressListUsesExpectedPanelsAndNoGuardedPath() {
        // Every pressable path is here with the panel its web caller sends.
        assertEquals(
            listOf(
                "v2", "v2", "dashboard", "automations", "v2", "v2",
            ),
            SETTINGS_PRESSES.map { it.panel },
        )
        assertTrue(SETTINGS_PRESSES.all { it.method == "POST" && it.path.startsWith("api/v1/proxy/") })

        // The door's GUARDED routes (v2/door/proxy.py) must never be pressable from the phone.
        val guarded = listOf(
            "api/build/timer",
            "run/module_value_chain",
            "api/watchlist/{kind}/remove/{ticker}",
            "api/watchlist/",
        )
        val allPaths = (SETTINGS_PRESSES + PART_PRESSES).map { it.path } + listOf(LLM_SAVE_PATH, LLM_RESET_PATH)
        allPaths.forEach { path ->
            guarded.forEach { g ->
                assertFalse("GUARDED path reached: $path", path.contains(g))
            }
        }
    }

    @Test fun logsRouteCarriesSrcRunTail() {
        assertEquals("api/v1/proxy/api/logs?src=server&run=current&tail=200", SettingsRoutes.logs("server", "current", 200))
        assertEquals("api/v1/proxy/api/logs?src=output&run=prev&tail=50", SettingsRoutes.logs("output", "prev", 50))
    }

    @Test
    fun `the phone offers no Remove for an automation`() {
        assertFalse(AUTO_BUTTONS.values.flatten().any { it.first == "remove" })
        assertEquals(listOf("disable", "run"), AUTO_BUTTONS["enabled"]!!.map { it.first })
    }

    @Test
    fun `unsaved LLM picks survive a rotation`() {
        val picks = mapOf("news" to Pick("grok", "grok-4.7"), "vc" to Pick("deepseek", "v4-flash", "evren", "evren-1"))
        val saved = with(PicksSaver) { SaverScope { true }.save(picks) }!!
        assertEquals(picks, PicksSaver.restore(saved))
        assertNull(with(PicksSaver) { SaverScope { true }.save(null) })
    }

    // ── the backfill calendar (#3048) ──

    private val bars = CalendarInfo("alpaca/bars", "Alpaca", "from 2016", "2016-01-04", null, emptyList(), false, null, null, null, null, emptyList())
    private fun monthEnds(y: Int) = cells(bars, "2028-12-31", Level.Months(y)).map { it.b.takeLast(2).toInt() }

    /** A month's days: the empty places before the first (Monday is the first column), then its first and last day. */
    private fun days(y: Int, m0: Int): List<Any> {
        val all = cells(bars, "2028-12-31", Level.Days(y, m0))
        val (blank, day) = all.partition { it.blank }
        assertEquals("Each day once, in order", (1..day.size).map { "$it" }, day.map { it.lab })
        return listOf(blank.size, day.first().a, day.last().a)
    }

    @Test fun everyMonthOfTheCalendarEndsOnItsOwnLastDay() {
        assertEquals(listOf(31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31), monthEnds(2026))
        assertEquals("A leap year", 29, monthEnds(2028)[1])
    }

    @Test fun januaryOpensItsDays() = assertEquals(listOf(3, "2026-01-01", "2026-01-31"), days(2026, 0))

    @Test fun aMonthsDaysStandUnderTheirWeekdays() {
        assertEquals(listOf(6, "2026-02-01", "2026-02-28"), days(2026, 1))
        assertEquals(listOf(6, "2026-03-01", "2026-03-31"), days(2026, 2))
        assertEquals(listOf(1, "2026-12-01", "2026-12-31"), days(2026, 11))
        assertEquals(listOf(1, "2028-02-01", "2028-02-29"), days(2028, 1))
    }

    // ── the line beside Save (#3069) ──

    private fun saved(price: Double) = Saved(listOf(SettingRow("MIN_PRICE", "Minimum price", "number", price, 5.0, price != 5.0, 0.0, 50.0, null)), emptyList())

    @Test fun aSavedFilterTheScanDidNotUseWaitsForTheNextScan() {
        assertEquals("The scan ran at the default 5", "next", saveState(0, saved(10.0), SLIDER_START, emptyMap()))
        assertEquals("Defaults saved after a scan at 10", "next", saveState(0, saved(5.0), SLIDER_START, mapOf("MIN_PRICE" to 10.0)))
    }

    @Test fun aSavedFilterTheScanUsedIsTheScansOwn() {
        assertEquals("same", saveState(0, saved(10.0), SLIDER_START, mapOf("MIN_PRICE" to 10.0)))
        assertEquals("same", saveState(0, saved(5.0), SLIDER_START, emptyMap()))
        assertEquals("An older answer does not say what the scan used", "same", saveState(0, saved(10.0), SLIDER_START))
        assertEquals("moved", saveState(1, saved(10.0), SLIDER_START, emptyMap()))
    }

    /** A calendar that only lists its missing days has no names to count. */
    @Test fun theLineUnderTheCalendarCountsNamesOnlyWhereTheCalendarDoes() {
        val sessions = "weekends and market holidays are not sessions"
        assertEquals(sessions, calendarRule(bars))
        assertEquals("$sessions; a day is filled when 98% of the names with a stored price by then have one", calendarRule(bars.copy(namesPerSession = emptyMap())))
    }

    /** #3064: a holiday is no session, and a day is held against the names that could have a price by then. */
    @Test fun aHolidayIsNoSessionAndADayIsHeldAgainstTheNamesOfItsTime() {
        fun calendar(more: String) = parseFetchExtras(
            """{"universe":{},"files":[],"calendars":{"alpaca-bars":{"from":"2026-12-02","names_per_session":{
                "2026-12-02":{"A":100,"E":20,"R":30},"2026-12-03":{"A":50,"E":9}}$more}}}""".toByteArray(),
        )!!.calendars.getValue("alpaca-bars")
        val on = mapOf("A" to true, "R" to true)
        fun states(c: CalendarInfo) = listOf("2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05").map { dayState(c, "2026-12-10", it, on, 130) }
        val c = calendar(""","holidays":["2026-12-04"],"names_possible":{"2026-12-02":{"A":100,"E":20,"R":30},"2026-12-03":{"A":51,"E":400}}""")
        assertEquals(listOf("filled", "filled", "nosess", "nosess"), states(c))
        assertEquals("Fewer than 98 %", "partly", states(calendar(""","names_possible":{"2026-12-03":{"A":60}}"""))[1])
        assertEquals("An answer without the two is read as before", listOf("filled", "partly", "missing", "nosess"), states(calendar("")))
        val n = countRange(c, "2026-12-10", "2026-12-02", "2026-12-05", on, 130)
        assertEquals(listOf(2, 0, 0, 2), listOf(n.filled, n.partly, n.missing, n.offered))
    }

    /** #3157: a bare day reads like every other date; a time keeps its Amsterdam clock. */
    @Test fun aBareDayIsWrittenAsADayAndMonth() {
        val now = java.time.Instant.parse("2026-12-28T12:00:00Z").toEpochMilli()
        assertEquals("24 Dec", whenWords("2026-12-24", now))
        assertEquals("31 Dec 2025", whenWords("2025-12-31", now))
        assertEquals("24 Dec, 10:00", whenWords("2026-12-24T09:00:00+00:00", now))
        assertEquals("not a date", whenWords("not a date", now))
        assertNull(whenWords("", now))
    }

    /** #3208: the Identity card prints its day like the rest of the screen; other values stay as they come. */
    @Test fun aDayInTheIdentityCardReadsLikeEveryOtherDate() {
        assertEquals("31 Dec 2020", jsonText(JsonPrimitive("2020-12-31")))
        assertEquals(listOf("spine/security", "5600", "", "—"), listOf(JsonPrimitive("spine/security"), JsonPrimitive(5600), JsonPrimitive(""), JsonNull).map(::jsonText))
    }

    /** #3290: a kind never tested keeps its sources, and only a full match is said as 100%. */
    @Test fun sourceTestParses() {
        val kinds = parseSourceTest("""{"ok":true,"ran":null,"kinds":[
            {"key":"eps_estimates","name":"EPS estimates","rule":"within 1 cent","unit":"same quarters","state":"agree","share":98.82,
             "compared":2974,"tested":"2026-12-28","why":null,"says":["one feed"],"candidates":["Nasdaq"],"sources":[
              {"name":"Alpha Vantage","role":"first","rhythm":"Mon, Thu, Sun","note":null,"has":4000,"of":5185,"share":null,"reference":true,"closest":false}]},
            {"key":"option_chain","name":"Option chain","rule":"same open interest","unit":"contracts","state":"not tested","share":null,
             "compared":null,"tested":null,"why":"never run","candidates":[],"sources":[]}]}""".toByteArray())!!
        assertEquals(98.82, kinds[0].share!!, 0.0)
        assertEquals("Mon, Thu, Sun", kinds[0].sources.single().rhythm)
        assertTrue(kinds[0].sources.single().reference)
        assertEquals(listOf("one feed"), kinds[0].says)
        assertNull(kinds[1].share)
        assertEquals("never run", kinds[1].why)
        assertNull(parseSourceTest("""{"ok":false,"error":"OSError"}""".toByteArray()))
        assertEquals("98.8%", shareWords(98.82))
        assertEquals("99.9%", shareWords(99.96))
        assertEquals("100%", shareWords(100.0))
        assertEquals("28 Dec", shortDay("2026-12-28"))
    }
}
