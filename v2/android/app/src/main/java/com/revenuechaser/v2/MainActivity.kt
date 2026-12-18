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
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.sp
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import androidx.lifecycle.viewModelScope
import com.revenuechaser.v2.repo.Door
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.RefreshState
import com.revenuechaser.v2.repo.runRefresh
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.ui.BoardScreen
import com.revenuechaser.v2.ui.LocalRc
import com.revenuechaser.v2.ui.NATIVE_BOARDS
import com.revenuechaser.v2.ui.RcBanner
import com.revenuechaser.v2.ui.RcTheme
import com.revenuechaser.v2.ui.RcTopBar
import com.revenuechaser.v2.ui.ThemePref
import com.revenuechaser.v2.ui.WatchList
import com.revenuechaser.v2.ui.WatchListScreen
import com.revenuechaser.v2.ui.SCREENERS
import com.revenuechaser.v2.ui.ScreenTab
import com.revenuechaser.v2.ui.parsePart
import com.revenuechaser.v2.ui.parseScreener
import com.revenuechaser.v2.ui.parseWatchLists
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.HttpUrl.Companion.toHttpUrl

/** How often an open screen asks again: the door answers 304 while the bytes are the same (plan section 3.3). */
private const val RECHECK_MS = 15_000L

/** One stored-then-checked read and its parsed form. Parses only when the bytes changed. */
class Lane<T>(private val parse: (ByteArray) -> T?) {
    val snapshot = MutableStateFlow<Snapshot?>(null)
    val parsed = MutableStateFlow<T?>(null)
    val refreshing = MutableStateFlow(false)
    /** The last read that failed in this app, said instead of a crash; null while none has. */
    val failure = MutableStateFlow<String?>(null)
    private var parsedFrom: ByteArray? = null

    /** A read that fails (a parse that throws, a store error) ends this read and never the app: the screen keeps what
     * it showed and the spinner stops. A cancel is passed on, so the scope still stops (#2352 PD-rc-a-2-F3). */
    suspend fun run(repo: Repository, key: String, path: String) {
        refreshing.value = true
        failure.value = null
        try {
            repo.load(key, path).collect { s ->
                if (s.body != null && s.body !== parsedFrom) {
                    parsedFrom = s.body
                    // A body that does not parse (the cached one, say) leaves the read going for the checked one.
                    try {
                        parsed.value = withContext(Dispatchers.Default) { parse(s.body) }
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Exception) {
                        failure.value = e.message ?: e.javaClass.simpleName
                    }
                }
                snapshot.value = s
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            failure.value = e.message ?: e.javaClass.simpleName
        } finally {
            refreshing.value = false
        }
    }
}

class RcViewModel(app: Application) : AndroidViewModel(app) {
    private val cm = app.getSystemService(ConnectivityManager::class.java)
    private val door = Door(BuildConfig.DOOR_BASE.toHttpUrl(), vpnUp = {
        cm.allNetworks.any { cm.getNetworkCapabilities(it)?.hasTransport(NetworkCapabilities.TRANSPORT_VPN) == true }
    })
    private val repo = Repository(FileStore(app.filesDir.resolve("door")), door)
    val board = Lane { parseScreener(it, System.currentTimeMillis()) }
    val lists = Lane(::parseWatchLists)
    val head = Lane(::parsePart)
    val countries = Lane(::parsePart)

    /** The envelope, then its head part (`fund-head`: the footer's statements source). Countries already read are
     * read again too, so a new run's rail never shows the last run's countries (a 304 while they are unchanged). */
    fun refreshBoard(key: String) = viewModelScope.launch {
        board.run(repo, key, "api/v1/boards/$key")
        board.parsed.value?.head?.let { head.run(repo, "$key.$it", "api/v1/boards/$key/part/$it") }
        val part = board.parsed.value?.tabs?.firstNotNullOfOrNull { it.detailPart }
        if (part != null && countries.parsed.value != null) countries.run(repo, "$key.$part", "api/v1/boards/$key/part/$part")
    }
    /** The detail part (`fund-countries`), read on the first row tap (plan step 2b), then kept on disk. */
    fun openRow(key: String, tab: ScreenTab) {
        val part = tab.detailPart ?: return
        if (countries.parsed.value == null && !countries.refreshing.value) {
            viewModelScope.launch { countries.run(repo, "$key.$part", "api/v1/boards/$key/part/$part") }
        }
    }
    /** REFRESH (D7 = B): run the board's job, then read the envelope again so the new run shows. */
    val refresh = MutableStateFlow<RefreshState>(RefreshState.Idle)
    fun pressRefresh(key: String) {
        if (refresh.value == RefreshState.Running) return
        refresh.value = RefreshState.Running
        viewModelScope.launch {
            val note = withContext(Dispatchers.IO) { runRefresh(door) }
            if (note == null) refreshBoard(key).join()
            refresh.value = note?.let { RefreshState.Failed(it) } ?: RefreshState.Idle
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
fun App(vm: RcViewModel) {
    val context = LocalContext.current
    var theme by remember { mutableStateOf(ThemePref.get(context)) }
    var tab by rememberSaveable { mutableStateOf(0) }
    var board by rememberSaveable { mutableStateOf("module_fundamentals") }
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle

    // Back from a destination goes to the first one; back from the first closes the app (contract §5.2).
    BackHandler(enabled = tab != 0) { tab = 0 }

    // Re-check only while the app is on screen: stopped on ON_STOP (screen off included).
    LaunchedEffect(tab, board) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                if (tab == 0) vm.refreshLists().join() else if (board in NATIVE_BOARDS) vm.refreshBoard(board).join()
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    RcTheme(theme) {
        val c = LocalRc.current
        val snap by (if (tab == 0) vm.lists.snapshot else vm.board.snapshot).collectAsState()
        Box(Modifier.fillMaxSize().background(c.bg)) {
            Column(Modifier.fillMaxSize().statusBarsPadding()) {
                val dot = when {
                    snap?.problem != null -> c.amber
                    snap?.checked == true -> c.pos
                    else -> c.muted
                }
                val refresh by vm.refresh.collectAsState()
                val canRefresh = tab == 1 && board in NATIVE_BOARDS
                RcTopBar(
                    dot, when (theme) { "light" -> "Light"; "auto" -> "Auto"; else -> "Dark" },
                    refreshLabel = if (!canRefresh) null else if (refresh == RefreshState.Running) "Running" else "Refresh",
                    onRefresh = { vm.pressRefresh(board) }.takeIf { refresh != RefreshState.Running },
                ) {
                    theme = ThemePref.next(theme).also { ThemePref.set(context, it) }
                }
                (refresh as? RefreshState.Failed)?.let { if (canRefresh) RcBanner(it.sentence, c.neg, c.negSoft) }
                val readFailed by (if (tab == 0) vm.lists.failure else vm.board.failure).collectAsState()
                readFailed?.let { RcBanner("This read failed: $it", c.neg, c.negSoft) }
                Box(Modifier.weight(1f)) {
                    if (tab == 0) {
                        val lists by vm.lists.parsed.collectAsState()
                        val busy by vm.lists.refreshing.collectAsState()
                        WatchListScreen(snap, lists, now, busy) { vm.refreshLists() }
                    } else {
                        val parsed by vm.board.parsed.collectAsState()
                        val busy by vm.board.refreshing.collectAsState()
                        val head by vm.head.parsed.collectAsState()
                        val countries by vm.countries.parsed.collectAsState()
                        BoardScreen(board, snap, parsed, head, countries, now, busy, { vm.refreshBoard(board) }) {
                            vm.openRow(board, it)
                        }
                    }
                }
                var menu by remember { mutableStateOf(false) }
                NavigationBar(containerColor = c.sidebar) {
                    listOf("Watch lists", "Screeners").forEachIndexed { i, label ->
                        NavigationBarItem(
                            selected = tab == i, onClick = { tab = i; menu = i == 1 },
                            icon = {},
                            label = {
                                // Screeners ▴ opens its group's boards upward from the bar (contract §5.2, P1).
                                Text(if (i == 1) "$label ▴" else label, fontSize = 12.5.sp)
                                if (i == 1) DropdownMenu(expanded = menu, onDismissRequest = { menu = false }, containerColor = c.card) {
                                    SCREENERS.forEach { (key, name) ->
                                        DropdownMenuItem(
                                            text = { Text(name, color = if (key == board) c.accent else c.fg, fontSize = 13.sp) },
                                            onClick = { board = key; menu = false },
                                        )
                                    }
                                }
                            },
                            colors = NavigationBarItemDefaults.colors(
                                selectedTextColor = c.accent, unselectedTextColor = c.muted, indicatorColor = c.accentSoft,
                            ),
                        )
                    }
                }
            }
        }
    }
}
