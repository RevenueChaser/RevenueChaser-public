package com.revenuechaser.v2.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.contract.RcColors
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.ui.settings.RcChip
import kotlinx.serialization.json.JsonObject
import java.time.LocalDate
import kotlin.math.abs

/*
 * SPX Gamma on the phone: the web's board (`v2/web/src/spxgamma/`), one stored day in v1's order and with v1's closed groups. The
 * nightly run brings the days and Fetch one that is missing; Refresh builds the open one again and starts no job. Its second view
 * is one stock of the option watch list with its stored levels (#62).
 */

/** The screen's working copy: kept by the caller, so the toolbar's saved views read and set it. */
class SpxUiState {
    /** The ids of the closed groups that were opened. */
    var folds by mutableStateOf(emptySet<String>())
    /** What this app does not know of the web's view on screen. */
    private var other = JsonObject(emptyMap())

    fun capture() = spxView(folds, other)

    /** A saved view; null is RESET. */
    fun show(state: JsonObject?) {
        folds = spxFolds(state)
        other = JsonObject(state.orEmpty() - "folds")
    }
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun SpxGammaScreen(
    snapshot: Snapshot?,
    answer: SpxAnswer?,
    picked: SpxPicked?,
    days: List<SpxDay>?,
    /** Why the calendar could not be read. */
    unread: String?,
    nowMs: Long,
    ui: SpxUiState = remember { SpxUiState() },
    onDay: (String?) -> Unit = {},
    fetch: FetchNow = FetchNow(),
    onFetch: (String) -> Unit = {},
    viewsNote: String? = null,
    /** The single-stock view; null is SPX. */
    stock: SpxStock? = null,
    onStock: (String?) -> Unit = {},
) {
    val c = LocalRc.current
    val page = if (stock != null) stock.page else if (picked != null) picked.page else answer?.page
    var picking by remember { mutableStateOf(false) }
    var naming by remember { mutableStateOf(false) }
    /** The day the calendar opens on to Fetch; null opens it to read one. */
    var toFetch by remember { mutableStateOf<String?>(null) }
    val fetchButton: @Composable () -> Unit = {
        RcButton(if (fetch.running == null) "Fetch…" else "Fetching…", { toFetch = days?.lastOrNull()?.day; picking = true }, enabled = days != null && fetch.running == null)
    }
    val nameButton: @Composable () -> Unit = { RcButton("${stock?.ticker.orEmpty().ifEmpty { "Pick a name" }} ▾", { naming = true }, enabled = stock?.names.orEmpty().isNotEmpty()) }
    var aboutOpen by rememberSaveable { mutableStateOf(false) }

    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Spacer(Modifier.height(0.dp)) }
        item { RcSegmented(listOf("spx" to "SPX", "stock" to "Single stock"), if (stock == null) "spx" else "stock", Modifier) { if ((it == "stock") != (stock != null)) onStock(if (it == "stock") "" else null) } }
        item {
            if (stock != null) Column {
                viewsNote?.let { RcBanner(it, c.amber, c.amberSoft) }
                if (stock.reading && stock.ticker.isNotEmpty()) RcBanner("Reading ${stock.ticker}…", c.accent, c.accentSoft)
                stock.failed?.let { RcBanner("${stock.ticker.ifEmpty { "The option watch list" }} could not be read ($it).${page?.let { p -> " ${p.title} stays open." } ?: " Press Refresh to try again."}", c.neg, c.negSoft) }
                page?.banners?.forEach { RcBanner(it, c.amber, c.amberSoft) }
            } else Column {
                viewsNote?.let { RcBanner(it, c.amber, c.amberSoft) }
                if (answer != null) snapshot?.problem?.let { RcBanner(it.sentence, c.amber, c.amberSoft) }
                unread?.let { RcBanner("The calendar could not be read ($it). Press Refresh to try again.", c.amber, c.amberSoft) }
                FetchLine(fetch)
                if (picked?.reading == true) RcBanner("Reading ${picked.day}…", c.accent, c.accentSoft)
                picked?.failed?.let { RcBanner("${picked.day} could not be read ($it).${page?.let { p -> " ${p.day} stays open." } ?: ""}", c.neg, c.negSoft) }
                page?.banners?.forEach { RcBanner(it, c.amber, c.amberSoft) }
            }
        }
        if (page == null) {
            item {
                if (stock != null) Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    nameButton()
                    if (stock.message.isNotEmpty()) RcNotice(stock.message)
                    else if (stock.reading) CoPanel { RcSkeletonRows(listOf(1.6f, 1f, 1f)) }
                }
                else if (answer != null) Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    RcNotice(answer.message)
                    fetchButton()
                }
                else if (snapshot?.problem != null) RcNotice("The board did not load (${snapshot.detail ?: snapshot.problem.sentence}). Press Refresh to try again.")
                else CoPanel { RcSkeletonRows(listOf(1.6f, 1f, 1f)) }
            }
            return@LazyColumn
        }
        item {
            CoPanel {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    RcTitle(page.title, Modifier.weight(1f))
                    if (stock != null) nameButton() else {
                        RcButton("Day ${page.day} ▾", { toFetch = null; picking = true }, enabled = days != null)
                        fetchButton()
                    }
                }
                Chips(page.chips)
                CoQuiet(page.line)
                if (page.builder.isNotEmpty()) CoQuiet(page.builder)
            }
        }
        item { RelAbout(page.help.joinToString("\n\n"), aboutOpen) { aboutOpen = !aboutOpen } }
        items(page.groups, key = { it.id }) { g -> Group(g, page.day, g.id in ui.folds) { ui.folds = if (g.id in ui.folds) ui.folds - g.id else ui.folds + g.id } }
        item { CoQuiet(page.footer) }
        item { RcFooter("Source: ${page.source} · as of ${page.day} · ${page.builtFrom}${snapshot?.savedAtMs?.takeIf { picked == null && stock == null }?.let { " · checked ${age(nowMs - it)}" } ?: ""}") }
    }

    if (picking && days != null) ModalBottomSheet(onDismissRequest = { picking = false }, containerColor = c.card) {
        SpxDaySheet(days, page?.day, toFetch, fetch.running != null, { picking = false; onFetch(it) }) { picking = false; onDay(it) }
    }
    if (naming && stock != null) ModalBottomSheet(onDismissRequest = { naming = false }, containerColor = c.card) {
        SpxNameSheet(stock.names, stock.ticker) { naming = false; onStock(it) }
    }
}

/** The names of the option watch list. One without a recent chain says so and can still be picked. */
@Composable
internal fun SpxNameSheet(names: List<SpxName>, open: String, onPick: (String) -> Unit) = Column(
    Modifier.fillMaxWidth().padding(horizontal = 12.dp).padding(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp),
) {
    val c = LocalRc.current
    var typed by remember { mutableStateOf("") }
    val found = remember(names, typed) { spxFound(names, typed) }
    RcTitle("Stock")
    RcField(typed, "Search a ticker", { typed = it }, Modifier.fillMaxWidth())
    if (found.isEmpty()) CoQuiet("No name of the option watch list has $typed in it.")
    LazyColumn {
        items(found, key = { it.ticker }) { n ->
            Row(
                Modifier.fillMaxWidth().heightIn(min = 36.dp).clickable(role = Role.Button) { onPick(n.ticker) }.semantics { selected = n.ticker == open },
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(n.ticker, color = if (n.ticker == open) c.accent else c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                if (n.day == null) CoQuiet("no recent chain")
            }
            HorizontalDivider(color = c.border)
        }
    }
}

/** v1's calendar. A stored day opens; one that is not stored is asked about first and then fetched, where v1 starts the job at
 * the first press. [start] is the day the sheet opens on to Fetch. */
@Composable
internal fun SpxDaySheet(
    days: List<SpxDay>, open: String?, start: String? = null, busy: Boolean = false, onFetch: (String) -> Unit = {}, onPick: (String) -> Unit,
) = Column(
    Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 12.dp).padding(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(4.dp),
) {
    val c = LocalRc.current
    var chosen by remember { mutableStateOf(start) }
    RcTitle("Day")
    spxMonths(days).forEach { (name, weeks) ->
        SheetTitle(name)
        WeekHead()
        weeks.forEach { week ->
            Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                week.forEach { d ->
                    if (d == null) return@forEach Spacer(Modifier.weight(1f))
                    val (soft, ink) = when (d.tone) { "pos" -> c.gexPosBg to c.gexPosFg; "neg" -> c.gexNegBg to c.gexNegFg; else -> (if (d.stored) c.card2 else Color.Transparent) to (if (d.stored) c.fg else c.muted) }
                    DayTile(
                        LocalDate.parse(d.day), if (d.stored) d.title else "${d.day}, not stored", if (d.day == chosen) c.accent else soft, if (d.day == chosen) c.card else ink,
                        edge = d.day == open, on = d.day == open || d.day == chosen, modifier = Modifier.weight(1f),
                    ) { if (d.stored) onPick(d.day) else chosen = d.day }
                }
            }
        }
    }
    Spacer(Modifier.height(4.dp))
    Swatches(listOf(Triple("positive net gamma", c.gexPosFg, 1f), Triple("negative net gamma", c.gexNegFg, 1f)))
    val day = chosen ?: return@Column CoQuiet("A day without a tile is not stored: press it to Fetch it. The nightly run stores each new session.")
    val kept = days.any { it.day == day && it.stored }
    CoQuiet("$day ${if (kept) "is stored already; a Fetch builds it again from the stored data" else "is not stored; a Fetch builds and stores it from the option chain the store holds"}. No provider is asked. The web shows it too.")
    RcButton("Fetch $day", { onFetch(day) }, enabled = !busy)
}

private fun Modifier.opens(open: Boolean, onOpen: () -> Unit) = fillMaxWidth().heightIn(min = 28.dp).clickable(role = Role.Button, onClick = onOpen).semantics { stateDescription = if (open) "open" else "closed" }.padding(vertical = 5.dp)

@Composable
private fun Group(g: SpxGroup, day: String, open: Boolean, onOpen: () -> Unit) = CoPanel {
    val c = LocalRc.current
    if (g.fold) RcTitle("${if (open) "▾" else "▸"}  ${g.title}", Modifier.opens(open, onOpen))
    else Column {
        RcTitle(g.title)
        if (g.label.isNotEmpty()) CoQuiet(g.label)
    }
    if (!g.fold || open) Blocks(g.blocks, day)
}

private fun RcColors.ink(tone: String): Color = when (tone) { "spot" -> data1; "flip" -> data2; "" -> muted; else -> of(tone) }

/** [narrow]: inside a card. */
@Composable
private fun Blocks(blocks: List<SpxBlock>, day: String, narrow: Boolean = false): Unit = blocks.forEach { b ->
    val c = LocalRc.current
    when (b) {
        is SpxBlock.Note -> if (b.foot) CoQuiet(b.text) else Said(b.text)
        is SpxBlock.Head -> if (narrow) Heading(b.text) else SheetTitle(b.text)
        is SpxBlock.Pairs -> Column { b.rows.forEach { PairLine(it.label, it.value, it.more) } }
        is SpxBlock.Table -> TableRows(b, narrow)
        is SpxBlock.Cards -> b.cards.forEach { CardBox(it, day) }
        is SpxBlock.Items -> Column(verticalArrangement = Arrangement.spacedBy(4.dp)) { b.items.forEach { Said("• $it") } }
        is SpxBlock.Fold -> Fold(b, day, narrow)
        is SpxBlock.Steps -> Column(verticalArrangement = Arrangement.spacedBy(8.dp)) { b.rows.forEach { Step(it) } }
        is SpxBlock.Big -> Column {
            CoQuiet(b.label)
            Text(b.value, color = c.bright, fontSize = 20.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
            CoQuiet(b.note)
        }
        is SpxBlock.Levels -> Column { remember(b) { spxLadder(b) }.forEach { Rung(it) } }
        is SpxBlock.Expiries -> Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            b.rows.forEach { ExpiryBar(b, it) }
            PairLine("All expiries", SpxText(b.total), "")
        }
        is SpxBlock.Grid -> StrikeGrid(b, day)
        is SpxBlock.Tiles -> b.tiles.chunked(2).forEach { pair ->
            Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                pair.forEach { RelTileCard(it.tile, Modifier.weight(1f).fillMaxHeight(), if (it.tone.isEmpty()) c.bright else c.of(it.tone)) }
                if (pair.size == 1) Spacer(Modifier.weight(1f))
            }
        }
        is SpxBlock.Rules -> Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            b.rows.forEach { (what, then) -> Column { Strong(what); if (then.isNotEmpty()) Said(then) } }
        }
        is SpxBlock.Odds -> Column(verticalArrangement = Arrangement.spacedBy(10.dp)) { b.rows.forEach { Odds(it) } }
        is SpxBlock.Legend -> Swatches(b.rows.map { Triple(it.text, c.ink(it.tone), 1f) })
        is SpxBlock.Zones -> Column(verticalArrangement = Arrangement.spacedBy(8.dp)) { b.rows.forEach { Zone(it) } }
        is SpxBlock.Bands -> b.rows.forEach { r ->
            Inner {
                Text(r.title.text, color = c.of(r.title.tone), fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                CoQuiet(r.tag)
                Text(r.value, color = c.bright, fontSize = 16.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
                Said(r.text)
            }
        }
        is SpxBlock.Chain -> Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            b.rows.forEachIndexed { i, (icon, label, text) ->
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("${if (i == 0) "" else "↓ "}$icon", color = c.accent, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.width(64.letters))
                    Column(Modifier.weight(1f)) { Strong(label); Said(text) }
                }
            }
        }
        is SpxBlock.Bias -> Column {
            Text(b.text.text, color = c.of(b.text.tone), fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
            b.facts.forEach { (label, value) -> PairLine(label, SpxText(value), "") }
        }
        is SpxBlock.Week -> WeekMap(b)
        is SpxBlock.Map -> LevelMap(b)
        is SpxBlock.Tornado -> Tornado(b)
        is SpxBlock.Cumulative -> Column { F13Chart(remember(b) { spxLayer(b) }, 160.dp) }
    }
}

// ── the parts ──

@Composable private fun Said(text: String) = Text(text, color = LocalRc.current.fg, fontSize = 12.5.sp, lineHeight = 17.sp)
@Composable private fun Strong(text: String) = Text(text, color = LocalRc.current.bright, fontSize = 12.5.sp, lineHeight = 17.sp, fontWeight = FontWeight.SemiBold)
@Composable private fun Heading(text: String) = Text(text, color = LocalRc.current.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 6.dp))
@Composable private fun Inner(content: @Composable () -> Unit) = Column(
    Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(LocalRc.current.card2).padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp),
) { content() }

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Chips(chips: List<SpxText>) = FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) { chips.forEach { RcChip(it.text, tone = it.tone) } }

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Swatches(rows: List<Triple<String, Color, Float>>) = FlowRow(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
    rows.forEach { (name, color, alpha) ->
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
            Box(Modifier.size(8.dp).clip(RoundedCornerShape(2.dp)).background(color.copy(alpha = alpha)))
            Text(name, color = LocalRc.current.fg, fontSize = 12.sp, style = Tabular)
        }
    }
}

/** A name and its value at the right edge; a value that is a sentence stands under its name. */
@Composable
private fun PairLine(label: String, value: SpxText, more: String) {
    val c = LocalRc.current
    val said = buildAnnotatedString {
        withStyle(SpanStyle(color = if (value.tone.isEmpty()) c.fg else c.of(value.tone))) { append(value.text) }
        append(more)
    }
    if (said.length > 30) Column(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
        CoQuiet(label)
        Text(said, color = c.fg, fontSize = 12.5.sp, lineHeight = 17.sp, style = Tabular)
    } else Row(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
        Text(label, color = c.muted, fontSize = 12.5.sp, modifier = Modifier.weight(1f).padding(end = 8.dp).alignByBaseline())
        Text(said, color = c.fg, fontSize = 12.5.sp, style = Tabular, textAlign = TextAlign.End, modifier = Modifier.widthIn(max = 220.dp).alignByBaseline())
    }
    HorizontalDivider(color = c.border)
}

/** A level of the price ladder: its name, what v1 says of it, and its price at the right edge. */
@Composable
private fun Rung(r: SpxRung) {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth().padding(vertical = 5.dp).semantics(mergeDescendants = true) {}, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Column(Modifier.weight(1f).alignByBaseline()) {
            Text(r.label, color = if (r.spot) c.data1 else c.fg, fontSize = 12.5.sp, fontWeight = if (r.spot) FontWeight.SemiBold else FontWeight.Normal)
            if (r.note.isNotEmpty()) CoQuiet(r.note)
        }
        Text(r.value, color = if (r.spot) c.data1 else c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, style = Tabular, modifier = Modifier.alignByBaseline())
    }
    HorizontalDivider(color = c.border)
}

/** v1's tables with a row under its first cell: figures beside each other, and what is a sentence in a line of its own. */
@Composable
private fun TableRows(t: SpxBlock.Table, narrow: Boolean) = Column {
    val c = LocalRc.current
    val by = remember(t) { spxColumns(t, narrow) }
    fun of(row: List<SpxText>, i: Int) = row.getOrNull(i) ?: SpxText("")
    when {
        // v1's small tables without a head: a name, its value and a word on it.
        t.head.isEmpty() -> t.rows.forEach { r -> PairLine(of(r, 0).text, of(r, 1), r.drop(2).filter { it.text.isNotEmpty() }.joinToString("") { " · ${it.text}" }) }
        t.head.size == 2 && t.rows.all { it.size <= 2 } -> {
            Row(Modifier.fillMaxWidth()) {
                Text(t.head[0], color = c.muted, fontSize = 11.sp, modifier = Modifier.weight(1f))
                Text(t.head[1], color = c.muted, fontSize = 11.sp)
            }
            t.rows.forEach { r -> PairLine(of(r, 0).text, of(r, 1), "") }
        }
        else -> t.rows.forEach { r ->
            Column(Modifier.fillMaxWidth().padding(vertical = 6.dp).semantics(mergeDescendants = true) {}, verticalArrangement = Arrangement.spacedBy(3.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(t.head[0], color = c.muted, fontSize = 11.sp, modifier = Modifier.alignByBaseline())
                    Text(of(r, 0).text, color = if (of(r, 0).tone.isEmpty()) c.bright else c.of(of(r, 0).tone), fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f).alignByBaseline())
                }
                by.beside.chunked(by.perLine).forEach { line -> F13Columns(by.perLine, line) { i -> F13Figure(t.head.getOrNull(i).orEmpty(), of(r, i).text, of(r, i).tone, null) } }
                by.under.filter { of(r, it).text.isNotEmpty() }.forEach { i ->
                    Column {
                        Text(t.head.getOrNull(i).orEmpty(), color = c.muted, fontSize = 11.sp)
                        Text(of(r, i).text, color = c.of(of(r, i).tone), fontSize = 12.sp, lineHeight = 16.sp, style = Tabular)
                    }
                }
            }
            HorizontalDivider(color = c.border)
        }
    }
    if (t.note.isNotEmpty()) Box(Modifier.padding(top = 6.dp)) { CoQuiet(t.note) }
}

@Composable
private fun CardBox(card: SpxCard, day: String): Unit = Inner {
    Column {
        Strong(card.title)
        if (card.tag.isNotEmpty()) CoQuiet(card.tag)
    }
    if (card.badges.isNotEmpty()) Chips(card.badges.map { it.first })
    card.badges.mapNotNull { (_, about) -> about.ifEmpty { null } }.distinct().forEach { CoQuiet(it) }
    if (card.legs.isNotEmpty()) Chips(card.legs)
    Blocks(card.blocks, day, narrow = true)
}

@Composable
private fun Fold(b: SpxBlock.Fold, day: String, narrow: Boolean) {
    var open by rememberSaveable(b.title) { mutableStateOf(false) }
    Text("${if (open) "▾" else "▸"}  ${b.title}", color = LocalRc.current.fg, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.opens(open) { open = !open })
    if (open) Blocks(b.blocks, day, narrow)
}

/** A closed box of another board in the same form (Earnings Radar's formulas and methodology). */
@Composable
internal fun RcFoldPanel(title: String, blocks: List<SpxBlock>) = CoPanel { Fold(SpxBlock.Fold(title, blocks), "", narrow = false) }

/** The step the check stands at is framed. */
@Composable
private fun Step(s: SpxStep) {
    val c = LocalRc.current
    Row(
        Modifier.fillMaxWidth().then(if (s.on) Modifier.border(1.dp, c.accent, RoundedCornerShape(8.dp)).padding(8.dp) else Modifier.padding(horizontal = 8.dp)),
        horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(s.n, color = c.muted, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
        Column(Modifier.weight(1f)) { Strong(s.step); Said(s.reading) }
        RcChip(s.state.text, tone = s.state.tone)
    }
}

@Composable
private fun Odds(o: SpxOdds) = Column(Modifier.semantics(mergeDescendants = true) {}, verticalArrangement = Arrangement.spacedBy(3.dp)) {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth()) {
        Text(o.name.text, color = c.of(o.name.tone), fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
        Text(o.share, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
    }
    Box(Modifier.fillMaxWidth().height(4.dp).clip(RoundedCornerShape(2.dp)).background(c.card2)) {
        Box(Modifier.fillMaxWidth(o.part.coerceIn(0f, 1f)).height(4.dp).background(c.ink(o.name.tone)))
    }
    CoQuiet(o.text)
    if (o.hourly.isNotEmpty()) CoQuiet(o.hourly)
}

/** An expiry's net GEX on the scale of all of them, 0 where the thin line stands; the one that goes next is faint. */
@Composable
private fun ExpiryBar(b: SpxBlock.Expiries, r: SpxExpiry) = Column(Modifier.semantics(mergeDescendants = true) {}, verticalArrangement = Arrangement.spacedBy(3.dp)) {
    val c = LocalRc.current
    val ink = if (r.value < 0) c.neg else c.pos
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        Text(r.name, color = c.fg, fontSize = 12.5.sp, modifier = Modifier.alignByBaseline())
        Text(r.mark, color = c.muted, fontSize = 11.sp, modifier = Modifier.weight(1f).alignByBaseline())
        Text(r.text, color = ink, fontSize = 12.5.sp, style = Tabular, modifier = Modifier.alignByBaseline())
    }
    Canvas(Modifier.fillMaxWidth().height(8.dp)) {
        val (from, to) = b.at(minOf(0.0, r.value)) * size.width to b.at(maxOf(0.0, r.value)) * size.width
        drawRect(ink.copy(alpha = if (r.mark.isEmpty()) 1f else 0.5f), Offset(from, 0f), Size(maxOf(to - from, 1.dp.toPx()), size.height))
        drawLine(c.muted, Offset(b.at(0.0) * size.width, 0f), Offset(b.at(0.0) * size.width, size.height))
    }
}

/** The web holds an expiry in each column; a phone holds one at a time, as the expiry map of Implied Probability does. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun StrikeGrid(g: SpxBlock.Grid, day: String) {
    val c = LocalRc.current
    var at by rememberSaveable(day) { mutableStateOf(0) }
    val i = at.coerceIn(0, (g.columns.size - 1).coerceAtLeast(0))
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        g.columns.forEachIndexed { n, column -> RcToggle(spxColumnName(column), n == i) { at = n } }
    }
    Column {
        g.rows.forEachIndexed { n, row ->
            if (n == g.spotAt) SpotRow(g.spot)
            row.cells.getOrNull(i)?.let { MapRow(row.strike, it.text, if (row.outside) c.muted else if (it.lead) c.bright else c.fg, it) }
        }
        if (g.spotAt >= g.rows.size) SpotRow(g.spot)
        MapRow("All strikes", g.totals.getOrElse(i) { DASH }, c.bright)
    }
}

@Composable
private fun Zone(z: SpxZone) = Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
    val c = LocalRc.current
    Column(Modifier.weight(1f)) {
        Text(z.range, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
        CoQuiet(z.note)
    }
    Text(z.gamma, color = if (z.name.tone == "amber") c.fg else c.of(z.name.tone), fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, style = Tabular)
    RcChip(z.name.text, tone = z.name.tone)
}

// ── the drawings; a label is never scaled ──

internal fun DrawScope.word(ink: TextMeasurer, text: String, x: Float, y: Float, color: Color, end: Boolean = false, middle: Boolean = false, bold: Boolean = false) {
    val said = ink.measure(text, TextStyle(color = color, fontSize = 10.5.sp, fontWeight = if (bold) FontWeight.SemiBold else FontWeight.Normal, fontFamily = Tabular.fontFamily, fontFeatureSettings = "tnum"))
    val left = x - if (end) said.size.width.toFloat() else if (middle) said.size.width / 2f else 0f
    drawText(said, topLeft = Offset(left.coerceIn(0f, maxOf(0f, size.width - said.size.width)), y - said.size.height / 2f))
}

/** v1's own bars; a press says a bar's strike and gamma, which v1 shows under the pointer. */
@Composable
private fun WeekMap(b: SpxBlock.Week) = Column {
    val c = LocalRc.current
    val ink = rememberTextMeasurer(cacheSize = 64)
    var pressed by remember(b) { mutableStateOf<Int?>(null) }
    Canvas(
        Modifier.fillMaxWidth().height(b.h.dp).semantics {
            contentDescription = b.label
            pressed?.let { stateDescription = b.bars[it].title }
        }.pointerInput(b) {
            detectTapGestures { at -> pressed = nearest(b.bars.map { ((it.x + it.w / 2) * size.width / b.w).toFloat() }, at.x).takeIf { it != pressed } }
        },
    ) {
        fun x(v: Double) = (v * size.width / b.w).toFloat()
        fun y(v: Double) = v.toFloat().dp.toPx()
        b.grid.forEach { (at, label) ->
            drawLine(c.grid, Offset(x(b.left), y(at)), Offset(x(b.right), y(at)), 1.dp.toPx())
            word(ink, label, x(b.left) - 4.dp.toPx(), y(at), c.muted, end = true)
        }
        b.bars.forEachIndexed { i, r -> drawRect(c.ink(r.tone).copy(alpha = if (pressed == null || pressed == i) 1f else 0.45f), Offset(x(r.x), y(r.y)), Size(x(r.w), y(r.h))) }
        b.ticks.forEach { (at, label) -> word(ink, label, x(at), y(b.h) - 8.dp.toPx(), c.muted, middle = true) }
        // Two labels that would meet stand on two rows, as v1's do.
        b.spot?.let { (at, label) ->
            drawLine(c.data1, Offset(x(at), y(b.top)), Offset(x(at), y(b.bottom)), 1.5.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(4.dp.toPx(), 3.dp.toPx())))
            word(ink, label, x(at) - 4.dp.toPx(), 8.dp.toPx(), c.data1, end = true)
        }
        b.flip?.let { (at, label) ->
            drawLine(c.data2, Offset(x(at), y(b.top)), Offset(x(at), y(b.bottom)), 1.5.dp.toPx())
            word(ink, label, x(at) + 4.dp.toPx(), 23.dp.toPx(), c.data2)
        }
    }
    CoQuiet(pressed?.let { b.bars[it].title } ?: "Press a bar for its strike and net gamma.", if (pressed == null) c.muted else c.bright)
}

private const val MAP_HEIGHT = 380
/** How many of the last sessions a level's line covers. */
private const val LINES = 6
private fun strength(z: SpxBlock.Map.Zone) = if (z.back != null) 0.16f else if ("flip" in z.name) 0.08f else 0.2f
private fun isFlip(l: SpxLevel) = l.label.startsWith("Gamma Flip (all")

/** The closes with the option levels: a level's value stands at the right edge, its name in the list under the drawing. */
@Composable
private fun LevelMap(m: SpxBlock.Map) = Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
    val c = LocalRc.current
    val ink = rememberTextMeasurer(cacheSize = 64)
    val drawn = remember(m) { m.closes.mapIndexedNotNull { i, v -> v?.let { i to it } } }
    var pressed by remember(m) { mutableStateOf<Int?>(null) }
    val close = pressed?.let { at -> drawn.firstOrNull { it.first == at } } ?: drawn.lastOrNull()
    m.lines.firstOrNull()?.let { CoQuiet(it) }
    BoxWithConstraints(Modifier.fillMaxWidth()) {
        val (x0, x1) = 40f to maxWidth.value - 54f
        fun x(i: Int) = x0 + 4 + (x1 - x0 - 8) * i / maxOf(1, m.dates.size - 1)
        fun y(v: Double) = (8 + (m.high - v) / (m.high - m.low) * (MAP_HEIGHT - 28)).toFloat()
        Canvas(
            Modifier.fillMaxWidth().height(MAP_HEIGHT.dp).semantics { contentDescription = "${m.title}: ${m.levels.joinToString(transform = ::spxLevel)}" }
                .pointerInput(m, x1) { detectTapGestures { at -> pressed = nearest(drawn.map { x(it.first).dp.toPx() }, at.x)?.let { drawn[it].first }.takeIf { it != pressed } } },
        ) {
            fun at(x: Float, y: Float) = Offset(x.dp.toPx(), y.dp.toPx())
            m.zones.forEach { z ->
                val from = if (z.back == null) x0 else x(maxOf(0, m.dates.size - z.back))
                drawRect(c.ink(z.tone).copy(alpha = strength(z)), at(from, y(z.high)), Size((x1 - from).dp.toPx(), (y(z.low) - y(z.high)).coerceAtLeast(0f).dp.toPx()))
            }
            spxRound(m.low, m.high).forEach { v ->
                drawLine(c.grid, at(x0, y(v)), at(x1, y(v)), 1.dp.toPx())
                word(ink, fixed(v, 0, grouped = true), (x0 - 4).dp.toPx(), y(v).dp.toPx(), c.muted, end = true)
            }
            listOf(0, m.dates.size / 2, m.dates.size - 1).distinct().filter { it in m.dates.indices }.forEach { i -> word(ink, plainDays(m.dates[i]).dropLast(5), x(i).dp.toPx(), (MAP_HEIGHT - 7).dp.toPx(), c.muted, middle = true) }
            drawn.zipWithNext().forEach { (a, b) -> drawLine(c.data1, at(x(a.first), y(a.second)), at(x(b.first), y(b.second)), 1.6.dp.toPx()) }
            drawn.forEach { (i, v) -> drawCircle(c.data1, (if (i == pressed) 4.5f else 2.5f).dp.toPx(), at(x(i), y(v))) }
            val names = spxSpread(m.levels.map { y(it.value).toDouble() }, 13.0, 8.0, MAP_HEIGHT - 20.0)
            m.levels.forEachIndexed { i, l ->
                val (tone, wide) = if (isFlip(l)) c.data2 to 2f else c.muted to 1.2f
                drawLine(tone, at(x(maxOf(0, m.dates.size - LINES)), y(l.value)), at(x1, y(l.value)), wide.dp.toPx(), pathEffect = if (isFlip(l)) null else PathEffect.dashPathEffect(floatArrayOf(5.dp.toPx(), 4.dp.toPx())))
                drawLine(tone, at(x1, y(l.value)), at(x1 + 10, names[i].toFloat()), 1.dp.toPx())
                word(ink, fixed(l.value, 0, grouped = true), (x1 + 13).dp.toPx(), names[i].toFloat().dp.toPx(), c.bright, bold = true)
            }
        }
    }
    Swatches(
        listOf(Triple("SPX close" + (close?.let { " ${plainDays(m.dates.getOrElse(it.first) { "" }).dropLast(5)}: ${fixed(it.second, 2, grouped = true)}" } ?: ""), c.data1, 1f)) +
            m.zones.map { Triple("${it.name}: ${it.said}", c.ink(it.tone), strength(it) * 3) },
    )
    Column { m.levels.sortedByDescending { it.value }.forEach { PairLine(it.label, SpxText(fixed(it.value, 0, grouped = true)), "") } }
    m.lines.getOrNull(1)?.let { CoQuiet(it) }
}

/** A line a strike, the highest first, with every bar's value, which v1 shows under the pointer. */
@Composable
private fun Tornado(t: SpxBlock.Tornado) = Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
    val c = LocalRc.current
    var all by rememberSaveable(t.title) { mutableStateOf(false) }
    var fit by rememberSaveable(t.title) { mutableStateOf(false) }
    val bars = remember(t, all) { spxBars(t, all) }
    val scale = spxScale(t, bars, fit)
    CoQuiet(t.title)
    RcSegmented(listOf("fixed" to "Fixed", "fit" to "Fit"), if (fit) "fit" else "fixed", Modifier) { fit = it == "fit" }
    Column {
        bars.forEach { b ->
            when (b) {
                is SpxBar.Mark -> Text(b.text, color = c.accent, fontSize = 11.sp, style = Tabular, modifier = Modifier.padding(top = 4.dp))
                is SpxBar.Strike -> Row(Modifier.fillMaxWidth().height(20.dp).semantics(mergeDescendants = true) {}, verticalAlignment = Alignment.CenterVertically) {
                    Text(spxAt(t, b.strike), color = c.muted, fontSize = 12.sp, style = Tabular, textAlign = TextAlign.End, modifier = Modifier.width(if (t.unit == null) 42.dp else 50.dp))
                    Canvas(Modifier.weight(1f).padding(horizontal = 8.dp).height(12.dp)) {
                        val (middle, share) = size.width / 2 to (b.value / scale).toFloat()
                        val long = middle * abs(share).coerceAtMost(1f)
                        drawRect(if (b.value < 0) c.neg else c.pos, Offset(if (b.value < 0) middle - long else middle, 0f), Size(long, size.height))
                        // A bar cut at the scale's end has a gap before its tip.
                        if (abs(share) > 1.001f) (if (b.value < 0) 5.dp.toPx() else size.width - 7.dp.toPx()).let { drawRect(c.card, Offset(it, 0f), Size(2.dp.toPx(), size.height)) }
                        drawLine(c.muted, Offset(middle, 0f), Offset(middle, size.height), 1.dp.toPx())
                    }
                    Text(b.text, color = if (b.value < 0) c.neg else c.pos, fontSize = 12.sp, style = Tabular, textAlign = TextAlign.End, modifier = Modifier.width(64.letters))
                }
            }
        }
    }
    spxOutside(t, bars).takeIf { it.isNotEmpty() }?.let { CoQuiet("Outside these strikes: ${spxSaid(t, it)}") }
    if (t.strikes.size > SPX_NEAREST) RcButton(if (all) "Show the $SPX_NEAREST nearest ${if (t.unit == null) "spot" else "the close"}" else "Show all ${t.strikes.size} strikes", { all = !all })
    val what = if (t.unit == null) "Net GEX by strike, in notional, for the strikes within 12% of spot."
        else "Net gamma exposure by strike, in ${t.unit}, for the strikes within 12% of the close: green where calls outweigh puts, red where puts outweigh calls."
    CoQuiet("$what Fixed cuts the scale near the 95th percentile: a bar with a gap before its tip runs past it. Fit takes the longest bar shown.")
}
