package com.revenuechaser.v2

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.Repository
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

/** Cache first, one conditional GET (#1766, plan section 5 "Offline / start" and "Reach"). */
class RepositoryTest {
    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()
    private var vpn = true

    @Before fun start() = server.start()
    @After fun stop() = server.shutdown()

    private fun repo(store: FileStore) = Repository(store, Door(server.url("/"), vpnUp = { vpn }))

    @Test fun firstReadSavesBodyAndEtag() = runTest {
        val store = FileStore(tmp.newFolder())
        server.enqueue(MockResponse().setBody("{\"a\":1}").setHeader("ETag", "\"e1\""))
        val out = repo(store).load("b", "api/v1/boards/b").toList()
        assertEquals(1, out.size)                       // nothing on disk, so no cached frame first
        assertEquals("{\"a\":1}", out[0].body!!.decodeToString())
        assertEquals("\"e1\"", store.read("b")!!.etag)
        assertNull(server.takeRequest().getHeader("If-None-Match"))
    }

    @Test fun cachedCopyPaintsFirstThenRevalidates() = runTest {
        val store = FileStore(tmp.newFolder()).apply { write("b", "old".toByteArray(), "\"e1\"") }
        server.enqueue(MockResponse().setResponseCode(304))
        val out = repo(store).load("b", "api/v1/boards/b").toList()
        assertEquals(2, out.size)
        assertEquals(false, out[0].checked)             // the disk copy, before any network answer
        assertArrayEquals("old".toByteArray(), out[1].body)
        assertEquals(true, out[1].checked)
        assertEquals("\"e1\"", server.takeRequest().getHeader("If-None-Match"))
    }

    @Test fun changedBytesReplaceTheCopy() = runTest {
        val store = FileStore(tmp.newFolder()).apply { write("b", "old".toByteArray(), "\"e1\"") }
        server.enqueue(MockResponse().setBody("new").setHeader("ETag", "\"e2\""))
        val out = repo(store).load("b", "api/v1/boards/b").toList()
        assertEquals("new", out.last().body!!.decodeToString())
        assertEquals("new", store.read("b")!!.body.decodeToString())
        assertEquals("\"e2\"", store.read("b")!!.etag)
    }

    @Test fun deadServerKeepsTheCopyAndSaysWhich() = runTest {
        val store = FileStore(tmp.newFolder()).apply { write("b", "old".toByteArray(), "\"e1\"") }
        server.shutdown()
        vpn = true
        val up = repo(store).load("b", "api/v1/boards/b").toList().last()
        assertEquals(Problem.ServerDown, up.problem)
        assertEquals("old", up.body!!.decodeToString())
        vpn = false
        assertEquals(Problem.TailnetOff, repo(store).load("b", "api/v1/boards/b").toList().last().problem)
        assertEquals("old", store.read("b")!!.body.decodeToString())   // a failed read never touches the copy
    }

    @Test fun aRefusalKeepsItsCodeApartFromItsWords() = runTest {
        server.enqueue(MockResponse().setResponseCode(503).setBody("""{"ok":false,"message":"The store is locked.","remedy":"Wait for the build."}"""))
        server.enqueue(MockResponse().setResponseCode(502).setBody("<html>"))
        val store = FileStore(tmp.newFolder())
        assertEquals("HTTP 503" to "The store is locked. Wait for the build.", repo(store).load("b", "x").toList().last().let { it.detail to it.said })
        assertEquals("HTTP 502" to null, repo(store).load("b", "x").toList().last().let { it.detail to it.said })
    }

    @Test fun missingEnvelopeIsNotAnOutage() = runTest {
        server.enqueue(MockResponse().setResponseCode(404))
        assertEquals(Problem.NoEnvelope, repo(FileStore(tmp.newFolder())).load("b", "x").toList().last().problem)
    }
}
