package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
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
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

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
        Modifier.fillMaxWidth().height(48.dp).background(c.sidebar).padding(horizontal = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text("RevenueChaser", color = c.bright, fontWeight = FontWeight.SemiBold, fontSize = 16.sp)
        Spacer(Modifier.width(8.dp))
        Box(Modifier.size(8.dp).clip(CircleShape).background(fresh))
        Spacer(Modifier.weight(1f))
        Box(
            Modifier.size(28.dp).clip(RoundedCornerShape(6.dp)).clickable(onClick = onSearch),
            contentAlignment = Alignment.Center,
        ) { V1Icon(ICON_SEARCH, c.fg, 16.dp) }
        Box(contentAlignment = Alignment.Center) {
            Box(
                Modifier.size(28.dp).clip(RoundedCornerShape(6.dp)).clickable { menu = true },
                contentAlignment = Alignment.Center,
            ) { Text("⋮", color = c.fg, fontSize = 18.sp) }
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

/** The 36 dp screen title strip under the top bar: name · state · count badge · spacer · refresh. */
@Composable
fun RcScreenToolbar(
    name: String,
    state: String?,
    count: Int?,
    refreshLabel: String?,
    onRefresh: (() -> Unit)?,
) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().background(c.bg)) {
        Row(
            Modifier.fillMaxWidth().height(36.dp).padding(horizontal = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(name, color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
            if (state != null) {
                Spacer(Modifier.width(8.dp))
                Text(state, color = c.muted, fontSize = 12.5.sp, maxLines = 1)
            }
            if (count != null) {
                Spacer(Modifier.width(8.dp))
                Box(Modifier.clip(RoundedCornerShape(999.dp)).background(c.accentSoft).padding(horizontal = 8.dp, vertical = 2.dp)) {
                    Text("$count", color = c.accent, fontSize = 11.sp, style = Tabular)
                }
            }
            Spacer(Modifier.weight(1f))
            if (refreshLabel != null) {
                RcButton(refreshLabel, onRefresh ?: {}, enabled = onRefresh != null)
            }
        }
        HorizontalDivider(color = c.border)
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

/** Search over boards and tickers: a 28 dp field, board rows, then up to 30 ticker rows. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun RcCommandSheet(
    boards: List<BoardRef>,
    tickers: List<String>,
    onBoard: (String) -> Unit,
    onTicker: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    val c = LocalRc.current
    var query by remember { mutableStateOf("") }
    val q = query.trim()
    val matchedBoards = boards.filter { q.isEmpty() || it.name.contains(q, true) || it.key.contains(q, true) }
    val matchedTickers = if (q.isEmpty()) emptyList() else tickers.filter { it.contains(q, true) }.take(30)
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
                    textStyle = TextStyle(color = c.fg, fontSize = 12.5.sp),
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
                        Modifier.fillMaxWidth().height(36.dp).clickable { onTicker(t) },
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        SymbolTile(t)
                        Text(t, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
                    }
                }
            }
        }
    }
}

/** The 56 dp contract bottom bar: equal slots, group labels open their board menu on tap only. */
@Composable
fun RcBottomBar(
    dests: List<Dest>,
    selected: Int,
    current: Map<String, String>,
    onSelect: (Int) -> Unit,
    onBoard: (Int, String) -> Unit,
) {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth().height(56.dp).background(c.sidebar)) {
        dests.forEachIndexed { i, dest ->
            val tint = if (i == selected) c.accent else c.muted
            var open by remember { mutableStateOf(false) }
            Box(Modifier.weight(1f).fillMaxSize(), contentAlignment = Alignment.Center) {
                Column(
                    Modifier.fillMaxSize().clickable {
                        onSelect(i)
                        if (dest is Dest.Group) open = true
                    },
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.Center,
                ) {
                    Box(Modifier.size(16.dp), contentAlignment = Alignment.Center) {
                        V1Icon(dest.icon, tint, 16.dp)
                    }
                    Spacer(Modifier.height(2.dp))
                    Text(
                        if (dest is Dest.Group) "${dest.label} ▴" else dest.label,
                        color = tint, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                    )
                }
                if (dest is Dest.Group) {
                    DropdownMenu(expanded = open, onDismissRequest = { open = false }, containerColor = c.card) {
                        dest.boards.forEach { b ->
                            val on = current[dest.label] == b.key
                            DropdownMenuItem(
                                text = {
                                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                        V1Icon(b.icon, if (on) c.accent else c.fg, 16.dp)
                                        Text(b.name, color = if (on) c.accent else c.fg, fontSize = 13.sp)
                                    }
                                },
                                onClick = { open = false; onBoard(i, b.key) },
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
        RcTopBar(c.pos, "Light", onSearch = {}, onTheme = {}, onAbout = {})
        RcScreenToolbar("Watch lists", state = null, count = null, refreshLabel = null, onRefresh = null)
        Box(Modifier.weight(1f))
        RcStatusLine("Door · checked just now")
        RcBottomBar(
            DESTS, selected = 1,
            current = mapOf("Screeners" to "module_fundamentals", "More" to "module_value_chain"),
            onSelect = {}, onBoard = { _, _ -> },
        )
    }
}
