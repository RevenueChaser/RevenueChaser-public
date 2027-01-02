package com.revenuechaser.v2.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.ui.layout.layout
import androidx.compose.ui.unit.Constraints
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.collapse
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.expand
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.PopupProperties
import com.revenuechaser.v2.repo.TickerName
import com.revenuechaser.v2.repo.JobRow

private const val ICON_SEARCH = "M11 18a7 7 0 1 0 0-14a7 7 0 1 0 0 14M20 20l-4-4"

/** The app's 48 dp top bar (contract §6): mark · freshness dot · search · overflow menu. */
@Composable
fun RcTopBar(
    fresh: Color,
    themeLabel: String,
    onSearch: () -> Unit,
    onTheme: () -> Unit,
    onAbout: () -> Unit,
) {
    val c = LocalRc.current
    var menu by remember { mutableStateOf(false) }
    Row(
        Modifier.fillMaxWidth().height(48.dp).background(c.shell).padding(horizontal = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text("RevenueChaser", color = c.shellFg, fontWeight = FontWeight.SemiBold, fontSize = 16.sp)
        Spacer(Modifier.width(8.dp))
        Box(Modifier.size(8.dp).clip(CircleShape).background(fresh))
        Spacer(Modifier.weight(1f))
        Box(
            Modifier.size(28.dp).clip(RoundedCornerShape(6.dp)).clickable(onClick = onSearch),
            contentAlignment = Alignment.Center,
        ) { V1Icon(ICON_SEARCH, c.shellFg, 16.dp) }
        Box(contentAlignment = Alignment.Center) {
            Box(
                Modifier.size(28.dp).clip(RoundedCornerShape(6.dp)).clickable { menu = true },
                contentAlignment = Alignment.Center,
            ) { Text("⋮", color = c.shellFg, fontSize = 18.sp) }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }, containerColor = c.card) {
                DropdownMenuItem(
                    text = { Text("Theme: $themeLabel", color = c.fg, fontSize = 13.sp) },
                    onClick = { menu = false; onTheme() },
                )
                DropdownMenuItem(
                    text = { Text("About the app", color = c.fg, fontSize = 13.sp) },
                    onClick = { menu = false; onAbout() },
                )
            }
        }
    }
}

/** The 36 dp screen title strip under the top bar: name · state · count badge · spacer · actions.
 *  Same action order as the contract (§6): LAYOUTS · REFRESH · SAVE · RESET; the tail folds into "⋯" on a narrow
 *  screen, and a screen whose saved views cannot be read keeps the controls greyed with the reason below. */
@Composable
fun RcScreenToolbar(
    name: String,
    state: String?,
    count: Int?,
    refreshLabel: String?,
    onRefresh: (() -> Unit)?,
    views: ViewsUi? = null,
) {
    val c = LocalRc.current
    var layoutsOpen by remember { mutableStateOf(false) }
    var moreOpen by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().background(c.bg)) {
        BoxWithConstraints(Modifier.fillMaxWidth()) {
            val wide = maxWidth >= 420.dp
            val off = views == null || views.down != null
            Row(
                Modifier.fillMaxWidth().height(36.dp).padding(horizontal = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                // One group takes all the room the buttons leave, so the buttons end at the edge of the page.
                Row(Modifier.weight(1f), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(name, color = c.bright, fontSize = 16.sp, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    // The name comes first: the state had its room before it, and "Financials" read "F..." (31 Dec 2026).
                    if (state != null) {
                        Text(state, color = c.muted, fontSize = 12.5.sp, maxLines = 1, modifier = Modifier.weight(1f, fill = false).wholeOrNot())
                    }
                    if (count != null) {
                        Box(Modifier.clip(RoundedCornerShape(999.dp)).background(c.accentSoft).padding(horizontal = 8.dp, vertical = 2.dp)) {
                            Text(coWhole(count), color = c.accent, fontSize = 11.sp, style = Tabular)
                        }
                    }
                }
                if (views != null) {
                    if (wide) {
                        Box {
                            RcButton("LAYOUTS", { layoutsOpen = true }, enabled = !off)
                            if (layoutsOpen && !off) {
                                DropdownMenu(expanded = true, onDismissRequest = { layoutsOpen = false }, containerColor = c.card) {
                                    ViewsMenuItems(views) { layoutsOpen = false }
                                }
                            }
                        }
                    }
                    if (refreshLabel != null) {
                        RcButton(refreshLabel, onRefresh ?: {}, enabled = onRefresh != null)
                    }
                    if (wide) {
                        RcButton("SAVE", { views.onSaveOpen() }, enabled = !off)
                        RcButton("RESET", { views.onPick(com.revenuechaser.v2.repo.DEFAULT_VIEW) }, enabled = !off)
                    } else {
                        Box {
                            RcButton("⋯", { moreOpen = true }, enabled = !off)
                            if (moreOpen && !off) {
                                DropdownMenu(expanded = true, onDismissRequest = { moreOpen = false }, containerColor = c.card) {
                                    ViewsMenuItems(views) { moreOpen = false }
                                    DropdownMenuItem(
                                        text = { Text("SAVE", color = c.fg, fontSize = 13.sp) },
                                        onClick = { moreOpen = false; views.onSaveOpen() },
                                    )
                                    DropdownMenuItem(
                                        text = { Text("RESET", color = c.fg, fontSize = 13.sp) },
                                        onClick = { moreOpen = false; views.onPick(com.revenuechaser.v2.repo.DEFAULT_VIEW) },
                                    )
                                }
                            }
                        }
                    }
                } else if (refreshLabel != null) {
                    RcButton(refreshLabel, onRefresh ?: {}, enabled = onRefresh != null)
                }
            }
            if (views != null && views.down != null) {
                Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp).padding(bottom = 4.dp)) {
                    Text(
                        "Saved views are not reachable: ${views.down}",
                        color = c.muted, fontSize = 11.sp, maxLines = 2, overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }
        HorizontalDivider(color = c.border)
    }
    if (views != null) ViewsDialogs(views)
}

/** Drawn whole, or not at all where it does not fit: half a date says nothing, and the line at the foot has the data's day. */
private fun Modifier.wholeOrNot() = layout { it, room ->
    val whole = it.measure(room.copy(minWidth = 0, maxWidth = Constraints.Infinity))
    if (whole.width > room.maxWidth) layout(0, 0) {} else layout(whole.width, whole.height) { whole.placeRelative(0, 0) }
}

/** The LAYOUTS list: Default plus each saved view, active in accent, each saved one with a "×" delete ask. */
@Composable
private fun ViewsMenuItems(v: ViewsUi, onPicked: () -> Unit) {
    val c = LocalRc.current
    DropdownMenuItem(
        text = { Text("Default", color = if (v.active == com.revenuechaser.v2.repo.DEFAULT_VIEW) c.accent else c.fg, fontSize = 13.sp) },
        onClick = { onPicked(); v.onPick(com.revenuechaser.v2.repo.DEFAULT_VIEW) },
    )
    if (v.views.isEmpty()) {
        DropdownMenuItem(
            text = { Text("No saved views yet", color = c.muted, fontSize = 12.5.sp) },
            onClick = {},
            enabled = false,
        )
    }
    v.views.keys.sorted().forEach { name ->
        DropdownMenuItem(
            text = {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        name,
                        color = if (v.active == name) c.accent else c.fg, fontSize = 13.sp,
                        maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f),
                    )
                    Text(
                        "×", color = c.muted, fontSize = 16.sp,
                        modifier = Modifier.clickable { onPicked(); v.onRemoveAsk(name) }.padding(horizontal = 6.dp),
                    )
                }
            },
            onClick = { onPicked(); v.onPick(name) },
        )
    }
}

/** The 36 dp status line above the bottom bar: one muted sentence, never wrapped. */
@Composable
fun RcStatusLine(text: String) {
    val c = LocalRc.current
    Row(
        Modifier.fillMaxWidth().height(36.dp).background(c.bg)
            .drawBehind { drawLine(c.border, Offset(0f, 0f), Offset(size.width, 0f), 1.dp.toPx()) }
            .padding(horizontal = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(text, color = c.muted, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

private const val FOUND = 30
/** The names a typed text means: the ticker itself first, then tickers that begin with it, then names that hold it. When
 * nothing is found, what has a ticker's form is offered all the same, and its page says whether it is known. */
fun commandTickers(query: String, names: List<TickerName>): List<TickerName> {
    if (query.isEmpty()) return emptyList()
    val (begin, rest) = names.filter { it.ticker.contains(query, true) || it.name.contains(query, true) }.partition { it.ticker.startsWith(query, true) }
    val found = (begin.sortedBy { it.ticker.length } + rest).take(FOUND)
    val typed = newsTicker(query)
    return if (typed == null || found.isNotEmpty()) found else listOf(TickerName(typed, ""))
}

/** Search over boards and tickers: a 28 dp field, board rows, then up to 30 ticker rows. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun RcCommandSheet(
    boards: List<BoardRef>,
    /** Every known name; empty until it is read: a typed ticker opens all the same. */
    names: List<TickerName>,
    onBoard: (String) -> Unit,
    onTicker: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    val c = LocalRc.current
    var query by remember { mutableStateOf("") }
    val q = query.trim()
    val matchedBoards = boards.filter { q.isEmpty() || it.name.contains(q, true) || it.key.contains(q, true) }
    val matchedTickers = remember(q, names) { commandTickers(q, names) }
    ModalBottomSheet(onDismissRequest = onDismiss, containerColor = c.card) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp).padding(bottom = 16.dp)) {
            Box(
                Modifier.fillMaxWidth().height(28.dp).clip(RoundedCornerShape(6.dp))
                    .border(1.dp, c.inputBorder, RoundedCornerShape(6.dp)).background(c.inputBg)
                    .padding(horizontal = 8.dp),
                contentAlignment = Alignment.CenterStart,
            ) {
                BasicTextField(
                    value = query,
                    onValueChange = { query = it },
                    singleLine = true,
                    textStyle = TextStyle(color = c.fg, fontSize = 12.5.sp, fontFamily = Inter),
                    cursorBrush = SolidColor(c.accent),
                    modifier = Modifier.fillMaxWidth(),
                    decorationBox = { inner ->
                        if (query.isEmpty()) Text("Board or ticker", color = c.muted, fontSize = 12.5.sp)
                        inner()
                    },
                )
            }
            Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(top = 4.dp)) {
                matchedBoards.forEach { b ->
                    Row(
                        Modifier.fillMaxWidth().height(36.dp).clickable { onBoard(b.key) },
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        V1Icon(b.icon, c.fg, 16.dp)
                        Text(b.name, color = c.fg, fontSize = 13.sp, maxLines = 1)
                    }
                }
                matchedTickers.forEach { t ->
                    Row(
                        Modifier.fillMaxWidth().height(36.dp).clickable { onTicker(t.ticker) },
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        RcSymbolTile(t.ticker)
                        Text(t.ticker, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
                        Text(t.name, color = c.muted, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                }
            }
        }
    }
}

/** Which main menu of the bottom bar is open, by its label; null for none. */
class BarMenu { var open by mutableStateOf<String?>(null) }

/** Over everything but the bar while a main menu is open: the first touch closes the menu and goes no further. */
@Composable
fun RcBarScrim(menu: BarMenu) {
    if (menu.open == null) return
    Box(
        Modifier.fillMaxSize().navigationBarsPadding().padding(bottom = 56.dp)
            .pointerInput(menu) { awaitEachGesture { awaitFirstDown().consume(); menu.open = null } }
            .semantics { contentDescription = "Close the menu"; onClick { menu.open = null; true } },
    )
}

/** The 56 dp bottom bar (contract §5.2): the main menus alone; a tap on one opens its boards upward, over the page. */
@Composable
fun RcBottomBar(
    groups: List<BarGroup>,
    selected: String,
    onBoard: (String) -> Unit,
    jobs: List<JobRow> = emptyList(),
    menu: BarMenu = remember { BarMenu() },
) {
    val c = LocalRc.current
    // Entered when a menu opens, so it is asked before the screens' own Back.
    if (menu.open != null) BackHandler { menu.open = null }
    // The board can change without the menu, by a notification: no menu stays open over the new one.
    LaunchedEffect(selected) { menu.open = null }
    // Above Android's own gesture strip, where a sideways swipe changes the app.
    BoxWithConstraints(Modifier.fillMaxWidth().background(c.shell).navigationBarsPadding().height(56.dp)) {
        // The six fit side by side at 411 dp; on a narrower screen or with a large system font the row scrolls.
        Row(
            Modifier.horizontalScroll(rememberScrollState()).widthIn(min = maxWidth).fillMaxHeight().padding(horizontal = 4.dp).selectableGroup(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            groups.forEach { g ->
                val on = g.boards.any { it.key == selected }
                val tint = if (on) c.onAccent else c.shellMuted
                Box {
                    Column(
                        Modifier.fillMaxHeight().widthIn(min = 48.dp).clip(RoundedCornerShape(6.dp)).background(if (on) c.shellOn else Color.Transparent)
                            .selectable(selected = on, role = Role.DropdownList) { menu.open = g.label.takeIf { it != menu.open } }
                            // TalkBack says expanded or collapsed by which of the two there is.
                            .semantics { if (menu.open == g.label) collapse { menu.open = null; true } else expand { menu.open = g.label; true } }.padding(horizontal = 4.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(4.dp, Alignment.CenterVertically),
                    ) {
                        Box(Modifier.size(16.dp), contentAlignment = Alignment.Center) {
                            V1Icon(g.icon, tint, 16.dp)
                            // A job writes one of the menu's boards; the menu says which.
                            jobs.firstOrNull { job -> g.boards.any { it.key in job.produces } }?.let { job ->
                                Box(Modifier.align(Alignment.TopEnd).size(8.dp).clip(CircleShape).background(c.shellAmber).border(1.dp, c.shell, CircleShape).semantics { contentDescription = jobWord(job) })
                            }
                        }
                        Text(g.label, color = tint, fontSize = 11.sp, maxLines = 1)
                    }
                    // Not focusable: a focusable menu takes the next tap for itself, and another main menu needed two.
                    DropdownMenu(
                        expanded = menu.open == g.label,
                        onDismissRequest = { menu.open = null },
                        properties = PopupProperties(focusable = false, dismissOnClickOutside = false),
                        containerColor = c.card,
                    ) {
                        g.boards.forEach { b ->
                            val shown = b.key == selected
                            val ink = if (shown) c.accent else c.fg
                            DropdownMenuItem(
                                text = {
                                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                        V1Icon(b.icon, ink, 16.dp)
                                        Text(b.name, color = ink, fontSize = 13.sp, maxLines = 1)
                                        jobs.firstOrNull { b.key in it.produces }?.let { Text(jobWord(it), color = c.amber, fontSize = 11.sp, maxLines = 1) }
                                    }
                                },
                                onClick = { menu.open = null; onBoard(b.key) },
                                modifier = Modifier.background(if (shown) c.accentSoft else Color.Transparent).semantics { this.selected = shown },
                            )
                        }
                    }
                }
            }
        }
    }
}

/** Static frame for the `frameWatchLists` Roborazzi shot (top bar + toolbar + status line + bottom bar). */
@Composable
fun PreviewFrame() {
    val c = LocalRc.current
    Column(Modifier.fillMaxSize().background(c.bg)) {
        RcTopBar(c.shellPos, "Light", onSearch = {}, onTheme = {}, onAbout = {})
        RcScreenToolbar("Watch lists", state = null, count = null, refreshLabel = null, onRefresh = null)
        Box(Modifier.weight(1f))
        RcStatusLine("Door · checked just now")
        RcBottomBar(BAR_GROUPS, selected = "module_watchlists", onBoard = {})
    }
}
