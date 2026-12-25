package com.revenuechaser.v2.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.Chart
import com.revenuechaser.v2.repo.Company
import com.revenuechaser.v2.repo.EVIDENCE_PAGE
import com.revenuechaser.v2.repo.Graph
import com.revenuechaser.v2.repo.Link
import com.revenuechaser.v2.repo.NODE_H
import com.revenuechaser.v2.repo.Packed
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.repo.VcData
import com.revenuechaser.v2.repo.VcHead
import com.revenuechaser.v2.repo.VcTile
import com.revenuechaser.v2.repo.chartOf
import com.revenuechaser.v2.repo.dualRole
import com.revenuechaser.v2.repo.filingLine
import com.revenuechaser.v2.repo.firstFocal
import com.revenuechaser.v2.repo.focalRelation
import com.revenuechaser.v2.repo.fundText
import com.revenuechaser.v2.repo.fundTitle
import com.revenuechaser.v2.repo.graphIn
import com.revenuechaser.v2.repo.hasShare
import com.revenuechaser.v2.repo.helpText
import com.revenuechaser.v2.repo.MARK_CUSTOMER
import com.revenuechaser.v2.repo.MARK_FOCAL
import com.revenuechaser.v2.repo.MARK_SUPPLIER
import com.revenuechaser.v2.repo.missingReason
import com.revenuechaser.v2.repo.pack
import com.revenuechaser.v2.repo.partKey
import com.revenuechaser.v2.repo.parseGraphPart
import com.revenuechaser.v2.repo.rankLinks
import com.revenuechaser.v2.repo.rowsOf
import com.revenuechaser.v2.repo.sentence
import com.revenuechaser.v2.repo.shareText
import com.revenuechaser.v2.repo.snippetText
import com.revenuechaser.v2.repo.sourceLine
import com.revenuechaser.v2.repo.suspicious
import com.revenuechaser.v2.repo.unnamedNote
import com.revenuechaser.v2.repo.usd as vcUsd
import kotlinx.serialization.json.JsonObject
import java.util.Collections
import java.util.IdentityHashMap

private data class GraphState(
    val loading: Boolean = false,
    val failed: Boolean = false,
    val graph: Graph? = null,
)

/** The Value Chain board: picker, focal card, packed supply-chain graph and the evidence list. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ValueChainScreen(
    snapshot: Snapshot?,
    data: VcData?,
    head: VcHead?,
    nowMs: Long,
    reload: Int = 0,
    /** The company asked for; the ticker page sets it too. */
    picked: MutableState<String?> = remember { mutableStateOf(null) },
    // path, parse (run off Main by the caller: the part body and the focal company's graph), done (on Main).
    onPart: (String, (Int, String) -> Pair<JsonObject?, Graph>, (Result<Pair<JsonObject?, Graph>>) -> Unit) -> Unit = { _, _, _ -> },
) {
    val c = LocalRc.current

    if (data == null) {
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (snapshot?.problem != null) {
                RcNotice("Could not load the Value Chain board. Reload the page to try again.")
            } else {
                RcNotice("Loading the Value Chain board…")
            }
        }
        return
    }

    val rows = remember(data) { rowsOf(data) }
    val byTicker = remember(rows) { rows.associateBy { it.ticker } }
    var pickedFocal by picked
    val defaultFocal = remember(data, rows) { firstFocal(data, rows) }
    val focal = pickedFocal?.takeIf { f -> rows.any { it.ticker == f } } ?: defaultFocal
    val focalCompany = focal?.let { byTicker[it] }

    var query by remember { mutableStateOf("") }
    var allEvidence by remember { mutableStateOf(false) }
    var expanded by remember { mutableStateOf<Set<Int>>(emptySet()) }
    var helpOpen by remember { mutableStateOf(false) }

    val parts = remember { mutableMapOf<String, Result<JsonObject?>>() }
    var graphs by remember { mutableStateOf<Map<String, GraphState>>(emptyMap()) }
    var seenReload by remember { mutableStateOf(-1) }
    var seenData by remember { mutableStateOf<VcData?>(null) }
    // Bumped whenever the cache is cleared; a part GET started before that is answered into nothing.
    val epoch = remember { intArrayOf(0) }

    LaunchedEffect(focal) {
        allEvidence = false
        expanded = emptySet()
    }

    fun loadGraph(ticker: String) {
        val d = data ?: return
        val key = partKey(d, ticker)
        val cached = parts[key]
        if (cached != null) {
            if (cached.isSuccess) {
                graphs = graphs + (ticker to GraphState(graph = graphIn(cached.getOrNull(), ticker)))
            } else {
                graphs = graphs + (ticker to GraphState(failed = true))
            }
            return
        }
        graphs = graphs + (ticker to GraphState(loading = true))
        val started = epoch[0]
        onPart("api/v1/boards/module_value_chain/part/$key", { code, text ->
            val part = when {
                code == 404 -> null
                code in 200..299 -> parseGraphPart(text) ?: error("bad graph part")
                else -> error("HTTP $code")
            }
            part to graphIn(part, ticker)
        }) { res ->
            if (started != epoch[0]) return@onPart
            res.onSuccess { (part, graph) ->
                parts[key] = Result.success(part)
                graphs = graphs + (ticker to GraphState(graph = graph))
            }.onFailure {
                graphs = graphs + (ticker to GraphState(failed = true))
            }
        }
    }

    LaunchedEffect(reload, focal, data) {
        if (reload != seenReload || data !== seenData) {
            seenReload = reload
            seenData = data
            parts.clear()
            graphs = emptyMap()
            epoch[0]++
        }
        val ticker = focal ?: return@LaunchedEffect
        if (!graphs.containsKey(ticker)) loadGraph(ticker)
    }

    val gs = focal?.let { graphs[it] }
    val graph = gs?.graph
    val ranked = remember(graph) { graph?.let { rankLinks(it.links) } ?: emptyList() }
    val chart: Chart = remember(ranked) { chartOf(ranked) }
    val drawn = remember(chart) {
        Collections.newSetFromMap(IdentityHashMap<Link, Boolean>()).apply { addAll(chart.links) }
    }
    val dual = remember(focal, ranked) { if (focal != null) dualRole(focal, ranked) else emptySet() }
    val measurer = rememberTextMeasurer()
    val density = LocalDensity.current
    val packed: Packed? = remember(graph, focal, chart, measurer, density) {
        if (graph != null && focal != null && chart.links.isNotEmpty()) {
            pack(chart.links, focal, graph.positions) { text ->
                measurer.measure(
                    AnnotatedString("$MARK_SUPPLIER $text"),
                    TextStyle(fontSize = 12.5.sp, fontFamily = Inter),
                ).size.width / density.density
            }
        } else null
    }

    val suggestions = remember(query, rows) {
        val q = query.trim()
        if (q.isEmpty()) emptyList()
        else rows.filter { it.ticker.contains(q, ignoreCase = true) || it.name.contains(q, ignoreCase = true) }.take(30)
    }
    val filing = filingLine(focalCompany)
    val unnamed = unnamedNote(focalCompany)
    val footer = "SEC filings, Compustat · Value Chain job · as of ${asofText(data.asOf, nowMs)}"

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        if (head != null) {
            if (head.tiles.isNotEmpty()) {
                Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    head.tiles.chunked(2).forEach { pair ->
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            pair.forEach { tile -> VcTileCard(tile, Modifier.weight(1f)) }
                            if (pair.size == 1) Spacer(Modifier.weight(1f))
                        }
                    }
                }
            }
            head.notes.forEach { n ->
                Text("⚠ $n", color = c.amber, fontSize = 11.5.sp, lineHeight = 15.sp)
            }
        }

        VcLegend()

        Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Ticker", color = c.muted, fontSize = 11.5.sp)
                Box(
                    Modifier.weight(1f).height(30.dp).clip(RoundedCornerShape(6.dp))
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
                            if (query.isEmpty()) Text("Search ticker or name…", color = c.muted, fontSize = 12.5.sp)
                            inner()
                        },
                    )
                }
            }
            if (query.trim().isNotEmpty()) {
                Column(
                    Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(c.card)
                        .border(1.dp, c.border, RoundedCornerShape(8.dp)),
                ) {
                    suggestions.forEach { row ->
                        Row(
                            Modifier.fillMaxWidth().height(34.dp).clickable {
                                pickedFocal = row.ticker
                                query = ""
                            }.padding(horizontal = 10.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Text(row.ticker, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.Bold)
                            Text(
                                row.name, color = c.muted, fontSize = 12.sp, maxLines = 1,
                                overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f),
                            )
                            row.marketCap?.let { cap ->
                                Text(vcUsd(cap), color = c.muted, fontSize = 11.sp, style = Tabular)
                            }
                        }
                        HorizontalDivider(color = c.border)
                    }
                }
            }
            if (focal != null) {
                Column(
                    Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(c.card).padding(12.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        RcSymbolTile(focal)
                        Text(focal, color = c.bright, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                        Text(
                            focalCompany?.name.orEmpty(), color = c.muted, fontSize = 12.5.sp,
                            maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f),
                        )
                    }
                    val sectorLine = listOfNotNull(focalCompany?.sector, focalCompany?.industry)
                        .filter { it.isNotBlank() }.joinToString(" · ")
                    if (sectorLine.isNotEmpty()) Text(sectorLine, color = c.muted, fontSize = 12.sp)
                    if (filing.first.isNotEmpty()) {
                        Text(filing.first, color = c.muted, fontSize = 11.sp, style = Tabular)
                    }
                    filing.second?.let { warn ->
                        VcChip(warn, c.amber, c.amberSoft)
                    }
                    if (unnamed.isNotEmpty()) Text(unnamed, color = c.muted, fontSize = 11.5.sp)
                }
            }
        }

        VcPanel(
            title = "Supply chain",
            scope = focal ?: "—",
            count = null,
            description = "The focal company's suppliers and customers as its own and other companies' annual reports name them.",
            honestScope = "The strongest 40 links at most, as v1 draws them; every link is in the evidence list.",
            subsetNote = chart.note.ifEmpty { null },
            footer = footer,
        ) {
            val graphNotice: String? = when {
                focal == null -> if (rows.isEmpty()) {
                    "No companies with supplier / customer links yet. Fetch reads them from the stored SEC filings."
                } else {
                    "No companies match the current filters."
                }
                gs == null || gs.loading -> "Loading $focal…"
                gs.failed -> "Could not load $focal's links."
                ranked.isEmpty() -> "No supplier / customer edges found for this company."
                else -> null
            }
            when {
                gs?.failed == true -> {
                    RcNotice(graphNotice!!, action = "Try again", onAction = { focal?.let { loadGraph(it) } })
                }
                graphNotice != null -> RcNotice(graphNotice)
                packed != null -> VcGraph(packed, dual, Modifier.padding(8.dp))
            }
        }

        VcPanel(
            title = "Evidence",
            scope = "links",
            count = ranked.size.takeIf { it > 0 },
            description = "Each link with the sentence, the filing's own words and where it came from.",
            honestScope = "A link is what the filing states, not a confirmed relationship.",
            subsetNote = null,
            footer = footer,
        ) {
            if (focal != null && gs?.graph != null && ranked.isNotEmpty()) {
                val shown = if (allEvidence) ranked else ranked.take(EVIDENCE_PAGE)
                Column(Modifier.fillMaxWidth()) {
                    shown.forEachIndexed { i, l ->
                        EvidenceRow(
                            l = l,
                            filing = byTicker[l.src],
                            expanded = i in expanded,
                            onToggle = { expanded = if (i in expanded) expanded - i else expanded + i },
                            missing = missingReason(l, ranked, drawn),
                        )
                        if (i < shown.lastIndex) HorizontalDivider(color = c.border)
                    }
                    if (!allEvidence && ranked.size > EVIDENCE_PAGE) {
                        Box(Modifier.padding(8.dp)) {
                            RcButton("Show the other ${ranked.size - EVIDENCE_PAGE} links", { allEvidence = true })
                        }
                    }
                }
            }
        }

        Column(Modifier.fillMaxWidth().padding(horizontal = 4.dp)) {
            Text(
                "What am I looking at?", color = c.muted, fontSize = 12.sp,
                modifier = Modifier.clickable { helpOpen = !helpOpen }.padding(vertical = 6.dp),
            )
            if (helpOpen) {
                Text(helpText(head), color = c.fg, fontSize = 12.sp, lineHeight = 17.sp)
            }
        }
        Spacer(Modifier.height(8.dp))
    }
}

@Composable
private fun VcTileCard(tile: VcTile, modifier: Modifier = Modifier) {
    val c = LocalRc.current
    val tone = if (tile.warn) c.amber else c.bright
    Column(
        modifier.clip(RoundedCornerShape(10.dp)).background(if (tile.warn) c.amberSoft else c.card2).padding(12.dp),
    ) {
        Text(tile.label, color = c.muted, fontSize = 11.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
        Spacer(Modifier.height(4.dp))
        Text(tile.value, color = tone, fontSize = 20.sp, fontWeight = FontWeight.SemiBold, style = Tabular, maxLines = 1)
        if (tile.detail.isNotEmpty()) {
            Spacer(Modifier.height(2.dp))
            Text(
                tile.detail, color = if (tile.warn) c.amber else c.muted, fontSize = 11.sp,
                style = Tabular, maxLines = 2, overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun VcLegend() {
    val c = LocalRc.current
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            LegendItem(MARK_SUPPLIER, c.data1, "Supplier", "sells to the focal company")
            LegendItem(MARK_FOCAL, c.accent, "Focal", "the company you picked")
            LegendItem(MARK_CUSTOMER, c.data2, "Customer", "buys from the focal company")
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                Box(
                    Modifier.size(width = 18.dp, height = 10.dp)
                        .border(1.dp, c.muted, RoundedCornerShape(2.dp)),
                )
                Text("Both — named as supplier and customer", color = c.muted, fontSize = 11.5.sp)
            }
        }
        Text("Arrows follow the goods: supplier → customer", color = c.muted, fontSize = 11.sp)
    }
}

@Composable
private fun LegendItem(mark: String, tint: Color, title: String, text: String) {
    val c = LocalRc.current
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(mark, color = tint, fontSize = 11.5.sp)
        Text(title, color = c.fg, fontSize = 11.5.sp, fontWeight = FontWeight.SemiBold)
        Text("— $text", color = c.muted, fontSize = 11.5.sp)
    }
}

@Composable
private fun VcPanel(
    title: String,
    scope: String,
    count: Int?,
    description: String,
    honestScope: String,
    subsetNote: String?,
    footer: String,
    content: @Composable () -> Unit,
) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(c.card)) {
        RcPanelHeader(title, scope, count)
        HorizontalDivider(color = c.border)
        Column(Modifier.fillMaxWidth().padding(10.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(description, color = c.fg, fontSize = 12.sp)
            Text(honestScope, color = c.muted, fontSize = 11.sp)
            subsetNote?.let { Text(it, color = c.amber, fontSize = 11.sp) }
        }
        content()
        HorizontalDivider(color = c.border)
        RcFooter(footer)
    }
}

@Composable
private fun VcChip(text: String, color: Color, bg: Color) {
    Box(Modifier.clip(RoundedCornerShape(999.dp)).background(bg).padding(horizontal = 7.dp, vertical = 2.dp)) {
        Text(text, color = color, fontSize = 10.5.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun EvidenceRow(
    l: Link,
    filing: Company?,
    expanded: Boolean,
    onToggle: () -> Unit,
    missing: String?,
) {
    val c = LocalRc.current
    val rel = focalRelation(l)
    val snip = suspicious(l)
    Column(
        Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Row(verticalAlignment = Alignment.Top, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            VcChip(rel, if (rel == "supplier") c.data1 else c.data2, c.card2)
            Text(sentence(l), color = c.fg, fontSize = 12.5.sp, modifier = Modifier.weight(1f))
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            if (hasShare(l)) VcChip(shareText(l), c.accent, c.accentSoft)
            l.privateMark?.let { VcChip(fundText(it), c.fg, c.card2) }
            if (l.hop == 2) VcChip("2-hop", c.muted, c.card2)
            if (snip.isNotEmpty()) VcChip("⚠ $snip", c.amber, c.amberSoft)
        }
        l.privateMark?.let { mark ->
            Text(fundText(mark), color = c.muted, fontSize = 11.sp, style = Tabular)
        }
        Text(
            snippetText(l), color = c.muted, fontSize = 12.sp, fontStyle = FontStyle.Italic,
            maxLines = if (expanded) Int.MAX_VALUE else 3, overflow = if (expanded) TextOverflow.Clip else TextOverflow.Ellipsis,
            modifier = Modifier.clickable(onClick = onToggle),
        )
        l.privateMark?.let { mark ->
            Text(fundTitle(mark), color = c.muted, fontSize = 10.5.sp)
        }
        Text(sourceLine(l, filing), color = c.muted, fontSize = 10.5.sp)
        missing?.let { why ->
            Text(
                if (why == "pair") "Not drawn: a pair both companies state is drawn once."
                else "Not drawn: past the 40 strongest links.",
                color = c.muted, fontSize = 10.5.sp, fontStyle = FontStyle.Italic,
            )
        }
    }
}

@Composable
private fun VcGraph(packed: Packed, dual: Set<String>, modifier: Modifier = Modifier) {
    val c = LocalRc.current
    val measurer = rememberTextMeasurer()
    val hScroll = rememberScrollState()
    val vScroll = rememberScrollState()
    val nodesById = remember(packed) { packed.nodes.associateBy { it.id } }
    Box(
        modifier.fillMaxWidth().heightIn(max = 420.dp).clip(RoundedCornerShape(8.dp)).background(c.card2)
            .horizontalScroll(hScroll).verticalScroll(vScroll),
    ) {
        Canvas(Modifier.size(packed.width.dp, packed.height.dp)) {
            val nodeWpx = packed.nodeW.dp.toPx()
            val nodeHpx = NODE_H.dp.toPx()
            packed.edges.forEach { e ->
                val s = nodesById[e.source]
                val t = nodesById[e.target]
                if (s != null && t != null && s.id != t.id) {
                    val sx = s.x.dp.toPx() + nodeWpx / 2f
                    val sy = s.y.dp.toPx()
                    val tx = t.x.dp.toPx() - nodeWpx / 2f
                    val ty = t.y.dp.toPx()
                    val mid = (sx + tx) / 2f
                    val tint = if (e.relation == "supplier") c.data1 else c.data2
                    val path = Path().apply {
                        moveTo(sx, sy)
                        cubicTo(mid, sy, mid, ty, tx, ty)
                    }
                    drawPath(path, tint.copy(alpha = 0.55f), style = Stroke(width = 2.dp.toPx(), cap = StrokeCap.Round))
                    val dir = if (tx >= sx) 1f else -1f
                    val ah = 4.dp.toPx()
                    val aw = 2.5.dp.toPx()
                    val head = Path().apply {
                        moveTo(tx, ty)
                        lineTo(tx - dir * ah, ty - aw)
                        lineTo(tx - dir * ah, ty + aw)
                        close()
                    }
                    drawPath(head, tint.copy(alpha = 0.85f))
                }
            }
            packed.nodes.forEach { n ->
                val topLeft = Offset(n.x.dp.toPx() - nodeWpx / 2f, n.y.dp.toPx() - nodeHpx / 2f)
                val size = Size(nodeWpx, nodeHpx)
                val corner = CornerRadius(4.dp.toPx())
                if (n.kind == "focal") {
                    drawRoundRect(color = c.accent, topLeft = topLeft, size = size, cornerRadius = corner)
                } else {
                    drawRoundRect(color = c.card, topLeft = topLeft, size = size, cornerRadius = corner)
                    val stroke = if (n.kind == "supplier") c.data1 else c.data2
                    val dashed = if (n.id in dual) PathEffect.dashPathEffect(floatArrayOf(4.dp.toPx(), 3.dp.toPx())) else null
                    drawRoundRect(
                        color = stroke, topLeft = topLeft, size = size, cornerRadius = corner,
                        style = Stroke(width = 1.5.dp.toPx(), pathEffect = dashed),
                    )
                }
                val layout = measurer.measure(
                    AnnotatedString(n.label),
                    TextStyle(color = if (n.kind == "focal") c.bg else c.fg, fontSize = 12.5.sp, fontFamily = Inter),
                )
                drawText(
                    layout,
                    topLeft = Offset(
                        n.x.dp.toPx() - layout.size.width / 2f,
                        n.y.dp.toPx() - layout.size.height / 2f,
                    ),
                )
            }
        }
    }
}
