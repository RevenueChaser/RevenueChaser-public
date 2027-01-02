package com.revenuechaser.v2.ui

import androidx.compose.foundation.background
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
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import java.net.URLEncoder

/*
 * The Investors, ETFs, Congress and Insiders tabs of SEC 13F on the phone (the board's plan, section 5): the web's four tabs with a card
 * for each row. Each is a live read of the store through `Sec13fState`; every figure and sentence is `Sec13fTabs.kt`.
 */

/** What the tabs ask: an answer of the dashboard by its path, one investor type of a run, and the company names. */
class F13Asks(
    val lookup: suspend (String) -> F13Got = { F13Got.Ready(null) },
    val type: suspend (F13Run, String) -> F13Got = { _, _ -> F13Got.Ready(null) },
    val names: suspend () -> Map<String, String> = { emptyMap() },
)

private fun enc(s: String) = URLEncoder.encode(s, "UTF-8").replace("+", "%20")

/** A value once it has stood still for [ms]. */
@Composable
internal fun <T> settled(value: T, ms: Long): T {
    var still by remember { mutableStateOf(value) }
    LaunchedEffect(value) {
        if (still != value) delay(ms)
        still = value
    }
    return still
}

/** An answer as it is drawn: while the next one is [loading], [body] is still the one before. */
class F13Answer<T>(val body: T?, val loading: Boolean, val failed: String?, val again: () -> Unit)
private class Taken<T>(val key: Any, val body: T?, val failed: String?)

/** Reads the answer of [key], and again for another key; nothing is asked for null. */
@Composable
internal fun <T : Any> rememberAnswer(key: Any?, read: suspend () -> F13Got, parse: (JsonObject) -> T): F13Answer<T> {
    var taken by remember { mutableStateOf<Taken<T>?>(null) }
    var retrying by remember { mutableStateOf(false) }
    var tries by remember { mutableIntStateOf(0) }
    LaunchedEffect(key, tries) {
        if (key == null || (taken?.key == key && !retrying)) return@LaunchedEffect
        val got = read()
        taken = when (got) {
            is F13Got.Failed -> Taken(key, null, got.detail)
            is F13Got.Ready -> withContext(Dispatchers.Default) { runCatching { got.body?.let(parse) } }.fold({ Taken(key, it, null) }, { Taken(key, null, "it is not readable") })
        }
        retrying = false
    }
    val here = taken?.takeIf { it.key == key && !retrying }
    return F13Answer(taken?.body, here == null, here?.failed) { retrying = true; tries++ }
}

private fun <T : Any> LazyListScope.answer(a: F13Answer<T>, loading: String, none: String, failed: String, content: LazyListScope.(T) -> Unit) {
    if (a.failed != null) return item { RcNotice("$failed (${a.failed}).", "Try again", a.again) }
    if (!a.loading && a.body == null) return item { RcNotice(none) }
    if (a.loading) item { CoPanel { CoQuiet(loading) } }
    a.body?.let { content(it) }
}

/** How one list is sorted and how much of it is drawn. */
private class Listing(val first: Sort, show: Int) {
    var sort by mutableStateOf(first)
    var show by mutableIntStateOf(show)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun F13OtherTab(
    ui: F13UiState, run: F13Run?, congress: F13Answer<F13Congress>, insiders: F13Answer<F13Insiders>, asks: F13Asks, onList: (String) -> Boolean, onWatch: (String) -> Unit, asof: String?, onAgain: () -> Unit, banners: @Composable () -> Unit,
) {
    val c = LocalRc.current
    var sorting by remember { mutableStateOf<Pair<List<ScreenColumn>, Listing>?>(null) }
    val row: @Composable (F13Drawn) -> Unit = { F13RowCard(it, it.symbol?.let(onList) == true) { it.symbol?.let(onWatch) } }
    val onSort = { columns: List<ScreenColumn>, l: Listing -> sorting = columns to l }
    val body = when (ui.place.tab) {
        "Investors" -> if (ui.place.group) groupTab(ui, run, asks, asof, onAgain) else filerTab(ui, asks, row, onSort)
        "ETFs" -> etfTab(ui, asks, row, onSort)
        "Insiders" -> insidersTab(ui, insiders, asks, row, onSort)
        else -> congressTab(ui, congress, row, onSort)
    }
    val under = if (ui.place.tab == "Investors") investorsCards(asks) else null
    // Another tab starts at its top.
    key(ui.place.tab, ui.place.group) {
        LazyColumn(Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item { banners() }
            body()
            under?.invoke(this)
            item { Spacer(Modifier.height(8.dp)) }
        }
    }
    sorting?.let { (columns, l) ->
        ModalBottomSheet(onDismissRequest = { sorting = null }, containerColor = c.card) { SortSheet(columns, l.sort.takeIf { it != l.first }) { l.sort = it ?: l.first } }
    }
}

// ── Investors ──

@Composable
private fun ModeChoice(ui: F13UiState) = RcSegmented(listOf("filer" to "Filer", "group" to "Group"), if (ui.place.group) "group" else "filer", Modifier) { ui.place = ui.place.copy(group = it == "group") }

@Composable
private fun filerTab(ui: F13UiState, asks: F13Asks, row: @Composable (F13Drawn) -> Unit, onSort: (List<ScreenColumn>, Listing) -> Unit): LazyListScope.() -> Unit {
    val cik = ui.place.filer ?: ui.defaults.filer
    val window = ui.place.window
    val got = rememberAnswer(cik to window, { asks.lookup("v2/filers/${enc(cik)}?quarters=$window") }, ::F13Filer)
    val names by produceState(emptyMap<String, String>()) { value = asks.names() }
    val list = remember(cik) { Listing(Sort("value", true), 10) }
    val rows = remember(got.body, list.sort) { f13Ranked(got.body?.rows.orEmpty(), list.sort) }
    val mark = ui.mark
    val chart = remember(got.body, mark) { got.body?.let { d -> d.series?.let { f13Holdings(it, "Top holdings over time", d.note, mark) } } }
    return {
        item {
            CoPanel {
                ModeChoice(ui)
                F13Finder("Find a 13F filer by name or CIK", 2, "filers", asks, ::f13FoundFilers, "No filer found.") { ui.pick("filer", it) }
                RcSegmented(F13_WINDOWS, window, Modifier) { ui.place = ui.place.copy(window = it) }
            }
        }
        answer(got, "Loading the filer…", "No 13F holdings stored for this filer.", "The filer could not be loaded") { d ->
            item { CoPanel { RcTitle(d.name); F13Tiles(d.tiles) } }
            item { CoPanel { if (chart == null) CoQuiet(d.note) else F13Chart(chart, 160.dp) } }
            item { StyleCard(d) }
            item {
                ListHead("Holdings${d.period?.let { ", ${f13QuarterOf(it)}" } ?: ""}", if (d.rows.isEmpty()) "No named holding in a settled quarter."
                else "Its largest named holdings in the newest settled quarter; shares against the quarter before ($DASH where the name was not among that quarter's stored largest). Dotted line: the build corrected the number; what was filed stands under it.", F13_FILER_COLUMNS, list, onSort, d.rows.isNotEmpty())
            }
            drawn("holding", rows, list, 10) { row(if (names[it.title].isNullOrEmpty()) it else it.named(names.getValue(it.title))) }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun StyleCard(d: F13Filer) = CoPanel {
    RcTitle("Style profile")
    CoQuiet("Measured from our own 13F history, not a label we import.")
    if (d.style.isEmpty()) Text("No style row: the filer is not in the newest settled quarter, or holds too few names.", color = LocalRc.current.fg, fontSize = 12.5.sp)
    else Column { d.style.forEach { (label, value, note) -> F13Line2(label, value, "zero", note) } }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), itemVerticalAlignment = Alignment.CenterVertically) {
        CoQuiet("Unusual Whales tags: ${if (d.tags.isEmpty()) "none" else ""}")
        d.tags.forEach { Chip(it, LocalRc.current.fg, LocalRc.current.card2) }
    }
}

@Composable
private fun groupTab(ui: F13UiState, run: F13Run?, asks: F13Asks, asof: String?, onAgain: () -> Unit): LazyListScope.() -> Unit {
    val types = run?.head?.types.orEmpty()
    val tag = ui.place.type?.takeIf { t -> types.any { it.tag == t } } ?: ui.defaults.type
    val read = rememberAnswer(run?.let { it to tag }, { asks.type(run!!, tag) }, ::F13Group)
    // A newer run is looked for again too.
    val got = F13Answer(read.body, read.loading, read.failed) { onAgain(); read.again() }
    val mark = ui.mark
    val d = got.body
    val holdings = remember(d, mark) { d?.holdings?.let { f13Holdings(it, "Top holdings: ${d.label}", d.note, mark) } }
    val sectors = remember(d, mark) { d?.sectors?.let { f13Sectors(it, mark) }.orEmpty() }
    val flow = remember(d, mark) { d?.flow?.let { f13Flow(it, d.label, mark) }.orEmpty() }
    return {
        item {
            CoPanel {
                ModeChoice(ui)
                if (types.isNotEmpty()) Labelled("Investor type") {
                    F13Menu(types.map { Triple(it.tag, it.label + (it.filers?.let { n -> " (${coWhole(n)})" } ?: ""), it.filers != 0) }, tag) { ui.pick("type", it) }
                }
            }
        }
        if (run == null) item { RcNotice("The board's own rows are not here: the groups come with them. The other tabs are read live.") }
        else answer(got, "Loading the investor type…", "Nothing stored yet.", "The investor type did not load") {
            if (holdings == null) return@answer item { RcNotice(it.note) }
            item { CoPanel { F13Chart(holdings, 160.dp) } }
            if (sectors.isNotEmpty()) item {
                CoPanel {
                    RcTitle("${it.label}: share of the 13F portfolio by sector")
                    CoQuiet("Per quarter, every chart on one scale; the number is the last settled quarter's.${asof?.let { " Data as of $it." } ?: ""}")
                    sectors.chunked(2).forEach { pair ->
                        F13Columns(2, pair) { F13Chart(it, 64.dp) }
                    }
                }
            }
            items(flow, key = { it.title }) { CoPanel { F13Chart(it) } }
        }
    }
}

/** The two cards v1 draws under both. */
@Composable
private fun investorsCards(asks: F13Asks): LazyListScope.() -> Unit {
    var typed by remember { mutableStateOf("") }
    val query = settled(typed.trim(), 250)
    val reported = rememberAnswer(query, { asks.lookup("reported_by?q=${enc(query)}") }, ::F13Reported)
    val reveals = rememberAnswer("reveals", { asks.lookup("reveals") }, ::f13Reveals)
    return {
        item {
            CoPanel {
                RcTitle("Reported by another manager")
                RcField(typed, "Search a filer or manager", { typed = it }, Modifier.fillMaxWidth())
                CardAnswer(reported, "Loading the filers…", "Nothing stored yet.", "The filers did not load") { d ->
                    if (!reported.loading) CoQuiet(d.caption(query))
                    if (d.rows.isNotEmpty()) F13List(listOf("Filer", "Also reported by"), d.rows)
                }
                CoQuiet(
                    "A combination report holds only part of the filer’s book: other managers report the rest. The other names come from its cover page. On a plain holdings report, that list only names who else files, not how much. " +
                        "Filers that send a 13F notice instead of a report are not here yet; they follow with the 13F-NT fetch.",
                )
            }
        }
        item {
            CoPanel {
                RcTitle("Late reveals (confidential treatment ended)")
                CoQuiet("A filer that left holdings out in confidence later filed a new-holdings amendment after the deadline. The amendment's own lines are what it revealed.")
                CardAnswer(reveals, "Loading the late reveals…", "None stored yet.", "The late reveals did not load") { rows ->
                    if (rows.isEmpty()) CoQuiet("None stored yet.") else F13List(listOf("Filer", "Held / revealed", "Value"), rows)
                }
            }
        }
    }
}

/** An answer inside a card. */
@Composable
private fun <T : Any> CardAnswer(a: F13Answer<T>, loading: String, none: String, failed: String, content: @Composable (T) -> Unit) {
    if (a.failed != null) {
        CoQuiet("$failed (${a.failed}).", LocalRc.current.neg)
        return RcButton("Try again", a.again)
    }
    if (a.loading) CoQuiet(loading) else if (a.body == null) CoQuiet(none)
    a.body?.let { content(it) }
}

// ── ETFs ──

private const val NPORT =
    "From the fund's quarterly SEC Form N-PORT report: long stock positions only, the lines of one security added up. The ticker is the one 13F uses for the CUSIP in that quarter; a holding with no US ticker (a foreign or private share) shows its name, ISIN and country. Value is the whole fund series (every share class); weight is the share of its net assets. SPY, QQQ, DIA and MDY are unit trusts and file no N-PORT."

@Composable
private fun etfTab(ui: F13UiState, asks: F13Asks, row: @Composable (F13Drawn) -> Unit, onSort: (List<ScreenColumn>, Listing) -> Unit): LazyListScope.() -> Unit {
    val etf = ui.place.etf ?: ui.defaults.etf
    val quarter = ui.place.etfQuarter
    val got = rememberAnswer(etf to quarter, { asks.lookup("etfs/${enc(etf)}${quarter?.let { "?quarter=${enc(it)}" } ?: ""}") }, ::F13Etf)
    val list = remember(got.body?.etf, got.body?.quarter) { Listing(Sort("value", true), 40) }
    val rows = remember(got.body, list.sort) { f13Ranked(got.body?.holdings.orEmpty(), list.sort) }
    val soldList = remember(got.body?.etf, got.body?.quarter) { Listing(Sort("value", true), 0) }
    val sold = remember(got.body, soldList.sort) { f13Ranked(got.body?.sold.orEmpty(), soldList.sort) }
    // The quarters stay while another one of the same ETF is read.
    val known = got.body?.takeIf { it.etf.equals(etf, ignoreCase = true) }
    return {
        item {
            CoPanel {
                F13Finder("Find an ETF by ticker or name", 1, "etfs", asks, ::f13FoundEtfs, "No ETF found.") { ui.pick("etf", it) }
                known?.let { d ->
                    Labelled("Quarter") { F13Menu(d.quarters.map { (q, day) -> Triple(q, "$q ($day)", true) }, quarter ?: d.quarter) { ui.place = ui.place.copy(etfQuarter = it) } }
                }
            }
        }
        answer(got, "Loading $etf…", "No N-PORT holdings stored for $etf.", "The ETF could not be loaded") { d ->
            item { CoPanel { RcTitle(f13EtfName(d.etf, d.name)); F13Tiles(d.tiles) } }
            item { ListHead("Holdings, ${d.quarter}", "${d.positions} stock positions; ${d.noTicker} with no US ticker.", F13_ETF_COLUMNS, list, onSort, d.holdings.isNotEmpty()) }
            drawn("etf", rows, list, 40, row)
            item { CoPanel { CoQuiet(NPORT) } }
            item {
                val note = if (d.sold.isNotEmpty()) "The largest holdings of the quarter before that are gone." else if (d.compared) "None." else "The first quarter held: nothing to compare."
                ListHead("Sold out this quarter", note, F13_SOLD_COLUMNS, soldList, onSort, d.sold.isNotEmpty())
            }
            items(sold, key = { "sold-${it.id}" }) { row(it) }
        }
    }
}

// ── Congress ──

private const val LAW =
    "From the Periodic Transaction Reports of the House Clerk and the Senate eFD. A report is due within 45 days of the trade, and many are late. Amounts are the bands on the report, not exact figures. Sometimes the owner is a spouse or a child, or an adviser made the trade. A trade that a later report changes is listed under both. The Senate site may refuse a link opened outside the US. The law forbids commercial use of these reports (5 U.S.C. § 13107(c))."
private const val STEP = 50

@Composable
private fun congressTab(ui: F13UiState, got: F13Answer<F13Congress>, row: @Composable (F13Drawn) -> Unit, onSort: (List<ScreenColumn>, Listing) -> Unit): LazyListScope.() -> Unit {
    val query = settled(ui.place.congressQuery, 150)
    val list = remember { Listing(Sort("filed", true), STEP) }
    // Another search starts at its first rows and keeps the sort.
    LaunchedEffect(query) { list.show = STEP }
    val found = remember(got.body, query) { got.body?.matching(query).orEmpty() }
    val rows = remember(found, list.sort) { f13Ranked(found, list.sort) }
    var paper by remember { mutableStateOf(false) }
    return {
        item {
            CoPanel {
                RcTitle("Trades by members of Congress")
                RcField(ui.place.congressQuery, "Search a ticker, company or member", { ui.place = ui.place.copy(congressQuery = it.take(F13_TEXT_MAX)) }, Modifier.fillMaxWidth())
                got.body?.let { d ->
                    CoQuiet(d.caption(found.size, query))
                    if (rows.isNotEmpty()) Row { RcButton(sortLabel(F13_CONGRESS_COLUMNS, list.sort), { onSort(F13_CONGRESS_COLUMNS, list) }) }
                }
            }
        }
        answer(got, "Loading the trades…", "No trade to list.", "The Congress trades could not be read") { d ->
            items(rows.take(list.show), key = { "trade-${it.id}" }) { row(it) }
            val left = rows.size - list.show
            if (left > 0) item { RcButton("Show ${minOf(STEP, left)} more of ${coWhole(rows.size)}", { list.show += STEP }, Modifier.fillMaxWidth()) }
            if (d.paper.isNotEmpty()) {
                item { RcButton("${if (paper) "▾" else "▸"}  Paper or scanned reports, not read (${d.paper.size})", { paper = !paper }, Modifier.fillMaxWidth()) }
                if (paper) item { CoPanel { d.paper.forEach { (who, report) -> Reported(who, report) } } }
            }
        }
        item { CoPanel { CoQuiet(LAW) } }
    }
}

// ── Insiders ──

private const val FORM4 =
    "From the officers', directors' and 10% owners' Form 4 filings, due within two business days of the trade. One row per insider, day and kind of trade. All adds the grants, option exercises, shares kept for tax, gifts and the like. Shares and prices as filed, before any later split; the price is the average of the day."

@Composable
private fun insidersTab(ui: F13UiState, got: F13Answer<F13Insiders>, asks: F13Asks, row: @Composable (F13Drawn) -> Unit, onSort: (List<ScreenColumn>, Listing) -> Unit): LazyListScope.() -> Unit {
    val query = settled(ui.place.insiderQuery, 150)
    val all = ui.place.insidersAll
    val names by produceState(emptyMap<String, String>()) { value = asks.names() }
    val list = remember { Listing(Sort("filed", true), STEP) }
    // Another search starts at its first rows and keeps the sort.
    LaunchedEffect(query, all) { list.show = STEP }
    val found = remember(got.body, query, all, names) { got.body?.matching(query, all, names).orEmpty() }
    val rows = remember(found, list.sort) { f13Ranked(found, list.sort) }
    return {
        item {
            CoPanel {
                RcTitle("Trades by insiders")
                RcSegmented(listOf("sided" to "Buys and sales", "all" to "All"), if (all) "all" else "sided", Modifier) { ui.place = ui.place.copy(insidersAll = it == "all") }
                RcField(ui.place.insiderQuery, "Search a ticker, company or insider", { ui.place = ui.place.copy(insiderQuery = it.take(F13_TEXT_MAX)) }, Modifier.fillMaxWidth())
                got.body?.let { d ->
                    CoQuiet(d.caption(found, query))
                    if (rows.isNotEmpty()) Row { RcButton(sortLabel(F13_INSIDER_COLUMNS, list.sort), { onSort(F13_INSIDER_COLUMNS, list) }) }
                }
            }
        }
        answer(got, "Loading the trades…", "No trade to list.", "The insiders' trades could not be read") {
            items(rows.take(list.show), key = { "insider-${it.id}" }) { r -> row(names[r.title]?.ifEmpty { null }?.let(r::named) ?: r) }
            val left = rows.size - list.show
            if (left > 0) item { RcButton("Show ${minOf(STEP, left)} more of ${coWhole(rows.size)}", { list.show += STEP }, Modifier.fillMaxWidth()) }
        }
        item { CoPanel { CoQuiet(FORM4) } }
    }
}

/** Who, and the report as a link where its address is one of the two official ones. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Reported(who: String, report: Pair<String, String?>, after: String = "") {
    val c = LocalRc.current
    val uri = LocalUriHandler.current
    val (text, url) = report
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), itemVerticalAlignment = Alignment.CenterVertically) {
        CoQuiet(who)
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (url == null) CoQuiet(text)
            else Box(Modifier.height(28.dp).clickable(onClickLabel = "Open the report") { runCatching { uri.openUri(url) } }, contentAlignment = Alignment.Center) { CoQuiet("$text ↗", c.accent) }
            CoQuiet(after)
        }
    }
}

// ── what the tabs share ──

@Composable
private fun Labelled(label: String, content: @Composable () -> Unit) = Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
    CoQuiet(label)
    content()
}

@Composable
private fun F13Tiles(tiles: List<Pair<String, String>>) = tiles.chunked(2).forEach { pair -> F13Columns(2, pair) { (label, value) -> F13Figure(label, value, "zero", null) } }

@Composable
private fun ListHead(title: String, note: String, columns: List<ScreenColumn>, l: Listing, onSort: (List<ScreenColumn>, Listing) -> Unit, sorts: Boolean) = CoPanel {
    RcTitle(title)
    CoQuiet(note)
    if (sorts) Row { RcButton(sortLabel(columns, l.sort), { onSort(columns, l) }) }
}

/** The first rows of a list with v1's press under it: the first [top], or all. */
private fun LazyListScope.drawn(id: String, rows: List<F13Drawn>, l: Listing, top: Int, row: @Composable (F13Drawn) -> Unit) {
    items(rows.take(l.show), key = { "$id-${it.id}" }) { row(it) }
    if (rows.size > top) item {
        val all = l.show > top
        RcButton(if (all) "Show top $top" else "Show all ${coWhole(rows.size)}", { l.show = if (all) top else rows.size }, Modifier.fillMaxWidth())
    }
}

/** A choice of many: a button with the pick, and the list under it. Each option says whether it can be taken.
 * [shown] is what the closed button says where the picked line is too long for one. */
@Composable
internal fun F13Menu(options: List<Triple<String, String, Boolean>>, picked: String, shown: String? = null, onPick: (String) -> Unit) {
    val c = LocalRc.current
    var open by remember { mutableStateOf(false) }
    Box {
        RcButton("${shown ?: options.firstOrNull { it.first == picked }?.second ?: picked} ▾", { open = true })
        DropdownMenu(expanded = open, onDismissRequest = { open = false }, containerColor = c.card) {
            options.forEach { (key, label, can) ->
                DropdownMenuItem(text = { Text(label, color = if (key == picked) c.accent else if (can) c.fg else c.muted, fontSize = 12.5.sp) }, onClick = { open = false; onPick(key) }, enabled = can)
            }
        }
    }
}

/** v1's picker: what it finds comes 250 ms after the last key; a pick empties the box, for the card below says what is picked. */
@Composable
private fun F13Finder(placeholder: String, min: Int, path: String, asks: F13Asks, read: (JsonObject) -> List<Triple<String, String, String>>, none: String, onPick: (String) -> Unit) {
    val c = LocalRc.current
    var typed by remember { mutableStateOf("") }
    val text = typed.trim()
    val asked = settled(text, 250)
    val got = rememberAnswer(asked.takeIf { it.length >= min }, { asks.lookup("$path?q=${enc(asked)}") }, read)
    RcField(typed, placeholder, { typed = it }, Modifier.fillMaxWidth())
    if (text.length < min || asked != text || got.loading) return
    val found = got.body.orEmpty()
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(c.card2)) {
        found.forEach { (id, label, detail) ->
            Row(
                Modifier.fillMaxWidth().heightIn(min = 36.dp).clickable { typed = ""; onPick(id) }.padding(horizontal = 10.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(label, color = c.bright, fontSize = 12.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                Text(detail, color = c.muted, fontSize = 12.sp, style = Tabular)
            }
        }
        val foot = if (got.failed != null) "The search did not answer (${got.failed})." else if (found.isEmpty()) none else null
        foot?.let { Text(it, color = c.muted, fontSize = 11.5.sp, modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp)) }
    }
}

/** A row of a tab's list: who it is, its figures two or three to a line, and what stands under them. */
@Composable
private fun F13RowCard(r: F13Drawn, onList: Boolean, onWatch: () -> Unit) {
    val c = LocalRc.current
    CoPanel {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (r.symbol != null) RcSymbolTile(r.symbol, onList = onList, onOpen = onWatch)
            Column(Modifier.weight(1f)) {
                Text(r.title, color = c.bright, fontSize = 14.sp, lineHeight = 19.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (r.sub.isNotEmpty()) Text(r.sub, color = c.muted, fontSize = 12.sp, lineHeight = 16.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            r.tag?.let { Chip(it, c.amber, c.amberSoft) }
        }
        val n = if (r.figures.size == 4) 2 else 3
        r.figures.chunked(n).forEach { line -> F13Columns(n, line) { F13Figure(it.label, it.text, it.tone, (it.filed ?: it.under)?.let { said -> said to "zero" }, it.filed != null) } }
        r.link?.let { Reported(r.foot, it, r.after) }
    }
}
