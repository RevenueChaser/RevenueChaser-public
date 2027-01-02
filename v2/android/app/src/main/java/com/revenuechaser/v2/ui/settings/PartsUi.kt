package com.revenuechaser.v2.ui.settings

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.repo.JobEnd
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.repo.fmtNum
import com.revenuechaser.v2.ui.LocalRc
import com.revenuechaser.v2.ui.RcBanner
import com.revenuechaser.v2.ui.RcButton
import com.revenuechaser.v2.ui.RcNotice
import com.revenuechaser.v2.ui.RcRawError
import com.revenuechaser.v2.ui.RcSkeletonRows
import com.revenuechaser.v2.ui.Tabular
import com.revenuechaser.v2.ui.Text

/** What a part can ask of the door: the example rows, a stock filter's switch, the folders' recount, the gateway's login
 * address, and another read of the parts. */
class PartPresses(
    val sample: (String, Boolean, (Result<Sample>) -> Unit) -> Unit = { _, _, _ -> },
    val filter: (String, Boolean, (String?) -> Unit) -> Unit = { _, _, _ -> },
    val recount: ((String) -> Unit, (JobEnd) -> Unit) -> Unit = { _, _ -> },
    val login: ((Result<String>) -> Unit) -> Unit = {},
    val reread: () -> Unit = {},
)

@Composable
internal fun Dim(text: String, color: Color = LocalRc.current.muted) = Text(text, color = color, fontSize = 11.sp, style = Tabular)

/** A line that opens what stands under it; its state outlives the scroll, not the screen. */
@Composable
internal fun Fold(title: String, words: String, id: String = title, body: @Composable () -> Unit) {
    val c = LocalRc.current
    var open by rememberSaveable(id) { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth()) {
        Column(Modifier.fillMaxWidth().heightIn(min = 36.dp).clickable { open = !open }.padding(vertical = 4.dp), verticalArrangement = Arrangement.Center) {
            Text("${if (open) "▾" else "▸"} $title", color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.Medium)
            if (words.isNotEmpty()) Dim(words)
        }
        if (open) Column(Modifier.fillMaxWidth().padding(start = 10.dp, bottom = 8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) { body() }
        HorizontalDivider(color = c.border)
    }
}

/** A label over its words, for a path or a list that needs the whole width. */
@Composable
private fun Stack(label: String, words: String) {
    Column(Modifier.fillMaxWidth()) {
        Dim(label)
        Text(words, color = LocalRc.current.fg, fontSize = 12.5.sp)
    }
}

/** What stands in a part's place while it has nothing to show. */
@Composable
private fun PartGap(what: String, snapshot: Snapshot?, busy: Boolean) = when {
    snapshot?.problem != null -> RcNotice(snapshot.problem.sentence)
    busy || snapshot == null -> RcSkeletonRows(listOf(30f, 20f, 30f), rows = 2)
    else -> RcNotice("$what could not be read.")
}

/** The time the numbers of a section are from, what the section holds, and v1's strip once they are an hour old. */
@Composable
fun ReadLine(age: PartAge?, nowMs: Long, help: String, onRefresh: () -> Unit) {
    val c = LocalRc.current
    SettingsCard {
        if (age != null && age.stale(nowMs)) {
            RcBanner("Stale: these numbers are from ${age.clock(nowMs)}", c.amber, c.amberSoft)
            RcButton("Refresh", onRefresh)
        }
        age?.staleError?.let { RcRawError("The last rebuild failed", it, c.neg) }
        Fold("What am I looking at?", age?.let { "Read ${it.clock(nowMs)} (Amsterdam)" } ?: "") { Text(help, color = c.fg, fontSize = 12.5.sp) }
    }
}

const val DATABASE_HELP = "What the data is and where it goes: the ticker lookup, the data flow from each source through the served files to the boards, " +
    "then each served file with its build steps, the boards that read it and example rows. Under it sit the need catalog, the routes and the board inputs. " +
    "Nothing here starts a job, and no press here calls a provider. After $STALE_MINUTES minutes a strip on top says the numbers are old."
const val FETCH_HELP = "The jobs, the build queue, each dataset with its Request, Pause and Resume, and the timers. Under them, what v1 keeps here: the IBKR " +
    "gateway, the count of the HDD folders, the stock filter of each board, and for each served file the coverage, the open problems and the last three runs, " +
    "then the universe and the fills. A Request and a Fill may call their provider. After $STALE_MINUTES minutes a strip on top says the numbers are old."

// ── The Database section: serving builds, served files, board files ────────────────────────────────────────────────

@Composable
fun FileParts(part: FilesPart?, snapshot: Snapshot?, busy: Boolean, presses: PartPresses) {
    SettingsCard {
        SettingHead("Serving builds", "How each served file got its last build: on a copy of the live file or built whole, the audit's last round, and the keys still owed a rebuild.")
        when {
            part == null -> PartGap("Serving builds", snapshot, busy)
            part.builds.isEmpty() -> Dim("no served file has been built yet")
            else -> {
                Dim(part.buildsLine)
                part.builds.forEach { BuildLine(it) }
            }
        }
    }
    SettingsCard {
        SettingHead("Served files", "Each file from its source to the SSD: the build steps, the boards that read it, and its tables with a few example rows.")
        if (part == null) PartGap("Served files", snapshot, busy)
        else part.files.forEach { f -> Fold(f.name, "${f.words} · ${f.readersLine}") { ServedFileBody(f, presses) } }
    }
    SettingsCard {
        SettingHead("Board files", "The file each board writes for itself, its tables and columns, and the boards that also read it.")
        if (part == null) return@SettingsCard PartGap("Board files", snapshot, busy)
        Dim(part.boardLine)
        part.boardFiles.forEach { b ->
            Fold(b.name, b.words) {
                Stack("Path", b.path)
                if (b.also.isNotEmpty()) Stack("Also read by", b.also.joinToString(", "))
                b.tables.forEach { t -> Stack(t.name, t.columns.joinToString(" · ") { "${it.name} ${it.type}" }) }
            }
        }
    }
}

@Composable
private fun BuildLine(b: ServingBuild) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth().padding(vertical = 3.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(b.file, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.Medium, modifier = Modifier.weight(1f))
            Text(b.built, color = c.fg, fontSize = 12.5.sp, style = Tabular)
        }
        Dim("${b.mode} · Parquet ${b.parquet}")
        Dim("audit ${b.audit}")
        b.auditFound?.let { Dim(it, if (b.differs) c.amber else c.pos) }
        b.owed?.let { Dim("$it keys owed a rebuild", c.amber) }
    }
    HorizontalDivider(color = c.border)
}

@Composable
private fun ServedFileBody(f: ServedFile, presses: PartPresses) {
    val c = LocalRc.current
    Stack("File", f.path)
    Stack("Raw", f.raw)
    Stack("Parquet", f.parquet)
    Dim("folder counts ${f.walked}")
    f.steps.forEach { s ->
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(c.card2).padding(8.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(s.title, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.Medium)
            Dim("${s.dataset} · ${s.state}")
            Text("from ${s.from}", color = c.fg, fontSize = 12.5.sp)
            s.limits?.let { Dim(it) }
            Dim("HDD raw ${s.raw} · HDD Parquet ${s.parquet}")
            Dim("${s.build} · ${s.checked}")
            Text("writes ${s.writes}", color = c.fg, fontSize = 12.5.sp)
        }
    }
    Text("Boards that read it", color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
    if (f.readers.isEmpty()) Dim("no board reads it yet")
    f.readers.forEach { r ->
        Column(Modifier.fillMaxWidth()) {
            Text("${r.board}${if (r.planned) " (planned)" else ""}", color = c.fg, fontSize = 12.5.sp, fontWeight = FontWeight.Medium)
            Dim("${r.group} · tables ${r.tables}")
            Dim("needs ${r.needs} · writes ${r.writes ?: "—"} · also reads ${r.alsoReads}")
        }
    }
    Text("Tables", color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
    f.tables.forEach { t -> Fold(t.name, "${t.columns.size} columns${if (t.sampled) " · example rows" else ""}") { TableBody(f.name, t, presses) } }
}

/** One table: a block a column, its example values under it, read when the fold opens and again on the press. */
@Composable
private fun TableBody(file: String, t: PartTable, presses: PartPresses) {
    val c = LocalRc.current
    var sample by remember(t.name) { mutableStateOf<Sample?>(null) }
    var said by remember(t.name) { mutableStateOf<String?>(null) }
    var busy by remember(t.name) { mutableStateOf(false) }
    val read = { kept: Boolean ->
        busy = true
        presses.sample(t.name, kept) { got ->
            busy = false
            got.onSuccess { sample = it; said = if (kept) null else "read again · ${it.rows.size} rows · no provider call" }.onFailure { said = it.message }
        }
    }
    if (t.sampled && t.built) {
        LaunchedEffect(t.name) { if (sample == null) read(true) }
        RcButton("Refresh the example rows", { read(false) }, enabled = !busy)
        Dim(said ?: "reads 5 rows of $file · no provider call")
    } else if (t.sampled) Dim("the file is not built yet: these are the columns the code declares")
    t.columns.forEach { col ->
        Column(Modifier.fillMaxWidth()) {
            Row {
                Text(col.name, color = c.fg, fontSize = 12.5.sp, modifier = Modifier.weight(1f))
                Dim(col.type)
            }
            col.from?.let { Dim("from $it") }
            sample?.let { s ->
                val at = s.columns.indexOf(col.name)
                if (s.rows.isNotEmpty()) Dim(s.rows.joinToString("  |  ") { it.getOrNull(at) ?: "—" }, c.bright)
            }
        }
    }
    t.notes.forEach { Dim(it) }
}

// ── The Fetch/Health section: gateway, folders, stock filters, health ──────────────────────────────────────────────

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ControlParts(part: ControlPart?, snapshot: Snapshot?, busy: Boolean, presses: PartPresses) {
    val c = LocalRc.current
    part?.errors?.takeIf { it.isNotEmpty() }?.let { errors ->
        SettingsCard {
            RcBanner("Some queries failed", c.neg, c.negSoft)
            errors.forEach { RcRawError("${it.table} could not be read", "${it.where}: ${it.error}", c.fg) }
        }
    }
    SettingsCard {
        SettingHead("Gateway, folders and stock filter")
        if (part == null) return@SettingsCard PartGap("Gateway, folders and stock filter", snapshot, busy)
        GatewayLine(part.gateway, presses)
        Folders(part.walked, presses)
        SettingHead(
            "Stock filter",
            "Per board, off until you turn it on. Hides small, illiquid stocks: a stock is shown when its market cap is at least \$50M or its 20-day average " +
                "dollar volume is at least \$1M, and stays until both fall under \$40M / \$0.8M. ETFs and trusts are never hidden.",
        )
        part.filters.forEach { FilterLine(it, presses) }
    }
    SettingsCard {
        SettingHead("Coverage, open problems and last runs", "For each served file: how much of what it should hold it holds, the rows with a problem, and the last three runs of each dataset.")
        if (part == null) return@SettingsCard PartGap("Coverage, open problems and last runs", snapshot, busy)
        Dim("${fmtNum(part.files.sumOf { it.open })} open problems in ${part.files.size} files")
        part.files.forEach { f ->
            Fold(f.name, "${f.datasets.size} ${if (f.datasets.size == 1) "dataset" else "datasets"} · ${fmtNum(f.open)} open") { f.datasets.forEach { Health(it) } }
        }
    }
}

@Composable
private fun GatewayLine(g: Gateway, presses: PartPresses) {
    val uri = LocalUriHandler.current
    var said by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
        RcChip("IBKR gateway ${g.state}", tone = if (g.ok) "pos" else "amber")
        Box(Modifier.weight(1f)) { Dim(g.words) }
        if (g.login) RcButton("Log in", {
            busy = true
            presses.login { got ->
                busy = false
                said = got.fold({ url -> runCatching { uri.openUri(url) }.exceptionOrNull()?.let { "no app on this phone opens the address" } }, { it.message })
            }
        }, enabled = !busy)
    }
    said?.let { Dim(it) }
}

@Composable
private fun Folders(walked: String, presses: PartPresses) {
    var said by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    Dim("The HDD folder counts on Database are not read live · last count: $walked")
    RcButton("Recount folders", {
        busy = true
        said = "Queued…"
        presses.recount({ said = if (it == "running") "Counting…" else "Queued…" }) { end ->
            busy = false
            said = if (end.ok) "Counted." else end.said
            if (end.ok) presses.reread()
        }
    }, enabled = !busy)
    said?.let { Dim(it) }
}

@Composable
private fun FilterLine(f: StockFilter, presses: PartPresses) {
    val c = LocalRc.current
    var on by remember(f.name, f.on) { mutableStateOf(f.on) }
    var busy by remember(f.name) { mutableStateOf(false) }
    var said by remember(f.name) { mutableStateOf<String?>(null) }
    Row(Modifier.fillMaxWidth().padding(vertical = 3.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(f.label, color = c.fg, fontSize = 12.5.sp)
            Dim(said ?: f.words, if (said == null) c.muted else c.neg)
        }
        val now = on
        if (now == null) RcChip("not known", tone = "amber")
        else RcChip(if (now) "on" else "off", on = now, onClick = if (busy) null else ({
            busy = true
            presses.filter(f.name, !now) { refused ->
                busy = false
                said = refused
                if (refused == null) { on = !now; presses.reread() }
            }
        }))
    }
    HorizontalDivider(color = c.border)
}

@Composable
private fun Health(d: DatasetHealth) {
    val c = LocalRc.current
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(3.dp)) {
        Text(d.dataset, color = c.bright, fontSize = 12.5.sp, fontWeight = FontWeight.Medium)
        val cov = d.coverage
        if (cov == null) Dim("no coverage measured") else {
            val tone = when (cov.ok) { true -> c.pos; false -> c.amber; null -> c.muted }
            cov.share?.let { share ->
                Box(Modifier.width(120.dp).height(5.dp).clip(RoundedCornerShape(3.dp)).background(c.card2)) {
                    Box(Modifier.fillMaxWidth(share.coerceIn(0f, 1f)).fillMaxHeight().background(tone))
                }
            }
            Dim(cov.text, tone)
        }
        if (d.open == 0) Dim("no open problem") else Fold("${d.dataset}: open problems ${fmtNum(d.open)}", "", id = d.dataset) {
            d.issues.forEach { Dim(it, c.fg) }
            if (d.open > d.issues.size) Dim("… ${fmtNum(d.open - d.issues.size)} more in build_issues")
        }
        if (d.runs.isEmpty()) Dim("no run on record") else d.runs.forEach {
            Dim(it.line)
            if (it.error != null) RcRawError("The build did not finish", it.error)
        }
        HorizontalDivider(color = c.border)
    }
}
