package com.revenuechaser.v2.ui

import com.revenuechaser.v2.contract.ENVELOPE_SCHEMA_VERSION
import com.revenuechaser.v2.contract.Envelope
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import java.math.BigDecimal
import java.math.RoundingMode
import java.text.DecimalFormat
import java.text.DecimalFormatSymbols
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale
import kotlin.math.abs
import kotlin.math.roundToLong

/*
 * The generic screener's data side on the phone (Fundamentals plan step 7, rows P3, W8, W9, W16): a board's `layout`
 * plus its envelope `data` become row cards of label and value lines. A port of the web's `v2/web/src/screener/
 * select.ts`, so both surfaces print the same figures: v1's number forms (`usd`, `fmtPct`, `pts`, `periodAge`), and
 * a missing value is an empty value (contract §11). Pure Kotlin, so the JVM unit test pins it.
 */

/** One column of a layout table (`envelope.ts` `ColumnSpec`), the fields the phone reads. */
data class ScreenColumn(
    val key: String, val label: String, val kind: String, val precision: Int?, val symbol: String, val detailKey: String?,
    /** false for a column nobody would rank by (contract §11); the sort sheet leaves it out. */
    val sortable: Boolean = true,
    /** The layout's own label, where the board gives a full one ([ScreenKit.names]): a card's chip has room for `Q`, not for `Quality`. */
    val short: String = label,
)

/** A gate chip on the card (W10): `Ro40 79`, toned by v1 `ruleState` (`pass`, `fail`, `unknown`). */
data class GateChip(val label: String, val state: String)

/** A label and value line of a row card; `detail` is the muted second line (`figure · detail`, contract §11). */
data class Line(val key: String, val label: String, val value: String, val detail: String? = null, val partial: Boolean = false)

data class ScreenRow(
    val id: String,
    val ticker: String?,
    val name: String?,
    /** Line 2 of the card (P3): three figures. */
    val face: List<Line>,
    /** The card's gate chips (W10), right of the name; none on a tab without gate columns. */
    val gates: List<GateChip>,
    /** Turnaround's commodity badge (W16): Energy or Basic Materials. */
    val commodity: Boolean,
    /** Every column after the first, in the layout's order: the sheet's first block. */
    val lines: List<Line>,
    /** A Turnaround pool row: shown for reference, drawn muted (W16). */
    val muted: Boolean,
    /** The payload row says the instrument is an ETF: the tile is a pill (contract §9.1). */
    val etf: Boolean = false,
    /** The payload row, for the detail sheet (`fund.kt`). */
    val payload: JsonObject,
)

data class ScreenTab(
    val id: String, val title: String, val rows: List<ScreenRow>, val pool: List<ScreenRow>, val rowsFrom: String?, val detailPart: String?,
    val columns: List<ScreenColumn> = emptyList(),
)

data class ScreenerBoard(val title: String, val head: String?, val tabs: List<ScreenTab>, val asof: String?, val runId: String)

// ── v1's number forms (`module_fundamentals/report.py`, as `select.ts`) ──

/** JS `toFixed`: the exact binary value rounded half away from zero, so a figure prints as on the web. */
internal fun fixed(v: Double, digits: Int, grouped: Boolean = false): String {
    val pattern = (if (grouped) "#,##0" else "0") + if (digits > 0) "." + "0".repeat(digits) else ""
    return DecimalFormat(pattern, DecimalFormatSymbols(Locale.US)).apply { roundingMode = RoundingMode.HALF_UP }.format(BigDecimal(v))
}

/** v1 `usd`: `$` and `B` with two decimals, `M` / `K` with one, whole dollars below; a trillion is `$4.43T`, as on the web. [sym] is v1 `money`'s
 * per-row currency: the same scaling, one copy (#2241). */
fun usd(v: Double, sym: String = "$"): String {
    val a = abs(v)
    val s = if (v < 0) "-" else ""
    return when {
        a >= 1e12 -> "$s$sym${fixed(a / 1e12, 2)}T"
        a >= 1e9 -> "$s$sym${fixed(a / 1e9, 2)}B"
        a >= 1e6 -> "$s$sym${fixed(a / 1e6, 1)}M"
        a >= 1e3 -> "$s$sym${fixed(a / 1e3, 1)}K"
        else -> "$s$sym${a.roundToLong()}"
    }
}

/** v1 `fmtPct`: a fraction as a percentage with one decimal, no sign. */
fun fmtPct(v: Double): String = "${fixed(v * 100, 1)}%"

/** v1 `pts` (Turnaround's Ro40 change): signed, one decimal. */
fun pts(v: Double): String = "${if (v >= 0) "+" else ""}${fixed(v, 1)}"

/** The web's `price` (contract §3): grouped, two places, four under 1. */
fun priceText(v: Double, symbol: String, precision: Int?): String = symbol + fixed(v, precision ?: if (abs(v) < 1) 4 else 2, grouped = true)

/** v1 `priceMoves` (D2): a move in percent, `+` from zero up, one decimal (`fmtPct`); missing is "" (contract §11). */
fun movePct(v: Double?): String = if (v == null) "" else "${pts(v)}%"

/** v1 `periodAge`: "ended N mo ago", "" when no end is known. */
fun periodAge(c: JsonObject, nowMs: Long): String {
    val end = c.str("quality_period_end") ?: c.str("anchor_period_end") ?: return ""
    val ms = runCatching { nowMs - LocalDate.parse(end.take(10)).atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli() }.getOrNull()
    if (ms == null || ms < 0) return ""
    return "ended ${Math.round(ms / (30.44 * 864e5))} mo ago"
}

// ── JSON helpers ──

internal fun JsonObject.str(key: String): String? = (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content?.ifEmpty { null }
internal fun JsonObject.num(key: String): Double? = (this[key] as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull?.takeIf { it.isFinite() }
internal fun JsonObject.obj(key: String): JsonObject? = this[key] as? JsonObject
internal fun JsonObject.arr(key: String): List<JsonElement> = (this[key] as? JsonArray) ?: emptyList()
internal fun JsonObject.truthy(key: String): Boolean = when (val p = this[key]) {
    null, JsonNull -> false
    is JsonPrimitive -> if (p.isString) p.content.isNotEmpty() else p.booleanOrNull ?: p.doubleOrNull?.let { it != 0.0 } ?: false
    else -> true
}

/** JS `String(v)` of a JSON scalar: a whole number has no `.0`. */
internal fun jsString(e: JsonElement?): String? {
    val p = e as? JsonPrimitive ?: return null
    if (p is JsonNull) return null
    if (p.isString) return p.content
    p.booleanOrNull?.let { return it.toString() }
    val d = p.doubleOrNull ?: return p.content
    return if (d == Math.floor(d) && abs(d) < 1e15) d.toLong().toString() else d.toString()
}

/** The web's `wordsOf`: an answer with every sentence through [say]; the fields named in [keep] hold ids, not words, and stay. */
internal fun wordsOf(o: JsonObject, keep: Set<String>, say: (String) -> String): JsonObject {
    fun walk(e: JsonElement): JsonElement = when {
        e is JsonPrimitive && e.isString -> JsonPrimitive(say(e.content))
        e is JsonArray -> if ((e.firstOrNull() as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull != null) e else JsonArray(e.map(::walk))
        e is JsonObject -> JsonObject(e.mapValues { (k, v) -> if (k in keep) v else walk(v) })
        else -> e
    }
    return walk(o) as JsonObject
}

// ── The mapping ──

// v1 `TURN_WHY`: a pool row's reasons, in words.
private val TURN_WHY = mapOf(
    "base" to "growth base", "event" to "deal closed", "fyshift" to "FY change", "oneoff" to "one-off",
    "ebit_floor" to "EBIT under -30%", "no_ebit" to "no EBIT",
)

// P3: the card's second line is the layout's first three figure columns after the first, left to right; the gate
// columns are on line 1 as chips.
private val FACE_KINDS = setOf("percent", "currency", "number")

/** Each face figure's share of the card's second line: the room its longest text on this list needs, so a figure is whole and
 * stands in the same place on every card. A label letter is about 6 dp wide, a figure's 7.5, and 12 dp part two of them. */
fun faceShares(rows: List<ScreenRow>): List<Float> = List(rows.firstOrNull()?.face?.size ?: 0) { i ->
    rows.maxOf { r -> r.face[i].let { it.label.length * 6f + (it.value.ifEmpty { DASH }.length + if (it.partial && it.key == "score") it.detail.orEmpty().length else 0) * 7.5f + 12f } }
}

/** The card's second-line columns: the kit's own, else read from the layout's order and kinds. */
fun faceColumns(columns: List<ScreenColumn>, kit: ScreenKit = FUND_KIT): List<ScreenColumn> =
    kit.face?.mapNotNull { k -> columns.firstOrNull { it.key == k } }
        ?: columns.drop(1).filter { it.kind in FACE_KINDS && it.key !in kit.gateColumns }.take(3)

fun parseColumn(o: JsonObject, kit: ScreenKit = FUND_KIT) = ScreenColumn(
    key = o.str("key") ?: "",
    label = o.str("key")?.let { kit.names[it] } ?: o.str("label") ?: "",
    short = o.str("label") ?: "",
    kind = o.str("kind") ?: "text",
    precision = (o["precision"] as? JsonPrimitive)?.intOrNull,
    symbol = o.str("symbol") ?: "",
    detailKey = o.str("detailKey") ?: o.str("key")?.let { kit.detail[it] },
    sortable = (o["sortable"] as? JsonPrimitive)?.booleanOrNull ?: true,
)

/** The Period cell names the window the Rule of 40 read (avo, 11 Dec 2026), as the web's `periodShort`:
 * `Q3/2026 vs Q3/2025` is `TTM Q3/2026`, `FY2025 vs FY2024` is `FY2025`; anything else is left as it is. */
fun periodShort(p: String): String {
    val m = Regex("""^(Q\d/\d{4}|FY\d{4}) vs """).find(p) ?: return p
    val w = m.groupValues[1]
    return if (w.startsWith("Q")) "TTM $w" else w
}

/** As the web's `newerQuarter`: `Newer 10-Q Q3/2026` when the newest quarter filed ended after the period the card
 * read (avo, 11 Dec 2026), else null. */
fun newerQuarter(c: JsonObject): String? {
    val q = c.str("latest_quarter_end")?.take(10) ?: return null
    val end = (c.str("quality_period_end") ?: c.str("anchor_period_end"))?.take(10) ?: return null
    if (q <= end) return null
    return quarterOf(q)?.let { "Newer 10-Q $it" }
}

/** `Q3/2026` for a period end, as `pipeline._q_label`, or null: a 52/53-week end in a month's first 7 days closes the
 * month before (#2176 L2), so `2026-10-03` is `Q3/2026` and `2026-01-02` is `Q4/2025`. */
private fun quarterOf(iso: String): String? {
    val year = iso.take(4).toIntOrNull() ?: return null
    val month = iso.takeIf { it.length >= 7 }?.substring(5, 7)?.toIntOrNull() ?: return null
    val back = if ((iso.drop(8).take(2).toIntOrNull() ?: 31) <= 7) 1 else 0
    val months = year * 12 + month - 1 - back
    return "Q${months % 12 / 3 + 1}/${months / 12}"
}

/** The profile's line for the newest quarter filed (avo, 11 Dec 2026), as the web's `latestQuarterLine`. */
fun latestQuarterLine(c: JsonObject): String? {
    val q = c.str("latest_quarter_end")?.take(10) ?: return null
    return quarterOf(q)?.let { "Newest 10-Q: $it, ended $q" }
}

/** A cell's text in v1's forms; a missing value is "" (contract §11). A gate column prints v1's gate score, never the
 * column's own rounding: `ro40` 39.96 is `39.9`, not `40` (DF86, `screeners.py` `_ro40_text`). */
fun cellText(col: ScreenColumn, c: JsonObject, kit: ScreenKit = FUND_KIT): String {
    kit.text(col, c)?.let { return it }
    kit.gateColumns[col.key]?.let { k -> return jsString(c.obj("gates")?.obj(k)?.get("score")) ?: "" }
    val e = c[col.key]
    if (e == null || e is JsonNull) return ""
    val p = e as? JsonPrimitive ?: return ""
    if (!p.isString) p.booleanOrNull?.let { return if (it) "✓" else DASH }   // v1 `yn`: a no is a value, not a missing one
    if (p.isString) return when {
        col.key == "fy0" && p.content.isNotEmpty() -> "FY${p.content}"
        col.key == "period" -> periodShort(p.content)
        else -> p.content
    }
    val v = p.doubleOrNull ?: return ""
    if (col.key == "fy0") return "FY${jsString(p)}"
    if (col.key == "ro40_change") return pts(v)
    return when (col.kind) {
        "currency" -> usd(v)
        "percent" -> fmtPct(v)
        "number" -> fixed(v, col.precision ?: 0)
        "price" -> priceText(v, col.symbol, col.precision)
        else -> jsString(p) ?: ""
    }
}

/** A cell's muted second line, from the row keys v1 already reads (W8, W16). */
private fun detailText(col: ScreenColumn, c: JsonObject, nowMs: Long, pool: Boolean, kit: ScreenKit): String? = when {
    col.kind == "price" -> {
        val (day, week) = c.num(kit.moves.first) to c.num(kit.moves.second)
        if (day == null && week == null) null else "${movePct(day?.times(100))} | ${movePct(week?.times(100))}"
    }
    col.detailKey == "_age" -> newerQuarter(c) ?: periodAge(c, nowMs).ifEmpty { null }
    col.detailKey == "_adr" -> if (c.truthy("adr")) "⚠ ADR" else null
    col.detailKey == "_reasons" -> if (!pool) null
        else c.arr("reasons").mapNotNull { (it as? JsonPrimitive)?.content }.joinToString(", ") { TURN_WHY[it] ?: it }.ifEmpty { null }
    col.detailKey != null -> jsString(c[col.detailKey])
    else -> null
}

/** The day of the company's newest merger filing within a year, or null, the web's `mergerDay` (#61, #68). */
fun mergerDay(c: JsonObject, nowMs: Long): String? {
    val d = c.str("merger_filed")?.let { runCatching { LocalDate.parse(it) }.getOrNull() } ?: return null
    val year = if (d.year == Instant.ofEpochMilli(nowMs).atZone(ZoneOffset.UTC).year) "" else " yyyy"
    return d.format(DateTimeFormatter.ofPattern("d MMM$year", Locale.US))
}

/** Payload rows → row cards; `from` is the `data` list (`rows`, `turnaround`, `turnaround_pool`). */
fun rowsFor(columns: List<ScreenColumn>, data: JsonObject, from: String, nowMs: Long, kit: ScreenKit = FUND_KIT): List<ScreenRow> {
    val pool = from == "turnaround_pool"
    val first = columns.firstOrNull()
    val face = faceColumns(columns, kit).map { it.key }
    val gateCols = columns.filter { it.key in kit.gateColumns }
    return data.arr(from).mapIndexedNotNull { index, e ->
        val c = e as? JsonObject ?: return@mapIndexedNotNull null
        val marked = kit.marks.filter { (flag, _) -> c.truthy(flag) }.map { it.second }.toSet()
        val lines = columns.drop(1).map { col ->
            var value = cellText(col, c, kit)
            if (col.key == "status") value = if (pool) "Pool" else value.ifEmpty { "Selected" }
            Line(col.key, col.label, value, detailText(col, c, nowMs, pool, kit), col.key in marked)
        }
        val ticker = c.str("ticker")
        ScreenRow(
            id = ticker ?: "row-$index",
            ticker = ticker,
            name = (first?.detailKey?.let { jsString(c[it]) } ?: c.str("name"))?.let { n -> mergerDay(c, nowMs)?.let { "Merger filing $it · $n" } ?: n },
            face = face.map { k -> lines.first { it.key == k } },
            gates = gateCols.map { col -> GateChip((if (kit.gateNames) "${col.short} " else "") + cellText(col, c, kit).ifEmpty { DASH }, kit.gateState(c, kit.gateColumns.getValue(col.key))) },
            commodity = c.truthy("commodity"),
            lines = lines,
            muted = pool,
            etf = c.truthy("etf"),
            payload = c,
        )
    }
}

/** The envelope's layout tables with their rows; null when the bytes are not an envelope this app reads. A board
 * with no layout yet gives a board with no tabs. */
fun parseScreener(body: ByteArray, nowMs: Long): ScreenerBoard? = runCatching {
    val e = json.decodeFromString(Envelope.serializer(), body.decodeToString())
    if (e.schemaVersion != ENVELOPE_SCHEMA_VERSION) return null
    val layout = e.layout
    val kit = SCREEN_KITS[e.board] ?: FUND_KIT
    val data = kit.unpack?.invoke(e.data) ?: e.data
    val tabs = layout?.arr("panels").orEmpty().mapNotNull { p ->
        val panel = p as? JsonObject ?: return@mapNotNull null
        val tbl = panel.obj("body")?.takeIf { it.str("kind") == "table" } ?: return@mapNotNull null
        val columns = tbl.arr("columns").mapNotNull { (it as? JsonObject)?.let { o -> parseColumn(o, kit) } }
        val from = tbl.str("rowsFrom")
        ScreenTab(
            id = panel.str("id") ?: "",
            title = panel.str("title") ?: "",
            rows = if (from == null) emptyList() else rowsFor(columns, data, from, nowMs, kit),
            pool = if (from == "turnaround") rowsFor(columns, data, "turnaround_pool", nowMs, kit) else emptyList(),
            rowsFrom = from,
            detailPart = tbl.obj("detail")?.str("part"),
            columns = columns,
        )
    }
    ScreenerBoard(layout?.str("title") ?: e.board, layout?.str("head"), tabs, e.dataAsof, e.runId)
}.getOrNull()

/** A board part's `data` (`fund-head`, `fund-countries`); null when the bytes are not one. */
fun parsePart(body: ByteArray): JsonObject? = runCatching {
    json.parseToJsonElement(body.decodeToString()).let { (it as JsonObject).obj("data") }
}.getOrNull()

/** `Quality-growth 555` — the tab's label carries its row count (W5). */
fun tabLabel(tab: ScreenTab) = "${tab.title} ${tab.rows.size}"

// ── Footer (W19, avo D6 = A) ──

/** v1 `statements_foot`. */
fun statementsFoot(head: JsonObject?) =
    if (head?.str("statements_source") == "layer") "SEC company facts (10-K + 10-Q), the fundamentals layer" else "SEC EDGAR (10-K + 10-Q)"

/** `as of 8 Dec · 2 days ago`: the data's day (`data_asof`), never `built_at`, its age counted on the phone's calendar (#2243). */
internal fun whenText(asof: String?, nowMs: Long, zone: ZoneId): String {
    val day = asof?.let { runCatching { LocalDate.parse(it.take(10)) }.getOrNull() } ?: return "as of unknown"
    // The phone's own day, as the filters' "today" on the same screen.
    val now = Instant.ofEpochMilli(nowMs).atZone(zone).toLocalDate()
    val days = ChronoUnit.DAYS.between(day, now).coerceAtLeast(0)
    val month = day.month.getDisplayName(java.time.format.TextStyle.SHORT, Locale.US)
    val text = "${day.dayOfMonth} $month" + if (day.year == now.year) "" else " ${day.year}"
    return "as of $text · ${when (days) { 0L -> "today"; 1L -> "1 day ago"; else -> "$days days ago" }}"
}

/** `N of C names · Fundamentals: <statements_foot> · as of <date> · <age> · build <run_id, 8>`, as the web's
 * `fundFooter`. */
fun fundFooter(shown: Int, total: Int, head: JsonObject?, asof: String?, nowMs: Long, runId: String,
               zone: ZoneId = ZoneId.systemDefault()): String =
    "$shown of $total names · Fundamentals: ${statementsFoot(head)} · ${whenText(asof, nowMs, zone)} · build ${runId.take(8)}"

/** The Long-term tab's footer (#61): `N of C ranked names · <each source's own day> · build <run_id, 8>`. */
fun longTermFooter(shown: Int, head: JsonObject?, runId: String): String {
    val ranked = head?.obj("long_term_summary")?.num("ranked")?.toInt()      // null until the head part is there
    return listOfNotNull(if (ranked == null) "$shown names shown" else "$shown of ${"%,d".format(Locale.US, ranked)} ranked names", head?.str("long_term_dates"), "build ${runId.take(8)}").joinToString(" · ")
}
