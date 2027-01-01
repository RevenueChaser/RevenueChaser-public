package com.revenuechaser.v2.ui

import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.JOB_PATH
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.io.IOException
import java.math.BigDecimal
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/*
 * The News board as the phone draws it, the twin of the web's `v2/web/src/news/data.ts` and `ask.ts`: what `/api/news/v2` answers
 * (v1's own rows and words, `module_news/v2_split.py`) and the rules of v1's page script. `NewsTest` reads the web's invented week.
 */

const val NEWS_BOARD = "module_news"
const val NEWS_PATH = "api/v1/proxy/api/news/v2"
const val NEWS_NAMES_PATH = "api/v1/proxy/api/news/v2/picker"
const val NEWS_ASK_PATH = "api/v1/proxy/run/news_ticker"
fun newsSincePath(since: Double) = "api/v1/proxy/api/news/headlines?since=${BigDecimal.valueOf(since).toPlainString()}"
/** [ticker] is one of [newsTicker]'s, so it needs no escape. */
fun newsStockPath(ticker: String) = "api/v1/proxy/api/news/ticker/$ticker"
fun newsCallPath(ticker: String) = "api/v1/proxy/api/news/call/$ticker"
/** What the dashboard takes for a ticker (`app/dashboard.py` `_TICKER_RE`). */
private val TICKER = Regex("^[A-Z0-9][A-Z0-9.-]{0,9}$")
fun newsTicker(typed: String): String? = typed.trim().uppercase().takeIf(TICKER::matches)

val NEWS_PAGES = listOf("cal" to "Calendar", "heads" to "Headlines", "x" to "X")
val NEWS_TABS = listOf("econ" to "Economic", "fda" to "FDA", "earn" to "Earnings", "ipo" to "IPO")

// ── the calendar ──

class NewsDay(o: JsonObject) {
    val day = o.str("day") ?: ""
    val weekday = o.str("wd") ?: ""
    val number = o.num("dn")?.toInt() ?: 0
    val label = o.str("label") ?: ""
    val econ = o.num("econ")?.toInt() ?: 0
    val fda = o.num("fda")?.toInt() ?: 0
}
/** One line of the Economic, FDA or IPO tab: its time, what it is, and its two values. */
class NewsEvent(
    val day: String, val time: String, val kind: String, val dots: String, val dotsSay: String, val name: String, val sub: String, val chip: String?,
    val first: Pair<String, String>, val second: Pair<String, String>, val past: Boolean, val highlight: Boolean,
)
private fun event(o: JsonObject, kind: String, name: String, first: Pair<String, String>, second: Pair<String, String>, chip: String? = null) = NewsEvent(
    o.str("day") ?: "", o.str("t") ?: "", o.str("kind") ?: kind, o.str("dots") ?: "", o.str("dots_label") ?: "", o.str(name) ?: "", o.str("sub") ?: "", chip,
    first.first to (o.str(first.second) ?: ""), second.first to (o.str(second.second) ?: ""), o.truthy("past"), o.truthy("highlight"),
)
class NewsReport(val ticker: String, val company: String, val at: String)
class NewsReportDay(val label: String, val count: String, val rows: List<NewsReport>)
class NewsCalendar(o: JsonObject) {
    private val none = JsonObject(emptyMap())
    private val econ = o.obj("econ") ?: none
    private val fda = o.obj("fda") ?: none
    private val earn = o.obj("earnings") ?: none
    private val ipo = o.obj("ipo") ?: none
    val week = o.objects("week").map(::NewsDay)
    val releases = econ.objects("rows").map { event(it, "", "event", "Forecast" to "forecast", "Previous" to "prev") }
    /** The moment the clock runs to, the release and its time of day. */
    val next = econ.obj("next")?.let { Triple(it.num("ts") ?: 0.0, it.str("event") ?: "", it.str("when") ?: "") }
    val noneLeft = econ.str("none_left") ?: ""
    val noRelease = econ.str("empty") ?: ""
    private fun catalyst(o: JsonObject) = event(o, "FDA", "event", "Indication" to "indication", "Status" to "status", "no day yet".takeIf { !o.truthy("dated") })
    val catalysts = fda.objects("rows").map(::catalyst)
    val undated = fda.objects("undated").map(::catalyst)
    val later = fda.str("later") ?: ""
    val nextFda = fda.obj("next")?.let { Triple(it.str("clock") ?: "", it.str("event") ?: "", it.str("when") ?: "") }
    val noneLeftFda = fda.str("none_left") ?: ""
    val noCatalyst = fda.str("empty") ?: ""
    val earnTitle = earn.str("title") ?: ""
    val earnCount = earn.str("count") ?: ""
    val earnNote = earn.str("note") ?: ""
    val earnEmpty = earn.str("empty")
    val earnEmptyDay = earn.str("empty_day") ?: ""
    val earnNames = earn.num("names")?.toInt() ?: 0
    val earnDays = earn.objects("days").map { d ->
        NewsReportDay(d.str("label") ?: "", d.str("count") ?: "", d.objects("rows").map { NewsReport(it.str("ticker") ?: "", it.str("company") ?: "", it.str("when") ?: "") })
    }
    val ipos = ipo.num("count")?.toInt() ?: 0
    /** So many of a group stand open; the rest is behind a press. */
    val ipoShown = ipo.num("shown")?.toInt() ?: 0
    val ipoGroups = ipo.objects("groups").map { g -> (g.str("title") ?: "") to g.objects("rows").map { event(it, "IPO", "name", "Price" to "price", "Deal" to "deal") } }
    val ipoEmpty = ipo.str("empty")
    val ipoNote = ipo.str("note")
    /** The day that was pressed, while it is in the week. */
    fun dayOr(pressed: String?, today: String) = pressed?.takeIf { p -> week.any { it.day == p } } ?: today
}
class NewsHighlight(o: JsonObject) {
    val event = o.str("event") ?: ""
    val at = o.str("at") ?: ""
    val dots = o.str("dots") ?: ""
    val dotsSay = o.str("dots_label") ?: ""
    val forecast = o.str("forecast") ?: ""
    val previous = o.str("prev") ?: ""
    val text = o.str("text") ?: ""
}

// ── the headlines ──

/** The check of an X post: its class, mark, word and what it means. */
class NewsBadge(val of: String, val mark: String, val word: String, val why: String)
class Headline(o: JsonObject) {
    val id = o.str("headline_id") ?: ""
    val at = o.num("published_at") ?: 0.0
    val clock = o.str("hm") ?: ""
    val text = o.str("headline") ?: ""
    val source = o.str("source") ?: ""
    val tickers = o.texts("tickers")
    val kind = o.str("kind") ?: ""
    val option = o.str("option") ?: ""
    val badge = o.texts("badge").takeIf { it.size == 4 }?.let { (of, mark, word, why) -> NewsBadge(of, mark, word, why) }
    val move = o.str("move") ?: ""
    val group = o.str("group") ?: ""
    val url = newsLink(o.str("url"))
    val lane = o.str("lane") ?: ""
    /** Null for a row of the live tape that no pass has stored yet. */
    val runAt = o.num("run_at")
    /** The word of the dot; null for one not read yet and for an X post. */
    val sentiment = o.str("sentiment")?.lowercase()?.takeIf { lane != "x" && it in setOf("positive", "neutral", "negative") }
}
/** Stored text is never a link unless it is a web address. */
fun newsLink(url: String?): String? = url?.takeIf { it.startsWith("http://") || it.startsWith("https://") }

data class NewsLane(val title: String, val empty: String, val freshAt: Double?, val rows: List<Headline>)
data class NewsGroup(val key: String, val line: String, val rows: List<Headline>) {
    val name get() = key.ifEmpty { "General" }
}

data class NewsAnswer(
    val now: Double, /** The page is of a moment: past this one it is read again. */ val turnsAt: Double, val eyebrow: String, val today: String, val title: String, val sub: String, val updated: String,
    val since: Double, val limit: Int, /** What the last passes did not get: the sentence, and the first failed call's own words. */
    val missed: List<Pair<String, String?>>, val calendar: NewsCalendar, val highlight: NewsHighlight?, val noHighlight: String,
    val lanes: Map<String, NewsLane>, val foot: String, val help: String,
) {
    fun lane(key: String) = lanes[key] ?: NewsLane("", "", null, emptyList())
    val heads get() = lane("market").rows.size + lane("stocks").rows.size
}

fun parseNews(body: ByteArray): NewsAnswer {
    val o = json.parseToJsonElement(body.decodeToString()) as JsonObject
    check(o.truthy("ok") && "calendar" in o) { leapsReason(o) ?: "the answer is not readable" }
    return NewsAnswer(
        o.num("now") ?: 0.0, o.num("turns_at") ?: 0.0, o.str("eyebrow") ?: "", o.str("today") ?: "", o.str("title") ?: "", o.str("sub") ?: "", o.str("updated") ?: "",
        o.num("since") ?: 0.0, o.num("limit")?.toInt() ?: 0, o.objects("health").mapNotNull { h -> providerHealth(h, "the timer asks again within the hour", example = false)?.let { it to healthError(h) } },
        NewsCalendar(o.obj("calendar")!!), o.obj("highlight")?.let(::NewsHighlight), o.str("no_highlight") ?: "",
        listOf("market", "stocks", "x").associateWith { key ->
            val l = o.obj("lanes")?.obj(key) ?: JsonObject(emptyMap())
            NewsLane(l.str("title") ?: "", l.str("empty") ?: "", l.num("fresh_at"), l.objects("rows").map(::Headline).distinctBy { it.id })
        },
        o.str("foot") ?: "", o.texts("help").joinToString("\n\n"),
    )
}

/** v1 `_hms` and `newsTick`: m:ss, h:mm:ss past the hour, and "now" from 30 seconds before. */
fun newsClock(ts: Double, nowSec: Double): String {
    if (ts - nowSec <= 30) return "now"
    val s = Math.round(ts - nowSec)
    val (h, m, x) = Triple(s / 3600, s % 3600 / 60, s % 60)
    return if (h > 0) "%d:%02d:%02d".format(Locale.US, h, m, x) else "%d:%02d".format(Locale.US, m, x)
}

/** v1 `_addHead`: new headlines take their place by time, none twice, and a list holds [limit]. An X post is counted in its
 * own stock's group. */
fun newsAdded(rows: List<Headline>, fresh: List<Headline>, limit: Int): List<Headline> {
    val have = rows.mapTo(mutableSetOf()) { it.id }
    val out = rows.toMutableList()
    for (r in fresh) if (have.add(r.id)) out.add(out.indexOfFirst { it.at <= r.at }.takeIf { it >= 0 } ?: out.size, r)
    val held = mutableMapOf<String, Int>()
    return out.filter { held.merge(it.group, 1, Int::plus)!! <= limit }
}

private fun newest(was: Double?, rows: List<Headline>) = (rows.mapNotNull { it.runAt } + listOfNotNull(was)).maxOrNull()
/** The answer with what a poll brought, and where the next poll goes on from (v1 `newsPoll`). A tape row not stored yet comes
 * with every poll: with nothing new the answer stays the same one. */
fun newsPolled(d: NewsAnswer, fresh: List<Headline>): NewsAnswer {
    var same = true
    val lanes = d.lanes.mapValues { (key, was) ->
        val mine = fresh.filter { it.lane == key }
        if (mine.all { r -> r.runAt == null && was.rows.any { it.id == r.id } }) was
        else was.copy(freshAt = newest(was.freshAt, mine), rows = newsAdded(was.rows, mine, d.limit)).also { same = false }
    }
    return if (same) d else d.copy(since = newest(d.since, fresh)!!, lanes = lanes)
}

/** The X posts by stock, the newest first; the posts of no stock ("General") last (v1 `_x_groups`). */
fun newsGroups(rows: List<Headline>): List<NewsGroup> = rows.groupBy { it.group }.map { (key, mine) ->
    NewsGroup(key, "${mine.size} post${if (mine.size == 1) "" else "s"} · ${mine.map { it.kind }.filter { it.isNotEmpty() }.distinct().joinToString(", ")}", mine)
}.sortedWith(compareBy({ it.key.isEmpty() }, { -it.rows[0].at }))

// ── News for one stock ──

class StoredHeadline(o: JsonObject, own: String) {
    val id = o.str("headline_id") ?: ""
    val at = o.num("published_at") ?: 0.0
    val text = o.str("headline") ?: ""
    val source = o.str("source") ?: ""
    val url = newsLink(o.str("url"))
    /** The other names it is about; the store keeps them as a JSON text. */
    val others = runCatching { (json.parseToJsonElement(o.str("tickers") ?: "[]") as JsonArray).map(::textOf).filter { it != own } }.getOrDefault(emptyList())
}
class StoredNews(o: JsonObject) {
    val ticker = o.str("ticker") ?: ""
    val rows = o.objects("rows").map { StoredHeadline(it, ticker) }
    val askedAt = o.obj("ask")?.num("at")
    private val error = o.obj("ask")?.str("error")
    val meta = "last 7 days · ${rows.size} headlines · ${askedAt?.let { "asked at ${newsTime(it)}" } ?: "not asked yet"}"
    /** Each source with its count, "All" first; the key is the source, empty for all. */
    val sources = listOf("" to "All ${rows.size}") + rows.groupingBy { it.source }.eachCount().toSortedMap().map { (s, n) -> s to "$s $n" }
    /** What stands over the stored headlines and whether it is a failure: the last ask's error, or why there are none. */
    val state: Pair<Boolean, String>? = when {
        error != null -> true to newsWhyNot(error) + if (rows.isEmpty()) "" else " The last stored headlines are below."
        rows.isNotEmpty() -> null
        askedAt == null -> false to "Not asked yet: press 'Get headlines'."
        else -> false to "No Dow Jones or Briefing headline for $ticker in the last 7 days."
    }
    fun days(source: String, nowSec: Double) = rows.filter { source.isEmpty() || it.source == source }.groupBy { newsDay(it.at, nowSec) }.toList()
}
/** v1 `tqWhy`: IBKR's error in the board's words. */
fun newsWhyNot(error: String) = when {
    "historical data farm is down" in error -> "IBKR's historical news server is down, so no headline came back."
    "does not know" in error -> "IBKR does not know this symbol."
    Regex("gateway|session|connect", RegexOption.IGNORE_CASE).containsMatchIn(error) -> "Could not connect to the IBKR Gateway."
    else -> "IBKR answered: $error"
}

private val AMSTERDAM = ZoneId.of("Europe/Amsterdam")
private val HM = DateTimeFormatter.ofPattern("HH:mm", Locale.UK)
private val DAY = DateTimeFormatter.ofPattern("d MMMM", Locale.UK)
private fun local(sec: Double) = Instant.ofEpochMilli((sec * 1000).toLong()).atZone(AMSTERDAM)
fun newsTime(sec: Double): String = local(sec).format(HM)
/** v1 `tqDay`: Today, Yesterday, or the day and the month. */
fun newsDay(sec: Double, nowSec: Double): String = when (val day = local(sec).toLocalDate()) {
    local(nowSec).toLocalDate() -> "Today"
    local(nowSec - 86_400).toLocalDate() -> "Yesterday"
    else -> day.format(DAY)
}

class NewsRun(val text: String, val of: String)
class NewsCite(val source: String, val quote: String)
class NewsCallRow(val parts: List<NewsRun>, val tags: List<NewsRun>, val cites: List<NewsCite>)
/** The newest earnings call as read by the language model (`module_news/call_card.py`): every line with the place it was read from. */
class NewsCall(o: JsonObject) {
    private fun runs(o: JsonObject, key: String) = o.objects(key).map { r -> (r.str("c") ?: "").let { NewsRun((r.str("t") ?: "").let { t -> if (it == "said") "“$t”" else t }, it) } }
    private fun cites(o: JsonObject) = o.objects("cites").map { NewsCite(it.str("src") ?: "", it.str("quote") ?: "") }
    val title = o.str("title") ?: ""
    val head = NewsCallRow(emptyList(), runs(o, "tags"), cites(o))
    val sections = o.objects("sections").map { s -> (s.str("title") ?: "") to s.objects("rows").map { NewsCallRow(runs(it, "parts"), runs(it, "tags"), cites(it)) } }
    val notes = listOfNotNull(o.str("note"), o.str("peer"), o.str("foot"))
}

/** One read of the door as an object, or the sentence that says why there is none (the web's `readLive`). */
suspend fun newsRead(door: Door, path: String): Result<JsonObject> = withContext(Dispatchers.IO) {
    try {
        val (code, body) = door.getText(path)
        val o = runCatching { json.parseToJsonElement(body) as? JsonObject }.getOrNull() ?: JsonObject(emptyMap())
        if (code in 200..299 && o.truthy("ok")) Result.success(o) else Result.failure(IllegalStateException(leapsReason(o) ?: o.str("detail") ?: "HTTP $code"))
    } catch (e: IOException) {
        Result.failure(IllegalStateException("the door did not answer"))
    }
}

/** "Get headlines" (v1 `tqAsk`, `tqWait`): asks IBKR for one stock's headlines and follows the ask to its end. When another
 * stock's ask is running (409) it follows that one, then asks once for this one, unless [answered] says that the ask it followed was
 * this stock's own. Null when the ask ended: what IBKR said is
 * stored with the headlines; else the sentence for the box. */
suspend fun askNews(door: Door, ticker: String, pauseMs: Long = 1000, again: Boolean = false, answered: suspend () -> Boolean = { false }): String? = withContext(Dispatchers.IO) {
    fun read(body: String) = runCatching { json.parseToJsonElement(body) as? JsonObject }.getOrNull() ?: JsonObject(emptyMap())
    val (code, started) = try {
        door.postJson(NEWS_ASK_PATH, JsonObject(mapOf("ticker" to JsonPrimitive(ticker))).toString(), "news").let { (code, body) -> code to read(body) }
    } catch (e: IOException) {
        return@withContext "Could not reach the dashboard."
    }
    val id = started.str("job_id")?.takeIf(JOB::matches) ?: return@withContext started.str("message") ?: started.str("error") ?: started.str("detail") ?: "The request did not start."
    repeat(LOOKS) {
        val job = try { read(door.send(JOB_PATH + id).second).obj("job") } catch (e: IOException) { null }
        val status = job?.str("status")
        if (status == "done" || status == "error" || status == "cancelled") return@withContext when {
            code == 409 && status == "done" && answered() -> null
            code == 409 -> if (again) "IBKR was busy with another stock: press 'Get headlines' again." else askNews(door, ticker, pauseMs, again = true)
            status == "done" -> null
            else -> "The request failed: ${job.str("error") ?: status}"
        }
        delay(if (job == null) 2 * pauseMs else pauseMs)
    }
    "IBKR has not answered yet: press 'Get headlines' again later."
}
private const val LOOKS = 121
private val JOB = Regex("^[A-Za-z0-9_-]+$")

// ── the saved view: the web's keys; never the day or the stock ──

data class NewsPlace(val page: String = "cal", val tab: String = "econ")
fun newsPlace(state: JsonObject?) = NewsPlace(
    state?.str("page")?.takeIf { p -> NEWS_PAGES.any { it.first == p } } ?: "cal", state?.str("tab")?.takeIf { t -> NEWS_TABS.any { it.first == t } } ?: "econ",
)
fun newsView(place: NewsPlace, other: Map<String, JsonElement> = emptyMap()) = JsonObject(other + mapOf("page" to JsonPrimitive(place.page), "tab" to JsonPrimitive(place.tab)))
