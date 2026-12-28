package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import java.text.Collator
import java.time.DayOfWeek
import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.time.temporal.IsoFields
import java.time.temporal.TemporalAdjusters
import java.util.Locale

/*
 * The screener's filters and sort on the phone (Fundamentals plan F11, W6, W20): a port of the web's
 * `v2/web/src/screener/filters.ts` (itself v1's `core/static/rc_filters.js` plus the v1 page's rule chips and search)
 * and of `format.ts` `compareValues` / `nextSort`. Same filters, same order, same words: Rules, Index, Market cap,
 * Sector, Theme, Earnings, Search; a row passes when it passes every one. Pure Kotlin, pinned by `FiltersTest`.
 */

val GATE_KEYS = listOf("rule_of_40", "quality", "momentum")
val RULE_LABEL = mapOf("rule_of_40" to "Rule of 40", "quality" to "Quality", "momentum" to "Momentum")

/** The fields of one row the filters read (`filters.ts` `FilterRow`); `earnings` is the local calendar day. */
data class FilterRow(
    val ticker: String,
    val name: String,
    val index: List<String> = emptyList(),
    val marketCap: Double? = null,
    val gics: List<String>? = null,
    val sector: String? = null,
    val industry: String? = null,
    val themeIds: List<String> = emptyList(),
    val earnings: LocalDate? = null,
    /** Gate key → `pass`, `fail` or `unknown` (v1 `ruleState`). */
    val rules: Map<String, String> = GATE_KEYS.associateWith { "unknown" },
    /** The company's other share classes, on a board with one row per company. */
    val also: List<String> = emptyList(),
)

data class ThemeMeta(val label: String?, val level: String?, val parent: String?)

/** The `fund-head` part's `filters` (`core/reporting_common.filters_meta`). */
data class FilterMeta(
    val indexes: List<String> = emptyList(),
    val indexLabels: Map<String, String> = emptyMap(),
    val themes: Map<String, ThemeMeta> = emptyMap(),
    val earningsMode: String? = null,
    val floorMc: Double? = null,
    val now: LocalDate? = null,
)

data class Choice(val key: String, val label: String, val level: Int)
data class Mc(val b: Set<String> = emptySet(), val min: Double? = null, val max: Double? = null)

/** v1 `defaults()` plus the page's rule chips (none ticked on open, avo M1) and an empty search. */
data class FilterState(
    val rules: Set<String> = emptySet(),
    val index: String = "all",
    val mc: Mc = Mc(),
    val gics: Choice? = null,
    val theme: Choice? = null,
    val earn: String = "any",
    val earnFilter: Boolean = false,
    val q: String = "",
)

data class McBucket(val key: String, val label: String, val range: String, val min: Double, val max: Double)

val MC_BUCKETS = listOf(
    McBucket("micro", "Micro", "< \$300M", 0.0, 300e6),
    McBucket("small", "Small", "\$300M – 2B", 300e6, 2e9),
    McBucket("mid", "Mid", "\$2B – 10B", 2e9, 10e9),
    McBucket("large", "Large", "\$10B – 200B", 10e9, 200e9),
    McBucket("mega", "Mega", "> \$200B", 200e9, Double.POSITIVE_INFINITY),
)
const val MC_PRESET_LABEL = "\$50M–\$5B"
val MC_PRESET = Mc(min = 50e6, max = 5e9)
val EARN_KEYS = listOf("any", "0", "1", "2", "3", "4", "unknown")
val GICS_LEVELS = listOf("sector", "industry group", "industry", "sub-industry")
val THEME_LEVELS = listOf("coarse", "medium", "fine")
const val UNCLASSIFIED = "Unclassified"
const val UNTHEMED = "__none__"

// ── reading the payload ──

/** v1 `ruleState`: the Rule of 40 reads its one rule; the others pass, or any unknown input makes them unknown. */
fun ruleState(c: JsonObject, k: String): String {
    val g = c.obj("gates")?.obj(k) ?: return "unknown"
    val rules = g.arr("rules")
    fun passed(e: Any?) = ((e as? JsonObject)?.get("passed") as? JsonPrimitive)?.booleanOrNull
    if (k == "rule_of_40") return when (passed(rules.firstOrNull())) { true -> "pass"; false -> "fail"; null -> "unknown" }
    if (g.truthy("passed")) return "pass"
    return if (rules.any { passed(it) == null }) "unknown" else "fail"
}

/** v1 `toDate`: unix seconds, milliseconds or an ISO date, as a day on the phone's own calendar. */
fun toDay(e: Any?, zone: ZoneId = ZoneId.systemDefault()): LocalDate? {
    val p = e as? JsonPrimitive ?: return null
    if (p is JsonNull) return null
    if (!p.isString) {
        val v = p.doubleOrNull ?: return null
        return Instant.ofEpochMilli((if (v < 1e12) v * 1000 else v).toLong()).atZone(zone).toLocalDate()
    }
    val s = p.content
    if (s.isEmpty()) return null
    return runCatching { LocalDate.parse(s) }.getOrNull()
        ?: runCatching { OffsetDateTime.parse(s).atZoneSameInstant(zone).toLocalDate() }.getOrNull()
        ?: runCatching { LocalDate.parse(s.take(10)) }.getOrNull()
}

private fun strings(e: Any?) = (e as? kotlinx.serialization.json.JsonArray).orEmpty().mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }

/** One payload row's filter fields (`select.ts` `factOf`). */
fun factOf(c: JsonObject, kit: ScreenKit = FUND_KIT) = FilterRow(
    ticker = c.str("ticker") ?: "",
    name = c.str("name") ?: "",
    index = strings(c["index"]),
    marketCap = c.num("market_cap"),
    gics = if (c["gics"] is kotlinx.serialization.json.JsonArray) strings(c["gics"]) else null,
    sector = c.str("sector"),
    industry = c.str("industry"),
    themeIds = strings(c["theme_ids"]),
    earnings = toDay(c["earnings_date"]),
    rules = kit.rules.chips.keys.associateWith { kit.ruleState(c, it) },
)

/** The head part's `filters` block; an absent head gives the empty meta and the filters still work on the rows. */
fun filterMeta(head: JsonObject?): FilterMeta {
    val f = head?.obj("filters") ?: return FilterMeta()
    return FilterMeta(
        indexes = strings(f["indexes"]),
        indexLabels = f.obj("index_labels")?.mapNotNull { (k, v) -> (v as? JsonPrimitive)?.content?.let { k to it } }?.toMap().orEmpty(),
        themes = f.obj("themes")?.mapNotNull { (id, v) ->
            (v as? JsonObject)?.let { id to ThemeMeta(it.str("label"), it.str("level"), it.str("parent")) }
        }?.toMap().orEmpty(),
        earningsMode = f.str("earnings_mode"),
        floorMc = f.num("floor_mc"),
        now = toDay(f["now"]),
    )
}

// ── earnings weeks (v1, local calendar weeks Mon–Sun) ──

private fun monday(d: LocalDate) = d.with(TemporalAdjusters.previousOrSame(DayOfWeek.MONDAY))

/** v1 `earnKey`: `0`…`3`, `4` for four or more, `past`, or `unknown`. */
fun earnKey(d: LocalDate?, now: LocalDate): String {
    if (d == null) return "unknown"
    val w = ChronoUnit.WEEKS.between(monday(now), monday(d))
    return if (w < 0) "past" else if (w >= 4) "4" else w.toString()
}

/** v1 `weekLabel`: "This week · W50 (from Dec 7)". */
fun weekLabel(k: String, now: LocalDate): String {
    if (k == "any") return "Any date"
    if (k == "unknown") return "Date unknown"
    val d = now.plusWeeks(k.toLong())
    val md = monday(d).format(DateTimeFormatter.ofPattern("MMM d", Locale.US))
    val head = when (k) { "0" -> "This week"; "4" -> "In 4+ weeks"; else -> "In $k wk" }
    return "$head · W${d.get(IsoFields.WEEK_OF_WEEK_BASED_YEAR)}${if (k == "4") "+" else ""} (from $md)"
}

// ── tree keys ──

/** v1 `gicsKeys`: every prefix of the sector path, joined with `›`; no path falls back to sector › industry. */
fun gicsKeys(r: FilterRow): List<String> {
    val p = r.gics ?: listOf(r.sector?.ifEmpty { null } ?: UNCLASSIFIED, r.industry ?: "")
    val out = mutableListOf<String>()
    val acc = mutableListOf<String>()
    for (seg in p) {
        if (seg.isEmpty()) break
        acc += seg
        out += acc.joinToString("›")
    }
    return out.ifEmpty { listOf(UNCLASSIFIED) }
}

private val collator = Collator.getInstance(Locale.US)
private val OTHER = Regex("^(other|unclassified)", RegexOption.IGNORE_CASE)

/** v1 `labelCmp`: "Other" / "Unclassified" after every real label, the rest alphabetically. */
fun labelCmp(a: String, b: String): Int {
    val ao = OTHER.containsMatchIn(a)
    val bo = OTHER.containsMatchIn(b)
    if (ao != bo) return if (ao) 1 else -1
    return collator.compare(a, b)
}

data class TreeNode(val label: String, val level: Int, val parent: String)

/** v1 `gicsNodes`: the sector tree of the rows at hand. */
fun gicsNodes(rows: List<FilterRow>): Map<String, TreeNode> {
    val nodes = LinkedHashMap<String, TreeNode>()
    for (r in rows) {
        val ks = gicsKeys(r)
        ks.forEachIndexed { i, k -> nodes.getOrPut(k) { TreeNode(k.split('›').last(), i + 1, if (i > 0) ks[i - 1] else "") } }
    }
    return nodes
}

/** v1 `themeNodes`: the theme catalog as a tree; a parent outside the catalog makes a root. */
fun themeNodes(themes: Map<String, ThemeMeta>): Map<String, TreeNode> {
    val lv = mapOf("coarse" to 1, "medium" to 2, "fine" to 3)
    return themes.mapValues { (id, t) ->
        TreeNode(t.label?.ifEmpty { null } ?: id, lv[t.level] ?: 1, t.parent?.takeIf { it in themes } ?: "")
    }
}

/** The children of [parent] ('' for the roots), in v1's order. */
fun childrenOf(nodes: Map<String, TreeNode>, parent: String): List<String> =
    nodes.keys.filter { nodes.getValue(it).parent == parent }.sortedWith { a, b -> labelCmp(nodes.getValue(a).label, nodes.getValue(b).label) }

/** The keys from the root down to [key]. */
fun pathTo(nodes: Map<String, TreeNode>, key: String): List<String> {
    val out = ArrayDeque<String>()
    var k = key
    while (k.isNotEmpty() && k in nodes && k !in out) {
        out.addFirst(k)
        k = nodes.getValue(k).parent
    }
    return out.toList()
}

// ── predicates (v1 `makeCore`, filter mode unless the meta says "mark") ──

/** v1 `rulePasses`: a row shows when it PASSES every ticked rule; an unknown is not a pass (#386 F2). */
fun passRules(r: FilterRow, f: FilterState) = f.rules.all { r.rules[it] == "pass" }
fun passIndex(r: FilterRow, f: FilterState) = f.index == "all" || f.index in r.index

fun passMc(r: FilterRow, f: FilterState): Boolean {
    val c = r.marketCap
    val m = f.mc
    if (m.min != null || m.max != null) {
        if (c == null) return false
        if (m.min != null && c < m.min) return false
        if (m.max != null && c >= m.max) return false
    }
    if (m.b.isNotEmpty()) return c != null && MC_BUCKETS.any { it.key in m.b && c >= it.min && c < it.max }
    return true
}

fun passGics(r: FilterRow, f: FilterState) = f.gics == null || f.gics.key in gicsKeys(r)

fun passTheme(r: FilterRow, f: FilterState): Boolean = when {
    f.theme == null -> true
    f.theme.key == UNTHEMED -> r.themeIds.isEmpty()
    else -> f.theme.key in r.themeIds
}

fun passEarnings(r: FilterRow, f: FilterState, now: LocalDate, mode: String = "filter"): Boolean {
    if (f.earn == "any") return true
    if (mode == "mark" && !f.earnFilter) return true   // marks, never removes
    return earnKey(r.earnings, now) == f.earn
}

/** The v1 page's search: the ticker, the company name or another share class holds the text, case ignored. */
fun passSearch(r: FilterRow, q: String): Boolean {
    val t = q.trim().lowercase()
    return t.isEmpty() || (r.also + r.ticker + r.name).any { t in it.lowercase() }
}

/** Every filter at once: the AND of the predicates above. */
fun passAll(r: FilterRow, f: FilterState, now: LocalDate, mode: String = "filter") =
    passRules(r, f) && passIndex(r, f) && passMc(r, f) && passGics(r, f) && passTheme(r, f) && passEarnings(r, f, now, mode) && passSearch(r, f.q)

// ── the words on the bar (v1 trigger texts) ──

fun fmtCap(v: Double?): String = when {
    v == null -> "n/a"
    v >= 1e12 -> "$${fixed(v / 1e12, 2)}T"
    v >= 1e9 -> "$${fixed(v / 1e9, 1)}B"
    else -> "$${Math.round(v / 1e6)}M"
}

fun mcText(f: FilterState): String {
    val parts = MC_BUCKETS.filter { it.key in f.mc.b }.map { it.label }.toMutableList()
    if (f.mc.min != null || f.mc.max != null) parts += "${f.mc.min?.let(::fmtCap) ?: "\$0"}–${f.mc.max?.let(::fmtCap) ?: "∞"}"
    return parts.joinToString(" + ")
}

data class BarFilter(val id: String, val label: String, val value: String, val on: Boolean)

/** The bar's filters, in v1's order, each saying in words what it does. [rules] false leaves Rules out: v1 draws no
 * rule toggles on a payload scored before v6, only its notice (`report.py` `rules_row`). */
fun barFilters(f: FilterState, meta: FilterMeta, now: LocalDate, rules: Boolean = true, chips: RuleChips = FUND_RULES): List<BarFilter> =
    barAll(f, meta, now, chips).filter { (rules && chips.chips.isNotEmpty()) || it.id != "rules" }

private fun barAll(f: FilterState, meta: FilterMeta, now: LocalDate, chips: RuleChips): List<BarFilter> {
    val rules = chips.chips.filterKeys { it in f.rules }.values
    val mc = mcText(f)
    val marked = if (meta.earningsMode == "mark" && !f.earnFilter) " (marked)" else ""
    val theme = f.theme
    return listOf(
        BarFilter("rules", chips.label, rules.joinToString(" + ").ifEmpty { "None" }, rules.isNotEmpty()),
        BarFilter("index", "Index", if (f.index == "all") "All" else meta.indexLabels[f.index] ?: f.index, f.index != "all"),
        BarFilter("mc", "Market cap", mc.ifEmpty { "All sizes" }, mc.isNotEmpty()),
        BarFilter("gics", "Sector", f.gics?.let { "${it.label} · ${GICS_LEVELS.getOrElse(it.level - 1) { "" }}" } ?: "All sectors", f.gics != null),
        BarFilter(
            "theme", "Theme (10-K)",
            when { theme == null -> "All themes"; theme.key == UNTHEMED -> "Unthemed"; else -> "${theme.label} · ${THEME_LEVELS.getOrElse(theme.level - 1) { "" }}" },
            theme != null,
        ),
        BarFilter("earnings", "Earnings", if (f.earn == "any") "Any date" else weekLabel(f.earn, now).substringBefore(" · ") + marked, f.earn != "any"),
        BarFilter("search", "Search", "“${f.q.trim()}”", f.q.trim().isNotEmpty()),
    )
}

/** W6's opening words: `C candidates of the U-name universe`; without U, `C candidates`. */
fun scopeSentence(c: Int, universe: Int?): String {
    val head = "${"%,d".format(Locale.US, c)} candidates"
    return if (universe == null) head else "$head of the ${"%,d".format(Locale.US, universe)}-name universe"
}

/** The web `FilterBar`'s context line: the scope, then which filters are on. */
fun filterContext(scope: String, filters: List<BarFilter>): String {
    val on = filters.filter { it.on }
    val said = on.joinToString(", ") { "${it.label} ${it.value}" }
    return "$scope; " + when (on.size) { 0 -> "no filter is on"; 1 -> "1 filter is on — $said"; else -> "${on.size} filters are on — $said" } + "."
}

// ── sort (W20; contract §11) ──

data class Sort(val key: String, val desc: Boolean)

/** The first tap sorts descending, the second reverses (`format.ts` `nextSort`). */
fun nextSort(current: Sort?, key: String): Sort = if (current == null || current.key != key) Sort(key, true) else Sort(key, !current.desc)

/** A payload value as the web's table cell holds it: a number, a string, a yes/no mark, or null for missing. */
fun sortValue(c: JsonObject, key: String, kit: ScreenKit = FUND_KIT): Any? {
    kit.sortValue(c, key)?.let { return it }
    val p = c[when (key) { "d1" -> kit.moves.first; "w1" -> kit.moves.second; else -> key }] as? JsonPrimitive ?: return null
    if (p is JsonNull) return null
    if (p.isString) return p.content.ifEmpty { null }
    p.booleanOrNull?.let { return if (it) "✓" else DASH }
    return p.doubleOrNull?.takeIf { it.isFinite() }
}

/** `format.ts` `compareValues`: a missing value sinks whichever way the column points; numbers by value, else text. */
fun compareValues(a: Any?, b: Any?, desc: Boolean): Int {
    if (a == null && b == null) return 0
    if (a == null) return 1
    if (b == null) return -1
    val an = (a as? Double) ?: (a as? String)?.trim()?.toDoubleOrNull()
    val bn = (b as? Double) ?: (b as? String)?.trim()?.toDoubleOrNull()
    val order = if (an != null && bn != null) an.compareTo(bn).coerceIn(-1, 1) else collator.compare(a.toString(), b.toString())
    return if (desc) -order else order
}

/** What the sort sheet offers: every sortable column, and under a price its `1D` and `1W` (contract §11, avo D2). */
fun sortTargets(columns: List<ScreenColumn>): List<Pair<String, String>> = columns.filter { it.sortable }.flatMap { col ->
    listOf(col.key to col.label) + if (col.kind == "price") listOf("d1" to "${col.label} · 1D", "w1" to "${col.label} · 1W") else emptyList()
}

/** A sort carries over to another tab only when that tab offers it. */
fun sortFor(sort: Sort?, columns: List<ScreenColumn>): Sort? = sort?.takeIf { s -> sortTargets(columns).any { it.first == s.key } }

/** v1 filters only its main list, the layout's first table (Fundamentals' Quality-growth), whatever its id; [every] is the
 * kit's `filterEveryTab`. */
fun filtersApply(board: ScreenerBoard?, tab: ScreenTab?, every: Boolean = false): Boolean =
    tab != null && (every || tab.id == board?.tabs?.firstOrNull()?.id)

/** The rows in [sort]'s order (stable); no sort keeps v1's order. */
fun sortRows(rows: List<ScreenRow>, sort: Sort?, kit: ScreenKit = FUND_KIT): List<ScreenRow> =
    if (sort == null) rows else rows.sortedWith { x, y -> compareValues(sortValue(x.payload, sort.key, kit), sortValue(y.payload, sort.key, kit), sort.desc) }
