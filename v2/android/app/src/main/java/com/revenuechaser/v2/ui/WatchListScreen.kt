package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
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
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.data.Snapshot
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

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

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun WatchListScreen(snapshot: Snapshot?, lists: List<WatchList>?, nowMs: Long, refreshing: Boolean, onRefresh: () -> Unit) {
    val c = LocalRc.current
    var chosen by rememberSaveable { mutableStateOf<String?>(null) }
    var open by remember { mutableStateOf(false) }
    val list = lists?.firstOrNull { it.id == chosen } ?: lists?.firstOrNull()
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Box {
                // More than five lists, so a menu (contract §7 forbids one only at five or fewer).
                RcButton((list?.name ?: "Watch lists") + " ▾", { open = true })
                DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
                    lists.orEmpty().forEach { l ->
                        DropdownMenuItem(text = { Text("${l.name} · ${l.tickers.size}") }, onClick = { chosen = l.id; open = false })
                    }
                }
            }
        }
        snapshot?.problem?.let { p ->
            if (snapshot.body != null) RcBanner(p.sentence, c.amber, c.amberSoft) else RcNotice(p.sentence + " (${snapshot.detail})")
        }
        // Warnings stay in view (contract §8): the price column is empty until the quote feed exists.
        RcBanner("Live prices start with the door's quote feed (RevenueChaser #1764); until then this column shows —.", c.sky, c.accentSoft)
        PullToRefreshBox(isRefreshing = refreshing, onRefresh = onRefresh, modifier = Modifier.weight(1f)) {
            LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp)) {
                item {
                    Column(Modifier.clip(RoundedCornerShape(topStart = 10.dp, topEnd = 10.dp)).background(c.card)) {
                        RcPanelHeader("Watch list", list?.name ?: "loading", list?.tickers?.size)
                        HorizontalDivider(color = c.border)
                        Row(Modifier.fillMaxWidth().height(28.dp).padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                            Cell(1.6f, Place.Left) { Text("Symbol", color = c.muted, fontSize = 11.sp) }
                            Cell(1f, Place.Right) { Text("Live", color = c.muted, fontSize = 11.sp) }
                        }
                        HorizontalDivider(color = c.border)
                    }
                }
                if (list == null) {
                    item { Column(Modifier.background(c.card)) { RcSkeletonRows(listOf(1.6f, 1f)) } }
                } else {
                    items(list.tickers, key = { it }) { t ->
                        Column(Modifier.background(c.card)) {
                            Row(Modifier.fillMaxWidth().height(40.dp).padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                                Cell(1.6f, Place.Left) {
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        SymbolTile(t)
                                        Spacer(Modifier.width(8.dp))
                                        Text(t, color = c.bright, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                                    }
                                }
                                Cell(1f, Place.Right) { Text(DASH, color = c.muted, fontSize = 13.sp, style = Tabular) }
                            }
                            HorizontalDivider(color = c.border)
                        }
                    }
                }
                item {
                    Column(Modifier.clip(RoundedCornerShape(bottomStart = 10.dp, bottomEnd = 10.dp)).background(c.card)) {
                        val checked = snapshot?.savedAtMs?.let { " · checked ${age(nowMs - it)}" } ?: ""
                        RcFooter("Watch lists · dashboard store$checked")
                    }
                    Spacer(Modifier.height(8.dp))
                }
            }
        }
    }
}
