package com.revenuechaser.v2.ui

import android.content.Intent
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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.heldRow
import com.revenuechaser.v2.repo.liveChgp
import com.revenuechaser.v2.repo.sessionDay
import com.revenuechaser.v2.repo.FIRST_LIST
import com.revenuechaser.v2.repo.Feed
import com.revenuechaser.v2.repo.Payload
import com.revenuechaser.v2.repo.QuoteHub
import com.revenuechaser.v2.repo.Section
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.repo.TAILNET_OFF
import com.revenuechaser.v2.repo.TAILNET_SAID
import com.revenuechaser.v2.repo.V1Col
import com.revenuechaser.v2.repo.WatchBoard
import com.revenuechaser.v2.repo.cellText
import com.revenuechaser.v2.repo.toneOf
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.time.DayOfWeek
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

data class WatchList(val id: String, val name: String, val tickers: List<String>)

/** The dashboard's `/api/watchlists` through the door's read proxy (v2/door/proxy.py, a Read route). */
fun parseWatchLists(body: ByteArray): List<WatchList>? = runCatching {
    json.parseToJsonElement(body.decodeToString()).jsonObject["lists"]!!.jsonArray.map { e ->
        val o = e.jsonObject
        WatchList(
            o["id"]!!.jsonPrimitive.content,
            o["name"]?.jsonPrimitive?.contentOrNull ?: o["id"]!!.jsonPrimitive.content,
            o["tickers"]?.jsonArray?.map { it.jsonPrimitive.content } ?: emptyList(),
        )
    }
}.getOrNull()

/** v1's `prompt()` and `confirm()`, in v2's dialog: one line of text, or nothing on Cancel. */
private data class Ask(
    val title: String,
    val value: String = "",
    val question: String? = null,
    val empty: Boolean = false,
    val done: (String) -> Unit,
)

internal fun mergedRow(r: JsonObject, values: Map<String, JsonObject>): JsonObject {
    val sym = r.str("sym") ?: ""
    val t = r.str("t") ?: ""
    val v = values[sym] ?: values[t] ?: return r
    return JsonObject(r + v)
}

/** A press body: strings become JSON strings, JSON stays as it is. */
private fun bodyOf(vararg pairs: Pair<String, Any>): String =
    JsonObject(pairs.associate { (k, v) -> k to (v as? JsonElement ?: JsonPrimitive(v.toString())) }).toString()

private fun orderJson(order: List<String>): JsonArray = JsonArray(order.map { JsonPrimitive(it) })

private fun amsterdamTime(ms: Long): String =
    Instant.ofEpochMilli(ms).atZone(ZoneId.of("Europe/Amsterdam")).format(DateTimeFormatter.ofPattern("HH:mm"))

private fun feedText(feed: Feed, reached: Boolean, open: Boolean, lastMs: Long?, nowMs: Long, notLive: String?): Pair<String, Int> {
    if (!reached) return "Connecting to the live feed" to 0
    if (feed.state == TAILNET_OFF) return TAILNET_SAID to -1
    if (feed.state == "down") {
        val since = feed.since.toDoubleOrNull()?.toLong() ?: 0L
        val text = if (since > 0) "Feed down since ${amsterdamTime(since * 1000)}"
        else "Feed down" + if (feed.lastError.isNotEmpty()) " · ${feed.lastError}" else ""
        return text to -1
    }
    if (feed.state == "stale") return "Feed stale · the ingest stopped answering" to -1
    if (!open) return (if (lastMs == null) "Market closed" else "Market closed · last quote ${stamp(lastMs, nowMs)}") to 0
    if (!notLive.isNullOrEmpty()) return "Not live: $notLive" to -1
    return "Live · ${feed.linesUsed.ifEmpty { "0" }} lines" to 1
}

@Composable
internal fun RcInput(value: String, placeholder: String, onChange: (String) -> Unit, modifier: Modifier = Modifier, onDone: (() -> Unit)? = null) {
    val c = LocalRc.current
    BasicTextField(
        value, onChange, singleLine = true,
        textStyle = TextStyle(color = c.fg, fontSize = 12.5.sp, fontFamily = Inter),
        cursorBrush = SolidColor(c.accent),
        keyboardOptions = if (onDone == null) KeyboardOptions.Default else KeyboardOptions(capitalization = KeyboardCapitalization.Characters, autoCorrectEnabled = false, imeAction = ImeAction.Go),
        keyboardActions = KeyboardActions(onGo = { onDone?.invoke() }),
        modifier = modifier.height(28.dp).semantics { contentDescription = placeholder },
        decorationBox = { inner ->
            Box(
                Modifier.fillMaxWidth().height(28.dp).clip(RoundedCornerShape(6.dp)).border(1.dp, c.inputBorder, RoundedCornerShape(6.dp))
                    .background(c.inputBg).padding(horizontal = 8.dp),
                contentAlignment = Alignment.CenterStart,
            ) {
                if (value.isEmpty()) Text(placeholder, color = c.muted, fontSize = 12.5.sp, maxLines = 1)
                inner()
            }
        },
    )
}

@Composable
private fun AskDialog(ask: Ask, onClose: () -> Unit) {
    val c = LocalRc.current
    var text by remember(ask) { mutableStateOf(ask.value) }
    AlertDialog(
        onDismissRequest = onClose,
        containerColor = c.card,
        title = { Text(ask.title, color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold) },
        text = {
            if (ask.question != null) {
                Text(ask.question, color = c.fg, fontSize = 12.5.sp)
            } else {
                RcInput(text, ask.title, { text = it }, Modifier.fillMaxWidth())
            }
        },
        confirmButton = {
            TextButton(onClick = {
                onClose()
                val trimmed = text.trim()
                if (ask.question != null || trimmed.isNotEmpty() || ask.empty) ask.done(trimmed)
            }) { Text("OK", color = c.accent, fontSize = 12.5.sp) }
        },
        dismissButton = {
            TextButton(onClick = onClose) { Text("Cancel", color = c.fg, fontSize = 12.5.sp) }
        },
    )
}

/** `watchlist-sheet` (contract §9.1): the lists a ticker can sit on, a tick where it does, and `+ New list`. */
@Composable
fun RcWatchListSheet(
    ticker: String,
    lists: List<WatchList>,
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit,
    onClose: () -> Unit,
) {
    val c = LocalRc.current
    var overrides by remember(ticker, lists) {
        mutableStateOf(lists.associate { it.id to it.tickers.toSet() })
    }
    var refused by remember(ticker) { mutableStateOf(false) }
    var asked by remember(ticker) { mutableStateOf(false) }
    LaunchedEffect(ticker, lists) {
        overrides = lists.associate { it.id to it.tickers.toSet() }
    }
    Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp).padding(bottom = 16.dp)) {
        val way = LocalCompany.current
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(ticker, color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
            way.open?.takeIf { !way.up }?.let { open -> RcButton("Ticker page", { onClose(); open(ticker) }) }
        }
        Spacer(Modifier.height(4.dp))
        lists.forEach { l ->
            val holds = overrides[l.id]?.contains(ticker) == true
            Row(
                Modifier.fillMaxWidth().height(36.dp).clickable {
                    val on = !holds
                    onTick(l.id, ticker, on) { res ->
                        res.onSuccess { now ->
                            overrides = overrides + (l.id to ((overrides[l.id] ?: emptySet()).let { set ->
                                if (now) set + ticker else set - ticker
                            }))
                        }
                        res.onFailure { refused = true }
                    }
                },
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(if (holds) "✓" else "", color = c.accent, fontSize = 12.5.sp, style = Tabular, modifier = Modifier.width(20.dp))
                Text(l.name, color = c.fg, fontSize = 12.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            }
            HorizontalDivider(color = c.border)
        }
        Row(
            Modifier.fillMaxWidth().height(36.dp).clickable { asked = true },
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("+", color = c.accent, fontSize = 12.5.sp, style = Tabular, modifier = Modifier.width(20.dp))
            Text("New list", color = c.fg, fontSize = 12.5.sp)
        }
        if (refused || asked) {
            Text("Lists are edited in v1 for now.", color = c.amber, fontSize = 11.sp, modifier = Modifier.padding(top = 4.dp))
        }
        Spacer(Modifier.height(8.dp))
        RcButton("Close", onClose)
    }
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun WatchListScreen(
    snapshot: Snapshot?,
    board: WatchBoard?,
    tabSnapshot: Snapshot?,
    tabValues: Map<String, JsonObject>?,
    lists: List<WatchList>?,
    nowMs: Long,
    refreshing: Boolean,
    shownTab: String,
    onRefresh: () -> Unit,
    onChoose: (String) -> Unit,
    onTab: (String) -> Unit,
    onRefreshLists: () -> Unit,
    onPress: (listId: String, path: String, body: String, done: (Result<Payload>) -> Unit) -> Unit,
    onNewList: (String, (Result<String>) -> Unit) -> Unit,
    onDeleteList: (String, (Result<Unit>) -> Unit) -> Unit,
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit,
    onExport: (String, (Result<String>) -> Unit) -> Unit,
) {
    val c = LocalRc.current
    val context = LocalContext.current
    val feed by QuoteHub.feed.collectAsState()
    val reached by QuoteHub.reached.collectAsState()
    var ask by remember { mutableStateOf<Ask?>(null) }
    var refusal by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var exporting by remember { mutableStateOf(false) }
    var watchFor by remember { mutableStateOf<String?>(null) }
    var pickerOpen by remember { mutableStateOf(false) }
    var listMenuOpen by remember { mutableStateOf(false) }
    var expanded by rememberSaveable { mutableStateOf<String?>(null) }
    var addText by remember { mutableStateOf("") }
    var into by remember { mutableStateOf<String?>(null) }
    var sorting by remember { mutableStateOf(false) }
    // Another list or another column set starts in avo's own order, as on the web.
    var sort by remember(board?.payload?.listId, shownTab) { mutableStateOf<Sort?>(null) }
    var helpOpen by rememberSaveable { mutableStateOf(false) }

    val p = board?.payload
    // The open row survives a rotation: reset only when the list really changes, not when the effect reruns on recreation.
    var seenList by rememberSaveable { mutableStateOf(p?.listId) }
    LaunchedEffect(p?.listId) {
        if (p?.listId == seenList) return@LaunchedEffect
        seenList = p?.listId
        into = null
        addText = ""
        expanded = null
        refusal = null
    }

    fun press(path: String, body: String, after: (() -> Unit)? = null) {
        val payload = p ?: return
        if (busy) return
        busy = true
        refusal = null
        onPress(payload.listId, path, body) { r ->
            busy = false
            r.onSuccess { after?.invoke() }
            r.onFailure { refusal = it.message ?: "refused" }
        }
    }

    if (snapshot?.problem != null && snapshot.body == null && board == null) {
        Column(Modifier.fillMaxSize().padding(8.dp)) {
            RcNotice(snapshot.problem!!.sentence + (snapshot.detail?.let { " ($it)" } ?: ""))
        }
        return
    }

    Column(Modifier.fillMaxSize()) {
        if (snapshot?.problem != null && snapshot.body != null && board != null) {
            RcBanner(snapshot.problem!!.sentence, c.amber, c.amberSoft)
        }
        PullToRefreshBox(isRefreshing = refreshing, onRefresh = onRefresh, modifier = Modifier.weight(1f)) {
            LazyColumn(
                Modifier.fillMaxSize().padding(horizontal = 8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                if (p == null) {
                    item {
                        if (snapshot?.body != null) RcNotice("This watch list could not be read.")
                        else RcSkeletonRows(listOf(1f, 0.8f, 0.6f), 8)
                    }
                } else {
                    val activeTab = p.tabs.firstOrNull { it.first == shownTab }?.first ?: p.tabs.firstOrNull()?.first ?: "price"
                    val cols = board.columns[activeTab] ?: board.columns["price"] ?: emptyList()
                    val sortable = watchSortColumns(cols, activeTab, p.map)
                    val rows = p.sections.flatMap { it.rows }
                    val notLive = p.sections.asSequence().flatMap { it.rows.asSequence() }
                        .mapNotNull { r -> feed.notLive[r.str("t") ?: ""] }.firstOrNull()
                    val lastQuoteMs = rows.mapNotNull { r -> QuoteHub.currentQuote(r.str("t") ?: "")?.ts }
                        .maxOrNull()?.let { (it * 1000).toLong() }
                    val (lineText, lineTone) = feedText(feed, reached, marketOpen(nowMs, feed.closes) && feed.tradingDay, lastQuoteMs, nowMs, notLive)
                    val own = p.lists.filter { !it.job && !it.isFed() }
                    val jobs = p.lists.filter { it.job || it.fed.isNotEmpty() }
                    val intoId = into?.takeIf { id -> p.sections.any { it.id == id } } ?: p.sections.firstOrNull()?.id

                    item {
                        Column(Modifier.fillMaxWidth().padding(top = 4.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            // Head picker: chips for up to five own lists, else one select opening the sheet.
                            if (own.size <= 5 && own.isNotEmpty()) {
                                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                    own.forEach { l ->
                                        RcToggle(l.name, on = l.id == p.listId, onClick = { onChoose(l.id) })
                                    }
                                    if (jobs.isNotEmpty()) RcButton("More ▾", { pickerOpen = true })
                                }
                            } else {
                                RcButton("${p.listName} ▾", { pickerOpen = true })
                            }
                            Column(Modifier.fillMaxWidth().padding(horizontal = 4.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                if (p.description.isNotEmpty() || p.served != null) {
                                    Text(
                                        p.description + (p.served?.let { " · $it with quotes on the newest session" } ?: ""),
                                        color = c.muted, fontSize = 12.sp,
                                    )
                                }
                                Text(
                                    p.session?.let { "Prices as of $it" } ?: "No stored prices yet",
                                    color = c.muted, fontSize = 11.sp, style = Tabular,
                                )
                            }
                            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(horizontal = 4.dp)) {
                                Box(Modifier.size(8.dp).clip(RoundedCornerShape(999.dp)).background(
                                    when (lineTone) { 1 -> c.pos; -1 -> c.amber; else -> c.muted }
                                ))
                                Spacer(Modifier.width(6.dp))
                                Text(lineText, color = when (lineTone) { 1 -> c.pos; -1 -> c.amber; else -> c.muted }, fontSize = 11.sp, style = Tabular)
                                Spacer(Modifier.weight(1f))
                                if (!p.isView && !p.isJob) {
                                    RcButton("Export", {
                                        if (!exporting) {
                                            exporting = true
                                            onExport(p.listId) { r ->
                                                exporting = false
                                                r.onSuccess { text ->
                                                    val send = Intent(Intent.ACTION_SEND).apply {
                                                        type = "text/plain"
                                                        putExtra(Intent.EXTRA_TEXT, text)
                                                    }
                                                    context.startActivity(Intent.createChooser(send, "Export ${p.listName}"))
                                                }
                                                r.onFailure { refusal = it.message ?: "export failed" }
                                            }
                                        }
                                    }, enabled = !exporting)
                                    Spacer(Modifier.width(6.dp))
                                }
                                Box {
                                    RcButton("⋮", { listMenuOpen = true })
                                    DropdownMenu(expanded = listMenuOpen, onDismissRequest = { listMenuOpen = false }, containerColor = c.card) {
                                        val items = when {
                                            p.isJob -> listOf("new")
                                            p.isFed -> listOf("rename", "describe", "new")
                                            else -> listOf("rename", "describe", "new", "delete")
                                        }
                                        items.forEach { what ->
                                            val label = when (what) {
                                                "rename" -> "Rename list"
                                                "describe" -> "Edit description"
                                                "delete" -> "Delete list"
                                                else -> "New list"
                                            }
                                            DropdownMenuItem(
                                                text = { Text(label, color = c.fg, fontSize = 12.5.sp) },
                                                onClick = {
                                                    listMenuOpen = false
                                                    when (what) {
                                                        "rename" -> ask = Ask("List name", p.listName) { name ->
                                                            if (name.isNotEmpty()) press("", bodyOf("name" to name))
                                                        }
                                                        "describe" -> ask = Ask("Description", p.description, empty = true) { desc ->
                                                            press("", bodyOf("description" to desc))
                                                        }
                                                        "delete" -> ask = Ask(
                                                            "Delete list", question = "Delete \"${p.listName}\" and its ${p.symbols} symbols?",
                                                        ) {
                                                            if (!busy) {
                                                                busy = true
                                                                refusal = null
                                                                onDeleteList(p.listId) { r ->
                                                                    busy = false
                                                                    r.onSuccess { onChoose(FIRST_LIST); onRefreshLists() }
                                                                    r.onFailure { refusal = it.message ?: "refused" }
                                                                }
                                                            }
                                                        }
                                                        else -> ask = Ask("New list name") { name ->
                                                            if (name.isNotEmpty() && !busy) {
                                                                busy = true
                                                                refusal = null
                                                                onNewList(name) { r ->
                                                                    busy = false
                                                                    r.onSuccess { id -> onChoose(id); onRefreshLists() }
                                                                    r.onFailure { refusal = it.message ?: "refused" }
                                                                }
                                                            }
                                                        }
                                                    }
                                                },
                                            )
                                        }
                                    }
                                }
                            }
                            if (p.tabs.isNotEmpty()) {
                                RcSegmented(p.tabs, activeTab) { onTab(it) }
                            }
                            if (canSort(p)) Row(Modifier.padding(horizontal = 4.dp)) { RcButton(sortLabel(sortable, sort), { sorting = true }) }
                            if (!p.isView) {
                                Column(
                                    Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(c.card).padding(12.dp),
                                    verticalArrangement = Arrangement.spacedBy(6.dp),
                                ) {
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        RcInput(addText, "Add ticker", { addText = it }, Modifier.weight(1f))
                                        Spacer(Modifier.width(6.dp))
                                        RcButton("Add", {
                                            val symbol = addText.trim()
                                            if (symbol.isNotEmpty()) {
                                                val body = if (!p.isJob && intoId != null) {
                                                    bodyOf("symbol" to symbol, "section_id" to intoId)
                                                } else bodyOf("symbol" to symbol)
                                                press("symbol/add", body) { addText = "" }
                                            }
                                        }, enabled = !busy)
                                    }
                                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                        if (!p.isJob && p.sections.isNotEmpty()) {
                                            var secPick by remember(p.listId, p.sections.size) { mutableStateOf(false) }
                                            Box {
                                                val currentName = p.sections.firstOrNull { it.id == intoId }?.name?.ifEmpty { "Unsorted" } ?: "Unsorted"
                                                RcButton("into $currentName ▾", { secPick = true })
                                                DropdownMenu(expanded = secPick, onDismissRequest = { secPick = false }, containerColor = c.card) {
                                                    p.sections.forEach { sec ->
                                                        DropdownMenuItem(
                                                            text = { Text(sec.name.ifEmpty { "Unsorted" }, color = c.fg, fontSize = 12.5.sp) },
                                                            onClick = { secPick = false; into = sec.id },
                                                        )
                                                    }
                                                }
                                            }
                                        }
                                        if (!p.isJob) {
                                            RcButton("+ Section", {
                                                ask = Ask("New section name") { name ->
                                                    if (name.isNotEmpty()) press("section/add", bodyOf("name" to name))
                                                }
                                            }, enabled = !busy)
                                        }
                                        if (busy) Text("Saving…", color = c.muted, fontSize = 11.sp)
                                    }
                                }
                            }
                            if (p.asked != null) {
                                RcNotice("No watch list \"${p.asked}\": showing ${p.listName}.")
                            }
                            refusal?.let { RcNotice("Not saved: $it") }
                            if (activeTab != "price") {
                                when {
                                    tabSnapshot?.problem != null && tabSnapshot.body == null ->
                                        RcNotice("This tab's numbers could not be read: ${tabSnapshot.problem.sentence}")
                                    tabSnapshot?.problem != null ->
                                        RcBanner(tabSnapshot.problem.sentence, c.amber, c.amberSoft)
                                    tabValues == null && p.symbols > 0 ->
                                        RcSkeletonRows(listOf(1f, 0.8f, 0.6f), 4)
                                }
                            } else if (tabSnapshot?.problem != null && tabValues == null) RcNotice("The 3M lines could not be read: ${tabSnapshot.problem.sentence} Press the Price tab to try again.")
                            if (p.symbols == 0) RcNotice("This list has no symbols yet.")
                        }
                    }

                    itemsIndexed(p.sections, key = { _, sec -> sec.id }) { secIndex, sec ->
                        key(sec.id) {
                            SectionCard(
                                sec = sec,
                                secIndex = secIndex,
                                sections = p.sections,
                                payload = p,
                                columns = cols,
                                tab = activeTab,
                                today = sessionDay(feed, nowMs),
                                values = tabValues ?: emptyMap(),
                                sort = sort,
                                expanded = expanded,
                                onExpand = { id -> expanded = if (expanded == id) null else id },
                                onOpenTile = { watchFor = it },
                                onRemove = { raw, sym ->
                                    ask = Ask(
                                        "Remove symbol",
                                        question = "Remove $sym from ${p.listName}?",
                                    ) { press("symbol/remove", bodyOf("symbol" to raw)) }
                                },
                                onRename = { name ->
                                    ask = Ask("Section name", sec.name) { newName ->
                                        if (newName.isNotEmpty()) {
                                            press("section/rename", bodyOf("section_id" to sec.id, "name" to newName))
                                        }
                                    }
                                },
                                onDelete = {
                                    ask = Ask(
                                        "Delete section",
                                        question = "Delete this section? Its symbols move to the first section.",
                                    ) { press("section/delete", bodyOf("section_id" to sec.id)) }
                                },
                                onAddInto = { into = sec.id },
                                onMoveSection = { toIndex ->
                                    val order = p.sections.map { it.id }.filter { it != sec.id }.toMutableList()
                                    order.add(toIndex.coerceIn(0, order.size), sec.id)
                                    press("sections/order", bodyOf("order" to orderJson(order)))
                                },
                                onMoveSymbol = { raw, target ->
                                    val order = target.rows.mapNotNull { it.str("sym") ?: it.str("t") }
                                        .filter { it != raw } + raw
                                    press(
                                        "symbol/move",
                                        JsonObject(
                                            mapOf(
                                                "symbol" to JsonPrimitive(raw),
                                                "section_id" to JsonPrimitive(target.id),
                                                "order" to orderJson(order),
                                            )
                                        ).toString(),
                                    )
                                },
                                onNote = { raw, sym, note ->
                                    ask = Ask("Short name of $sym", note, empty = true) { text ->
                                        press("symbol/note", bodyOf("symbol" to raw, "note" to text))
                                    }
                                },
                                busy = busy,
                            )
                        }
                    }
                }
                item { RelAbout(WATCH_HELP, helpOpen) { helpOpen = !helpOpen } }
                item {
                    val checked = snapshot?.savedAtMs?.let { " · checked ${age(nowMs - it)}" } ?: ""
                    RcFooter("Watch lists · prices and statements stores$checked")
                    Spacer(Modifier.height(8.dp))
                }
            }
        }
    }

    if (pickerOpen && p != null) {
        ModalBottomSheet(onDismissRequest = { pickerOpen = false }, containerColor = c.card) {
            Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp).padding(bottom = 16.dp)) {
                Text("Watch lists", color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                val own = p.lists.filter { !it.job && !it.isFed() }
                val jobs = p.lists.filter { it.job || it.fed.isNotEmpty() }
                own.forEach { l ->
                    PickRow(l, l.id == p.listId) { pickerOpen = false; onChoose(l.id) }
                }
                if (jobs.isNotEmpty()) {
                    Text(
                        "LISTS THE JOBS READ", color = c.muted, fontSize = 11.sp, fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.padding(top = 8.dp, bottom = 4.dp),
                    )
                    jobs.forEach { l ->
                        PickRow(l, l.id == p.listId) { pickerOpen = false; onChoose(l.id) }
                    }
                }
            }
        }
    }

    if (sorting && p != null) {
        val tab = p.tabs.firstOrNull { it.first == shownTab }?.first ?: p.tabs.firstOrNull()?.first ?: "price"
        ModalBottomSheet(onDismissRequest = { sorting = false }, containerColor = c.card) {
            SortSheet(watchSortColumns(board.columns[tab] ?: board.columns["price"] ?: emptyList(), tab, p.map), sort) { sort = it }
        }
    }

    ask?.let { AskDialog(it) { ask = null } }

    if (watchFor != null) {
        ModalBottomSheet(onDismissRequest = { watchFor = null }, containerColor = c.card) {
            RcWatchListSheet(
                ticker = watchFor!!,
                lists = lists.orEmpty(),
                onTick = onTick,
                onClose = { watchFor = null },
            )
        }
    }
}

private fun com.revenuechaser.v2.repo.ListRef.isFed(): Boolean = fed.isNotEmpty()

@Composable
private fun PickRow(l: com.revenuechaser.v2.repo.ListRef, current: Boolean, onClick: () -> Unit) {
    val c = LocalRc.current
    Row(
        Modifier.fillMaxWidth().height(36.dp).clip(RoundedCornerShape(6.dp))
            .background(if (current) c.accentSoft else c.card).clickable(onClick = onClick).padding(horizontal = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(l.name, color = if (current) c.accent else c.fg, fontSize = 12.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f))
        Text(l.symbols?.toString() ?: "—", color = c.muted, fontSize = 11.sp, style = Tabular)
    }
}

@Composable
private fun SectionCard(
    sec: Section,
    secIndex: Int,
    sections: List<Section>,
    payload: Payload,
    columns: List<V1Col>,
    tab: String,
    today: String?,
    values: Map<String, JsonObject>,
    sort: Sort?,
    expanded: String?,
    onExpand: (String) -> Unit,
    onOpenTile: (String) -> Unit,
    onRemove: (String, String) -> Unit,
    onRename: (String) -> Unit,
    onDelete: () -> Unit,
    onAddInto: () -> Unit,
    onMoveSection: (Int) -> Unit,
    onMoveSymbol: (String, Section) -> Unit,
    onNote: (String, String, String) -> Unit,
    busy: Boolean,
) {
    val c = LocalRc.current
    var secMenu by remember(sec.id) { mutableStateOf(false) }
    Column(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(c.card).padding(12.dp),
    ) {
        Row(Modifier.fillMaxWidth().height(28.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(sec.name.ifEmpty { "Unsorted" }, color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold,
                maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            Text(sec.rows.size.toString(), color = c.muted, fontSize = 11.sp, style = Tabular)
            if (!payload.isJob) {
                Spacer(Modifier.width(4.dp))
                Box(
                    Modifier.size(28.dp).clip(RoundedCornerShape(6.dp)).clickable(enabled = !busy) { onAddInto() },
                    contentAlignment = Alignment.Center,
                ) { Text("+", color = c.muted, fontSize = 14.sp) }
                Box {
                    Box(
                        Modifier.size(28.dp).clip(RoundedCornerShape(6.dp)).clickable { secMenu = true },
                        contentAlignment = Alignment.Center,
                    ) { Text("⋮", color = c.muted, fontSize = 14.sp) }
                    DropdownMenu(expanded = secMenu, onDismissRequest = { secMenu = false }, containerColor = c.card) {
                        DropdownMenuItem(
                            text = { Text("Rename section", color = c.fg, fontSize = 12.5.sp) },
                            onClick = { secMenu = false; onRename(sec.name) },
                        )
                        if (secIndex > 0) {
                            DropdownMenuItem(
                                text = { Text("Move section up", color = c.fg, fontSize = 12.5.sp) },
                                onClick = { secMenu = false; onMoveSection(secIndex - 1) },
                            )
                        }
                        if (secIndex < sections.lastIndex) {
                            DropdownMenuItem(
                                text = { Text("Move section down", color = c.fg, fontSize = 12.5.sp) },
                                onClick = { secMenu = false; onMoveSection(secIndex + 1) },
                            )
                        }
                        DropdownMenuItem(
                            text = { Text("Delete section", color = c.fg, fontSize = 12.5.sp) },
                            onClick = { secMenu = false; onDelete() },
                        )
                    }
                }
            }
        }
        if (sec.rows.isEmpty()) {
            Text("No symbols", color = c.muted, fontSize = 11.sp, modifier = Modifier.padding(vertical = 4.dp))
        }
        // By the figures at the press: the rows do not jump while the quotes move.
        remember(sec.rows, sort, values) { watchSorted(sec.rows, sort, values, QuoteHub.feed.value, today, QuoteHub::currentQuote) }.forEachIndexed { i, row ->
            val sym = row.str("t") ?: ""
            val rowKey = "${sec.id}:${row.str("sym") ?: sym}"
            if (i > 0) HorizontalDivider(color = c.border)
            key(rowKey) {
                WatchRow(
                    row = row,
                    columns = columns,
                    tab = tab,
                    today = today,
                    values = values,
                    payload = payload,
                    sections = sections,
                    expanded = expanded == rowKey,
                    removable = !payload.isView,
                    onToggle = { onExpand(rowKey) },
                    onOpenTile = { onOpenTile(sym) },
                    onRemove = onRemove,
                    onMoveSymbol = onMoveSymbol,
                    onNote = onNote,
                )
            }
        }
    }
}

/** A figure's label in the opened row, with the unit its column is in; a market series is never in dollars. */
fun openedLabel(col: V1Col, series: Boolean) = if (col.unit == null || series && col.unit == "$") col.label else "${col.label} (${col.unit})"

@Composable
private fun WatchRow(
    row: JsonObject,
    columns: List<V1Col>,
    tab: String,
    today: String?,
    values: Map<String, JsonObject>,
    payload: Payload,
    sections: List<Section>,
    expanded: Boolean,
    removable: Boolean,
    onToggle: () -> Unit,
    onOpenTile: () -> Unit,
    onRemove: (String, String) -> Unit,
    onMoveSymbol: (String, Section) -> Unit,
    onNote: (String, String, String) -> Unit,
) {
    val c = LocalRc.current
    val sym = row.str("t") ?: ""
    val raw = row.str("sym") ?: sym
    val name = row.str("nm") ?: row.str("why") ?: ""
    val merged = remember(row, values, raw, sym) { mergedRow(row, values) }
    val flow = remember(sym) { QuoteHub.quote(sym) }
    val quote by flow.collectAsState()
    val feed by QuoteHub.feed.collectAsState()
    val quoteOrBoard = quote?.last ?: merged.num("last")
    val unit = row.str("unit")
    val series = unit != null || row.str("cov") == "market_series"
    val figCols = columns.filter { it.key != "t" && it.kind != "sym" }.take(3)
    Column(Modifier.fillMaxWidth()) {
        Row(
            Modifier.fillMaxWidth().height(36.dp).clickable(onClick = onToggle),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(Modifier.clickable(onClick = onOpenTile)) { RcSymbolTile(sym) }
            Spacer(Modifier.width(8.dp))
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.Center) {
                // Explicit line heights: two lines must fit the 36 dp row (contract §5.2) without clipping the name.
                Text(sym, color = c.bright, fontSize = 12.5.sp, lineHeight = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 1,
                    overflow = TextOverflow.Ellipsis)
                if (name.isNotEmpty()) {
                    Text(name, color = c.muted, fontSize = 11.sp, lineHeight = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
            if (tab == "price") {
                val line = remember(merged) { trendLine(merged) }
                if (line.size > 1) RcSparkline(
                    line, Modifier.semantics { contentDescription = "3M ${cellText("pct", merged[TREND_KEY])}" }, if (line.last() >= line.first()) c.pos else c.neg,
                )
                Column(Modifier.width(90.dp), horizontalAlignment = Alignment.End) {
                    Text(
                        // A market series is never a dollar price: a yield or a repo sum brings its own unit, an index level has none.
                        quoteOrBoard?.let { if (series) priceText(it, "", 2) + (unit ?: "") else priceText(it, "$", 2) } ?: DASH,
                        color = c.bright, fontSize = 12.5.sp, lineHeight = 15.sp, style = Tabular, maxLines = 1,
                    )
                    // The web's price tab has Last and Chg% (no 1W column on this board): the change sits under the price.
                    val d1 = liveChgp(merged, quote, feed, today)?.let(::JsonPrimitive)
                    Text(
                        if (heldRow(merged, feed, today)) heldMark(merged, quote, feed) else cellText("pct", d1),
                        color = when (toneOf("pct", d1)) { 1 -> c.pos; -1 -> c.neg; else -> c.muted },
                        fontSize = 11.sp, lineHeight = 13.sp, style = Tabular, maxLines = 1,
                    )
                }
            } else {
                Row(Modifier.weight(1.1f), horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically) {
                    figCols.forEach { col ->
                        val v = merged[col.key]
                        val text = cellText(col.kind, v)
                        Text(
                            text,
                            color = when (toneOf(col.kind, v)) { 1 -> c.pos; -1 -> c.neg; else -> if (text == DASH) c.muted else c.fg },
                            fontSize = 11.sp, style = Tabular, maxLines = 1, overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f), textAlign = androidx.compose.ui.text.style.TextAlign.End,
                        )
                    }
                }
            }
            if (removable) {
                Box(
                    Modifier.size(28.dp).clickable { onRemove(raw, sym) },
                    contentAlignment = Alignment.Center,
                ) { Text("×", color = c.muted, fontSize = 16.sp) }
            }
        }
        if (expanded) {
            Column(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(6.dp)).background(c.card2).padding(horizontal = 12.dp, vertical = 8.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                val trend = if (tab == "price" && merged[TREND_KEY] != null) listOf(V1Col(TREND_KEY, "3M change", null, "pct")) else emptyList()
                (columns.filter { it.key != "t" && it.kind != "sym" } + trend).forEach { col ->
                    val v = merged[col.key]
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Text(
                            openedLabel(col, series),
                            color = c.muted, fontSize = 11.sp,
                        )
                        Text(
                            cellText(col.kind, v),
                            color = when (toneOf(col.kind, v)) { 1 -> c.pos; -1 -> c.neg; else -> c.fg },
                            fontSize = 11.sp, style = Tabular,
                        )
                    }
                }
                // The period, and when the EPS is before preferred dividends: the web's hover text on both cells (#3056).
                merged.str("fb")?.takeIf { columns.any { col -> col.key == "eps" } }?.let {
                    Text("Revenue and EPS: $it", color = c.muted, fontSize = 11.sp, lineHeight = 14.sp)
                }
                if (payload.map) {
                    val note = row.str("note") ?: ""
                    Row(
                        Modifier.fillMaxWidth().height(28.dp).clickable { onNote(raw, sym, note) },
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("Short name", color = c.muted, fontSize = 11.sp, modifier = Modifier.weight(1f))
                        Text("✎ ${note.ifEmpty { "no short name" }}", color = c.fg, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
                    }
                }
                if (!payload.isJob && sections.size > 1) {
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text("Move to", color = c.muted, fontSize = 11.sp)
                        sections.filter { it.id != sections.firstOrNull { s -> s.rows.any { it.str("sym") == raw || it.str("t") == sym } }?.id }
                            .forEach { target ->
                                RcToggle(target.name.ifEmpty { "Unsorted" }, on = false) { onMoveSymbol(raw, target) }
                            }
                    }
                }
            }
        }
    }
}
