package com.revenuechaser.v2.repo

import kotlinx.coroutines.Dispatchers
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
import kotlinx.serialization.json.intOrNull
import java.io.IOException
import java.math.BigDecimal
import java.math.RoundingMode
import java.net.URLEncoder
import java.text.DecimalFormat
import java.text.DecimalFormatSymbols
import java.time.Instant
import java.time.LocalTime
import java.time.ZoneId
import java.util.Locale
import kotlin.math.abs

/** One list in the head picker (`data.ts` `ListRef`). */
data class ListRef(val id: String, val name: String, val symbols: Int?, val job: Boolean, val fed: String)

/** v1's column: key, label, the header's unit ("$", "%" or none) and how a cell is written. */
data class V1Col(val key: String, val label: String, val unit: String?, val kind: String)

/** One section of a list's rows, in the order the store keeps them. */
data class Section(val id: String, val name: String, val rows: List<JsonObject>)

/** The board's payload (`module_watchlists/board.py` `payload`), flattened for the phone. */
data class Payload(
    val lists: List<ListRef>,
    val listId: String,
    val listName: String,
    val description: String,
    val job: String,
    val session: String?,
    val tabs: List<Pair<String, String>>,
    val tab: String,
    val sections: List<Section>,
    val counts: JsonObject?,
    val map: Boolean,
    val fed: String = "",
    val served: Int? = null,
    val asked: String? = null,
) {
    val symbols: Int get() = counts?.intAt("symbols") ?: sections.sumOf { it.rows.size }
    val sectionCount: Int get() = counts?.intAt("sections") ?: sections.size
    /** The jobs' read-only option set: no edits, no export. */
    val isView: Boolean get() = job == "view"
    /** Any job-fed list: its edits are limited and it has no sections of its own. */
    val isJob: Boolean get() = job.isNotEmpty()
    /** The list feeds a job (map/news), so it keeps its name and cannot be deleted. */
    val isFed: Boolean get() = fed.isNotEmpty()
}

/** The id asked for when none was picked yet: the dashboard then opens its first list, and calls the id unknown. */
const val FIRST_LIST = "first"

data class WatchBoard(val payload: Payload, val columns: Map<String, List<V1Col>>)

private val WJSON = Json { ignoreUnknownKeys = true }

private fun JsonElement?.prim(): JsonPrimitive? = this as? JsonPrimitive

private fun JsonObject.str(key: String): String? = this[key].prim()?.takeIf { it.isString }?.content

private fun JsonObject.num(key: String): Double? = this[key].prim()?.takeIf { !it.isString }?.doubleOrNull

private fun JsonObject.intAt(key: String): Int? = this[key].prim()?.takeIf { !it.isString }?.intOrNull

private fun JsonObject.flag(key: String): Boolean = this[key].prim()?.booleanOrNull == true

private fun JsonObject.objOrNull(key: String): JsonObject? = this[key] as? JsonObject

private fun JsonObject.arrAt(key: String): List<JsonElement> = (this[key] as? JsonArray) ?: emptyList()

private fun enc(s: String): String = URLEncoder.encode(s, "UTF-8").replace("+", "%20")

private fun fixed(n: Double, digits: Int): String {
    val pattern = "#,##0" + if (digits > 0) "." + "0".repeat(digits) else ""
    return DecimalFormat(pattern, DecimalFormatSymbols(Locale.US)).apply {
        roundingMode = RoundingMode.HALF_UP
    }.format(BigDecimal(n))
}

private fun parseListRef(o: JsonObject): ListRef = ListRef(
    id = o.str("id") ?: "",
    name = o.str("name") ?: o.str("id") ?: "",
    symbols = o.intAt("symbols"),
    job = o.flag("job"),
    fed = o.str("fed") ?: "",
)

private fun parsePayload(o: JsonObject): Payload {
    val list = o.objOrNull("list") ?: JsonObject(emptyMap())
    val lists = o.arrAt("lists").mapNotNull { (it as? JsonObject)?.let(::parseListRef) }
    val sections = o.arrAt("sections").mapNotNull { el ->
        val s = el as? JsonObject ?: return@mapNotNull null
        Section(
            id = s.str("id") ?: "",
            name = s.str("name") ?: "",
            rows = s.arrAt("rows").mapNotNull { it as? JsonObject },
        )
    }
    val tabs = o.arrAt("tabs").mapNotNull { el ->
        val t = el as? JsonObject ?: return@mapNotNull null
        val key = t.str("key") ?: return@mapNotNull null
        key to (t.str("label") ?: key)
    }
    return Payload(
        lists = lists,
        listId = list.str("id") ?: "",
        listName = list.str("name") ?: list.str("id") ?: "",
        description = list.str("description") ?: "",
        job = list.str("job") ?: "",
        session = o.str("session"),
        tabs = tabs,
        tab = o.str("tab") ?: "price",
        sections = sections,
        counts = o.objOrNull("counts"),
        map = list.flag("map"),
        fed = list.str("fed") ?: "",
        served = list.intAt("served"),
        asked = o.str("asked")?.takeIf { it != FIRST_LIST },
    )
}

/** One list's whole board (`GET /api/watchlists/<id>/board`): payload plus the column table per tab. */
fun parseWatchBoard(body: ByteArray): WatchBoard? = runCatching {
    val root = WJSON.parseToJsonElement(body.decodeToString()).jsonObject
    if (root.containsKey("ok") && !root.flag("ok")) return null
    val payloadObj = root.objOrNull("payload") ?: return null
    val colsObj = root.objOrNull("columns")
    val columns = colsObj?.mapValues { (_, el) ->
        (el as? JsonArray).orEmpty().mapNotNull { row ->
            val a = row as? JsonArray ?: return@mapNotNull null
            if (a.size < 4) return@mapNotNull null
            V1Col(
                key = a[0].prim()?.content ?: return@mapNotNull null,
                label = a[1].prim()?.content ?: "",
                unit = (a[2] as? JsonPrimitive)?.takeIf { it !is JsonNull && it.content != "null" && it.isString }?.content,
                kind = a[3].prim()?.content ?: "text",
            )
        }
    } ?: emptyMap()
    WatchBoard(parsePayload(payloadObj), columns)
}.getOrNull()

/** One derived tab's numbers (`GET /api/watchlists/<id>/columns/<tab>`), keyed by symbol or ticker. */
fun parseTabValues(body: ByteArray): Map<String, JsonObject>? = runCatching {
    val root = WJSON.parseToJsonElement(body.decodeToString()).jsonObject
    if (root.containsKey("ok") && !root.flag("ok")) return emptyMap()
    root.objOrNull("values")?.mapNotNull { (k, v) -> (v as? JsonObject)?.let { k to it } }?.toMap() ?: emptyMap()
}.getOrNull()

private val RATING = mapOf(
    "strong_buy" to "Strong buy",
    "buy" to "Buy",
    "neutral" to "Neutral",
    "sell" to "Sell",
    "strong_sell" to "Strong sell",
)

/** One cell as v1 writes it (`data.ts` `cellText`): a true minus, two places, K/M/B/T. */
fun cellText(kind: String, value: JsonElement?): String {
    if (value == null || value is JsonNull) return "—"
    val p = value as? JsonPrimitive ?: return value.toString()
    if (kind == "rating") {
        val s = p.content
        return RATING[s] ?: s
    }
    if (p.isString) return p.content.ifEmpty { "—" }
    val n = p.doubleOrNull ?: return p.content
    val sign = if (n < 0) "−" else ""
    if (kind == "big") {
        val a = abs(n)
        val (size, unit) = when {
            a >= 1e12 -> 1e12 to "T"
            a >= 1e9 -> 1e9 to "B"
            a >= 1e6 -> 1e6 to "M"
            a >= 1e3 -> 1e3 to "K"
            else -> 1.0 to ""
        }
        return "$sign${fixed(a / size, 2)}$unit"
    }
    return "$sign${fixed(abs(n), 2)}${if (kind == "pct") "%" else ""}"
}

/** The colour of a signed cell: +1 positive, -1 negative, 0 neutral (contract §11, `data.ts` `toneOf`). */
fun toneOf(kind: String, value: JsonElement?): Int {
    if (kind == "rating") {
        val s = (value as? JsonPrimitive)?.content ?: return 0
        return when (s) {
            "buy", "strong_buy" -> 1
            "sell", "strong_sell" -> -1
            else -> 0
        }
    }
    if (kind == "pct" || kind == "signed") {
        val n = (value as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull ?: return 0
        return when {
            n > 0 -> 1
            n < 0 -> -1
            else -> 0
        }
    }
    return 0
}

/** A JSON press through the door's watch-lists proxy; `{error|detail|HTTP n}` on a refusal. */
suspend fun watchPostJson(
    door: Door,
    path: String,
    body: String,
    panel: String = "watchlists",
): Result<JsonObject> = withContext(Dispatchers.IO) {
    val (code, text) = try {
        door.postJson("api/v1/proxy/api/watchlists/$path", body, panel)
    } catch (e: IOException) {
        return@withContext Result.failure(e)
    }
    val obj = runCatching { WJSON.parseToJsonElement(text).jsonObject }.getOrNull()
    val ok = obj?.flag("ok") == true
    if (code !in 200..299 || !ok) {
        val message = obj?.str("error") ?: obj?.str("detail") ?: "HTTP $code"
        Result.failure(IllegalStateException(message))
    } else {
        Result.success(obj ?: JsonObject(emptyMap()))
    }
}

/** One of v1's edit presses: the answer is the list's payload again, or the refusal's words. */
suspend fun watchPost(
    door: Door,
    path: String,
    body: String,
    panel: String = "watchlists",
): Result<Payload> = watchPostJson(door, path, body, panel).mapCatching { answer ->
    val p = answer.objOrNull("payload") ?: error("no payload")
    parsePayload(p)
}

fun encodedWatchPath(s: String): String = enc(s)

private val NEW_YORK = ZoneId.of("America/New_York")
private val OPENING_BELL = LocalTime.of(9, 30)

/** The day New York trades at [nowMs], from its opening bell on; null before it and on a day without a session. */
fun sessionDay(feed: Feed, nowMs: Long): String? {
    val at = Instant.ofEpochMilli(nowMs).atZone(NEW_YORK)
    return at.toLocalDate().toString().takeIf { it == tradingDay(feed) && at.toLocalTime() >= OPENING_BELL }
}

/** The feed's own day, null when New York does not trade on it. */
private fun tradingDay(feed: Feed): String? = feed.closes?.let { Instant.ofEpochSecond(it).atZone(NEW_YORK).toLocalDate().toString() }

/** True when the feed does not follow this row's name while a session runs and its close is of an earlier one: an old
 * price is no move of now (the web's `LiveScreen.tsx`). [today] is [sessionDay]. */
fun heldRow(row: JsonObject, feed: Feed, today: String?): Boolean =
    today != null && row.str("day") != today && feed.notLive.containsKey(row.str("t") ?: "")

/**
 * The change beside a row's price, percent: always of one session, the one the price is from, by the web's rule
 * (`closes.ts` `changeOf`). [row] is the board's row (`day` the session of its stored close, `split` the ex-date of a
 * split after it), [feed] knows the calendar. A price from before the opening bell, a weekend or a holiday still speaks
 * of the last session. Null for a [heldRow], and where only a move over two sessions, or over a split, could be told.
 */
fun liveChgp(row: JsonObject, quote: Quote?, feed: Feed, today: String? = null): Double? {
    if (heldRow(row, feed, today)) return null
    val stored = row.num("chgp")
    val live = quote?.last ?: return stored
    val (last, before) = feed.prior ?: return null
    val at = Instant.ofEpochMilli((quote.ts * 1000).toLong()).atZone(NEW_YORK)
    val quoted = at.toLocalDate().toString()
    // The feed's own day, not the quote's: one from Saturday is still held on Monday morning.
    val ofToday = quoted == tradingDay(feed) && at.toLocalTime() >= OPENING_BELL
    val session = if (ofToday) quoted else minOf(quoted, last)
    val day = row.str("day")
    if (day == session) return stored
    val split = row.str("split")
    if (session < last || day != (if (ofToday) last else before) || (split != null && split <= session)) return null
    return row.num("last")?.takeIf { it > 0 }?.let { (live / it - 1) * 100 }
}
