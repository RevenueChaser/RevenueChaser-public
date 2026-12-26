package com.revenuechaser.v2

import androidx.compose.runtime.saveable.SaverScope
import com.revenuechaser.v2.repo.AUTO_BUTTONS
import com.revenuechaser.v2.repo.LLM_CONFIRM_PREFIX
import com.revenuechaser.v2.repo.LLM_RESET_PATH
import com.revenuechaser.v2.repo.LLM_SAVE_PATH
import com.revenuechaser.v2.repo.LlmAnswer
import com.revenuechaser.v2.repo.Pick
import com.revenuechaser.v2.repo.SETTINGS_PRESSES
import com.revenuechaser.v2.repo.SettingsRoutes
import com.revenuechaser.v2.repo.activeJobsFirst
import com.revenuechaser.v2.repo.changesFor
import com.revenuechaser.v2.repo.llmSaveBody
import com.revenuechaser.v2.repo.parseJobs
import com.revenuechaser.v2.repo.parseLlmAnswerText
import com.revenuechaser.v2.repo.parseLlmWriters
import com.revenuechaser.v2.repo.parseLogs
import com.revenuechaser.v2.repo.parseQueue
import com.revenuechaser.v2.repo.picksOf
import com.revenuechaser.v2.repo.queueState
import com.revenuechaser.v2.ui.settings.PART_PRESSES
import com.revenuechaser.v2.ui.settings.PicksSaver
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
        val picks = mapOf("news" to Pick("grok", "grok-4.7"), "vc" to Pick("deepseek", "v4-flash"))
        val saved = with(PicksSaver) { SaverScope { true }.save(picks) }!!
        assertEquals(picks, PicksSaver.restore(saved))
        assertNull(with(PicksSaver) { SaverScope { true }.save(null) })
    }
}
