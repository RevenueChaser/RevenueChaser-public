package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.Repository
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

/** #2352 PD-rc-a-2-F3: a parse that throws ends the read, not the app, and the spinner stops. */
class LaneTest {
    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()

    @Before fun start() = server.start()
    @After fun stop() = server.shutdown()

    @Test fun aThrowingParseIsSaidAndStopsTheSpinner() = runTest {
        server.enqueue(MockResponse().setBody("{\"a\":1}"))
        val repo = Repository(FileStore(tmp.newFolder()), Door(server.url("/"), vpnUp = { true }))
        val lane = Lane<String> { error("bad envelope") }
        lane.run(repo, "b", "api/v1/boards/b")
        assertEquals(false, lane.refreshing.value)
        assertNotNull(lane.failure.value)
        assertNotNull("the read went on past the bad body", lane.snapshot.value)
    }
}
