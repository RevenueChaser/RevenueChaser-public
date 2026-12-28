package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.intOrNull
import java.time.LocalDate
import java.util.Locale

/*
 * The Co-movement board as pure functions, the twin of the web's `v2/web/src/comovement/data.ts` (claude-coordinator
 * `repos/revenuechaser/board_comovement/plans/2026-12-23_2005_claude-a_v2-comovement-board-plan.md`, PR C): the packed
 * rows unpacked, one level's groups under the filters, and every sentence of v1's page script in v1's words.
 * `ComovementTest` holds both twins against what v1's own page printed (`comovement.sample.json`).
 */

const val CO_BOARD = "module_comovement"
/** Co-movement's filter bar has no rule chips. */
val CO_RULES = RuleChips("Rules", emptyMap())

data class CoSetting(val view: String, val benchmark: String, val horizon: Int, val window: Int)
data class CoOption(val value: String, val label: String, val hint: String?, val disabled: Boolean) {
    val text get() = if (hint == null) label else "$label $hint"
}
data class CoControl(val key: String, val label: String, val info: String, val now: String?, val selected: String?, val options: List<CoOption>)
data class CoFact(val label: String, val n: Int?, val after: String?)
data class CoAbout(val title: String, val text: String?, val funnel: List<CoFact>)

/** `module_comovement/v2_split.head`: what v1's page holds outside the group rows, as plain text. */
class CoHead(o: JsonObject) {
    val setting = o.obj("setting").let { s ->
        CoSetting(s?.str("view") ?: "", s?.str("benchmark") ?: "", s?.num("horizon")?.toInt() ?: 1, s?.num("window")?.toInt() ?: 0)
    }
    val syncText = o.str("sync_text") ?: ""
    val sub = o.str("sub") ?: ""
    val limits = o.str("limits") ?: ""
    val funnelLine = o.objects("funnel_line").map(::fact)
    /** The names in groups; null when the run does not say. */
    val clustered = o.num("clustered")?.toInt()
    val about = o.objects("about").map { b -> CoAbout(b.str("title") ?: "", b.str("text"), b.objects("funnel").map(::fact)) }
    val help = o.str("help") ?: ""
    val alerts = o.strings("alerts")
    val controls = o.objects("controls").map { c ->
        CoControl(
            c.str("key") ?: "", c.str("label") ?: "", c.str("info") ?: "", c.str("now"), c.str("selected"),
            c.objects("options").map { CoOption(it.str("value") ?: "", it.str("label") ?: "", it.str("hint"), it.truthy("disabled")) },
        )
    }
    val lockReason = o.str("lock_reason")
    /** Below this many sessions the horizon is one day. */
    val shortWindow = o.num("short_window")?.toInt() ?: 0
    val cuts = o.strings("cuts")
    val cutWords = o.strings("cut_words")
    val etf = o.str("etf_used")
    val oos = o.obj("oos")?.mapNotNull { (cut, v) ->
        (v as? JsonObject)?.let { cut to ((it.num("held")?.toInt() ?: 0) to (it.num("total")?.toInt() ?: 0)) }
    }?.toMap().orEmpty()
    val oosInfo = o.str("oos_info") ?: ""
    val oosNote = o.str("oos_note")
    val coNone = o.str("co_none") ?: ""
    val coRule = o.obj("co_rule").let { r -> Triple(jsString(r?.get("min_r")) ?: "", jsString(r?.get("min_n")) ?: "", jsString(r?.get("top")) ?: "") }
    val betaShare = o.num("beta_share") ?: 1.0
    val tightR = o.num("tight_r") ?: Double.MAX_VALUE
    val emptyText = o.str("empty_text") ?: ""
    val health = o.obj("provider_health")?.let(::providerHealth)
    /** In the envelope only: the same for every setting. */
    val filters: JsonObject? = o.takeIf { it.obj("filters") != null }
    val residual = setting.benchmark != "off" && o.truthy("applied")

    private fun fact(f: JsonObject) = CoFact(f.str("label") ?: "", f.num("n")?.toInt(), f.str("after"))
}

private fun JsonObject.strings(key: String) = arr(key).mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }

data class CoPersist(val isNew: Boolean, val jaccard: Double, val oosR: Double?, val oosBase: Double?, val held: Boolean?)
data class CoMember(val row: FilterRow, val core: Boolean?)
class CoGroup(
    val id: String, val cut: String, val label: String, val mean: Double?, val noise: Double?, val persist: CoPersist?,
    val noShared: Boolean, val last: Double?, val catchPct: Double?, val members: List<CoMember>,
)

/** One clustering with everything the page says about it. [names] holds each name once: every level has the same ones.
 * [co] is the "moves with" lists by ticker, null when the run carries none. */
class CoView(val head: CoHead, val groups: List<CoGroup>, val names: List<FilterRow>, val co: Map<String, List<Pair<String, Double>>>?)

/** The envelope, or a setting's part. [view] is null for a run older than this screen. */
class CoRun(val runId: String, val asof: String?, val view: CoView?)

fun parseCo(body: ByteArray): CoRun? {
    val o = json.parseToJsonElement(body.decodeToString()) as? JsonObject ?: return null
    val data = o.obj("data") ?: return null
    return CoRun(o.str("run_id") ?: return null, o.str("data_asof"), data.obj("head")?.let { unpackCo(data, CoHead(it)) })
}

private fun unpackCo(data: JsonObject, head: CoHead): CoView {
    val vocab = data.arr("vocab").map { (it as? JsonPrimitive)?.takeIf { p -> p !is JsonNull }?.content }
    fun word(e: JsonElement?) = (e as? JsonPrimitive)?.intOrNull?.let(vocab::getOrNull)
    val at = data.strings("name_keys").withIndex().associate { (i, key) -> key to i }
    val names = data.arr("names").map { packed ->
        val v = packed as JsonArray
        fun field(key: String) = at[key]?.let(v::getOrNull)
        fun text(key: String) = (field(key) as? JsonPrimitive)?.takeIf { it.isString }?.content
        fun words(key: String) = (field(key) as? JsonArray)?.mapNotNull(::word)
        FilterRow(
            ticker = text("ticker") ?: "", name = text("name") ?: "", index = words("index").orEmpty(),
            marketCap = (field("market_cap") as? JsonPrimitive)?.takeIf { !it.isString }?.content?.toDoubleOrNull(),
            gics = words("gics"), sector = word(field("sector")), industry = word(field("industry")),
            themeIds = words("theme_ids").orEmpty(), earnings = toDay(field("earnings_date")), rules = emptyMap(),
        )
    }
    val members = LinkedHashMap<String, MutableList<CoMember>>()
    data.arr("members").forEach { packed ->
        val (id, i, core) = packed as JsonArray
        members.getOrPut((id as JsonPrimitive).content) { mutableListOf() } += CoMember(names[(i as JsonPrimitive).content.toInt()], (core as? JsonPrimitive)?.booleanOrNull)
    }
    val packed = data.obj("groups")
    val groups = members.mapNotNull { (id, list) ->
        val g = packed?.obj(id) ?: return@mapNotNull null
        CoGroup(
            id, g.str("cut") ?: "", g.str("cluster_label") ?: "", g.num("mean_corr"), g.num("baseline_r"),
            g.obj("persist")?.let { p ->
                CoPersist(p.truthy("new"), p.num("jaccard") ?: 0.0, p.num("oos_r"), p.num("oos_base"), (p["held"] as? JsonPrimitive)?.booleanOrNull)
            },
            g.truthy("no_shared"), g.num("last_residual_pct"), g.num("catchall_pct").takeIf { g.truthy("catchall") }, list,
        )
    }
    val co = (data["co"] as? JsonArray)?.associate { line ->
        val n = (line as JsonArray).map { (it as JsonPrimitive).content.toInt() }
        names[n[0]].ticker to n.drop(1).chunked(2).map { (i, r) -> names[i].ticker to r / 1000.0 }
    }
    return CoView(head, groups, names, co)
}

// ── the four settings ──

private fun CoSetting.path(by: String) = listOf(view, benchmark, horizon, window).joinToString(by)
/** `v2_split.part_key`. */
fun coPartPath(s: CoSetting) = "api/v1/boards/$CO_BOARD/part/co-v-${s.path("-")}"
fun coRoute(s: CoSetting) = "$CO_BOARD/variant/${s.path("/")}"

/** What a press on one control asks for: the others stay, but a window under the short line has 1-day returns only. */
fun coPressed(now: CoSetting, key: String, value: String, shortWindow: Int): CoSetting {
    val next = when (key) {
        "view" -> now.copy(view = value)
        "market" -> now.copy(benchmark = value)
        "horizon" -> now.copy(horizon = value.toInt())
        else -> now.copy(window = value.toInt())
    }
    return if (next.window < shortWindow) next.copy(horizon = 1) else next
}

/** A setting in the controls' own words. */
fun coWords(s: CoSetting, controls: List<CoControl>): String {
    val value = mapOf("view" to s.view, "market" to s.benchmark, "horizon" to "${s.horizon}", "window" to "${s.window}")
    return controls.filter { it.options.isNotEmpty() && it.key in value }
        .joinToString(" · ") { c -> c.options.firstOrNull { it.value == value[c.key] }?.text ?: value.getValue(c.key) }
}

private val WORD = Regex("[a-z]{1,12}")

/** A saved view's setting; the values go into a door path, so only plain words and whole numbers pass. */
fun coSettingFrom(raw: JsonElement?): CoSetting? {
    val o = raw as? JsonObject ?: return null
    fun word(key: String) = o.str(key)?.takeIf(WORD::matches)
    fun count(key: String) = (o[key] as? JsonPrimitive)?.takeIf { !it.isString }?.intOrNull?.takeIf { it in 1..9999 }
    return CoSetting(word("view") ?: return null, word("benchmark") ?: return null, count("horizon") ?: return null, count("window") ?: return null)
}

/** The state the web's Co-movement screen saves: `{filters, setting, level, only, sort}`. The phone has no sort. */
fun coViewState(filters: FilterState, setting: CoSetting?, level: Int, only: Boolean) = JsonObject(
    mapOf(
        "filters" to filtersToJson(filters.copy(q = ""), CO_RULES),
        "setting" to (setting?.let {
            JsonObject(
                mapOf(
                    "view" to JsonPrimitive(it.view), "benchmark" to JsonPrimitive(it.benchmark),
                    "horizon" to JsonPrimitive(it.horizon), "window" to JsonPrimitive(it.window),
                ),
            )
        } ?: JsonNull),
        "level" to JsonPrimitive(level),
        "only" to JsonPrimitive(only),
        "sort" to JsonNull,
    ),
)

// ── one level under the filters ──

/** v1 `core.active`: a filter that can drop a name is on; earnings only marks until its own Filter is ticked. */
fun coNarrows(f: FilterState) = f.index != "all" || f.mc != Mc() || f.gics != null || f.theme != null || (f.earn != "any" && f.earnFilter)
/** v1 `core.mark`: the amber dot. */
fun coMarked(row: FilterRow, f: FilterState, now: LocalDate) = f.earn != "any" && earnKey(row.earnings, now) == f.earn
/** The filters as a test of a name; null when none can drop one. */
fun coPass(f: FilterState, now: LocalDate): ((FilterRow) -> Boolean)? =
    if (!coNarrows(f)) null else f.copy(q = "", rules = emptySet()).let { on -> { row -> passAll(row, on, now, "mark") } }

/** [shown] is tightest first. A filter keeps a group for any of its names and never takes a name out of it. [loose], on a
 * board with the market removed, is the passing names of the groups with no shared move, drawn as one last card. */
class CoLevel(val shown: List<CoGroup>, val loose: List<CoMember>, val names: Int) {
    val groups = shown.size + if (loose.isEmpty()) 0 else 1
}

fun coLevel(view: CoView, cut: String, pass: ((FilterRow) -> Boolean)?): CoLevel {
    val residual = view.head.residual
    fun passing(g: CoGroup) = if (pass == null) g.members else g.members.filter { pass(it.row) }
    val kept = view.groups.filter { it.cut == cut && (pass == null || it.members.any { m -> pass(m.row) }) }.sortedByDescending { it.mean ?: 0.0 }
    val shown = if (residual) kept.filter { !it.noShared } else kept
    val loose = if (residual) kept.filter { it.noShared }.flatMap(::passing) else emptyList()
    return CoLevel(shown, loose, (shown.flatMap(::passing) + loose).map { it.row.ticker }.toSet().size)
}

fun coPlural(n: Int, word: String) = "$n $word${if (n == 1) "" else "s"}"
fun coCount(level: CoLevel) = "${coPlural(level.names, "name")} in ${coPlural(level.groups, "group")}"
fun coLooseText(n: Int, etf: String?) = "No shared move beyond ${etf ?: "the market"} · ${coPlural(n, "name")}"
const val CO_LOOSE_NOTE = "These names did not move together more than the groups the same method finds in shuffled, pure-noise returns."
const val CO_NO_MATCH = "No group has a name that passes these filters."

/** Raw board: one group with more than its share of the shown names is the market, not a theme. */
fun coBetaWarning(shown: List<CoGroup>, head: CoHead): String? {
    if (head.residual || shown.isEmpty()) return null
    val all = shown.sumOf { it.members.size }
    val top = shown.maxBy { it.members.size }
    val n = top.members.size
    if (n.toDouble() / all <= head.betaShare) return null
    return "⚠ ${top.label} holds $n of $all names (${Math.round(100.0 * n / all)}%) — that is the whole market moving together (beta), " +
        "not a theme. Switch Remove market to S&P 500 (SPY)."
}

fun coOosText(head: CoHead, cut: String): String? {
    val (held, total) = head.oos[cut] ?: return null
    if (!head.residual) return null
    return "Out-of-sample: $held of $total groups formed a quarter ago still moved together over the last quarter (vs random names)."
}

// ── a group in words ──

class CoIndustry(val name: String, val rows: List<FilterRow>)
/** [key]: `s0`, `s1` (the two largest industries), `other`, or `none` (no industry, which no filter can pick). */
class CoSegment(val key: String, private val label: String, private val note: String?, val industries: List<CoIndustry>) {
    val n = industries.sumOf { it.rows.size }
    val text = "$n $label${if (note == null) "" else " ($note)"}"
    val title = "$n ${if (key == "other") "other names" else label}${if (note == null) "" else " · $note"}"
}

private fun unknown(v: String) = v.isEmpty() || v == "Unclassified" || v == "Other"

/** By industry: the two largest, the other industries together, and the names with none, so the parts add up. */
fun coComposition(members: List<CoMember>): List<CoSegment> {
    val (none, known) = members.map { it.row }.partition { unknown(it.industry ?: "") }
    val order = known.groupBy { it.industry!! }.map { (name, rows) -> CoIndustry(name, rows) }.sortedWith(compareBy({ -it.rows.size }, { it.name }))
    val rest = order.drop(2)
    return order.take(2).mapIndexed { i, it -> CoSegment("s$i", it.name, null, listOf(it)) } +
        (if (rest.isEmpty()) emptyList() else listOf(CoSegment("other", "other", "${rest.size}${if (rest.size == 1) " industry" else " industries"}", rest))) +
        (if (none.isEmpty()) emptyList() else listOf(CoSegment("none", "unclassified", "no industry", listOf(CoIndustry("No industry", none)))))
}

fun coWhy(label: String): String =
    if (label.startsWith("Cluster ")) "No industry or theme is over-represented enough here, so the group keeps a neutral number instead of a made-up label."
    else "Named $label: the share and ×lift in the name are against all grouped names at this level (BH q < 0.01)."

fun coR(g: CoGroup) = "r ${g.mean?.let { fixed(it, 2) } ?: DASH}"
/** The bar's length and the noise tick's place, as shares of 0 to 1. */
fun coBar(r: Double?) = if (r == null) 0f else Math.round(r * 100).coerceIn(2L, 100L) / 100f
fun coTick(g: CoGroup, residual: Boolean) = g.noise?.takeIf { residual }?.let { Math.round(it * 100).coerceIn(0L, 100L) / 100f }

private const val MEASURED = "1-day groups vs the S&P 500 at the default, 6-month and 1-year windows"
fun coNoise(g: CoGroup, residual: Boolean) = when {
    !residual -> "raw correlation, market included"
    g.noise == null -> "vs noise: not evaluated — a Fetch measures $MEASURED"
    else -> "vs noise ${fixed(g.noise, 2)}"
}
fun coTightAbout(g: CoGroup, head: CoHead): String? = if (!head.residual) null else
    "Average pairwise correlation (r, from 0 = unrelated to 1 = move in lockstep) of ${head.setting.horizon}-day returns after removing ${head.etf}. " +
        "Not a percentage.${if (g.noise == null) "" else " Amber tick = what pure-noise groups of this size reach."}"
fun coCatch(g: CoGroup) = "catch-all: ${jsString(JsonPrimitive(g.catchPct))}% of names"
const val CO_CATCH_TAIL = " · weak shared move, not a theme"

/** [state] is a `StateChip` tone; `new` is the sky one. */
class CoStability(val badge: String?, val state: String, val text: String)
fun coStability(p: CoPersist?, locked: Boolean): CoStability {
    if (p == null) return CoStability(null, "off", if (locked) "not evaluated (short window)" else "not checked — a Fetch checks $MEASURED")
    if (p.isNew) return CoStability("new this quarter", "new", "no group a quarter ago shared half its names")
    val kept = "${Math.round(p.jaccard * 100)}% same names as a quarter ago"
    val measured = if (p.oosR == null || p.oosBase == null) "" else " · last quarter r ${fixed(p.oosR, 2)} vs random names ${fixed(p.oosBase, 2)}"
    return when (p.held) {
        true -> CoStability("✓ held out-of-sample", "pass", kept + measured)
        false -> CoStability("✗ did not hold out-of-sample", "off", kept + measured)
        null -> CoStability(null, "off", kept)
    }
}

fun coMove(last: Double) = "${if (last >= 0) "▲ +" else "▼ "}${fixed(last, 1)}"
fun coMoveAgainst(head: CoHead) = "log pts ${if (head.residual) "vs ${head.etf}" else "(raw, market included)"} · average of the group’s members"

class CoChip(val member: CoMember, val dim: Boolean)
/** The names in v1's order: the ones that pass first. [only] leaves the others out. */
fun coChips(g: CoGroup, pass: ((FilterRow) -> Boolean)?, only: Boolean): List<CoChip> {
    val (pass1, dim) = g.members.map { CoChip(it, pass != null && !pass(it.row)) }.partition { !it.dim }
    return if (only) pass1 else pass1 + dim
}
/** Dashed: joined since a quarter ago. A catch-all group says nothing about who joined it. */
fun coJoined(m: CoMember, g: CoGroup, residual: Boolean) = m.core == false && !(residual && g.catchPct != null)

/** The lines under the names. */
fun coFoot(g: CoGroup, f: FilterState, residual: Boolean): List<String> {
    val marks = (if (residual && g.catchPct != null) "" else "Dashed = joined since a quarter ago") +
        (if (f.earn == "any") "" else " · amber dot = earnings in the chosen week")
    return listOfNotNull(marks.trim(), if (coNarrows(f)) "Numbers are for the whole group" else null)
}

private fun earningsWords(row: FilterRow, now: LocalDate) = when (val k = earnKey(row.earnings, now)) {
    "unknown" -> "date unknown"
    "past" -> "reported recently"
    else -> weekLabel(k, now).substringBefore(" · ").lowercase()
}

/** Who a name is, line by line (v1's tooltip). */
fun coNameLines(m: CoMember, themes: Map<String, ThemeMeta>, now: LocalDate): List<String> {
    val row = m.row
    val fine = row.themeIds.mapNotNull { themes[it] }.filter { it.level == "fine" }.mapNotNull { it.label }
    return listOfNotNull(
        "${row.ticker} — ${row.name}",
        "${row.gics.orEmpty().lastOrNull { !unknown(it.trim()) } ?: "No industry"} · ${fmtCap(row.marketCap)}",
        row.index.joinToString(" · ") { if (it == "Nasdaq Composite") "Nasdaq-listed" else it }.ifEmpty { null },
        "Theme: ${fine.joinToString(", ").ifEmpty { "none (not profiled)" }}",
        "Earnings: ${earningsWords(row, now)}",
        if (m.core == false) "Joined this group since a quarter ago" else null,
    )
}

// ── Find ──

/** v1's combobox order (exact ticker, another share class, ticker prefix, ticker infix, name prefix, a name word, name infix); null is no match. */
private fun rank(row: FilterRow, q: String): Int? {
    val t = row.ticker.lowercase()
    val n = row.name.lowercase()
    val also = row.also.map { it.lowercase() }   // the company's other share classes (#3053)
    return when {
        t == q -> 0
        q in also -> 1
        t.startsWith(q) -> 2
        q in t || also.any { q in it } -> 3
        n.startsWith(q) -> 4
        " $q" in n -> 5
        q in n -> 6
        else -> null
    }
}

const val CO_PICKS = 8
/** The names that pass the filters for what is typed, and v1's lines under them. */
fun coFind(view: CoView, pass: ((FilterRow) -> Boolean)?, typed: String) = findNames(view.names, pass, typed)
fun findNames(names: List<FilterRow>, pass: ((FilterRow) -> Boolean)?, typed: String): Pair<List<FilterRow>, List<String>> {
    val q = typed.trim().lowercase()
    if (q.isEmpty()) return emptyList<FilterRow>() to emptyList()
    val hits = names.mapNotNull { r -> rank(r, q)?.let { it to r } }.sortedWith(compareBy({ it.first }, { it.second.ticker })).map { it.second }
    val found = if (pass == null) hits else hits.filter(pass)
    val hidden = hits.size - found.size
    return found.take(CO_PICKS) to listOfNotNull(
        if (found.isNotEmpty()) null else if (hidden > 0) "No matches" else "No matches — try fewer letters",
        if (found.size > CO_PICKS) "Showing $CO_PICKS of ${coWhole(found.size)} — keep typing to narrow" else null,
        if (hidden > 0) "${coWhole(hidden)} more match but are hidden by your filters" else null,
    )
}
/** 7000 as `7,000`; a negative one with the minus sign. */
fun coWhole(n: Int) = "%,d".format(Locale.US, n).replace('-', '−')

fun coGroupOf(view: CoView, cut: String, ticker: String) = view.groups.firstOrNull { it.cut == cut && it.members.any { m -> m.row.ticker == ticker } }
fun coFoundText(row: FilterRow, group: CoGroup, word: String) =
    "${row.ticker} (${row.name}) is in ${group.label} at the $word level, with ${coPlural(group.members.size - 1, "other name")}."
fun coMovesWith(view: CoView, ticker: String): String {
    val (r, n, top) = view.head.coRule
    val list = (view.co ?: return view.head.coNone)[ticker] ?: return "Moves with: No reliable co-movers (fewer than $n names at r ≥ $r)."
    return "Moves with (r ≥ $r, up to $top): ${list.joinToString(" · ") { (t, v) -> "$t ${fixed(v, 2)}" }}"
}
