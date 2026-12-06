package com.revenuechaser.v2.ui

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.ReportDrawnWhen
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.BuildConfig
import com.revenuechaser.v2.contract.ENVELOPE_SCHEMA_VERSION
import com.revenuechaser.v2.contract.FundamentalsEnvelope
import com.revenuechaser.v2.data.Snapshot
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.jsonPrimitive

val json = Json { ignoreUnknownKeys = true }

/** The Screeners destination (contract §5.2): the boards the door serves in that group. */
val SCREENERS = listOf(
    "module_asymmetric_growth" to "Asym. Growth",
    "module_swing_potential" to "Swing",
    "module_fundamentals" to "Fundamentals",
)

/** Boards this app draws itself; any other shows "open on the web" (plan section 5, "Layout"). */
val NATIVE_BOARDS = setOf("module_fundamentals")

data class FundRow(val ticker: String, val name: String?, val ro40: Double?, val fcf: Double?, val mcap: Double?)

data class FundBoard(val rows: List<FundRow>, val asof: String, val runId: String, val builtAt: String)

/** Parsed off the main thread by the caller; null when the bytes are not an envelope this app reads. */
fun parseFundamentals(body: ByteArray): FundBoard? = runCatching {
    val e = json.decodeFromString(FundamentalsEnvelope.serializer(), body.decodeToString())
    if (e.schemaVersion != ENVELOPE_SCHEMA_VERSION) return null
    FundBoard(e.data.rows.map(::fundRow), e.dataAsof, e.runId, e.builtAt)
}.getOrNull()

private fun fundRow(o: JsonObject) = FundRow(
    ticker = o["ticker"]?.jsonPrimitive?.contentOrNull ?: "?",
    name = o["name"]?.jsonPrimitive?.contentOrNull,
    ro40 = o["ro40"]?.jsonPrimitive?.doubleOrNull,
    fcf = o["fcf_margin"]?.jsonPrimitive?.doubleOrNull,
    mcap = o["market_cap"]?.jsonPrimitive?.doubleOrNull,
)

private enum class Col(val label: String, val weight: Float, val place: Place, val value: (FundRow) -> Comparable<*>?) {
    Name("Name", 1.6f, Place.Left, { it.ticker }),
    Ro40("Rule of 40", 0.9f, Place.Middle, { it.ro40 }),
    Fcf("FCF margin", 0.9f, Place.Middle, { it.fcf }),
    Mcap("Mkt cap", 0.9f, Place.Right, { it.mcap }),
}

/** Missing values sink to the bottom whichever way the column points (contract §11). */
@Suppress("UNCHECKED_CAST")
private fun sorted(rows: List<FundRow>, col: Col, desc: Boolean): List<FundRow> {
    val (some, none) = rows.partition { col.value(it) != null }
    val cmp = compareBy<FundRow> { col.value(it) as Comparable<Any> }
    return some.sortedWith(if (desc) cmp.reversed() else cmp) + none
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun BoardScreen(
    board: String,
    onBoard: (String) -> Unit,
    snapshot: Snapshot?,
    parsed: FundBoard?,
    nowMs: Long,
    refreshing: Boolean,
    onRefresh: () -> Unit,
) {
    val c = LocalRc.current
    val context = LocalContext.current
    ReportDrawnWhen { parsed != null }   // A9: time to full display is the board drawn from disk
    Column(Modifier.fillMaxSize()) {
        Segmented(SCREENERS, board, onBoard)
        if (board !in NATIVE_BOARDS) {
            RcNotice(
                "${SCREENERS.first { it.first == board }.second} is not drawn in the app yet.",
                "Open on the web",
            ) { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(BuildConfig.DOOR_BASE))) }
            return@Column
        }
        var sortCol by rememberSaveable { mutableStateOf(Col.Ro40) }
        var desc by rememberSaveable { mutableStateOf(true) }
        val rows = remember(parsed, sortCol, desc) { parsed?.let { sorted(it.rows, sortCol, desc) } }
        snapshot?.problem?.let { p ->
            if (snapshot.body != null) RcBanner(p.sentence, c.amber, c.amberSoft) else RcNotice(p.sentence + " (${snapshot.detail})")
        }
        if (snapshot?.body != null && parsed == null) {
            RcNotice("This board's envelope is a version the app does not read.", "Open on the web") {
                context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(BuildConfig.DOOR_BASE)))
            }
            return@Column
        }
        PullToRefreshBox(isRefreshing = refreshing, onRefresh = onRefresh, modifier = Modifier.weight(1f)) {
            LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp)) {
                item {
                    Column(Modifier.clip(RoundedCornerShape(topStart = 10.dp, topEnd = 10.dp)).background(c.card)) {
                        RcPanelHeader("Fundamentals", "all candidates", rows?.size)
                        HorizontalDivider(color = c.border)
                        Row(Modifier.fillMaxWidth().height(28.dp).padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                            Col.entries.forEach { col ->
                                Cell(col.weight, col.place) {
                                    val on = col == sortCol
                                    Text(
                                        col.label + if (on) (if (desc) " ▾" else " ▴") else "",
                                        color = if (on) c.accent else c.muted, fontSize = 11.sp, maxLines = 1,
                                        modifier = Modifier.clickable {
                                            if (on) desc = !desc else { sortCol = col; desc = col != Col.Name }
                                        },
                                    )
                                }
                            }
                        }
                        HorizontalDivider(color = c.border)
                    }
                }
                if (rows == null) {
                    item { Column(Modifier.background(c.card)) { RcSkeletonRows(Col.entries.map { it.weight }) } }
                } else {
                    items(rows, key = { it.ticker }) { r -> FundRowView(r) }
                }
                item {
                    Column(Modifier.clip(RoundedCornerShape(bottomStart = 10.dp, bottomEnd = 10.dp)).background(c.card)) {
                        RcFooter(footer(parsed, snapshot, nowMs))
                    }
                    Spacer(Modifier.height(8.dp))
                }
            }
        }
    }
}

private fun footer(parsed: FundBoard?, s: Snapshot?, nowMs: Long): String {
    if (parsed == null) return "Fundamentals · loading"
    val checked = s?.savedAtMs?.let { " · checked ${age(nowMs - it)}" } ?: ""
    return "Fundamentals · as of ${parsed.asof} · build ${parsed.runId.take(8)}$checked"
}

@Composable
private fun FundRowView(r: FundRow) {
    val c = LocalRc.current
    Column(Modifier.background(c.card)) {
        Row(Modifier.fillMaxWidth().heightIn(min = 40.dp).padding(horizontal = 12.dp, vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Cell(Col.Name.weight, Place.Left) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    SymbolTile(r.ticker)
                    Spacer(Modifier.width(8.dp))
                    Column {   // figure · detail: the ticker, then the name muted under it (contract §11)
                        Text(r.ticker, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
                        Text(r.name ?: DASH, color = c.muted, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                }
            }
            Cell(Col.Ro40.weight, Place.Middle) { Num(number(r.ro40)) }
            Cell(Col.Fcf.weight, Place.Middle) { Num(percent(r.fcf), tone = r.fcf?.let { if (it < 0) c.neg else null }) }
            Cell(Col.Mcap.weight, Place.Right) { Num(money(r.mcap)) }
        }
        HorizontalDivider(color = c.border)
    }
}

@Composable
private fun Num(text: String, tone: androidx.compose.ui.graphics.Color? = null) {
    Text(text, color = tone ?: LocalRc.current.fg, fontSize = 13.sp, style = Tabular, maxLines = 1)
}

/** Exclusive choices, never a dropdown at five or fewer (contract §7). */
@Composable
fun Segmented(options: List<Pair<String, String>>, selected: String, onSelect: (String) -> Unit) {
    val c = LocalRc.current
    Row(Modifier.fillMaxWidth().padding(8.dp).height(28.dp).clip(RoundedCornerShape(6.dp)).background(c.card2),
        horizontalArrangement = Arrangement.spacedBy(2.dp)) {
        options.forEach { (key, label) ->
            val on = key == selected
            androidx.compose.foundation.layout.Box(
                Modifier.weight(1f).fillMaxSize().clip(RoundedCornerShape(6.dp))
                    .background(if (on) c.accentSoft else c.card2).clickable { onSelect(key) },
                contentAlignment = Alignment.Center,
            ) { Text(label, color = if (on) c.accent else c.fg, fontSize = 12.5.sp, maxLines = 1) }
        }
    }
}
