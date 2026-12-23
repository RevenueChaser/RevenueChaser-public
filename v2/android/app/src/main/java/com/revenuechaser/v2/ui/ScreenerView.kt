package com.revenuechaser.v2.ui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.revenuechaser.v2.repo.cleanThresholds
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull

/*
 * A screener's working state and its saved-view mapping (contract: v2 web `ScreenerScreen.tsx`
 * capture/apply, `filters.ts` `filtersFrom`, `profiles.ts` `clean`). The state holder lives in MainActivity so the
 * toolbar's LAYOUTS/SAVE/RESET and the board read the same working copy.
 */

/** Hoisted working copy of a screener's screen: tab, sort, filters, search and thresholds. */
class ScreenerUiState(start: FilterState = FilterState()) {
    var tabId by mutableStateOf<String?>(null)
    var filters by mutableStateOf(start)
    var query by mutableStateOf("")
    var sort by mutableStateOf<Sort?>(null)
    /** The scan thresholds picked for this screen; null means the scan's defaults. */
    var thresholds by mutableStateOf<Map<String, Double>?>(null)
}

/** A view after reading: every field has its default when missing or malformed. */
data class ScreenerViewState(
    val tabTitle: String,
    val sort: Sort?,
    val filters: FilterState,
    val query: String,
    val thresholds: Map<String, Double>?,
)

private fun num(v: Double): JsonPrimitive =
    if (v.isFinite() && v == Math.floor(v) && Math.abs(v) < 1e15) JsonPrimitive(v.toLong()) else JsonPrimitive(v)

private fun choiceJson(c: Choice?): JsonElement = c?.let {
    JsonObject(mapOf("key" to JsonPrimitive(it.key), "label" to JsonPrimitive(it.label), "level" to JsonPrimitive(it.level)))
} ?: JsonNull

/** The state the web's `capture()` sends: `{tab, sort, filters, query, thresholds}`. */
fun captureScreenerView(
    tabTitle: String,
    sort: Sort?,
    filters: FilterState,
    query: String,
    thresholds: Map<String, Double>?,
    chips: RuleChips = FUND_RULES,
): JsonObject = JsonObject(
    mapOf(
        "tab" to JsonPrimitive(tabTitle),
        "sort" to (sort?.let {
            JsonObject(mapOf("key" to JsonPrimitive(it.key), "direction" to JsonPrimitive(if (it.desc) "desc" else "asc")))
        } ?: JsonNull),
        "filters" to filtersToJson(filters, chips),
        "query" to JsonPrimitive(query),
        "thresholds" to (thresholds?.let { t ->
            JsonObject(t.entries.associate { (k, v) -> k to num(v) })
        } ?: JsonNull),
    ),
)

/** `filters.ts` `FilterState` as JSON: rules a map of booleans, the rest the same fields the web saves. */
fun filtersToJson(f: FilterState, chips: RuleChips = FUND_RULES): JsonObject = JsonObject(
    mapOf(
        "rules" to JsonObject(chips.chips.keys.associate { it to JsonPrimitive(it in f.rules) }),
        "index" to JsonPrimitive(f.index),
        "mc" to JsonObject(
            mapOf(
                "b" to JsonArray(f.mc.b.map { JsonPrimitive(it) }),
                "min" to (f.mc.min?.let { num(it) } ?: JsonNull),
                "max" to (f.mc.max?.let { num(it) } ?: JsonNull),
            ),
        ),
        "gics" to choiceJson(f.gics),
        "theme" to choiceJson(f.theme),
        "earn" to JsonPrimitive(f.earn),
        "earnFilter" to JsonPrimitive(f.earnFilter),
        "q" to JsonPrimitive(f.q),
    ),
)

/** `filters.ts` `filtersFrom`: a missing or wrong-shaped field takes its default, never throws. */
fun filtersFromJson(raw: JsonElement?, chips: RuleChips = FUND_RULES): FilterState {
    val r = raw as? JsonObject ?: return chips.start()
    return finishFilters(FilterState(rules = chips.read(r["rules"])), r)
}

private fun finishFilters(default: FilterState, r: JsonObject): FilterState {
    var out = default
    (r["index"] as? JsonPrimitive)?.takeIf { it.isString }?.content?.let { out = out.copy(index = it) }
    val mc = r["mc"] as? JsonObject
    if (mc != null) {
        val bArr = mc["b"] as? JsonArray
        val minEl = mc["min"]
        val maxEl = mc["max"]
        fun bound(e: JsonElement?): Pair<Boolean, Double?> = when (e) {
            null -> false to null
            is JsonNull -> true to null
            is JsonPrimitive -> if (e.isString) false to null
                else e.doubleOrNull?.takeIf { it.isFinite() }?.let { true to it } ?: (false to null)
            else -> false to null
        }
        val (minOk, minV) = bound(minEl)
        val (maxOk, maxV) = bound(maxEl)
        if (bArr != null && minOk && maxOk) {
            val b = bArr.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }.toSet()
            out = out.copy(mc = Mc(b = b, min = minV, max = maxV))
        }
    }
    fun choice(e: JsonElement?): Choice? {
        val o = e as? JsonObject ?: return null
        val key = (o["key"] as? JsonPrimitive)?.takeIf { it.isString }?.content ?: return null
        val label = (o["label"] as? JsonPrimitive)?.takeIf { it.isString }?.content ?: return null
        val level = (o["level"] as? JsonPrimitive)?.takeIf { !it.isString }?.intOrNull ?: return null
        return Choice(key, label, level)
    }
    out = out.copy(gics = choice(r["gics"]))
    out = out.copy(theme = choice(r["theme"]))
    (r["earn"] as? JsonPrimitive)?.takeIf { it.isString }?.content?.takeIf { it in EARN_KEYS }?.let { out = out.copy(earn = it) }
    (r["earnFilter"] as? JsonPrimitive)?.takeIf { !it.isString }?.booleanOrNull?.let { out = out.copy(earnFilter = it) }
    (r["q"] as? JsonPrimitive)?.takeIf { it.isString }?.content?.let { out = out.copy(q = it) }
    return out
}

/** The web's `apply(state)`: reads any field it does not like as that field's default. */
fun applyScreenerView(
    state: JsonObject?, chips: RuleChips = FUND_RULES,
    /** The kit's own reading of the numbers (`Tuning.clean`); Fundamentals' sliders without one. */
    clean: ((JsonElement?) -> Map<String, Double>?)? = null,
): ScreenerViewState {
    val s = state ?: JsonObject(emptyMap())
    val tab = (s["tab"] as? JsonPrimitive)?.takeIf { it.isString }?.content ?: ""
    val sortEl = s["sort"] as? JsonObject
    val key = (sortEl?.get("key") as? JsonPrimitive)?.takeIf { it.isString }?.content
    val dir = (sortEl?.get("direction") as? JsonPrimitive)?.takeIf { it.isString }?.content
    val sort = if (key != null && (dir == "asc" || dir == "desc")) Sort(key, dir == "desc") else null
    val filters = filtersFromJson(s["filters"], chips)
    val query = (s["query"] as? JsonPrimitive)?.takeIf { it.isString }?.content ?: ""
    val th = s["thresholds"]
    val thresholds = if (clean != null) clean(th) else if (th is JsonObject) cleanThresholds(th) else null
    return ScreenerViewState(tab, sort, filters.copy(q = query), query, thresholds)
}
