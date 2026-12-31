package com.revenuechaser.v2.repo

import kotlinx.coroutines.delay
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import okhttp3.FormBody
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.io.IOException
import java.net.UnknownHostException
import java.util.concurrent.TimeUnit

/** Why a read of the door failed, in the words the screen shows (plan section 5, "Reach"). */
enum class Problem(val sentence: String) {
    TailnetOff("Tailscale is off on this phone: the door is tailnet only. Showing the last copy."),
    ServerDown("The door on homesrv did not answer. Showing the last copy."),
    NoEnvelope("The server has no envelope for this board yet."),
    Refused("The door refused the read."),
    Unreadable("The server's answer could not be read. Showing the last copy."),
}

sealed interface Fetch {
    data class Fresh(val body: ByteArray, val etag: String?) : Fetch
    data object NotModified : Fetch
    /** [said] is the dashboard's own reason, null where it gave none. */
    data class Failed(val problem: Problem, val detail: String, val said: String? = null) : Fetch
}

/**
 * The one HTTP client of the app: the v2 door's `/api/v1`, gzip (OkHttp's transparent gzip), one conditional GET.
 * [vpnUp] tells "tailnet off" apart from "server down": a failed read with no VPN network is the tailnet.
 */
class Door(
    private val base: HttpUrl,
    private val vpnUp: () -> Boolean,
    private val http: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(15, TimeUnit.SECONDS)
        .build(),
) {
    /** Presses are not retried by OkHttp: a silently repeated POST would run the job twice (#2244). */
    private val pressHttp = http.newBuilder().retryOnConnectionFailure(false).build()

    fun get(path: String, etag: String?): Fetch {
        val request = Request.Builder().url(base.resolve(path)!!).apply {
            if (etag != null) header("If-None-Match", etag)
        }.build()
        return try {
            http.newCall(request).execute().use { r ->
                when {
                    r.code == 304 -> Fetch.NotModified
                    r.isSuccessful -> Fetch.Fresh(r.body!!.bytes(), r.header("ETag"))
                    r.code == 404 -> Fetch.Failed(Problem.NoEnvelope, "HTTP 404", said(r))
                    r.code in 400..499 -> Fetch.Failed(Problem.Refused, "HTTP ${r.code}", said(r))
                    else -> Fetch.Failed(Problem.ServerDown, "HTTP ${r.code}", said(r))
                }
            }
        } catch (e: IOException) {
            Fetch.Failed(if (tailnetOff(e)) Problem.TailnetOff else Problem.ServerDown, e.javaClass.simpleName)
        }
    }

    /** Why a read got no answer. MagicDNS answers *.ts.net only while Tailscale runs, so an unknown host is the tailnet as well. */
    fun tailnetOff(e: IOException): Boolean = !vpnUp() || e is UnknownHostException

    fun hasVpn(): Boolean = vpnUp()

    /** Returns at once while the phone has a VPN network, else when it has one again. It asks the phone, never the door. */
    suspend fun awaitVpn() {
        while (!vpnUp()) delay(1_000L)
    }

    /** What the dashboard says of its refusal: `message` or `error`, then `remedy`. */
    private fun said(r: Response): String? {
        val o = runCatching { Json.parseToJsonElement(r.body!!.string()) as JsonObject }.getOrNull()
        fun word(key: String) = (o?.get(key) as? JsonPrimitive)?.takeIf { it.isString }?.content?.ifEmpty { null }
        return listOfNotNull(word("message") ?: word("error"), word("remedy")).joinToString(" ").ifEmpty { null }
    }

    /** One plain call for a press (D7 = B): a form POST with the panel header when [form] is given, else a GET.
     * Returns the HTTP code and body; an IOException is the caller's to say. */
    fun send(path: String, form: Map<String, String>? = null): Pair<Int, String> {
        val request = Request.Builder().url(base.resolve(path)!!).apply {
            if (form != null) {
                header("X-RC-Panel", "v2")
                post(FormBody.Builder().apply { form.forEach { (k, v) -> add(k, v) } }.build())
            }
        }.build()
        return (if (form != null) pressHttp else http).newCall(request).execute().use { it.code to (it.body?.string() ?: "") }
    }

    /** A JSON press with the panel the dashboard records: no retry, or a removed name could be removed twice. */
    fun postJson(path: String, body: String, panel: String): Pair<Int, String> {
        val request = Request.Builder().url(base.resolve(path)!!)
            .header("Content-Type", "application/json")
            .header("X-RC-Panel", panel)
            .post(body.toRequestBody("application/json".toMediaType()))
            .build()
        return pressHttp.newCall(request).execute().use { it.code to (it.body?.string() ?: "") }
    }

    /** A bare POST with only the panel header (cancel / automation presses): no body, no retry. */
    fun post(path: String, panel: String): Pair<Int, String> {
        val request = Request.Builder().url(base.resolve(path)!!)
            .header("X-RC-Panel", panel)
            .post(ByteArray(0).toRequestBody(null))
            .build()
        return pressHttp.newCall(request).execute().use { it.code to (it.body?.string() ?: "") }
    }

    /** A plain GET with no ETag, for the quote stream's 204 answers. An IOException is the caller's. */
    fun getText(path: String): Pair<Int, String> {
        val request = Request.Builder().url(base.resolve(path)!!).build()
        return http.newCall(request).execute().use { it.code to (it.body?.string() ?: "") }
    }
}
