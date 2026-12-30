package com.revenuechaser.v2.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject

/*
 * The Credit Report board as the phone draws it, the twin of the web's `v2/web/src/credit/data.ts`: v1's page as words, from the two
 * live reads of `module_credit_report/v2.py`. No figure is formatted here; the bars alone carry numbers, for their heights. Pure.
 */

const val CREDIT_BOARD = "module_credit_report"
/** Where the two debt sections are kept on the phone, beside the report. */
const val CREDIT_DEBTS = "module_credit_report_debts"
private const val ROUTE = "api/v1/proxy/api/credit-report/v2"
fun creditPath(week: String? = null) = if (week == null) ROUTE else "$ROUTE?week=$week"
const val CREDIT_DEBTS_PATH = "$ROUTE/debts"

private fun JsonObject.txt(key: String) = textOf(this[key])

/** A value in words; [title] is what v1 says of it on hover, [bad] a cell that failed its check. */
class CreditCell(o: JsonObject) {
    val value = o.txt("value")
    val title = o.txt("title")
    val bad = o.truthy("bad")
}
class CreditWeek(val date: String, val label: String, val shown: Boolean = false)
class CreditLevel(val name: String, val unit: String, val cells: List<CreditCell?>)
class CreditRow(o: JsonObject) {
    val item = o.txt("item")
    val col = o.txt("col")
    val unit = o.txt("unit")
    val asof = o.txt("asof")
    val page = o.txt("page")
    val cell = CreditCell(o)
}
class CreditSection(val title: String, val rows: List<CreditRow>, val empty: String)

/** One report as the board shows it, with the weeks beside it. */
class CreditReport(o: JsonObject) {
    val sub = o.txt("sub")
    val help = o.texts("help").joinToString("\n\n")
    val age = o.txt("age")
    /** The newest report is older than a week and some days, or there is none. */
    val late = o.truthy("late") || !o.truthy("read")
    val shown = o.str("shown")
    val weeks = o.objects("weeks").map { CreditWeek(it.txt("date"), it.txt("label")) }
    private val trend = o.obj("trend")
    val trendTitle = trend?.txt("title") ?: ""
    val trendWeeks = trend?.objects("weeks").orEmpty().map { CreditWeek(it.txt("date"), it.txt("label"), it.truthy("shown")) }
    val levels = trend?.objects("rows").orEmpty().map { r -> CreditLevel(r.txt("name"), r.txt("unit"), r.arr("cells").map { (it as? JsonObject)?.let(::CreditCell) }) }
    val sections = o.objects("sections").map { s -> CreditSection(s.txt("title"), s.objects("rows").map(::CreditRow), s.txt("empty")) }
    /** The reports that show no values: a head, then each with its reason and its next try. */
    val skipped = o.obj("skipped")?.let { s -> s.texts("lines").takeIf { it.isNotEmpty() }?.let { listOf(s.txt("head")) + it } }.orEmpty()
    val files = o.texts("files")

    /** The weeks a closed level has room for: the shown one and those before it, else the newest. */
    val near: List<Int> get() {
        val end = trendWeeks.indexOfLast { it.shown }.takeIf { it >= 0 } ?: trendWeeks.lastIndex
        val from = (end - NEAR + 1).coerceAtLeast(0)
        return (from until (from + NEAR).coerceAtMost(trendWeeks.size)).toList()
    }
}
private const val NEAR = 4

/** A label, its figure and the line under it. */
class CreditWords(val label: String, val value: String, val note: String)
private fun JsonObject.words(key: String) = arr(key).mapNotNull { row -> (row as? JsonArray)?.map(::textOf)?.takeIf { it.size == 3 }?.let { (a, b, c) -> CreditWords(a, b, c) } }

/** A borrower or a company: the name, what stands beside it, and its [figures] with the line under each and its tone. */
class CreditFigure(val label: String, val value: String, val note: String = "", val tone: String = "zero")
class CreditHolder(val name: String, val beside: String, val figures: List<CreditFigure>, val why: String = "")

/** v1's quiet class is no colour of its own. */
private fun JsonObject.tone() = txt("tone").takeIf { it == "pos" || it == "neg" } ?: "zero"

private fun borrower(o: JsonObject) = CreditHolder(
    o.txt("name"), listOf(o.txt("of"), o.txt("kind")).filter { it.isNotEmpty() }.joinToString(" · "),
    listOf(
        CreditFigure("Held · q/q", o.txt("held"), o.txt("change"), o.tone()), CreditFigure("Straight", o.txt("straight")), CreditFigure("Convertible", o.txt("convertible")),
        CreditFigure("Funds", o.txt("funds")), CreditFigure("Typical rate", o.txt("rate")),
    ),
)
private fun company(o: JsonObject) = CreditHolder(
    o.txt("ticker"), "",
    listOf(
        CreditFigure("Held · q/q", o.txt("held"), o.txt("change"), o.tone()),
        CreditFigure("Total debt", o.txt("debt"), o.txt("debt_note"), if (o.truthy("partial")) "amber" else "zero"),
        CreditFigure("Funds' share", o.txt("share"), o.txt("share_note"), "amber"),
        CreditFigure("Convertible (flagged)", o.txt("convertible")), CreditFigure("Via a parent", o.txt("via")), CreditFigure("Funds", o.txt("funds")),
    ),
    o.txt("why"),
)

/** One of the two debt sections; a section without rows says why in [message]. */
class CreditDebt(o: JsonObject, holder: (JsonObject) -> CreditHolder) {
    val title = o.txt("title")
    val message = o.txt("message")
    val line = o.txt("line")
    val tiles = o.words("tiles")
    val kinds = o.words("kinds")
    val rows = o.objects("rows").map(holder)
    /** The rows that stand open; the others come on a press. */
    val open = o.num("open")?.toInt() ?: rows.size
    val more = o.txt("more")
    val noDebts = o.txt("no_debts")
    val note = o.txt("note")
    /** The words before the source's name, its address, and the licence after it (CC BY 4.0 asks for both). */
    val source = o.texts("source").takeIf { it.size == 3 }
    val chart = creditBars(o.texts("legend"), o.objects("bars"))
}

/** The AI debt by data set, a kind on the other; the first and the last bar say their total, as in v1. */
private fun creditBars(legend: List<String>, bars: List<JsonObject>): F13Panel? {
    if (bars.isEmpty() || legend.isEmpty()) return null
    fun part(k: Int) = bars.map { numOf(it.arr("values").getOrNull(k)) }
    val ends = listOf(bars.first(), bars.last()).distinct().map { "${it.txt("label")} · ${it.txt("total")}" }
    return F13Panel(
        "Held by data set and kind", legend[0], bars = true, labels = bars.map { it.txt("label") }, values = part(0), partialFrom = null, decimals = 1,
        method = "Market value held by US registered funds, one bar a data set, by kind of borrower.", more = legend.drop(1).mapIndexed { i, name -> name to part(i + 1) },
        unit = F13Unit.Money, across = F13Across(ticks = ends), stacked = true,
        words = legend.indices.associate { k -> legend[k] to part(k).map { if (it == 0.0) "$0" else f13Money(it) } },
    )
}

/** Both debt sections. One whose store could not be read says so in its message. */
class CreditDebts(o: JsonObject) {
    val ai = CreditDebt(o.obj("ai") ?: JsonObject(emptyMap()), ::borrower)
    val own = CreditDebt(o.obj("own") ?: JsonObject(emptyMap()), ::company)
}

private fun answer(body: ByteArray, key: String): JsonObject {
    val o = json.parseToJsonElement(body.decodeToString()) as JsonObject
    check(o.truthy("ok") && key in o) { leapsReason(o) ?: "the answer is not readable" }
    return o
}
private val QUARTER = Regex("""\b(?:20)?(\d{2})q([1-4])\b""")
private val BILLIONS = Regex("""\$(\d{4,}\.\d{2})B""")
/** As the web's: `2031q2` is `Q2 2031`, `$9000.00B` is `$9.00T`; [Text] writes the days. */
private fun plain(o: JsonObject) = wordsOf(o, setOf("date", "shown", "ticker")) { text ->
    BILLIONS.replace(QUARTER.replace(text) { "Q${it.groupValues[2]} 20${it.groupValues[1]}" }) { "$${fixed(it.groupValues[1].toDouble() / 1000, 2)}T" }
}
fun parseCredit(body: ByteArray) = CreditReport(plain(answer(body, "weeks")))
fun parseCreditDebts(body: ByteArray) = CreditDebts(plain(answer(body, "ai")))
