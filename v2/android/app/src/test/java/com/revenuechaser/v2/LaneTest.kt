package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.Lane
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.Repository
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertSame
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

/** #2352 F3/F4: a throwing parse must not end the app; cancellation still ends the lane. */
class LaneTest {
    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()

    @Before fun start() = server.start()
    @After fun stop() = server.shutdown()

    private fun repo() = Repository(FileStore(tmp.newFolder()), Door(server.url("/"), vpnUp = { true }))

    @Test fun aThrowingParseBecomesAProblemNotACrash() = runTest {
        server.enqueue(MockResponse().setBody("{}"))
        val lane = Lane<String> { error("bad shape") }
        lane.run(repo(), "k", "api/v1/boards/k")
        assertEquals(Problem.Unreadable, lane.snapshot.value?.problem)
        assertEquals("the answer's own reason", "bad shape", lane.snapshot.value?.detail)
        assertFalse(lane.refreshing.value)
    }

    @Test fun cancellationIsRethrown() = runTest {
        server.enqueue(MockResponse().setBody("{}"))
        val lane = Lane<String> { throw CancellationException("gone") }
        try {
            lane.run(repo(), "k", "api/v1/boards/k")
            fail("cancellation was swallowed")
        } catch (_: CancellationException) {
        }
        assertFalse(lane.refreshing.value)
    }

    @Test fun theSameBytesKeepTheSameObject() = runTest {
        repeat(2) { server.enqueue(MockResponse().setBody("{}")) }
        val repo = repo()
        val lane = Lane { bytes -> listOf(bytes.size) }
        lane.run(repo, "k", "api/v1/boards/k")
        val first = lane.parsed.value
        lane.run(repo, "k", "api/v1/boards/k")
        assertSame(first, lane.parsed.value)
    }

    @Test fun aLaneEmptiedByItsScreenIsFilledAgainFromTheSameBytes() = runTest {
        repeat(2) { server.enqueue(MockResponse().setBody("{}")) }
        val repo = repo()
        val lane = Lane { bytes -> listOf(bytes.size) }
        lane.run(repo, "k", "api/v1/boards/k")
        lane.parsed.value = null
        lane.run(repo, "k", "api/v1/boards/k")
        assertEquals(listOf(2), lane.parsed.value)
    }
}
