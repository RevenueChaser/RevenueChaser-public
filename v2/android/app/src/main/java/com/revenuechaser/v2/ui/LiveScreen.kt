package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.Feed
import com.revenuechaser.v2.repo.QuoteHub
import java.time.DayOfWeek
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private val NY = ZoneId.of("America/New_York")
private val AMS_LIVE = ZoneId.of("Europe/Amsterdam")
private val HHMM_LIVE = DateTimeFormatter.ofPattern("HH:mm")

/** US equity hours, 09:30-16:00 New York, Monday to Friday (holidays read as open). */
fun marketOpen(ms: Long): Boolean {
    val t = Instant.ofEpochMilli(ms).atZone(NY)
    if (t.dayOfWeek == DayOfWeek.SATURDAY || t.dayOfWeek == DayOfWeek.SUNDAY) return false
    val minutes = t.hour * 60 + t.minute
    return minutes >= 9 * 60 + 30 && minutes < 16 * 60
}

private fun liveAmsterdamTime(ms: Long): String =
    Instant.ofEpochMilli(ms).atZone(AMS_LIVE).format(HHMM_LIVE)

/** The one line above the table: what the feed is doing, in words a glance can take. */
fun feedLine(feed: Feed, reached: Boolean, open: Boolean, lastMs: Long?): Pair<String, String> {
    if (!reached) return "muted" to "Connecting to the live feed"
    if (feed.state == "down") {
        val since = feed.since.toDoubleOrNull() ?: 0.0
        val text = if (since > 0) {
            "Feed down since ${liveAmsterdamTime((since * 1000).toLong())}"
        } else {
            "Feed down" + if (feed.lastError.isNotEmpty()) " · ${feed.lastError}" else ""
        }
        return "amber" to text
    }
    if (feed.state == "stale") return "amber" to "Feed stale · the ingest stopped answering"
    if (!open) {
        return "muted" to if (lastMs == null) "Market closed"
        else "Market closed · last quote ${liveAmsterdamTime(lastMs)}"
    }
    return "pos" to "Live · ${feed.linesUsed.ifEmpty { "0" }} lines"
}

/** The quote's age in seconds under a minute, else Amsterdam wall time. */
fun quoteTime(tsSeconds: Double, nowMs: Long): String {
    val raw = nowMs / 1000.0 - tsSeconds
    val ageS = maxOf(0L, Math.floor(raw + 0.5).toLong())
    return if (ageS < 60) "${ageS}s" else liveAmsterdamTime((tsSeconds * 1000).toLong())
}

/** The watch lists the Live page offers: only lists with tickers. */
fun liveLists(lists: List<WatchList>?): List<WatchList> =
    lists.orEmpty().filter { it.tickers.isNotEmpty() }

/** The picked list when it still has tickers, else the first one. */
fun liveListId(lists: List<WatchList>?, picked: String?): String? {
    val own = liveLists(lists)
    return own.firstOrNull { it.id == picked }?.id ?: own.firstOrNull()?.id
}

@Composable
fun LiveScreen(
    lists: List<WatchList>?,
    listId: String?,
    nowMs: Long,
    onPick: (String) -> Unit,
) {
    val c = LocalRc.current
    val feed by QuoteHub.feed.collectAsState()
    val reached by QuoteHub.reached.collectAsState()
    val own = remember(lists) { liveLists(lists) }
    val current = own.firstOrNull { it.id == listId } ?: own.firstOrNull()
    val tickers = current?.tickers.orEmpty()
    val lastMs = tickers.mapNotNull { QuoteHub.currentQuote(it)?.ts }.maxOrNull()
        ?.let { Math.floor(it * 1000.0).toLong() }
    val open = marketOpen(nowMs)
    val (tone, text) = feedLine(feed, reached, open, lastMs)
    val toneColor = when (tone) {
        "amber" -> c.amber
        "pos" -> c.pos
        else -> c.muted
    }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(8.dp)) {
        Row(
            Modifier.fillMaxWidth().padding(bottom = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                Modifier.weight(1f),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Text("Live", color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                if (own.isEmpty()) {
                    Text("No watch lists", color = c.muted, fontSize = 12.sp)
                } else {
                    var menu by remember { mutableStateOf(false) }
                    Box {
                        RcButton("${current?.name ?: ""} ▾", { menu = true })
                        DropdownMenu(expanded = menu, onDismissRequest = { menu = false }, containerColor = c.card) {
                            own.forEach { l ->
                                val on = l.id == current?.id
                                DropdownMenuItem(
                                    text = {
                                        Text(l.name, color = if (on) c.accent else c.fg, fontSize = 12.5.sp)
                                    },
                                    onClick = { menu = false; onPick(l.id) },
                                )
                            }
                        }
                    }
                }
            }
            Box(
                Modifier.clip(RoundedCornerShape(999.dp))
                    .background(if (tone == "amber") c.amberSoft else c.card)
                    .border(1.dp, c.border, RoundedCornerShape(999.dp))
                    .padding(horizontal = 8.dp, vertical = 2.dp),
            ) {
                Text(text, color = toneColor, fontSize = 11.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }

        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(c.card)) {
            Row(
                Modifier.fillMaxWidth().height(28.dp).padding(horizontal = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Cell(0.9f, Place.Left) { HeadCell("Ticker") }
                Cell(1.15f, Place.Middle) { HeadCell("Last $") }
                Cell(1.05f, Place.Middle) { HeadCell("Bid") }
                Cell(1.05f, Place.Middle) { HeadCell("Ask") }
                Cell(0.95f, Place.Middle) { HeadCell("Vol") }
                Cell(1.25f, Place.Right) { HeadCell("Quote") }
            }
            HorizontalDivider(color = c.border)
            tickers.forEach { sym ->
                key(sym) {
                    LiveRow(sym, feed.notLive[sym], nowMs, open)
                    HorizontalDivider(color = c.border)
                }
            }
        }

        Text(
            "Prices from IBKR snapshots, about one a second. A board price carries its own as-of date.",
            color = c.muted, fontSize = 11.sp,
            modifier = Modifier.padding(horizontal = 4.dp, vertical = 8.dp),
        )
        Spacer(Modifier.height(8.dp))
    }
}

@Composable
private fun HeadCell(label: String) {
    Text(label, color = LocalRc.current.muted, fontSize = 11.sp, maxLines = 1)
}

@Composable
private fun LiveRow(sym: String, why: String?, nowMs: Long, open: Boolean) {
    val c = LocalRc.current
    val flow = remember(sym) { QuoteHub.quote(sym) }
    val state by flow.collectAsState()
    val q = state
    Row(
        Modifier.fillMaxWidth().height(32.dp).padding(horizontal = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Cell(0.9f, Place.Left) {
            Text(
                sym, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold,
                style = Tabular, maxLines = 1, overflow = TextOverflow.Ellipsis,
            )
        }
        Cell(1.15f, Place.Middle) {
            Text(q?.last?.let { priceText(it, "$", null) } ?: DASH, color = c.fg, fontSize = 12.5.sp, style = Tabular, maxLines = 1)
        }
        Cell(1.05f, Place.Middle) {
            Text(q?.bid?.let { priceText(it, "$", null) } ?: DASH, color = c.fg, fontSize = 12.5.sp, style = Tabular, maxLines = 1)
        }
        Cell(1.05f, Place.Middle) {
            Text(q?.ask?.let { priceText(it, "$", null) } ?: DASH, color = c.fg, fontSize = 12.5.sp, style = Tabular, maxLines = 1)
        }
        Cell(0.95f, Place.Middle) {
            Text(q?.vol?.let { fixed(it, 0, grouped = true) } ?: DASH, color = c.fg, fontSize = 12.5.sp, style = Tabular, maxLines = 1)
        }
        Cell(1.25f, Place.Right) {
            when {
                why != null -> Text(
                    "not live" + if (why.contains("cap")) " (line cap)" else "",
                    color = c.muted, fontSize = 11.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                )
                q == null -> Text(DASH, color = c.muted, fontSize = 12.5.sp, style = Tabular)
                else -> Text(
                    (if (open) "live · " else "") + quoteTime(q!!.ts, nowMs),
                    color = if (open) c.pos else c.muted, fontSize = 11.5.sp, style = Tabular,
                    maxLines = 1, overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}
