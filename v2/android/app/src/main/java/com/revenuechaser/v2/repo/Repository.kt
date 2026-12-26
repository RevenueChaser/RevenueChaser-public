package com.revenuechaser.v2.repo

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn

/** What a screen draws: the newest body it has (from disk or the door), its age, and why it may be old. */
data class Snapshot(
    val body: ByteArray?,
    val savedAtMs: Long?,
    val problem: Problem? = null,
    val detail: String? = null,
    val checked: Boolean = false,
    /** The dashboard's own words for a failed read, null where it gave none. */
    val said: String? = null,
)

/** Cache first: paint the stored copy, then one conditional GET, then paint again only when the bytes moved. */
class Repository(private val store: FileStore, private val door: Door, private val now: () -> Long = System::currentTimeMillis) {

    fun load(key: String, path: String): Flow<Snapshot> = flow {
        val cached = store.read(key)
        if (cached != null) emit(Snapshot(cached.body, cached.savedAtMs))
        when (val f = door.get(path, cached?.etag)) {
            is Fetch.Fresh -> {
                store.write(key, f.body, f.etag)
                emit(Snapshot(f.body, now(), checked = true))
            }
            Fetch.NotModified -> {
                store.touch(key)
                emit(Snapshot(cached?.body, now(), checked = true))
            }
            is Fetch.Failed -> emit(Snapshot(cached?.body, cached?.savedAtMs, f.problem, f.detail, checked = true, said = f.said))
        }
    }.flowOn(Dispatchers.IO)
}
