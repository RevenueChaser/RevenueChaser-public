package com.revenuechaser.v2.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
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
import androidx.compose.material3.Text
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
import com.revenuechaser.v2.alerts.PriceAlert
import com.revenuechaser.v2.alerts.Tone
import com.revenuechaser.v2.alerts.distance
import com.revenuechaser.v2.alerts.fires
import com.revenuechaser.v2.alerts.money
import com.revenuechaser.v2.alerts.phoneLine
import com.revenuechaser.v2.alerts.priceFrom
import com.revenuechaser.v2.alerts.watchLine
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

private const val NOTE_MAX = 80

/** The alert being typed; it outlives a visit to another screen. */
class AlertsUiState {
    var ticker by mutableStateOf("")
    var above by mutableStateOf(true)
    var price by mutableStateOf("")
    var note by mutableStateOf("")
    fun clear() { ticker = ""; price = ""; note = "" }
}

/** What the screen can do: a press (path, body, and what to do once it was done), and what goes with it. */
class AlertsAsks(
    val press: (String, JsonObject, () -> Unit) -> Unit = { _, _, _ -> },
    val yes: (AlertAsk, () -> Unit) -> Unit = { _, _ -> },
    val no: () -> Unit = {},
    val say: (String?) -> Unit = {},
    val names: () -> Unit = {},
)

/** The Alerts screen (#1238 step 17): set a price, see what is armed and what fired. The words are the web's. */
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
) {
    val c = LocalRc.current
    var watchFor by remember { mutableStateOf<String?>(null) }
    val kept = view.kept
    val onList: (String) -> Boolean = { t -> lists.any { t in it.tickers } }
    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Spacer(Modifier.height(0.dp)) }
        if (!canShow) item { RcNotice("Notifications are off for this app, so no message can reach you.", "Turn on", onNotifications) }
        else if (saving) item { RcNotice("Android's battery saving can hold a message back for 15 minutes or more. Allow this app to run in the background.", "Allow", onBattery) }
        view.note?.let { item { RcBanner(it, c.neg, c.negSoft) } }
        view.keptWhy?.let { item { RcBanner("The alerts could not be read ($it). Press Refresh to try again.", c.neg, c.negSoft) } }
        item { NewAlert(ui, names, view.busy, asks) }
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
            confirmButton = { TextButton({ asks.yes(ask) { if (!arm) ui.clear() } }) { Text(if (arm) "Arm it" else "Set it") } },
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

@Composable
private fun NewAlert(ui: AlertsUiState, names: List<FilterRow>, busy: Boolean, asks: AlertsAsks) = CoPanel {
    var picking by remember { mutableStateOf(false) }
    val focus = LocalFocusManager.current
    RcField(ui.ticker, "Ticker or name", { ui.ticker = it.uppercase() }, Modifier.fillMaxWidth().onFocusChanged { picking = it.isFocused; if (picking) asks.names() })
    if (picking && names.isNotEmpty() && ui.ticker.isNotBlank() && names.none { it.ticker == ui.ticker.trim() }) {
        RcSuggestions(remember(names, ui.ticker) { findNames(names, null, ui.ticker) }, { it.name }) { ui.ticker = it; focus.clearFocus() }
    }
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

private fun idOf(a: PriceAlert) = JsonObject(mapOf("id" to JsonPrimitive(a.id)))

@Composable
private fun Remove(a: PriceAlert, busy: Boolean, asks: AlertsAsks) =
    RcButton("Delete", { asks.press("delete", idOf(a)) {} }, Modifier.semantics { contentDescription = "Delete ${a.ticker} ${fires(a.above)} ${money(a.price)}" }, enabled = !busy)

@Composable
private fun Armed(a: PriceAlert, view: AlertsView, nowMs: Long, onList: Boolean, asks: AlertsAsks, onWatch: () -> Unit) = CoPanel {
    val c = LocalRc.current
    val quote = view.watch?.quotes?.get(a.ticker)
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        RcSymbolTile(a.ticker, onList = onList, onOpen = onWatch)
        Column(Modifier.weight(1f)) {
            Text(a.ticker, color = c.bright, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
            Text("${fires(a.above)} ${money(a.price)}", color = c.fg, fontSize = 12.5.sp, style = Tabular)
        }
        Column(horizontalAlignment = Alignment.End) {
            Text(quote?.let { money(it.last) } ?: DASH, color = c.fg, fontSize = 12.5.sp, style = Tabular)
            quote?.let { CoQuiet(listOfNotNull(distance(a, it.last), stamp((it.ts * 1000).toLong(), nowMs)).joinToString(" · ")) }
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
        RcButton("Arm again", { asks.press("arm", idOf(alert)) {} }, Modifier.semantics { contentDescription = "Arm ${m.title} again" }, enabled = !busy)
        Remove(alert, busy, asks)
    }
}
