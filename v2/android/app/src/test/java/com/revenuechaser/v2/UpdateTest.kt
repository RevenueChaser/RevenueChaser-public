package com.revenuechaser.v2

import com.revenuechaser.v2.update.ReleaseInfo
import com.revenuechaser.v2.update.UpdateChecker
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.security.MessageDigest

class UpdateTest {
    @get:Rule
    val tmp = TemporaryFolder()

    @Test
    fun `only the file names life-android-apk publishes for this app are fetched`() {
        assertTrue(UpdateChecker.safeApkName("revenuechaser-0.1.0-5e8a508.apk"))
        assertTrue(UpdateChecker.safeApkName("rc-0.1.0-5e8a508.apk"))
        assertFalse(UpdateChecker.safeApkName("homesrv-0.1.0-5e8a508.apk"))
        assertFalse(UpdateChecker.safeApkName("../revenuechaser-x.apk"))
        assertFalse(UpdateChecker.safeApkName("revenuechaser-a/../b.apk"))
    }

    @Test
    fun `a higher version code is an update`() {
        val r = ReleaseInfo("0.1.0-x", 30000, "", "revenuechaser-0.1.0-x.apk", "0".repeat(64))
        assertTrue(UpdateChecker.isNewer(r, 29999))
        assertFalse(UpdateChecker.isNewer(r, 30000))
    }

    @Test
    fun `version json is parsed`() = runBlocking {
        val server = MockWebServer()
        server.enqueue(
            MockResponse().setBody(
                """{"version_name":"1.2.3-abc","version_code":42,"commit":"abc","apk":"revenuechaser-1.2.3-abc.apk","sha256":"${"a".repeat(64)}"}""",
            ),
        )
        server.start()
        try {
            val checker = UpdateChecker(OkHttpClient(), server.url("/").toString(), installedCode = 1)
            val offer = checker.check()
            val req = server.takeRequest()
            assertTrue(req.path == "/version.json")
            assertTrue(offer?.versionName == "1.2.3-abc")
            assertTrue(offer?.versionCode == 42L)
        } finally {
            server.shutdown()
        }
    }

    @Test
    fun `a sha mismatch installs nothing`() = runBlocking {
        val server = MockWebServer()
        val bytes = "not the apk".toByteArray()
        val digest = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
        val wrong = if (digest.startsWith("0")) "1" + digest.drop(1) else "0" + digest.drop(1)
        server.enqueue(MockResponse().setBody(bytes.toString(Charsets.UTF_8)))
        server.start()
        try {
            val checker = UpdateChecker(OkHttpClient(), server.url("/").toString(), installedCode = 1)
            val info = ReleaseInfo("1.2.3", 42, "", "revenuechaser-1.2.3.apk", wrong)
            val dir = File(tmp.root, "updates")
            val failed = runCatching { checker.download(info, dir) }.isFailure
            assertTrue(failed)
            assertFalse(File(dir, "update.apk").exists())
            assertFalse(File(dir, "update.apk.part").exists())
        } finally {
            server.shutdown()
        }
    }

    @Test
    fun `a failed check does not start the hour`() = runBlocking {
        val server = MockWebServer()
        server.enqueue(MockResponse().setResponseCode(502))
        server.enqueue(
            MockResponse().setBody(
                """{"version_name":"1.2.3-abc","version_code":42,"apk":"revenuechaser-1.2.3-abc.apk","sha256":"${"a".repeat(64)}"}""",
            ),
        )
        server.start()
        try {
            val checker = UpdateChecker(OkHttpClient(), server.url("/").toString(), installedCode = 1, now = { 1_000L })
            assertTrue(checker.check() == null)
            assertFalse(checker.lastOk)
            assertTrue(checker.check()?.versionCode == 42L) // same minute, not throttled
            assertTrue(checker.lastOk)
            assertTrue(server.requestCount == 2)
            checker.check() // now throttled: no third request
            assertTrue(server.requestCount == 2)
        } finally {
            server.shutdown()
        }
    }
}
