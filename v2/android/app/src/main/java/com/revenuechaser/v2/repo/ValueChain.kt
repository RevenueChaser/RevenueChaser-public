package com.revenuechaser.v2.repo

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import java.math.BigDecimal
import java.math.RoundingMode
import java.text.DecimalFormat
import java.text.DecimalFormatSymbols
import java.util.Collections
import java.util.IdentityHashMap
import java.util.Locale
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.min

/** The Value Chain board's pure rules, ported from `v2/web/src/valuechain/{data,links,pack,marks}.ts`. */

// ── Models ──

data class Company(
    val ticker: String,
    val name: String,
    val sector: String? = null,
    val industry: String? = null,
    val marketCap: Double? = null,
    val earningsDate: String? = null,
    val form: String? = null,
    val filed: String? = null,
    val quality: String? = null,
    val unnamedCustomers: Int? = null,
    val indexSet: Int = 0,
    val gicsCodes: List<String>? = null,
    val gics: List<String>? = null,
    val themeIds: List<String> = emptyList(),
    /** The company's other share classes. */
    val also: List<String> = emptyList(),
)

data class VcData(
    val asOf: String? = null,
    val companies: List<Company> = emptyList(),
    val indexSets: List<List<String>> = emptyList(),
    val themeRun: String? = null,
    val defaultFocal: String? = null,
    val graphPartPrefix: String = "graph-",
    val graphShards: Int = 64,
)

data class VcTile(val value: String, val label: String, val detail: String, val warn: Boolean)

data class VcHead(
    val tiles: List<VcTile>,
    val notes: List<String>,
    val helpProfile: String,
    val helpFetch: String,
    val filters: JsonObject,
)

data class PrivateMark(
    val valueUsd: Double = 0.0,
    val funds: Int = 0,
    val periodFrom: String? = null,
    val periodTo: String? = null,
    val filedLast: String? = null,
    val issuerNames: String? = null,
)

data class Link(
    val src: String = "",
    val dst: String = "",
    val dstTicker: String = "",
    val relation: String = "",
    val focalRelation: String? = null,
    val snippet: String = "",
    val sharePct: Double? = null,
    val hop: Int = 1,
    val incoming: Boolean = false,
    val privateMark: PrivateMark? = null,
    val source: String? = null,
)

data class StoredPos(val x: Double, val y: Double? = null)
data class Graph(val links: List<Link>, val positions: Map<String, StoredPos>)

const val SANKEY_MAX = 40
const val EVIDENCE_PAGE = 25
const val NODE_LABEL_MAX = 18

/** Geometry, in CSS px / dp (plan G2). */
const val NODE_PAD_X = 8
const val NODE_H = 22
const val ROW_PITCH = 28
const val EDGE_ROOM = 48
const val INSET = 12

/** The side marks of the graph and legend: the side never rests on colour alone. */
const val MARK_FOCAL = "●"
const val MARK_SUPPLIER = "▲"
const val MARK_CUSTOMER = "▼"

// ── JSON helpers ──

private val VC_JSON = Json { ignoreUnknownKeys = true }

private fun JsonObject.s(key: String): String? = (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content
private fun JsonObject.n(key: String): Double? = (this[key] as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull?.takeIf { it.isFinite() }
private fun JsonObject.o(key: String): JsonObject? = this[key] as? JsonObject
private fun JsonObject.a(key: String): List<JsonElement> = (this[key] as? JsonArray) ?: emptyList()
private fun JsonObject.b(key: String): Boolean = when (val p = this[key]) {
    is JsonPrimitive -> if (p.isString) p.content.isNotEmpty() else p.booleanOrNull ?: false
    else -> false
}

private fun jsonStr(e: JsonElement?): String? {
    if (e == null || e is kotlinx.serialization.json.JsonNull) return null
    val p = e as? JsonPrimitive ?: return null
    if (p.isString) return p.content
    p.booleanOrNull?.let { return it.toString() }
    val d = p.doubleOrNull ?: return p.content
    return if (d == Math.floor(d) && abs(d) < 1e15) d.toLong().toString() else d.toString()
}

private fun JsonObject.strList(key: String): List<String>? {
    val arr = this[key] as? JsonArray ?: return null
    return arr.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }
}

internal fun parseCompany(o: JsonObject): Company = Company(
    ticker = o.s("ticker") ?: "",
    name = o.s("name") ?: "",
    sector = o.s("sector"),
    industry = o.s("industry"),
    marketCap = o.n("market_cap"),
    earningsDate = jsonStr(o["earnings_date"]),
    form = o.s("form"),
    filed = o.s("filed"),
    quality = o.s("quality"),
    unnamedCustomers = o.n("unnamed_customers")?.toInt(),
    indexSet = o.n("index_set")?.toInt() ?: 0,
    gicsCodes = o.strList("gics_codes"),
    gics = o.strList("gics"),
    themeIds = o.strList("theme_ids") ?: emptyList(),
    also = o.strList("also") ?: emptyList(),
)

/** The Value Chain envelope through `GET api/v1/boards/module_value_chain`. */
fun parseVcData(body: ByteArray): VcData? = parseValueChain(body)

fun parseValueChain(body: ByteArray): VcData? = runCatching {
    val root = VC_JSON.parseToJsonElement(body.decodeToString()) as JsonObject
    val d = root.o("data") ?: return@runCatching null
    VcData(
        asOf = root.s("data_asof") ?: d.s("as_of"),
        companies = d.a("companies").mapNotNull { (it as? JsonObject)?.let(::parseCompany) },
        indexSets = d.a("index_sets").map { set ->
            (set as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content } ?: emptyList()
        },
        themeRun = d.s("theme_run"),
        defaultFocal = d.s("default_focal"),
        graphPartPrefix = d.s("graph_part_prefix") ?: "graph-",
        graphShards = d.n("graph_shards")?.toInt()?.takeIf { it > 0 } ?: 64,
    )
}.getOrNull()

/** The part body (`{data: ...}` as `vc-head`), or null for anything else: the screen then draws no head. */
fun headOf(part: JsonObject?): VcHead? {
    val d = part?.o("data") ?: return null
    val tilesEl = d["tiles"] as? JsonArray ?: return null
    val notesEl = d["notes"] as? JsonArray ?: return null
    val help = d.o("help") ?: return null
    val filters = d.o("filters") ?: return null
    return VcHead(
        tiles = tilesEl.mapNotNull { e ->
            (e as? JsonObject)?.let {
                VcTile(
                    value = jsonStr(it["value"]) ?: "",
                    label = jsonStr(it["label"]) ?: "",
                    detail = jsonStr(it["detail"]) ?: "",
                    warn = it.b("warn"),
                )
            }
        },
        notes = notesEl.mapNotNull(::jsonStr),
        helpProfile = help.s("profile") ?: "",
        helpFetch = help.s("fetch") ?: "",
        filters = filters,
    )
}

fun parseVcHead(body: ByteArray): VcHead? =
    runCatching { headOf(VC_JSON.parseToJsonElement(body.decodeToString()) as? JsonObject) }.getOrNull()

/** One picker row per company, in the envelope's order. */
fun rowsOf(data: VcData): List<Company> = data.companies.map { if (it.name.isEmpty()) it.copy(name = it.ticker) else it }

/** What the company box offers for the text typed in it. */
fun vcSuggestions(rows: List<Company>, query: String): List<Company> {
    val q = query.trim()
    return if (q.isEmpty()) emptyList() else rows.filter { c -> (c.also + c.ticker + c.name).any { it.contains(q, ignoreCase = true) } }.take(30)
}

/** The company on screen: the one asked for, also by its other share class, where the board has it. */
fun vcFocal(data: VcData, rows: List<Company>, picked: String?): String? =
    (rows.firstOrNull { it.ticker == picked } ?: rows.firstOrNull { picked in it.also })?.ticker ?: firstFocal(data, rows)

/** v1 `options()`: the default company when it is in the list, else the first row. */
fun firstFocal(data: VcData, visible: List<Company>): String? {
    if (data.defaultFocal != null && visible.any { it.ticker == data.defaultFocal }) return data.defaultFocal
    return visible.firstOrNull()?.ticker
}

fun partKey(data: VcData, ticker: String): String = graphPartKey(ticker, data.graphPartPrefix, data.graphShards)

fun parseGraphPart(body: String): JsonObject? = runCatching { VC_JSON.parseToJsonElement(body) as? JsonObject }.getOrNull()

private fun parsePrivateMark(o: JsonObject): PrivateMark = PrivateMark(
    valueUsd = o.n("value_usd") ?: 0.0,
    funds = o.n("funds")?.toInt() ?: 0,
    periodFrom = jsonStr(o["period_from"]),
    periodTo = jsonStr(o["period_to"]),
    filedLast = jsonStr(o["filed_last"]),
    issuerNames = jsonStr(o["issuer_names"]),
)

private fun parseLink(o: JsonObject): Link = Link(
    src = o.s("src") ?: "",
    dst = o.s("dst") ?: "",
    dstTicker = o.s("dst_ticker") ?: "",
    relation = o.s("relation") ?: "",
    focalRelation = o.s("focal_relation"),
    snippet = o.s("snippet") ?: "",
    sharePct = o.n("share_pct"),
    hop = o.n("hop")?.toInt() ?: 0,
    incoming = o.b("incoming"),
    privateMark = o.o("private_mark")?.let(::parsePrivateMark),
    source = o.s("source"),
)

/** A part's graph for `ticker`; a part or ticker that is not there is a company with no links. */
fun graphIn(part: JsonObject?, ticker: String): Graph {
    val map = part?.o("data")?.o("tickers") ?: part?.o("tickers") ?: return Graph(emptyList(), emptyMap())
    val g = map.o(ticker.uppercase()) ?: return Graph(emptyList(), emptyMap())
    val links = g.a("links").mapNotNull { (it as? JsonObject)?.let(::parseLink) }
    val positions = g.o("positions")?.mapNotNull { (k, v) ->
        val x = (v as? JsonObject)?.n("x") ?: return@mapNotNull null
        k to StoredPos(x, (v as? JsonObject)?.n("y"))
    }?.toMap() ?: emptyMap()
    return Graph(links, positions)
}

// ── Link rules (`links.ts`) ──

/** The relationship seen from the focal company; an edge stored before the field reads the filing's own. */
fun focalRelation(l: Link): String = l.focalRelation?.takeIf { it.isNotEmpty() } ?: l.relation

fun sentence(l: Link): String = if (l.source == "compustat") "${l.dst} is a customer of ${l.src}" else when (l.relation) {
    "supplier" -> "${l.src}'s filing names ${l.dst} as a possible supplier"
    "customer" -> "${l.src}'s filing names ${l.dst} as a possible customer"
    else -> "${l.src} mentions ${l.dst}"
}

/** Only a quote stands in quotation marks: an XBRL or Compustat line is written by the job (#2637). */
fun snippetText(l: Link): String = if (l.source == "xbrl" || l.source == "compustat") l.snippet else "“${l.snippet}”"

/** DF60: the chip names the list the snippet reads like. */
fun suspicious(l: Link): String {
    val s = l.snippet.lowercase(Locale.ROOT)
    if (l.relation == "supplier" && s.contains("customer")) return "may be a customer list"
    if (l.relation == "customer" && (s.contains("supplier") || s.contains("purchase"))) return "may be a supplier list"
    return ""
}

/** A stored 0 is a dash in the filing or a customer of an earlier year: no stated share (#3078). */
fun hasShare(l: Link): Boolean = l.relation == "customer" && l.sharePct != null && l.sharePct.isFinite() && l.sharePct > 0

private fun jsNum(v: Double): String =
    if (v == Math.floor(v) && abs(v) < 1e15) v.toLong().toString() else v.toString()

private fun jsFixed(v: Double, digits: Int): String {
    val pattern = "0" + if (digits > 0) "." + "0".repeat(digits) else ""
    return DecimalFormat(pattern, DecimalFormatSymbols(Locale.US)).apply { roundingMode = RoundingMode.HALF_UP }.format(BigDecimal(v))
}

fun shareText(l: Link): String {
    if (!hasShare(l)) return ""
    return "${jsNum(l.sharePct!!)}% of ${l.src}'s sales"
}

/** links.ts `usd`: `$1.2bn` at a billion and up, else `$123m`. */
fun vcUsd(v: Double): String =
    if (v >= 1e9) "$${jsFixed(v / 1e9, 1)}bn" else "$${Math.round(v / 1e6)}m"

/** links.ts `usd` under its ported name; the picker reads market caps through it too. */
fun usd(v: Double): String = vcUsd(v)

fun fundText(m: PrivateMark): String = "Registered funds: ${vcUsd(m.valueUsd)} · ${m.funds} funds"

fun fundTitle(m: PrivateMark): String {
    val period = if (!m.periodFrom.isNullOrEmpty() && m.periodFrom != m.periodTo) "${m.periodFrom} to ${m.periodTo}" else m.periodTo ?: ""
    return "Registered funds' own mark: ${vcUsd(m.valueUsd)}, ${m.funds} funds, reports $period, filed ${m.filedLast ?: ""}. " +
        "Not a revenue share. As the funds write it: ${m.issuerNames ?: ""}"
}

/** v1 `edgeRows`' provenance line; `filing` is the filer's form and date from its picker row. */
fun sourceLine(l: Link, filing: Company?): String {
    if (l.source == "compustat") return "from Compustat customer data, not the filing"
    val how = when (l.source) {
        "profile" -> "from the company profile (LLM reading)"
        "xbrl" -> "from the filing's XBRL"
        else -> "auto-extracted, unverified"
    }
    val form = filing?.form?.takeIf { it.isNotEmpty() } ?: "annual report"
    val filed = filing?.filed ?: ""
    return "$how · source: $form, $filed"
}

private fun shareFlag(l: Link): Int = if (hasShare(l)) 1 else 0
private fun relationOrder(rel: String): Int? = when (rel) {
    "supplier" -> 0
    "customer" -> 1
    else -> null
}

/** Hop 1 first, then a stated share, largest first, then supplier before customer. Stable; a new array. */
fun rankLinks(links: List<Link>): List<Link> = links.withIndex().sortedWith { a, b ->
    val x = a.value
    val y = b.value
    var c = x.hop - y.hop
    if (c != 0) return@sortedWith c
    c = shareFlag(y) - shareFlag(x)
    if (c != 0) return@sortedWith c
    if (hasShare(x) && hasShare(y)) {
        c = (y.sharePct!! - x.sharePct!!).let { if (it < 0) -1 else if (it > 0) 1 else 0 }
        if (c != 0) return@sortedWith c
    }
    val ox = relationOrder(focalRelation(x))
    val oy = relationOrder(focalRelation(y))
    if (ox != null && oy != null) {
        c = ox - oy
        if (c != 0) return@sortedWith c
    }
    a.index - b.index
}.map { it.value }

/** A pair both companies state is drawn once, the first the ranking puts. */
fun dropReverseDuplicates(links: List<Link>): List<Link> {
    val seen = HashSet<String>()
    val kept = ArrayList<Link>()
    for (l in links) {
        val a = l.src
        val b = l.dst
        if (seen.contains("$b>$a")) continue
        seen.add("$a>$b")
        kept.add(l)
    }
    return kept
}

/** Past SANKEY_MAX each direction gets half the budget and what the other does not use; ranked order kept. */
fun capForChart(links: List<Link>): List<Link> {
    if (links.size <= SANKEY_MAX) return links.toList()
    val sup = ArrayList<Link>()
    val cus = ArrayList<Link>()
    for (l in links) if (focalRelation(l) == "supplier") sup.add(l) else cus.add(l)
    val half = SANKEY_MAX / 2
    val nSup = min(sup.size, SANKEY_MAX - min(cus.size, half))
    val nCus = min(cus.size, SANKEY_MAX - nSup)
    val kept: MutableSet<Link> = Collections.newSetFromMap(IdentityHashMap<Link, Boolean>())
    for (i in 0 until nSup) kept.add(sup[i])
    for (i in 0 until nCus) kept.add(cus[i])
    return links.filter { it in kept }
}

fun nodeLabel(name: String?): String {
    val s = name ?: ""
    if (s.length <= NODE_LABEL_MAX) return s
    return s.take(NODE_LABEL_MAX - 1).replace(Regex("[\\s,.]+$"), "") + "…"
}

data class Chart(val links: List<Link>, val note: String)

/** The chart's links and v1's note under it ('' when every link is drawn). */
fun chartOf(ranked: List<Link>): Chart {
    val total = ranked.size
    var links = dropReverseDuplicates(ranked)
    val capped = links.size > SANKEY_MAX
    if (capped) links = capForChart(links)
    if (links.size >= total) return Chart(links, "")
    val note = if (capped) {
        "Showing the ${links.size} strongest of $total links: the ones whose filing states a share, largest first, both directions kept. "
    } else {
        "Showing ${links.size} of $total links: a pair both companies' filings state is drawn once. "
    }
    return Chart(links, "${note}Every one is in the evidence list.")
}

/** Why an evidence row has no edge on the chart: the reverse-pair note, the cap note, or none. */
fun missingReason(link: Link, ranked: List<Link>, drawn: Set<Link>): String? {
    if (drawn.any { it === link }) return null
    return if (dropReverseDuplicates(ranked).any { it === link }) "cap" else "pair"
}

/** Companies named on both sides of the focal company in the evidence list. */
fun dualRole(focal: String, ranked: List<Link>): Set<String> {
    val sides = LinkedHashMap<String, MutableSet<String>>()
    for (l in ranked) {
        if (l.hop != 1) continue
        val node = if (l.incoming) l.src else l.dst
        if (node == focal) continue
        sides.getOrPut(node) { LinkedHashSet() }.add(focalRelation(l))
    }
    return sides.filter { (_, s) -> s.contains("supplier") && s.contains("customer") }.keys
}

/** v1's focal line: `form · filed DATE · text: ok`, or the warning chip's words when the item was not read whole. */
fun filingLine(c: Company?): Pair<String, String?> {
    if (c == null) return "" to null
    val q = c.quality ?: ""
    val head = if (!c.form.isNullOrEmpty()) "${c.form} · filed ${c.filed ?: ""}" else ""
    if (q.split(';')[0] == "ok") return (if (head.isNotEmpty()) "$head · text: ok" else "text: ok") to null
    return head to (if (q.isNotEmpty()) "text: $q — item not fully extracted" else null)
}

/** v1: "Also N unnamed customer(s): the filing does not name it/them." */
fun unnamedNote(c: Company?): String {
    val n = c?.unnamedCustomers ?: 0
    if (n == 0) return ""
    return if (n == 1) "Also $n unnamed customer: the filing does not name it."
    else "Also $n unnamed customers: the filing does not name them."
}

// ── Packing (`pack.ts`) ──

private val SIDE = mapOf("supplier" to -1, "customer" to 1)

data class PackedNode(
    val id: String,
    val label: String,
    val col: Int,
    val row: Int,
    val x: Float,
    val y: Float,
    val kind: String,
)

data class PackedEdge(
    val id: String,
    val source: String,
    val target: String,
    val relation: String,
    val link: Link,
)

data class Packed(
    val nodes: List<PackedNode>,
    val edges: List<PackedEdge>,
    val nodeW: Float,
    val width: Float,
    val height: Float,
)

/** Row `i` of a column: 0, -1, +1, -2, +2 … (the focal column starts at -1: row 0 is the focal company's). */
private fun rowAt(i: Int, focalColumn: Boolean): Int {
    val k = if (focalColumn) i + 1 else i
    if (k == 0) return 0
    val step = ceil(k / 2.0).toInt()
    return if (k % 2 == 1) -step else step
}

/** `measure(text)` is the label's rendered width in the same unit as the geometry (dp). */
fun pack(
    chart: List<Link>,
    focal: String,
    stored: Map<String, StoredPos>,
    measure: (String) -> Float,
): Packed {
    val column = LinkedHashMap<String, Int>()
    column[focal] = 0
    // The side each node joined from: a hop-2 node can land in the focal column (a customer's supplier).
    val sideOf = HashMap<String, Int>()
    fun place(node: String, col: Int, side: Int = col) {
        if (!column.containsKey(node)) column[node] = col
        if (!sideOf.containsKey(node)) sideOf[node] = side
    }
    // Hop 1 first, as the chart reads them, so a hop-2 parent that has its own hop-1 link takes that column.
    for (l in chart) {
        if (l.hop != 1) continue
        val node = if (l.incoming) l.src else l.dst
        val side = SIDE[focalRelation(l)] ?: continue
        place(node, side)
    }
    for (l in chart) {
        if (l.hop == 1) continue
        val side = SIDE[l.relation] ?: 1
        if (!column.containsKey(l.src)) {
            // The parent's kept hop-1 link was capped away: its column from the job, else one step from the focal.
            val x = stored[l.src]?.x
            place(l.src, if (x != null && x.isFinite() && x != 0.0) Math.round(x).toInt() else side)
        }
        place(l.dst, column[l.src]!! + side, side)
    }
    // A hop-1 link whose relation is neither side, or a node only reachable that way: next to the focal company.
    for (l in chart) {
        place(l.src, 1)
        place(l.dst, 1)
    }

    val perColumn = LinkedHashMap<Int, MutableList<String>>()
    for ((node, col) in column) {
        if (node == focal) continue
        perColumn.getOrPut(col) { ArrayList() }.add(node)
    }
    val row = HashMap<String, Int>()
    row[focal] = 0
    for ((col, nodes) in perColumn) nodes.forEachIndexed { i, n -> row[n] = rowAt(i, col == 0) }

    val labels = LinkedHashMap<String, String>()
    for (n in column.keys) labels[n] = nodeLabel(n)
    val maxLabel = labels.values.maxOf { measure(it) }
    val nodeW = ceil(maxLabel) + 2 * NODE_PAD_X
    val gap = nodeW + EDGE_ROOM
    val cols = column.values
    val rows = row.values
    val minCol = cols.min()
    val maxCol = cols.max()
    val minRow = rows.min()
    val maxRow = rows.max()
    val nodes = column.map { (id, col) ->
        val r = row[id]!!
        val side = if (col != 0) col else (sideOf[id] ?: 0)
        PackedNode(
            id = id,
            label = labels[id]!!,
            col = col,
            row = r,
            x = INSET + nodeW / 2f + (col - minCol) * gap,
            y = INSET + NODE_H / 2f + (r - minRow) * ROW_PITCH,
            kind = when {
                id == focal -> "focal"
                side < 0 -> "supplier"
                else -> "customer"
            },
        )
    }
    val edges = chart.mapIndexed { i, l ->
        PackedEdge(
            id = "e$i",
            // Arrows follow the goods, supplier to customer; `relation` is what dst is to src.
            source = if (l.relation == "supplier") l.dst else l.src,
            target = if (l.relation == "supplier") l.src else l.dst,
            relation = if (focalRelation(l) == "supplier") "supplier" else "customer",
            link = l,
        )
    }
    return Packed(
        nodes = nodes,
        edges = edges,
        nodeW = nodeW,
        width = 2 * INSET + nodeW + (maxCol - minCol) * gap,
        height = (2 * INSET + NODE_H + (maxRow - minRow) * ROW_PITCH).toFloat(),
    )
}

/** The part that holds a ticker's graph: 32-bit FNV-1a of its UTF-8 bytes mod `shards`, [digits] lowercase hex digits. */
fun graphPartKey(ticker: String, prefix: String, shards: Int, digits: Int = 2): String =
    prefix + (fnv1a32(ticker.uppercase()) % shards).toString(16).padStart(digits, '0')

/** FNV-1a over the UTF-8 bytes, 32 bits, as the server's part names. */
fun fnv1a32(text: String): Long {
    var h = 0x811c9dc5u
    for (byte in text.toByteArray(Charsets.UTF_8)) h = (h xor byte.toUByte().toUInt()) * 0x01000193u
    return h.toLong()
}

/** The Value Chain help with the run's two sentences (`vc-head.help`), or the fixed help without a head. */
const val VC_HELP =
    "A link is a customer or supplier that a company's latest annual report (10-K, 20-F or 40-F) names. " +
        "Customers come from the filing's XBRL tags, or from Compustat when the filing tags none; links read from the company " +
        "profile (an LLM reading of the same report) are marked as such. The arrow shows the direction: a supplier sells to " +
        "the focal company, a customer buys from it. A 2-hop edge is one step further out: a supplier or a customer of a " +
        "first-hop company. A percentage on an edge is the share of the filer's sales for that customer; those edges are " +
        "listed first, largest share first. A supplier link carries no share. A customer is linked only when its name " +
        "resolves to a listed company; an unnamed one (\"Customer A\") gives no link, and the company's row says how many " +
        "it has. The US government is one customer. When a share is Compustat's and not the filing's, the row says so. " +
        "A link is what the filing states, not a confirmed relationship."

fun helpText(head: VcHead?): String {
    if (head == null) return VC_HELP
    return VC_HELP.replace("are marked as such.", head.helpProfile).replace(
        "A link is what the filing states, not a confirmed relationship.",
        "${head.helpFetch}; Refresh redraws the board from the stored links with no network call.",
    )
}
