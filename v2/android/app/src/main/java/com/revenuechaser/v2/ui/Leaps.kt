package com.revenuechaser.v2.ui

import kotlinx.serialization.DeserializationStrategy
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import kotlinx.serialization.encoding.CompositeDecoder
import kotlinx.serialization.encoding.Decoder
import kotlinx.serialization.encoding.decodeStructure
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.decodeFromStream
import kotlinx.serialization.json.intOrNull
import kotlin.math.abs

/*
 * The LEAPS board as the phone draws it, the twin of the web's `v2/web/src/leaps/data.ts`: what `/api/leaps/v2` answers (v1's own
 * payload, `module_leaps/board.py`), and the rules and words of v1's page script. Pure. `LeapsTest` holds it against the cards that
 * v1's script itself prints (`leaps.v1.json`).
 */

const val LEAPS_BOARD = "module_leaps"
private const val ROUTE = "api/v1/proxy/api/leaps/v2"
fun leapsPath(day: String? = null) = if (day == null) ROUTE else "$ROUTE?session=$day"

/** What a row of every view has; [lev] only where the spine calls the name a leveraged fund. */
sealed class LeapsRow(val t: String, val side: String, val prod: String, val con: String, val prem: Double?, val lev: Boolean) {
    protected constructor(o: JsonObject) : this(o.str("t") ?: "", o.str("side") ?: "", o.str("prod") ?: "", o.str("con") ?: "", o.num("prem"), o.truthy("lev"))
}
class LeapsContract(o: JsonObject) : LeapsRow(o) {
    val sym = o.str("sym") ?: ""
    val vol = o.num("vol")
    val oi = o.num("oi")
    val next = o.num("next")
    val chg = o.num("chg")
    val st = o.str("st") ?: ""
    val share = o.num("share")
    val ask = o.num("ask")
    val bid = o.num("bid")
    val multi = o.num("multi")
    val out = o.truthy("out")
    val roll = o.str("roll")
    val matched get() = st == "matched"
}
class LeapsPrint(o: JsonObject) : LeapsRow(o) {
    val size = o.num("size")
    val at = o.str("at")
    val iv = o.num("iv")
    val time = o.str("time")
}
/** v1's `lpNames`: a name's contracts folded into sums. */
class LeapsName(of: List<LeapsContract>) : LeapsRow(of[0].t, "", of[0].prod, "", of.sumOf { it.prem ?: 0.0 }, of[0].lev) {
    private val read = of.filter { it.matched && it.chg != null }
    private val calls = of.filter { it.side == "C" }
    private val puts = of.filter { it.side != "C" }
    val n = of.size
    val vol = of.sumOf { it.vol ?: 0.0 }
    val chg = if (read.isEmpty()) null else read.sumOf { it.chg!! }
    val reads = read.size
    val prems = calls.sumOf { it.prem ?: 0.0 } to puts.sumOf { it.prem ?: 0.0 }
    val vols = calls.sumOf { it.vol ?: 0.0 } to puts.sumOf { it.vol ?: 0.0 }
    val out = of.count { it.out }
    val roll = of.count { it.roll != null }
}

class LeapsDay(val date: String, val label: String)
/** One session as the board stores it. */
class LeapsSession(
    o: JsonObject, val rows: List<LeapsContract> = o.objects("rows").map(::LeapsContract), val prints: List<LeapsPrint> = o.objects("prints").map(::LeapsPrint),
) {
    val date = o.str("session") ?: ""
    val source = o.str("source") ?: ""
    val sourceLine = o.str("source_line") ?: ""
    val scope = o.str("scope") ?: ""
    val stored = o.num("stored")?.toInt() ?: 0
    val need = o.num("min_sessions")?.toInt() ?: 0
    val collecting = o.truthy("collecting")
    val tested = o.truthy("tested")
    val days = o.objects("sessions").map { LeapsDay(it.str("date") ?: "", it.str("label") ?: "") }
    val floors = o.arr("print_floors").mapNotNull { numOf(it)?.toInt() }
    val floor = o.num("print_default")?.toInt() ?: 0
    /** Only Unusual Whales gave a premium and the side of a trade; the evening reads have neither. */
    val uw get() = source == "uw"
}
/** An answer: a [session], or v1's sentences for a store that has none. */
class LeapsAnswer(val session: LeapsSession?, val message: String, val hint: String, val help: String)

/** Why the dashboard gave no rows, in its own words (`app/dashboard.py` `_store_locked`): the reason and what to do about it. */
fun leapsReason(o: JsonObject): String? = listOfNotNull(o.str("message") ?: o.str("error"), o.str("remedy")).joinToString(" ").removeSuffix(".").ifEmpty { null }

@OptIn(ExperimentalSerializationApi::class)
fun parseLeaps(body: ByteArray): LeapsAnswer = json.decodeFromStream(AnswerReader, body.inputStream())

/** An answer without a tree of the whole: that of 47,366 contracts filled a phone's memory (#3499). */
private object AnswerReader : DeserializationStrategy<LeapsAnswer> {
    override val descriptor = MapSerializer(String.serializer(), JsonElement.serializer()).descriptor
    override fun deserialize(decoder: Decoder): LeapsAnswer {
        val rest = mutableMapOf<String, JsonElement>()
        var rows = emptyList<LeapsContract>()
        var prints = emptyList<LeapsPrint>()
        decoder.decodeStructure(descriptor) {
            while (true) {
                val at = decodeElementIndex(descriptor)
                if (at == CompositeDecoder.DECODE_DONE) break
                val key = decodeStringElement(descriptor, at)
                val value = decodeElementIndex(descriptor)
                when (key) {
                    "rows" -> rows = decodeSerializableElement(descriptor, value, RowReader(::LeapsContract))
                    "prints" -> prints = decodeSerializableElement(descriptor, value, RowReader(::LeapsPrint))
                    else -> rest[key] = decodeSerializableElement(descriptor, value, JsonElement.serializer())
                }
            }
        }
        val o = JsonObject(rest)
        check(o.truthy("ok") && "session" in o) { leapsReason(o) ?: "the answer is not readable" }
        return LeapsAnswer(if (o.str("session") == null) null else LeapsSession(o, rows, prints), o.str("message") ?: "", o.str("hint") ?: "", o.texts("help").joinToString("\n\n"))
    }
}
/** A list read a row at a time: a row's own tree is gone once the row is made. */
private class RowReader<T>(private val row: (JsonObject) -> T) : DeserializationStrategy<List<T>> {
    override val descriptor = ListSerializer(JsonElement.serializer()).descriptor
    override fun deserialize(decoder: Decoder): List<T> {
        val rows = ArrayList<T>()
        decoder.decodeStructure(descriptor) {
            while (true) {
                val at = decodeElementIndex(descriptor)
                if (at == CompositeDecoder.DECODE_DONE) break
                val one = decodeSerializableElement(descriptor, at, JsonElement.serializer())
                if (one is JsonObject) rows += row(one)
            }
        }
        return rows
    }
}

// ── v1's number forms; a missing value is v2's dash ──

fun leapsMoney(v: Double?): String {
    if (v == null) return DASH
    val a = abs(v)
    if (a >= 1e9) return "$${fixed(v / 1e9, 1)}B"
    if (a >= 1e6) return "$${fixed(v / 1e6, 1)}M"
    return if (a >= 1e3) "$${Math.round(v / 1e3)}k" else "$${Math.round(v)}"
}
private fun whole(v: Double?) = v?.let { "%,d".format(java.util.Locale.US, Math.round(it)) } ?: DASH
private fun sign(v: Double) = if (v > 0) "+" else if (v < 0) "−" else ""
fun leapsSigned(v: Double) = sign(v) + whole(abs(v))
private fun pct(v: Double?) = v?.let { "${Math.round(it * 100)}%" } ?: DASH
fun leapsShare(v: Double) = sign(v) + fixed(abs(v), 2)
/** The opened share's bar on a scale of -1 to +1: where it starts and how long it is, as parts of the track. */
fun leapsBar(v: Double): Pair<Float, Float> {
    val c = v.coerceIn(-1.0, 1.0)
    val width = (abs(c) / 2).toFloat()
    return (if (c >= 0) 0.5f else 0.5f - width) to width
}

// ── why a contract has no share: when the next open interest is read depends on the source (v1 #1779) ──

class LeapsWhy(val short: String, val long: String, val warn: Boolean = false)

fun leapsWhys(source: String): Map<String, LeapsWhy> {
    val noshare = "noshare" to LeapsWhy("No volume: no share", "Open interest was read, but the day has no volume to divide by, so no share is shown.")
    if (source == "uw") return mapOf(
        "pending" to LeapsWhy("Read next morning, 07:30 NY", "Open interest is read the next trading morning from 07:30 New York (UW)."),
        "stale" to LeapsWhy("Stale: read did not match", "Stale: the next-morning read did not line up with this session, so no share is shown.", true),
        "missing" to LeapsWhy("Missing from next chain", "Missing: the contract was not in the next-morning chain, so no share is shown.", true),
        noshare,
        "unread" to LeapsWhy("Open interest not read", "The contract was in the next-morning chain without an open interest, so no share is shown."),
    )
    val tag = if (source == "thetadata") "ThetaData, from 17:20 New York" else "IBKR, from 16:15 New York"
    return mapOf(
        "pending" to LeapsWhy("Read next evening", "Open interest is read on the next session's evening ($tag)."),
        "stale" to LeapsWhy("Stale: not read in time", "Stale: the next session's evening passed without reading this contract, so no share is shown.", true),
        "missing" to LeapsWhy("Missing from next read", "Missing: the next evening's snapshot finished without this contract, so no share is shown.", true),
        noshare,
        "unread" to LeapsWhy("Open interest not read", "The next evening's snapshot had the contract without an open interest, so no share is shown."),
    )
}
/** The day itself has no open interest, so no later read can give a share: not a late read (#3063). */
private val NO_OWN_INTEREST = LeapsWhy("No open interest that day", "No open interest for this day from the provider, so no share is shown.")
private val LeapsContract.noOwnInterest get() = !matched && oi == null
fun leapsWhy(r: LeapsContract, source: String): LeapsWhy? {
    if (r.matched && r.share != null) return null
    if (r.noOwnInterest) return NO_OWN_INTEREST
    val all = leapsWhys(source)
    return all[if (!r.matched) r.st else if (r.next == null) "unread" else "noshare"] ?: all.getValue("pending")
}

// ── where the reader is ──

val LEAPS_VIEWS = listOf("Contracts", "Names", "Prints")
val LEAPS_PRODUCTS = listOf("stocks" to "Stocks", "etfs" to "ETFs", "index" to "Index")
val LEAPS_SIDES = listOf("all" to "Calls and puts", "C" to "Calls", "P" to "Puts")
/** The list choice "On any of my lists", as the web keeps it. */
const val LEAPS_ANY = "+any"

/** [product] null: the first group that has a contract, as v1 opens. */
data class LeapsPlace(
    val tab: String = "Contracts", val product: String? = null, val side: String = "all", val leveraged: Boolean = false, val list: String? = null, val floor: Int? = null, val query: String = "",
)

private val LIST_ID = Regex("^[A-Za-z0-9_:+-]+(\\.[A-Za-z0-9_:+-]+)*$") // the door's own rule for a piece of a path
const val LEAPS_QUERY_MAX = 20
fun leapsQuery(typed: String) = typed.trim().uppercase().take(LEAPS_QUERY_MAX)

/** The place of a saved view; what does not fit is left at its default. */
fun leapsPlace(view: JsonObject?): LeapsPlace {
    fun said(key: String) = (view?.get(key) as? JsonPrimitive)?.contentOrNull ?: ""
    return LeapsPlace(
        tab = LEAPS_VIEWS.firstOrNull { it.lowercase() == said("tab") } ?: "Contracts",
        product = said("product").takeIf { p -> LEAPS_PRODUCTS.any { it.first == p } },
        side = said("side").takeIf { s -> LEAPS_SIDES.any { it.first == s } } ?: "all",
        leveraged = said("leveraged") == "true",
        list = said("list").takeIf { it.length <= 60 && LIST_ID.matches(it) },
        floor = (view?.get("floor") as? JsonPrimitive)?.intOrNull?.takeIf { it > 0 },
        query = leapsQuery(said("query")),
    )
}
/** As the web keeps it: every choice that was made, and the sort. */
fun leapsView(p: LeapsPlace, sort: Sort?, other: Map<String, kotlinx.serialization.json.JsonElement> = emptyMap()) = JsonObject(
    other + listOfNotNull(
        "tab" to JsonPrimitive(p.tab.lowercase()), p.product?.let { "product" to JsonPrimitive(it) }, "side" to JsonPrimitive(p.side), "leveraged" to JsonPrimitive(p.leveraged),
        p.list?.let { "list" to JsonPrimitive(it) }, p.floor?.let { "floor" to JsonPrimitive(it) }, "query" to JsonPrimitive(p.query),
        "sort" to (sort?.let { JsonObject(mapOf("key" to JsonPrimitive(it.key), "direction" to JsonPrimitive(if (it.desc) "desc" else "asc"))) } ?: JsonNull),
    ),
)
val LEAPS_VIEW_KEYS = setOf("tab", "product", "side", "leveraged", "list", "floor", "query", "sort")

// ── which rows ──

class LeapsCount(val n: Int, val label: String, val warn: Boolean = false)
/** The rows of the picked view; [product] is the group really shown, and [moved] says that a search went there. */
class LeapsListed(val product: String, val moved: Boolean, val counts: Map<String, Int>, val rows: List<LeapsRow>, val strip: List<LeapsCount>, val source: String, val empty: String?)

fun leapsFloor(d: LeapsSession, p: LeapsPlace) = p.floor?.takeIf { it in d.floors } ?: d.floor
fun leapsFloorText(v: Int) = if (v >= 1_000_000) "$${v / 1_000_000}M and up" else "$${v / 1000}k and up"

fun leapsListed(d: LeapsSession, p: LeapsPlace, lists: List<WatchList>): LeapsListed {
    val prints = p.tab == "Prints"
    val names = p.tab == "Names"
    val mine = p.list?.let { id -> lists.filter { id == LEAPS_ANY || it.id == id }.flatMap { it.tickers }.toSet() }
    val from: List<LeapsRow> = if (prints) d.prints.filter { (it.prem ?: 0.0) >= leapsFloor(d, p) } else d.rows
    val kept = from.filter { r -> (p.side == "all" || r.side == p.side) && r.t.startsWith(p.query) && (mine == null || r.t in mine) && (p.leveraged || p.query.isNotEmpty() || !r.lev) }
    val counts = LEAPS_PRODUCTS.associate { (key, _) -> key to kept.filter { it.prod == key }.let { of -> if (names) of.distinctBy { it.t }.size else of.size } }
    val asked = p.product ?: LEAPS_PRODUCTS.firstOrNull { (key, _) -> d.rows.any { it.prod == key } }?.first ?: "stocks"
    val product = if (counts[asked] == 0 && p.query.isNotEmpty()) counts.entries.firstOrNull { it.value > 0 }?.key ?: asked else asked
    val rows = kept.filter { it.prod == product }
    val of = LeapsCount(rows.distinctBy { it.t }.size, "names")
    val contracts = rows.filterIsInstance<LeapsContract>()
    val strip = if (prints) listOf(LeapsCount(rows.size, "prints"), of) else {
        val pending = contracts.count { !it.noOwnInterest && it.st == "pending" }
        val noOwn = contracts.count { it.noOwnInterest }
        val stale = contracts.count { !it.noOwnInterest && (it.st == "stale" || it.st == "missing") }
        listOfNotNull(
            LeapsCount(rows.size, "contracts"), of, LeapsCount(contracts.count { it.matched }, "matched"),
            if (pending > 0) LeapsCount(pending, "waiting for open interest") else null,
            if (noOwn > 0) LeapsCount(noOwn, "without open interest that day") else null, LeapsCount(stale, "stale or missing", stale > 0),
        )
    }
    return LeapsListed(
        product, product != asked, counts, if (names) contracts.groupBy { it.t }.values.map(::LeapsName) else rows, strip,
        if (prints) "Source: Unusual Whales (ended 6 Dec 2026)" else d.sourceLine,
        if (rows.isNotEmpty()) null
        else if (prints && d.uw && d.prints.isEmpty()) "No prints are stored for this session."
        else if (p.query.isNotEmpty() || p.list != null) "Nothing matches the search or the list in this group."
        else if (!prints) "No contract in this group for this session."
        else if (d.uw) "No print this large in this group for this session."
        else "Prints came from Unusual Whales and end with its last session (30 Nov 2026); IBKR and ThetaData sessions have none.",
    )
}

// ── a row as a card ──

class LeapsFigure(val label: String, val text: String, val under: String? = null)
/** [why] stands where a contract has no [share]; [more] opens under the card. */
class LeapsCard(
    val id: String, val symbol: String, val con: String, val figures: List<LeapsFigure>,
    val share: Double? = null, val why: LeapsWhy? = null, val flags: List<Pair<String, Boolean>> = emptyList(), val sides: String? = null, val more: List<String> = emptyList(),
)

private val AT = mapOf("ask" to "At ask", "bid" to "At bid", "mid" to "Mid")
private val LeapsPrint.tag get() = AT[at] ?: "No side"
private val LeapsContract.interest get() = if (matched && next != null) next else oi

/** What a sort by [key] reads of a row. */
private fun leapsValue(d: LeapsSession, r: LeapsRow, key: String): Any? = when (r) {
    is LeapsPrint -> when (key) { "t" -> r.t; "prem" -> r.prem; "at" -> r.tag; "time" -> r.time; "size" -> r.size; "iv" -> r.iv; else -> null }
    is LeapsName -> when (key) { "t" -> r.t; "prem" -> r.prem.takeIf { d.uw }; "vol" -> r.vol; "chg" -> r.chg; "n" -> r.n.toDouble(); else -> null }
    is LeapsContract -> when (key) {
        "t" -> r.t; "prem" -> r.prem; "share" -> r.share; "vol" -> r.vol; "oi" -> r.interest; "chg" -> r.chg; "ask" -> r.ask; "bid" -> r.bid; "multi" -> r.multi; else -> null
    }
}

fun leapsCard(d: LeapsSession, r: LeapsRow, i: Int): LeapsCard = when (r) {
    is LeapsPrint -> LeapsCard(
        "print-$i", r.t, r.con,
        listOf(LeapsFigure("Premium", leapsMoney(r.prem)), LeapsFigure("Side (estimate)", r.tag), LeapsFigure("Time (NY)", r.time ?: DASH), LeapsFigure("Size", whole(r.size)), LeapsFigure("IV", pct(r.iv))),
    )
    is LeapsName -> {
        val prem = r.prem.takeIf { d.uw }
        val (calls, puts) = if (d.uw) leapsMoney(r.prems.first) to leapsMoney(r.prems.second) else whole(r.vols.first) to whole(r.vols.second)
        LeapsCard(
            r.t, r.t, "${r.n} ${if (r.n == 1) "contract" else "contracts"}",
            listOf(
                LeapsFigure("Premium", leapsMoney(prem)), LeapsFigure("Volume", whole(r.vol)),
                LeapsFigure("Open int. change", r.chg?.let(::leapsSigned) ?: DASH, "${r.reads} of ${r.n} read"), LeapsFigure("Contracts", "${r.n}"),
            ),
            flags = listOfNotNull(if (r.out > 0) "Beyond ±1 × ${r.out}" to true else null, if (r.roll > 0) "Possible roll × ${r.roll}" to false else null),
            sides = "Calls $calls · Puts $puts",
        )
    }
    is LeapsContract -> {
        val move = if (r.matched && r.chg != null) leapsSigned(r.chg) else if (r.st == "pending") (if (d.uw) "next morning" else "next evening") else "?"
        val why = leapsWhy(r, d.source)
        LeapsCard(
            r.sym.ifEmpty { "row-$i" }, r.t, r.con,
            listOf(LeapsFigure("Premium", leapsMoney(r.prem)), LeapsFigure("Volume", whole(r.vol)), LeapsFigure("Open int.", whole(r.interest), move)) +
                if (d.uw) listOf(LeapsFigure("At ask", pct(r.ask)), LeapsFigure("At bid", pct(r.bid)), LeapsFigure("Multi-leg", pct(r.multi))) else emptyList(),
            share = r.share.takeIf { why == null }, why = why,
            flags = listOfNotNull(if (r.out) "Beyond ±1" to true else null, r.roll?.let { "Possible roll ↔ $it" to false }),
            more = listOfNotNull(why?.long, "Open interest before: ${whole(r.oi)}"),
        )
    }
}

// ── the order ──

/** What the view can be sorted by, under the web's keys. */
fun leapsColumns(d: LeapsSession, tab: String): List<ScreenColumn> {
    fun col(key: String, label: String) = column(key, label)
    return when (tab) {
        "Prints" -> listOf(col("t", "Print"), col("prem", "Premium"), col("at", "Side (estimate)"), col("time", "Time (NY)"), col("size", "Size"), col("iv", "IV"))
        "Names" -> listOfNotNull(col("t", "Name"), col("prem", "Premium").takeIf { d.uw }, col("vol", "Volume"), col("chg", "Open int. change"), col("n", "Contracts"))
        else -> listOfNotNull(
            col("t", "Contract"), col("prem", "Premium").takeIf { d.uw },
            // Nothing is ranked by the measure itself until it is collected and tested (#746 step 6).
            col("share", "Opened share").takeIf { !d.collecting && d.tested },
            col("vol", "Volume"), col("oi", "Open int."), col("chg", "Open interest rise"),
        ) + if (d.uw) listOf(col("ask", "At ask"), col("bid", "At bid"), col("multi", "Multi-leg")) else emptyList()
    }
}
/** The sort asked for where the view can rank by it, else v1's: premium where the session has one, volume where not. */
fun leapsSort(d: LeapsSession, tab: String, asked: Sort?): Sort =
    asked?.takeIf { a -> leapsColumns(d, tab).any { it.key == a.key } } ?: Sort(if (tab == "Prints" || d.uw) "prem" else "vol", true)

/** A card is made when it is asked for: the screen shows a few of some 40,000 (#3499). */
fun leapsCards(d: LeapsSession, l: LeapsListed, sort: Sort): List<LeapsCard> {
    val order = l.rows.indices.sortedWith { a, b -> compareValues(leapsValue(d, l.rows[a], sort.key), leapsValue(d, l.rows[b], sort.key), sort.desc) }
    return object : AbstractList<LeapsCard>() {
        override val size get() = order.size
        override fun get(index: Int) = order[index].let { leapsCard(d, l.rows[it], it) }
    }
}
