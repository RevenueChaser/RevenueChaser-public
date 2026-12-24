package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.Snapshot
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.doubleOrNull
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.roundToLong

/*
 * Welcome's "today", the twin of the web's `v2/web/src/today`: v1's header and its five cards as `/api/welcome/v2` answers them
 * (`module_welcome/v2_split.py`). The words and their order are the server's; only the US session clock is counted here.
 */

const val TODAY_KEY = "welcome.today"
const val TODAY_PATH = "api/v1/proxy/api/welcome/v2"

class TodayRelease(o: JsonObject) {
    val at = o.str("t") ?: ""
    val event = o.str("event") ?: ""
    val dots = o.str("dots") ?: ""
    val dotsSay = o.str("dots_label") ?: ""
    val forecast = o.str("forecast") ?: ""
    val previous = o.str("prev") ?: ""
}
class TodayReport(o: JsonObject) {
    val ticker = o.str("ticker") ?: ""
    val mine = o.truthy("mine")
    val name = o.str("name") ?: ""
    val session = o.str("session") ?: ""
    val move = o.str("move") ?: ""
}
class TodayReports(o: JsonObject) {
    val title = o.str("title") ?: ""
    val more = o.str("more") ?: ""
    val rows = o.objects("rows").map(::TodayReport)
}
class TodayFile(o: JsonObject) {
    val name = o.str("name") ?: ""
    val tone = o.str("tone") ?: ""
    val state = o.str("state") ?: ""
    val error = o.str("error") ?: ""
    val ago = o.str("ago") ?: ""
}
class Today(o: JsonObject) {
    private val none = JsonObject(emptyMap())
    private val cal = o.obj("calendar") ?: none
    private val news = o.obj("headlines") ?: none
    private val earn = o.obj("earnings") ?: none
    private val market = o.obj("market") ?: none
    private val builder = o.obj("files") ?: none
    /** When the dashboard read it, in seconds. */
    val at = o.num("now") ?: 0.0
    val title = o.str("title") ?: ""
    val sub = o.str("sub") ?: ""
    val sessions = o.arr("sessions").mapNotNull { s ->
        (s as? kotlinx.serialization.json.JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.doubleOrNull }?.takeIf { it.size == 2 }?.let { it[0] to it[1] }
    }
    val calendarEmpty = cal.str("empty") ?: ""
    val calendarHead = cal.str("head") ?: ""
    val highlight = cal.obj("highlight")?.let(::TodayRelease)
    val next = cal.objects("next").map(::TodayRelease)
    val ipo = cal.str("ipo") ?: ""
    /** The words of the press to the News board; none while it is not built. */
    val calendarOpen = cal.str("open") ?: ""
    val headlines = news.objects("rows").map(::Headline)
    val headlinesEmpty = news.str("empty") ?: ""
    val days = earn.objects("days").map(::TodayReports)
    val earningsEmpty = earn.str("empty") ?: ""
    val earningsNote = earn.str("note") ?: ""
    val tiles = market.objects("tiles").map { t ->
        WTile(
            label = t.str("label") ?: "", value = t.str("value") ?: DASH, sub = t.str("delta"),
            tone = when (t.str("dir")) { "good" -> 1; "bad" -> -1; else -> 0 },
            line = t.arr("spark").mapNotNull { (it as? JsonPrimitive)?.doubleOrNull }.takeIf { it.size > 1 }, lineSay = t.str("spark_label"), note = t.str("day"),
        )
    }
    val marketEmpty = market.str("empty") ?: ""
    val marketNote = market.str("note") ?: ""
    val files = builder.objects("rows").map(::TodayFile)
    val filesHead = builder.str("head") ?: ""
    val filesEmpty = builder.str("empty") ?: ""
    val foot = o.str("foot") ?: ""
    val help = o.str("help") ?: ""
}
private val reader = Json { ignoreUnknownKeys = true }
fun parseToday(body: ByteArray): Today {
    val o = reader.parseToJsonElement(body.decodeToString()) as JsonObject
    check(o.truthy("ok") && o.str("title") != null) { leapsReason(o) ?: "the answer is not readable" }
    return Today(o)
}

// ── the US session, counted as v1's page counts it (`module_welcome/report.py` `sessionClock`) ──

private val AMSTERDAM: ZoneId = ZoneId.of("Europe/Amsterdam")
private val CLOCK: DateTimeFormatter = DateTimeFormatter.ofPattern("HH:mm")
private val WEEKDAY: DateTimeFormatter = DateTimeFormatter.ofPattern("EEEE", Locale.UK)
private fun at(seconds: Double) = Instant.ofEpochSecond(seconds.toLong()).atZone(AMSTERDAM)
private fun left(seconds: Double): String {
    val minutes = maxOf(0L, (seconds / 60).roundToLong())
    return (if (minutes >= 60) "${minutes / 60} h " else "") + "${minutes % 60} min"
}
/** Whether the US market is `open`, `pre` or `closed`, and how long until that changes. */
fun sessionClock(sessions: List<Pair<Double, Double>>, now: Double): Pair<String, String> {
    val (open, close) = sessions.firstOrNull { now < it.second } ?: return "closed" to "No session data (refresh the page)"
    return when {
        now >= open -> "open" to "US market open · ${left(close - now)} to the close (${at(close).format(CLOCK)})"
        open - now < 5.5 * 3600 -> "pre" to "Pre-market · ${left(open - now)} to the open ${at(open).format(CLOCK)}"
        else -> "closed" to "US market closed · opens ${at(open).format(WEEKDAY)} ${at(open).format(CLOCK)}"
    }
}

// ── the parts of the page ──

/** The read of the day: what stands on the screen and why a later read failed. */
data class TodayState(val today: Today? = null, val snapshot: Snapshot? = null)

/** v1's cards by name, in the order the page reads (the web's `TODAY_PANELS`). */
enum class TodayCard(val title: String) {
    Market("Market · last close"),
    Calendar("Economic calendar · today"),
    Headlines("Latest headlines"),
    Earnings("Earnings · today and the next trading day"),
    Files("Data freshness · the builder's files"),
}

@Composable
fun TodayHeader(d: Today, nowMs: Long) {
    val c = LocalRc.current
    val (state, words) = sessionClock(d.sessions, nowMs / 1000.0)
    Column(Modifier.fillMaxWidth().padding(horizontal = 4.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        CoQuiet("Today")
        Text(d.title, color = c.bright, fontSize = 20.sp, fontWeight = FontWeight.SemiBold)
        CoQuiet(d.sub)
        val shape = RoundedCornerShape(6.dp)
        Text(
            words, color = c.bright, fontSize = 12.5.sp,
            modifier = Modifier.clip(shape).border(1.dp, if (state == "open") c.pos else c.border, shape).padding(horizontal = 8.dp, vertical = 4.dp),
        )
    }
}

/** A line of a card: 28 dp at least, a rule under it. */
@Composable
private fun Line(content: @Composable () -> Unit) {
    Box(Modifier.fillMaxWidth().heightIn(min = 28.dp).padding(vertical = 4.dp), contentAlignment = Alignment.CenterStart) { content() }
    HorizontalDivider(color = LocalRc.current.border)
}

@Composable
private fun Big(text: String) = Text(text, color = LocalRc.current.bright, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)

@Composable
private fun Dots(r: TodayRelease) = Text("${r.dots} ${r.dotsSay}", color = LocalRc.current.amber, fontSize = 11.sp, modifier = Modifier.semantics { contentDescription = r.dotsSay })

@Composable
private fun Calendar(d: Today, onOpen: (String) -> Unit) {
    val c = LocalRc.current
    if (d.calendarEmpty.isEmpty()) Big(d.calendarHead) else CoQuiet(d.calendarEmpty)
    d.highlight?.let { h ->
        val shape = RoundedCornerShape(8.dp)
        Column(Modifier.fillMaxWidth().clip(shape).border(1.dp, c.amber, shape).padding(8.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                CoQuiet("Highlight · ${h.at}")
                Dots(h)
            }
            Text(h.event, color = c.bright, fontSize = 13.sp)
            CoQuiet("Forecast ${h.forecast} · Previous ${h.previous}")
        }
    }
    if (d.next.isNotEmpty()) CoQuiet("Next up")
    d.next.forEach { r ->
        Line {
            Column {
                Text("${r.at}  ${r.event}", color = c.fg, fontSize = 13.sp)
                Dots(r)
            }
        }
    }
    if (d.ipo.isNotEmpty()) CoQuiet(d.ipo)
    if (d.calendarOpen.isNotEmpty()) RcButton("${d.calendarOpen} →", { onOpen(NEWS_BOARD) })
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Earnings(d: Today, onOpen: (String) -> Unit) {
    val c = LocalRc.current
    if (d.earningsEmpty.isNotEmpty()) CoQuiet(d.earningsEmpty)
    d.days.forEach { day ->
        Text(day.title, color = c.muted, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
        day.rows.forEach { r ->
            Line {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Column(Modifier.weight(1f)) {
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), itemVerticalAlignment = Alignment.CenterVertically) {
                            Text(r.ticker, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                            if (r.mine) CoQuiet("on my list", c.amber)
                        }
                        if (r.name.isNotEmpty()) CoQuiet(r.name)
                    }
                    Column(horizontalAlignment = Alignment.End) {
                        if (r.move.isNotEmpty()) Text(r.move, color = c.fg, fontSize = 13.sp, style = Tabular)
                        CoQuiet(r.session)
                    }
                }
            }
        }
        if (day.more.isNotEmpty()) CoQuiet(day.more)
    }
    CoQuiet(d.earningsNote)
    RcButton("Earnings Radar →", { onOpen(EARN_BOARD) })
}

@Composable
private fun Files(d: Today, onOpen: (String) -> Unit) {
    val c = LocalRc.current
    if (d.filesEmpty.isEmpty()) Big(d.filesHead) else CoQuiet(d.filesEmpty)
    d.files.forEach { f ->
        Line {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Column(Modifier.weight(1f)) {
                    Text(f.name, color = c.fg, fontSize = 13.sp)
                    if (f.error.isNotEmpty()) CoQuiet(f.error)
                }
                Column(horizontalAlignment = Alignment.End) {
                    CoQuiet(f.state, when (f.tone) { "ok" -> c.pos; "bad" -> c.neg; else -> c.amber })
                    CoQuiet(f.ago)
                }
            }
        }
    }
    RcButton("Settings →", { onOpen("module_settings") })
}

@Composable
fun TodayBody(card: TodayCard, d: Today, onOpen: (String) -> Unit) {
    if (card == TodayCard.Market) {
        if (d.tiles.isNotEmpty()) TileGrid(d.tiles)
        Column(Modifier.padding(start = 12.dp, end = 12.dp, top = if (d.tiles.isEmpty()) 12.dp else 0.dp, bottom = 12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            if (d.marketEmpty.isNotEmpty()) CoQuiet(d.marketEmpty)
            CoQuiet(d.marketNote)
        }
        return
    }
    Column(Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        when (card) {
            TodayCard.Calendar -> Calendar(d, onOpen)
            TodayCard.Headlines -> {
                if (d.headlinesEmpty.isNotEmpty()) CoQuiet(d.headlinesEmpty)
                d.headlines.forEachIndexed { i, r -> HeadlineRow(r, first = i == 0) }
            }
            TodayCard.Earnings -> Earnings(d, onOpen)
            else -> Files(d, onOpen)
        }
    }
}

/** v1's sources line; its help opens under it. */
@Composable
fun TodayFoot(d: Today) {
    var open by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(LocalRc.current.card).clickable(onClickLabel = if (open) "Hide the help" else "Show the help", role = Role.Button) { open = !open }.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        CoQuiet("${if (open) "▾" else "▸"} ${d.foot}")
        if (open) CoQuiet(d.help, LocalRc.current.fg)
    }
}
