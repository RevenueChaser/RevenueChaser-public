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
import java.math.BigDecimal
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

/** The one [Feed.state] the ingest does not send: this phone cannot reach the door, so nothing is known of the feed. */
const val TAILNET_OFF = "tailnet off"
const val TAILNET_SAID = "Tailscale is off on this phone"

/** What the feed is doing, in the ingest's own words (`quotes.ts` `Feed`), or [TAILNET_OFF]. */
data class Feed(
    val state: String,
    val since: String,
    val linesUsed: String,
    val lastError: String,
    val notLive: Map<String, String>,
    /** False on a New York holiday; the door knows the calendar, this phone only the clock. */
    val tradingDay: Boolean = true,
    /** When today's session ends, epoch seconds: 13:00 in New York on a half day. */
    val closes: Long? = null,
    /** The two sessions before today, the newest first (`2026-12-23`): a day's change is measured from the one before it. */
    val prior: Pair<String, String>? = null,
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

    /** As a phone that has just started; for the tests, which share one hub. */
    internal fun reset() {
        _seq.value = 0
        _feed.value = Feed("down", "", "", "", emptyMap())
        reached.value = false
        quotes.clear()
    }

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
                closes = feedObj.long("closes"),
                prior = (feedObj["prior"] as? JsonArray)?.mapNotNull { it.prim()?.takeIf { p -> p.isString }?.content }
                    ?.takeIf { it.size == 2 }?.let { it[0] to it[1] },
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
    fun applyFailure(message: String, state: String = "down") {
        // The calendar still holds while the door is away, as on the web, and so do the names without a line: one missed
        // answer would bring back an old change beside them (#3228).
        _feed.value = _feed.value.copy(state = state, since = "", linesUsed = "", lastError = message)
        reached.value = true
    }

    /** Poll until cancelled: one request at a time; 204 keeps the last frame, a failed poll leaves it to the next.
     * A poll that failed without a VPN is not repeated until the phone has one again (#1766). */
    /** [sym] is the one ticker the screen opened, which also gets its bars, and [flow] that ticker again while its option flow is on screen. */
    suspend fun poll(door: Door, list: String?, board: String?, sym: String? = null, flow: String? = null, metered: () -> Boolean) {
        // Everything is asked for at the start, because another list may hold quotes that do not move, and after a failure:
        // a 204 would leave the down feed made up here on screen (as the web, #2352 F3).
        var all = true
        while (currentCoroutineContext().isActive) {
            val url = buildString {
                append("api/v1/quotes?since=${if (all) 0 else _seq.value}")
                if (!list.isNullOrEmpty()) append("&list=${enc(list)}")
                if (!board.isNullOrEmpty()) append("&board=${enc(board)}")
                if (!sym.isNullOrEmpty()) append("&sym=${enc(sym)}")
                if (!flow.isNullOrEmpty()) append("&flow=${enc(flow)}")
            }
            try {
                val (code, text) = withContext(Dispatchers.IO) { door.getText(url) }
                all = code != 200 && code != 204
                if (code == 200) withContext(Dispatchers.Default) { applyFrame(text) } else if (all) applyFailure("door $code")
            } catch (e: IOException) {
                all = true
                if (door.tailnetOff(e)) {
                    applyFailure("", TAILNET_OFF)
                    door.awaitVpn()
                } else applyFailure("door unreachable")
            }
            delay(if (metered()) 3_000L else 1_000L)
        }
    }
}

/** Until the first answer: a chart just opened does not wait a whole turn for it. */
private const val FIRST_MS = 1_000L
/** A ticker without an answer after this many (a fifth chart, or past the line cap) is asked for at the slow pace. */
private const val FIRST_TRIES = 10

/** A new session is stored once a day; a chart left open shows it within this. */
private const val DAILY_MS = 15 * 60_000L
private const val DAILY_RETRY_MS = 60_000L

/** The stored daily candles of one ticker, read by the dashboard, until cancelled (`bars.ts` `startDaily`). It answers each
 * request at once, so a read without an answer is a fault: [onFailed] hears it, and it is tried again each minute, or as soon
 * as a VPN that was off is back. [onNew] says whether it could read the answer. */
suspend fun pollDaily(door: Door, sym: String, ask: String, onRefused: (String) -> Unit, onFailed: () -> Unit, onNew: suspend (String) -> Boolean) {
    while (currentCoroutineContext().isActive) {
        val read = try {
            val (code, text) = withContext(Dispatchers.IO) { door.getText("api/v1/proxy/api/live/v2/daily?ticker=${enc(sym)}$ask") }
            if (code == 400) onRefused(runCatching { QJSON.parseToJsonElement(text).jsonObject.str("error") }.getOrNull() ?: "door 400")
            code == 400 || code == 200 && onNew(text)
        } catch (_: IOException) {
            false
        }
        if (!read) {
            onFailed()
            if (!door.hasVpn()) { door.awaitVpn(); continue }
        }
        delay(if (read) DAILY_MS else DAILY_RETRY_MS)
    }
}

/** Poll what the ingest stored for one ticker, `bars` or `flow`, until cancelled (`bars.ts` `startStored`). [onNew] hears
 * every new answer and gives its time back, null for one that could not be read; a failed read keeps the last one on screen,
 * and without a VPN the next one waits for it, as in [QuoteHub.poll]. [ask] goes with every request, and [onRefused] hears
 * why the door does not take it (400). */
suspend fun pollStored(
    door: Door, kind: String, sym: String, everyMs: Long, metered: () -> Boolean, ask: String = "", onRefused: (String) -> Unit = {}, onNew: suspend (String) -> Double?,
) {
    var since = "0"
    var tries = 0
    while (currentCoroutineContext().isActive) {
        tries += 1
        try {
            val (code, text) = withContext(Dispatchers.IO) { door.getText("api/v1/$kind/${enc(sym)}?since=$since$ask") }
            if (code == 200) onNew(text)?.let { since = BigDecimal.valueOf(it).toPlainString() }
            if (code == 400) onRefused(runCatching { QJSON.parseToJsonElement(text).jsonObject.str("detail") }.getOrNull() ?: "door 400")
        } catch (_: IOException) {
            // The feed line above the table already says that the door is away.
            door.awaitVpn()
        }
        delay(if (since == "0" && tries < FIRST_TRIES) FIRST_MS else if (metered()) maxOf(everyMs, 3_000L) else everyMs)
    }
}
