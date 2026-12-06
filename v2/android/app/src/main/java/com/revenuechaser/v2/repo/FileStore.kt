package com.revenuechaser.v2.repo

import java.io.File

/** One stored answer: the bytes the door sent, its ETag and when it was saved. */
class Stored(val body: ByteArray, val etag: String?, val savedAtMs: Long)

/**
 * The app's own copy of every envelope (plan section 5, "Offline / start"): the HTTP cache cannot paint without the
 * network under `Cache-Control: no-cache`, so the last body and its ETag are plain files the first frame reads.
 */
class FileStore(private val dir: File) {
    private fun body(key: String) = File(dir, "$key.json")
    private fun tag(key: String) = File(dir, "$key.etag")

    fun read(key: String): Stored? {
        val b = body(key)
        if (!b.isFile) return null
        val t = tag(key).takeIf { it.isFile }?.readText()?.ifBlank { null }
        return Stored(b.readBytes(), t, b.lastModified())
    }

    /** Written beside, then renamed over: a crash mid-write keeps the last good copy (never half a file). */
    fun write(key: String, body: ByteArray, etag: String?) {
        dir.mkdirs()
        val tmp = File(dir, "$key.json.tmp")
        tmp.writeBytes(body)
        tag(key).writeText(etag ?: "")
        check(tmp.renameTo(body(key))) { "could not replace ${body(key)}" }
    }

    fun touch(key: String) {
        body(key).setLastModified(System.currentTimeMillis())
    }
}
