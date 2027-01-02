package com.revenuechaser.v2.ui

import com.revenuechaser.v2.repo.Lane
import com.revenuechaser.v2.repo.Repository
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull

/*
 * The live lists of companies, the twin of the web's `v2/web/src/lists/data.ts`: "On several boards" (#3544) and "Volatility" (#3545).
 * The server says every column, pick and word (`app/live_list.py`); here stand only which rows are shown, and the saved view. Pure.
 */

const val ON_BOARDS_BOARD = "module_on_boards"
const val VOLATILITY_BOARD = "module_volatility"
private val LIST_ROUTES = mapOf(ON_BOARDS_BOARD to "api/v1/proxy/api/on-boards/v2", VOLATILITY_BOARD to "api/v1/proxy/api/volatility/v2")
val LIST_BOARDS: Set<String> = LIST_ROUTES.keys

/** What the screens read: each list kept on the phone as the other boards are. No job draws them: Refresh reads again. */
class ListsState(private val repo: Repository) {
    private val lanes = LIST_ROUTES.mapValues { Lane(::parseList) }
    operator fun get(board: String) = lanes.getValue(board)
    suspend fun read(board: String) = this[board].run(repo, board, LIST_ROUTES.getValue(board))
}

/** What a choice asks of a row: a figure within its bounds; [none] also keeps a row without it. */
class ListTest(val key: String, val min: Double?, val max: Double?, val none: Boolean)
class ListOption(val key: String, val label: String, val test: ListTest?)
class ListPick(val key: String, val label: String, val options: List<ListOption>)
class ListCount(val label: String, val value: String, val note: String?, val warn: Boolean)
/** A company: [cells] is what a sort and a choice read, [words] what stands on the screen. */
class ListRow(val t: String, val name: String?, val etf: Boolean, private val cells: JsonObject, private val words: JsonObject) {
    /** A number, a text, or null for missing. */
    fun value(key: String): Any? = cells.num(key) ?: cells.str(key)
    fun number(key: String): Double? = cells.num(key)
    fun word(key: String): String = if (key == "t") t else words.str(key) ?: DASH
}

class ListAnswer(o: JsonObject) {
    val title = o.str("title") ?: ""
    val asof = o.str("asof")
    val scope = o.str("scope") ?: ""
    val caution = o.str("caution") ?: ""
    /** Why there is no row at all; null where there is one. */
    val message = o.str("message")
    val strip = o.objects("strip").map { ListCount(it.str("label") ?: "", it.str("value") ?: DASH, it.str("note"), it.truthy("warn")) }
    val columns = o.objects("columns").map { ScreenColumn(it.str("key") ?: "", it.str("label") ?: "", it.str("kind") ?: "text", null, "", it.str("detailKey"), (it["sortable"] as? JsonPrimitive)?.content != "false") }
    /** The column drawn on a scale of 0 to 100. */
    val scale = o.str("scale")
    val sort = o.obj("sort")?.let { s -> s.str("key")?.let { Sort(it, s.str("direction") != "asc") } } ?: Sort("t", false)
    val picks = o.objects("picks").map { p ->
        ListPick(p.str("key") ?: "", p.str("label") ?: "", p.objects("options").map { ListOption(it.str("key") ?: "", it.str("label") ?: "", it.obj("test")?.let { t -> ListTest(t.str("key") ?: "", t.num("min"), t.num("max"), t.truthy("none")) }) })
    }
    val rows = o.objects("rows").map { ListRow(it.str("t") ?: "", it.str("name"), it.truthy("etf"), it.obj("cells") ?: NOTHING, it.obj("words") ?: NOTHING) }
    val help = o.texts("help").joinToString("\n\n")
    val source = o.str("source") ?: ""
}
private val NOTHING = JsonObject(emptyMap())

fun parseList(body: ByteArray): ListAnswer {
    val o = json.parseToJsonElement(body.decodeToString()) as JsonObject
    check(o.truthy("ok") && "columns" in o) { leapsReason(o) ?: "the answer is not readable" }
    return ListAnswer(o)
}

// ── where the reader is ──

/** An option of each pick, a watch list, a search; the keys are the web's. */
data class ListPlace(val tab: String = "all", val page: String = "all", val list: String? = null, val query: String = "") {
    fun option(pick: String) = if (pick == "tab") tab else page
    fun with(pick: String, option: String) = if (pick == "tab") copy(tab = option) else copy(page = option)
}
/** The list choice "On any of my lists", as the web keeps it. */
const val LIST_ANY = LEAPS_ANY
const val LIST_QUERY_MAX = 40
private val WATCH_ID = Regex("^[A-Za-z0-9_:+-]+(\\.[A-Za-z0-9_:+-]+)*$") // the door's own rule for a piece of a path
private val OPTION = Regex("^[a-z0-9]{1,12}$")

/** The place of a saved view; what does not fit is left at its default. */
fun listPlace(view: JsonObject?): ListPlace {
    fun said(key: String) = (view?.get(key) as? JsonPrimitive)?.contentOrNull ?: ""
    fun option(key: String) = said(key).takeIf { OPTION.matches(it) } ?: "all"
    return ListPlace(option("tab"), option("page"), said("list").takeIf { it.length <= 60 && WATCH_ID.matches(it) }, said("query").take(LIST_QUERY_MAX))
}
val LIST_VIEW_KEYS = setOf("tab", "page", "list", "query", "sort")
/** As the web keeps it: every choice, and the sort. */
fun listView(p: ListPlace, sort: Sort?, other: Map<String, JsonElement> = emptyMap()) = JsonObject(
    other + listOfNotNull(
        "tab" to JsonPrimitive(p.tab), "page" to JsonPrimitive(p.page), p.list?.let { "list" to JsonPrimitive(it) }, "query" to JsonPrimitive(p.query),
        "sort" to (sort?.let { JsonObject(mapOf("key" to JsonPrimitive(it.key), "direction" to JsonPrimitive(if (it.desc) "desc" else "asc"))) } ?: JsonNull),
    ),
)

// ── which rows, and their order ──

fun listPasses(test: ListTest?, r: ListRow): Boolean {
    if (test == null) return true
    val v = r.number(test.key) ?: return test.none
    return (test.min == null || v >= test.min) && (test.max == null || v <= test.max)
}
/** The option picked, or the first one for a name the pick does not have. */
fun listOption(pick: ListPick, p: ListPlace) = pick.options.firstOrNull { it.key == p.option(pick.key) } ?: pick.options.first()

/** The sort asked for where the list has that column, else its own. */
fun listSort(d: ListAnswer, asked: Sort?): Sort = sortFor(asked, d.columns) ?: d.sort

fun listRows(d: ListAnswer, p: ListPlace, lists: List<WatchList>, asked: Sort? = null): List<ListRow> {
    val tests = d.picks.filter { it.options.isNotEmpty() }.map { listOption(it, p).test }
    val mine = p.list?.let { id -> lists.filter { id == LIST_ANY || it.id == id }.flatMap { it.tickers }.toSet() }
    val query = p.query.trim().lowercase()
    val sort = listSort(d, asked)
    return d.rows
        .filter { r -> tests.all { listPasses(it, r) } && (mine == null || r.t in mine) && (query.isEmpty() || r.t.lowercase().startsWith(query) || query in r.name.orEmpty().lowercase()) }
        .sortedWith { a, b -> compareValues(a.sortedBy(sort.key), b.sortedBy(sort.key), sort.desc) }
}
private fun ListRow.sortedBy(key: String): Any? = if (key == "t") t else value(key)

// ── a row as a card ──

class ListFigure(val label: String, val text: String, val under: String? = null)
/** [lead] is the figure the list is ranked by; [reasons] are the boards' own words, only those that have one; [figures] the rest. */
class ListCard(val lead: ListFigure, val reasons: List<ListFigure>, val figures: List<ListFigure>)

fun listCard(d: ListAnswer, r: ListRow): ListCard {
    val (texts, numbers) = d.columns.filter { it.key != "t" }.partition { it.kind == "text" }
    fun figure(col: ScreenColumn) = ListFigure(col.label, r.word(col.key), col.detailKey?.let { r.value(it) as? String })
    return ListCard(
        numbers.firstOrNull { it.key == d.sort.key }?.let(::figure) ?: ListFigure("", DASH),
        // A card has room for the whole reason; the web's cell shortens it ("Minervini +3").
        texts.mapNotNull { col -> (r.value(col.key) as? String)?.let { ListFigure(col.label, it) } },
        numbers.filter { it.key != d.sort.key }.map(::figure),
    )
}
