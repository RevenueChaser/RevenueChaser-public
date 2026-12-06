package com.revenuechaser.v2.repo

import okhttp3.HttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.IOException
import java.net.UnknownHostException
import java.util.concurrent.TimeUnit

/** Why a read of the door failed, in the words the screen shows (plan section 5, "Reach"). */
enum class Problem(val sentence: String) {
    TailnetOff("Tailscale is off on this phone: the door is tailnet only. Showing the last copy."),
    ServerDown("The door on homesrv did not answer. Showing the last copy."),
    NoEnvelope("The server has no envelope for this board yet."),
    Refused("The door refused the read."),
}

sealed interface Fetch {
    data class Fresh(val body: ByteArray, val etag: String?) : Fetch
    data object NotModified : Fetch
    data class Failed(val problem: Problem, val detail: String) : Fetch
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
    fun get(path: String, etag: String?): Fetch {
        val request = Request.Builder().url(base.resolve(path)!!).apply {
            if (etag != null) header("If-None-Match", etag)
        }.build()
        return try {
            http.newCall(request).execute().use { r ->
                when {
                    r.code == 304 -> Fetch.NotModified
                    r.isSuccessful -> Fetch.Fresh(r.body!!.bytes(), r.header("ETag"))
                    r.code == 404 -> Fetch.Failed(Problem.NoEnvelope, "HTTP 404")
                    r.code in 400..499 -> Fetch.Failed(Problem.Refused, "HTTP ${r.code}")
                    else -> Fetch.Failed(Problem.ServerDown, "HTTP ${r.code}")
                }
            }
        } catch (e: IOException) {
            // MagicDNS answers *.ts.net only while Tailscale runs, so an unknown host is the tailnet as well.
            val tailnet = !vpnUp() || e is UnknownHostException
            Fetch.Failed(if (tailnet) Problem.TailnetOff else Problem.ServerDown, e.javaClass.simpleName)
        }
    }
}
