package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.JobEnd
import com.revenuechaser.v2.repo.runJob
import com.revenuechaser.v2.repo.runRefresh
import com.revenuechaser.v2.ui.BoardFetch
import com.revenuechaser.v2.ui.FetchNow
import com.revenuechaser.v2.ui.SCREEN_KITS
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Test

/** The REFRESH press (D7 = B): v1's job route through the door, then the job polled until it ends. */
class RefreshTest {
    private val server = MockWebServer()

    @Before fun start() = server.start()
    @After fun stop() = server.shutdown()

    private fun door() = Door(server.url("/"), vpnUp = { true })

    @Test fun postsTheFormWithThePanelHeaderThenPollsToDone() = runTest {
        server.enqueue(MockResponse().setResponseCode(202).setBody("""{"ok":true,"job_id":"j1"}"""))
        server.enqueue(MockResponse().setBody("""{"ok":true,"job":{"status":"running"}}"""))
        server.enqueue(MockResponse().setBody("""{"ok":true,"job":{"status":"done"}}"""))
        assertNull(runRefresh(door()))
        val press = server.takeRequest()
        assertEquals("POST", press.method)
        assertEquals("/api/v1/proxy/run/module_fundamentals", press.path)
        assertEquals("v2", press.getHeader("X-RC-Panel"))
        assertEquals("no_fetch=1", press.body.readUtf8())
        assertEquals("application/x-www-form-urlencoded", press.getHeader("Content-Type")?.substringBefore(";"))
        val poll = server.takeRequest()
        assertEquals("GET", poll.method)
        assertEquals("/api/v1/proxy/api/job/j1", poll.path)
        assertEquals(3, server.requestCount)
    }

    @Test fun swingPostsToItsOwnJobRoute() = runTest {
        server.enqueue(MockResponse().setResponseCode(202).setBody("""{"ok":true,"job_id":"j3"}"""))
        server.enqueue(MockResponse().setBody("""{"ok":true,"job":{"status":"done"}}"""))
        assertNull(runRefresh(door(), SCREEN_KITS.getValue("module_swing_potential").job))
        val press = server.takeRequest()
        assertEquals("/api/v1/proxy/run/swing", press.path)
        assertEquals("no_fetch=1", press.body.readUtf8())
    }

    @Test fun aRefusedPressSaysTheDashboardsAnswer() = runTest {
        server.enqueue(MockResponse().setResponseCode(400).setBody("""{"ok":false,"error":"UW token expired"}"""))
        assertEquals("Refresh refused: UW token expired", runRefresh(door()))
        assertEquals(1, server.requestCount)
    }

    @Test fun aFailedJobSaysItsError() = runTest {
        server.enqueue(MockResponse().setResponseCode(202).setBody("""{"ok":true,"job_id":"j2"}"""))
        server.enqueue(MockResponse().setBody("""{"ok":true,"job":{"status":"error","error":"model crashed"}}"""))
        assertEquals("Refresh failed: model crashed", runRefresh(door()))
    }

    @Test fun aPressWithItsOwnWordReportsTheJobsStates() = runTest {
        server.enqueue(MockResponse().setResponseCode(202).setBody("""{"ok":true,"job_id":"j4"}"""))
        server.enqueue(MockResponse().setBody("""{"ok":true,"job":{"status":"queued"}}"""))
        server.enqueue(MockResponse().setBody("""{"ok":true,"job":{"status":"running"}}"""))
        server.enqueue(MockResponse().setBody("""{"ok":true,"job":{"status":"error","error":"no prices"}}"""))
        val states = mutableListOf<String>()
        assertEquals("Compute failed: no prices", runRefresh(door(), "x/variant", word = "Compute") { states += it })
        assertEquals(listOf("queued", "running", "error"), states)
    }

    @Test fun aFetchPostsItsDaysAndHandsBackTheJobsMessage() = runTest {
        server.enqueue(MockResponse().setResponseCode(202).setBody("""{"ok":true,"job_id":"j5"}"""))
        server.enqueue(MockResponse().setBody("""{"ok":true,"job":{"status":"done","message":"No earnings events on 2026-12-25."}}"""))
        val fetch = BoardFetch(door(), "earnings", "dates")
        assertEquals(true, fetch.run(listOf("2026-12-24", "2026-12-25"), pollMs = 1))
        assertEquals(FetchNow(null, "No earnings events on 2026-12-25."), fetch.state.value)
        val press = server.takeRequest()
        assertEquals("/api/v1/proxy/run/earnings", press.path)
        assertEquals("v2", press.getHeader("X-RC-Panel"))
        assertEquals("dates=2026-12-24%2C2026-12-25", press.body.readUtf8())
    }

    @Test fun aFetchThatIsRefusedStartsNothingAndSaysWhy() = runTest {
        server.enqueue(MockResponse().setResponseCode(409).setBody("""{"ok":false,"error":"This board's Fetch is already queued or running.","job_id":"j5"}"""))
        server.enqueue(MockResponse().setResponseCode(403).setBody("""{"detail":"login required"}"""))
        val fetch = BoardFetch(door(), "spxgamma", "date")
        assertEquals(false, fetch.run(listOf("2026-12-22"), pollMs = 1))
        assertEquals(FetchNow(null, "Fetch refused: This board's Fetch is already queued or running.", ok = false), fetch.state.value)
        assertEquals(JobEnd(false, "Fetch refused: login required"), runJob(door(), "spxgamma", mapOf("date" to "2026-12-22"), "Fetch", 1L) {})
        assertEquals("A refused press follows no job", 2, server.requestCount)
    }
}
