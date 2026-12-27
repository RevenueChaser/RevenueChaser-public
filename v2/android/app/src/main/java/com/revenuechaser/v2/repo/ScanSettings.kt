package com.revenuechaser.v2.repo

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import java.math.BigDecimal
import java.math.RoundingMode
import java.text.DecimalFormat
import java.text.DecimalFormatSymbols
import java.util.Locale

/*
 * Fundamentals' saved scan settings, a port of `v2/web/src/screener/scanSettings.ts` (live-funnel plan PR 5):
 * the two floor sliders, the board's own switches, Save/Defaults bodies, the three save-state lines and the
 * error sentences are the web's own. Pure Kotlin, pinned by the unit test.
 */

const val SCAN_SETTINGS_URL = "api/v1/proxy/api/settings/board/module_fundamentals"

data class SettingRow(
    val key: String,
    val label: String,
    val kind: String,
    val value: Double,
    val default: Double,
    val overridden: Boolean,
    val lo: Double?,
    val hi: Double?,
    val choices: List<Double>?,
)

data class SettingChange(val key: String, val from: Double?, val to: Double?, val default: Boolean)
data class ChangeSet(val changeId: Long, val at: Double, val by: String?, val changes: List<SettingChange>)
data class Saved(val settings: List<SettingRow>, val history: List<ChangeSet>)

/** The board's own filters, edited beside the sliders: the two floors, the type filter, the sector cut. */
val FILTER_KEYS = listOf("MIN_PRICE", "MIN_DOLLAR_VOLUME", "OPERATING_ONLY", "CUT_FINANCIALS", "CUT_REAL_ESTATE")
val SWITCHES: Set<String> = setOf("OPERATING_ONLY", "CUT_FINANCIALS", "CUT_REAL_ESTATE")

val KEY_NAMES: Map<String, String> = mapOf(
    "RO40_MIN" to "Rule of 40",
    "GROWTH_MIN" to "Growth",
    "ROIC_MIN" to "ROIC",
    "GM_MIN" to "Gross margin",
    "ND_EBITDA_MAX" to "Net debt / EBITDA",
    "DIST_52W_MAX" to "Distance under the 52-week high",
    "RS_6M_MIN" to "6-month RS vs SPY",
    "MIN_PRICE" to "Minimum price ($)",
    "MIN_DOLLAR_VOLUME" to "Minimum daily dollar volume ($)",
    "OPERATING_ONLY" to "Operating companies only",
    "CUT_FINANCIALS" to "Drop Financial Services",
    "CUT_REAL_ESTATE" to "Drop Real Estate",
)

val FILTER_STOPS: Map<String, List<Double>> = mapOf(
    "MIN_PRICE" to listOf(0.0, 1.0, 2.0, 3.0, 5.0, 7.5, 10.0, 15.0, 20.0, 30.0, 50.0, 100.0),
    "MIN_DOLLAR_VOLUME" to listOf(0.0, 50_000.0, 100_000.0, 250_000.0, 500_000.0, 1e6, 2e6, 5e6, 10e6, 20e6, 50e6),
)
val SLIDER_NAMES: Map<String, String> = mapOf(
    "MIN_PRICE" to "Minimum price",
    "MIN_DOLLAR_VOLUME" to "Minimum daily dollar volume",
)

/** The seven rule sliders (`select.ts` SLIDERS) on the settings' keys; the 52-week share flips to a distance. */
data class SliderSpec(val id: String, val key: String, val min: Double, val max: Double, val start: Double)
val SLIDERS = listOf(
    SliderSpec("ro40", "RO40_MIN", 0.0, 200.0, 40.0),
    SliderSpec("growth", "GROWTH_MIN", 0.0, 2.0, 0.2),
    SliderSpec("roic", "ROIC_MIN", 0.0, 2.0, 0.15),
    SliderSpec("gross_margin", "GM_MIN", 0.0, 1.0, 0.3),
    SliderSpec("net_debt_ebitda", "ND_EBITDA_MAX", 0.0, 10.0, 3.0),
    SliderSpec("near_52w_high", "DIST_52W_MAX", 0.5, 1.0, 0.75),
    SliderSpec("rs_6m", "RS_6M_MIN", -0.5, 2.0, 0.0),
)
val SLIDER_START: Map<String, Double> = SLIDERS.associate { it.id to it.start }

private fun flip(id: String, v: Double): Double =
    if (id == "near_52w_high") Math.round((1 - v) * 1000) / 1000.0 else Math.round(v * 1000) / 1000.0

/** The sliders at the thresholds a scan ran with (`fund-head.thresholds`); a missing key keeps the default. */
fun slidersFrom(values: JsonObject?): Map<String, Double> {
    val out = LinkedHashMap<String, Double>()
    out.putAll(SLIDER_START)
    for (s in SLIDERS) {
        val x = (values?.get(s.key) as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull
        if (x != null && x.isFinite()) out[s.id] = flip(s.id, x)
    }
    return out
}

/** The sliders as the settings they save to, on the config scale and the settings' 3-decimal grid. */
fun keysFrom(at: Map<String, Double>): Map<String, Double> = LinkedHashMap<String, Double>().apply {
    for (s in SLIDERS) put(s.key, flip(s.id, at[s.id] ?: s.start))
}

/** A view's thresholds, cleaned as `profiles.ts` `clean`: known sliders in range, everything else the scan default. */
fun cleanThresholds(raw: JsonElement?): Map<String, Double> {
    val obj = raw as? JsonObject
    val out = LinkedHashMap<String, Double>()
    out.putAll(SLIDER_START)
    if (obj != null) for (s in SLIDERS) {
        val v = (obj[s.id] as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull
        if (v != null && v.isFinite() && v >= s.min && v <= s.max) out[s.id] = v
    }
    return out
}

/** The stops inside the setting's own bounds. */
fun stopsFor(key: String, lo: Double?, hi: Double?): List<Double> =
    (FILTER_STOPS[key] ?: emptyList()).filter { (lo == null || it >= lo) && (hi == null || it <= hi) }

/** The index of the stop nearest a value. */
fun nearestStop(stops: List<Double>, v: Double): Int {
    var best = 0
    stops.forEachIndexed { i, s -> if (Math.abs(s - v) < Math.abs(stops[best] - v)) best = i }
    return best
}

/** A compact number as JS `Intl.NumberFormat('en-US', {notation:'compact'})`: 250000 → 250K. */
private fun compact(v: Double): String {
    fun plain(x: Double): String = if (x == Math.floor(x)) x.toLong().toString() else DecimalFormat("0.###", DecimalFormatSymbols(Locale.US)).format(x)
    return when {
        Math.abs(v) >= 1e12 -> plain(v / 1e12) + "T"
        Math.abs(v) >= 1e9 -> plain(v / 1e9) + "B"
        Math.abs(v) >= 1e6 -> plain(v / 1e6) + "M"
        Math.abs(v) >= 1e3 -> plain(v / 1e3) + "K"
        else -> plain(v)
    }
}

/** A slider's value in words: $5, $7.5, $250K, $1M. */
fun fmtStop(key: String, v: Double): String =
    if (key == "MIN_DOLLAR_VOLUME") "$${compact(v)}" else "$${if (v == Math.floor(v)) v.toLong().toString() else v.toString()}"

/** Every saved value by key. */
fun savedValues(saved: Saved?): Map<String, Double> =
    saved?.settings.orEmpty().associate { it.key to it.value }

/** What a Save would send: keys whose wanted value differs from the saved one. */
fun changesFor(
    at: Map<String, Double>,
    filters: Map<String, Double>,
    saved: Saved?,
    scan: Map<String, Double>? = null,
): Map<String, Double> {
    val now = savedValues(saved)
    val base = scan?.let { keysFrom(it) }
    val sliders = keysFrom(at).filter { (k, v) -> base == null || base[k] != v }
    val want = LinkedHashMap<String, Double>()
    want.putAll(sliders)
    want.putAll(filters)
    return want.filter { (k, v) -> now.containsKey(k) && now[k] != v }
}

/** The line beside Save: not saved; saved but not yet scanned; or the settings the scan used. [scan] is the thresholds the
 * last scan ran with, [overrides] the saved values it ran with (`fund-head.setting_overrides`): a board filter not named
 * there ran at its default. Without them (an older answer) only the thresholds are compared. */
fun saveState(pending: Int, saved: Saved?, scan: Map<String, Double>, overrides: Map<String, Double>? = null): String {
    if (pending > 0) return "moved"
    val now = savedValues(saved)
    if (keysFrom(scan).any { (k, v) -> now.containsKey(k) && now[k] != v }) return "next"
    val filters = if (overrides == null) emptyList() else saved?.settings.orEmpty().filter { it.key in FILTER_KEYS }
    return if (filters.any { it.value != (overrides?.get(it.key) ?: it.default) }) "next" else "same"
}

fun fmtSetting(key: String, v: Double?): String {
    if (v == null) return "default"
    if (key in SWITCHES) return if (v != 0.0) "on" else "off"
    if (key == "MIN_DOLLAR_VOLUME") {
        val df = DecimalFormat("#,##0.###", DecimalFormatSymbols(Locale.US)).apply { roundingMode = RoundingMode.HALF_UP }
        return df.format(BigDecimal(v))
    }
    return if (v == Math.floor(v)) v.toLong().toString() else v.toString()
}

private fun num(v: Double): JsonPrimitive =
    if (v.isFinite() && v == Math.floor(v) && Math.abs(v) < 1e15) JsonPrimitive(v.toLong()) else JsonPrimitive(v)

/** The save body `{changes}` with sliders first then filters, as `JSON.stringify({ changes })`. */
fun scanSaveBody(changes: Map<String, Double>): String =
    JsonObject(mapOf("changes" to JsonObject(changes.entries.associate { (k, v) -> k to num(v) }))).toString()

/** The Defaults body: `{}`. */
fun scanResetBody(): String = "{}"

private val scanJson = Json { ignoreUnknownKeys = true }

private fun dbl(o: JsonObject?, key: String): Double? = (o?.get(key) as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull

private fun parseSetting(el: JsonElement): SettingRow? {
    val o = el as? JsonObject ?: return null
    val key = (o["key"] as? JsonPrimitive)?.contentOrNull ?: return null
    val value = dbl(o, "value") ?: return null
    return SettingRow(
        key = key,
        label = (o["label"] as? JsonPrimitive)?.contentOrNull ?: key,
        kind = (o["kind"] as? JsonPrimitive)?.contentOrNull ?: "",
        value = value,
        default = dbl(o, "default") ?: value,
        overridden = (o["overridden"] as? JsonPrimitive)?.booleanOrNull ?: false,
        lo = dbl(o, "lo"),
        hi = dbl(o, "hi"),
        choices = (o["choices"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> !p.isString }?.doubleOrNull },
    )
}

private fun parseChangeset(el: JsonElement): ChangeSet? {
    val o = el as? JsonObject ?: return null
    val id = (o["change_id"] as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull?.toLong() ?: return null
    val at = dbl(o, "at") ?: 0.0
    val changes = (o["changes"] as? JsonArray)?.mapNotNull { c ->
        val co = c as? JsonObject ?: return@mapNotNull null
        val key = (co["key"] as? JsonPrimitive)?.contentOrNull ?: return@mapNotNull null
        SettingChange(
            key,
            if (co["from"] is JsonNull) null else dbl(co, "from"),
            if (co["to"] is JsonNull) null else dbl(co, "to"),
            (co["default"] as? JsonPrimitive)?.booleanOrNull ?: false,
        )
    }.orEmpty()
    return ChangeSet(id, at, (o["by"] as? JsonPrimitive)?.takeIf { it.isString }?.contentOrNull, changes)
}

private val CHANGED_AT = java.time.format.DateTimeFormatter.ofPattern("d MMM yyyy, HH:mm", Locale.US)

/** `11 Dec 2026, 23:10 · avo: Rule of 40 40 → 35`: who changed what, on the reader's clock. */
fun changeLine(h: ChangeSet, zone: java.time.ZoneId = java.time.ZoneId.systemDefault()): String {
    val at = java.time.Instant.ofEpochMilli((h.at * 1000).toLong()).atZone(zone).format(CHANGED_AT)
    val what = h.changes.joinToString(", ") { "${KEY_NAMES[it.key] ?: it.key} ${fmtSetting(it.key, it.from)} → ${fmtSetting(it.key, it.to)}${if (it.default) " (default)" else ""}" }
    return "$at${h.by?.let { " · $it" } ?: ""}: $what"
}

/** The read answer `{ok, settings, history}`; null when unreadable or not ok. */
fun parseSaved(code: Int, body: String): Saved? {
    if (code !in 200..299) return null
    val root = runCatching { scanJson.parseToJsonElement(body) as? JsonObject }.getOrNull() ?: return null
    if ((root["ok"] as? JsonPrimitive)?.booleanOrNull == false) return null
    val arr = root["settings"] as? JsonArray ?: return null
    val settings = arr.mapNotNull(::parseSetting)
    if (settings.size != arr.size) return null
    val history = (root["history"] as? JsonArray)?.mapNotNull(::parseChangeset).orEmpty()
    return Saved(settings, history)
}

/** The load failure sentence, as `loadSaved` says it. */
fun loadSavedAnswer(code: Int, body: String): Any = parseSaved(code, body)
    ?: "Saved settings did not load (HTTP $code)"

fun loadSavedFailure(message: String?): String = "Saved settings did not load: ${message ?: "could not reach the dashboard"}"

/** Save/Defaults answer: null when it worked, else the sentence that says why not. */
fun scanPressError(code: Int, body: String): String? {
    val root = runCatching { scanJson.parseToJsonElement(body) as? JsonObject }.getOrNull()
    val ok = code in 200..299 && root != null && (root["ok"] as? JsonPrimitive)?.booleanOrNull != false
    if (ok) return null
    val errors = (root?.get("errors") as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }.orEmpty()
    val detail = errors.joinToString("; ").ifEmpty { "HTTP $code" }
    return "Not saved: $detail"
}
