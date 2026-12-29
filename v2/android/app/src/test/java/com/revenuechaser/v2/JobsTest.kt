package com.revenuechaser.v2

import com.revenuechaser.v2.repo.JobRow
import com.revenuechaser.v2.repo.OWN_JOBS
import com.revenuechaser.v2.repo.parseJobs
import com.revenuechaser.v2.ui.JobSaid
import com.revenuechaser.v2.ui.JobsLane
import com.revenuechaser.v2.ui.jobWord
import com.revenuechaser.v2.ui.parseFacts
import com.revenuechaser.v2.ui.runLine
import com.revenuechaser.v2.ui.timedWords
import com.revenuechaser.v2.ui.words
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant

fun job(id: String, status: String, module: String = "module_leaps", phase: String? = null, message: String? = null, error: String? = null, stop: Boolean = true, asked: Boolean = false) =
    JobRow(id, module, status, message, error, emptyList(), null, "2026-12-24T09:00:00+00:00".takeIf { status != "queued" }, null, phase, stop, asked, listOf(module))

/** The run line, the badge words and the ends of jobs, as the web's `jobs.test.tsx` has them. */
class JobsTest {
    private val at = Instant.parse("2026-12-24T09:00:00Z").toEpochMilli()

    @After fun forget() = OWN_JOBS.clear()

    @Test fun theRunLineSaysV1sWords() {
        val run = job("a", "running", phase = "scoring")
        assertEquals("Running LEAPS · scoring · 42s", runLine(listOf(run), at + 42_000))
        assertEquals("Running LEAPS · scoring · 2m 5s · +1 more", runLine(listOf(job("b", "queued"), run), at + 125_000))
        assertEquals("Queued behind another job…", runLine(listOf(job("b", "queued")), at))
        assertEquals("Running LEAPS · 0s · stopping at the next safe point", runLine(listOf(job("a", "running", phase = "module_leaps", asked = true)), at))
        assertEquals(listOf("queued", "running…", "stopping…"), listOf(job("b", "queued"), run, job("a", "running", asked = true)).map(::jobWord))
        val parsed = parseJobs("""{"jobs":[{"id":"a","module":"rotation","status":"running","produces":["module_sector_rotation"]}]}""".toByteArray())!!
        assertEquals(listOf("module_sector_rotation"), parsed.single().produces)
    }

    @Test fun anEndIsToldOnceAndOldNewsNever() {
        val lane = JobsLane()
        lane.take(listOf(job("old", "error", error = "yesterday"), job("a", "running")))
        assertNull(lane.said.value)
        lane.take(listOf(job("a", "done", message = "42 names")))
        assertEquals(JobSaid(true, "42 names"), lane.said.value)
        assertEquals(1, lane.done.value.first)
        assertEquals(listOf("a"), lane.done.value.second.map { it.id })
        lane.said.value = null
        lane.take(listOf(job("a", "done", message = "42 names")))
        assertNull(lane.said.value)
        assertEquals(1, lane.done.value.first)
        lane.take(listOf(job("b", "error", error = "the store is locked"), job("c", "cancelled")))
        assertEquals(JobSaid(false, "LEAPS: run failed: the store is locked"), lane.said.value)
        assertEquals("a failed job wrote nothing to read", 1, lane.done.value.first)
    }

    @Test fun aJobThatFellOffTheListHasEndedAndAnOwnOneIsItsScreensToTell() {
        val lane = JobsLane()
        lane.take(listOf(job("a", "running")))
        lane.take(emptyList())
        assertEquals(listOf("a"), lane.done.value.second.map { it.id })
        assertTrue(lane.jobs.value.isEmpty())
        OWN_JOBS += "mine"
        lane.take(listOf(job("mine", "error", error = "no")))
        assertNull(lane.said.value)
    }

    @Test fun aBoardIsReadAgainOnceForAnEndThatWroteItAndIsNotItsOwn() {
        val lane = JobsLane()
        lane.opened("module_leaps")
        lane.take(listOf(job("a", "running"), job("mine", "running")))
        assertEquals("nothing has ended", false, lane.rereads("module_leaps"))
        lane.take(listOf(job("a", "done"), job("mine", "running")))
        assertEquals(true, lane.rereads("module_leaps"))
        assertEquals("the same end again, as after a turn of the phone", false, lane.rereads("module_leaps"))
        OWN_JOBS += "mine"
        lane.opened("module_leaps")
        lane.take(listOf(job("a", "done"), job("mine", "done", message = "said by its screen")))
        assertEquals(false, lane.rereads("module_leaps"))
        assertNull(lane.said.value)
        lane.opened("module_news")
        assertTrue("the screen was left", OWN_JOBS.isEmpty())
        lane.take(listOf(job("b", "done")))
        assertEquals("it wrote another board", false, lane.rereads("module_news"))
    }

    @Test fun theBoardsDataDateAndATimedRunThatDidNotRun() {
        val text = """{"module":"module_leaps","data_as_of":"2026-12-23","last_run":"2026-12-24T03:12:00+01:00",
            "timer":{"name":"RC","last_run":"2026-12-24T12:33:00+01:00","kind":"warn","text":"did not run: no bars for today","on":true}}"""
        val facts = parseFacts("module_leaps", 200, text)!!
        val now = Instant.parse("2027-01-02T08:00:00Z").toEpochMilli()
        assertEquals("Data: 23 Dec · Last run: 24 Dec, 03:12", facts.words(now))
        assertEquals("Data: 23 Dec 2025", facts.copy(dataAsOf = "2025-12-23", lastRun = null).words(now))
        assertEquals(JobSaid(true, "Last timed run: 24 Dec, 12:33 · did not run: no bars for today"), facts.timedWords())
        assertEquals(false, parseFacts("x", 200, text.replace("warn", "red"))!!.timedWords()!!.ok)
        assertNull(parseFacts("x", 200, text.replace("warn", "ok"))!!.timedWords())
        assertEquals("Data: n/a", parseFacts("module_oipd", 200, """{"data_as_of":null,"last_run":null,"timer":null}""")!!.words())
        assertNull(parseFacts("module_oipd", 504, ""))
    }
}
