package com.revenuechaser.v2.ui

import com.revenuechaser.v2.repo.Feed
import com.revenuechaser.v2.repo.Payload
import com.revenuechaser.v2.repo.Quote
import com.revenuechaser.v2.repo.V1Col
import com.revenuechaser.v2.repo.liveChgp
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

/** The board's help, the web's own text (`WatchHelp.tsx`) with the phone's controls named where they differ. */
val WATCH_HELP = """
Your own watch lists, the way you keep them in TradingView: a named list with a description, ordered sections, and one row per symbol. The column tabs (Price, Financials, Performance, Risk, Technicals) change which numbers the same rows show.

The numbers come from what this repository already stores. A US listing shows its last stored close, the change against the close before it, that session's volume, the average volume of the last 20 sessions and its market cap. A market series (VIX, the Treasury yields) shows its level and change only. A symbol we have no source for (a foreign listing, a future, an FX pair) keeps its place in the list and says so. While the live feed runs, the price and its change are live; a name it does not follow at that moment shows when its price is from instead of a change.

Performance, Risk and Technicals are worked out from the stored daily bars, by TradingView's published method: fifteen moving averages and eleven oscillators vote, and the rating is the mean of their votes. They will not match TradingView digit for digit: the bars are ours and the session is ours, and a name whose history is too short for a window shows — rather than a number made up from a shorter one. Beta is against SPY, over the sessions the two actually share. These three tabs read five years of bars, so they are fetched the first time you open them, not on every load.

Financials reads the SEC statements the fundamentals layer holds: revenue and EPS over the trailing twelve months where a 10-Q follows the fiscal year, the fiscal year otherwise. EPS is the diluted one the company files, after preferred dividends: the fiscal year's, plus this year's quarters, minus the same quarters of last year. Where that sum cannot be used, EPS is net income over the newest share count, before preferred dividends: when a quarter's EPS is missing, when the share count has at least doubled or halved since (a listing; a split does not count), or when the sum shows a profit although the twelve months are a net loss. P/E is the last close over that EPS, and a loss shows —. Dividend is the cash paid per share over the last year, one-off specials left out, and Yield is that over the last close. Beta is the one-year one against SPY.

Nothing is fetched here: a watch list is yours, not downloaded, and the numbers beside it are whatever the price and spine datasets last stored. Pull the list down to read the lists and those datasets again.

Press a row for all its numbers and to move it to another section. Sort orders the rows inside each section; Default order is your own again. The box adds a symbol to the section named under it, + Section adds a heading, and the ⋮ menu renames the list, edits its description, makes a new one or deletes it.
""".trim()

/** The Price tab's 3-month line: its cell is the 3M change, so the list sorts by it. */
const val TREND_KEY = "p3M"

/** What a tab can be sorted by: its columns, the short name on a map list, and on Price the 3-month change. */
fun watchSortColumns(columns: List<V1Col>, tab: String, map: Boolean): List<ScreenColumn> {
    fun column(key: String, label: String) = ScreenColumn(key, label, "text", null, "", null)
    return columns.flatMap { col ->
        listOfNotNull(
            column(col.key, if (col.unit != null) "${col.label} ${col.unit}" else col.label),
            if (col.key == "t" && map) column("note", "Short name") else null,
            if (col.key == "chg" && tab == "price") column(TREND_KEY, "3M") else null,
        )
    }
}

/** A section's rows in [sort]'s order; no sort keeps avo's own. [quote] is the live price on screen, where there is one:
 * the rows then stand by the figures they show. */
fun watchSorted(rows: List<JsonObject>, sort: Sort?, values: Map<String, JsonObject>, feed: Feed, today: String? = null, quote: (String) -> Quote?): List<JsonObject> {
    if (sort == null) return rows
    fun value(row: JsonObject): Any? {
        val merged = mergedRow(row, values)
        val now = quote(row.str("t") ?: "")
        if (sort.key == "last") now?.last?.let { return it }
        if (sort.key == "chgp") return liveChgp(merged, now, feed, today)
        val p = merged[sort.key] as? JsonPrimitive ?: return null
        if (p is JsonNull) return null
        // A long date or text stands by its first part, as the web's cell holds it.
        return if (p.isString) p.content.substringBefore(" · ").substringBefore(", ").ifEmpty { null } else p.doubleOrNull
    }
    return rows.map { it to value(it) }.sortedWith { a, b -> compareValues(a.second, b.second, sort.desc) }.map { it.first }
}

private val CLOSE_DAY = DateTimeFormatter.ofPattern("d MMM", Locale.UK)

/** What stands in place of a held row's change: when its price is from. */
fun heldMark(row: JsonObject, quote: Quote?, feed: Feed): String =
    if (quote?.last != null) stamp((quote.ts * 1000).toLong(), (feed.closes ?: 0) * 1000)
    else (row["day"] as? JsonPrimitive)?.contentOrNull?.let { "close ${LocalDate.parse(it).format(CLOSE_DAY)}" } ?: DASH

/** The 3-month line of a row, from the `trend` part. */
fun trendLine(row: JsonObject): List<Double> = (row["line"] as? kotlinx.serialization.json.JsonArray).orEmpty().mapNotNull { (it as? JsonPrimitive)?.doubleOrNull }

fun canSort(p: Payload): Boolean = p.sections.any { it.rows.size > 1 }
