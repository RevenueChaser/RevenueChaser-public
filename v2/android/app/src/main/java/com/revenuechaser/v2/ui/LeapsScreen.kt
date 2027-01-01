package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.Fetch
import com.revenuechaser.v2.repo.Lane
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.repo.Snapshot
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject

/*
 * LEAPS on the phone: the web's board (`v2/web/src/leaps/`) with a card for each row. As v1 it is a live read of the store: no job
 * draws it, and Refresh reads it again. Every rule and figure is `Leaps.kt`.
 */

/** The older [day] the reader picked. [session] is what the screen shows: the one before until that day is read, or when it [failed]. */
class LeapsPicked(val day: String, val session: LeapsSession?, val failed: String? = null) {
    val reading get() = failed == null && session?.date != day
}

/** What the screen reads: the newest session, kept on the phone as the other boards are, and an older one when it is picked. */
class LeapsState(private val door: Door, private val repo: Repository) {
    val board = Lane(::parseLeaps)
    val picked = MutableStateFlow<LeapsPicked?>(null)

    suspend fun read() {
        board.run(repo, LEAPS_BOARD, leapsPath())
        picked.value?.let { pick(it.day) }
    }

    /** Null, or the newest day: the newest session. */
    suspend fun pick(day: String?) {
        if (day == null || day == board.parsed.value?.session?.date) {
            picked.value = null
            return
        }
        val asked = LeapsPicked(day, picked.value?.session)
        picked.value = asked
        val got = withContext(Dispatchers.IO) {
            runCatching {
                when (val read = door.get(leapsPath(day), null)) {
                    is Fetch.Fresh -> parseLeaps(read.body).session?.takeIf { it.date == day } ?: error("it is not stored")
                    is Fetch.Failed -> error(read.said?.removeSuffix(".") ?: read.detail)
                    Fetch.NotModified -> error("HTTP 304")
                }
            }
        }
        // Another day was picked meanwhile: that one reads its own.
        if (picked.value !== asked) return
        picked.value = got.fold({ LeapsPicked(day, it) }, { LeapsPicked(day, asked.session, if (it is IllegalStateException) it.message else it.javaClass.simpleName) })
    }
}

/** The screen's working copy: kept by the caller, so the toolbar's saved views read and set it. */
class LeapsUiState {
    var place by mutableStateOf(LeapsPlace())
    /** Null is v1's order. */
    var sort by mutableStateOf<Sort?>(null)
    /** Rows in the list, for the toolbar. */
    var count by mutableStateOf<Int?>(null)
    /** What this app does not know of the web's view on screen. */
    private var other = JsonObject(emptyMap())

    fun capture() = leapsView(place, sort, other)

    /** A saved view; null is RESET. */
    fun show(state: JsonObject?) {
        place = leapsPlace(state)
        sort = applyScreenerView(state).sort
        other = JsonObject(state.orEmpty() - LEAPS_VIEW_KEYS)
    }
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun LeapsScreen(
    snapshot: Snapshot?,
    answer: LeapsAnswer?,
    picked: LeapsPicked?,
    nowMs: Long,
    ui: LeapsUiState = remember { LeapsUiState() },
    /** Null until they are read. */
    lists: List<WatchList>? = emptyList(),
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit = { _, _, _, _ -> },
    onDay: (String?) -> Unit = {},
    viewsNote: String? = null,
) {
    val c = LocalRc.current
    val newest = answer?.session
    val d = picked?.session ?: newest
    val l = remember(d, ui.place, lists) { d?.let { leapsListed(it, ui.place, lists.orEmpty()) } }
    val sort = d?.let { leapsSort(it, ui.place.tab, ui.sort) }
    val cards = remember(l, sort) { if (d == null || l == null || sort == null) emptyList() else leapsCards(d, l, sort) }
    LaunchedEffect(l, cards) { ui.count = l?.let { cards.size } }
    // A search that found its rows in another group stays there, as in v1.
    LaunchedEffect(l) { if (l?.moved == true) ui.place = ui.place.copy(product = l.product) }
    var sorting by remember { mutableStateOf(false) }
    var watchFor by remember { mutableStateOf<String?>(null) }
    var aboutOpen by rememberSaveable { mutableStateOf(false) }
    val go = { to: LeapsPlace.() -> LeapsPlace -> ui.place = ui.place.to() }

    // What is typed stands as it is; the search takes it in capitals.
    var typed by remember { mutableStateOf(ui.place.query) }
    LaunchedEffect(ui.place.query) { if (leapsQuery(typed) != ui.place.query) typed = ui.place.query }
    // Another view or group starts at its top; the list stays the same one, or the search field would lose the keyboard.
    val at = rememberLazyListState()
    var shown by remember { mutableStateOf(ui.place.tab to l?.product) }
    LaunchedEffect(ui.place.tab, l?.product) {
        val now = ui.place.tab to l?.product
        if (shown != now) at.scrollToItem(0)
        shown = now
    }
    LazyColumn(state = at, modifier = Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Spacer(Modifier.height(0.dp)) }
        item {
            Column {
                viewsNote?.let { RcBanner(it, c.amber, c.amberSoft) }
                if (answer != null) snapshot?.problem?.let { RcBanner(it.sentence, c.amber, c.amberSoft) }
                if (picked?.reading == true) RcBanner("Reading the session of ${picked.day}…", c.accent, c.accentSoft)
                picked?.failed?.let { RcBanner("The session of ${picked.day} could not be read ($it). Pick it again.", c.neg, c.negSoft) }
            }
        }
        if (d == null || l == null || sort == null) {
            item {
                if (answer != null) RcNotice("${answer.message} ${answer.hint}")
                else if (snapshot?.problem != null) RcNotice("The board did not load (${snapshot.detail ?: snapshot.problem.sentence}). Press Refresh to try again.")
                else CoPanel { RcSkeletonRows(listOf(1.6f, 1f, 1f)) }
            }
        } else {
            item {
                CoPanel {
                    CoQuiet(d.scope)
                    Collected(d)
                    RcSegmented(LEAPS_VIEWS.map { it to it }, ui.place.tab, Modifier) { go { copy(tab = it) } }
                    RcSegmented(LEAPS_PRODUCTS.map { (key, name) -> key to "$name ${coWhole(l.counts[key] ?: 0)}" }, l.product, Modifier) { go { copy(product = it) } }
                    RcField(typed, "Search a ticker", { typed = it.take(LEAPS_QUERY_MAX); go { copy(query = leapsQuery(it)) } }, Modifier.fillMaxWidth())
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        // The day's source stands in the card already ("Source: ThetaData").
                        val day = picked?.day ?: d.date
                        F13Menu(d.days.map { Triple(it.date, it.label, true) }, day, d.days.firstOrNull { it.date == day }?.label?.substringBeforeLast(" · "), onDay)
                        F13Menu(LEAPS_SIDES.map { (key, name) -> Triple(key, name, true) }, ui.place.side) { go { copy(side = it) } }
                        F13Menu(
                            listOf(Triple("", "All names", true), Triple(LEAPS_ANY, "On any of my lists", true)) + lists.orEmpty().map { Triple(it.id, "${it.name} · ${it.tickers.size}", true) },
                            ui.place.list ?: "",
                        ) { go { copy(list = it.ifEmpty { null }) } }
                        if (ui.place.tab == "Prints") F13Menu(d.floors.map { Triple("$it", leapsFloorText(it), true) }, "${leapsFloor(d, ui.place)}") { go { copy(floor = it.toInt()) } }
                        RcToggle("Leveraged funds", ui.place.leveraged) { go { copy(leveraged = !leveraged) } }
                        RcButton(sortLabel(leapsColumns(d, ui.place.tab), sort), { sorting = true })
                    }
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        l.strip.forEach { Text("${coWhole(it.n)} ${it.label}", color = if (it.warn) c.amber else c.fg, fontSize = 12.sp, style = Tabular) }
                        CoQuiet(l.source)
                    }
                }
            }
            if (l.empty != null) item { RcNotice(if (ui.place.list != null && lists == null) "Reading your lists…" else l.empty) }
            items(cards, key = { it.id }) { card ->
                LeapsRowCard(card, l.product == "etfs", lists.orEmpty().any { card.symbol in it.tickers }, { watchFor = card.symbol }, if (ui.place.tab == "Names") ({ go { copy(tab = "Contracts", query = card.symbol) } }) else null)
            }
            if (ui.place.tab == "Prints" && cards.isNotEmpty()) item { CoQuiet("The side is UW's tag: an estimate, not who bought.") }
            val index = l.counts["index"] ?: 0
            if (l.product != "index" && index > 0) item { RcButton("Index products (SPX, SPXW, RUT, VIX) ${coWhole(index)} ›", { go { copy(product = "index") } }, Modifier.fillMaxWidth()) }
        }
        if (answer != null) item { RelAbout(answer.help, aboutOpen) { aboutOpen = !aboutOpen } }
        if (d != null) item { RcFooter("${d.sourceLine.removePrefix("Source: ")} · session of ${d.date} · live read${snapshot?.savedAtMs?.let { " · checked ${age(nowMs - it)}" } ?: ""}") }
    }
    if (sorting && d != null) ModalBottomSheet(onDismissRequest = { sorting = false }, containerColor = c.card) {
        SortSheet(leapsColumns(d, ui.place.tab), ui.sort?.takeIf { it == sort }) { ui.sort = it }
    }
    watchFor?.let { ticker ->
        ModalBottomSheet(onDismissRequest = { watchFor = null }, containerColor = c.card) {
            RcWatchListSheet(ticker, lists.orEmpty(), onTick) { watchFor = null }
        }
    }
}

/** How far the collecting is; v1 ranks nothing by the opened share until it is done and tested (#746 step 6). */
@Composable
private fun Collected(d: LeapsSession) {
    val c = LocalRc.current
    if (!d.collecting) return CoQuiet(if (d.tested) "${d.stored} sessions stored." else "${d.stored} sessions stored, not tested yet: raw numbers only.")
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Collecting", color = c.amber, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
        Box(Modifier.weight(1f).height(6.dp).clip(RoundedCornerShape(3.dp)).background(c.card2)) {
            Box(Modifier.fillMaxWidth(if (d.need > 0) (d.stored.toFloat() / d.need).coerceIn(0f, 1f) else 0f).fillMaxHeight().background(c.amber))
        }
        CoQuiet("${d.stored} / ${d.need} sessions")
    }
    CoQuiet("Raw numbers only until ${d.need} sessions are stored and tested.")
}

/** A contract, a name or a print: who it is, its figures two or three to a line, then the opened share or why there is none. A press
 * opens the whole sentence; on Names it opens the name's contracts. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun LeapsRowCard(r: LeapsCard, etf: Boolean, onList: Boolean, onWatch: () -> Unit, onContracts: (() -> Unit)?) {
    val c = LocalRc.current
    var open by rememberSaveable(r.id) { mutableStateOf(false) }
    val press = when {
        onContracts != null -> Modifier.clickable(onClickLabel = "Show the contracts of ${r.symbol}", onClick = onContracts)
        r.more.isNotEmpty() -> Modifier.clickable(onClickLabel = if (open) "Less" else "More") { open = !open }
        else -> Modifier
    }
    CoPanel(press) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            RcSymbolTile(r.symbol, etf = etf, onList = onList, onOpen = onWatch)
            Text(if (onContracts != null) "${r.symbol} ›" else r.symbol, color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
            Text(r.con, color = c.fg, fontSize = 12.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
        }
        val n = if (r.figures.size == 4) 2 else 3
        r.figures.chunked(n).forEach { line -> F13Columns(n, line) { f -> F13Figure(f.label, f.text, "zero", f.under?.let { it to "zero" }) } }
        r.sides?.let { CoQuiet(it) }
        r.share?.let { Share(it) }
        r.why?.let { CoQuiet(it.short, if (it.warn) c.amber else c.muted) }
        if (r.flags.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            r.flags.forEach { (text, warn) -> if (warn) Chip(text, c.amber, c.amberSoft) else Chip(text, c.fg, c.card2) }
        }
        if (open) r.more.forEach { CoQuiet(it) }
    }
}

/** The opened share on a scale of -1 to +1, from the middle. */
@Composable
private fun Share(v: Double) {
    val c = LocalRc.current
    val text = leapsShare(v)
    Row(Modifier.semantics(mergeDescendants = true) { contentDescription = "Opened share $text on a scale from minus 1 to plus 1" }, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        CoQuiet("Opened share")
        BoxWithConstraints(Modifier.weight(1f).height(6.dp).clip(RoundedCornerShape(3.dp)).background(c.card2)) {
            val (from, width) = leapsBar(v)
            Box(Modifier.offset(x = maxWidth * from).width(maxWidth * width).fillMaxHeight().background(c.accent))
            Box(Modifier.offset(x = maxWidth / 2).width(1.dp).fillMaxHeight().background(c.muted))
        }
        Text(text, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.Medium, style = Tabular)
    }
}
