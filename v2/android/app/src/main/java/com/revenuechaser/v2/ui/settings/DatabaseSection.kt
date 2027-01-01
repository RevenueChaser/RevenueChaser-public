package com.revenuechaser.v2.ui.settings

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.drag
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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChange
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.RcViewModel
import com.revenuechaser.v2.repo.BoardCard
import com.revenuechaser.v2.repo.Lookup
import com.revenuechaser.v2.repo.Needs
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.repo.TickerName
import com.revenuechaser.v2.repo.catalogGroups
import com.revenuechaser.v2.repo.cleanTicker
import com.revenuechaser.v2.repo.countWords
import com.revenuechaser.v2.repo.emptyLine
import com.revenuechaser.v2.repo.fieldValue
import com.revenuechaser.v2.repo.fmtNum
import com.revenuechaser.v2.repo.freshRule
import com.revenuechaser.v2.repo.lagWords
import com.revenuechaser.v2.repo.lookupSince
import com.revenuechaser.v2.repo.matchTickerNames
import com.revenuechaser.v2.repo.phoneSlides
import com.revenuechaser.v2.repo.splitLookupFiles
import com.revenuechaser.v2.repo.stateNote
import com.revenuechaser.v2.repo.whenWords
import com.revenuechaser.v2.repo.wrapLabel
import com.revenuechaser.v2.ui.LocalRc
import com.revenuechaser.v2.ui.RcBanner
import com.revenuechaser.v2.ui.RcButton
import com.revenuechaser.v2.ui.RcNotice
import com.revenuechaser.v2.ui.RcSkeletonRows
import com.revenuechaser.v2.ui.Tabular
import com.revenuechaser.v2.ui.Text
import com.revenuechaser.v2.ui.age
import com.revenuechaser.v2.ui.letters
import kotlinx.coroutines.launch
import kotlin.math.abs

@Composable
fun DatabaseSection(vm: RcViewModel, nowMs: Long) {
    val files = laneUi(vm.settings.files)
    val presses = remember(vm) { vm.partPresses() }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(8.dp)) {
        ReadLine(files.parsed?.age?.seenIn(files.snapshot), nowMs, DATABASE_HELP, presses.reread)
        TickerLookup(vm)
        Spacer(Modifier.height(8.dp))
        DataFlowDeck(vm, nowMs)
        Spacer(Modifier.height(8.dp))
        FileParts(files.parsed, files.snapshot, files.busy, presses)
        Spacer(Modifier.height(8.dp))
        DatabaseMore(vm)
    }
}

// ── Ticker lookup ─────────────────────────────────────────────────────────────────────────────────────────────

@Composable
private fun TickerLookup(vm: RcViewModel) {
    var loaded by remember { mutableStateOf<String?>(null) }
    var unknown by remember { mutableStateOf<String?>(null) }
    LookupForm(laneUi(vm.settings.tickers).parsed.orEmpty(), onTyping = { unknown = null }) { ticker, asTyped ->
        if (ticker == null) unknown = asTyped.ifEmpty { "that name" }
        else { loaded = ticker; unknown = null; vm.loadLookup(ticker) }
    }
    when {
        unknown != null -> RcNotice("No served file holds a row for $unknown.")
        loaded != null -> {
            val lane = remember(loaded) { vm.settings.lookup(loaded!!) }
            val ui = laneUi(lane)
            val data: Lookup? = ui.parsed
            when {
                ui.busy && data == null -> RcSkeletonRows(listOf(18f, 30f, 10f, 14f), rows = 8)
                ui.snapshot?.problem == com.revenuechaser.v2.repo.Problem.NoEnvelope ->
                    RcNotice("No served file holds a row for $loaded.")
                ui.snapshot?.problem != null && data == null -> RcNotice(ui.snapshot!!.problem!!.sentence)
                data != null -> LookupAnswer(data)
                else -> RcNotice("The lookup failed.")
            }
        }
    }
}

/** The lookup's field, the names that match what is typed, and the button; [onLook] gets the ticker, null where the text is none. */
@Composable
fun LookupForm(names: List<TickerName>, onTyping: () -> Unit = {}, onLook: (String?, String) -> Unit) {
    val c = LocalRc.current
    var typed by rememberSaveable { mutableStateOf("") }
    var asked by remember { mutableStateOf(false) }
    fun look(ticker: String?) {
        if (ticker != null) asked = true
        onLook(ticker, typed)
    }
    SettingsCard {
        SettingHead("Ticker lookup", "Pick a name to see which served file holds what for it, and since when.")
        RcInput(typed, { typed = it; asked = false; onTyping() }, "AAPL or Apple", Modifier.fillMaxWidth())
        val suggestions = if (asked) emptyList() else matchTickerNames(names, typed)
        if (suggestions.isNotEmpty()) {
            Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(6.dp)).background(c.inputBg)) {
                suggestions.forEach { t ->
                    Row(
                        Modifier.fillMaxWidth().height(36.dp).clickable {
                            typed = "${t.ticker} — ${t.name.ifEmpty { t.ticker }}"
                            look(t.ticker)
                        }.padding(horizontal = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(t.ticker, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.Medium)
                        Spacer(Modifier.width(8.dp))
                        Text(t.name, color = c.muted, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                }
            }
        }
        RcButton(if (suggestions.isEmpty()) "Look up" else "Look up typed ticker", { look(cleanTicker(typed.substringBefore(" — "))) })
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun LookupAnswer(data: Lookup) {
    val c = LocalRc.current
    val (held, empty) = splitLookupFiles(data)
    SettingsCard {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            RcChip("${data.ticker} — ${data.name}")
            listOf(
                "CIK" to data.cik, "id" to data.securityId, "FIGI" to data.figi, "CUSIP" to data.cusip,
                "ISIN" to data.isin, "Sector" to data.sector, "Industry" to data.industry, "SEC industry code" to data.sic,
            ).forEach { (label, value) ->
                if (!value.isNullOrEmpty()) RcChip("$label: $value")
            }
        }
        if (data.errors.isNotEmpty()) RcNotice("Some files could not be read: ${data.errors.joinToString(" · ")}")
        held.forEach { file ->
            SettingHead(file.title.ifEmpty { file.name })
            file.tables.forEach { table ->
                val (count, since) = lookupSince(table)
                KVLine(table.table, count, since)
            }
        }
        if (empty.isNotEmpty()) {
            SettingHead("Nothing for this name")
            empty.forEach { file -> KVLine(file.title.ifEmpty { file.name }, emptyLine(file)) }
        }
        Text(
            "Read from the served DuckDB files, read-only: rows for this name, first and last day. A table with no date shows its count alone.",
            color = c.muted, fontSize = 11.sp,
        )
    }
}

// ── Data flow deck (PhoneFlow.tsx) ─────────────────────────────────────────────────────────────────────────────

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun DataFlowDeck(vm: RcViewModel, nowMs: Long) {
    val c = LocalRc.current
    val ui = laneUi(vm.settings.flow)
    val flow = ui.parsed
    val slides = remember(flow) { flow?.let(::phoneSlides).orEmpty() }
    SettingsCard {
        SettingHead("Data flow", "On a phone, one file at a time instead of the wide diagram: swipe sideways for the next file, or press a name.")
        if (ui.snapshot?.problem != null && flow == null) {
            RcNotice(ui.snapshot!!.problem!!.sentence)
            return@SettingsCard
        }
        if (ui.busy && flow == null) {
            RcSkeletonRows(listOf(30f, 30f, 30f), rows = 8)
            return@SettingsCard
        }
        if (flow == null) {
            RcNotice("The data flow could not be read.")
            return@SettingsCard
        }
        flow.builtAt?.let { built ->
            val ms = runCatching { java.time.Instant.parse(built).toEpochMilli() }.getOrNull()
            Text(
                "Data age: built ${whenWords(built) ?: built}${ms?.let { ", ${age(nowMs - it)}" } ?: ""}." +
                    (flow.staleError?.let { " Stale: the last rebuild failed ($it)." } ?: ""),
                color = if (flow.staleError != null) c.amber else c.muted, fontSize = 11.sp,
            )
        }
        if (slides.isEmpty()) {
            RcNotice("No flow model has been built yet.")
            return@SettingsCard
        }
        val pager = rememberPagerState { slides.size }
        val scope = rememberCoroutineScope()
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            slides.forEachIndexed { i, s ->
                RcChip(s.name, on = pager.currentPage == i, onClick = { scope.launch { pager.animateScrollToPage(i) } })
            }
        }
        // Consume leftover horizontal drags on the deck so the outer board pager does not swipe away while the deck
        // is touched; the inner pager consumes its own drags first, and only its edge leftovers reach this guard.
        HorizontalPager(
            state = pager,
            modifier = Modifier.fillMaxWidth().pointerInput(Unit) {
                awaitEachGesture {
                    val down = awaitFirstDown(requireUnconsumed = false)
                    var horizontal = false
                    drag(down.id) { change ->
                        val d = change.positionChange()
                        if (!horizontal && abs(d.x) > abs(d.y) && abs(d.x) > viewConfiguration.touchSlop) horizontal = true
                        if (horizontal) change.consume()
                    }
                }
            },
        ) { page ->
            val s = slides[page]
            Column(
                Modifier.fillMaxWidth().padding(vertical = 4.dp).clip(RoundedCornerShape(10.dp)).background(c.card2)
                    .padding(10.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.width(3.dp).height(14.dp).background(c.accent))
                    Spacer(Modifier.width(6.dp))
                    Text(s.name, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                    Text(
                        "${s.sources.size} source${if (s.sources.size == 1) "" else "s"} · ${s.boards.size} board${if (s.boards.size == 1) "" else "s"}",
                        color = c.muted, fontSize = 11.sp, style = Tabular,
                    )
                }
                val sources = s.sources.ifEmpty { listOf("built here") }
                sources.forEach { src ->
                    Text(wrapLabel(src, 34, 2).joinToString("\n"), color = c.fg, fontSize = 11.sp)
                }
                Text("↓", color = c.accent, fontSize = 14.sp)
                Box(
                    Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(c.accentSoft).padding(8.dp),
                    contentAlignment = Alignment.Center,
                ) { Text(s.name, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold) }
                Text("↓", color = c.accent, fontSize = 14.sp)
                if (s.boards.isEmpty()) {
                    Text("no board yet", color = c.muted, fontSize = 11.sp)
                } else s.boards.forEach { b ->
                    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                        Text(b.name, color = c.fg, fontSize = 12.5.sp, modifier = Modifier.weight(1f))
                        if (b.own != null) Text("→ ${b.own}", color = c.muted, fontSize = 11.sp, style = Tabular)
                    }
                }
            }
        }
    }
}

// ── Database more: needs, routes, board inputs ────────────────────────────────────────────────────────────────

@Composable
private fun DatabaseMore(vm: RcViewModel) {
    val c = LocalRc.current
    val details = remember { mutableStateOf(true) }
    val needsUi = laneUi(vm.settings.needs)
    val boardsUi = laneUi(vm.settings.boardInputs)
    val needs: Needs? = needsUi.parsed
    val boards: List<BoardCard>? = boardsUi.parsed

    SettingsCard {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.weight(1f)) {
                SettingHead(
                    "Need catalog",
                    "What a board can ask the store for, the served file that answers it, and how fresh it is. The request log is on the Logs page.",
                )
            }
            if (needs != null) RcButton(if (details.value) "Fold" else "Open", { details.value = !details.value })
        }
        if (needs == null) {
            when {
                needsUi.snapshot?.problem != null -> RcNotice(needsUi.snapshot!!.problem!!.sentence)
                needsUi.busy -> RcSkeletonRows(listOf(30f, 20f, 30f), rows = 2)
                else -> RcNotice("The need catalog could not be read.")
            }
        } else {
            val counts = listOf("fresh", "stale", "missing", "unreadable")
                .filter { (needs.counts[it] ?: 0) > 0 }
                .joinToString(" · ") { "${needs.counts[it]} $it" }
            Text("${needs.catalog.size} needs${if (counts.isNotEmpty()) " · $counts" else ""}", color = c.muted, fontSize = 11.sp, style = Tabular)
            if (details.value) {
                if (needs.readersError != null) {
                    RcNotice("Who reads which need could not be read: ${needs.readersError}")
                }
                needs.catalog.let { rows ->
                    catalogGroups(rows).forEach { group ->
                        var open by remember(group.file) { mutableStateOf(group.open) }
                        Row(
                            Modifier.fillMaxWidth().height(36.dp).clickable { open = !open },
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(if (open) "▾ ${group.file}" else "▸ ${group.file}", color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.Medium)
                            Spacer(Modifier.width(8.dp))
                            Text(countWords(group.rows), color = c.muted, fontSize = 11.sp, style = Tabular, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                        if (open) group.rows.forEach { row ->
                            Column(Modifier.fillMaxWidth().padding(vertical = 3.dp)) {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Text(row.need, color = c.fg, fontSize = 12.5.sp, modifier = Modifier.weight(1f))
                                    RcChip(row.state, tone = when (row.state) {
                                        "fresh" -> "pos"; "stale" -> "amber"; else -> "neg"
                                    })
                                }
                                val lag = lagWords(row)
                                val readBy = (row.declared.map { "$it (own)" } + row.planned.map { "$it (planned)" })
                                val bits = buildList {
                                    if (lag != null) add(lag)
                                    add(freshRule(row))
                                    add("${row.kind ?: "—"} · ${row.table ?: "—"} · ${row.dataset ?: "several datasets"}")
                                    add("newest ${row.newestDay ?: "—"} · rows ${row.rows?.let(::fmtNum) ?: "—"}${row.keys?.let { " · ${fmtNum(it)} keys" } ?: ""}")
                                    add(if (readBy.isEmpty()) "no board yet" else readBy.joinToString(", "))
                                    if (row.askParam != null) add("asked by ${row.askParam}${if (row.askRequired) " (required)" else ""}")
                                    if (row.error != null) add("error: ${row.error}")
                                }
                                Text(bits.joinToString(" · "), color = if (row.error != null) c.neg else c.muted, fontSize = 11.sp)
                            }
                            HorizontalDivider(color = c.border)
                        }
                    }
                }
                Spacer(Modifier.height(6.dp))
                SettingHead("Routes", "${needs.routes.size} routes · read-only")
                needs.routes.forEach { r ->
                    Row(Modifier.fillMaxWidth().padding(vertical = 2.dp)) {
                        Text(r.method, color = c.accent, fontSize = 11.sp, style = Tabular, modifier = Modifier.width(44.letters))
                        Column(Modifier.weight(1f)) {
                            Text(r.path, color = c.fg, fontSize = 11.sp)
                            if (r.what.isNotEmpty()) Text(r.what, color = c.muted, fontSize = 11.sp)
                            r.example?.let { Text("Try: $it", color = c.muted, fontSize = 11.sp) }
                        }
                    }
                }
            }
        }
    }

    SettingsCard {
        SettingHead("Board inputs", "What each board reads and its inputs at the values its next run uses; a saved value says its default.")
        if (boards == null) {
            when {
                boardsUi.snapshot?.problem != null -> RcNotice(boardsUi.snapshot!!.problem!!.sentence)
                boardsUi.busy -> RcSkeletonRows(listOf(30f, 20f, 30f), rows = 2)
                else -> RcNotice("Board inputs could not be read.")
            }
        } else {
            Text("${boards.size} boards", color = c.muted, fontSize = 11.sp, style = Tabular)
            boards.forEach { card ->
                var open by remember(card.key) { mutableStateOf(false) }
                Row(
                    Modifier.fillMaxWidth().height(36.dp).clickable { open = !open },
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(if (open) "▾ ${card.label}" else "▸ ${card.label}", color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.Medium)
                    Spacer(Modifier.width(8.dp))
                    card.asOf?.let { Text("as of ${whenWords(it) ?: it}", color = c.muted, fontSize = 11.sp, style = Tabular) }
                }
                if (open) {
                    if (card.reads.isNotEmpty()) {
                        card.reads.forEach { r ->
                            Text(
                                "${r.from} · ${r.name ?: "—"}${if (r.planned) " (planned)" else ""} · ${r.table ?: "—"} · ${r.to ?: r.note ?: "—"}",
                                color = c.fg, fontSize = 11.sp,
                            )
                        }
                    }
                    KVLine("Price basis", card.priceBasis?.ifEmpty { null } ?: "—")
                    if (card.window.isNotEmpty()) {
                        KVLine("Window", card.window.entries.joinToString(" · ") { "${it.key.replace('_', ' ')} ${it.value}" })
                    }
                    card.params.forEach { Text("• $it", color = c.muted, fontSize = 11.sp) }
                    stateNote(card)?.let { n ->
                        if (n.negative) RcNotice(n.text) else RcBanner(n.text, c.amber, c.amberSoft)
                    }
                    card.funnelSteps.forEach { st ->
                        Row(Modifier.fillMaxWidth().height(24.dp), verticalAlignment = Alignment.CenterVertically) {
                            Text(
                                (if (st.kind == "note") "⚠ " else "") + (st.label ?: st.key ?: "") +
                                    (if (st.byDesign) " (by design)" else ""),
                                color = c.fg, fontSize = 11.sp, modifier = Modifier.weight(1f),
                            )
                            Text(st.count?.let(::fmtNum) ?: "—", color = c.fg, fontSize = 11.sp, style = Tabular)
                        }
                    }
                    card.settings?.let { s ->
                        listOf("Inputs" to s.inputs, "Fine tuning" to s.fine).forEach { (title, fields) ->
                            if (fields.isNotEmpty()) {
                                Text(title, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                                fields.forEach { f ->
                                    Column(Modifier.fillMaxWidth().padding(vertical = 2.dp)) {
                                        KVLine(f.label ?: f.key, fieldValue(f))
                                        if (f.overridden) {
                                            Text("custom (default ${fieldValue(f, f.defaultValue)})", color = c.muted, fontSize = 11.sp)
                                        }
                                        if (f.range != null) Text(f.range!!, color = c.muted, fontSize = 11.sp)
                                    }
                                }
                            }
                        }
                        if (s.derivedLabel != null) {
                            Text("${s.derivedLabel}: ${s.derivedValue ?: "—"} (read-only)", color = c.muted, fontSize = 11.sp)
                        }
                    }
                    HorizontalDivider(color = c.border)
                }
            }
        }
    }
}
