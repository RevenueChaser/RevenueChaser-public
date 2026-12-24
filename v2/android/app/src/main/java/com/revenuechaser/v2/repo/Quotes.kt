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
    /** False on a New York holiday; the door knows the calendar, this phone only the clock. */
    val tradingDay: Boolean = true,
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
        // An old, empty answer. A feed that is not live is news at any number: Redis was emptied and counts again.
        val bothLive = _feed.value.state == "live" && (feedObj == null || feedObj.str("state") == "live")
        if (frameSeq != null && frameSeq < _seq.value && quotesObj.isNullOrEmpty() && bothLive) return false
        if (frameSeq != null) _seq.value = frameSeq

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
                tradingDay = feedObj["trading_day"].prim()?.booleanOrNull != false,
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
            // Never back to an older quote. A lower number with a later time is new: Redis was emptied and counts again.
            if (old == null || old.seq < q.seq || old.ts < q.ts) flow.value = q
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
    /** [sym] is the one ticker the screen opened, which also gets its bars, and [flow] that ticker again while its option flow is on screen. */
    suspend fun poll(door: Door, list: String?, board: String?, sym: String? = null, flow: String? = null, metered: () -> Boolean) {
        // The last feed the door itself sent: a 204 after a down feed of ours puts it back (as the web, #2352 F3).
        var doorFeed: Feed? = null
        while (currentCoroutineContext().isActive) {
            val url = buildString {
                append("api/v1/quotes?since=${_seq.value}")
                if (!list.isNullOrEmpty()) append("&list=${enc(list)}")
                if (!board.isNullOrEmpty()) append("&board=${enc(board)}")
                if (!sym.isNullOrEmpty()) append("&sym=${enc(sym)}")
                if (!flow.isNullOrEmpty()) append("&flow=${enc(flow)}")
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

/** Until the first answer: a chart just opened does not wait a whole turn for it. */
private const val FIRST_MS = 1_000L
/** A ticker without an answer after this many (a fifth chart, or past the line cap) is asked for at the slow pace. */
private const val FIRST_TRIES = 10

/** Poll what the ingest stored for one ticker, `bars` or `flow`, until cancelled (`bars.ts` `startStored`). [onNew] hears
 * every new answer and gives its time back, as written; a failed read keeps the last one on screen. */
suspend fun pollStored(door: Door, kind: String, sym: String, everyMs: Long, metered: () -> Boolean, onNew: suspend (String) -> String?) {
    var since = "0"
    var tries = 0
    while (currentCoroutineContext().isActive) {
        tries += 1
        try {
            val (code, text) = withContext(Dispatchers.IO) { door.getText("api/v1/$kind/${enc(sym)}?since=$since") }
            if (code == 200) onNew(text)?.let { since = it }
        } catch (_: IOException) {
            // The feed line above the table already says that the door is away.
        }
        delay(if (since == "0" && tries < FIRST_TRIES) FIRST_MS else if (metered()) maxOf(everyMs, 3_000L) else everyMs)
    }
}
