package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.format.TextStyle
import java.util.Locale
import kotlin.math.abs

/*
 * The Dashboard/Welcome widget slices (`v2/web/src/hub/widgets.ts`), ported so the phone prints the same figures.
 * A widget's `select` is pure: the board's `data` (a part or a whole board) becomes formatted strings and tile
 * values. PRICE_WIDGET is left out on purpose: its long price-history chart waits for the chart benchmark (#1768).
 */

/** A table column: kind decides alignment and number form (`text|number|percent|currency|price`). */
data class Col(val key: String, val label: String, val kind: String)

/** One table row: cells are already formatted ("—" when missing); [line] feeds a sparkline where present, [detail]
 * is the muted line under the row (the web's `detailKey`). */
data class WRow(
    val id: String,
    val cells: Map<String, String>,
    val tones: Map<String, Int> = emptyMap(),
    val line: List<Double>? = null,
    val detail: String? = null,
)

/** One tile: value and sub line are already formatted; tone is +1 pos, -1 neg, 0 neutral. [line] is its history, said in words by
 * [lineSay]; [note] stands last. */
data class WTile(
    val label: String, val value: String, val sub: String? = null, val tone: Int = 0,
    val line: List<Double>? = null, val lineSay: String? = null, val note: String? = null,
)

/** The panel body a widget draws: a table, tiles, or (yield curve) a line chart carried in rows' [WRow.line]. */
data class WBody(
    val cols: List<Col> = emptyList(),
    val rows: List<WRow> = emptyList(),
    val tiles: List<WTile> = emptyList(),
    val note: String? = null,
)

/** One Welcome panel definition, with the slice function that turns its part data into a [WBody]. */
data class WidgetDef(
    val id: String,
    val board: String,
    val part: String,
    val title: String,
    val scope: String,
    val description: String,
    val honestScope: String,
    val select: (JsonElement) -> WBody,
)

/** One parsed Welcome part: its body plus the envelope's run id and as-of (a part's own as_of wins). */
data class WidgetPayload(val body: WBody, val asof: String?, val runId: String)

/** The clock `day()` reads; tests pin it so a date does not depend on today. */
internal var widgetsNow: () -> Long = System::currentTimeMillis

private const val TOP = 12
private val EMPTY = JsonObject(emptyMap())
private val AMS = ZoneId.of("Europe/Amsterdam")

// ── JSON readers (the web's obj/list/num/text) ──

private fun asObj(e: JsonElement?): JsonObject = e as? JsonObject ?: EMPTY
private fun JsonObject.objOr(key: String): JsonObject = obj(key) ?: EMPTY
private fun JsonObject.arrOr(key: String): List<JsonElement> = arr(key)

private fun JsonElement?.d(): Double? {
    val p = this as? JsonPrimitive ?: return null
    if (p is JsonNull || p.isString) return null
    return p.doubleOrNull?.takeIf { it.isFinite() }
}

private fun JsonElement?.s(): String? {
    val p = this as? JsonPrimitive ?: return null
    if (p is JsonNull || !p.isString) return null
    return p.content.ifEmpty { null }
}

private fun JsonElement?.isTrue(): Boolean =
    (this as? JsonPrimitive)?.takeIf { !it.isString }?.booleanOrNull == true

private fun jsStr(e: JsonElement?): String {
    val p = e as? JsonPrimitive ?: return "undefined"
    if (p is JsonNull) return "null"
    if (p.isString) return p.content
    p.booleanOrNull?.let { return it.toString() }
    val d = p.doubleOrNull ?: return p.content
    return if (d == Math.floor(d) && abs(d) < 1e15) d.toLong().toString() else d.toString()
}

// ── Forms (format.ts / table.tsx cellText) ──

internal fun fmtNum(value: Double?, precision: Int = 0): String =
    if (value == null || !value.isFinite()) DASH else fixed(value, precision, grouped = true)

internal fun fmtCompact(value: Double?, symbol: String = ""): String {
    if (value == null || !value.isFinite()) return DASH
    val sign = if (value < 0) "-" else ""
    val a = abs(value)
    val units = listOf(1e12 to "T", 1e9 to "B", 1e6 to "M", 1e3 to "K")
    for ((size, suffix) in units) {
        if (a >= size) {
            val scaled = a / size
            val digits = if (scaled >= 100) 0 else 1
            return "$sign$symbol${fixed(scaled, digits)}$suffix"
        }
    }
    return "$sign$symbol${fixed(a, if (a >= 100) 0 else 2)}"
}

/** `pct` (format.ts): always a percent sign, `+` only above zero. */
private fun fmtPct(value: Double?, precision: Int = 2): String {
    if (value == null || !value.isFinite()) return DASH
    val sign = if (value > 0) "+" else ""
    return "$sign${fixed(value, precision)}%"
}

private fun fmtPrice(value: Double?, symbol: String = "", precision: Int? = null): String =
    if (value == null || !value.isFinite()) DASH else priceText(value, symbol, precision)

/** No sign when the figure rounds to zero at the precision shown, so never `−0.00`. */
private fun signOf(value: Double, precision: Int, plus: Boolean): String {
    if (fixed(abs(value), precision).toDoubleOrNull() == 0.0) return ""
    return if (value < 0) "−" else if (plus) "+" else ""
}

private fun signed(value: Double?, precision: Int): String {
    if (value == null) return DASH
    return "${signOf(value, precision, true)}${fmtNum(abs(value), precision)}"
}

private fun net(a: Double?, b: Double?): Double? = if (a == null || b == null) null else a - b

private fun clampPart(text: String, limit: Int = 15): String =
    if (text.length <= limit) text else "${text.take((limit - 1).coerceAtLeast(0))}…"

private fun fmtCell(kind: String, value: Any?, precision: Int? = null, symbol: String = ""): String = when (kind) {
    "number" -> fmtNum(value as? Double, precision ?: 0)
    "percent" -> fmtPct(value as? Double, precision ?: 2)
    "currency" -> fmtCompact(value as? Double, symbol)
    "price" -> fmtPrice(value as? Double, symbol, precision)
    else -> when (value) {
        null -> DASH
        is String -> if (value.isEmpty()) DASH else value
        is Double -> if (value == Math.floor(value) && abs(value) < 1e15) value.toLong().toString() else value.toString()
        else -> value.toString()
    }
}

private fun toneOf(value: Double?): Int = when {
    value == null || value == 0.0 -> 0
    value > 0 -> 1
    else -> -1
}

/** Highest first; a missing value sinks, the same rule the table's own sort follows. */
private fun <T> topBy(items: List<T>, n: Int = TOP, key: (T) -> Double?): List<T> =
    items.sortedWith { a, b ->
        val x = key(a)
        val y = key(b)
        when {
            x == null && y == null -> 0
            x == null -> 1
            y == null -> -1
            else -> y.compareTo(x)
        }
    }.take(n)

// ── Dates (format.ts asofText / day / when) ──

private val DAY_ONLY = Regex("""^\d{4}-\d{2}-\d{2}$""")
private val HHMM = DateTimeFormatter.ofPattern("HH:mm", Locale.UK)
private val DATED = DateTimeFormatter.ofPattern("d MMM HH:mm", Locale.US)
private val WHEN = DateTimeFormatter.ofPattern("EEE d MMM", Locale.UK)

internal fun parseAsofMs(asof: String?): Long? {
    if (asof.isNullOrEmpty()) return null
    if (DAY_ONLY.matches(asof)) {
        return runCatching {
            LocalDate.parse(asof).atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli()
        }.getOrNull()
    }
    return runCatching { Instant.parse(asof).toEpochMilli() }.getOrNull()
        ?: runCatching { OffsetDateTime.parse(asof).toInstant().toEpochMilli() }.getOrNull()
        ?: runCatching {
            java.time.LocalDateTime.parse(asof).atZone(ZoneOffset.UTC).toInstant().toEpochMilli()
        }.getOrNull()
}

private fun amsterdamTime(ms: Long?): String =
    if (ms == null) "unknown" else Instant.ofEpochMilli(ms).atZone(AMS).format(HHMM)

/** A day-only as-of prints `10 Dec` (with the year in another year); a timestamp prints `23:36` Amsterdam. */
internal fun asofText(asof: String?, nowMs: Long): String {
    val ms = parseAsofMs(asof)
    if (ms == null || asof == null || !DAY_ONLY.matches(asof)) return amsterdamTime(ms)
    val d = Instant.ofEpochMilli(ms).atZone(ZoneOffset.UTC)
    val day = "${d.dayOfMonth} ${d.month.getDisplayName(TextStyle.SHORT, Locale.US)}"
    val year = Instant.ofEpochMilli(nowMs).atZone(ZoneOffset.UTC).year
    return if (d.year == year) day else "$day ${d.year}"
}

/** [asofText] with the day a timestamp is of: `20 Dec 22:20` Amsterdam (format.ts asofWords), for a run that can be days old. */
internal fun asofDated(asof: String?, nowMs: Long): String {
    val ms = parseAsofMs(asof)
    return if (ms == null || DAY_ONLY.matches(asof!!)) asofText(asof, nowMs) else Instant.ofEpochMilli(ms).atZone(AMS).format(DATED)
}

/** `day()` in widgets.ts: a slice's own date, said on the slice itself. */
private fun day(value: String?): String {
    if (value == null || parseAsofMs(value) == null) return DASH
    return asofText(value, widgetsNow())
}

private fun whenAt(seconds: Double?): Pair<String?, String?> {
    if (seconds == null) return null to null
    val z = Instant.ofEpochSecond(seconds.toLong()).atZone(AMS)
    return z.format(WHEN) to z.format(HHMM)
}

/** A tile's history without its gaps; none at all under two points (`line()` in widgets.ts). */
private fun lineOf(e: List<JsonElement>): List<Double>? = e.mapNotNull { it.d() }.takeIf { it.size > 1 }

// ── The six board slices ──

private val NAME = Col("name", "Name", "text")
private val MCAP = Col("mcap", "Market cap", "currency")

private fun agCards(data: JsonElement?): List<JsonObject> {
    val d = asObj(data)
    if (d.num("schema") != 2.0) return d.arrOr("cards").map { asObj(it) }
    val keys = d.arrOr("keys").map { jsStr(it) }
    val odd = d.objOr("odd")
    return d.arrOr("rows").mapIndexed { i, row ->
        if (row is JsonArray) {
            JsonObject(keys.mapIndexedNotNull { j, k -> row.getOrNull(j)?.let { k to it } }.toMap())
        } else {
            asObj(odd[i.toString()])
        }
    }
}

private fun row(
    id: String,
    cells: LinkedHashMap<String, String>,
    tones: LinkedHashMap<String, Int> = LinkedHashMap(),
    line: List<Double>? = null,
) = WRow(id, cells, tones, line)

val WIDGETS: List<WidgetDef> = listOf(
    WidgetDef(
        id = "ag-top",
        board = "module_asymmetric_growth",
        part = "ag-top",
        title = "Asymmetric Growth",
        scope = "top 12 by points",
        description = "The twelve names with the most Asymmetric Growth points, with revenue growth and price to sales.",
        honestScope = "From the board build, not live; ties keep the board order.",
        select = { data ->
            val cols = listOf(
                NAME,
                Col("points", "Points", "number"),
                Col("growth", "Rev growth", "percent"),
                Col("ps", "P/S", "number"),
                MCAP,
            )
            val rows = topBy(agCards(data)) { it.num("total_points") }.map { c ->
                val ticker = jsStr(c["ticker"])
                val pts = c.num("total_points")
                val growth = c.num("rev_growth")?.times(100)
                val ps = c.num("ps_ratio")
                val mcap = c.num("market_cap")
                val cells = linkedMapOf(
                    "name" to fmtCell("text", c.str("name")),
                    "ticker" to fmtCell("text", c.str("ticker")),
                    "points" to fmtCell("number", pts, 0),
                    "growth" to fmtCell("percent", growth, 1),
                    "ps" to fmtCell("number", ps, 1),
                    "mcap" to fmtCell("currency", mcap, symbol = "$"),
                )
                val tones = linkedMapOf(
                    "points" to toneOf(pts), "growth" to toneOf(growth), "ps" to toneOf(ps),
                )
                row(ticker, cells, tones)
            }
            WBody(cols, rows)
        },
    ),
    WidgetDef(
        id = "swing-top",
        board = "module_swing_potential",
        part = "swing-top",
        title = "Swing Potential",
        scope = "top 12 by RS",
        description = "The twelve strongest Swing Potential names by relative strength, with the price and its 1D and 1W change.",
        honestScope = "Prices from the last nightly build, not live quotes.",
        select = { data ->
            val cols = listOf(
                NAME,
                Col("quote", "Price", "price"),
                Col("rs", "RS", "number"),
                Col("rr", "R/R", "number"),
            )
            val rows = topBy(asObj(data).arrOr("rows").map { asObj(it) }) { it.num("rs_rating") }.map { r ->
                val ticker = jsStr(r["ticker"])
                val price = r.num("price")
                val rs = r.num("rs_rating")
                val rr = r.num("rr")
                val cells = linkedMapOf(
                    "name" to fmtCell("text", r.str("name")),
                    "ticker" to fmtCell("text", r.str("ticker")),
                    "quote" to fmtPrice(price, "$"),
                    "d1" to fmtCell("percent", r.num("change_pct")?.times(100), 2),
                    "w1" to fmtCell("percent", r.num("change_1w")?.times(100), 2),
                    "rs" to fmtCell("number", rs, 1),
                    "rr" to fmtCell("number", rr, 1),
                )
                row(ticker, cells, linkedMapOf("quote" to toneOf(r.num("change_pct")), "rs" to toneOf(rs), "rr" to toneOf(rr)))
            }
            WBody(cols, rows)
        },
    ),
    WidgetDef(
        id = "fund-top",
        board = "module_fundamentals",
        part = "fund-top",
        title = "Fundamentals",
        scope = "top 12 by Rule of 40",
        description = "The twelve names with the highest Rule of 40 score, with the free cash flow margin behind it.",
        honestScope = "Each row is the period the board names for that company; periods differ between rows.",
        select = { data ->
            val cols = listOf(
                NAME,
                Col("ro40", "Rule of 40", "number"),
                Col("fcf", "FCF margin", "percent"),
                MCAP,
            )
            val rows = topBy(asObj(data).arrOr("rows").map { asObj(it) }) { it.num("ro40") }.map { r ->
                val ticker = jsStr(r["ticker"])
                val ro40 = r.num("ro40")
                val fcf = r.num("fcf_margin")?.times(100)
                val mcap = r.num("market_cap")
                val cells = linkedMapOf(
                    "name" to fmtCell("text", r.str("name")),
                    "ticker" to fmtCell("text", r.str("ticker")),
                    "ro40" to fmtCell("number", ro40, 1),
                    "fcf" to fmtCell("percent", fcf, 1),
                    "mcap" to fmtCell("currency", mcap, symbol = "$"),
                )
                row(ticker, cells, linkedMapOf("ro40" to toneOf(ro40), "fcf" to toneOf(fcf)))
            }
            WBody(cols, rows)
        },
    ),
    WidgetDef(
        id = "rel-themes",
        board = "module_relatedness",
        part = "rel-themes",
        title = "Relatedness",
        scope = "largest themes",
        description = "The twelve broadest themes of the Relatedness board, by how many companies carry them.",
        honestScope = "Coarse themes only; a company counts once, under its own coarse theme.",
        select = { data ->
            class Counted(var count: Int = 0, var mcap: Double = 0.0)
            val themes = LinkedHashMap<String, Counted>()
            val d = asObj(data)
            for (t in d.arrOr("themes").map { asObj(it) }) {
                val name = t.str("theme") ?: continue
                themes[name] = Counted(t.num("count")?.toInt() ?: 0, t.num("mcap") ?: 0.0)
            }
            for (c in d.arrOr("companies").map { asObj(it) }) {
                val theme = c.str("theme_coarse") ?: continue
                val entry = themes.getOrPut(theme) { Counted() }
                entry.count += 1
                entry.mcap += c.num("market_cap") ?: 0.0
            }
            val cols = listOf(
                Col("theme", "Theme", "text"),
                Col("count", "Companies", "number"),
                Col("mcap", "Market cap", "currency"),
            )
            val rows = topBy(themes.entries.toList()) { it.value.count.toDouble() }.map { (theme, entry) ->
                val cells = linkedMapOf(
                    "theme" to fmtCell("text", theme),
                    "count" to fmtCell("number", entry.count.toDouble(), 0),
                    "mcap" to fmtCell("currency", entry.mcap, symbol = "$"),
                )
                WRow(theme, cells)
            }
            WBody(cols, rows)
        },
    ),
    WidgetDef(
        id = "comove-top",
        board = "module_comovement",
        part = "comove-top",
        title = "Co-movement",
        scope = "tightest clusters",
        description = "The twelve significant clusters whose members move together most, with the last residual move.",
        honestScope = "Significant clusters only; the catch-all cluster of each level is left out, and a cluster that is the same at two levels stands once.",
        select = { data ->
            val cols = listOf(
                Col("label", "Cluster", "text"),
                Col("n", "Members", "number"),
                Col("corr", "Mean corr", "number"),
                Col("residual", "Last residual", "percent"),
            )
            val groups = asObj(asObj(data)["groups"]).values.map { asObj(it) }
                .filter { it["significant"].isTrue() && !it["catchall"].isTrue() }
            val rows = topBy(groups) { it.num("mean_corr") }.map { g ->
                val label = g.str("cluster_label")
                val n = g.num("cluster_n")
                val corr = g.num("mean_corr")
                val residual = g.num("last_residual_pct")
                val cells = linkedMapOf(
                    "label" to fmtCell("text", label),
                    "n" to fmtCell("number", n, 0),
                    "corr" to fmtCell("number", corr, 2),
                    "residual" to fmtCell("percent", residual, 2),
                )
                row(jsStr(g["cluster_id"]), cells, linkedMapOf("corr" to toneOf(corr), "residual" to toneOf(residual))).copy(detail = g.str("cut_word"))
            }
            WBody(cols, rows)
        },
    ),
    WidgetDef(
        id = "13f-value",
        board = "module_sec_13f",
        part = "13f-value",
        title = "SEC 13F",
        scope = "top 12 by value held",
        description = "The twelve names institutions hold the most of by value, with their holders and net flow of shares.",
        honestScope = "The last complete 13F quarter; filers report 45 days after it ends.",
        select = { data ->
            val board = asObj(data)
            val cols = board.arrOr("cols").map { jsStr(it) }
            val at = { name: String -> cols.indexOf(name) }
            val value = at("value")
            val holders = at("holders")
            val netflow = at("netflow")
            fun figure(cells: JsonArray, index: Int): Double? =
                if (index < 0) null else (cells.getOrNull(index) as? JsonArray)?.getOrNull(1).d()
            fun flow(cells: JsonArray): Double? {
                if (netflow < 0) return null
                val label = jsStr((cells.getOrNull(netflow) as? JsonArray)?.getOrNull(0) ?: JsonNull)
                return if (label.endsWith("%")) figure(cells, netflow) else null
            }
            val rows = board.arrOr("rows").map { it as? JsonArray ?: JsonArray(emptyList()) }
            val columns = listOf(
                NAME,
                Col("value", "Value", "currency"),
                Col("holders", "Holders", "number"),
                Col("flow", "Net flow", "percent"),
            )
            val mapped = topBy(rows) { row -> (row.getOrNull(3) as? JsonArray)?.let { figure(it, value) } }.map { row ->
                val cells = row.getOrNull(3) as? JsonArray ?: JsonArray(emptyList())
                val ticker = jsStr(row.getOrNull(0))
                val valueN = figure(cells, value)
                val holdersN = figure(cells, holders)
                val flowN = flow(cells)
                val cellMap = linkedMapOf(
                    "name" to fmtCell("text", row.getOrNull(1).s()),
                    "ticker" to fmtCell("text", row.getOrNull(0).s()),
                    "value" to fmtCell("currency", valueN, symbol = "$"),
                    "holders" to fmtCell("number", holdersN, 0),
                    "flow" to fmtCell("percent", flowN, 2),
                )
                row(ticker, cellMap, linkedMapOf("flow" to toneOf(flowN)))
            }
            WBody(columns, mapped)
        },
    ),
)

/** The cross-asset derivatives stress block (#64): the Welcome job's `macro-stress` part. */
val STRESS_WIDGET = WidgetDef(
    id = "macro-stress",
    board = "module_welcome",
    part = "macro-stress",
    title = "Derivatives stress",
    scope = "CFTC, rates + energy",
    description = "How crowded speculative futures positioning is against its own last 104 weeks: rates and energy legs, one regime.",
    honestScope = "CFTC positions, the newest report of each week; size of positioning, not direction; not a signal.",
    select = { data ->
        val cols = listOf(
            Col("leg", "Leg", "text"),
            Col("z", "Stress z", "number"),
            Col("regime", "Regime", "text"),
            Col("asof", "Positions", "text"),
        )
        if (data is JsonNull) {
            WBody(cols)
        } else {
        val part = asObj(data)
        val legRows = part.arrOr("legs").map { asObj(it) }.map { leg ->
            val z = leg.num("z")
            val stale = leg["stale"].isTrue()
            WRow(
                id = leg.str("leg") ?: "",
                cells = linkedMapOf(
                    "leg" to fmtCell("text", leg.str("label")),
                    "what" to fmtCell("text", leg.str("what")),
                    "z" to fmtCell("number", z, 2),
                    "regime" to DASH,
                    "why" to DASH,
                    "asof" to fmtCell("text", leg.str("as_of")),
                ),
                tones = linkedMapOf("z" to toneOf(z), "asof" to if (stale) -1 else 0),
            )
        }
        val reasons = part.arrOr("degraded_reasons").map { jsStr(it) }
        val compositeZ = part.num("composite")
        val composite = WRow(
            id = "composite",
            cells = linkedMapOf(
                "leg" to "Composite",
                "what" to "rules ${part.str("rules_version") ?: DASH}, ${legRows.size} legs weighted",
                "z" to fmtCell("number", compositeZ, 2),
                "regime" to fmtCell("text", part.str("regime")),
                "why" to fmtCell("text", reasons.joinToString("; ").ifEmpty { null }),
                "asof" to fmtCell("text", part.str("as_of")),
            ),
            tones = linkedMapOf("z" to toneOf(compositeZ)),
        )
        WBody(cols, legRows + composite)
        }
    },
)

// ── The seven macro widgets (the Welcome job's parts) ──

val BREADTH_WIDGET = WidgetDef(
    id = "macro-breadth",
    board = "module_welcome",
    part = "macro-breadth",
    title = "Market breadth",
    scope = "board universe, daily",
    description = "How many of the board universe’s companies rose, and how many trade above their 50-day average or near their 52-week high.",
    honestScope = "Operating companies of the board universe, split-basis daily closes; the last 20 sessions in each line.",
    select = { data ->
        val p = asObj(data)
        val l = p.objOr("line")
        val raw = l.arrOr("pct_above_50d").map { it.d() }
        val move = net(raw.getOrNull(raw.lastIndex), raw.getOrNull(raw.size - 2))
        fun count(n: JsonElement?, of: JsonElement?): String =
            "${fmtNum(n.d())} of ${fmtNum(of.d())} names"
        fun pctOf(v: Double?): String = if (v == null) DASH else "${fmtNum(v, 1)}%"
        val adv = p.num("advancers")
        val dec = p.num("decliners")
        val adNet = net(adv, dec)
        val tiles = listOf(
            WTile(
                "% above 50-day average",
                pctOf(p.num("pct_above_50d")),
                "${count(p["above_50d"], p["above_50d_of"])} · ${signed(move, 1)} pp vs prior session",
                toneOf(move), lineOf(l.arrOr("pct_above_50d")),
            ),
            WTile(
                "Advancers − decliners",
                signed(adNet, 0),
                "${fmtNum(adv)} up · ${fmtNum(dec)} down",
                toneOf(adNet), lineOf(l.arrOr("ad_net")),
            ),
            WTile(
                "Within 5% of 52-week high",
                pctOf(p.num("pct_near_high")),
                count(p["near_high"], p["near_high_of"]),
                0,
            ),
            WTile(
                "Names with a bar",
                if (p.num("names") == null) DASH else "${fmtNum(p.num("names"))} of ${fmtNum(p.num("universe"))}",
                null,
                0,
            ),
        )
        WBody(tiles = tiles)
    },
)

private fun inUnit(value: Double?, unit: String, change: Boolean = false): String {
    if (value == null) return DASH
    val sign = signOf(value, if (unit.isEmpty()) 1 else 2, change)
    val a = abs(value)
    return when (unit) {
        "%" -> if (change) "$sign${fmtNum(a, 2)} pp" else "${fmtNum(a, 2)}%"
        "USD mn" -> "$sign${fmtCompact(a * 1e6, "$")}"
        "USD bn" -> "$sign${fmtCompact(a * 1e9, "$")}"
        "USD" -> "$sign$${fmtNum(a, 2)}"
        else -> "$sign${fmtNum(a, 1)}"
    }
}

private val BOARD_TILES = listOf(
    "swing" to "Swing regime",
    "turnaround" to "Turnaround kept",
    "sector" to "Strongest sector",
    "earnings" to "Earnings Radar cards",
)

/** Why the Radar's tile has no number: its job stopped storing the count (RC-ER0, `NO_CARDS` in widgets.ts). */
const val NO_CARDS = "not counted since the Radar became an options list"

val BOARDS_WIDGET = WidgetDef(
    id = "macro-boards",
    board = "module_welcome",
    part = "macro-boards",
    title = "Boards at a glance",
    scope = "each on its own day",
    description = "The Swing regime, the Turnaround picks kept, the strongest sector fund and the Earnings Radar cards, as each board stored them.",
    honestScope = "Each tile is its board’s own stored number for the day it prints; the boards build on their own schedules, so the days can differ.",
    select = { data ->
        val tiles = asObj(asObj(data)["tiles"])
        val out = BOARD_TILES.map { (id, label) ->
            val t = tiles[id] as? JsonObject ?: return@map WTile(label, DASH, NO_CARDS.takeIf { id == "earnings" })
            when (id) {
                "swing" -> {
                    val value = clampPart(t.str("regime") ?: DASH)
                    if (t["spy_missing"].isTrue()) {
                        WTile(label, value, "SPY bar missing · ${day(t.str("as_of"))}")
                    } else {
                        val sub = "SPY ${fmtNum(t.num("spy_price"), 2)} vs 200-day ${fmtNum(t.num("spy_sma200"), 2)} · ${day(t.str("as_of"))}"
                        WTile(label, value, sub)
                    }
                }
                "sector" -> {
                    val ticker = t.str("ticker")
                    val rs = t.str("rs_ratio")
                    val value = if (ticker == null || rs == null) DASH else
                        "${clampPart(ticker, maxOf(1, 14 - rs.length))} $rs"
                    val sub = "${t.str("name") ?: DASH} · RS-Ratio vs ${t.str("benchmark") ?: DASH} · ${day(t.str("as_of"))}"
                    WTile(label, value, sub)
                }
                else -> WTile(label, clampPart(fmtNum(t.num("count"))), "counted ${day(t.str("as_of"))}")
            }
        }
        WBody(tiles = out)
    },
)

private val VIX_ROWS = listOf(
    "VIX9D" to 9, "VIX" to 30, "VIX3M" to 93, "VIX6M" to 183, "VIX1Y" to 365, "VVIX" to null,
)

val VIX_WIDGET = WidgetDef(
    id = "macro-vix",
    board = "module_welcome",
    part = "macro-vix",
    title = "VIX term structure",
    scope = "Cboe indices",
    description = "Cboe’s volatility indices from 9 days to 1 year, and VVIX, with the change from the prior session.",
    honestScope = "Index term structure, not the futures curve; each index its own close.",
    select = { data ->
        val cols = listOf(
            Col("index", "Index", "text"),
            Col("level", "Level", "number"),
            Col("change", "Change, pt", "number"),
        )
        if (data is JsonNull) {
            WBody(cols)
        } else {
        val p = asObj(data)
        val curve = LinkedHashMap<String, JsonObject>()
        p.arrOr("curve").map { asObj(it) }.forEach { c -> curve[c.str("series") ?: ""] = c }
        val vvix = p.objOr("vvix")
        val ratio = p.num("vix3m_over_vix")
        val rows = VIX_ROWS.map { (series, days) ->
            val c = if (series == "VVIX") vvix else curve[series] ?: EMPTY
            var detail = if (days == null) "volatility of VIX · ${day(vvix.str("as_of"))}" else "$days days"
            if (series == "VIX3M" && ratio != null) {
                detail += " · ${fmtNum(ratio, 2)}× VIX" +
                    if (ratio > 1) ", contango" else if (ratio < 1) ", backwardation" else ""
            }
            val level = c.num("value")
            val change = c.num("change")
            WRow(
                id = series,
                cells = linkedMapOf(
                    "index" to series,
                    "detail" to detail,
                    "level" to fmtCell("number", level, 2),
                    "change" to fmtCell("number", change, 2),
                ),
                tones = linkedMapOf("change" to toneOf(change)),
            )
        }
        WBody(cols, rows)
        }
    },
)

/** The score's rows in their fixed order: a row the part does not hold is "—" in its place. */
private val RISK_INPUTS = listOf(
    "trend" to "S&P 500 trend",
    "vix" to "VIX",
    "credit" to "Credit spread",
    "audjpy" to "AUD/JPY",
    "copper_gold" to "Copper / gold",
)

/** The risk-on / risk-off score and the five rows it is the mean of (#1820 step 6). The words follow the part's own
 * cut-offs, so the app holds no threshold. A withheld score is `DEGRADED` with its reason, never a number. */
val RISK_WIDGET = WidgetDef(
    id = "macro-risk",
    board = "module_welcome",
    part = "macro-risk",
    title = "Risk-on / risk-off",
    scope = "0-100, five inputs",
    description = "How the last year ranks today: 100 is the most risk-on day of the last 252 sessions, 0 the most risk-off, over five equal inputs.",
    honestScope = "A description, not a signal: three of the five inputs are equity risk. Not the Swing regime, which has its own rule. All five are read on one day; copper and gold are front-month futures, not roll-adjusted.",
    select = { data ->
        val cols = listOf(
            Col("input", "Input", "text"),
            Col("value", "0-100", "number"),
            Col("reads", "Reads", "text"),
            Col("asof", "Day", "text"),
        )
        if (data is JsonNull) {
            WBody(cols)
        } else {
            val part = asObj(data)
            val cuts = part.arrOr("regimes").map { asObj(it) }
            // The word follows the figure as printed: 39.6 prints 40, so it reads as 40.
            fun word(value: Double?): String? = value?.let { v ->
                cuts.firstOrNull { cut -> cut.num("below")?.let { Math.round(v) < it } ?: true }?.str("regime")
            }
            fun row(id: String, label: String, value: Double?, reads: String?, asof: String?, detail: String?) = WRow(
                id = id,
                cells = linkedMapOf(
                    "input" to label,
                    "value" to fmtCell("number", value, 0),
                    "reads" to fmtCell("text", reads),
                    "asof" to day(asof),
                ),
                detail = detail,
            )
            val inputs = part.arrOr("inputs").map { asObj(it) }.associateBy { it.str("input") }
            val rows = RISK_INPUTS.map { (id, label) ->
                val input = inputs[id] ?: EMPTY
                val value = input.num("value")
                row(id, label, value, word(value), input.str("as_of"), input.str("what"))
            }
            val reasons = part.arrOr("degraded_reasons").map { jsStr(it) }
            val why = reasons.joinToString("; ").ifEmpty { "mean of the five" }
            val score = row("score", "Score", part.num("composite"), part.str("regime"), part.str("as_of"), why)
            WBody(cols, listOf(score) + rows)
        }
    },
)

val CURVE_WIDGET = WidgetDef(
    id = "macro-curve",
    board = "module_welcome",
    part = "macro-curve",
    title = "Yield curve",
    scope = "US Treasury, par",
    description = "The US Treasury par yield curve on its newest session, with the 2s10s and 3m10y spreads.",
    honestScope = "Par yields, not CMT; every maturity takes the same width, so the slope between two points is not per year.",
    select = { data ->
        val p = asObj(data)
        val spreads = p.objOr("spreads")
        fun spread(key: String, source: String): String {
            val s = spreads[key] as? JsonObject ?: EMPTY
            return "$key ${signed(s.num("value"), 2)} pp ($source, ${day(s.str("as_of"))})"
        }
        val older = p.num("tenors_older") ?: 0.0
        val rows = p.arrOr("tenors").map { asObj(it) }
            .filter { it.num("months") != null }
            .mapIndexed { step, t ->
                val value = t.num("value")
                val tenor = t.str("tenor") ?: DASH
                WRow(
                    id = tenor,
                    cells = linkedMapOf(
                        "tenor" to tenor,
                        "yield" to if (value == null) DASH else "${fmtNum(value, 2)}%",
                    ),
                    line = value?.let { listOf(step.toDouble(), it) },
                )
            }
        val olderText = if (older > 0) {
            val n = if (older == Math.floor(older)) older.toLong().toString() else older.toString()
            " $n ${if (older == 1.0) "maturity is" else "maturities are"} from an older session and left out."
        } else ""
        val method = "US Treasury daily par yield curve, one step per maturity. " +
            "${spread("2s10s", "FRED T10Y2Y")}; " +
            "${spread("3m10y", "par 10Y − 3M, same session")}." + olderText
        val cols = listOf(Col("tenor", "Tenor", "text"), Col("yield", "Par yield, %", "number"))
        WBody(cols, rows, note = method)
    },
)

private val SERIES_TILES = listOf(
    "DGS2" to "US 2-year yield",
    "US10Y" to "US 10-year yield",
    "DGS30" to "US 30-year yield",
    "T10YIE" to "10-year breakeven inflation",
    "BAMLH0A0HYM2" to "High-yield OAS",
    "BAMLC0A0CM" to "Investment-grade OAS",
    "MORTGAGE30US" to "30-year mortgage rate",
    "WALCL" to "Fed balance sheet",
    "RRPONTSYD" to "Overnight reverse repo",
    "DCOILWTICO" to "WTI crude",
    "MOVE" to "MOVE (bond volatility)",
)

/** Yields, credit spreads and MOVE: a rise is tighter money or more risk, so it reads as bad news (#2098, `UP_IS_BAD` in widgets.ts). */
private val UP_IS_BAD = setOf("DGS2", "US10Y", "DGS30", "BAMLH0A0HYM2", "BAMLC0A0CM", "MORTGAGE30US", "MOVE")

val SERIES_WIDGET = WidgetDef(
    id = "macro-series",
    board = "module_welcome",
    part = "macro-series",
    title = "Macro series",
    scope = "FRED, Yahoo",
    description = "Treasury yields, inflation breakeven, credit spreads, mortgage rate, Fed liquidity, oil and MOVE.",
    honestScope = "Each tile its own last print and date; weekly series lag.",
    select = { data ->
        val tiles = LinkedHashMap<String, JsonObject>()
        asObj(data).arrOr("tiles").map { asObj(it) }.forEach { t -> tiles[t.str("series") ?: ""] = t }
        val out = SERIES_TILES.map { (series, label) ->
            val t = tiles[series] ?: return@map WTile(label, DASH)
            val unit = t.str("unit") ?: ""
            val change = t.num("change")
            WTile(
                label = t.str("label") ?: label,
                value = inUnit(t.num("value"), unit),
                sub = "${inUnit(change, unit, change = true)} vs prior print · ${day(t.str("as_of"))}",
                tone = if (series in UP_IS_BAD) -toneOf(change) else toneOf(change),
                line = lineOf(t.arrOr("line")),
            )
        }
        WBody(tiles = out)
    },
)

val CALENDAR_WIDGET = WidgetDef(
    id = "macro-calendar",
    board = "module_welcome",
    part = "macro-calendar",
    title = "Economic calendar",
    scope = "next 7 days, top 12",
    description = "The twelve most important US releases and Fed Board appearances of the next seven days, in time order.",
    honestScope = "Fed Board members only; regional Fed presidents’ speeches have no source. Times in Amsterdam.",
    select = { data ->
        // A phone line has no room for five columns: the event whole, and what belongs to it on the line under it.
        val rows = asObj(data).arrOr("events").map { asObj(it) }.mapIndexed { index, e ->
            val (date, time) = whenAt(e.num("ts"))
            WRow(
                id = "${jsStr(e["ts"])}-${jsStr(e["event"])}-${jsStr(e["type"])}-$index",
                cells = linkedMapOf("event" to (e.str("event") ?: DASH)),
                detail = listOfNotNull(
                    listOfNotNull(date, time).joinToString(" ").ifEmpty { null }, e.str("period"), "importance ${fmtNum(e.num("importance"))}",
                    e.str("forecast")?.let { "forecast $it" }, e.str("prev")?.let { "prior $it" },
                ).joinToString(" · "),
            )
        }
        WBody(listOf(Col("event", "Event", "text")), rows)
    },
)

val MACRO_WIDGETS: List<WidgetDef> = listOf(
    BREADTH_WIDGET, BOARDS_WIDGET, VIX_WIDGET, RISK_WIDGET, CURVE_WIDGET, SERIES_WIDGET, CALENDAR_WIDGET,
)

/** Every Welcome panel in DashboardScreen's default order (top-to-bottom, left-to-right), without PRICE_WIDGET. */
val ALL_WIDGETS: List<WidgetDef> = WIDGETS + STRESS_WIDGET + MACRO_WIDGETS

/** A part's own as_of wins over its board's data_asof, and an own null is no date at all, as `asofOf` in widgets.ts. */
internal fun asofOf(root: JsonObject): String? {
    val data = root["data"] as? JsonObject
    val own = data?.get("as_of")
    val isPart = (root["part"] as? JsonPrimitive)?.isString == true
    if (isPart && own is JsonNull) return null
    if (isPart) data?.str("as_of")?.let { return it }
    return (root["data_asof"] as? JsonPrimitive)?.takeIf { it.isString }?.content
}

/** Parse one part envelope and run the widget's slice; null when the bytes are not a JSON envelope. */
internal fun parseWidget(part: String, select: (JsonElement) -> WBody, body: ByteArray): WidgetPayload? = runCatching {
    val root = json.parseToJsonElement(body.decodeToString()) as? JsonObject ?: error("not an object")
    val data = root["data"] ?: JsonNull
    val runId = jsStr(root["run_id"]).takeIf { it != "null" && it != "undefined" } ?: ""
    WidgetPayload(select(data), asofOf(root), runId)
}.getOrNull()
