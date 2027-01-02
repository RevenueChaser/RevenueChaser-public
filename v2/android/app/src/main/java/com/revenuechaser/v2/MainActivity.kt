package com.revenuechaser.v2

import android.app.Application
import android.content.Context
import android.content.Intent
import android.Manifest
import android.net.ConnectivityManager
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.LocalActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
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
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import androidx.lifecycle.viewModelScope
import com.revenuechaser.v2.alerts.ALERTS_SCREEN
import com.revenuechaser.v2.alerts.AlertNotices
import com.revenuechaser.v2.alerts.AlertWatch
import com.revenuechaser.v2.alerts.AlertWorker
import com.revenuechaser.v2.alerts.Known
import com.revenuechaser.v2.alerts.Mute
import com.revenuechaser.v2.repo.phoneDoor
import com.revenuechaser.v2.repo.FIRST_LIST
import com.revenuechaser.v2.repo.FileStore
import com.revenuechaser.v2.repo.Lane
import com.revenuechaser.v2.repo.Payload
import com.revenuechaser.v2.repo.PrivateLane
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.QuoteHub
import com.revenuechaser.v2.repo.pollStored
import com.revenuechaser.v2.repo.RefreshState
import com.revenuechaser.v2.repo.Repository
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.repo.WatchBoard
import com.revenuechaser.v2.repo.encodedWatchPath
import com.revenuechaser.v2.repo.Lookup
import com.revenuechaser.v2.repo.SettingsRoutes
import com.revenuechaser.v2.repo.parseAutomations
import com.revenuechaser.v2.repo.parseBoardInputs
import com.revenuechaser.v2.repo.parseBuildState
import com.revenuechaser.v2.repo.parseDatasets
import com.revenuechaser.v2.repo.parseFetchExtras
import com.revenuechaser.v2.repo.parseFlow
import com.revenuechaser.v2.repo.parseJobs
import com.revenuechaser.v2.repo.parseLlmWriters
import com.revenuechaser.v2.repo.parseLogs
import com.revenuechaser.v2.repo.parseLookup
import com.revenuechaser.v2.repo.parseNeeds
import com.revenuechaser.v2.repo.parseQueue
import com.revenuechaser.v2.repo.parseRuns
import com.revenuechaser.v2.repo.parseSourceTest
import com.revenuechaser.v2.repo.parseTickers
import com.revenuechaser.v2.repo.parseTabValues
import com.revenuechaser.v2.repo.parseVcData
import com.revenuechaser.v2.repo.parseVcHead
import com.revenuechaser.v2.repo.parseWatchBoard
import com.revenuechaser.v2.repo.runJob
import com.revenuechaser.v2.repo.JOB_PRESSES
import com.revenuechaser.v2.repo.JobRow
import com.revenuechaser.v2.repo.cancelJobPath
import com.revenuechaser.v2.repo.errorText
import com.revenuechaser.v2.ui.AlertsAsks
import com.revenuechaser.v2.ui.AlertsScreen
import com.revenuechaser.v2.ui.AlertsState
import com.revenuechaser.v2.ui.AlertsUiState
import com.revenuechaser.v2.ui.BoardFacts
import com.revenuechaser.v2.ui.JobSaid
import com.revenuechaser.v2.ui.JobStrip
import com.revenuechaser.v2.ui.JobsLane
import com.revenuechaser.v2.ui.JOBS_BUSY_MS
import com.revenuechaser.v2.ui.JOBS_IDLE_MS
import com.revenuechaser.v2.ui.factsPath
import com.revenuechaser.v2.ui.parseFacts
import com.revenuechaser.v2.ui.timedWords
import com.revenuechaser.v2.ui.words
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.withTimeoutOrNull
import com.revenuechaser.v2.repo.runRefresh
import com.revenuechaser.v2.repo.watchPost
import com.revenuechaser.v2.repo.watchPostJson
import com.revenuechaser.v2.ui.BoardRef
import com.revenuechaser.v2.ui.BoardScreen
import com.revenuechaser.v2.ui.BAR_BOARDS
import com.revenuechaser.v2.ui.BAR_GROUPS
import com.revenuechaser.v2.ui.BarMenu
import com.revenuechaser.v2.ui.DESTS
import com.revenuechaser.v2.ui.destOf
import com.revenuechaser.v2.ui.Dest
import com.revenuechaser.v2.ui.DetailPart
import com.revenuechaser.v2.ui.FUND_KIT
import com.revenuechaser.v2.ui.LiveChoice
import com.revenuechaser.v2.ui.LiveScreen
import com.revenuechaser.v2.ui.LiveUiState
import com.revenuechaser.v2.ui.choiceOf
import com.revenuechaser.v2.ui.clean
import com.revenuechaser.v2.ui.parseBars
import com.revenuechaser.v2.ui.parseLiveFlow
import com.revenuechaser.v2.ui.parseRegistry
import com.revenuechaser.v2.ui.take
import com.revenuechaser.v2.ui.LocalRc
import com.revenuechaser.v2.ui.RcBanner
import com.revenuechaser.v2.ui.RcBarScrim
import com.revenuechaser.v2.ui.RcBottomBar
import com.revenuechaser.v2.ui.RcCommandSheet
import com.revenuechaser.v2.ui.RcNotice
import com.revenuechaser.v2.ui.RcScreenToolbar
import com.revenuechaser.v2.ui.shortDays
import com.revenuechaser.v2.ui.RcStatusLine
import com.revenuechaser.v2.ui.RcTheme
import com.revenuechaser.v2.ui.RcTopBar
import com.revenuechaser.v2.ui.ALL_WIDGETS
import com.revenuechaser.v2.ui.PanelState
import com.revenuechaser.v2.ui.SCREEN_KITS
import com.revenuechaser.v2.ui.ScreenRow
import com.revenuechaser.v2.ui.ScreenTab
import com.revenuechaser.v2.ui.ScreenerUiState
import com.revenuechaser.v2.ui.ThemePref
import com.revenuechaser.v2.ui.ValueChainScreen
import com.revenuechaser.v2.ui.CO_BOARD
import com.revenuechaser.v2.ui.CompanyAsks
import com.revenuechaser.v2.ui.CompanyPage
import com.revenuechaser.v2.ui.CompanyScreen
import com.revenuechaser.v2.ui.CompanyState
import com.revenuechaser.v2.ui.CompanyTrail
import com.revenuechaser.v2.ui.CompanyWay
import com.revenuechaser.v2.ui.LocalCompany
import com.revenuechaser.v2.ui.LeapsPlace
import com.revenuechaser.v2.ui.F13Asks
import com.revenuechaser.v2.ui.F13Kept
import com.revenuechaser.v2.ui.F13UiState
import com.revenuechaser.v2.ui.F13_BOARD
import com.revenuechaser.v2.ui.REL_BOARD
import com.revenuechaser.v2.ui.BACKTEST_BOARD
import com.revenuechaser.v2.ui.BacktestScreen
import com.revenuechaser.v2.ui.BacktestState
import com.revenuechaser.v2.ui.BacktestUiState
import com.revenuechaser.v2.ui.CREDIT_BOARD
import com.revenuechaser.v2.ui.CreditScreen
import com.revenuechaser.v2.ui.CreditState
import com.revenuechaser.v2.ui.CreditUiState
import com.revenuechaser.v2.ui.LEAPS_BOARD
import com.revenuechaser.v2.ui.LeapsScreen
import com.revenuechaser.v2.ui.LeapsState
import com.revenuechaser.v2.ui.LeapsUiState
import com.revenuechaser.v2.ui.LIST_BOARDS
import com.revenuechaser.v2.ui.ListPlace
import com.revenuechaser.v2.ui.ListScreen
import com.revenuechaser.v2.ui.ListUiState
import com.revenuechaser.v2.ui.ListsState
import com.revenuechaser.v2.ui.Sec13fScreen
import com.revenuechaser.v2.ui.NEWS_BOARD
import com.revenuechaser.v2.ui.NewsAsks
import com.revenuechaser.v2.ui.NewsScreen
import com.revenuechaser.v2.ui.NewsState
import com.revenuechaser.v2.ui.NewsUiState
import com.revenuechaser.v2.ui.FIN_BOARD
import com.revenuechaser.v2.ui.FinState
import com.revenuechaser.v2.ui.FinUiState
import com.revenuechaser.v2.ui.FinancialsScreen
import com.revenuechaser.v2.ui.OIPD_BOARD
import com.revenuechaser.v2.ui.OipdOddsState
import com.revenuechaser.v2.ui.OipdScreen
import com.revenuechaser.v2.ui.OipdState
import com.revenuechaser.v2.ui.OipdUiState
import com.revenuechaser.v2.ui.PF_BOARD
import com.revenuechaser.v2.ui.PortfolioScreen
import com.revenuechaser.v2.ui.PortfolioUiState
import com.revenuechaser.v2.ui.parsePortfolio
import com.revenuechaser.v2.ui.pfWeekday
import com.revenuechaser.v2.ui.portfolioPath
import com.revenuechaser.v2.ui.VIX_BOARD
import com.revenuechaser.v2.ui.VixScreen
import com.revenuechaser.v2.ui.VixUiState
import com.revenuechaser.v2.ui.parseVix
import com.revenuechaser.v2.ui.Sec13fState
import com.revenuechaser.v2.ui.RelState
import com.revenuechaser.v2.ui.RelUiState
import com.revenuechaser.v2.ui.ROTATION_BOARD
import com.revenuechaser.v2.ui.RelatednessScreen
import com.revenuechaser.v2.ui.RotAsks
import com.revenuechaser.v2.ui.RotRun
import com.revenuechaser.v2.ui.RotationScreen
import com.revenuechaser.v2.ui.RotationState
import com.revenuechaser.v2.ui.RotationUiState
import com.revenuechaser.v2.ui.relHeadNote
import com.revenuechaser.v2.ui.CO_RULES
import com.revenuechaser.v2.ui.CoSetting
import com.revenuechaser.v2.ui.CoState
import com.revenuechaser.v2.ui.CoUiState
import com.revenuechaser.v2.ui.ComovementScreen
import com.revenuechaser.v2.ui.coSettingFrom
import com.revenuechaser.v2.ui.coViewState
import com.revenuechaser.v2.ui.ViewsUi
import com.revenuechaser.v2.ui.FUND_MATRIX
import com.revenuechaser.v2.ui.applyScreenerView
import com.revenuechaser.v2.ui.parseFundMatrix
import com.revenuechaser.v2.ui.captureScreenerView
import com.revenuechaser.v2.ui.rememberViewsUi
import com.revenuechaser.v2.ui.sortFor
import com.revenuechaser.v2.repo.SCAN_SETTINGS_URL
import com.revenuechaser.v2.ui.WIDGETS
import com.revenuechaser.v2.ui.WatchListScreen
import com.revenuechaser.v2.ui.WelcomeScreen
import com.revenuechaser.v2.ui.TODAY_KEY
import com.revenuechaser.v2.ui.TODAY_PATH
import com.revenuechaser.v2.ui.TodayState
import com.revenuechaser.v2.ui.parseToday
import com.revenuechaser.v2.update.UpdateBanner
import com.revenuechaser.v2.update.UpdateChecker
import com.revenuechaser.v2.update.UpdateController
import com.revenuechaser.v2.ui.WidgetDef
import com.revenuechaser.v2.ui.WidgetPayload
import com.revenuechaser.v2.ui.settings.CONTROL_PATH
import com.revenuechaser.v2.ui.settings.FILES_PATH
import com.revenuechaser.v2.ui.settings.LOGIN_PATH
import com.revenuechaser.v2.ui.settings.PartPresses
import com.revenuechaser.v2.ui.settings.RECOUNT_JOB
import com.revenuechaser.v2.ui.settings.SettingsScreen
import com.revenuechaser.v2.ui.settings.loginAddress
import com.revenuechaser.v2.ui.settings.parseControlPart
import com.revenuechaser.v2.ui.settings.parseFilesPart
import com.revenuechaser.v2.ui.settings.parseSample
import com.revenuechaser.v2.ui.settings.samplePath
import com.revenuechaser.v2.ui.settings.stockFilterPath
import com.revenuechaser.v2.ui.settings.switchRefusal
import com.revenuechaser.v2.ui.age
import com.revenuechaser.v2.ui.asofText
import com.revenuechaser.v2.ui.liveListId
import com.revenuechaser.v2.ui.parseDetail
import com.revenuechaser.v2.ui.parsePart
import com.revenuechaser.v2.ui.parseScreener
import com.revenuechaser.v2.ui.parseWatchLists
import com.revenuechaser.v2.ui.parseWidget
import com.revenuechaser.v2.ui.EARN_BOARD
import com.revenuechaser.v2.ui.EarningsScreen
import com.revenuechaser.v2.ui.EarningsUiState
import com.revenuechaser.v2.ui.BoardFetch
import com.revenuechaser.v2.ui.EarnBefore
import com.revenuechaser.v2.ui.EaRead
import com.revenuechaser.v2.ui.earnAroundPath
import com.revenuechaser.v2.ui.earnBeforePath
import com.revenuechaser.v2.ui.parseAround
import com.revenuechaser.v2.ui.parseEarnBefore
import com.revenuechaser.v2.ui.earnPath
import com.revenuechaser.v2.ui.parseEarnings
import com.revenuechaser.v2.ui.SPX_BOARD
import com.revenuechaser.v2.ui.SpxGammaScreen
import com.revenuechaser.v2.ui.SpxState
import com.revenuechaser.v2.ui.SpxUiState
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit

/** How often an open screen asks again: the door answers 304 while the bytes are the same (plan section 3.3). */
private const val RECHECK_MS = 15_000L
private const val PARTS_EVERY = 4 // the two larger Settings parts: once a minute
/** LEAPS is read whole from the store and moves twice a day at most: every 40th check, some ten minutes. */
private const val LEAPS_EVERY = 40
/** The two lists of companies read what the other boards' runs stored: as LEAPS. */
private const val LISTS_EVERY = 40
/** The Portfolio's report comes once a day: as LEAPS. */
private const val PORTFOLIO_EVERY = 40
/** The Credit Report gets a report a week: as LEAPS. */
private const val CREDIT_EVERY = 40
/** Sector Rotation is read from the store and moves once a night: as LEAPS. */
private const val ROTATION_EVERY = 40
/** SPX Gamma gets a day a night: as Sector Rotation. */
private const val SPX_EVERY = 40
/** Earnings Radar's page is written by its Fetch: as Sector Rotation. */
private const val EARN_EVERY = 40
/** The day on Welcome is read again every minute, as v1 asks for its headlines. */
private const val TODAY_EVERY = 4
/** Where this phone keeps the live chart's bar size and indicators. */
private const val LIVE_CHART = "rc.live.chart"
/** v1's: the market's tape is read live, so a headline shows within seconds. */
private const val NEWS_POLL_MS = 2_000L

/** One screener board's lanes: its envelope, head part, detail parts and REFRESH state. */
class ScreenerState {
    val board = Lane { parseScreener(it, System.currentTimeMillis()) }
    val head = Lane(::parsePart)
    /** The detail part of the row opened last: one for the board (`fund-countries`) or one of many (`swing-gates-<nnn>`). */
    val openPart = MutableStateFlow<String?>(null)
    private val details = mutableMapOf<String, Lane<DetailPart>>()
    fun detail(part: String): Lane<DetailPart> = details.getOrPut(part) { Lane(::parseDetail) }
    /** Fundamentals: every scanned name's rule inputs, asked for once a threshold is opened or moved. */
    val matrix = Lane(::parseFundMatrix)
    val wantMatrix = MutableStateFlow(false)
    val refresh = MutableStateFlow<RefreshState>(RefreshState.Idle)
}

/** The Value Chain board's lanes: envelope, `vc-head` part, REFRESH state and the part-cache epoch. */
class ValueChainState {
    val data = Lane(::parseVcData)
    val head = Lane(::parseVcHead)
    val refresh = MutableStateFlow<RefreshState>(RefreshState.Idle)
    val reload = MutableStateFlow(0)
}

/** Per-route Settings read lanes (`settings.<route>`), shared by the Settings sections. */
class SettingsLanes {
    val flow = Lane(::parseFlow)
    val needs = Lane(::parseNeeds)
    val boardInputs = Lane(::parseBoardInputs)
    val fetch = Lane(::parseFetchExtras)
    val tickers = Lane(::parseTickers)
    val llm = Lane(::parseLlmWriters)
    val jobs = Lane(::parseJobs)
    val queue = Lane(::parseQueue)
    val buildState = Lane(::parseBuildState)
    val datasets = Lane(::parseDatasets)
    val automations = Lane(::parseAutomations)
    val files = Lane(::parseFilesPart)
    val control = Lane(::parseControlPart)
    val logs = Lane(::parseLogs)
    val runs = Lane(::parseRuns)
    val sourceTest = Lane(::parseSourceTest)
    private val lookups = mutableMapOf<String, Lane<Lookup>>()
    fun lookup(ticker: String): Lane<Lookup> = lookups.getOrPut(ticker) { Lane(::parseLookup) }
}

private val UNREACHED = IllegalStateException("could not reach the dashboard")

class RcViewModel(app: Application) : AndroidViewModel(app) {
    private val cm = app.getSystemService(ConnectivityManager::class.java)
    private val door = phoneDoor(app)
    private val repo = Repository(FileStore(app.filesDir.resolve("door")), door)
    /** The in-app update: version.json of the download page, read on start and when the app comes back. */
    val updates = UpdateController(
        UpdateChecker(
            OkHttpClient.Builder().connectTimeout(5, TimeUnit.SECONDS).readTimeout(60, TimeUnit.SECONDS).build(),
            BuildConfig.UPDATE_BASE,
            BuildConfig.VERSION_CODE.toLong(),
        ),
    )
    private val screeners = mutableMapOf<String, ScreenerState>()
    private val watchBoards = mutableMapOf<String, Lane<WatchBoard>>()
    private val watchTabs = mutableMapOf<String, Lane<Map<String, JsonObject>>>()
    private val welcomeLanes = mutableMapOf<String, Lane<WidgetPayload>>()
    val watchTabsVersion = MutableStateFlow(0)
    val lists = Lane(::parseWatchLists)
    val valueChain = ValueChainState()
    val comovement = CoState(door, repo)
    val related = RelState(door, repo)
    val sec13f = Sec13fState(door, repo)
    val leaps = LeapsState(door, repo)
    val companyLists = ListsState(repo)
    val credit = CreditState(door, repo)
    val backtest = BacktestState(door, repo)
    val oipd = OipdState(door, repo)
    val oipdOdds = OipdOddsState(door)
    val financials = FinState(door, repo)
    val news = NewsState(door, repo)
    val company = CompanyState(door)
    val rotation = RotationState(door, repo)
    val spx = SpxState(door, repo)
    val earnings = Lane(::parseEarnings)
    val earnFetch = BoardFetch(door, "earnings", "dates")
    val today = Lane(::parseToday)
    val welcomePress = MutableStateFlow(false)
    private var welcomeJob: Job? = null
    val vix = Lane(::parseVix)
    /** The owner's positions (#1818): in memory only, never a file. */
    val portfolio = PrivateLane(door, ::parsePortfolio)
    /** Which of the report's accounts, by its place. */
    private var portfolioAccount = 0
    val settings = SettingsLanes()
    val alerts = AlertsState(door)
    /** The screen a notification was tapped for, until the frame has opened it. */
    val asked = MutableStateFlow<String?>(null)
    val alertAsks = AlertsAsks(
        press = { path, body, done -> viewModelScope.launch { if (alerts.press(path, body)) done() } },
        yes = { ask, done -> viewModelScope.launch { if (alerts.yes(ask)) done() } },
        no = alerts::no, say = alerts::say, names = { viewModelScope.launch { alerts.readNames() } },
    )

    private suspend fun readValueChain() {
        val s = valueChain
        s.data.run(repo, "module_value_chain", "api/v1/boards/module_value_chain")
        s.head.run(repo, "module_value_chain.vc-head", "api/v1/boards/module_value_chain/part/vc-head")
    }

    fun refreshValueChain() = viewModelScope.launch { readValueChain() }

    /** Value Chain REFRESH: v1's model-only run (`module_value_chain/refresh`), then reload envelope, head and parts. */
    fun pressValueChainRefresh() {
        val s = valueChain
        if (s.refresh.value == RefreshState.Running) return
        s.refresh.value = RefreshState.Running
        viewModelScope.launch {
            val note = withContext(Dispatchers.IO) { runRefresh(door, "module_value_chain/refresh") }
            if (note == null) {
                readValueChain()
                s.reload.value += 1
            }
            s.refresh.value = note?.let { RefreshState.Failed(it) } ?: RefreshState.Idle
        }
    }

    fun refreshComovement() = viewModelScope.launch { comovement.read() }

    fun pressComovementRefresh() {
        viewModelScope.launch { comovement.press() }
    }

    /** A saved view's setting; null is the board's own. A press ([computeComovement]) also starts the job. */
    fun wantComovement(setting: CoSetting?) = viewModelScope.launch { comovement.want(setting) }

    fun computeComovement(setting: CoSetting) = viewModelScope.launch { comovement.compute(setting) }

    fun refreshRelated() = viewModelScope.launch { related.read() }

    fun pressRelatedRefresh() {
        viewModelScope.launch { related.press() }
    }

    /** The company on the Relatedness page, or the same one once more. */
    fun openRelated(ticker: String?) = viewModelScope.launch { related.open(ticker) }
    fun rereadRelated() = viewModelScope.launch { related.again() }

    fun refreshAlerts() = viewModelScope.launch { alerts.read() }

    fun refreshVix() = viewModelScope.launch { vix.run(repo, VIX_BOARD, "api/v1/boards/$VIX_BOARD") }

    /** Portfolio is read-only: Refresh reads the stored report again and asks IBKR nothing. */
    fun refreshPortfolio() = viewModelScope.launch { portfolio.run(portfolioPath(portfolioAccount)) }
    fun pressPortfolioRefresh() {
        refreshPortfolio()
    }
    fun pickPortfolio(account: Int) {
        portfolioAccount = account
        refreshPortfolio()
    }

    /** LEAPS has no job: Refresh reads the store again. */
    fun refreshLeaps() = viewModelScope.launch { leaps.read() }
    fun pressLeapsRefresh() {
        refreshLeaps()
    }
    fun pickLeaps(day: String?) = viewModelScope.launch { leaps.pick(day) }

    /** Nor have the two lists of companies. */
    fun refreshCompanyList(board: String) = viewModelScope.launch { companyLists.read(board) }

    /** The Credit Report has no job either, and no press here starts the reading of a report. */
    fun refreshCredit() = viewModelScope.launch { credit.read() }
    fun pressCreditRefresh() {
        refreshCredit()
    }
    /** Backtest: read only here; a rule is run on the web. */
    fun refreshBacktest() = viewModelScope.launch { backtest.read() }
    fun pressBacktestRefresh() {
        refreshBacktest()
    }
    fun openBacktest(key: String?) = viewModelScope.launch { backtest.open(key) }
    fun pickCredit(week: String?) = viewModelScope.launch { credit.pick(week) }

    /** Sector Rotation has no job here: Refresh reads the store again. */
    fun refreshRotation() = viewModelScope.launch { rotation.read() }
    fun pressRotationRefresh() {
        refreshRotation()
        refreshLists()
    }
    fun readRotationTrail(path: String) {
        viewModelScope.launch { rotation.readTrail(path) }
    }
    fun openRotationFund(ticker: String) {
        viewModelScope.launch { rotation.open(ticker) }
    }
    fun pressNewsRefresh() {
        viewModelScope.launch { news.read() }
    }
    fun readNewsNames() {
        viewModelScope.launch { news.readNames() }
    }
    fun pickNews(ticker: String) {
        viewModelScope.launch { news.pick(ticker) }
    }
    fun askNews(ticker: String) {
        viewModelScope.launch { news.ask(ticker) }
    }

    /** The ticker page: read from the store when it opens; [again] reads it past what the door kept. */
    fun openCompany(ticker: String, again: Boolean = false) {
        viewModelScope.launch { company.open(ticker, again) }
        refreshLists()
    }
    /** Every known name, for the search at the top: read once, when it is first opened. */
    fun readTickers() {
        if (settings.tickers.parsed.value == null) viewModelScope.launch { settings.tickers.run(repo, "settings.tickers", SettingsRoutes.TICKERS) }
    }

    /** Implied Probability is fitted when a name is opened; [again] fits it once more. */
    fun openOipd(ticker: String, again: Boolean = false) {
        viewModelScope.launch { oipd.open(ticker, again) }
    }
    fun openOipdOdds() {
        viewModelScope.launch { oipdOdds.open() }
    }

    /** SPX Gamma: a press of Refresh builds the open day again from the store and starts no job; [fetchSpx] is v1's Fetch. */
    fun refreshSpx() = viewModelScope.launch { spx.read() }
    fun pressSpxRefresh() {
        viewModelScope.launch { spx.read(again = true) }
    }
    fun pickSpx(day: String?) {
        viewModelScope.launch { spx.pick(day) }
    }
    fun openSpxStock(ticker: String?) {
        viewModelScope.launch { spx.openStock(ticker) }
    }
    fun fetchSpx(day: String) {
        viewModelScope.launch { spx.fetchDay(day) }
    }

    /** Earnings Radar: a press of Refresh reads the page the last Fetch wrote once more; [fetchEarnings] is v1's Fetch. */
    fun refreshEarnings(again: Boolean = false) = viewModelScope.launch { earnings.run(repo, EARN_BOARD, earnPath(again)) }
    fun pressEarningsRefresh() { refreshEarnings(again = true) }
    fun fetchEarnings(days: List<String>) {
        viewModelScope.launch { if (earnFetch.run(days)) refreshEarnings(again = true) }
    }
    /** What the Fetch window says before a press; a door that is down is said there too. */
    suspend fun earningsBefore(days: List<String>): EarnBefore = withContext(Dispatchers.IO) {
        runCatching { door.send(earnBeforePath(days)) }.fold({ (code, body) -> parseEarnBefore(code, body) }, { EarnBefore(down = it.javaClass.simpleName) })
    }
    /** "Moves around earnings" of a name: a live read of the stored prices, not kept on the phone. */
    suspend fun earningsAround(ticker: String): EaRead = withContext(Dispatchers.IO) {
        runCatching { door.send(earnAroundPath(ticker)) }.fold({ (code, body) -> parseAround(code, body) }, { EaRead(failed = it.javaClass.simpleName) })
    }
    fun putEarningsBack(page: String) {
        viewModelScope.launch { if (earnFetch.putBack(page)) refreshEarnings(again = true) }
    }

    /** Financials: the models of a company are computed when it is opened; [again] computes them, and reads the names, once more. */
    fun openFinancials(ticker: String, again: Boolean = false) {
        viewModelScope.launch { financials.open(ticker, again) }
        viewModelScope.launch { financials.readNames(again) }
    }

    fun refreshSec13f() = viewModelScope.launch { sec13f.read() }

    fun pressSec13fRefresh() {
        viewModelScope.launch { sec13f.press() }
    }

    /** How many parts of the rows the SEC 13F list needs, and the row that is open. */
    fun wantSec13f(parts: Int) = viewModelScope.launch { sec13f.want(parts) }
    fun openSec13f(ticker: String?) = viewModelScope.launch { sec13f.open(ticker) }
    fun rereadSec13f() = viewModelScope.launch { sec13f.again() }

    fun screener(key: String): ScreenerState = screeners.getOrPut(key) { ScreenerState() }

    /** One lane per Welcome widget part (`welcome.<part>`); its parser is the widget's own slice function. */
    fun welcomeLane(widget: WidgetDef): Lane<WidgetPayload> = welcomeLanes.getOrPut(widget.part) {
        Lane { bytes -> parseWidget(widget.part, widget.select, bytes) }
    }

    /** The Welcome tab's parts, read one after another (small parts, one worker): a board slice falls back to the
     * whole board on 404, as the web hub does while a board has not written its part yet. */
    fun refreshWelcome(day: Boolean = true): Job = welcomeJob?.takeIf { it.isActive } ?: viewModelScope.launch {
        if (day) today.run(repo, TODAY_KEY, TODAY_PATH)
        for (w in ALL_WIDGETS) {
            val lane = welcomeLane(w)
            lane.run(repo, "welcome.${w.part}", "api/v1/boards/${w.board}/part/${w.part}")
            if (WIDGETS.any { it.id == w.id } && lane.snapshot.value?.problem == Problem.NoEnvelope) {
                lane.run(repo, "welcome.${w.part}", "api/v1/boards/${w.board}")
            }
        }
    }.also { welcomeJob = it }

    /** Refresh on Welcome: the pass that is running ends first, so that one part is never read twice at once. */
    fun pressWelcomeRefresh() = viewModelScope.launch {
        welcomePress.value = true
        try {
            welcomeJob?.join()
            refreshWelcome().join()
        } finally {
            welcomePress.value = false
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
                // The 3-month lines stay up meanwhile, so that an edit does not blank or re-sort the rows.
                val trend = "${payload.listId}.trend"
                watchTabs.filterKeys { it.startsWith("${payload.listId}.") && it != trend }.forEach { it.value.parsed.value = null }
                if (trend in watchTabs) refreshWatchTab(payload.listId, "trend")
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

    suspend fun pollQuotes(listId: String?, sym: String? = null, flow: String? = null) {
        QuoteHub.poll(door, list = listId, board = null, sym = sym, flow = flow, metered = { cm.isActiveNetworkMetered })
    }

    /** The opened ticker's bars as [choice] asks for them, every 5 s. The ingest streams them only while [pollQuotes] names the
     * ticker. The last chart stays until a new choice is answered. */
    suspend fun pollBars(ui: LiveUiState, sym: String, choice: LiveChoice) {
        ui.refused = null
        pollStored(door, "bars", sym, 5_000L, { cm.isActiveNetworkMetered }, choice.query, { if (ui.choice == choice) ui.refused = it }) { text ->
            withContext(Dispatchers.Default) { parseBars(text) }?.let { if (ui.sym == sym && ui.choice == choice) ui.bars = it; it.ts }
        }
    }

    /** What the door can calculate, once per start; the plain chart needs none of it, so a failure only leaves the choices away. */
    suspend fun loadIndicators(ui: LiveUiState) {
        if (ui.registry != null) return
        val got = withContext(Dispatchers.IO) { runCatching { door.getText("api/v1/indicators") }.getOrNull()?.takeIf { it.first == 200 }?.let { parseRegistry(it.second) } } ?: return
        ui.registry = got
        ui.choice = clean(ui.choice, got)
    }

    suspend fun pollFlow(ui: LiveUiState, sym: String) = pollStored(door, "flow", sym, 1_000L, { cm.isActiveNetworkMetered }) { text ->
        withContext(Dispatchers.Default) { parseLiveFlow(text) }?.let { if (ui.sym == sym) ui.table = take(ui.table, it); it.ts }
    }

    /** The envelope, then its head part (`fund-head`: the footer's statements source). The open row's detail part is
     * read again too, so a new run's sheet gets the new run's figures (a 304 while they are unchanged). */
    fun refreshBoard(key: String) = viewModelScope.launch {
        val s = screener(key)
        s.board.run(repo, key, "api/v1/boards/$key")
        s.board.parsed.value?.head?.let { s.head.run(repo, "$key.$it", "api/v1/boards/$key/part/$it") }
        s.openPart.value?.let { s.detail(it).run(repo, "$key.$it", "api/v1/boards/$key/part/$it") }
        if (s.wantMatrix.value) s.matrix.run(repo, "$key.$FUND_MATRIX", "api/v1/boards/$key/part/$FUND_MATRIX")
    }

    /** From here on the board's re-reads carry the scanned names too (a 304 while they are unchanged). */
    fun wantMatrix(key: String) {
        val s = screener(key)
        if (s.wantMatrix.value) return
        s.wantMatrix.value = true
        viewModelScope.launch { s.matrix.run(repo, "$key.$FUND_MATRIX", "api/v1/boards/$key/part/$FUND_MATRIX") }
    }

    /** The open row's detail part, read when it is not here yet or belongs to another run (plan step 2b), then kept on
     * disk. The layout names one part for every row, or the row names its own (Swing). */
    fun openRow(key: String, tab: ScreenTab, row: ScreenRow) {
        val s = screener(key)
        val own = SCREEN_KITS[key]?.detailPart
        // A tab without a part (Turnaround) shows what the board's part already holds.
        val part = (if (own != null) own(row.payload) else tab.detailPart) ?: return
        s.openPart.value = part
        val lane = s.detail(part)
        if (!lane.refreshing.value && lane.parsed.value?.of(s.board.parsed.value?.runId) == null) {
            viewModelScope.launch { lane.run(repo, "$key.$part", "api/v1/boards/$key/part/$part") }
        }
    }

    /** REFRESH (D7 = B): run the board's job, then read the envelope again so the new run shows. */
    fun pressRefresh(key: String) {
        val s = screener(key)
        if (s.refresh.value == RefreshState.Running) return
        s.refresh.value = RefreshState.Running
        viewModelScope.launch {
            val note = withContext(Dispatchers.IO) { runRefresh(door, SCREEN_KITS[key]?.job ?: key) }
            if (note == null) refreshBoard(key).join()
            s.refresh.value = note?.let { RefreshState.Failed(it) } ?: RefreshState.Idle
        }
    }

    fun refreshLists() = viewModelScope.launch { lists.run(repo, "watchlists", "api/v1/proxy/api/watchlists") }

    /** The Settings screen's own reads, one per route and cached by `settings.<route>` (re-read by the 15 s loop). */
    suspend fun refreshSettings() {
        settings.flow.run(repo, "settings.flow", SettingsRoutes.FLOW)
        settings.needs.run(repo, "settings.needs", SettingsRoutes.NEEDS)
        settings.boardInputs.run(repo, "settings.board-inputs", SettingsRoutes.BOARD_INPUTS)
        settings.fetch.run(repo, "settings.fetch-extras", SettingsRoutes.FETCH_EXTRAS)
        settings.tickers.run(repo, "settings.tickers", SettingsRoutes.TICKERS)
        settings.llm.run(repo, "settings.llm-writers", SettingsRoutes.LLM_WRITERS)
        settings.jobs.run(repo, "settings.jobs", SettingsRoutes.JOBS)
        settings.queue.run(repo, "settings.queue", SettingsRoutes.QUEUE)
        settings.buildState.run(repo, "settings.build-state", SettingsRoutes.BUILD_STATE)
        settings.datasets.run(repo, "settings.datasets", SettingsRoutes.DATASETS)
        settings.automations.run(repo, "settings.automations", SettingsRoutes.AUTOMATIONS)
        settings.runs.run(repo, "settings.runs", SettingsRoutes.RUNS)
        if (partsTurn++ % PARTS_EVERY == 0) refreshParts()
    }

    /** Data sources: the last comparison's counts; they change once a day, so the page asks when it is opened. */
    suspend fun refreshSourceTest() = settings.sourceTest.run(repo, "settings.source-test", SettingsRoutes.SOURCE_TEST)

    private var partsTurn = 0

    /** The served files and their control, from the dashboard's flow model: read now and then, and after a press. */
    private suspend fun refreshParts() {
        settings.files.run(repo, "settings.files", FILES_PATH)
        settings.control.run(repo, "settings.control", CONTROL_PATH)
    }

    fun partPresses() = PartPresses(
        sample = { table, kept, done -> doorGet(samplePath(table, kept), ::parseSample) { got -> done(got.fold({ it }, { Result.failure(UNREACHED) })) } },
        filter = { name, on, done ->
            settingsPress(stockFilterPath(name), "{\"on\":$on}", "v2", plain = false) { got -> done(got.fold({ (code, text) -> switchRefusal(code, text) }, { UNREACHED.message })) }
        },
        recount = { onStatus, done ->
            viewModelScope.launch {
                done(withContext(Dispatchers.IO) { runJob(door, RECOUNT_JOB, emptyMap(), "Recount", onStatus = onStatus, join = true) })
            }
        },
        login = { done -> settingsPress(LOGIN_PATH, null, "v2", plain = false) { got -> done(got.fold({ (code, text) -> loginAddress(code, text) }, { Result.failure(UNREACHED) })) } },
        // A press makes the dashboard build a newer model behind its answer: read again 3, 6 and 12 s later while it does.
        reread = {
            viewModelScope.launch {
                refreshParts()
                for (wait in listOf(3_000L, 6_000L, 12_000L)) {
                    if (listOf(settings.files.parsed.value?.age, settings.control.parsed.value?.age).none { it?.rebuilding == true }) break
                    delay(wait)
                    refreshParts()
                }
            }
        },
    )

    val jobsLane = JobsLane()

    /** The dashboard's jobs, asked every 2 s while one runs, as v1, every 15 s otherwise, and at once after a press. */
    suspend fun watchJobs() {
        while (true) {
            val presses = JOB_PRESSES.value
            val list = withContext(Dispatchers.IO) { runCatching { door.getText(SettingsRoutes.JOBS) } }.getOrNull()
                ?.takeIf { it.first in 200..299 }?.let { withContext(Dispatchers.Default) { runCatching { parseJobs(it.second.toByteArray()) }.getOrNull() } }
            list?.let(jobsLane::take)
            withTimeoutOrNull(if (list?.any { it.active } == true) JOBS_BUSY_MS else JOBS_IDLE_MS) { JOB_PRESSES.first { it != presses } }
        }
    }

    /** v1's header facts of a board; null when they could not be read. */
    suspend fun readFacts(board: String): BoardFacts? = withContext(Dispatchers.IO) {
        runCatching { door.getText(factsPath(board)).let { (code, text) -> parseFacts(board, code, text) } }.getOrNull()
    }

    fun cancelJob(job: JobRow) = settingsPress(cancelJobPath(job.id), null, "dashboard", plain = true) { got ->
        jobsLane.said.value = got.fold({ (code, text) -> if (code in 200..299) null else errorText(text.toByteArray()) ?: "HTTP $code" }, { UNREACHED.message })
            ?.let { JobSaid(false, "Cannot cancel: $it") }
        JOB_PRESSES.update { it + 1 }
    }

    private var logsJob: kotlinx.coroutines.Job? = null
    private var logsFrom: String? = null

    /** One cache per source and run, and only the newest read may land: a slow answer for the old source never
     * paints over the new one. */
    fun refreshLogs(src: String, run: String): kotlinx.coroutines.Job {
        val key = "settings.logs.$src.$run"
        logsJob?.cancel()
        if (logsFrom != key) { settings.logs.parsed.value = null; settings.logs.snapshot.value = null; logsFrom = key }
        return viewModelScope.launch { settings.logs.run(repo, key, SettingsRoutes.logs(src, run, 200)) }.also { logsJob = it }
    }

    fun loadLookup(ticker: String) {
        viewModelScope.launch {
            settings.lookup(ticker).run(repo, "settings.lookup.$ticker", SettingsRoutes.lookup(ticker))
        }
    }

    /** A saved-views / scan-settings GET (same Door seam; done on the callback's own dispatcher). */
    fun doorGet(path: String, done: (Result<Pair<Int, String>>) -> Unit) = doorGet(path, { code, text -> code to text }, done)

    /** A GET whose answer is parsed off Main as well; `done` gets the parsed value (or the failure) on Main. */
    fun <T> doorGet(path: String, parse: (Int, String) -> T, done: (Result<T>) -> Unit) {
        viewModelScope.launch {
            val res = withContext(Dispatchers.IO) { runCatching { door.getText(path).let { (code, text) -> parse(code, text) } } }
            done(res)
        }
    }

    /** A v2 panel JSON POST: saved views and scan settings both write as `X-RC-Panel: v2`. */
    fun doorPost(path: String, body: String, done: (Result<Pair<Int, String>>) -> Unit) {
        viewModelScope.launch {
            val res = withContext(Dispatchers.IO) { runCatching { door.postJson(path, body, "v2") } }
            done(res)
        }
    }

    /** One Settings press: JSON through `postJson`, or a bare panel POST for cancel / automations. Never retried. */
    fun settingsPress(
        path: String,
        body: String?,
        panel: String,
        plain: Boolean,
        done: (Result<Pair<Int, String>>) -> Unit,
    ) {
        viewModelScope.launch {
            val res = withContext(Dispatchers.IO) {
                runCatching { if (plain) door.post(path, panel) else door.postJson(path, body ?: "{}", panel) }
            }
            done(res)
        }
    }
}

class MainActivity : ComponentActivity() {
    private val vm: RcViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // `adb shell am start -e theme light` sets the stored theme (the screenshot runs use it).
        intent.getStringExtra("theme")?.let { ThemePref.set(this, it) }
        enableEdgeToEdge()
        AlertWorker.schedule(applicationContext)
        // Opened again from the recent apps, the activity still carries the tap of long ago.
        if (savedInstanceState == null && intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY == 0) vm.asked.value = intent.getStringExtra(AlertNotices.EXTRA_SCREEN)
        setContent { App(vm) }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        intent.getStringExtra(AlertNotices.EXTRA_SCREEN)?.let { vm.asked.value = it }
    }
}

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
    var checkingUpdate by remember { mutableStateOf(false) }
    var checkNote by remember { mutableStateOf<String?>(null) }
    val offer by vm.updates.offer.collectAsState()
    val installState by vm.updates.state.collectAsState()
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val page = pager.currentPage
    val dest = DESTS[page]

    val screenersKey = groupBoard["Screeners"] ?: (DESTS[2] as Dest.Group).boards.first().key
    val moreKey = groupBoard["More"] ?: (DESTS[3] as Dest.Group).boards.first().key
    val screener = remember(screenersKey) { vm.screener(screenersKey) }
    val screenerParsed by screener.board.parsed.collectAsState()
    val kit = SCREEN_KITS[screenersKey]
    val chips = (kit ?: FUND_KIT).rules
    val screenerUi = remember(screenersKey) { ScreenerUiState(chips.start()) }
    val viewsUi: ViewsUi? = if (kit != null) rememberViewsUi(
        screen = screenersKey,
        capture = {
            val tabs = screenerParsed?.tabs.orEmpty()
            val tab = tabs.firstOrNull { it.id == screenerUi.tabId } ?: tabs.firstOrNull()
            captureScreenerView(
                tabTitle = tab?.title ?: "",
                sort = screenerUi.sort,
                filters = screenerUi.filters,
                query = screenerUi.query,
                thresholds = screenerUi.thresholds,
                chips = chips,
            )
        },
        apply = { state ->
            val v = applyScreenerView(state, chips, kit?.tuning?.clean)
            val tabs = screenerParsed?.tabs.orEmpty()
            val t = tabs.firstOrNull { it.title == v.tabTitle } ?: tabs.firstOrNull()
            screenerUi.tabId = t?.id
            screenerUi.sort = sortFor(v.sort, t?.columns.orEmpty())
            screenerUi.filters = v.filters
            screenerUi.query = v.query
            screenerUi.thresholds = v.thresholds
        },
        get = { path, done -> vm.doorGet(path, done) },
        post = { path, body, done -> vm.doorPost(path, body, done) },
    ) else null
    val listsSnap by vm.lists.snapshot.collectAsState()
    val listsParsed by vm.lists.parsed.collectAsState()
    val listsBusy by vm.lists.refreshing.collectAsState()
    val watchTabsVersion by vm.watchTabsVersion.collectAsState()
    var settingsSection by remember { mutableStateOf<String?>(null) }
    var watchList by rememberSaveable { mutableStateOf(FIRST_LIST) }
    var watchTab by rememberSaveable { mutableStateOf<String?>(null) }
    var livePicked by rememberSaveable { mutableStateOf("") }
    val liveList = remember(listsParsed, livePicked) { liveListId(listsParsed, livePicked) }
    val vcSnap by vm.valueChain.data.snapshot.collectAsState()
    val vcData by vm.valueChain.data.parsed.collectAsState()
    val vcHead by vm.valueChain.head.parsed.collectAsState()
    val vcRefresh by vm.valueChain.refresh.collectAsState()
    val vcReload by vm.valueChain.reload.collectAsState()
    val coSnap by vm.comovement.board.snapshot.collectAsState()
    val coRun by vm.comovement.board.parsed.collectAsState()
    val coPick by vm.comovement.pick.collectAsState()
    val coRefresh by vm.comovement.refresh.collectAsState()
    val coUi = remember { CoUiState() }
    val onCo = page == 3 && moreKey == CO_BOARD
    // Kept once the board was opened: its filters and setting stay too when another board of the group is looked at.
    val coOpened = remember { booleanArrayOf(false) }
    if (moreKey == CO_BOARD) coOpened[0] = true
    val coViews: ViewsUi? = if (coOpened[0]) rememberViewsUi(
        screen = CO_BOARD,
        capture = { coViewState(coUi.filters, coPick.wanted, coUi.level, coUi.only) },
        apply = { state ->
            coUi.filters = applyScreenerView(state, CO_RULES).filters
            coUi.level = (state?.get("level") as? JsonPrimitive)?.intOrNull ?: 0
            coUi.only = (state?.get("only") as? JsonPrimitive)?.booleanOrNull ?: false
            vm.wantComovement(coSettingFrom(state?.get("setting")))
        },
        get = { path, done -> vm.doorGet(path, done) },
        post = { path, body, done -> vm.doorPost(path, body, done) },
    ) else null
    val relSnap by vm.related.board.snapshot.collectAsState()
    val relRun by vm.related.board.parsed.collectAsState()
    val relHead by vm.related.head.parsed.collectAsState()
    val relHeadSnap by vm.related.head.snapshot.collectAsState()
    val relHeadAsked by vm.related.headAsked.collectAsState()
    val relPeers by vm.related.peers.collectAsState()
    val relRefresh by vm.related.refresh.collectAsState()
    val relUi = remember { RelUiState() }
    val onRel = page == 3 && moreKey == REL_BOARD
    val relOpened = remember { booleanArrayOf(false) }
    if (moreKey == REL_BOARD) relOpened[0] = true
    val relViews: ViewsUi? = if (relOpened[0]) rememberViewsUi(
        screen = REL_BOARD,
        capture = relUi::capture,
        apply = relUi::show,
        get = { path, done -> vm.doorGet(path, done) },
        post = { path, body, done -> vm.doorPost(path, body, done) },
    ) else null
    val f13Snap by vm.sec13f.board.snapshot.collectAsState()
    val f13Run by vm.sec13f.board.parsed.collectAsState()
    val f13Rows by vm.sec13f.rows.collectAsState()
    val f13Opened by vm.sec13f.opened.collectAsState()
    val f13Beside by vm.sec13f.beside.collectAsState()
    val f13Now by vm.sec13f.now.collectAsState()
    val f13Refresh by vm.sec13f.refresh.collectAsState()
    val f13Ui = remember {
        val prefs = context.getSharedPreferences("rc", Context.MODE_PRIVATE)
        F13UiState(object : F13Kept {
            override fun get(key: String) = prefs.getString("rc.sec13f.$key", null)
            override fun set(key: String, value: String) = prefs.edit().putString("rc.sec13f.$key", value).apply()
        })
    }
    val f13Asks = remember { F13Asks(vm.sec13f::ask, vm.sec13f::type, vm.sec13f::names) }
    val onF13 = page == 3 && moreKey == F13_BOARD
    val f13Seen = remember { booleanArrayOf(false) }
    if (moreKey == F13_BOARD) f13Seen[0] = true
    val f13Views: ViewsUi? = if (f13Seen[0]) rememberViewsUi(
        screen = F13_BOARD,
        capture = f13Ui::capture,
        apply = f13Ui::show,
        get = { path, done -> vm.doorGet(path, done) },
        post = { path, body, done -> vm.doorPost(path, body, done) },
    ) else null
    val vixSnap by vm.vix.snapshot.collectAsState()
    val vixRun by vm.vix.parsed.collectAsState()
    val leapsSnap by vm.leaps.board.snapshot.collectAsState()
    val leapsAnswer by vm.leaps.board.parsed.collectAsState()
    val leapsPicked by vm.leaps.picked.collectAsState()
    val leapsRead by vm.leaps.board.refreshing.collectAsState()
    val leapsBusy = leapsRead || leapsPicked?.reading == true
    val leapsUi = remember { LeapsUiState() }
    // The bar size and the indicators are one choice for every ticker, kept on this phone.
    val livePrefs = remember { context.getSharedPreferences("rc", Context.MODE_PRIVATE) }
    val liveUi = rememberSaveable(saver = LiveUiState.Saver) { LiveUiState().apply { choice = choiceOf(livePrefs.getString(LIVE_CHART, null)) } }
    LaunchedEffect(liveUi.choice) { livePrefs.edit().putString(LIVE_CHART, liveUi.choice.query).apply() }
    val vixUi = remember { VixUiState() }
    val pfSnap by vm.portfolio.snapshot.collectAsState()
    val pfAnswer by vm.portfolio.parsed.collectAsState()
    val pfBusy by vm.portfolio.refreshing.collectAsState()
    val pfUi = remember { PortfolioUiState() }
    val onPf = page == 3 && moreKey == PF_BOARD
    // No picture of the owner's positions, not in the list of open apps either: also while the page is swiped in or out.
    val pfSeen by remember(moreKey) { derivedStateOf { moreKey == PF_BOARD && (pager.currentPage == 3 || pager.targetPage == 3 || pager.currentPage == 2 && pager.currentPageOffsetFraction > 0f) } }
    val window = LocalActivity.current?.window
    DisposableEffect(pfSeen, window) {
        if (pfSeen) window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        onDispose { window?.clearFlags(WindowManager.LayoutParams.FLAG_SECURE) }
    }
    val onLeaps = page == 3 && moreKey == LEAPS_BOARD
    val leapsSeen = remember { booleanArrayOf(false) }
    if (moreKey == LEAPS_BOARD) leapsSeen[0] = true
    val leapsViews: ViewsUi? = if (leapsSeen[0]) rememberViewsUi(
        screen = LEAPS_BOARD,
        capture = leapsUi::capture,
        apply = leapsUi::show,
        get = { path, done -> vm.doorGet(path, done) },
        post = { path, body, done -> vm.doorPost(path, body, done) },
    ) else null
    // The two lists of companies: the one last opened keeps its rows, its choices and its views.
    val onList = page == 3 && moreKey in LIST_BOARDS
    val listSeen = remember { arrayOf<String?>(null) }
    if (moreKey in LIST_BOARDS) listSeen[0] = moreKey
    val listKey = listSeen[0]
    val listSnap = listKey?.let { k -> key(k) { vm.companyLists[k].snapshot.collectAsState().value } }
    val listAnswer = listKey?.let { k -> key(k) { vm.companyLists[k].parsed.collectAsState().value } }
    val listBusy = listKey?.let { k -> key(k) { vm.companyLists[k].refreshing.collectAsState().value } } == true
    val listUis = remember { LIST_BOARDS.associateWith { ListUiState() } }
    val listUi = listKey?.let { listUis.getValue(it) }
    val listViews: ViewsUi? = if (listKey != null && listUi != null) rememberViewsUi(
        screen = listKey,
        capture = listUi::capture,
        apply = listUi::show,
        get = { path, done -> vm.doorGet(path, done) },
        post = { path, body, done -> vm.doorPost(path, body, done) },
    ) else null
    val creditSnap by vm.credit.board.snapshot.collectAsState()
    val creditAnswer by vm.credit.board.parsed.collectAsState()
    val creditPicked by vm.credit.picked.collectAsState()
    val creditDebts by vm.credit.debts.parsed.collectAsState()
    val creditDebtsSnap by vm.credit.debts.snapshot.collectAsState()
    val creditRead by vm.credit.board.refreshing.collectAsState()
    val creditDebtsRead by vm.credit.debts.refreshing.collectAsState()
    val creditBusy = creditRead || creditDebtsRead || creditPicked?.reading == true
    val creditUi = remember { CreditUiState() }
    val onCredit = page == 3 && moreKey == CREDIT_BOARD
    val backSnap by vm.backtest.board.snapshot.collectAsState()
    val backAnswer by vm.backtest.board.parsed.collectAsState()
    val backOpened by vm.backtest.opened.collectAsState()
    val backRead by vm.backtest.board.refreshing.collectAsState()
    val backBusy = backRead || backOpened?.reading == true
    val backUi = remember { BacktestUiState() }
    val onBack = page == 3 && moreKey == BACKTEST_BOARD
    val creditSeen = remember { booleanArrayOf(false) }
    if (moreKey == CREDIT_BOARD) creditSeen[0] = true
    val creditViews: ViewsUi? = if (creditSeen[0]) rememberViewsUi(
        screen = CREDIT_BOARD,
        capture = creditUi::capture,
        apply = creditUi::show,
        get = { path, done -> vm.doorGet(path, done) },
        post = { path, body, done -> vm.doorPost(path, body, done) },
    ) else null
    val oipdRead by vm.oipd.read.collectAsState()
    val oipdNames by vm.oipd.names.collectAsState()
    val oipdUi = remember { OipdUiState() }
    val oipdOdds by vm.oipdOdds.read.collectAsState()
    val onOipdOdds = oipdUi.place.tab == "odds"
    val onOipd = page == 3 && moreKey == OIPD_BOARD
    val oipdSeen = remember { booleanArrayOf(false) }
    if (moreKey == OIPD_BOARD) oipdSeen[0] = true
    val oipdViews: ViewsUi? = if (oipdSeen[0]) rememberViewsUi(
        screen = OIPD_BOARD,
        capture = oipdUi::capture,
        apply = oipdUi::show,
        get = { path, done -> vm.doorGet(path, done) },
        post = { path, body, done -> vm.doorPost(path, body, done) },
    ) else null
    val finRead by vm.financials.read.collectAsState()
    val finNames by vm.financials.names.collectAsState()
    val finUnread by vm.financials.unread.collectAsState()
    val finUi = remember { FinUiState() }
    val onFin = page == 3 && moreKey == FIN_BOARD
    val finSeen = remember { booleanArrayOf(false) }
    if (moreKey == FIN_BOARD) finSeen[0] = true
    val finViews: ViewsUi? = if (finSeen[0]) rememberViewsUi(
        screen = FIN_BOARD,
        capture = finUi::capture,
        apply = finUi::show,
        get = { path, done -> vm.doorGet(path, done) },
        post = { path, body, done -> vm.doorPost(path, body, done) },
    ) else null
    val newsAnswer by vm.news.answer.collectAsState()
    val newsSnap by vm.news.snapshot.collectAsState()
    val newsReading by vm.news.reading.collectAsState()
    val newsReason by vm.news.reason.collectAsState()
    val newsStopped by vm.news.stopped.collectAsState()
    val newsNames by vm.news.names.collectAsState()
    val newsStock by vm.news.stock.collectAsState()
    val newsAsking by vm.news.asking.collectAsState()
    val newsUi = remember { NewsUiState() }
    val newsAsks = remember { NewsAsks(vm::readNewsNames, vm::pickNews, vm::askNews) }
    val onNews = page == 3 && moreKey == NEWS_BOARD
    val newsSeen = remember { booleanArrayOf(false) }
    if (moreKey == NEWS_BOARD) newsSeen[0] = true
    val newsViews: ViewsUi? = if (newsSeen[0]) rememberViewsUi(
        screen = NEWS_BOARD,
        capture = newsUi::capture,
        apply = newsUi::show,
        get = { path, done -> vm.doorGet(path, done) },
        post = { path, body, done -> vm.doorPost(path, body, done) },
    ) else null
    val watchLane = remember(watchList) { vm.watchBoard(watchList) }
    val watchSnap by watchLane.snapshot.collectAsState()
    val watchParsed by watchLane.parsed.collectAsState()
    val watchBusy by watchLane.refreshing.collectAsState()
    val actualWatchId = watchParsed?.payload?.listId ?: ""
    val watchShownTab = watchTab ?: watchParsed?.payload?.tab ?: "price"
    // Price rides the board's own answer and asks for its 3-month lines after it, as the web does.
    val watchPart = if (watchShownTab == "price") "trend" else watchShownTab
    val watchTabLane = remember(actualWatchId, watchPart) { if (actualWatchId.isNotEmpty()) vm.watchTab(actualWatchId, watchPart) else null }
    val noSnap = remember { MutableStateFlow<Snapshot?>(null) }
    val noValues = remember { MutableStateFlow<Map<String, JsonObject>?>(null) }
    val watchTabSnap by (watchTabLane?.snapshot ?: noSnap).collectAsState()
    val watchTabValues by (watchTabLane?.parsed ?: noValues).collectAsState()
    val settingsFlowSnap by vm.settings.flow.snapshot.collectAsState()
    val jobs by vm.jobsLane.jobs.collectAsState()
    val jobSaid by vm.jobsLane.said.collectAsState()
    val jobsDone by vm.jobsLane.done.collectAsState()
    var facts by remember { mutableStateOf<BoardFacts?>(null) }
    val boardOn = { p: Int -> when (p) { 0 -> "module_welcome"; 1 -> "module_watchlists"; 2 -> screenersKey; else -> moreKey } }
    // The page the swipe comes to rest on: the ones it passes are not opened.
    val openTab = boardOn(pager.settledPage)
    val barMenu = remember { BarMenu() }
    LaunchedEffect(Unit) { lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) { vm.watchJobs() } }
    LaunchedEffect(openTab) { vm.jobsLane.opened(openTab) }
    LaunchedEffect(openTab, jobsDone) { vm.readFacts(openTab)?.let { facts = it } }
    // The boards that are read again every 15 s see a new run by themselves; these are read less often.
    LaunchedEffect(jobsDone) {
        if (!vm.jobsLane.rereads(openTab)) return@LaunchedEffect
        when (openTab) {
            "module_welcome" -> vm.refreshWelcome(day = true)
            LEAPS_BOARD -> vm.refreshLeaps()
            in LIST_BOARDS -> vm.refreshCompanyList(openTab)
            PF_BOARD -> vm.refreshPortfolio()
            CREDIT_BOARD -> vm.refreshCredit()
            BACKTEST_BOARD -> vm.refreshBacktest()
            ROTATION_BOARD -> vm.refreshRotation()
            SPX_BOARD -> vm.refreshSpx()
            EARN_BOARD -> vm.refreshEarnings(again = true)
            OIPD_BOARD -> vm.openOipd(oipdUi.ticker, again = true)
            FIN_BOARD -> vm.openFinancials(finUi.ticker, again = true)
        }
    }
    val boardSnap by screener.board.snapshot.collectAsState()
    val boardBusy by screener.board.refreshing.collectAsState()
    val refresh by screener.refresh.collectAsState()
    val welcomePanels: List<Pair<WidgetDef, PanelState>> = ALL_WIDGETS.map { w ->
        val lane = remember(w.part) { vm.welcomeLane(w) }
        val snap by lane.snapshot.collectAsState()
        val parsed by lane.parsed.collectAsState()
        w to PanelState(parsed?.body, snap, parsed?.asof, parsed?.runId)
    }

    val todaySnap by vm.today.snapshot.collectAsState()
    val todayParsed by vm.today.parsed.collectAsState()
    val todayBusy by vm.welcomePress.collectAsState()
    val openBoard: (String) -> Unit = { key ->
        val i = destOf(key)
        if (i >= 0) {
            (DESTS[i] as? Dest.Group)?.let { groupBoard = groupBoard + (it.label to key) }
            scope.launch { pager.animateScrollToPage(i) }
        }
    }

    val alertsView by vm.alerts.view.collectAsState()
    val alertNames by vm.alerts.names.collectAsState()
    val alertsUi = remember { AlertsUiState() }
    val onAlerts = page == 3 && moreKey == ALERTS_SCREEN
    var canShow by remember { mutableStateOf(AlertNotices.canShow(context)) }
    var priceOff by remember { mutableStateOf(!AlertNotices.canShowPrice(context)) }
    var mutedUntil by remember { mutableStateOf(Mute.until(context)) }
    var saving by remember { mutableStateOf(!AlertWatch.exempt(context)) }
    var restricted by remember { mutableStateOf(AlertWatch.restricted(context)) }
    // Android shows its question at most twice; after a no only its own settings page can turn them on.
    val notificationPage = { context.startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)) }
    val askNotifications = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { yes ->
        canShow = AlertNotices.canShow(context)
        if (canShow) AlertWorker.now(context) else if (!yes) notificationPage()
    }
    LaunchedEffect(page, moreKey) {
        if (!onAlerts) return@LaunchedEffect
        vm.refreshLists()
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                canShow = AlertNotices.canShow(context)
                priceOff = !AlertNotices.canShowPrice(context)
                mutedUntil = Mute.until(context)
                saving = !AlertWatch.exempt(context)
                restricted = AlertWatch.restricted(context)
                vm.refreshAlerts().join()
                vm.alerts.view.value.let { v -> v.watch?.let { AlertWatch.arrange(context, Known(v.kept?.armed?.size ?: it.armed, it.open, it.close)) } }
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    // every time the app comes back, it asks the download page whether there is a newer version (at most hourly)
    LaunchedEffect(Unit) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) { vm.updates.check() }
    }

    // The ticker page stands over the boards; which companies were opened, and where Back leads, is `CompanyTrail`.
    var trail by rememberSaveable { mutableStateOf(CompanyTrail()) }
    val company = trail.shown
    val companyPage by vm.company.page.collectAsState()
    val tickerNames by vm.settings.tickers.parsed.collectAsState()
    val vcPicked = rememberSaveable { mutableStateOf<String?>(null) }
    // The board and the company it is to open on, until the board has taken it.
    var companyAsked by rememberSaveable { mutableStateOf<Pair<String, String>?>(null) }
    LaunchedEffect(company) { company?.let { vm.openCompany(it) } }
    LaunchedEffect(search) { if (search) vm.readTickers() }
    val openCompany: (String) -> Unit = { ticker ->
        companyAsked = null
        trail = trail.open(ticker, page, HashMap(groupBoard))
    }
    val leaveCompanies = {
        companyAsked = null
        trail = CompanyTrail()
    }
    val goToBoard: (String) -> Unit = { key ->
        leaveCompanies()
        openBoard(key)
    }
    // A tapped notification: its screen comes to the front, also from under a ticker page.
    val asked by vm.asked.collectAsState()
    LaunchedEffect(asked) {
        asked?.let { goToBoard(it); vm.asked.value = null }
    }
    val companyBack = {
        companyAsked = null
        trail.home?.let { (from, groups) ->
            groupBoard = groups
            scope.launch { pager.scrollToPage(from) }
        }
        trail = trail.back()
    }
    LaunchedEffect(pager.settledPage, trail) {
        val next = trail.settled(pager.settledPage)
        if (next.companies.isEmpty()) companyAsked = null   // a swipe left the page: nothing may open on it later
        trail = next
    }
    val openOn: (String, String) -> Unit = { key, ticker ->
        when (key) {
            FIN_BOARD -> finUi.pick(ticker)
            OIPD_BOARD -> {
                oipdUi.pick(ticker)
                // The view of one company: the map and the odds show all of them, or none.
                oipdUi.place = oipdUi.place.copy(tab = "prob")
            }
            REL_BOARD -> relUi.picked = ticker
            "module_value_chain" -> vcPicked.value = ticker
            "live" -> liveUi.open(ticker)
            LEAPS_BOARD -> leapsUi.place = LeapsPlace(tab = "Names", query = ticker)
            in LIST_BOARDS -> listUis.getValue(key).place = ListPlace(query = ticker)
            NEWS_BOARD -> {
                newsUi.place = newsUi.place.copy(page = "heads")
                vm.pickNews(ticker)
            }
            "module_watchlists" -> listsParsed?.firstOrNull { ticker in it.tickers }?.let { watchList = it.id }
            else -> companyAsked = key to ticker
        }
        trail = trail.cover(destOf(key))
        openBoard(key)
    }

    // Back goes to the first destination (Welcome); back from it closes the app (contract §5.2).
    BackHandler(enabled = page != 0) { scope.launch { pager.animateScrollToPage(0) } }
    BackHandler(enabled = trail.companies.isNotEmpty()) { companyBack() }

    // Re-check only while the app is on screen: the board on the current page, stopped on ON_STOP.
    LaunchedEffect(page, screenersKey) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            var turn = 0
            while (true) {
                when (page) {
                    0 -> vm.refreshWelcome(day = turn++ % TODAY_EVERY == 0).join()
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

    LaunchedEffect(page, actualWatchId, watchPart, watchTabLane, watchTabsVersion) {
        if (page != 1 || watchTabLane == null || actualWatchId.isEmpty()) return@LaunchedEffect
        if (watchTabLane.parsed.value == null && !watchTabLane.refreshing.value) {
            vm.refreshWatchTab(actualWatchId, watchPart)
        }
    }

    // Settings re-reads while its page is open (the same 15 s loop as the other boards).
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != "module_settings") return@LaunchedEffect
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                vm.refreshSettings()
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    // Value Chain re-checks its envelope and `vc-head` while its page is open; stopped on ON_STOP.
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != "module_value_chain") return@LaunchedEffect
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                vm.refreshValueChain().join()
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    // Co-movement re-checks its envelope while its page is open; stopped on ON_STOP.
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != CO_BOARD) return@LaunchedEffect
        vm.refreshLists()
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                vm.refreshComovement().join()
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    // Relatedness re-checks its envelope and `rel-head` while its page is open; stopped on ON_STOP.
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != REL_BOARD) return@LaunchedEffect
        vm.refreshLists()
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                vm.refreshRelated().join()
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    // SEC 13F re-checks its envelope, and whether the dashboard is drawing it, while its page is open; stopped on ON_STOP.
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != F13_BOARD) return@LaunchedEffect
        vm.refreshLists()
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                vm.refreshSec13f().join()
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    // VIX re-checks its envelope while its page is open; stopped on ON_STOP.
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != VIX_BOARD) return@LaunchedEffect
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                vm.refreshVix().join()
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    // Portfolio: as LEAPS.
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != PF_BOARD) return@LaunchedEffect
        vm.refreshLists()
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            var turn = 0
            while (true) {
                if (turn++ % PORTFOLIO_EVERY == 0) vm.refreshPortfolio().join()
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    // LEAPS is read when its page opens and now and then after; stopped on ON_STOP.
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != LEAPS_BOARD) return@LaunchedEffect
        vm.refreshLists()
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            var turn = 0
            while (true) {
                if (turn++ % LEAPS_EVERY == 0) vm.refreshLeaps().join()
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    // The two lists of companies: as LEAPS.
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey !in LIST_BOARDS) return@LaunchedEffect
        vm.refreshLists()
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            var turn = 0
            while (true) {
                if (turn++ % LISTS_EVERY == 0) vm.refreshCompanyList(moreKey).join()
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    // The Credit Report: as LEAPS.
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != CREDIT_BOARD) return@LaunchedEffect
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            var turn = 0
            while (true) {
                if (turn++ % CREDIT_EVERY == 0) vm.refreshCredit().join()
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    // Backtest: a rule runs only on a press on the web, so the list is read when its page opens and on Refresh.
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != BACKTEST_BOARD) return@LaunchedEffect
        vm.refreshBacktest().join()
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    // Implied Probability fits a name when it is opened, and again only on Refresh; the clock is for the age in the footer.
    LaunchedEffect(page, moreKey, oipdUi.ticker) {
        if (page != 3 || moreKey != OIPD_BOARD) return@LaunchedEffect
        vm.openOipd(oipdUi.ticker)
    }
    LaunchedEffect(page, moreKey, onOipdOdds) {
        if (page == 3 && moreKey == OIPD_BOARD && onOipdOdds) vm.openOipdOdds()
    }
    LaunchedEffect(page, moreKey, finUi.ticker) {
        if (page != 3 || moreKey != FIN_BOARD) return@LaunchedEffect
        vm.openFinancials(finUi.ticker)
    }
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey !in setOf(OIPD_BOARD, FIN_BOARD)) return@LaunchedEffect
        vm.refreshLists()
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    val rotSnap by vm.rotation.board.snapshot.collectAsState()
    val rotAnswer by vm.rotation.board.parsed.collectAsState()
    val rotExtras by vm.rotation.extras.parsed.collectAsState()
    val rotExtrasSnap by vm.rotation.extras.snapshot.collectAsState()
    val rotHeat by vm.rotation.heat.parsed.collectAsState()
    val rotHeatSnap by vm.rotation.heat.snapshot.collectAsState()
    val rotTrail by vm.rotation.trail.collectAsState()
    val rotOpened by vm.rotation.opened.collectAsState()
    val rotReading by vm.rotation.board.refreshing.collectAsState()
    val rotExtrasReading by vm.rotation.extras.refreshing.collectAsState()
    val rotHeatReading by vm.rotation.heat.refreshing.collectAsState()
    val rotBusy = rotReading || rotExtrasReading || rotHeatReading
    val rotUi = remember { RotationUiState() }
    val rotAsks = remember { RotAsks(vm::readRotationTrail, vm::openRotationFund, vm.rotation::close) }
    val onRot = page == 3 && moreKey == ROTATION_BOARD
    val rotSeen = remember { booleanArrayOf(false) }
    if (moreKey == ROTATION_BOARD) rotSeen[0] = true
    val rotViews: ViewsUi? = if (rotSeen[0]) rememberViewsUi(
        screen = ROTATION_BOARD,
        capture = rotUi::capture,
        apply = rotUi::show,
        get = { path, done -> vm.doorGet(path, done) },
        post = { path, body, done -> vm.doorPost(path, body, done) },
    ) else null
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != ROTATION_BOARD) return@LaunchedEffect
        vm.refreshLists()
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            var turn = 0
            while (true) {
                if (turn++ % ROTATION_EVERY == 0) vm.refreshRotation().join()
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }
    val spxSnap by vm.spx.board.snapshot.collectAsState()
    val spxAnswer by vm.spx.board.parsed.collectAsState()
    val spxReading by vm.spx.board.refreshing.collectAsState()
    val spxPicked by vm.spx.picked.collectAsState()
    val spxDays by vm.spx.days.collectAsState()
    val spxUnread by vm.spx.unread.collectAsState()
    val spxFetch by vm.spx.fetch.state.collectAsState()
    val spxStock by vm.spx.stock.collectAsState()
    val spxBusy = if (spxStock != null) spxStock?.reading == true else spxReading || spxPicked?.reading == true
    val spxUi = remember { SpxUiState() }
    val onSpx = page == 3 && moreKey == SPX_BOARD
    val spxSeen = remember { booleanArrayOf(false) }
    if (moreKey == SPX_BOARD) spxSeen[0] = true
    val spxViews: ViewsUi? = if (spxSeen[0]) rememberViewsUi(
        screen = SPX_BOARD,
        capture = spxUi::capture,
        apply = spxUi::show,
        get = { path, done -> vm.doorGet(path, done) },
        post = { path, body, done -> vm.doorPost(path, body, done) },
    ) else null
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != SPX_BOARD) return@LaunchedEffect
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            var turn = 0
            while (true) {
                if (turn++ % SPX_EVERY == 0) vm.refreshSpx().join()
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }
    val earnSnap by vm.earnings.snapshot.collectAsState()
    val earnAnswer by vm.earnings.parsed.collectAsState()
    val earnBusy by vm.earnings.refreshing.collectAsState()
    val earnFetch by vm.earnFetch.state.collectAsState()
    val earnUi = remember { EarningsUiState() }
    val onEarn = page == 3 && moreKey == EARN_BOARD
    val earnSeen = remember { booleanArrayOf(false) }
    if (moreKey == EARN_BOARD) earnSeen[0] = true
    val earnViews: ViewsUi? = if (earnSeen[0]) rememberViewsUi(
        screen = EARN_BOARD,
        capture = earnUi::capture,
        apply = earnUi::show,
        get = { path, done -> vm.doorGet(path, done) },
        post = { path, body, done -> vm.doorPost(path, body, done) },
    ) else null
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != EARN_BOARD) return@LaunchedEffect
        vm.refreshLists()
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            var turn = 0
            while (true) {
                if (turn++ % EARN_EVERY == 0) vm.refreshEarnings().join()
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }
    // News is read when its page opens, then asks for newer headlines every two seconds, as v1 does; stopped on ON_STOP.
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != NEWS_BOARD) return@LaunchedEffect
        vm.refreshLists()
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            vm.news.read()
            while (true) {
                delay(NEWS_POLL_MS)
                vm.news.poll()
            }
        }
    }

    // The Live page's watch lists and its 1 s clock; stopped on ON_STOP.
    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != "live") return@LaunchedEffect
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                vm.refreshLists().join()
                now = System.currentTimeMillis()
                delay(RECHECK_MS)
            }
        }
    }

    LaunchedEffect(page, moreKey) {
        if (page != 3 || moreKey != "live" && moreKey != NEWS_BOARD) return@LaunchedEffect
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                now = System.currentTimeMillis()
                delay(1_000L)
            }
        }
    }

    LaunchedEffect(page, actualWatchId) {
        if (page != 1 || actualWatchId.isEmpty()) return@LaunchedEffect
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            vm.pollQuotes(actualWatchId)
        }
    }

    // Leaving the page or the app lets the opened ticker's lines go at the ingest within seconds.
    val liveOpen = liveUi.sym.takeIf { page == 3 && moreKey == "live" }
    val liveFlow = liveOpen.takeIf { liveUi.flowOn }
    LaunchedEffect(page, moreKey, liveList, liveOpen, liveFlow) {
        if (page != 3 || moreKey != "live" || liveList == null && liveOpen == null) return@LaunchedEffect
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) { vm.pollQuotes(liveList, liveOpen, liveFlow) }
    }
    LaunchedEffect(liveOpen, liveUi.choice) {
        if (liveOpen != null) lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) { vm.pollBars(liveUi, liveOpen, liveUi.choice) }
    }
    LaunchedEffect(liveOpen) {
        if (liveOpen != null) lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) { vm.loadIndicators(liveUi) }
    }
    LaunchedEffect(liveFlow) {
        if (liveFlow != null) lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) { vm.pollFlow(liveUi, liveFlow) }
    }

    RcTheme(theme) {
        val c = LocalRc.current
        val screenerBoard = screenerRef(DESTS[2], screenersKey)
        val moreBoard = screenerRef(DESTS[3], moreKey)
        val currentSnap = when (page) {
            1 -> watchSnap
            2 -> boardSnap
            3 -> if (moreKey == "module_value_chain") vcSnap else if (onCo) coSnap else if (onRel) relSnap else if (onF13) f13Snap else if (onLeaps) leapsSnap else if (onList) listSnap else if (onPf) pfSnap else if (onCredit) creditSnap else if (onBack) backSnap else if (onOipd) oipdRead?.snapshot else if (onFin) finRead?.snapshot else if (onNews) newsSnap else if (onRot) rotSnap else if (onSpx) spxSnap else if (onEarn) earnSnap else if (moreKey == VIX_BOARD) vixSnap else if (moreKey == "live") listsSnap else null
            else -> null
        }
        val welcomeChecked = welcomePanels.mapNotNull { it.second.snapshot?.savedAtMs }.maxOrNull()
        val dot = when {
            page == 0 && (todaySnap?.problem != null || welcomePanels.any { it.second.snapshot?.problem != null }) -> c.amber
            page == 0 -> if (welcomeChecked != null) c.pos else c.muted
            onAlerts -> if (alertsView.keptWhy != null || alertsView.watchWhy != null) c.amber else if (alertsView.kept != null) c.pos else c.muted
            onSpx && spxStock != null -> if (spxStock?.failed != null) c.amber else if (spxStock?.reading == false) c.pos else c.muted
            currentSnap?.problem != null -> c.amber
            currentSnap?.checked == true -> c.pos
            else -> c.muted
        }
        val themeLabel = when (theme) { "light" -> "Light"; "auto" -> "Auto"; else -> "Dark" }
        val vcNote = if (page == 3 && moreKey == "module_value_chain") (vcRefresh as? RefreshState.Failed)?.sentence else null
        val statusText = when (page) {
            0 -> welcomeChecked?.let { "Door · checked ${age(now - it)}" } ?: "—"
            1 -> watchSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
            2 -> if (screenerBoard.native) boardSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—" else "—"
            else -> when {
                moreKey == "module_settings" -> settingsFlowSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                moreKey == "module_value_chain" -> vcNote ?: (vcSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—")
                onCo -> coSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                onRel -> relSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                onF13 -> f13Snap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                onPf -> pfSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                onLeaps -> leapsSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                onList -> listSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                onCredit -> creditSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                onBack -> backSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                onOipd -> oipdRead?.snapshot?.savedAtMs?.takeIf { !onOipdOdds }?.let { "Door · checked ${age(now - it)}" } ?: "—"
                onFin -> finRead?.snapshot?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                onNews -> newsSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                onEarn -> earnSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                onSpx -> spxSnap?.savedAtMs?.takeIf { spxStock == null }?.let { "Door · checked ${age(now - it)}" } ?: "—"
                onRot -> rotSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                onAlerts -> alertsView.readAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                moreKey == VIX_BOARD -> vixSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                moreKey == "live" -> listsSnap?.savedAtMs?.let { "Door · checked ${age(now - it)}" } ?: "—"
                else -> "—"
            }
        }
        val toolbarName = when (page) {
            0 -> "Welcome"
            1 -> "Watch lists"
            2 -> screenerBoard.name
            else -> when (moreKey) {
                "module_settings" -> "Settings"
                "module_value_chain" -> "Value Chain"
                else -> moreBoard.name
            }
        }
        val toolbarState = when (page) {
            1 -> if (watchBusy || listsBusy) "Refreshing" else null
            2 -> if (boardBusy) "Refreshing" else null
            3 -> when (moreKey) {
                "module_settings" -> settingsSection
                "module_value_chain" -> if (vcRefresh == RefreshState.Running) "Refreshing…"
                    else vcData?.asOf?.let { "as of ${asofText(it, now)}" }
                CO_BOARD -> if (coRefresh == RefreshState.Running) "Refreshing…" else coRun?.asof?.let { "as of ${asofText(it, now)}" }
                REL_BOARD -> if (relRefresh == RefreshState.Running) "Refreshing…" else relRun?.asof?.let { "as of ${asofText(it, now)}" }
                F13_BOARD -> if (f13Refresh == RefreshState.Running) "Refreshing…" else f13Run?.asof?.let { "as of ${asofText(it, now)}" }
                ALERTS_SCREEN -> if (alertsView.reading) "Refreshing…" else "armed"
                PF_BOARD -> if (pfBusy) "Refreshing…" else pfAnswer?.report?.let { "report of ${pfWeekday(it.day, now)}" }
                VIX_BOARD -> vixRun?.let { run -> run.session?.let { "session of $it" } ?: "no session" }
                NEWS_BOARD -> if (newsReading) "Refreshing…" else newsAnswer?.title
                SPX_BOARD -> if (spxBusy) "Refreshing…" else (if (spxStock != null) spxStock?.page else if (spxPicked != null) spxPicked?.page else spxAnswer?.page)?.let { "as of ${it.day}" }
                EARN_BOARD -> if (earnBusy) "Refreshing…" else earnAnswer?.asof?.let { "as of ${asofText(it, now)}" }
                ROTATION_BOARD -> if (rotBusy) "Refreshing…" else rotAnswer?.board?.asOf
                OIPD_BOARD -> if (onOipdOdds) oipdOdds?.answer?.asof?.let { "as of $it" } else if (oipdRead?.reading == true) "Fitting…" else oipdRead?.answer?.asof?.let { "as of $it" }
                FIN_BOARD -> if (finRead?.reading == true) "Computing…" else finRead?.answer?.asOf?.let { "as of $it" }
                LEAPS_BOARD -> if (leapsBusy) "Refreshing…" else (leapsPicked?.session ?: leapsAnswer?.session)?.let { "session of ${it.date}" }
                in LIST_BOARDS -> if (listBusy) "Refreshing…" else listAnswer?.asof?.let { "as of ${asofText(it, now)}" }
                CREDIT_BOARD -> if (creditBusy) "Refreshing…" else (creditPicked?.report ?: creditAnswer)?.shown?.let { "report of $it" }
                BACKTEST_BOARD -> if (backBusy) "Refreshing…" else "1998 to 2016"
                else -> null
            }
            else -> null
        }
        val toolbarCount = when (page) {
            0 -> welcomePanels.count { it.second.body != null }
            1 -> watchParsed?.payload?.symbols
            3 -> if (moreKey == "module_value_chain") vcData?.companies?.size else if (onRel) relRun?.names?.size else if (onF13) f13Run?.names else if (onLeaps) leapsUi.count else if (onList) listUi?.count else if (onPf) pfAnswer?.report?.positions?.size else if (onCredit) creditAnswer?.weeks?.size else if (onBack) backAnswer?.tries?.size else if (onOipd) oipdUi.count else if (onFin) finUi.count else if (onNews) newsAnswer?.let(newsUi::rows) else if (onRot) rotUi.count(rotAnswer?.board) else if (onSpx) (if (spxStock != null) spxStock?.names?.size?.takeIf { it > 0 } else spxDays?.count { it.stored }) else if (onEarn) earnUi.count else if (onAlerts) alertsView.kept?.armed?.size else if (moreKey == VIX_BOARD) vixRun?.let { it.expiries.size + it.term.size } else null
            else -> null
        }
        val vcRunning = page == 3 && moreKey == "module_value_chain" && vcRefresh == RefreshState.Running
        val moreRunning = vcRunning || (onCo && coRefresh == RefreshState.Running) || (onRel && relRefresh == RefreshState.Running) || (onF13 && f13Refresh == RefreshState.Running) || (onLeaps && leapsBusy) || (onList && listBusy) || (onPf && pfBusy) || (onCredit && creditBusy) || (onBack && backBusy) || (onOipd && (if (onOipdOdds) oipdOdds?.reading else oipdRead?.reading) == true) || (onFin && finRead?.reading == true) || (onNews && newsReading) || (onRot && rotBusy) || (onSpx && spxBusy) || (onEarn && earnBusy) || (onAlerts && alertsView.reading) || (page == 0 && todayBusy)
        val canRefresh = page == 0 || (page == 2 && screenerBoard.native) || (page == 3 && moreKey == "module_value_chain") || onCo || onRel || onF13 || onLeaps || onList || onPf || onCredit || onBack || onOipd || onFin || onNews || onRot || onSpx || onEarn || onAlerts
        val refreshLabel = if (canRefresh) {
            if (page == 2) {
                if (refresh == RefreshState.Running) "Running" else "Refresh"
            } else if (moreRunning) "Refreshing…" else "Refresh"
        } else null
        val onRefresh = if (canRefresh && !(page == 2 && refresh == RefreshState.Running) && !moreRunning && !(onCo && coPick.job != null) && !(onF13 && f13Now?.live?.drawing == true)) ({
            if (page == 0) { vm.pressWelcomeRefresh(); Unit } else if (page == 2) vm.pressRefresh(screenersKey) else if (onCo) vm.pressComovementRefresh()
            else if (onRel) vm.pressRelatedRefresh() else if (onF13) vm.pressSec13fRefresh() else if (onLeaps) vm.pressLeapsRefresh() else if (onList) { vm.refreshCompanyList(moreKey); Unit } else if (onPf) vm.pressPortfolioRefresh() else if (onCredit) vm.pressCreditRefresh() else if (onBack) vm.pressBacktestRefresh() else if (onOipd) { if (onOipdOdds) vm.openOipdOdds() else vm.openOipd(oipdUi.ticker, again = true) } else if (onFin) vm.openFinancials(finUi.ticker, again = true) else if (onNews) vm.pressNewsRefresh() else if (onRot) vm.pressRotationRefresh() else if (onSpx) vm.pressSpxRefresh() else if (onEarn) vm.pressEarningsRefresh() else if (onAlerts) { vm.refreshAlerts(); Unit } else vm.pressValueChainRefresh()
        }) else null

        Box(Modifier.fillMaxSize().background(c.bg)) {
            Column(Modifier.fillMaxSize().statusBarsPadding()) {
                RcTopBar(
                    fresh = dot,
                    themeLabel = themeLabel,
                    onSearch = { search = true },
                    onTheme = { theme = ThemePref.next(theme).also { ThemePref.set(context, it) } },
                    onAbout = { about = true; checkNote = null },
                )
                if (company == null) RcScreenToolbar(
                    toolbarName, toolbarState?.let { shortDays(it, now) }, toolbarCount, refreshLabel, onRefresh,
                    views = if (page == 2) viewsUi else if (onCo) coViews else if (onRel) relViews else if (onF13) f13Views else if (onLeaps) leapsViews else if (onList) listViews else if (onCredit) creditViews else if (onOipd) oipdViews else if (onFin) finViews else if (onNews) newsViews else if (onRot) rotViews else if (onSpx) spxViews else if (onEarn) earnViews else null,
                )
                if (page == 2 && canRefresh && company == null) {
                    (refresh as? RefreshState.Failed)?.let { RcBanner(it.sentence, c.neg, c.negSoft) }
                }
                CompositionLocalProvider(LocalCompany provides CompanyWay(company != null, openCompany, companyAsked) { companyAsked = null }) {
                Box(Modifier.weight(1f)) {
                // Under the ticker page the boards keep their place and are not there for a reader or a finger.
                HorizontalPager(state = pager, modifier = Modifier.fillMaxSize().then(if (company == null) Modifier else Modifier.clearAndSetSemantics {})) { p ->
                    when (p) {
                        0 -> WelcomeScreen(panels = welcomePanels, nowMs = now, day = TodayState(todayParsed, todaySnap), onOpen = goToBoard)
                        1 -> WatchListScreen(
                            snapshot = watchSnap,
                            board = watchParsed,
                            tabSnapshot = watchTabSnap,
                            tabValues = watchTabValues,
                            lists = listsParsed,
                            nowMs = now,
                            refreshing = watchBusy,
                            shownTab = watchShownTab,
                            onRefresh = {
                                vm.refreshWatch(watchList)
                                if (actualWatchId.isNotEmpty()) vm.refreshWatchTab(actualWatchId, watchPart)
                            },
                            onChoose = { id -> watchList = id.ifEmpty { FIRST_LIST }; watchTab = null },
                            // A tab whose numbers could not be read is asked for again when it is pressed again.
                            onTab = { if (it == watchShownTab && watchTabSnap?.problem != null) vm.refreshWatchTab(actualWatchId, watchPart); watchTab = it },
                            onRefreshLists = { vm.refreshLists() },
                            onPress = { listId, path, body, done -> vm.watchPress(watchList, listId, path, body, done) },
                            onNewList = { name, done -> vm.watchNew(name, done) },
                            onDeleteList = { id, done -> vm.watchDelete(id, done) },
                            onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                            onExport = { id, done -> vm.exportWatch(id, done) },
                        )
                        2 -> {
                            val s = remember(screenersKey) { vm.screener(screenersKey) }
                            // Keyed: without it the first frame after a change of board still holds the last board's rows.
                            val snap by key(screenersKey) { s.board.snapshot.collectAsState() }
                            val parsed by key(screenersKey) { s.board.parsed.collectAsState() }
                            val busy by s.board.refreshing.collectAsState()
                            val head by key(screenersKey) { s.head.parsed.collectAsState() }
                            val openPart by s.openPart.collectAsState()
                            val detail by remember(s, openPart) {
                                openPart?.let { s.detail(it).parsed } ?: MutableStateFlow<DetailPart?>(null)
                            }.collectAsState()
                            val matrix by s.matrix.parsed.collectAsState()
                            val matrixSnap by s.matrix.snapshot.collectAsState()
                            val matrixBusy by s.matrix.refreshing.collectAsState()
                            BoardScreen(
                                screenersKey, snap, parsed, head, detail?.of(parsed?.runId), now, busy,
                                { vm.refreshBoard(screenersKey) },
                                onOpenRow = { tab, row -> vm.openRow(screenersKey, tab, row) },
                                ui = screenerUi,
                                lists = listsParsed.orEmpty(),
                                onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                                onLoadScanSettings = if (screenersKey == "module_fundamentals") {
                                    { done -> vm.doorGet(SCAN_SETTINGS_URL, done) }
                                } else null,
                                onScanPress = { path, body, done -> vm.doorPost(path, body, done) },
                                viewsNote = viewsUi?.down?.let { "Saved views are not reachable: $it" },
                                matrix = matrix?.takeIf { it.runId == null || it.runId == parsed?.runId },
                                // A new run's board is here before its names are: that is waiting, not a failed read.
                                matrixAnswered = matrixSnap?.let { it.checked && (it.problem != null || matrix == null || matrix?.runId == parsed?.runId) } == true && !matrixBusy,
                                onWantMatrix = { vm.wantMatrix(screenersKey) },
                            )
                        }
                        else -> when (moreBoard.key) {
                            "module_settings" -> SettingsScreen(
                                vm = vm,
                                theme = theme,
                                onTheme = { next -> theme = next.also { ThemePref.set(context, it) } },
                                onSection = { settingsSection = it },
                                nowMs = now,
                            )
                            "module_value_chain" -> ValueChainScreen(
                                snapshot = vcSnap,
                                data = vcData,
                                head = vcHead,
                                nowMs = now,
                                reload = vcReload,
                                onPart = { path, parse, done -> vm.doorGet(path, parse, done) },
                                picked = vcPicked,
                            )
                            CO_BOARD -> ComovementScreen(
                                snapshot = coSnap,
                                run = coRun,
                                pick = coPick,
                                refresh = coRefresh,
                                nowMs = now,
                                ui = coUi,
                                lists = listsParsed.orEmpty(),
                                onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                                onSetting = { if (it == null) vm.wantComovement(null) else vm.computeComovement(it) },
                                viewsNote = coViews?.down?.let { "Saved views are not reachable: $it" },
                            )
                            REL_BOARD -> RelatednessScreen(
                                snapshot = relSnap,
                                run = relRun,
                                headPart = relHead,
                                headNote = relHeadNote(relRun, relHead, relHeadAsked, relHeadSnap?.problem),
                                peers = relPeers,
                                refresh = relRefresh,
                                nowMs = now,
                                ui = relUi,
                                lists = listsParsed.orEmpty(),
                                onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                                onFocal = { vm.openRelated(it) },
                                onAgain = { vm.rereadRelated() },
                                viewsNote = relViews?.down?.let { "Saved views are not reachable: $it" },
                            )
                            F13_BOARD -> Sec13fScreen(
                                snapshot = f13Snap,
                                run = f13Run,
                                rows = f13Rows,
                                opened = f13Opened,
                                beside = f13Beside,
                                live = f13Now?.takeIf { it.run === f13Run }?.live,
                                refresh = f13Refresh,
                                nowMs = now,
                                ui = f13Ui,
                                lists = listsParsed.orEmpty(),
                                onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                                onWant = { vm.wantSec13f(it) },
                                onOpen = { vm.openSec13f(it) },
                                onAgain = { vm.rereadSec13f() },
                                viewsNote = f13Views?.down?.let { "Saved views are not reachable: $it" },
                                asks = f13Asks,
                            )
                            ALERTS_SCREEN -> AlertsScreen(
                                view = alertsView,
                                names = alertNames,
                                canShow = canShow,
                                saving = saving,
                                nowMs = now,
                                ui = alertsUi,
                                lists = listsParsed.orEmpty(),
                                onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                                asks = vm.alertAsks,
                                onNotifications = {
                                    if (Build.VERSION.SDK_INT >= 33 && context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED)
                                        askNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
                                    else notificationPage()
                                },
                                onBattery = { AlertWatch.askExempt(context) },
                                restricted = restricted,
                                onRestricted = { AlertWatch.batterySettings(context) },
                                priceOff = priceOff,
                                onPriceOff = {
                                    context.startActivity(Intent(Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName).putExtra(Settings.EXTRA_CHANNEL_ID, AlertNotices.CHANNEL))
                                },
                                mutedUntil = mutedUntil,
                                onMute = { m ->
                                    Mute.set(context, m?.end(System.currentTimeMillis()))
                                    mutedUntil = Mute.until(context)
                                },
                            )
                            VIX_BOARD -> VixScreen(vixSnap, vixRun, now, vixUi)
                            PF_BOARD -> PortfolioScreen(
                                snapshot = pfSnap,
                                answer = pfAnswer,
                                nowMs = now,
                                ui = pfUi,
                                lists = listsParsed.orEmpty(),
                                onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                                onAccount = { vm.pickPortfolio(it) },
                            )
                            ROTATION_BOARD -> RotationScreen(
                                run = RotRun(rotSnap, rotAnswer, rotExtras, rotExtrasSnap, rotHeat, rotHeatSnap, rotTrail, rotOpened),
                                nowMs = now,
                                ui = rotUi,
                                asks = rotAsks,
                                lists = listsParsed.orEmpty(),
                                onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                                viewsNote = rotViews?.down?.let { "Saved views are not reachable: $it" },
                            )
                            NEWS_BOARD -> NewsScreen(
                                d = newsAnswer,
                                snapshot = newsSnap,
                                reading = newsReading,
                                reason = newsReason,
                                stopped = newsStopped,
                                clock = { now },
                                ui = newsUi,
                                names = newsNames,
                                stock = newsStock,
                                asking = newsAsking,
                                asks = newsAsks,
                                lists = listsParsed.orEmpty(),
                                onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                                viewsNote = newsViews?.down?.let { "Saved views are not reachable: $it" },
                            )
                            OIPD_BOARD -> OipdScreen(
                                read = oipdRead,
                                names = oipdNames,
                                nowMs = now,
                                ui = oipdUi,
                                lists = listsParsed.orEmpty(),
                                onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                                viewsNote = oipdViews?.down?.let { "Saved views are not reachable: $it" },
                                odds = oipdOdds,
                            )
                            EARN_BOARD -> EarningsScreen(
                                snapshot = earnSnap,
                                answer = earnAnswer,
                                nowMs = now,
                                ui = earnUi,
                                lists = listsParsed.orEmpty(),
                                onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                                viewsNote = earnViews?.down?.let { "Saved views are not reachable: $it" },
                                fetch = earnFetch,
                                onFetch = { vm.fetchEarnings(it) },
                                beforeFetch = vm::earningsBefore,
                                onPutBack = { vm.putEarningsBack(it) },
                                around = vm::earningsAround,
                            )
                            SPX_BOARD -> SpxGammaScreen(
                                snapshot = spxSnap,
                                answer = spxAnswer,
                                picked = spxPicked,
                                days = spxDays,
                                unread = spxUnread,
                                nowMs = now,
                                ui = spxUi,
                                onDay = { vm.pickSpx(it) },
                                fetch = spxFetch,
                                onFetch = { vm.fetchSpx(it) },
                                viewsNote = spxViews?.down?.let { "Saved views are not reachable: $it" },
                                stock = spxStock,
                                onStock = { vm.openSpxStock(it) },
                            )
                            FIN_BOARD -> FinancialsScreen(
                                read = finRead,
                                names = finNames,
                                unread = finUnread,
                                nowMs = now,
                                ui = finUi,
                                lists = listsParsed.orEmpty(),
                                onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                                viewsNote = finViews?.down?.let { "Saved views are not reachable: $it" },
                            )
                            LEAPS_BOARD -> LeapsScreen(
                                snapshot = leapsSnap,
                                answer = leapsAnswer,
                                picked = leapsPicked,
                                nowMs = now,
                                ui = leapsUi,
                                lists = listsParsed,
                                onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                                onDay = { vm.pickLeaps(it) },
                                viewsNote = leapsViews?.down?.let { "Saved views are not reachable: $it" },
                            )
                            in LIST_BOARDS -> listUi?.let { chosen -> key(listKey) {
                                ListScreen(
                                    snapshot = listSnap,
                                    d = listAnswer,
                                    nowMs = now,
                                    ui = chosen,
                                    lists = listsParsed,
                                    onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                                    viewsNote = listViews?.down?.let { "Saved views are not reachable: $it" },
                                )
                            } }
                            BACKTEST_BOARD -> BacktestScreen(backSnap, backAnswer, backOpened, now, backUi) { vm.openBacktest(it) }
                            CREDIT_BOARD -> CreditScreen(
                                snapshot = creditSnap,
                                answer = creditAnswer,
                                picked = creditPicked,
                                debts = creditDebts,
                                debtsSnapshot = creditDebtsSnap,
                                nowMs = now,
                                ui = creditUi,
                                onWeek = { vm.pickCredit(it) },
                                viewsNote = creditViews?.down?.let { "Saved views are not reachable: $it" },
                            )
                            "live" -> LiveScreen(
                                lists = listsParsed,
                                listId = liveList,
                                nowMs = now,
                                ui = liveUi,
                                onTick = { id, ticker, on, done -> vm.watchTick(id, ticker, on, done) },
                                onPick = { livePicked = it },
                            )
                            else -> RcNotice("${moreBoard.name} is being built in this round.")
                        }
                    }
                }
                company?.let { ticker ->
                    Box(Modifier.fillMaxSize().pointerInput(Unit) {}) {
                        CompanyScreen(
                            page = companyPage?.takeIf { it.ticker == ticker } ?: CompanyPage(ticker),
                            nowMs = now,
                            asks = CompanyAsks(
                                back = companyBack,
                                refresh = { vm.openCompany(ticker, again = true) },
                                company = openCompany,
                                board = { openOn(it, ticker) },
                            ),
                            lists = listsParsed,
                            onTick = { id, name, on, done -> vm.watchTick(id, name, on, done) },
                        )
                    }
                }
                }
                }
                offer?.let { info ->
                    UpdateBanner(info, installState, onInstall = { scope.launch { vm.updates.install(context, info) } })
                }
                // "Data: n/a" alone says nothing: a board without a day of its own says its date in its header.
                val openFacts = facts?.takeIf { it.board == openTab && (it.dataAsOf != null || it.lastRun != null || it.timer != null) }
                JobStrip(jobs, jobSaid, openFacts?.timedWords(), System::currentTimeMillis, onCancel = vm::cancelJob, onHush = { vm.jobsLane.said.value = null })
                RcStatusLine(if (company != null) "$company · live read" else listOfNotNull(statusText, openFacts?.takeIf { it.dataAsOf != null || it.lastRun != null }?.words()).joinToString(" · "))
                // Where the pager is going, not the pages it passes on the way.
                RcBottomBar(BAR_GROUPS, selected = boardOn(pager.targetPage), onBoard = goToBoard, jobs = jobs, menu = barMenu)
            }
            RcBarScrim(barMenu)
        }

        if (search) {
            RcCommandSheet(
                boards = BAR_BOARDS.filter { it.native },
                names = tickerNames.orEmpty(),
                onBoard = { key ->
                    search = false
                    goToBoard(key)
                },
                onTicker = {
                    search = false
                    openCompany(it)
                },
                onDismiss = { search = false },
            )
        }

        if (about) {
            AlertDialog(
                onDismissRequest = { about = false },
                title = { Text("RevenueChaser v2") },
                text = {
                    Column {
                        Text("Version ${BuildConfig.VERSION_NAME} · door ${BuildConfig.DOOR_BASE}")
                        checkNote?.let { Text(it) }
                    }
                },
                dismissButton = {
                    TextButton(
                        enabled = !checkingUpdate,
                        onClick = {
                            checkingUpdate = true
                            checkNote = null
                            scope.launch {
                                val read = vm.updates.check(force = true)
                                checkNote = when {
                                    !read -> "Could not reach the download page (Tailscale on?)"
                                    else -> vm.updates.offer.value?.let { "Update ready · ${it.versionName}" } ?: "Up to date"
                                }
                                checkingUpdate = false
                            }
                        },
                    ) { Text(if (checkingUpdate) "Checking…" else "Check for updates") }
                },
                confirmButton = { TextButton(onClick = { about = false }) { Text("OK") } },
            )
        }
    }
}

private fun screenerRef(dest: Dest, key: String): BoardRef =
    (dest as Dest.Group).boards.firstOrNull { it.key == key } ?: dest.boards.first()
