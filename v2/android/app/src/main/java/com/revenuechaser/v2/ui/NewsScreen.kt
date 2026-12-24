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
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.repo.Snapshot
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject

/*
 * News on the phone: the web's board (`v2/web/src/news/`), one column. As in v1 the page is read from the store when it is opened
 * and then asks every two seconds for headlines newer than its own; only "Get headlines" asks IBKR.
 */

/** One stock's stored headlines and its newest earnings call; [trouble] says why a read or an ask failed. */
data class NewsStock(val ticker: String, val stored: StoredNews? = null, val call: NewsCall? = null, val trouble: String? = null)
/** The names of the box; [unread] when their list could not be read: then any symbol can be typed. */
data class NewsNames(val rows: List<FilterRow> = emptyList(), val unread: Boolean = false)

class NewsState(private val door: Door, private val repo: Repository, private val clock: () -> Long = System::currentTimeMillis, private val askPauseMs: Long = 1000) {
    val answer = MutableStateFlow<NewsAnswer?>(null)
    val snapshot = MutableStateFlow<Snapshot?>(null)
    val reading = MutableStateFlow(false)
    /** Why the board could not be read, beside what [snapshot] says; and why new headlines do not come in. */
    val reason = MutableStateFlow<String?>(null)
    val stopped = MutableStateFlow<String?>(null)
    private var nextPollMs = 0L
    val names = MutableStateFlow<NewsNames?>(null)
    val stock = MutableStateFlow<NewsStock?>(null)
    /** The stocks whose ask still runs: one goes on while another is picked. */
    val asking = MutableStateFlow<Set<String>>(emptySet())
    private val lock = Mutex()
    /** When the page is read again by itself. */
    private var dueMs = 0L

    suspend fun read() = lock.withLock {
        reading.value = true
        try {
            repo.load(NEWS_BOARD, NEWS_PATH).collect { s ->
                val got = s.body?.let { body -> withContext(Dispatchers.Default) { runCatching { parseNews(body) } } }
                val fresh = s.checked && s.problem == null
                // The copy the phone keeps only fills an empty page: what is on screen is newer.
                got?.getOrNull()?.let { if (fresh || answer.value == null) answer.value = it }
                val unread = got?.exceptionOrNull()?.takeIf { fresh }
                snapshot.value = if (unread == null) s else s.copy(problem = Problem.Unreadable, detail = unread.message)
                if (!s.checked) return@collect
                reason.value = if (s.detail == "HTTP 503") newsRead(door, NEWS_PATH).exceptionOrNull()?.message else null
                if (fresh && unread == null) stopped.value = null
                // The wait is counted from the server's own clock, so a wrong one here never reads in a loop.
                val d = answer.value.takeIf { fresh && unread == null }
                dueMs = clock() + if (d == null) RETRY_MS else (maxOf(d.turnsAt - d.now, 0.0) * 1000).toLong() + 1000
            }
        } finally {
            reading.value = false
        }
    }

    /** What was written after the newest row here (v1 `newsPoll`); past the release the page counts down to, and past midnight, the whole page. */
    suspend fun poll() {
        if (clock() >= dueMs) return read()
        if (stopped.value != null && clock() < nextPollMs) return
        lock.withLock {
            val d = answer.value ?: return
            newsRead(door, newsSincePath(d.since)).onSuccess { o ->
                answer.value = newsPolled(d, o.objects("rows").map(::Headline))
                stopped.value = null
            }.onFailure {
                stopped.value = it.message
                nextPollMs = clock() + BACK_OFF_MS
            }
        }
    }

    suspend fun readNames() {
        if (names.value?.rows?.isNotEmpty() == true) return
        val got = newsRead(door, NEWS_NAMES_PATH)
        val rows = withContext(Dispatchers.Default) { got.getOrNull()?.objects("names")?.filter { newsTicker(it.str("ticker") ?: "") != null }?.map { factOf(it) }.orEmpty() }
        // Two looks can be on their way: a failed one never takes the list that the other brought.
        names.update { if (it?.rows?.isNotEmpty() == true) it else NewsNames(rows, unread = rows.isEmpty()) }
    }

    /** A pick reads what is stored; it asks IBKR for nothing. */
    suspend fun pick(ticker: String) {
        stock.value = NewsStock(ticker)
        coroutineScope {
            launch { load(ticker) }
            launch {
                newsRead(door, newsCallPath(ticker)).onSuccess { o -> put(ticker) { copy(call = o.obj("card")?.let(::NewsCall)) } }
                    .onFailure { put(ticker) { copy(trouble = trouble ?: "Could not read the earnings call (${it.message}).") } }
            }
        }
    }
    private suspend fun load(ticker: String) {
        newsRead(door, newsStockPath(ticker)).onSuccess { o -> put(ticker) { copy(stored = StoredNews(o)) } }
            .onFailure { put(ticker) { copy(trouble = "Could not read the stored headlines (${it.message}).") } }
    }
    /** Only while [ticker] is still the one picked. */
    private fun put(ticker: String, change: NewsStock.() -> NewsStock) = stock.update { if (it?.ticker == ticker) it.change() else it }

    suspend fun ask(ticker: String) {
        if (ticker in asking.value) return
        asking.update { it + ticker }
        put(ticker) { copy(trouble = null) }
        val before = stock.value?.takeIf { it.ticker == ticker }?.stored
        val why = try {
            // The web may be asking for this very stock: then its answer is stored with a newer time, and one ask is enough.
            askNews(door, ticker, askPauseMs) { before != null && newsRead(door, newsStockPath(ticker)).getOrNull()?.let { StoredNews(it).askedAt != before.askedAt } == true }
        } finally {
            asking.update { it - ticker }
        }
        put(ticker) { copy(trouble = why) }
        if (stock.value?.ticker == ticker) load(ticker)
    }

    private companion object {
        const val RETRY_MS = 60_000L
        /** With no answer the next question waits this long, not two seconds. */
        const val BACK_OFF_MS = 10_000L
    }
}

/** The screen's working copy: kept by the caller, so the toolbar's saved views read and set it. */
class NewsUiState {
    var place by mutableStateOf(NewsPlace())
    var day by mutableStateOf<String?>(null)
    /** What this app does not know of the web's view on screen. */
    private var other = JsonObject(emptyMap())
    fun capture() = newsView(place, other)
    /** How many rows the open page holds, as the web counts them. */
    fun rows(d: NewsAnswer) = when (place.page) { "cal" -> d.calendar.run { releases.size + catalysts.size }; "x" -> d.lane("x").rows.size; else -> d.heads }
    /** A saved view; null is RESET. */
    fun show(state: JsonObject?) {
        place = newsPlace(state)
        other = JsonObject(state.orEmpty() - setOf("page", "tab"))
    }
}

/** What the box of one stock can do. */
class NewsAsks(val names: () -> Unit = {}, val pick: (String) -> Unit = {}, val ask: (String) -> Unit = {})

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun NewsScreen(
    d: NewsAnswer?,
    snapshot: Snapshot?,
    reading: Boolean,
    reason: String?,
    stopped: String?,
    /** Read where a clock or an age stands, so that a second that passes draws only that. */
    clock: () -> Long,
    ui: NewsUiState = remember { NewsUiState() },
    names: NewsNames? = null,
    stock: NewsStock? = null,
    asking: Set<String> = emptySet(),
    asks: NewsAsks = remember { NewsAsks() },
    lists: List<WatchList> = emptyList(),
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit = { _, _, _, _ -> },
    viewsNote: String? = null,
) {
    val c = LocalRc.current
    var watchFor by remember { mutableStateOf<String?>(null) }
    var aboutOpen by rememberSaveable { mutableStateOf(false) }
    var source by rememberSaveable(stock?.ticker) { mutableStateOf("") }
    var allStored by rememberSaveable(stock?.ticker) { mutableStateOf(false) }
    val page = ui.place.page
    // The names are read with the page they are for; the next look at it asks again where they could not be.
    LaunchedEffect(page) { if (page == "heads") asks.names() }

    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Spacer(Modifier.height(0.dp)) }
        item {
            Column {
                viewsNote?.let { RcBanner(it, c.amber, c.amberSoft) }
                if (d != null) snapshot?.problem?.let { RcBanner(reason?.let { why -> "The board below was read before; it could not be read now ($why)." } ?: it.sentence, c.amber, c.amberSoft) }
                d?.missed?.forEach { RcBanner(it, c.amber, c.amberSoft) }
                stopped?.let { RcBanner("New headlines do not come in now ($it). The page keeps asking.", c.amber, c.amberSoft) }
            }
        }
        if (d == null) {
            item {
                if (reading || snapshot == null) RcSkeletonRows(listOf(0.6f, 2.4f, 1f))
                else RcNotice("The board did not load (${reason ?: snapshot.detail ?: snapshot.problem?.sentence ?: "no answer"}). Press Refresh to try again.")
            }
            return@LazyColumn
        }
        item {
            CoPanel {
                CoQuiet(d.eyebrow)
                Text(d.title, color = c.bright, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
                CoQuiet(d.sub)
                CoQuiet(d.updated)
            }
        }
        item {
            RcSegmented(NEWS_PAGES.map { (key, name) -> key to if (key == "cal") name else "$name ${if (key == "x") d.lane("x").rows.size else d.heads}" }, page, Modifier) { ui.place = ui.place.copy(page = it) }
        }
        when (page) {
            "cal" -> {
                item { CalendarPanel(d, ui, clock) }
                item { HighlightPanel(d) }
            }
            "heads" -> {
                item { StockBox(names, stock, asking, asks, stock != null && lists.any { stock.ticker in it.tickers }) { watchFor = stock?.ticker } }
                if (stock?.stored != null) storedNews(stock.stored, source, { source = it }, allStored, { allStored = true }, clock)
                stock?.call?.let { item { CallPanel(it) } }
                lane(d.lane("market"), clock)
                lane(d.lane("stocks"), clock)
            }
            else -> {
                item { LaneHead(d.lane("x"), clock) }
                newsGroups(d.lane("x").rows).forEach { g ->
                    item(key = "group ${g.key}") {
                        CoPanel {
                            Heading(g.name)
                            CoQuiet(g.line)
                            g.rows.forEachIndexed { i, r -> key(r.id) { HeadlineRow(r, first = i == 0) } }
                        }
                    }
                }
            }
        }
        item { RelAbout(d.help, aboutOpen) { aboutOpen = !aboutOpen } }
        item { CoQuiet(d.foot) }
        item { Checked(snapshot, clock) }
    }
    watchFor?.let { ticker ->
        ModalBottomSheet(onDismissRequest = { watchFor = null }, containerColor = c.card) {
            RcWatchListSheet(ticker, lists, onTick) { watchFor = null }
        }
    }
}

@Composable
private fun Checked(snapshot: Snapshot?, clock: () -> Long) = RcFooter("Live read${snapshot?.savedAtMs?.let { " · checked ${age(clock() - it)}" } ?: ""}")

@Composable
private fun Heading(text: String) = Text(text, color = LocalRc.current.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)

// ── Calendar ──

/** The week strip filters Economic and FDA; Earnings and IPO stand by their own week and month, as in v1. */
@Composable
private fun CalendarPanel(d: NewsAnswer, ui: NewsUiState, clock: () -> Long) = CoPanel {
    val c = LocalRc.current
    val cal = d.calendar
    val day = cal.dayOr(ui.day, d.today)
    val releases = cal.releases.filter { it.day == day }
    val catalysts = cal.catalysts.filter { it.day == day }
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
        cal.week.forEach { w -> WeekDay(w, on = w.day == day, today = w.day == d.today, Modifier.weight(1f)) { ui.day = w.day } }
    }
    val counts = mapOf("econ" to releases.size, "fda" to catalysts.size, "earn" to cal.earnNames, "ipo" to cal.ipos)
    RcSegmented(NEWS_TABS.map { (key, name) -> key to "$name ${counts[key]}" }, ui.place.tab, Modifier) { ui.place = ui.place.copy(tab = it) }
    when (ui.place.tab) {
        "econ" -> {
            Next(cal.next?.let { (ts, name, at) -> Triple({ newsClock(ts, clock() / 1000.0) }, name, at) }, cal.noneLeft)
            if (releases.isEmpty()) CoQuiet(cal.noRelease) else Events(releases)
        }
        "fda" -> {
            Next(cal.nextFda?.let { (left, name, at) -> Triple({ left }, name, at) }, cal.noneLeftFda)
            if (catalysts.isEmpty()) CoQuiet(cal.noCatalyst) else Events(catalysts)
            if (cal.undated.isNotEmpty()) {
                Heading(cal.later)
                Events(cal.undated)
            }
        }
        "earn" -> {
            Heading(cal.earnTitle)
            CoQuiet(cal.earnCount)
            CoQuiet(cal.earnNote)
            cal.earnEmpty?.let { CoQuiet(it) }
            cal.earnDays.forEach { e ->
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(e.label, color = c.fg, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                    CoQuiet(e.count)
                }
                if (e.rows.isEmpty()) CoQuiet(cal.earnEmptyDay)
                e.rows.forEach { r ->
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(r.ticker, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.width(56.dp).alignByBaseline())
                        Text(r.company, color = c.fg, fontSize = 12.5.sp, modifier = Modifier.weight(1f).alignByBaseline())
                        Text(r.at, color = c.muted, fontSize = 11.5.sp, modifier = Modifier.alignByBaseline())
                    }
                }
            }
        }
        else -> {
            cal.ipoEmpty?.let { CoQuiet(it) }
            // By place: a title carries its count, and a new one must not close the group.
            var open by rememberSaveable { mutableStateOf(emptyList<Int>()) }
            cal.ipoGroups.forEachIndexed { i, (title, rows) ->
                Heading(title)
                Events(if (i in open) rows else rows.take(cal.ipoShown))
                if (rows.size > cal.ipoShown) RcButton(if (i in open) "Show fewer" else "+ ${rows.size - cal.ipoShown} more", { open = if (i in open) open - i else open + i })
            }
            cal.ipoNote?.let { CoQuiet(it) }
        }
    }
}

@Composable
private fun WeekDay(w: NewsDay, on: Boolean, today: Boolean, modifier: Modifier, onPick: () -> Unit) {
    val c = LocalRc.current
    val shape = RoundedCornerShape(6.dp)
    Column(
        modifier.clip(shape).border(1.dp, if (on) c.accent else c.border, shape).background(if (on) c.accentSoft else c.card)
            .selectable(on, role = Role.Button, onClick = onPick).clearAndSetSemantics {
                contentDescription = "${w.label}: ${w.econ} releases, ${w.fda} FDA catalysts"
                selected = on
                role = Role.Button
            }.padding(vertical = 6.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text(w.weekday, color = if (today) c.accent else c.muted, fontSize = 11.sp)
        Text("${w.number}", color = if (today) c.accent else c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(3.dp)) {
            if (w.econ + w.fda == 0) CoQuiet("·")
            listOf(w.econ to c.accent, w.fda to c.amber).forEach { (n, tone) ->
                if (n > 0) {
                    Box(Modifier.size(5.dp).clip(CircleShape).background(tone))
                    CoQuiet("$n")
                }
            }
        }
    }
}

/** What comes next and how long until then, or that nothing is left. */
@Composable
private fun Next(next: Triple<() -> String, String, String>?, none: String) {
    val c = LocalRc.current
    Box(Modifier.fillMaxWidth().clip(RoundedCornerShape(6.dp)).background(c.inputBg).padding(8.dp)) {
        if (next == null) return@Box CoQuiet(none)
        val (left, name, at) = next
        Text(buildAnnotatedString {
            append("Coming in ")
            withStyle(SpanStyle(color = c.bright, fontWeight = FontWeight.SemiBold)) { append(left()) }
            append(" · ")
            withStyle(SpanStyle(color = c.fg)) { append(name) }
            append(" $at")
        }, color = c.muted, fontSize = 12.5.sp, style = Tabular)
    }
}

@Composable
private fun Dots(dots: String, say: String) {
    if (dots.isNotEmpty()) Text(dots, color = LocalRc.current.muted, fontSize = 11.sp, letterSpacing = 1.sp, modifier = Modifier.semantics { if (say.isNotEmpty()) contentDescription = say })
}

/** The rows of a day: the time, what it is and how much it weighs, its name, and its two values under it. */
@Composable
private fun Events(rows: List<NewsEvent>) {
    val c = LocalRc.current
    Column {
        rows.forEach { e ->
            val tone = if (e.past) c.muted else c.bright
            Row(Modifier.fillMaxWidth().background(if (e.highlight) c.accentSoft else Color.Transparent).padding(vertical = 8.dp, horizontal = if (e.highlight) 6.dp else 0.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(e.time, color = tone, fontSize = 12.5.sp, style = Tabular, modifier = Modifier.width(52.dp))
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        CoQuiet(e.kind)
                        Dots(e.dots, e.dotsSay)
                        e.chip?.let { Tag(it) }
                    }
                    Text(e.name, color = tone, fontSize = 13.sp)
                    if (e.sub.isNotEmpty()) CoQuiet(e.sub)
                    Values(e.first, e.second, if (e.past) c.muted else c.fg)
                }
            }
            HorizontalDivider(color = c.border)
        }
    }
}

/** Two labelled values beside each other; a long one takes its lines in its own half. */
@Composable
private fun Values(first: Pair<String, String>, second: Pair<String, String>, tone: Color) = Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
    val c = LocalRc.current
    listOf(first, second).forEach { (label, value) ->
        Text(buildAnnotatedString {
            withStyle(SpanStyle(color = c.muted, fontSize = 11.sp)) { append("$label  ") }
            append(value)
        }, color = tone, fontSize = 12.5.sp, style = Tabular, modifier = Modifier.weight(1f))
    }
}

@Composable
private fun Tag(text: String, tone: Color = LocalRc.current.muted) {
    val shape = RoundedCornerShape(4.dp)
    Text(text, color = tone, fontSize = 11.sp, modifier = Modifier.clip(shape).border(1.dp, LocalRc.current.border, shape).padding(horizontal = 4.dp, vertical = 1.dp))
}

@Composable
private fun HighlightPanel(d: NewsAnswer) = CoPanel {
    val c = LocalRc.current
    Heading("Highlight")
    val h = d.highlight ?: return@CoPanel CoQuiet(d.noHighlight)
    Text(h.event, color = c.bright, fontSize = 13.sp)
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        CoQuiet("${h.at} ·")
        Dots(h.dots, h.dotsSay)
    }
    Values("Forecast" to h.forecast, "Previous" to h.previous, c.fg)
    Text(h.text, color = c.fg, fontSize = 12.5.sp)
}

// ── Headlines and X ──

@Composable
private fun LaneHead(lane: NewsLane, clock: () -> Long) = CoPanel {
    Heading(lane.title)
    CoQuiet(lane.freshAt?.let { "last data ${newsTime(it)} · ${age(clock() - (it * 1000).toLong())}" } ?: "no data in this lane yet")
    if (lane.rows.isEmpty()) CoQuiet(lane.empty)
}

private fun LazyListScope.lane(lane: NewsLane, clock: () -> Long) {
    item { LaneHead(lane, clock) }
    items(lane.rows, key = { "${lane.title} ${it.id}" }) { CoPanel { HeadlineRow(it) } }
}

/** Stored text; a press opens it where the source gave a web address. */
@Composable
private fun Story(text: String, url: String?) {
    val c = LocalRc.current
    val uri = LocalUriHandler.current
    val open = if (url == null) Modifier else Modifier.heightIn(min = 28.dp).clickable(onClickLabel = "Open the story") { runCatching { uri.openUri(url) } }
    Text(buildAnnotatedString {
        append(text)
        if (url != null) withStyle(SpanStyle(color = c.accent)) { append(" ↗") }
    }, color = c.fg, fontSize = 13.sp, modifier = open.semantics { contentDescription = text })
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun HeadlineRow(r: Headline, first: Boolean = true) {
    val c = LocalRc.current
    var why by remember(r.id) { mutableStateOf(false) }
    if (!first) HorizontalDivider(color = c.border)
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), itemVerticalAlignment = Alignment.CenterVertically) {
            r.sentiment?.let { word ->
                val tone = when (word) { "positive" -> c.pos; "negative" -> c.neg; else -> Color.Transparent }
                Box(Modifier.size(8.dp).clip(CircleShape).background(tone).border(1.dp, if (tone == Color.Transparent) c.muted else tone, CircleShape).semantics { contentDescription = "Sentiment: $word" })
            }
            CoQuiet(if (r.source.isEmpty()) r.clock else "${r.clock} · ${r.source}")
            if (r.kind.isNotEmpty()) CoQuiet(r.kind)
            r.tickers.forEach { Tag(it) }
            r.badge?.let { b ->
                val tone = when (b.of) { "ok" -> c.pos; "no" -> c.neg; "warn" -> c.amber; "id" -> c.accent; else -> c.muted }
                Box(Modifier.heightIn(min = 28.dp).clickable(onClickLabel = "What the check means") { why = !why }, contentAlignment = Alignment.Center) { CoQuiet("${b.mark} ${b.word}", tone) }
            }
        }
        if (why) r.badge?.let { CoQuiet(it.why) }
        Story(r.text, r.url)
        if (r.option.isNotEmpty()) CoQuiet(r.option, if (r.badge?.of == "ok") c.fg else c.muted)
        if (r.move.isNotEmpty()) CoQuiet(r.move)
    }
}

// ── News for one stock ──

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun StockBox(names: NewsNames?, stock: NewsStock?, asking: Set<String>, asks: NewsAsks, onList: Boolean, onWatch: () -> Unit) = CoPanel {
    val c = LocalRc.current
    var typed by rememberSaveable { mutableStateOf("") }
    var picking by remember { mutableStateOf(false) }
    val focus = LocalFocusManager.current
    val pick = { ticker: String ->
        // The same one again reads again only where its headlines could not be read.
        if (ticker != stock?.ticker || stock.stored == null) asks.pick(ticker)
        typed = ""
        focus.clearFocus()
    }
    val rows = names?.rows.orEmpty()
    Heading("News for one stock")
    RcInput(
        typed, "Ticker or company name, e.g. NVDA", { typed = it }, Modifier.fillMaxWidth().onFocusChanged { picking = it.isFocused },
        // Go takes the best match; where the names could not be read, the symbol as it was typed.
        onDone = { (if (names?.unread == true) newsTicker(typed) else findNames(rows, null, typed).first.firstOrNull()?.ticker)?.let(pick) },
    )
    if (picking || typed.isNotBlank()) when {
        names == null -> CoQuiet("Loading the names…")
        names.unread -> CoQuiet("The list of names could not be read: type a symbol and press Go")
        else -> RcSuggestions(remember(rows, typed) { relPicks(rows, rows, { true }, typed) }, { it.name }) { pick(it) }
    }
    if (stock == null) return@CoPanel
    val ticker = stock.ticker
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        RcSymbolTile(ticker, onList = onList, onOpen = onWatch)
        Column(Modifier.weight(1f)) {
            Text(ticker, color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
            rows.firstOrNull { it.ticker == ticker }?.name?.takeIf { it.isNotEmpty() && it != ticker }?.let { CoQuiet(it) }
        }
        RcButton("Get headlines", { asks.ask(ticker) }, enabled = ticker !in asking)
    }
    if (stock.stored != null || stock.trouble == null) CoQuiet(stock.stored?.meta ?: "Reading the stored headlines…")
    if (ticker in asking) CoQuiet("Asking IBKR for $ticker, this takes a few seconds.", c.fg)
    stock.trouble?.let { CoQuiet(it, c.neg) }
    if (ticker !in asking) stock.stored?.state?.let { (bad, text) -> CoQuiet(text, if (bad) c.neg else c.fg) }
}

private const val STORED_SHOWN = 10

@OptIn(ExperimentalLayoutApi::class)
private fun LazyListScope.storedNews(d: StoredNews, source: String, onSource: (String) -> Unit, all: Boolean, onAll: () -> Unit, clock: () -> Long) {
    if (d.rows.isEmpty()) return
    item {
        val c = LocalRc.current
        // The day's name changes at midnight, not every second.
        val days by remember(d, source) { derivedStateOf { d.days(source, (clock() / 60_000 * 60).toDouble()).map { (day, rows) -> day to rows.map { it.id } } } }
        val byId = remember(d) { d.rows.associateBy { it.id } }
        CoPanel {
            if (d.sources.size > 2) FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                d.sources.forEach { (key, label) -> RcToggle(label, key == source) { onSource(key) } }
            }
            var left = if (all) Int.MAX_VALUE else STORED_SHOWN
            days.forEach { (day, ids) ->
                val rows = ids.take(left)
                left -= rows.size
                if (rows.isNotEmpty()) Text(day, color = c.fg, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                rows.mapNotNull(byId::get).forEach { r ->
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), itemVerticalAlignment = Alignment.CenterVertically) {
                            CoQuiet("${newsTime(r.at)} · ${r.source}")
                            r.others.forEach { Tag(it) }
                        }
                        Story(r.text, r.url)
                    }
                    HorizontalDivider(color = c.border)
                }
            }
            val total = days.sumOf { it.second.size }
            if (!all && total > STORED_SHOWN) RcButton("Show all $total", onAll)
        }
    }
}

@Composable
private fun CallPanel(call: NewsCall) = CoPanel {
    val c = LocalRc.current
    Heading(call.title)
    CallRow(call.head)
    call.sections.forEach { (title, rows) ->
        Text(title, color = c.fg, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
        rows.forEach {
            CallRow(it)
            HorizontalDivider(color = c.border)
        }
    }
    call.notes.forEach { CoQuiet(it) }
}

/** A line of the call, its tags, and its sources: a press on one shows the words it was read from. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CallRow(row: NewsCallRow) {
    val c = LocalRc.current
    var open by remember(row) { mutableStateOf(emptySet<Int>()) }
    fun tone(of: String) = when (of) { "good" -> c.pos; "bad" -> c.neg; "warn" -> c.amber; "dir", "b", "val" -> c.bright; "muted" -> c.muted; else -> null }
    if (row.parts.isNotEmpty()) Text(buildAnnotatedString {
        row.parts.forEachIndexed { i, p ->
            if (i > 0) append(" ")
            withStyle(SpanStyle(color = tone(p.of) ?: c.fg, fontWeight = if (p.of == "b") FontWeight.SemiBold else null, fontStyle = if (p.of == "said") FontStyle.Italic else null)) { append(p.text) }
        }
    }, fontSize = 12.5.sp, style = Tabular)
    if (row.tags.isNotEmpty() || row.cites.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp), itemVerticalAlignment = Alignment.CenterVertically) {
        row.tags.forEach { Tag(it.text, tone(it.of) ?: c.muted) }
        row.cites.forEachIndexed { i, q -> RcToggle(q.source, i in open) { open = if (i in open) open - i else open + i } }
    }
    row.cites.forEachIndexed { i, q -> if (i in open) Text("${q.source}: ${q.quote}", color = c.muted, fontSize = 12.sp, modifier = Modifier.padding(start = 8.dp)) }
}
