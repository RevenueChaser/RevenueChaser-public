package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.TextStyle
import java.util.Locale

/*
 * Lifecycle's figures and texts on the phone: a port of the web's `screener/lifecycle.ts` (RC-public #65). `LifecycleTest`
 * holds both ports to the expected strings in the web's `lifecycle.sample.json`. Pure Kotlin; the drawing is
 * `LifecycleParts.kt`.
 */

/** A group or a business stage: its word, its chip's tone (`StateChip`), and what its column sorts by. */
private class Mark(val label: String, val tone: String, val rank: Double)

private val STATES = linkedMapOf(
    "aligned" to Mark("Aligned", "pass", 3.0), "turning" to Mark("Turning", "unknown", 2.0), "desert" to Mark("Desert", "off", 1.0),
)
private val STAGES = mapOf(
    "confirmed" to Mark("Confirmed", "pass", 4.0), "young" to Mark("Young", "pass", 3.0),
    "not_ignited" to Mark("Loss", "fail", 2.0), "no_data" to Mark("No data", "off", 1.0),
)

private fun markOf(c: JsonObject, key: String): Mark? = when (key) {
    "column" -> STATES[c.str("column")]
    "stage" -> STAGES[c.str("stage")]
    else -> null
}

fun lifecycleTone(c: JsonObject, key: String): String = markOf(c, key)?.tone ?: "off"
fun lifecycleSort(c: JsonObject, key: String): Any? = markOf(c, key)?.rank

/** The three group tabs read their names out of the one list the envelope holds (`module_lifecycle/v2_layout.py`). */
fun unpackLifecycle(data: JsonObject): JsonObject =
    JsonObject(data + STATES.keys.associateWith { key -> JsonArray(data.arr("rows").filter { (it as? JsonObject)?.str("column") == key }) })

val LIFECYCLE_RULES = RuleChips("Business", mapOf("profit" to "In profit", "fewer" to "Fewer shares"))

/** In profit: the last fiscal year. Fewer shares: the count fell over that year. */
fun lifecycleRule(c: JsonObject, key: String): String {
    if (key == "profit") return when (c.str("stage")) { "no_data" -> "unknown"; "not_ignited" -> "fail"; else -> "pass" }
    val change = c.num("share_change") ?: return "unknown"
    return if (change < 0) "pass" else "fail"
}

/** The cells with a form of their own; the rest is the shared one. */
fun lifecycleText(col: ScreenColumn, c: JsonObject): String? = markOf(c, col.key)?.label ?: when (col.key) {
    "x_trough" -> c.num("x_trough")?.let { "${fixed(it, 2)}×" }
    "share_change" -> c.num("share_change")?.let { "${pts(it * 100)}%" }
    else -> null
}

// ── The detail sheet ──

val LIFECYCLE_SECTIONS = listOf("Why here", "Peak and low", "Chart", "Business", "Sector", "Themes and indexes", "Flags")

private fun dollars(v: Double?) = v?.let { "$" + fixed(it, 2) } ?: DASH
private fun share(v: Double?) = v?.let(::fmtPct) ?: DASH
private fun money(v: Double?) = v?.let { usd(it) } ?: DASH

/** `23 Dec 2021`, the year left out only for this year's days. */
private fun day(iso: String?, nowMs: Long): String {
    val d = iso?.let { runCatching { LocalDate.parse(it.take(10)) }.getOrNull() } ?: return DASH
    val year = Instant.ofEpochMilli(nowMs).atZone(ZoneOffset.UTC).year
    return "${d.dayOfMonth} ${d.month.getDisplayName(TextStyle.SHORT, Locale.US)}" + if (d.year == year) "" else " ${d.year}"
}

private val CHART_WORDS = mapOf(
    "breakout" to "Chart: breakout. The price is within 15% of its 52-week high and the 200-day average is rising.",
    "turning" to "Chart: turning. The price is at least 20% above its low and over its 150-day average, or the 200-day average has stopped falling.",
    "desert" to "Chart: no turn yet.",
)
private val STAGE_WORDS = mapOf(
    "confirmed" to "Business: confirmed. The last fiscal year was in profit and the share count fell by more than 2%.",
    "young" to "Business: young. The last fiscal year was in profit; the share count did not fall by more than 2%, or its change is unknown.",
    "not_ignited" to "Business: the last fiscal year ended with a loss.",
    "no_data" to "Business: no recent annual report with a net income in the store.",
)

/** Why the company stands in its group: its chart, its business, and what an almost Aligned one lacks. */
fun whyLines(c: JsonObject): List<String> = listOfNotNull(
    CHART_WORDS[c.str("chart")],
    STAGE_WORDS[c.str("stage")],
    if (c.str("column") == "turning" && c.str("chart") == "breakout") "Aligned also needs a year in profit." else null,
)

fun peakLines(c: JsonObject, nowMs: Long): List<String> = listOf(
    "Peak ${dollars(c.num("peak"))} on ${day(c.str("peak_day"), nowMs)} · now ${share(c.num("fall_now"))}, with dividends ${share(c.num("fall_with_dividends"))}",
    "Low ${dollars(c.num("trough"))} on ${day(c.str("trough_day"), nowMs)} · ${share(c.num("fall_trough"))} from the peak",
    "${jsString(c["base_months"]) ?: DASH} months without a new low · now ${c.num("x_trough")?.let { fixed(it, 2) } ?: DASH}× the low",
)

fun chartLines(c: JsonObject): List<String> = listOf(
    "${share(c.num("from_high"))} from the 52-week high",
    "150-day average ${dollars(c.num("sma150"))}",
    "200-day average ${dollars(c.num("sma200"))} · 21 days before ${dollars(c.num("sma200_before"))}",
)

private val SHARE_NOTES = mapOf(
    "no_year_before" to "no year before it in the store",
    "filing_unknown" to "a filing day is missing",
    "split_between_filings" to "a split lies between the two filings",
    "implausible" to "the two counts do not fit together",
    "no_common_count" to "the two years give no common count",
)

/** Empty without an annual report. */
fun businessLines(c: JsonObject, nowMs: Long): List<String> {
    val income = c.num("net_income") ?: return emptyList()
    val change = c.num("share_change")
    val shares = if (change != null) "${pts(change * 100)}%" else "unknown" + (SHARE_NOTES[c.str("share_note")]?.let { ": $it" } ?: "")
    return listOf(
        "Net income ${money(income)} · year to ${day(c.str("fy_end"), nowMs)}, filed ${day(c.str("filed"), nowMs)}",
        "Last four quarters ${money(c.num("ttm_net_income"))}" + (c.str("ttm_end")?.let { " · to ${day(it, nowMs)}" } ?: ""),
        "Shares over the year $shares · buybacks ${money(c.num("buybacks"))}",
    )
}

/** What can bend the figures, each with why; the web has the why as the chip's tooltip. */
fun lifecycleFlags(c: JsonObject, nowMs: Long): List<Pair<String, String>> {
    val odd = c.num("odd_prints")?.toInt() ?: 0
    return listOfNotNull(
        c.str("spin_off")?.let {
            "Spin-off ${day(it, nowMs)}" to "Part of the company was handed to its owners after the peak. The peak is not lowered for it, so the fall looks deeper than it was."
        },
        c.str("relisted")?.let { "Listed again ${day(it, nowMs)}" to "There was no price for over 90 days before this day. The history counts from here." },
        if (odd <= 0) null
        else "$odd odd ${if (odd == 1) "price" else "prices"}" to "One-day prices far from the days around them. They are not used for the peak, the low or the averages.",
    )
}

// ── The SCAN panel, the warning and the fold ──

fun lifecycleTiles(head: JsonObject?): List<Tile> {
    fun n(v: Double?) = v?.let { "%,d".format(Locale.US, it.toLong()) } ?: DASH
    return listOf(Tile("Scanned", n(head?.num("checked")), head?.num("universe_total")?.let { "of ${n(it)} stored US-listed names" } ?: "")) +
        STATES.map { (key, s) -> Tile(s.label, n(head?.obj("counts")?.num(key)), head?.obj("groups")?.str(key) ?: "") }
}

fun lifecycleProblems(head: JsonObject?): List<String> =
    if (head?.truthy("prices_outage") == true) listOf("Many names have no price on this session, so the list is short. Press Refresh after the next prices build.")
    else emptyList()

private fun unproven(head: JsonObject?) = head?.arr("unproven").orEmpty().mapNotNull { jsString(it) }

/** Stands in for the head part's own words (`build.py` NOTICE) while that part is not here, or did not load. */
const val LIFECYCLE_NOTICE = "A screen, not a tested buy signal."

/** The line that always stands over the list: what the board is not, and the first thing nobody has measured. */
fun lifecycleWarning(head: JsonObject?): String =
    listOfNotNull(head?.str("notice") ?: LIFECYCLE_NOTICE, unproven(head).firstOrNull()).joinToString(" ")

const val LIFECYCLE_SUB_LINE = "Aligned: the chart has broken out and the last year was in profit. Turning: the chart has begun to turn, or broke out without a profit. " +
    "Desert: the chart has not turned."
const val LIFECYCLE_HELP_TEXT =
    "Companies whose price is at least 60% below their highest close, also with dividends counted, and that made no new low for " +
        "12 months. Market cap from \$150M to \$50B; no financial companies or real estate. The peak and the low are closes corrected for splits. " +
        "Refresh scans the stored prices and annual reports again; no provider is asked."

fun lifecycleAbout(head: JsonObject?): List<String> =
    listOf(LIFECYCLE_SUB_LINE, LIFECYCLE_HELP_TEXT) + unproven(head) + listOfNotNull(provenance(head), head?.str("scan_line")) +
        funnelRows(head).map(::funnelLine) + DISCLAIMER

const val LIFECYCLE_NO_MATCH_TEXT = "No company is in this group on this session."
const val LIFECYCLE_NO_FILTER_MATCH_TEXT = "No company matches the current filters."

fun lifecycleFooter(shown: Int, total: Int, asof: String?, nowMs: Long, runId: String, zone: ZoneId = ZoneId.systemDefault()): String =
    "$shown of $total companies · stored names, prices and market caps · SEC annual reports · " +
        "${whenText(asof, nowMs, zone)} · build ${runId.take(8)}"
