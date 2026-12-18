package com.revenuechaser.v2

import android.app.Application
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import androidx.lifecycle.viewModelScope
import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.Lane
import com.revenuechaser.v2.repo.Payload
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.QuoteHub
import com.revenuechaser.v2.repo.RefreshState
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.repo.WatchBoard
import com.revenuechaser.v2.repo.encodedWatchPath
import com.revenuechaser.v2.repo.parseTabValues
import com.revenuechaser.v2.repo.parseWatchBoard
import com.revenuechaser.v2.repo.runRefresh
import com.revenuechaser.v2.repo.watchPost
import com.revenuechaser.v2.repo.watchPostJson
import com.revenuechaser.v2.ui.BoardRef
import com.revenuechaser.v2.ui.BoardScreen
import com.revenuechaser.v2.ui.DESTS
import com.revenuechaser.v2.ui.Dest
import com.revenuechaser.v2.ui.LocalRc
import com.revenuechaser.v2.ui.RcBanner
import com.revenuechaser.v2.ui.RcBottomBar
import com.revenuechaser.v2.ui.RcCommandSheet
import com.revenuechaser.v2.ui.RcNotice
import com.revenuechaser.v2.ui.RcScreenToolbar
import com.revenuechaser.v2.ui.RcStatusLine
import com.revenuechaser.v2.ui.RcTheme
import com.revenuechaser.v2.ui.RcTopBar
import com.revenuechaser.v2.ui.ALL_WIDGETS
import com.revenuechaser.v2.ui.PanelState
import com.revenuechaser.v2.ui.ScreenTab
import com.revenuechaser.v2.ui.ThemePref
import com.revenuechaser.v2.ui.WIDGETS
import com.revenuechaser.v2.ui.WatchListScreen
import com.revenuechaser.v2.ui.WelcomeScreen
import com.revenuechaser.v2.ui.WidgetDef
import com.revenuechaser.v2.ui.WidgetPayload
import com.revenuechaser.v2.ui.age
import com.revenuechaser.v2.ui.parsePart
import com.revenuechaser.v2.ui.parseScreener
import com.revenuechaser.v2.ui.parseWatchLists
import com.revenuechaser.v2.ui.parseWidget
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import okhttp3.HttpUrl.Companion.toHttpUrl

/** How often an open screen asks again: the door answers 304 while the bytes are the same (plan section 3.3). */
private const val RECHECK_MS = 15_000L

/** One screener board's lanes: its envelope, head part, countries part and REFRESH state. */
class ScreenerState {
    val board = Lane { parseScreener(it, System.currentTimeMillis()) }
    val head = Lane(::parsePart)
    val countries = Lane(::parsePart)
    val refresh = MutableStateFlow<RefreshState>(RefreshState.Idle)
}

class RcViewModel(app: Application) : AndroidViewModel(app) {
    private val cm = app.getSystemService(ConnectivityManager::class.java)
    private val door = Door(BuildConfig.DOOR_BASE.toHttpUrl(), vpnUp = {
        cm.allNetworks.any { cm.getNetworkCapabilities(it)?.hasTransport(NetworkCapabilities.TRANSPORT_VPN) == true }
    })
    private val repo = Repository(FileStore(app.filesDir.resolve("door")), door)
    private val screeners = mutableMapOf<String, ScreenerState>()
    private val watchBoards = mutableMapOf<String, Lane<WatchBoard>>()
    private val watchTabs = mutableMapOf<String, Lane<Map<String, JsonObject>>>()
    private val welcomeLanes = mutableMapOf<String, Lane<WidgetPayload>>()
    val watchTabsVersion = MutableStateFlow(0)
    val lists = Lane(::parseWatchLists)

    fun screener(key: String): ScreenerState = screeners.getOrPut(key) { ScreenerState() }

    /** One lane per Welcome widget part (`welcome.<part>`); its parser is the widget's own slice function. */
    fun welcomeLane(widget: WidgetDef): Lane<WidgetPayload> = welcomeLanes.getOrPut(widget.part) {
        Lane { bytes -> parseWidget(widget.part, widget.select, bytes) }
    }

    /** The Welcome tab's parts, read one after another (small parts, one worker): a board slice falls back to the
     * whole board on 404, as the web hub does while a board has not written its part yet. */
    fun refreshWelcome() = viewModelScope.launch {
        for (w in ALL_WIDGETS) {
            val lane = welcomeLane(w)
            lane.run(repo, "welcome.${w.part}", "api/v1/boards/${w.board}/part/${w.part}")
            if (WIDGETS.any { it.id == w.id } && lane.snapshot.value?.problem == Problem.NoEnvelope) {
                lane.run(repo, "welcome.${w.part}", "api/v1/boards/${w.board}")
            }
        }
    }

    fun watchBoard(id: String): Lane<WatchBoard> = watchBoards.getOrPut(id) { Lane(::parseWatchBoard) }

    fun watchTab(id: String, tab: String): Lane<Map<String, JsonObject>> =
        watchTabs.getOrPut("$id.$tab") { Lane(::parseTabValues) }

    fun refreshWatch(id: String) = viewModelScope.launch {
        watchBoard(id).run(repo, "watch.$id", "api/v1/proxy/api/watchlists/${encodedWatchPath(id)}/board")
    }

    fun refreshWatchTab(id: String, tab: String) = viewModelScope.launch {
        watchTab(id, tab).run(
            repo, "watch.$id.$tab",
            "api/v1/proxy/api/watchlists/${encodedWatchPath(id)}/columns/${encodedWatchPath(tab)}",
        )
    }

    /** A watch-list press: the answer's payload replaces the lane's copy, so the board redraws from what was stored. */
    fun watchPress(
        laneKey: String,
        listId: String,
        path: String,
        body: String,
        done: (Result<Payload>) -> Unit = {},
    ) {
        viewModelScope.launch {
            val target = if (path.isEmpty()) encodedWatchPath(listId) else "${encodedWatchPath(listId)}/$path"
            val res = watchPost(door, target, body)
            res.onSuccess { payload ->
                val lane = watchBoard(laneKey)
                val current = lane.parsed.value
                lane.parsed.value = current?.copy(payload = payload) ?: WatchBoard(payload, emptyMap())
                // The derived tabs were read against the old payload; the next view reads them again.
                watchTabs.filterKeys { it.startsWith("${payload.listId}.") }.forEach { it.value.parsed.value = null }
                watchTabsVersion.value += 1
            }
            done(res)
        }
    }

    fun watchNew(name: String, done: (Result<String>) -> Unit) {
        viewModelScope.launch {
            val body = JsonObject(mapOf("name" to JsonPrimitive(name))).toString()
            val res = watchPostJson(door, "new", body)
            done(res.mapCatching { o ->
                (o["list_id"] as? JsonPrimitive)?.contentOrNull ?: error("no list id")
            })
        }
    }

    fun watchDelete(listId: String, done: (Result<Unit>) -> Unit) {
        viewModelScope.launch {
            val res = watchPostJson(door, "${encodedWatchPath(listId)}/delete", "{}")
            done(res.map { Unit })
        }
    }

    fun watchTick(listId: String, ticker: String, on: Boolean, done: (Result<Boolean>) -> Unit) {
        viewModelScope.launch {
            val body = JsonObject(mapOf("on" to JsonPrimitive(on))).toString()
            val res = watchPostJson(
                door, "${encodedWatchPath(listId)}/tick/${encodedWatchPath(ticker)}", body, panel = "fundamentals",
            )
            done(res.mapCatching { o -> (o["on"] as? JsonPrimitive)?.booleanOrNull == true })
        }
    }

    fun exportWatch(listId: String, done: (Result<String>) -> Unit) {
        viewModelScope.launch {
            val res = withContext(Dispatchers.IO) {
                runCatching { door.getText("api/v1/proxy/api/watchlists/${encodedWatchPath(listId)}/export.txt") }
            }.mapCatching { (code, text) ->
                if (code in 200..299) text else error("HTTP $code")
            }
            done(res)
        }
    }

    suspend fun pollQuotes(listId: String) {
        QuoteHub.poll(door, list = listId, board = null, metered = { cm.isActiveNetworkMetered })
    }

    /** The envelope, then its head part (`fund-head`: the footer's statements source). Countries already read are
     * read again too, so a new run's rail never shows the last run's countries (a 304 while they are unchanged). */
    fun refreshBoard(key: String) = viewModelScope.launch {
        val s = screener(key)
        s.board.run(repo, key, "api/v1/boards/$key")
        s.board.parsed.value?.head?.let { s.head.run(repo, "$key.$it", "api/v1/boards/$key/part/$it") }
        val part = s.board.parsed.value?.tabs?.firstNotNullOfOrNull { it.detailPart }
        if (part != null && s.countries.parsed.value != null) s.countries.run(repo, "$key.$part", "api/v1/boards/$key/part/$part")
    }

    /** The detail part (`fund-countries`), read on the first row tap (plan step 2b), then kept on disk. */
    fun openRow(key: String, tab: ScreenTab) {
        val s = screener(key)
        val part = tab.detailPart ?: return
        if (s.countries.parsed.value == null && !s.countries.refreshing.value) {
            viewModelScope.launch { s.countries.run(repo, "$key.$part", "api/v1/boards/$key/part/$part") }
        }
    }

    /** REFRESH (D7 = B): run the board's job, then read the envelope again so the new run shows. */
    fun pressRefresh(key: String) {
        val s = screener(key)
        if (s.refresh.value == RefreshState.Running) return
        s.refresh.value = RefreshState.Running
        viewModelScope.launch {
            val note = withContext(Dispatchers.IO) { runRefresh(door, key) }
            if (note == null) refreshBoard(key).join()
            s.refresh.value = note?.let { RefreshState.Failed(it) } ?: RefreshState.Idle
        }
    }

    fun refreshLists() = viewModelScope.launch { lists.run(repo, "watchlists", "api/v1/proxy/api/watchlists") }
}

class MainActivity : ComponentActivity() {
    private val vm: RcViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // `adb shell am start -e theme light` sets the stored theme (the screenshot runs use it).
        intent.getStringExtra("theme")?.let { ThemePref.set(this, it) }
        enableEdgeToEdge()
        setContent { App(vm) }
    }
}

@Composable
private fun PlaceholderScreen(name: String) = RcNotice("$name is being built in this round.")

@Composable
fun App(vm: RcViewModel) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val pager = rememberPagerState { DESTS.size }
    var theme by remember { mutableStateOf(ThemePref.get(context)) }
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    var groupBoard by rememberSaveable {
        mutableStateOf(
            mapOf(
                "Screeners" to DESTS[2].let { (it as Dest.Group).boards.first().key },
                "More" to DESTS[3].let { (it as Dest.Group).boards.first().key },
            ),
        )
    }
    var search by remember { mutableStateOf(false) }
    var about by remember { mutableStateOf(false) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val page = pager.currentPage
    val dest = DESTS[page]

    val screenersKey = groupBoard["Screeners"] ?: (DESTS[2] as Dest.Group).boards.first().key
    val moreKey = groupBoard["More"] ?: (DESTS[3] as Dest.Group).boards.first().key
    val screener = remember(screenersKey) { vm.screener(screenersKey) }
    val listsSnap by vm.lists.snapshot.collectAsState()
    val listsParsed by vm.lists.parsed.collectAsState()
    val listsBusy by vm.lists.refreshing.collectAsState()
    val watchTabsVersion by vm.watchTabsVersion.collectAsState()
    var watchList by rememberSaveable { mutableStateOf("first") }
    var watchTab by rememberSaveable { mutableStateOf<String?>(null) }
    val watchLane = remember(watchList) { vm.watchBoard(watchList) }
    val watchSnap by watchLane.snapshot.collectAsState()
    val watchParsed by watchLane.parsed.collectAsState()
    val watchBusy by watchLane.refreshing.collectAsState()
    val actualWatchId = watchParsed?.payload?.listId ?: ""
    val watchShownTab = watchTab ?: watchParsed?.payload?.tab ?: "price"
    val watchTabLane = remember(actualWatchId, watchShownTab) {
        if (actualWatchId.isNotEmpty() && watchShownTab != "price") vm.watchTab(actualWatchId, watchShownTab) else null
    }
    val noSnap = remember { MutableStateFlow<Snapshot?>(null) }
    val noValues = remember { MutableStateFlow<Map<String, JsonObject>?>(null) }
    val watchTabSnap by (watchTabLane?.snapshot ?: noSnap).collectAsState()
    val watchTabValues by (watchTabLane?.parsed ?: noValues).collectAsState()
    val boardSnap by screener.board.snapshot.collectAsState()
    val boardBusy by screener.board.refreshing.collectAsState()
    val refresh by screener.refresh.collectAsState()
    val welcomePanels: List<Pair<WidgetDef, PanelState>> = ALL_WIDGETS.map { w ->
        val lane = remember(w.part) { vm.welcomeLane(w) }
        val snap by lane.snapshot.collectAsState()
        val parsed by lane.parsed.collectAsState()
        w to PanelState(parsed?.body, snap, parsed?.asof, parsed?.runId)
    }

    // Back goes to the first destination (Welcome); back from it closes the app (contract §5.2).
    BackHandler(enabled = page != 0) { scope.launch { pager.animateScrollToPage(0) } }

    // Re-check only while the app is on screen: the board on the current page, stopped on ON_STOP.
    LaunchedEffect(page, screenersKey) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                when (page) {
                    0 -> vm.refreshWelcome().join()
                    1 -> vm.refreshLists().join()
                    2 -> if (screenerRef(DESTS[2], screenersKey).native) vm.refreshBoard(screenersKey).join()
                }
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    // The shown watch list, its derived tab, and its live quotes: stopped on ON_STOP.
    LaunchedEffect(page, watchList) {
        if (page != 1) return@LaunchedEffect
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                vm.refreshWatch(watchList).join()
                vm.refreshLists().join()
                delay(RECHECK_MS)
            }
        }
    }

    LaunchedEffect(page, actualWatchId, watchShownTab, watchTabLane, watchTabsVersion) {
        if (page != 1 || watchTabLane == null || actualWatchId.isEmpty()) return@LaunchedEffect
        if (watchTabLane.parsed.value == null && !watchTabLane.refreshing.value) {
            vm.refreshWatchTab(actualWatchId, watchShownTab)
        }
    }

    LaunchedEffect(page, actualWatchId) {
        if (page != 1 || actualWatchId.isEmpty()) return@LaunchedEffect
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            vm.pollQuotes(actualWatchId)
        }
    }

    RcTheme(theme) {
        val c = LocalRc.current
        val screenerBoard = screenerRef(DESTS[2], screenersKey)
        val moreBoard = screenerRef(DESTS[3], moreKey)
        val currentSnap = when (page) {
            1 -> watchSnap
            2 -> boardSnap
            else -> null
        }
        val welcomeChecked = welcomePanels.mapNotNull { it.second.snapshot?.savedAtMs }.maxOrNull()
        val dot = when {
            page == 0 && welcomePanels.any { it.second.snapshot?.problem != null } -> c.amber
            page == 0 -> if (welcomeChecked != null) c.pos else c.muted
            currentSnap?.problem != null -> c.amber
            currentSnap?.checked == true -> c.pos
            else -> c.muted
        }
        val themeLabel = when (theme) { "light" -> "Light"; "auto" -> "Auto"; else -> "Dark" }
        val statusText = when (page) {
            0 -> welcomeChecked?.let { "Door · checked ${age(now - it)}" } ?: "—"
            1 -> watchSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
            2 -> if (screenerBoard.native) boardSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—" else "—"
            else -> "—"
        }
        val toolbarName = when (page) {
            0 -> "Welcome"
            1 -> "Watch lists"
            2 -> screenerBoard.name
            else -> moreBoard.name
        }
        val toolbarState = when (page) {
            1 -> if (watchBusy || listsBusy) "Refreshing" else null
            2 -> if (boardBusy) "Refreshing" else null
            else -> null
        }
        val toolbarCount = when (page) {
            0 -> welcomePanels.count { it.second.body != null }
            1 -> watchParsed?.payload?.symbols
            else -> null
        }
        val canRefresh = page == 2 && screenerBoard.native
        val refreshLabel = if (canRefresh) {
            if (refresh == RefreshState.Running) "Running" else "Refresh"
        } else null
        val onRefresh = if (canRefresh && refresh != RefreshState.Running) ({ vm.pressRefresh(screenersKey) }) else null
        val currentGroups = DESTS.mapNotNull { d ->
            (d as? Dest.Group)?.let { it.label to (groupBoard[it.label] ?: it.boards.first().key) }
        }.toMap()

        Box(Modifier.fillMaxSize().background(c.bg)) {
            Column(Modifier.fillMaxSize().statusBarsPadding()) {
                RcTopBar(
                    fresh = dot,
                    themeLabel = themeLabel,
                    onSearch = { search = true },
                    onTheme = { theme = ThemePref.next(theme).also { ThemePref.set(context, it) } },
                    onAbout = { about = true },
                )
                RcScreenToolbar(toolbarName, toolbarState, toolbarCount, refreshLabel, onRefresh)
                if (canRefresh) {
                    (refresh as? RefreshState.Failed)?.let { RcBanner(it.sentence, c.neg, c.negSoft) }
                }
                HorizontalPager(state = pager, modifier = Modifier.weight(1f)) { p ->
                    when (p) {
                        0 -> WelcomeScreen(panels = welcomePanels, nowMs = now)
                        1 -> WatchListScreen(
                            snapshot = watchSnap,
                            board = watchParsed,
                            tabSnapshot = watchTabSnap,
                            tabValues = watchTabValues,
                            lists = listsParsed,
                            nowMs = now,
                            refreshing = watchBusy,
                            shownTab = watchShownTab,
                            onRefresh = { vm.refreshWatch(watchList) },
                            onChoose = { id -> watchList = id.ifEmpty { "first" }; watchTab = null },
                            onTab = { watchTab = it },
                            onRefreshLists = { vm.refreshLists() },
                            onPress = { listId, path, body, done -> vm.watchPress(watchList, listId, path, body, done) },
                            onNewList = { name, done -> vm.watchNew(name, done) },
                            onDeleteList = { id, done -> vm.watchDelete(id, done) },
                            onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                            onExport = { id, done -> vm.exportWatch(id, done) },
                        )
                        2 -> {
                            val s = remember(screenersKey) { vm.screener(screenersKey) }
                            val snap by s.board.snapshot.collectAsState()
                            val parsed by s.board.parsed.collectAsState()
                            val busy by s.board.refreshing.collectAsState()
                            val head by s.head.parsed.collectAsState()
                            val countries by s.countries.parsed.collectAsState()
                            BoardScreen(
                                screenersKey, snap, parsed, head, countries, now, busy,
                                { vm.refreshBoard(screenersKey) },
                            ) { vm.openRow(screenersKey, it) }
                        }
                        else -> PlaceholderScreen(moreBoard.name)
                    }
                }
                RcStatusLine(statusText)
                RcBottomBar(
                    DESTS, selected = page, current = currentGroups,
                    onSelect = { i -> scope.launch { pager.animateScrollToPage(i) } },
                    onBoard = { i, key ->
                        val g = DESTS[i] as Dest.Group
                        groupBoard = groupBoard + (g.label to key)
                        scope.launch { pager.animateScrollToPage(i) }
                    },
                )
            }
        }

        if (search) {
            val nativeBoards = DESTS.flatMap { d ->
                when (d) {
                    is Dest.Single -> listOf(d.board)
                    is Dest.Group -> d.boards.filter { it.native }
                }
            }
            val tickers = listsParsed.orEmpty().flatMap { it.tickers }.distinct()
            RcCommandSheet(
                boards = nativeBoards,
                tickers = tickers,
                onBoard = { key ->
                    search = false
                    val i = DESTS.indexOfFirst { d ->
                        when (d) {
                            is Dest.Single -> d.board.key == key
                            is Dest.Group -> d.boards.any { it.key == key }
                        }
                    }
                    if (i >= 0) {
                        (DESTS[i] as? Dest.Group)?.let { groupBoard = groupBoard + (it.label to key) }
                        scope.launch { pager.animateScrollToPage(i) }
                    }
                },
                onTicker = {
                    search = false
                    scope.launch { pager.animateScrollToPage(1) }
                },
                onDismiss = { search = false },
            )
        }

        if (about) {
            AlertDialog(
                onDismissRequest = { about = false },
                title = { Text("RevenueChaser v2") },
                text = {
                    Text("RevenueChaser v2 · version ${BuildConfig.VERSION_NAME} · door ${BuildConfig.DOOR_BASE}")
                },
                confirmButton = { TextButton(onClick = { about = false }) { Text("OK") } },
            )
        }
    }
}

private fun screenerRef(dest: Dest, key: String): BoardRef =
    (dest as Dest.Group).boards.firstOrNull { it.key == key } ?: dest.boards.first()
