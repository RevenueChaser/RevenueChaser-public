package com.revenuechaser.v2.update

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.io.IOException
import java.security.MessageDigest

private val ReleaseJson = Json { ignoreUnknownKeys = true }

/** `version.json` of the tailnet download page, as home-server `sbin/life-android-apk` writes it. */
@Serializable
data class ReleaseInfo(
    @SerialName("version_name") val versionName: String,
    @SerialName("version_code") val versionCode: Long,
    val commit: String = "",
    val apk: String,
    val sha256: String,
    @SerialName("cert_sha256") val certSha256: String = "",
)

/**
 * The in-app update, as in LifeCycle (avo, 17 Nov 2026: "Değişiklik varsa tekrar APK yapar. Ben telefonda görürüm").
 * Every time the app comes back, it reads `version.json` from the download page; a higher `version_code` than the installed one
 * shows the banner. Install downloads the APK into the app's cache and checks its SHA-256 before Android's installer
 * sees it; Android itself refuses an APK signed with another certificate.
 *
 * The offer is kept in memory only; the next check finds it again. Never fails a board.
 */
class UpdateChecker(
    private val http: OkHttpClient,
    base: String,
    private val installedCode: Long,
    private val now: () -> Long = System::currentTimeMillis,
) {
    private val base: HttpUrl = base.toHttpUrl()
    private val _offer = MutableStateFlow<ReleaseInfo?>(null)
    val offer: StateFlow<ReleaseInfo?> = _offer.asStateFlow()
    private var lastCheckMs = 0L

    /** Whether the last check read the page; false means the About dialog says it could not check. */
    var lastOk = false
        private set

    /**
     * Asks the download page for a release, at most once an hour unless [force] (the About dialog's own check).
     * An unreadable page keeps the last offer.
     */
    suspend fun check(force: Boolean = false): ReleaseInfo? {
        val t = now()
        if (!force && lastCheckMs != 0L && t - lastCheckMs < CHECK_INTERVAL_MS) return _offer.value
        lastOk = false
        val info = try {
            fetchInfo()
        } catch (e: IOException) {
            return _offer.value
        } catch (e: SerializationException) {
            return _offer.value
        } catch (e: IllegalArgumentException) {
            return _offer.value
        } ?: return _offer.value
        lastCheckMs = t // only a page that was read starts the hour; a failed check (no Tailscale yet) retries on the next return
        lastOk = true
        _offer.value = info.takeIf { isNewer(it, installedCode) }
        return _offer.value
    }

    private suspend fun fetchInfo(): ReleaseInfo? = withContext(Dispatchers.IO) {
        val request = Request.Builder().url(base.newBuilder().addPathSegment("version.json").build())
            .header("Cache-Control", "no-cache").get().build()
        http.newCall(request).execute().use { resp ->
            if (resp.code != 200) return@use null
            ReleaseJson.decodeFromString(ReleaseInfo.serializer(), resp.body?.string().orEmpty())
        }
    }

    /** Downloads [info]'s APK into [dir] and returns it once its SHA-256 matches; otherwise throws and leaves no file. */
    suspend fun download(info: ReleaseInfo, dir: File): File = withContext(Dispatchers.IO) {
        require(safeApkName(info.apk)) { "unexpected APK name" }
        require(SHA256.matches(info.sha256.lowercase())) { "unexpected digest" }
        dir.mkdirs()
        dir.listFiles()?.forEach { it.delete() } // one update file at a time
        val part = File(dir, "update.apk.part")
        val done = File(dir, "update.apk")
        try {
            val request = Request.Builder().url(base.newBuilder().addPathSegment(info.apk).build()).get().build()
            val digest = MessageDigest.getInstance("SHA-256")
            http.newCall(request).execute().use { resp ->
                if (resp.code != 200) throw IOException("HTTP ${resp.code}")
                val body = resp.body ?: throw IOException("empty answer")
                body.byteStream().use { input ->
                    part.outputStream().use { out ->
                        val buf = ByteArray(64 * 1024)
                        while (true) {
                            val n = input.read(buf)
                            if (n < 0) break
                            digest.update(buf, 0, n)
                            out.write(buf, 0, n)
                        }
                    }
                }
            }
            val got = digest.digest().joinToString("") { "%02x".format(it) }
            if (got != info.sha256.lowercase()) throw IOException("the file's SHA-256 does not match version.json")
            if (!part.renameTo(done)) throw IOException("could not keep the file")
            done
        } catch (e: Exception) {
            part.delete()
            done.delete()
            throw e
        }
    }

    companion object {
        private const val CHECK_INTERVAL_MS = 60 * 60 * 1000L
        private val APK_NAME = Regex("^(revenuechaser|rc)-[A-Za-z0-9._-]{1,64}\\.apk$")
        private val SHA256 = Regex("^[0-9a-f]{64}$")

        fun isNewer(info: ReleaseInfo, installedCode: Long): Boolean = info.versionCode > installedCode

        /** Only the versioned file names the script publishes; no path, no `..`. */
        fun safeApkName(name: String): Boolean = APK_NAME.matches(name) && ".." !in name
    }
}
