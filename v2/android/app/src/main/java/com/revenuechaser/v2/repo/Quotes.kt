package com.revenuechaser.v2.repo

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.longOrNull
import java.io.IOException
import java.net.URLEncoder
import java.util.concurrent.ConcurrentHashMap

/** One quote the ingest holds (`quotes.ts` `Quote`): seconds since the epoch, and the ingest's sequence number. */
data class Quote(
    val last: Double?,
    val bid: Double?,
    val ask: Double?,
    val vol: Double?,
    val ts: Double,
    val seq: Long,
)

/** What the feed is doing, in the ingest's own words (`quotes.ts` `Feed`). */
data class Feed(
    val state: String,
    val since: String,
    val linesUsed: String,
    val lastError: String,
    val notLive: Map<String, String>,
)

private val QJSON = Json { ignoreUnknownKeys = true }

private fun JsonElement?.prim(): JsonPrimitive? = this as? JsonPrimitive

private fun JsonObject.str(key: String): String? =
    this[key].prim()?.takeIf { it.isString }?.content

private fun JsonObject.num(key: String): Double? =
    this[key].prim()?.takeIf { !it.isString }?.doubleOrNull

private fun JsonObject.long(key: String): Long? =
    this[key].prim()?.takeIf { !it.isString }?.longOrNull

private fun JsonObject.obj(key: String): JsonObject? = this[key] as? JsonObject

private fun enc(s: String): String = URLEncoder.encode(s, "UTF-8").replace("+", "%20")

/** The live quotes, kept outside Compose (#1765): one poller asks the door, each row observes its own symbol. */
object QuoteHub {
    private val _seq = MutableStateFlow(0L)
    val seq: StateFlow<Long> = _seq
    private val _feed = MutableStateFlow(Feed("down", "", "", "", emptyMap()))
    val feed: StateFlow<Feed> = _feed
    /** `true` once the door answered at all; before that the screen says it is connecting, not that it is down. */
    val reached = MutableStateFlow(false)
    private val quotes = ConcurrentHashMap<String, MutableStateFlow<Quote?>>()

    /** The flow a row observes for one symbol. */
    fun quote(sym: String): StateFlow<Quote?> = quotes.getOrPut(sym) { MutableStateFlow(null) }

    fun currentQuote(sym: String): Quote? = quotes[sym]?.value

    /** Apply one frame from the door. Malformed bodies change nothing and return false. */
    @Synchronized
    fun applyFrame(text: String): Boolean {
        val root = runCatching { QJSON.parseToJsonElement(text).jsonObject }.getOrNull() ?: return false
        val hasSeq = root.containsKey("seq")
        val feedObj = root.obj("feed")
        val quotesObj = root.obj("quotes")
        if (!hasSeq && feedObj == null && quotesObj == null) return false

        val frameSeq = root.long("seq")
        if (frameSeq != null && frameSeq < _seq.value && quotesObj.isNullOrEmpty()) return false
        if (frameSeq != null && frameSeq > _seq.value) _seq.value = frameSeq

        if (feedObj != null) {
            val notLive = mutableMapOf<String, String>()
            feedObj.obj("not_live")?.forEach { (k, v) ->
                val p = v as? JsonPrimitive
                if (p != null && p.isString) notLive[k] = p.content
            }
            _feed.value = Feed(
                state = feedObj.str("state") ?: "down",
                since = feedObj.str("since") ?: "",
                linesUsed = feedObj.str("lines_used") ?: "",
                lastError = feedObj.str("last_error") ?: "",
                notLive = notLive,
            )
        }

        quotesObj?.forEach { (sym, el) ->
            val o = el as? JsonObject ?: return@forEach
            val q = Quote(
                last = o.num("last"),
                bid = o.num("bid"),
                ask = o.num("ask"),
                vol = o.num("vol"),
                ts = o.num("ts") ?: 0.0,
                seq = o.long("seq") ?: 0L,
            )
            val flow = quotes.getOrPut(sym) { MutableStateFlow(null) }
            val old = flow.value
            if (old == null || old.seq < q.seq) flow.value = q
        }
        reached.value = true
        return true
    }

    /** A poll that did not answer 200/204: the feed is away for this screen, said in the feed line. */
    @Synchronized
    fun applyFailure(message: String) {
        _feed.value = Feed(state = "down", since = "", linesUsed = "", lastError = message, notLive = emptyMap())
        reached.value = true
    }

    /** Poll until cancelled: one request at a time; 204 keeps the last frame, a failed poll leaves it to the next. */
    suspend fun poll(door: Door, list: String?, board: String?, metered: () -> Boolean) {
        // The last feed the door itself sent: a 204 after a down feed of ours puts it back (as the web, #2352 F3).
        var doorFeed: Feed? = null
        while (currentCoroutineContext().isActive) {
            val url = buildString {
                append("api/v1/quotes?since=${_seq.value}")
                if (!list.isNullOrEmpty()) append("&list=${enc(list)}")
                if (!board.isNullOrEmpty()) append("&board=${enc(board)}")
            }
            try {
                val (code, text) = withContext(Dispatchers.IO) { door.getText(url) }
                if (code == 200) {
                    // Only a frame that was taken becomes the door's feed: a rejected 200 must not pin a "down" line.
                    if (withContext(Dispatchers.Default) { applyFrame(text) }) doorFeed = _feed.value
                } else if (code == 204) {
                    doorFeed?.let { if (_feed.value !== it) _feed.value = it }
                } else applyFailure("door $code")
            } catch (_: IOException) {
                applyFailure("door unreachable")
            }
            delay(if (metered()) 3_000L else 1_000L)
        }
    }
}
