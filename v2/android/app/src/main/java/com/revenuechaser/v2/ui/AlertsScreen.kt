package com.revenuechaser.v2.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.alerts.AlertLine
import com.revenuechaser.v2.alerts.AlertMessage
import com.revenuechaser.v2.alerts.BoardAlert
import com.revenuechaser.v2.alerts.Kept
import com.revenuechaser.v2.alerts.MuteFor
import com.revenuechaser.v2.alerts.PriceAlert
import com.revenuechaser.v2.alerts.Tone
import com.revenuechaser.v2.alerts.atLastRun
import com.revenuechaser.v2.alerts.distance
import com.revenuechaser.v2.alerts.fires
import com.revenuechaser.v2.alerts.money
import com.revenuechaser.v2.alerts.muteChoices
import com.revenuechaser.v2.alerts.muteWords
import com.revenuechaser.v2.alerts.phoneLine
import com.revenuechaser.v2.alerts.pointsFrom
import com.revenuechaser.v2.alerts.priceFrom
import com.revenuechaser.v2.alerts.watchLine
import com.revenuechaser.v2.ui.settings.RcChip
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

private const val NOTE_MAX = 80

/** The alerts being typed; they outlive a visit to another screen. */
class AlertsUiState {
    var ticker by mutableStateOf("")
    var above by mutableStateOf(true)
    var price by mutableStateOf("")
    var note by mutableStateOf("")
    fun clear() { ticker = ""; price = ""; note = "" }

    /** The board alert: null takes the first board, and its first condition. */
    var board by mutableStateOf<String?>(null)
    var cond by mutableStateOf<String?>(null)
    var boardTicker by mutableStateOf("")
    var points by mutableStateOf("")
    var boardNote by mutableStateOf("")
    fun clearBoard() { boardTicker = ""; points = ""; boardNote = "" }
}

/** What the screen can do: a press (path, body, and what to do once it was done), and what goes with it. */
class AlertsAsks(
    val press: (String, JsonObject, () -> Unit) -> Unit = { _, _, _ -> },
    val yes: (AlertAsk, () -> Unit) -> Unit = { _, _ -> },
    val no: () -> Unit = {},
    val say: (String?) -> Unit = {},
    val names: () -> Unit = {},
)

/** The Alerts screen (#1238 step 17): set a price or a board condition, see what is armed and what fired. The words are the web's. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AlertsScreen(
    view: AlertsView,
    names: List<FilterRow>,
    /** False while Android would swallow the messages. */
    canShow: Boolean,
    /** True while Android may stop the held line to save battery. */
    saving: Boolean,
    nowMs: Long,
    ui: AlertsUiState = remember { AlertsUiState() },
    lists: List<WatchList> = emptyList(),
    onTick: (String, String, Boolean, (Result<Boolean>) -> Unit) -> Unit = { _, _, _, _ -> },
    asks: AlertsAsks = AlertsAsks(),
    onNotifications: () -> Unit = {},
    onBattery: () -> Unit = {},
    /** True while Android stops the app whenever it is closed. */
    restricted: Boolean = false,
    onRestricted: () -> Unit = {},
    /** True while only the price alerts are turned off in Android's settings. */
    priceOff: Boolean = false,
    onPriceOff: () -> Unit = {},
    /** When the sound of price alerts comes back; null while it is on. */
    mutedUntil: Long? = null,
    /** Null turns the sound on. */
    onMute: (MuteFor?) -> Unit = {},
) {
    val c = LocalRc.current
    var watchFor by remember { mutableStateOf<String?>(null) }
    val kept = view.kept
    val onList: (String) -> Boolean = { t -> lists.any { t in it.tickers } }
    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Spacer(Modifier.height(0.dp)) }
        if (!canShow) item { RcNotice("Notifications are off for this app, so no message can reach you.", "Turn on", onNotifications) }
        else if (priceOff) item { RcNotice("Price alerts are turned off in Android's settings, so none reaches you. Board alerts still come.", "Open settings", onPriceOff) }
        else if (restricted) item { RcNotice("Android stops this app when it is closed, so no message can reach you then. Allow background activity under Battery usage.", "Open settings", onRestricted) }
        else if (saving) item { RcNotice("Android's battery saving can hold a message back for 15 minutes or more. Allow this app to run in the background.", "Allow", onBattery) }
        view.note?.let { item { RcBanner(it, c.neg, c.negSoft) } }
        view.keptWhy?.let { item { RcBanner("The alerts could not be read ($it). Press Refresh to try again.", c.neg, c.negSoft) } }
        item { NewAlert(ui, names, view.busy, asks) }
        // Before the alerts are read: it is a setting of this phone, and works without the door.
        if (canShow && !priceOff) item { MutePanel(mutedUntil, view.watch?.let { (it.close * 1000).toLong() }, nowMs, onMute) }
        if (kept == null) {
            if (view.keptWhy == null) item { CoPanel { RcSkeletonRows(listOf(1f, 1.4f, 1f), rows = 4) } }
            return@LazyColumn
        }
        item {
            CoPanel {
                Said(watchLine(kept.armed, view.watch, view.watchWhy, nowMs))
                phoneLine(kept.armed.size, view.watch, nowMs)?.let { Said(it) }
            }
        }
        item { SheetTitle("Armed ${kept.armed.size} of ${kept.armedMax}") }
        if (kept.armed.isEmpty()) item { CoQuiet("An alert fires once, in New York's regular hours, and sends a message to your phone.") }
        items(kept.armed, key = { it.id }) { a -> Armed(a, view, nowMs, onList(a.ticker), asks) { watchFor = a.ticker } }
        if (kept.options.isNotEmpty()) {
            item { SheetTitle("On a board") }
            item { NewBoardAlert(ui, kept, names, view.busy, asks) }
            if (kept.boards.isEmpty()) item { CoQuiet("A message comes when a ticker newly meets the condition after a run of the board, and for insiders and Congress when a new filing is read. The alert stays on until you delete it.") }
            items(kept.boards, key = { it.id }) { a -> OnBoard(a, view.busy, onList(a.ticker), asks) { watchFor = a.ticker } }
        }
        item { SheetTitle("Messages") }
        if (kept.fired.isEmpty()) item { CoQuiet("Nothing has fired yet.") }
        val byFiring = kept.alerts.filter { it.firedKey != null }.associateBy { it.firedKey }
        items(kept.fired, key = { it.key }) { m -> Fired(m, byFiring[m.key], view.busy, nowMs, asks) }
        item { RcFooter("Live read${view.readAtMs?.let { " · checked ${age(nowMs - it)}" } ?: ""}") }
    }
    view.ask?.let { ask ->
        val arm = ask.path == "arm"
        AlertDialog(
            onDismissRequest = asks.no,
            containerColor = c.card,
            title = { Text(if (arm) "Arm it anyway?" else "Set it anyway?", color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold) },
            text = { Text("${ask.question}.", color = c.fg, fontSize = 12.5.sp) },
            confirmButton = { TextButton({ asks.yes(ask) { if (!arm) { if ("board" in ask.body) ui.clearBoard() else ui.clear() } } }) { Text(if (arm) "Arm it" else "Set it") } },
            dismissButton = { TextButton(asks.no) { Text("Cancel") } },
        )
    }
    watchFor?.let { ticker ->
        ModalBottomSheet(onDismissRequest = { watchFor = null }, containerColor = c.card) { RcWatchListSheet(ticker, lists, onTick) { watchFor = null } }
    }
}

@Composable
private fun Said(line: AlertLine) {
    val c = LocalRc.current
    Text(line.text, color = when (line.tone) { Tone.Pos -> c.pos; Tone.Amber -> c.amber; Tone.Neutral -> c.muted }, fontSize = 12.5.sp, lineHeight = 17.sp)
}

/** For how long price alerts come without a sound; "More…" under a notification leads here. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun MutePanel(mutedUntil: Long?, closeMs: Long?, nowMs: Long, onMute: (MuteFor?) -> Unit) = CoPanel {
    if (mutedUntil != null) {
        Text("${muteWords(mutedUntil, nowMs)}. Price alerts still come, without a sound.", color = LocalRc.current.amber, fontSize = 12.5.sp, lineHeight = 17.sp)
        RcButton("Unmute", { onMute(null) }, Modifier.semantics { contentDescription = "Unmute price alerts" })
    } else {
        CoQuiet("Mute price alerts")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            muteChoices(closeMs, nowMs).forEach { m -> RcButton(m.words, { onMute(m) }, Modifier.semantics { contentDescription = "Mute price alerts: ${m.words}" }) }
        }
    }
}

/** The ticker box with its suggestions, for both kinds of alert. */
@Composable
private fun TickerField(value: String, placeholder: String, names: List<FilterRow>, onNames: () -> Unit, onChange: (String) -> Unit) {
    var picking by remember { mutableStateOf(false) }
    val focus = LocalFocusManager.current
    RcField(value, placeholder, { onChange(it.uppercase()) }, Modifier.fillMaxWidth().onFocusChanged { picking = it.isFocused; if (picking) onNames() })
    if (picking && names.isNotEmpty() && value.isNotBlank() && names.none { it.ticker == value.trim() }) {
        RcSuggestions(remember(names, value) { findNames(names, null, value) }, { it.name }) { onChange(it); focus.clearFocus() }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun NewBoardAlert(ui: AlertsUiState, kept: Kept, names: List<FilterRow>, busy: Boolean, asks: AlertsAsks) = CoPanel {
    val focus = LocalFocusManager.current
    val board = kept.options.firstOrNull { it.board == ui.board } ?: kept.options.first()
    val cond = board.conditions.firstOrNull { it.cond == ui.cond } ?: board.conditions.first()
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        kept.options.forEach { o -> RcChip(o.name, on = o == board) { ui.board = o.board; ui.cond = null } }
    }
    TickerField(ui.boardTicker, "Any ticker, or type one", names, asks.names) { ui.boardTicker = it }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        board.conditions.forEach { o -> RcChip(o.words, on = o == cond) { ui.cond = o.cond } }
    }
    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        if (cond.level) RcField(ui.points, "Points", { ui.points = it }, Modifier.width(80.dp), number = true)
        RcField(ui.boardNote, "Note (optional)", { ui.boardNote = it.take(NOTE_MAX) }, Modifier.weight(1f))
    }
    RcButton("Set board alert", {
        val points = pointsFrom(ui.points, kept.pointsMax)
        if (cond.level && points == null) asks.say("Type the points, a whole number from 1 to ${kept.pointsMax}.")
        else {
            focus.clearFocus()
            val body = JsonObject(mapOf(
                "board" to JsonPrimitive(board.board), "cond" to JsonPrimitive(cond.cond), "ticker" to JsonPrimitive(ui.boardTicker.trim()),
                "level" to JsonPrimitive(points.takeIf { cond.level }), "note" to JsonPrimitive(ui.boardNote),
            ))
            asks.press("save", body, ui::clearBoard)
        }
    }, enabled = !busy)
}

@Composable
private fun OnBoard(a: BoardAlert, busy: Boolean, onList: Boolean, asks: AlertsAsks, onWatch: () -> Unit) = CoPanel {
    val c = LocalRc.current
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        if (a.ticker.isNotEmpty()) RcSymbolTile(a.ticker, onList = onList, onOpen = onWatch)
        Column(Modifier.weight(1f)) {
            Text("${a.name}: ${a.who}", color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
            Text(a.words, color = c.fg, fontSize = 12.5.sp)
            CoQuiet("Now: ${atLastRun(a)}")
        }
        RcButton("Delete", { asks.press("delete", idOf(a.id)) {} }, Modifier.semantics { contentDescription = "Delete ${a.name}: ${a.who} ${a.words}" }, enabled = !busy)
    }
    if (a.note.isNotEmpty()) CoQuiet(a.note)
}

@Composable
private fun NewAlert(ui: AlertsUiState, names: List<FilterRow>, busy: Boolean, asks: AlertsAsks) = CoPanel {
    val focus = LocalFocusManager.current
    TickerField(ui.ticker, "Ticker or name", names, asks.names) { ui.ticker = it }
    RcSegmented(listOf(true, false).map { fires(it) to fires(it) }, fires(ui.above), Modifier) { ui.above = it == fires(true) }
    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        RcField(ui.price, "Price", { ui.price = it }, Modifier.width(110.dp), number = true)
        RcField(ui.note, "Note (optional)", { ui.note = it.take(NOTE_MAX) }, Modifier.weight(1f))
    }
    RcButton("Set alert", {
        val price = priceFrom(ui.price)
        when {
            ui.ticker.isBlank() -> asks.say("Type a ticker first.")
            price == null -> asks.say("Type a price, such as 150 or 12.50, with a point for the decimals.")
            else -> {
                focus.clearFocus()
                val body = JsonObject(mapOf(
                    "ticker" to JsonPrimitive(ui.ticker.trim()), "op" to JsonPrimitive(if (ui.above) "above" else "below"),
                    "price" to JsonPrimitive(price), "note" to JsonPrimitive(ui.note),
                ))
                asks.press("save", body, ui::clear)
            }
        }
    }, enabled = !busy)
}

private fun idOf(id: String) = JsonObject(mapOf("id" to JsonPrimitive(id)))

@Composable
private fun Remove(a: PriceAlert, busy: Boolean, asks: AlertsAsks) =
    RcButton("Delete", { asks.press("delete", idOf(a.id)) {} }, Modifier.semantics { contentDescription = "Delete ${a.ticker} ${fires(a.above)} ${money(a.price)}" }, enabled = !busy)

/** Two texts at the ends of one line; the left one takes what the right one leaves. */
@Composable
private fun Ends(left: @Composable (Modifier) -> Unit, right: @Composable () -> Unit) = Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
    left(Modifier.weight(1f))
    right()
}

@Composable
private fun Armed(a: PriceAlert, view: AlertsView, nowMs: Long, onList: Boolean, asks: AlertsAsks, onWatch: () -> Unit) = CoPanel {
    val c = LocalRc.current
    val quote = view.watch?.quotes?.get(a.ticker)
    // Line by line, so a long figure takes the room its own line has left and never the ticker's: "NVD/A" (31 Dec 2026).
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        RcSymbolTile(a.ticker, onList = onList, onOpen = onWatch)
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Ends({ Text(a.ticker, color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, style = Tabular, modifier = it) }) {
                Text(quote?.let { priceText(it.last, "$", null) } ?: DASH, color = c.fg, fontSize = 13.sp, style = Tabular, maxLines = 1)
            }
            Ends({ Text("${fires(a.above)} $${money(a.price)}", color = c.fg, fontSize = 12.5.sp, style = Tabular, modifier = it) }) { CoQuiet(distance(a, quote?.last).orEmpty()) }
            quote?.let { CoQuiet("last quote ${stamp((it.ts * 1000).toLong(), nowMs)}") }
        }
        Remove(a, view.busy, asks)
    }
    if (a.note.isNotEmpty()) CoQuiet(a.note)
    view.watch?.notLive?.get(a.ticker)?.let { CoQuiet("Not watched: $it", c.amber) }
}

@Composable
private fun Fired(m: AlertMessage, alert: PriceAlert?, busy: Boolean, nowMs: Long, asks: AlertsAsks) = CoPanel {
    val c = LocalRc.current
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(m.title, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, style = Tabular, modifier = Modifier.weight(1f))
        CoQuiet(stamp((m.atS * 1000).toLong(), nowMs))
    }
    Text(m.text, color = c.fg, fontSize = 12.5.sp, lineHeight = 17.sp, style = Tabular)
    if (m.note.isNotEmpty()) CoQuiet(m.note)
    if (alert != null) Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        RcButton("Arm again", { asks.press("arm", idOf(alert.id)) {} }, Modifier.semantics { contentDescription = "Arm ${m.title} again" }, enabled = !busy)
        Remove(alert, busy, asks)
    }
}
