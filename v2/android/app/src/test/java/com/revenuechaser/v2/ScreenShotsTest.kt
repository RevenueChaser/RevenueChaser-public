package com.revenuechaser.v2

import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.Json
import com.revenuechaser.v2.ui.take
import com.revenuechaser.v2.ui.parseLiveFlow
import com.revenuechaser.v2.ui.parseBars
import com.revenuechaser.v2.ui.parseRegistry
import com.revenuechaser.v2.ui.LiveChoice
import com.revenuechaser.v2.ui.WatchListScreen
import com.revenuechaser.v2.ui.LiveUiState
import com.revenuechaser.v2.ui.LivePane
import com.revenuechaser.v2.ui.Bars
import com.revenuechaser.v2.repo.parseWatchBoard
import com.revenuechaser.v2.repo.parseTabValues
import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.assertHeightIsEqualTo
import androidx.compose.ui.test.assertWidthIsAtLeast
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.swipeRight
import androidx.compose.ui.test.swipeUp
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.click
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.foundation.background
import androidx.activity.OnBackPressedDispatcher
import androidx.activity.compose.LocalOnBackPressedDispatcherOwner
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.hasScrollToIndexAction
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.hasScrollToNodeAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.unit.dp
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToIndex
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.performTextReplacement
import com.github.takahirom.roborazzi.ExperimentalRoborazziApi
import com.github.takahirom.roborazzi.captureRoboImage
import com.github.takahirom.roborazzi.captureScreenRoboImage
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.QuoteHub
import com.revenuechaser.v2.repo.TAILNET_OFF
import com.revenuechaser.v2.repo.RefreshState
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.repo.SourceKind
import com.revenuechaser.v2.repo.SourceRow
import com.revenuechaser.v2.repo.VcData
import com.revenuechaser.v2.ui.AG_KIT
import com.revenuechaser.v2.ui.AboutFold
import com.revenuechaser.v2.ui.BoardScreen
import com.revenuechaser.v2.ui.Choice
import com.revenuechaser.v2.ui.CO_RULES
import com.revenuechaser.v2.ui.CoGroupSheet
import com.revenuechaser.v2.ui.CoPick
import com.revenuechaser.v2.ui.CoSetting
import com.revenuechaser.v2.ui.CoUiState
import com.revenuechaser.v2.ui.ComovementScreen
import com.revenuechaser.v2.ui.F13Beside
import com.revenuechaser.v2.ui.F13DetailSheet
import com.revenuechaser.v2.ui.F13Live
import com.revenuechaser.v2.ui.F13Open
import com.revenuechaser.v2.ui.F13Rows
import com.revenuechaser.v2.ui.F13Asks
import com.revenuechaser.v2.ui.F13Got
import com.revenuechaser.v2.ui.F13Place
import com.revenuechaser.v2.ui.F13UiState
import com.revenuechaser.v2.ui.F13_RULES
import com.revenuechaser.v2.ui.BacktestOpened
import com.revenuechaser.v2.ui.BacktestScreen
import com.revenuechaser.v2.ui.CreditPicked
import com.revenuechaser.v2.ui.CreditScreen
import com.revenuechaser.v2.ui.CreditUiState
import com.revenuechaser.v2.ui.LIFECYCLE_KIT
import com.revenuechaser.v2.ui.LeapsPicked
import com.revenuechaser.v2.ui.LeapsPlace
import com.revenuechaser.v2.ui.LeapsScreen
import com.revenuechaser.v2.ui.LeapsUiState
import com.revenuechaser.v2.ui.ListPlace
import com.revenuechaser.v2.ui.ListScreen
import com.revenuechaser.v2.ui.ListUiState
import com.revenuechaser.v2.ui.LiveScreen
import com.revenuechaser.v2.ui.NewsNames
import com.revenuechaser.v2.ui.RotAnswer
import com.revenuechaser.v2.ui.RotHeatAnswer
import com.revenuechaser.v2.ui.RotFundSheet
import com.revenuechaser.v2.ui.RotOpened
import com.revenuechaser.v2.ui.RotPlace
import com.revenuechaser.v2.ui.RotRun
import com.revenuechaser.v2.ui.RotTrailRead
import com.revenuechaser.v2.ui.RotationScreen
import com.revenuechaser.v2.ui.RotationUiState
import com.revenuechaser.v2.ui.NewsPlace
import com.revenuechaser.v2.ui.NewsScreen
import com.revenuechaser.v2.ui.NewsStock
import com.revenuechaser.v2.ui.NewsUiState
import com.revenuechaser.v2.ui.FinRead
import com.revenuechaser.v2.ui.FinUiState
import com.revenuechaser.v2.ui.FinancialsScreen
import com.revenuechaser.v2.ui.CompanyAsks
import com.revenuechaser.v2.ui.CompanyPage
import com.revenuechaser.v2.ui.CompanyRead
import com.revenuechaser.v2.ui.CompanyScreen
import com.revenuechaser.v2.ui.CompanyWay
import com.revenuechaser.v2.ui.LocalCompany
import com.revenuechaser.v2.ui.OipdOddsRead
import com.revenuechaser.v2.ui.RcWatchListSheet
import com.revenuechaser.v2.ui.OipdPlace
import com.revenuechaser.v2.ui.OipdRead
import com.revenuechaser.v2.ui.OipdScreen
import com.revenuechaser.v2.ui.OipdUiState
import com.revenuechaser.v2.ui.REL_RULES
import com.revenuechaser.v2.ui.RelHeadPart
import com.revenuechaser.v2.ui.RelUiState
import com.revenuechaser.v2.ui.RelatednessScreen
import com.revenuechaser.v2.ui.WatchList
import com.revenuechaser.v2.ui.relHeadNote
import com.revenuechaser.v2.ui.ValueChainScreen
import com.revenuechaser.v2.ui.RcDetailSheet
import com.revenuechaser.v2.ui.FilterSheet
import com.revenuechaser.v2.ui.FilterState
import com.revenuechaser.v2.ui.Mc
import com.revenuechaser.v2.ui.SWING_KIT
import com.revenuechaser.v2.ui.ScreenerUiState
import com.revenuechaser.v2.ui.ScanPanel
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.SortSheet
import com.revenuechaser.v2.ui.agCount
import com.revenuechaser.v2.ui.Sec13fScreen
import com.revenuechaser.v2.ui.f13Extras
import com.revenuechaser.v2.ui.factOf
import com.revenuechaser.v2.ui.filterMeta
import com.revenuechaser.v2.ui.gicsNodes
import com.revenuechaser.v2.ui.passAll
import com.revenuechaser.v2.ui.themeNodes
import com.revenuechaser.v2.ui.FundMatrix
import com.revenuechaser.v2.repo.SLIDER_START
import com.revenuechaser.v2.ui.LocalRc
import com.revenuechaser.v2.ui.VIX_TERM
import com.revenuechaser.v2.ui.PortfolioScreen
import com.revenuechaser.v2.ui.parsePortfolio
import com.revenuechaser.v2.ui.VixRun
import com.revenuechaser.v2.ui.VixScreen
import com.revenuechaser.v2.ui.VixUiState
import com.revenuechaser.v2.ui.parseVix
import com.revenuechaser.v2.ui.PreviewFrame
import com.revenuechaser.v2.ui.RcTheme
import com.revenuechaser.v2.ui.EarnBefore
import com.revenuechaser.v2.ui.EarnPage
import com.revenuechaser.v2.ui.EaRead
import com.revenuechaser.v2.ui.EarnAround
import com.revenuechaser.v2.ui.EarningsNameSheet
import com.revenuechaser.v2.ui.EarningsScreen
import com.revenuechaser.v2.ui.EarningsFetchSheet
import com.revenuechaser.v2.ui.EarningsUiState
import com.revenuechaser.v2.ui.FetchNow
import com.revenuechaser.v2.ui.SpxAnswer
import com.revenuechaser.v2.ui.SpxDaySheet
import com.revenuechaser.v2.ui.SpxGammaScreen
import com.revenuechaser.v2.ui.SpxNameSheet
import com.revenuechaser.v2.ui.SpxPicked
import com.revenuechaser.v2.ui.SpxStock
import com.revenuechaser.v2.ui.SpxUiState
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.parsePart
import com.revenuechaser.v2.ui.parseScreener
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import com.revenuechaser.v2.repo.JobEnd
import com.revenuechaser.v2.repo.Applied
import com.revenuechaser.v2.repo.CalRange
import com.revenuechaser.v2.repo.CalendarInfo
import com.revenuechaser.v2.repo.Level
import com.revenuechaser.v2.repo.TickerName
import com.revenuechaser.v2.repo.Lookup
import com.revenuechaser.v2.repo.LookupFile
import com.revenuechaser.v2.repo.LookupTable
import com.revenuechaser.v2.repo.RunRow
import com.revenuechaser.v2.repo.parseQueue
import com.revenuechaser.v2.ui.settings.CalendarGrid
import com.revenuechaser.v2.ui.settings.ControlParts
import com.revenuechaser.v2.ui.settings.FETCH_HELP
import com.revenuechaser.v2.ui.settings.FileParts
import com.revenuechaser.v2.ui.settings.BuildQueueRows
import com.revenuechaser.v2.ui.settings.KVLine
import com.revenuechaser.v2.ui.settings.LookupAnswer
import com.revenuechaser.v2.ui.settings.LookupForm
import com.revenuechaser.v2.ui.settings.PartAge
import com.revenuechaser.v2.ui.settings.PartPresses
import com.revenuechaser.v2.ui.settings.ReadLine
import com.revenuechaser.v2.ui.settings.RunItem
import com.revenuechaser.v2.ui.settings.Sample
import com.revenuechaser.v2.ui.settings.SourceKinds
import com.revenuechaser.v2.ui.settings.seenIn
import com.revenuechaser.v2.ui.JobSaid
import com.revenuechaser.v2.ui.JobStrip
import com.revenuechaser.v2.ui.RcStatusLine
import com.revenuechaser.v2.ui.RcBottomBar
import com.revenuechaser.v2.alerts.AlertQuote
import com.revenuechaser.v2.alerts.PriceAlert
import com.revenuechaser.v2.ui.RcTopBar
import com.revenuechaser.v2.ui.RcScreenToolbar
import com.revenuechaser.v2.ui.ViewsUi
import com.revenuechaser.v2.ui.AlertsScreen
import com.revenuechaser.v2.ui.AlertsAsks
import com.revenuechaser.v2.ui.AlertsUiState
import com.revenuechaser.v2.ui.AlertsView
import com.revenuechaser.v2.ui.BAR_GROUPS
import com.revenuechaser.v2.ui.BarMenu
import com.revenuechaser.v2.ui.RcBarScrim
import com.revenuechaser.v2.ui.FilterRow
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.time.Instant
import java.time.LocalDate
import java.util.Locale
import java.util.TimeZone

/**
 * The Fundamentals and Swing screeners at avo's phone width (411 x 806 dp, contract §5.2), light theme only, on the invented
 * fixtures in `fixtures/` (plan step 7, F11). CI verifies them against the baselines in `src/test/screenshots/`
 * (#2246 xs3-32-I1; the label `screenshots-changed` records them again): the list, the
 * detail sheet, the Turnaround tab with its pool, the states, the filter sheet with filters on, the sort sheet, the
 * SCAN panel with its problem banners and the open "About these figures" fold. A sheet is drawn as its content, as the
 * detail sheet is: a modal sheet is a window of its own, outside the root this rule captures.
 */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], qualifiers = "w411dp-h806dp-xxhdpi")
class ScreenShotsTest {
    @get:Rule val compose = createComposeRule()

    private val now = Instant.parse("2026-12-10T09:00:00Z").toEpochMilli()

    @Before fun emptyHub() = QuoteHub.reset()

    private val body = fixture("fundamentals.json")
    private val board = parseScreener(body, now)!!
    private val head = parsePart(fixture("fund-head.json"))
    private val countries = parsePart(fixture("fund-countries.json"))

    /** The owner's phone writes at 1.15 (measured on a photo of it, 31 Dec 2026): at 1.0 no picture showed what is seen there. */
    @Before fun phoneLetters() = RuntimeEnvironment.setFontScale(1.15f)

    @Before
    fun fixClock() {
        TimeZone.setDefault(TimeZone.getTimeZone("Europe/Amsterdam"))
        Locale.setDefault(Locale.US)
    }

    private fun shot(theme: String = "light", screen: @Composable () -> Unit) {
        compose.setContent {
            RcTheme(theme) { Box(Modifier.fillMaxSize().background(LocalRc.current.bg)) { screen() } }
        }
    }

    private fun capture() {
        compose.waitForIdle()
        compose.onRoot().captureRoboImage()
    }

    @Test fun updateBanner() {
        val info = com.revenuechaser.v2.update.ReleaseInfo(versionName = "0.1.0-17960a7", versionCode = 1, apk = "revenuechaser-0.1.0-17960a7.apk", sha256 = "0".repeat(64))
        shot {
            androidx.compose.foundation.layout.Column {
                for (st in listOf(com.revenuechaser.v2.update.InstallState.Idle, com.revenuechaser.v2.update.InstallState.Downloading, com.revenuechaser.v2.update.InstallState.Confirming,
                    com.revenuechaser.v2.update.InstallState.NeedsPermission, com.revenuechaser.v2.update.InstallState.Failed("the file's SHA-256 does not match version.json")))
                    com.revenuechaser.v2.update.UpdateBanner(info, st, onInstall = {})
            }
        }
        capture()
    }

    @Test fun frameWatchLists() {
        shot { PreviewFrame() }
        capture()
    }

    @Test fun fundamentalsList() {
        shot { BoardScreen("module_fundamentals", Snapshot(body, null), board, head, countries, now, false, {}) }
        capture()
    }

    /** #3049: on a current scan a saved view with a rule keeps its rule, and nothing says that the scan is old. */
    @Test fun aSavedRuleFiltersACurrentScan() {
        shot { BoardScreen("module_fundamentals", Snapshot(body, null), board, head, countries, now, false, {}, ui = ScreenerUiState(FilterState(rules = setOf("rule_of_40")))) }
        compose.onNodeWithText("Scored before v6", substring = true).assertDoesNotExist()
        compose.onNodeWithText("ALFA").assertExists()
        compose.onNodeWithText("CHRL").assertDoesNotExist()
    }

    /** #3069: the scan ran at the default minimum price, then 10 was saved. */
    @Test fun aFilterSavedAfterTheScanWaitsForTheNextOne() {
        val saved = """{"ok":true,"settings":[{"key":"MIN_PRICE","label":"Minimum price","kind":"number","value":10,"default":5,"overridden":true,"lo":0,"hi":50}],"history":[]}"""
        val ran = JsonObject(head!! + ("setting_overrides" to JsonObject(emptyMap())))
        shot { BoardScreen("module_fundamentals", Snapshot(body, null), board, ran, countries, now, false, {}, onLoadScanSettings = { it(Result.success(200 to saved)) }) }
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("Save for the next scan"))
        compose.onNodeWithText("Saved: applies at the next scan").assertExists()
    }

    @Test fun fundamentalsDetailSheet() {
        val row = board.tabs[0].rows[0]
        shot {
            Box(Modifier.fillMaxSize().background(LocalRc.current.card)) {
                RcDetailSheet(row, countries?.obj("tickers")?.obj(row.id), now)
            }
        }
        capture()
    }

    @Test fun fundamentalsTurnaroundWithPool() {
        shot { BoardScreen("module_fundamentals", Snapshot(body, null), board, head, countries, now, false, {}) }
        compose.onNodeWithText("Turnaround 2").performClick()
        compose.onNodeWithText("Show the pool (1)").performClick()
        capture()
    }

    @Test fun fundamentalsLongTerm() {
        shot { BoardScreen("module_fundamentals", Snapshot(body, null), board, head, countries, now, false, {}) }
        compose.onNodeWithText("Long-term 3").performClick()
        capture()
    }

    @Test fun fundamentalsFilterSheetOpen() {
        val meta = filterMeta(head)
        val facts = board.tabs[0].rows.map { factOf(it.payload) }
        val state = FilterState(rules = setOf("rule_of_40"), mc = Mc(b = setOf("mega", "mid")), gics = Choice("Technology", "Technology", 1), earn = "0")
        shot {
            Box(Modifier.fillMaxSize().background(LocalRc.current.card)) {
                FilterSheet(state, {}, "", {}, meta, meta.now!!, gicsNodes(facts), themeNodes(meta.themes), facts.count { passAll(it, state, meta.now!!) })
            }
        }
        capture()
    }

    @Test fun fundamentalsSortSheet() {
        shot { Box(Modifier.fillMaxSize().background(LocalRc.current.card)) { SortSheet(board.tabs[0].columns, Sort("ro40", true)) {} } }
        capture()
    }

    @Test fun fundamentalsScanAndProblems() {
        shot { Column(Modifier.fillMaxSize().padding(8.dp)) { ScanPanel(head) } }
        capture()
    }

    // The sliders over the scanned names: the sample's matrix, with this fixture's four tickers in it.
    private val matrix = FundMatrix(null, Json.parseToJsonElement(
        listOf("CARD" to "ALFA", "NETC" to "BRVO", "EDGE" to "CHRL", "NONE" to "DLTX").fold(FUND_RULES_SAMPLE.obj("matrix").toString()) { all, (from, to) -> all.replace(from, to) },
    ).jsonObject)

    private fun thresholds(ui: ScreenerUiState = ScreenerUiState()) =
        shot { BoardScreen("module_fundamentals", Snapshot(body, null), board, head, countries, now, false, {}, ui = ui, matrix = matrix, matrixAnswered = true) }

    @Test fun fundamentalsThresholds() {
        thresholds()
        compose.onNodeWithText("list 4 of 4").performClick()
        capture()
    }

    /** Two moved sliders: the list is what the scan would keep there, and the funnel says what changed. */
    @Test fun fundamentalsThresholdsMoved() {
        thresholds(ScreenerUiState().apply { thresholds = SLIDER_START + mapOf("growth" to 0.35, "roic" to 0.18) })
        compose.onNodeWithText("list 2 of 4").performClick()
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("ALFA"))
        compose.onNodeWithText("BRVO").assertDoesNotExist()
        capture()
    }

    @Test fun fundamentalsRulesTable() {
        thresholds()
        compose.onNodeWithText("Rules and their data").performClick()
        capture()
    }

    @Test fun fundamentalsAboutFoldOpen() {
        shot { Column(Modifier.fillMaxSize().padding(8.dp)) { AboutFold(head) } }
        compose.onNodeWithText("About these figures").performClick()
        capture()
    }

    @Test fun fundamentalsLoading() {
        shot { BoardScreen("module_fundamentals", null, null, null, null, now, false, {}) }
        capture()
    }

    @Test fun fundamentalsDidNotLoad() {
        shot { BoardScreen("module_fundamentals", Snapshot(null, null, Problem.TailnetOff, "UnknownHostException"), null, null, null, now, false, {}) }
        // Nothing stored and nothing read: the notice is the screen, with no loading card and skeleton under it.
        compose.onNodeWithText("Fundamentals · loading").assertDoesNotExist()
        capture()
    }

    @Test fun fundamentalsStaleCopy() {
        shot { BoardScreen("module_fundamentals", Snapshot(body, null, Problem.ServerDown, "HTTP 502"), board, head, countries, now, false, {}) }
        capture()
    }

    // Swing Potential (Swing plan P3 to P5), on the web's invented rows.
    private val swingBody = SWING_SAMPLE.obj("envelope").toString().encodeToByteArray()
    private val swing = parseScreener(swingBody, now)!!
    private val swingHead = SWING_SAMPLE.obj("head")!!

    @Test fun swingList() {
        shot { BoardScreen("module_swing_potential", Snapshot(swingBody, null), swing, swingHead, null, now, false, {}) }
        capture()
    }

    @Test fun swingReclaimList() {
        val both = parseScreener(SWING_RECLAIM_BODY, now)!!
        val ui = ScreenerUiState(SWING_KIT.rules.start()).apply { tabId = both.tabs[1].id }
        shot { BoardScreen("module_swing_potential", Snapshot(SWING_RECLAIM_BODY, null), both, swingHead, null, now, false, {}, ui = ui) }
        capture()
    }

    @Test fun swingDetailSheet() {
        val row = swing.tabs[0].rows[1]
        val rules = SWING_SAMPLE.obj("parts")!!.obj("swing-gates-000")!!.obj("tickers")!!.obj(row.id)
        shot {
            Box(Modifier.fillMaxSize().background(LocalRc.current.card)) {
                RcDetailSheet(row, rules, now, kit = SWING_KIT, head = swingHead)
            }
        }
        capture()
    }

    @Test fun swingScanPanel() {
        shot { Column(Modifier.fillMaxSize().padding(8.dp)) { ScanPanel(swingHead, SWING_KIT) } }
        capture()
    }

    // Lifecycle (RC-public #65), on the web's invented companies.
    private val lifecycleNow = Instant.parse("2026-12-25T09:00:00Z").toEpochMilli()
    private val lifecycleBody = LIFECYCLE_SAMPLE.obj("envelope").toString().encodeToByteArray()
    private val lifecycle = parseScreener(lifecycleBody, lifecycleNow)!!
    private val lifecycleHead = LIFECYCLE_SAMPLE.obj("head")!!

    @Test fun lifecycleList() {
        shot { BoardScreen("module_lifecycle", Snapshot(lifecycleBody, null), lifecycle, lifecycleHead, null, lifecycleNow, false, {}) }
        capture()
    }

    /** The filters hold on a group's tab too: of the two Aligned companies one has fewer shares. */
    @Test fun lifecycleGroupFiltered() {
        val ui = ScreenerUiState(FilterState(rules = setOf("fewer"))).apply { tabId = "aligned" }
        shot { BoardScreen("module_lifecycle", Snapshot(lifecycleBody, null), lifecycle, null, null, lifecycleNow, false, {}, ui = ui) }
        compose.onNodeWithText("A screen, not a tested buy signal.").assertExists()   // the head part is not here yet
        compose.onNodeWithText("NWND").assertExists()
        compose.onNodeWithText("FABK").assertDoesNotExist()
        capture()
    }

    @Test fun lifecycleDetailSheet() {
        shot {
            Box(Modifier.fillMaxSize().background(LocalRc.current.card)) {
                RcDetailSheet(lifecycle.tabs[0].rows[2], null, lifecycleNow, kit = LIFECYCLE_KIT, head = lifecycleHead)
            }
        }
        capture()
    }

    @Test fun lifecycleScanPanel() {
        shot { Column(Modifier.fillMaxSize().padding(8.dp)) { ScanPanel(lifecycleHead, LIFECYCLE_KIT) } }
        capture()
    }

    // Asymmetric Growth (its plan, PR C), on the web's invented cards.
    private val agBody = AG_SAMPLE.obj("envelope").toString().encodeToByteArray()
    private val ag = parseScreener(agBody, now)!!
    private val agHead = AG_SAMPLE.obj("head")!!

    @Test fun agList() {
        shot { BoardScreen("module_asymmetric_growth", Snapshot(agBody, null), ag, agHead, null, now, false, {}) }
        capture()
    }

    @Test fun agThresholds() {
        val ui = ScreenerUiState(AG_KIT.rules.start()).apply { thresholds = mapOf("gross_margin" to 0.75, "fcf" to 0.0, "tier" to 4.0) }
        shot { BoardScreen("module_asymmetric_growth", Snapshot(agBody, null), ag, agHead, null, now, false, {}, ui = ui) }
        compose.onNodeWithText("Thresholds").performClick()
        capture()
    }

    @Test fun agDetailSheet() {
        val row = agCount(ag.tabs[0].rows, agHead, null).rows.first { it.id == "CNTS" }
        val detail = AG_SAMPLE.obj("parts")!!.obj("ag-detail-000")!!.obj("tickers")!!.obj(row.id)
        shot {
            Box(Modifier.fillMaxSize().background(LocalRc.current.card)) {
                RcDetailSheet(row, detail, now, kit = AG_KIT, head = agHead)
            }
        }
        // The board's own sections stand under the twelve figures.
        compose.onNodeWithText("Holders").performScrollTo()
        capture()
    }

    @Test fun agFilterSheet() {
        val meta = filterMeta(agHead)
        val facts = ag.tabs[0].rows.map { factOf(it.payload, AG_KIT) }
        val state = FilterState(gics = Choice("Technology", "Technology", 1))
        shot {
            Box(Modifier.fillMaxSize().background(LocalRc.current.card)) {
                FilterSheet(state, {}, "", {}, meta, meta.now!!, gicsNodes(facts), themeNodes(meta.themes), 2, chips = AG_KIT.rules)
            }
        }
        capture()
    }

    @Test fun agScanPanel() {
        val tiles = agCount(ag.tabs[0].rows, agHead, null).tiles
        shot { Column(Modifier.fillMaxSize().padding(8.dp)) { ScanPanel(agHead, AG_KIT, tiles) } }
        capture()
    }

    private val co = coRunOf("residual")
    private val coNow = Instant.parse("2026-12-23T12:00:00Z").toEpochMilli()
    private val coSemis = FilterState(gics = Choice("Technology›Semiconductors", "Semiconductors", 2))

    @Composable
    private fun Comovement(pick: CoPick = CoPick(), ui: CoUiState = CoUiState()) =
        ComovementScreen(Snapshot("{}".toByteArray(), null), co, pick, RefreshState.Idle, coNow, ui)

    @Test fun coList() {
        shot { Comovement() }
        capture()
    }

    @Test fun coFilteredWithAFind() {
        shot { Comovement(ui = CoUiState().apply { filters = coSemis; level = 1 }) }
        compose.onNode(hasSetTextAction()).performTextInput("nwnd")
        compose.onNodeWithText("Northwind Semiconductor", substring = true).performClick()
        capture()
    }

    @Test fun coSettings() {
        shot { Comovement() }
        compose.onNodeWithText("Change").performClick()
        capture()
    }

    @Test fun coComputeNotice() {
        shot { Comovement(CoPick(wanted = CoSetting("stock", "off", 5, 252), missing = CoSetting("stock", "off", 5, 252) to "run-1")) }
        capture()
    }

    @Test fun coDetailSheet() {
        val view = co.view!!
        val group = view.groups.first { it.cut == view.head.cuts[0] && it.label.startsWith("Semiconductors") }
        shot { Box(Modifier.fillMaxSize().background(LocalRc.current.card)) { CoGroupSheet(group, view, FilterState(earn = "0"), coNow) } }
        compose.onNodeWithText("3 Semiconductors").performClick()
        capture()
    }

    @Test fun coFilterSheet() {
        val meta = filterMeta(co.view!!.head.filters)
        shot {
            Box(Modifier.fillMaxSize().background(LocalRc.current.card)) {
                FilterSheet(coSemis, {}, "", {}, meta, LocalDate.parse("2026-12-23"), gicsNodes(co.view.names), themeNodes(meta.themes), 3, chips = CO_RULES, search = false)
            }
        }
        capture()
    }

    private val rel = relRun()
    private val relHeadPart = relHead()

    @Composable
    private fun Relatedness(ticker: String = "ALDR", all: Boolean = false, head: RelHeadPart? = relHeadPart, note: String? = null) {
        val ui = remember { RelUiState().apply { picked = ticker; allFor = ticker.takeIf { all } } }
        RelatednessScreen(
            Snapshot("{}".toByteArray(), null), rel, head, note, relPeers(rel, ticker), RefreshState.Idle, coNow, ui,
            lists = listOf(WatchList("c", "Core", listOf("ALDR", "DUNE"))),
        )
    }

    @Test fun relatednessList() {
        shot { Relatedness() }
        capture()
    }

    @Test fun relatednessPeers() {
        shot { Relatedness() }
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("CSTL"))
        capture()
    }

    @Test fun relatednessAllPeers() {
        shot { Relatedness(all = true) }
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("SEC annual reports", substring = true))
        compose.onNodeWithText("What am I looking at?", substring = true).performClick()
        capture()
    }

    @Test fun relatednessPicker() {
        shot { Relatedness(ticker = "CSTL") }
        compose.onNode(hasSetTextAction()).performClick()
        capture()
    }

    @Test fun relatednessFilterSheet() {
        shot {
            Box(Modifier.fillMaxSize().background(LocalRc.current.card)) {
                FilterSheet(
                    coSemis.copy(gics = Choice("Technology", "Technology", 1)), {}, "grid", {}, relHeadPart.head!!.meta, LocalDate.parse("2026-12-23"),
                    gicsNodes(rel.rows), emptyMap(), 7, chips = REL_RULES, theme = false,
                )
            }
        }
        capture()
    }

    @Test fun relatednessNoPeers() {
        shot { Relatedness(ticker = "MOSS") }
        capture()
    }

    @Test fun relatednessNoHead() {
        shot { Relatedness(head = null, note = relHeadNote(rel, null, "run-1", Problem.NoEnvelope)) }
        capture()
    }

    // The Credit Report, on the web's invented weeks.
    @Composable
    private fun Credit(older: Boolean = false, folds: Set<String> = emptySet()) = CreditScreen(
        Snapshot("{}".toByteArray(), null), creditReport("report"), if (older) CreditPicked("2031-08-15", creditReport("older")) else null, creditDebts(), null, coNow,
        remember { CreditUiState().apply { this.folds = folds } },
    )

    @Test fun creditReport() {
        shot { Credit() }
        capture()
    }

    /** An older week marked, and a level opened to all of its weeks. */
    @Test fun creditOlderWeek() {
        shot { Credit(older = true) }
        compose.onNodeWithText("CCC spread bp").performClick()
        capture()
    }

    @Test fun creditAiDebt() {
        shot { Credit() }
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("Beta Racks"))
        capture()
    }

    /** The AI debt card itself, its chart included, scrolled to the link at its foot. */
    @Test fun creditAiDebtChart() {
        shot { Credit() }
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("TickerInside ↗ (CC BY 4.0)"))
        capture()
    }

    @Test fun creditCompanies() {
        shot { Credit(folds = setOf("companies")) }
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("ZZAE"))
        capture()
    }

    // Backtest, on the web's invented runs.
    private fun backtestShot(open: String? = null) = shot {
        BacktestScreen(Snapshot("{}".toByteArray(), null), backtestAnswer(), open?.let { backtestResult(it) }?.let { BacktestOpened(it.head.key, it) }, coNow)
    }

    @Test fun backtestTries() {
        backtestShot()
        capture()
    }

    @Test fun backtestHeldUp() {
        backtestShot("held")
        capture()
    }

    @Test fun backtestNotTestable() {
        backtestShot("few")
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("Not testable"))
        capture()
    }

    // LEAPS, on the web's invented sessions.
    @Composable
    private fun Leaps(place: LeapsPlace, older: Boolean = false, answer: String = "newest") = LeapsScreen(
        Snapshot("{}".toByteArray(), null), leapsAnswer(answer), if (older) LeapsPicked("2026-11-30", leapsAnswer("uw").session) else null, coNow,
        remember { LeapsUiState().apply { this.place = place } }, listOf(WatchList("c", "Core", listOf("AAPL", "SPY"))),
    )

    @Test fun leapsContracts() {
        shot { Leaps(LeapsPlace()) }
        capture()
    }

    /** Why a contract has no share, and the whole sentence after a press. */
    @Test fun leapsWhyNoShare() {
        shot { Leaps(LeapsPlace(query = "MSFT")) }
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("Stale: not read in time"))
        compose.onNodeWithText("Stale: not read in time").performClick()
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("What am I looking at?", substring = true))
        capture()
    }

    /** #3063: the day itself has no open interest, so no read was late. */
    @Test fun leapsNoOpenInterestThatDay() {
        shot { LeapsScreen(Snapshot("{}".toByteArray(), null), leapsWithoutOwnInterest(), null, coNow, remember { LeapsUiState().apply { place = LeapsPlace(query = "MSFT") } }, emptyList()) }
        capture()
    }

    @Test fun leapsUnusualWhales() {
        shot { Leaps(LeapsPlace(), older = true) }
        capture()
    }

    @Test fun leapsNames() {
        shot { Leaps(LeapsPlace("Names")) }
        capture()
    }

    @Test fun leapsPrints() {
        shot { Leaps(LeapsPlace("Prints", floor = 100_000), older = true) }
        capture()
    }

    @Test fun leapsNoSessionYet() {
        shot { Leaps(LeapsPlace(), answer = "nothing") }
        capture()
    }

    // The two lists of companies, on the web's invented runs.
    @Composable
    private fun Companies(answer: String, place: ListPlace = ListPlace()) = ListScreen(
        Snapshot("{}".toByteArray(), null), companyList(answer), coNow, remember { ListUiState().apply { this.place = place } }, listOf(WatchList("c", "Core", listOf("NWND", "WDGV"))),
    )

    @Test fun listOnSeveralBoards() {
        shot { Companies("boards") }
        capture()
    }

    /** A board that has not run or cannot be read says so; the others stand. */
    @Test fun listBoardsMissing() {
        shot { Companies("broken") }
        capture()
    }

    @Test fun listVolatility() {
        shot { Companies("volatility") }
        capture()
    }

    /** Less than a year stored: a dash for the rank, and no bar. */
    @Test fun listVolatilityWithoutARank() {
        shot { Companies("volatility", ListPlace(query = "PRSW")) }
        compose.onNodeWithText("Proseware Medical").assertIsDisplayed()
        capture()
    }

    @Test fun listNothingStored() {
        shot { Companies("empty") }
        compose.onNodeWithText("No option volatility is stored yet.").assertIsDisplayed()
        capture()
    }

    // Sector Rotation, on the web's invented week.
    private fun rotationShot(place: RotPlace = RotPlace(), focus: String? = null, at: Int = 0, whole: Boolean = true, answer: RotAnswer = rotAnswer(), heat: RotHeatAnswer = rotHeat()) {
        shot {
            RotationScreen(
                RotRun(
                    Snapshot("{}".toByteArray(), null), answer, if (whole) rotExtras() else null, Snapshot(null, null), if (whole) heat else null, Snapshot(null, null),
                    if (place.page == "trail") RotTrailRead("t", rotTrail()) else null,
                ),
                coNow, remember { RotationUiState().apply { this.place = place; this.focus = focus } }, lists = listOf(WatchList("c", "Core", listOf("SEDD", "HMAA"))),
            )
        }
        compose.onNode(hasScrollToIndexAction()).performScrollToIndex(at)
    }

    @Test fun rotationCards() {
        rotationShot()
        capture()
    }

    @Test fun rotationMap() {
        rotationShot(focus = "SEBB", at = 6)
        compose.onNodeWithText("position in leading, held by the band").assertExists()
        capture()
    }

    /** The phone's own map of 31 Dec 2026 had seven names on top of each other (#3446). */
    @Test fun rotationMapCrowded() {
        rotationShot(at = 5, answer = rotAnswerCrowded())
        capture()
    }

    /** #3068: a week that is not stored is a dashed line, and the board's sentence under the map says so. */
    @Test fun rotationMapWithoutOneWeek() {
        rotationShot(focus = "SEDD", at = 6, answer = rotAnswerWithAGap())
        compose.onNodeWithText(ROT_GAP_NOTE).assertExists()
        capture()
    }

    @Test fun rotationMapTwoFundsOfATheme() {
        rotationShot(RotPlace(theme = "Machines & Robots", weeks = 13), at = 5)
        compose.onNodeWithText("+").performClick()
        capture()
    }

    @Test fun rotationRows() {
        rotationShot(at = 7)
        capture()
    }

    @Test fun rotationFlows() {
        rotationShot(RotPlace(tab = "flows"), at = 7)
        capture()
    }

    /** The narrowest phone with large letters: no figure is cut. */
    @Config(qualifiers = "w360dp-h806dp-xxhdpi")
    @Test fun rotationFlowsNarrowAndLarge() {
        RuntimeEnvironment.setFontScale(1.3f)
        rotationShot(RotPlace(tab = "flows", group = "industry"), at = 7)
        capture()
    }

    @Test fun rotationHeatmap() {
        rotationShot(at = 17)
        capture()
    }

    /** The phone broke "Energ/y" and "Utilit/ies" (#3446). */
    @Test fun rotationHeatmapElevenSectors() {
        rotationShot(at = 17, heat = rotHeatSectors())
        capture()
    }

    /** One sector alone, its stocks by industry, one of them picked. */
    @Test fun rotationHeatmapSector() {
        rotationShot(RotPlace(period = "1M", scale = "by-spread"), at = 17)
        compose.onNodeWithContentDescription("Technology, 12 names", substring = true).performClick()
        compose.onNodeWithContentDescription("HMAA Heat Sample 0", substring = true).performClick()
        compose.onNodeWithText("Technology › Chips · $900B").assertExists()
        capture()
    }

    @Test fun rotationHeatmapList() {
        rotationShot(RotPlace(look = "list"), at = 17)
        capture()
    }

    @Test fun rotationMacro() {
        rotationShot(at = 18)
        capture()
    }

    @Test fun rotationTrail() {
        rotationShot(RotPlace(page = "trail"), at = 5)
        capture()
    }

    @Test fun rotationWaitsForItsSlowParts() {
        rotationShot(RotPlace(tab = "flows"), at = 7, whole = false)
        capture()
    }

    @Test fun rotationSectorSheet() {
        shot { Box(Modifier.fillMaxSize().background(LocalRc.current.card)) { RotFundSheet(rotAnswer().board!!.byTicker.getValue("SEAA"), rotExtras().funds.getValue("SEAA"), RotOpened("SEAA", rotHoldings("SEAA")), { it == "DRAA" }, {}) } }
        capture()
    }

    @Test fun rotationThemeSheet() {
        shot { Box(Modifier.fillMaxSize().background(LocalRc.current.card)) { RotFundSheet(rotAnswer().board!!.byTicker.getValue("THAA"), rotExtras().funds.getValue("THAA"), RotOpened("THAA", rotHoldings("THAA")), { false }, {}) } }
        capture()
    }

    // News, on the web's invented week: Wednesday 10 March 2027, 13:00 in Amsterdam.
    private val NEWS_NOW = 1_804_680_000_000L
    private fun newsShot(place: NewsPlace = NewsPlace(), stock: NewsStock? = null, asking: Set<String> = emptySet(), day: String? = null, stopped: String? = null) = shot {
        NewsScreen(
            newsAnswer(), Snapshot(null, NEWS_NOW, checked = true), false, null, stopped, { NEWS_NOW }, remember { NewsUiState().apply { this.place = place; this.day = day } },
            NewsNames(listOf("AAAA" to "Example Corp", "BBBB" to "Sample Industries").map { (t, n) -> factOf(JsonObject(mapOf("ticker" to JsonPrimitive(t), "name" to JsonPrimitive(n)))) }),
            stock, asking, lists = listOf(WatchList("c", "Core", listOf("AAAA"))),
        )
    }

    @Test fun newsToday() {
        newsShot()
        compose.onNodeWithText("Coming in 1:30:00 · Made-up price index, Y/Y% 14:30").assertExists()
        capture()
    }

    @Test fun newsFda() {
        newsShot(NewsPlace(tab = "fda"), day = "2027-03-11")
        capture()
    }

    @Test fun newsEarnings() {
        newsShot(NewsPlace(tab = "earn"))
        capture()
    }

    @Test fun newsIpos() {
        newsShot(NewsPlace(tab = "ipo"))
        compose.onNodeWithText("+ 2 more").assertExists()
        capture()
    }

    @Test fun newsHeadlines() {
        newsShot(NewsPlace("heads"), stopped = "HTTP 503")
        capture()
    }

    @Test fun newsOneStock() {
        newsShot(NewsPlace("heads"), NewsStock("AAAA", newsStored("AAAA"), newsCall("AAAA")))
        capture()
    }

    @Test fun newsEarningsCall() {
        newsShot(NewsPlace("heads"), NewsStock("AAAA", newsStored("AAAA"), newsCall("AAAA")))
        scrollTo("Earnings call 2026Q4")
        compose.onNodeWithText("T3").performScrollTo().performClick()
        compose.onNodeWithText("T3: margin in the mid twenties").assertExists()
        capture()
    }

    @Test fun newsAsking() {
        newsShot(NewsPlace("heads"), NewsStock("BBBB", newsStored("BBBB")), asking = setOf("BBBB"))
        compose.onNodeWithText("Asking IBKR for BBBB, this takes a few seconds.").assertExists()
        capture()
    }

    @Test fun newsAskFailed() {
        newsShot(NewsPlace("heads"), NewsStock("CCCC", newsStored("CCCC")))
        compose.onNodeWithText("IBKR's historical news server is down, so no headline came back. The last stored headlines are below.").assertExists()
        capture()
    }

    @Test fun newsX() {
        newsShot(NewsPlace("x"))
        capture()
    }

    // Implied Probability, on the web's invented names.
    private fun oipdShot(key: String = "aldr", problem: Problem? = null, set: OipdUiState.() -> Unit = {}) {
        val d = oipdAnswer(key)
        shot {
            OipdScreen(
                OipdRead(d.ticker, d, reading = false, snapshot = Snapshot(null, coNow, problem, checked = true)), d, coNow,
                remember { OipdUiState().apply { ticker = d.ticker; set() } }, listOf(WatchList("c", "Core", listOf("ALDR"))),
            )
        }
    }
    private fun scrollTo(text: String) = compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText(text, substring = true))

    @Test fun oipdFan() {
        oipdShot()
        capture()
    }

    /** The move and the volatility figures over the fan (#3267), then the put minus call table under it (#3260). */
    @Test fun oipdExpectedMove() {
        oipdShot()
        scrollTo("Options price a move of about")
        capture()
    }

    @Test fun oipdPutMinusCall() {
        oipdShot { expiry = "2027-03-20" }
        scrollTo("Above zero the put is the dearer one")
        capture()
    }

    @Test fun oipdExpiry() {
        oipdShot { expiry = "2027-03-20" }
        scrollTo("Chance of ending below")
        capture()
    }

    /** The figures of a flagged expiry have no colour, and the reason stands under them. */
    @Test fun oipdFlaggedToTheEnd() {
        oipdShot { expiry = "2027-05-21" }
        scrollTo("density clipped 118.24%: statistics unreliable")
        scrollTo("What am I looking at?")
        capture()
    }

    /** The sentence under the figures (#2773). */
    @Test fun oipdPastTheQuotes() {
        oipdShot { expiry = "2027-05-21" }
        scrollTo("The 5% point lies below the lowest quoted strike used (76)")
        capture()
    }

    /** The curves are dashed outside the strikes (#2773). */
    @Test fun oipdDashedCurves() {
        oipdShot { expiry = "2027-05-21" }
        scrollTo("It reaches one half at 83.76. Dashed: outside the quoted strikes used, 76 to 132")
        capture()
    }

    @Test fun oipdMap() {
        oipdShot { place = OipdPlace("map") }
        scrollTo("All strikes")
        capture()
    }

    /** Fed & CPI (#1819): Kalshi's contracts, about no ticker. */
    private fun oddsShot(read: OipdOddsRead) = shot {
        OipdScreen(OipdRead("SPY"), null, coNow, remember { OipdUiState().apply { place = OipdPlace("odds") } }, odds = read)
    }

    @Test fun oipdOddsFed() {
        oddsShot(OipdOddsRead(oipdOddsAnswer(), reading = false))
        capture()
    }

    @Test fun oipdOddsInflation() {
        oddsShot(OipdOddsRead(oipdOddsAnswer(), reading = false, failed = "HTTP 503"))
        scrollTo("Core CPI, 12 months")
        capture()
    }

    @Test fun oipdNotFitted() {
        oipdShot("noquote", Problem.ServerDown)
        capture()
    }

    @Test fun oipdPicking() {
        oipdShot()
        compose.onNodeWithText("Search ticker or name").performClick()
        compose.onNodeWithText("Cask Foods · no fittable expiry").assertExists()
        capture()
    }

    @Test fun oipdNoAnswer() {
        shot { OipdScreen(OipdRead("SPY", reading = false, snapshot = Snapshot(null, null, Problem.ServerDown, "HTTP 503", checked = true)), null, coNow) }
        compose.onNodeWithText("The board did not load (HTTP 503). Press Refresh to try again.").assertExists()
        capture()
    }

    /** No expiry could be fitted, but its open interest still has a map. */
    @Test fun oipdTooThin() {
        oipdShot("thin")
        scrollTo("All strikes")
        capture()
    }

    @Test fun oipdFitting() {
        shot { OipdScreen(OipdRead("BRIO"), oipdAnswer("aldr"), coNow, remember { OipdUiState().apply { ticker = "BRIO" } }) }
        compose.onNodeWithText("Fitting the stored chain of BRIO…").assertExists()
        capture()
    }

    // Financials, on the web's invented companies.
    private fun finShot(key: String = "nord", problem: Problem? = null, set: FinUiState.() -> Unit = {}) {
        val d = finAnswer(key)
        shot {
            FinancialsScreen(
                FinRead(d.ticker, d, reading = false, snapshot = Snapshot(null, coNow, problem, checked = true)), finNames(), null, coNow,
                remember { FinUiState().apply { ticker = d.ticker; set() } }, listOf(WatchList("c", "Core", listOf("NORD", "BRIK"))),
            )
        }
    }

    @Test fun finTop() {
        finShot()
        capture()
    }

    @Test fun finStatements() {
        finShot()
        scrollTo("Revenue and net income, US dollars")
        capture()
        compose.onNodeWithText("Quarterly").performClick()
        compose.onNodeWithText("From revenue to net income, Sep 2026").assertExists()
    }

    @Test fun finStatementsOfALoss() {
        finShot("loss")
        scrollTo("Revenue and net income, US dollars")
        capture()
    }

    @Test fun finDcf() {
        finShot()
        scrollTo("DCF Valuation")
        capture()
    }

    @Test fun finThreeStatements() {
        finShot()
        scrollTo("Three Statement Model")
        capture()
    }

    @Test fun finComps() {
        finShot { sort = Sort("3", desc = true) }
        scrollTo("Credit Capacity") // the peers stand over it
        capture()
    }

    @Test fun finSensitivityToTheEnd() {
        finShot()
        scrollTo("This report is for informational purposes only")
        capture()
    }

    /** Losses: the longest figures, a value that is not defined with its reason, and a grid without a base. */
    @Test fun finLosses() {
        finShot("loss")
        scrollTo("DCF Valuation")
        capture()
    }

    @Test fun finLossesToTheEnd() {
        finShot("loss")
        scrollTo("This report is for informational purposes only")
        capture()
    }

    @Test fun finBank() {
        finShot("bnkx")
        scrollTo("DCF Valuation")
        capture()
    }

    @Test fun finThin() {
        finShot("thnq", Problem.ServerDown)
        capture()
    }

    @Test fun finNoStatements() {
        finShot("nosc")
        capture()
    }

    @Test fun finPicking() {
        finShot()
        compose.onNodeWithText("Search ticker or name").performClick()
        compose.onNodeWithText("Thinquist Works Ltd").assertExists()
        capture()
    }

    @Test fun finNoAnswer() {
        shot { FinancialsScreen(FinRead("AAPL", reading = false, snapshot = Snapshot(null, null, Problem.ServerDown, "HTTP 503", checked = true)), null, "HTTP 503", coNow) }
        compose.onNodeWithText("The board did not load (HTTP 503). Press Refresh to try again.").assertExists()
        capture()
    }

    @Test fun finComputing() {
        shot { FinancialsScreen(FinRead("BNKX"), finNames(), null, coNow, remember { FinUiState().apply { ticker = "BNKX" } }) }
        compose.onNodeWithText("Computing the models of BNKX…").assertExists()
        capture()
    }

    // The ticker page, on the web's invented companies.
    private fun companyShot(key: String, page: CompanyPage = companyPage(key)) = shot { CompanyScreen(page, companyNow, lists = listOf(WatchList("c", "Core", listOf("NWND", "BRIO")))) }

    @Test fun companyTop() {
        companyShot("full")
        capture()
    }

    @Test fun companyPriceTargets() {
        companyShot("full")
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText("Price targets"))
        capture()
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText("Show all 13"))
        compose.onNodeWithText("Show all 13").performClick()
        compose.onNodeWithText("Show the newest 6").assertExists()
    }

    @Test fun companyReturnByMonth() {
        companyShot("full")
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText("Return by month"))
        capture()
        compose.onNodeWithText("‹ 2025").performClick()
        compose.onNodeWithText("2025: +66.1%").assertExists()
        compose.onNodeWithText("2026 ›").performClick()
        compose.onNodeWithText("2026: +175.2% so far").assertExists()
    }

    @Test fun companyChartAndValuation() {
        companyShot("full")
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText("Quick remarks"))
        capture()
    }

    @Test fun companyInsiders() {
        companyShot("full")
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText("Insider trades"))
        capture()
    }

    @Test fun companyOptions() {
        companyShot("full")
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText("IV30 less realized"))
        capture()
    }

    @Test fun companyShortInterest() {
        companyShot("full")
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText("Short % of float"))
        capture()
    }

    @Test fun companyInsidersAll() {
        companyShot("full")
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText("Insider trades"))
        compose.onNodeWithText("Show all 9").performScrollTo().performClick()
        compose.onNodeWithText("Show the newest 8").performScrollTo().assertExists()
        compose.onNodeWithText("Ortiz-Lindqvist Lane").assertExists()
    }

    @Test fun companyCards() {
        companyShot("full")
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText("Co-movement"))
        capture()
    }

    @Test fun companyFoot() {
        companyShot("full")
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText("Open Implied Probability"))
        capture()
    }

    @Test fun companyOnNoBoard() {
        companyShot("alone")
        capture()
    }

    @Test fun companyBoardsUnread() {
        companyShot("broken")
        capture()
    }

    @Test fun companyDidNotLoad() {
        companyShot("full", CompanyPage("NWND", reading = false, answer = CompanyRead(trouble = "the door did not answer")))
        compose.onNodeWithText("The page did not load (the door did not answer). Press Refresh to try again.").assertExists()
    }

    @Test fun companyLinesOpenTheirPages() {
        val opened = mutableListOf<String>()
        shot { CompanyScreen(companyPage("full"), companyNow, CompanyAsks(back = { opened += "back" }, company = { opened += it }, board = { opened += it })) }
        compose.onNodeWithText("‹ Back").performClick()
        compose.onNodeWithText("Live chart").performClick()
        compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasText("BRIO · Brio Payments Holdings"))
        compose.onNodeWithText("BRIO · Brio Payments Holdings").performClick()
        assertEquals(listOf("back", "live", "BRIO"), opened)
    }

    /** The page's way to a board: it opens on the company, in the tab that has it, and says so when it has none. */
    @Test fun companyOpensTheBoardOnItself() {
        val ui = ScreenerUiState()
        val opened = mutableListOf<String>()
        var asked by mutableStateOf<Pair<String, String>?>("module_fundamentals" to "GOLF")
        shot {
            CompositionLocalProvider(LocalCompany provides CompanyWay(asked = asked) { asked = null }) {
                BoardScreen("module_fundamentals", Snapshot(body, null), board, head, countries, now, false, {}, ui = ui, onOpenRow = { _, row -> opened += row.id })
            }
        }
        compose.waitForIdle()
        assertEquals(listOf("GOLF"), opened)
        assertEquals("Turnaround", board.tabs.first { it.id == ui.tabId }.title)
        assertEquals(null, asked)
        asked = "module_fundamentals" to "ZZZZ"
        compose.onNodeWithText("ZZZZ is not on this board.").assertExists()
    }

    @Test fun companyPageFromAnyBoardsListSheet() {
        val done = mutableListOf<String>()
        var up by mutableStateOf(false)
        shot { CompositionLocalProvider(LocalCompany provides CompanyWay(up, { done += it })) { RcWatchListSheet("NWND", emptyList(), { _, _, _, _ -> }) { done += "closed" } } }
        compose.onNodeWithText("Ticker page").performClick()
        assertEquals(listOf("closed", "NWND"), done)
        up = true
        compose.onNodeWithText("Ticker page").assertDoesNotExist()
    }

    // SPX Gamma, on the web's invented days: "uw" from Unusual Whales, "chain" from ThetaData's evening chain.
    private val spxFresh = Snapshot(null, coNow, null, checked = true)
    private fun spxShot(key: String = "uw", vararg folds: String) = shot { SpxGammaScreen(spxFresh, spxAnswer(key), null, spxDays(), null, coNow, remember { SpxUiState().apply { this.folds = folds.toSet() } }) }

    @Test fun spxTop() {
        spxShot()
        capture()
    }

    @Test fun spxScenarios() {
        spxShot()
        scrollTo("Week gamma map") // the scenarios stand over it
        capture()
    }

    @Test fun spxWeekMap() {
        spxShot()
        scrollTo("Trade structures (21 Aug 2026)")
        capture()
    }

    @Test fun spxStrikesByExpiry() {
        spxShot("chain")
        scrollTo("Gamma by strike and expiry")
        capture()
    }

    @Test fun spxTrades() {
        spxShot()
        scrollTo("Position map and strike profile")
        capture()
    }

    @Test fun spxPositionMap() {
        spxShot("uw", "g6b")
        scrollTo("SPX Option Position Map")
        capture()
    }

    @Test fun spxTornado() {
        spxShot("uw", "g6b")
        scrollTo("Liquidity Layer — Dealer Flow") // the tornado stands over it
        capture()
    }

    @Test fun spxLiquidityAndGreeks() {
        spxShot("uw", "g6b", "g7")
        scrollTo("7 · Greeks and the dealer book")
        capture()
    }

    @Test fun spxVolatility() {
        spxShot("uw", "g8")
        scrollTo("Vol Term Structure")
        capture()
    }

    @Test fun spxFlow() {
        spxShot("uw", "g9")
        scrollTo("Session hedge flow")
        capture()
    }

    @Test fun spxPositioning() {
        spxShot("uw", "g10")
        scrollTo("Level Migration vs Prior Snapshot")
        capture()
    }

    @Test fun spxReferenceOpen() {
        spxShot("uw", "g11")
        scrollTo("Volatility calendar to the target day")
        compose.onNodeWithText("How to read this map (Gamma)", substring = true).performClick()
        capture()
    }

    @Test fun spxChainDay() {
        spxShot("chain")
        capture()
    }

    @Test fun spxChainMapAndTornado() {
        spxShot("chain", "g6b")
        scrollTo("Liquidity Layer — Dealer Flow")
        capture()
    }

    @Test fun spxOlderDayFailed() {
        shot { SpxGammaScreen(spxFresh, spxAnswer("uw"), SpxPicked("2026-08-12", spxAnswer("later").page, reading = false, failed = "HTTP 503"), spxDays(), null, coNow) }
        compose.onNodeWithText("12 Aug 2026 could not be read (HTTP 503). 13 Aug 2026 stays open.").assertExists()
        capture()
    }

    @Test fun spxCalendar() {
        shot { SpxDaySheet(spxDays(), "2026-08-14") {} }
        capture()
    }

    @Test fun spxCalendarFetch() {
        shot { SpxDaySheet(spxDays(), "2026-08-14", start = spxDays().first { !it.stored }.day) {} }
        capture()
    }

    @Test fun spxFetching() {
        shot { SpxGammaScreen(spxFresh, spxAnswer("uw"), null, spxDays(), null, coNow, fetch = FetchNow("Fetch of 2026-08-14: running…")) }
        compose.onNodeWithText("Fetching…").assertIsNotEnabled()
        capture()
    }

    @Test fun spxNoDay() {
        shot { SpxGammaScreen(spxFresh, SpxAnswer(null, "No SPX Gamma day is stored yet. The nightly run stores the first one."), null, spxDays(), null, coNow) }
        capture()
    }

    // One stock of the option watch list, on the web's invented names.
    private fun stockShot(stock: SpxStock) = shot { SpxGammaScreen(spxFresh, spxAnswer("uw"), null, spxDays(), null, coNow, stock = stock) }

    @Test fun spxStockTop() {
        stockShot(spxStockSample("whole", "DEMO"))
        compose.onNodeWithText("Untested: we have not checked whether price reacts at these levels. Not a forecast.").assertExists()
        compose.onNodeWithText("Fetch…").assertDoesNotExist()
        capture()
    }

    @Test fun spxStockStrikes() {
        stockShot(spxStockSample("whole", "DEMO"))
        scrollTo("Stored levels of the nightly option chain")
        capture()
    }

    @Test fun spxStockPartial() {
        stockShot(spxStockSample("partial", "THIN"))
        capture()
    }

    @Test fun spxStockNoChain() {
        stockShot(spxStockSample("none", "NEW"))
        capture()
    }

    @Test fun spxStockFailed() {
        stockShot(spxStockSample("whole", "DEMO").let { SpxStock("THIN", it.page, "", it.names, failed = "HTTP 503") })
        compose.onNodeWithText("THIN could not be read (HTTP 503). DEMO stays open.").assertExists()
        capture()
    }

    @Test fun spxStockNames() {
        shot { SpxNameSheet(spxStockSample("whole", "DEMO").names, "DEMO") {} }
        capture()
    }

    // Earnings Radar, on the web's invented page.
    private fun earnShot(key: String = "page", set: EarningsUiState.() -> Unit = {}) = shot { EarningsScreen(spxFresh, earningsAnswer(key), coNow, remember { EarningsUiState().apply(set) }) }
    private fun earnSheet(ticker: String, window: Int = 8) = earningsAnswer("page").page!!.let { p -> shot { EarningsNameSheet(p, p.names.first { it.ticker == ticker }, window, {}) } }

    @Test fun earningsFetchDays() {
        shot { EarningsFetchSheet(LocalDate.parse("2026-12-24"), setOf(LocalDate.parse("2026-12-28"), LocalDate.parse("2026-12-29")),
            before0 = EarnBefore(EarnPage(83, "Thursday, December 24, 2026 06:35 ET"), picked = 41, kept = EarnPage(1, "Wednesday, December 23, 2026 06:35 ET", "x"))) {} }
        capture()
    }

    @Test fun earningsFetchRefused() {
        shot { EarningsScreen(spxFresh, earningsAnswer("page"), coNow, fetch = FetchNow(null, "Fetch refused: The prices build starts at 12:25. Press Fetch again when it has ended.", ok = false)) }
        capture()
    }

    @Test fun earningsScan() {
        earnShot()
        compose.onAllNodesWithText("trade by 23 Dec")[0].assertExists()
        capture()
    }

    @Test fun earningsSetup() {
        earnShot { tab = "earnings" }
        scrollTo("Dunmore Foods")
        capture()
    }

    @Test fun earningsGex() {
        earnShot { tab = "gex" }
        scrollTo("Bramble & Co")
        capture()
    }

    @Test fun earningsFull() {
        earnShot { tab = "full" }
        scrollTo("Aster Forge")
        capture()
    }

    @Test fun earningsFiltered() {
        earnShot { filters = FilterState(rules = setOf("score6")); sort = Sort("score", desc = true) }
        compose.onNodeWithText("2 of 6 names; 1 filter is on — Show Score ≥ 6.").assertExists()
        capture()
    }

    @Test fun earningsMethodology() {
        earnShot()
        scrollTo("Methodology")
        compose.onNodeWithText("Methodology", substring = true).performClick()
        capture()
    }

    @Test fun earningsName() {
        earnSheet("ZQAA")
        compose.onNodeWithText("Show radar", substring = true).performClick()
        capture()
    }

    @Test fun earningsNameCharts() {
        earnSheet("ZQDD")
        compose.onNodeWithText("Avg actual move", substring = true).performScrollTo()
        capture()
    }

    @Test fun earningsNameColumns() {
        earnSheet("ZQAA")
        compose.onNodeWithText("GEX & Liquidity").performScrollTo()
        capture()
    }

    @Test fun earningsNameWithoutHistory() {
        earnSheet("ZQCC")
        compose.onNodeWithText("No structure data.").assertExists()
        capture()
    }

    // "Moves around earnings" (C47, #2983) on the web's invented answers, on a narrow phone.
    private fun aroundShot(key: String, theme: String = "light", press: List<String> = emptyList()) {
        shot(theme) { Column(Modifier.verticalScroll(rememberScrollState()).padding(horizontal = 12.dp)) { EarnAround(aroundRead(key), 8) } }
        press.forEach { compose.onNodeWithText(it).performClick() }
        capture()
    }

    @Test @Config(qualifiers = "w360dp-h806dp-xxhdpi")
    fun earningsAroundOwn() = aroundShot("whole")

    @Test @Config(qualifiers = "w360dp-h806dp-xxhdpi")
    fun earningsAroundDark() = aroundShot("fresh", "dark")

    @Test @Config(qualifiers = "w360dp-h806dp-xxhdpi")
    fun earningsAroundSectorSplit() = aroundShot("whole", press = listOf("vs sector", "Beat or not"))

    @Test @Config(qualifiers = "w360dp-h806dp-xxhdpi")
    fun earningsAroundYoung() = aroundShot("young")

    @Test @Config(qualifiers = "w360dp-h1500dp-xxhdpi")
    fun earningsAroundTable() = aroundShot("whole", "dark")

    @Test @Config(qualifiers = "w360dp-h806dp-xxhdpi")
    fun earningsAroundNone() {
        shot { Column(Modifier.padding(horizontal = 12.dp)) { listOf(aroundRead("none"), EaRead(failed = "the stored prices or reports could not be read"), null).forEach { EarnAround(it, 8) } } }
        capture()
    }

    @Test fun earningsNoEvents() {
        earnShot("empty")
        capture()
    }

    @Test fun earningsNoPage() {
        earnShot("none")
        capture()
    }

    // VIX, on the web's invented envelope.
    private val vix = parseVix(VIX_SAMPLE)!!

    private fun vixShot(run: VixRun = vix, set: VixUiState.() -> Unit = {}) = shot { VixScreen(Snapshot(VIX_SAMPLE, null), run, coNow, remember { VixUiState().apply(set) }) }

    @Test fun vixPositioning() {
        vixShot()
        capture()
    }

    /** A press on a chart says the figures of that strike. */
    @Test fun vixPressedStrike() {
        vixShot()
        compose.onNodeWithText("30 Dec · 12d").performClick()
        compose.onNodeWithContentDescription("Open interest by strike", substring = true).performTouchInput { click(percentOffset(0.12f, 0.5f)) }
        // The second of twelve strikes; the puts below the line are said without a sign.
        listOf("Strike 15", "Calls: 2,600", "Puts: 2,300").forEach { compose.onNodeWithText(it).assertExists() }
        capture()
    }

    @Test fun vixNewExpiry() {
        vixShot()
        compose.onNodeWithText("6 Jan · 19d").performClick()
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("New expiry: no prior session to compare."))
        capture()
    }

    @Test fun vixWithoutExpiries() {
        val none = parseVix("""{"run_id":"r","data":{"session":"2026-12-18"}}""".toByteArray())!!
        val ui = VixUiState()
        shot { VixScreen(Snapshot(VIX_SAMPLE, null), none, coNow, ui) }
        compose.onNodeWithText("No positioning expiries are served for this session.").assertExists()
        compose.onNodeWithText(VIX_TERM).performClick()
        compose.onNodeWithText("No term structure is served for this session.").assertExists()
    }

    @Test fun vixTerm() {
        vixShot { tab = VIX_TERM }
        capture()
    }

    @Test fun vixYear() {
        vixShot { tab = VIX_TERM }
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("ThetaData VIX and VIXW chain", substring = true))
        capture()
    }

    // Portfolio (#1818), on the web's invented report.
    private val pfNow = Instant.parse("2026-12-24T09:20:00Z").toEpochMilli()

    private fun portfolioShot(body: ByteArray = PORTFOLIO_SAMPLE) = shot { PortfolioScreen(Snapshot(null, pfNow, checked = true), parsePortfolio(body), pfNow, lists = listOf(WatchList("c", "Core", listOf("NVDA")))) }

    @Test fun portfolioTop() {
        portfolioShot()
        capture()
    }

    @Test fun portfolioPositions() {
        portfolioShot()
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("BRK-B"))
        capture()
    }

    @Test fun portfolioEnd() {
        portfolioShot()
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("IBKR Flex report", substring = true))
        capture()
    }

    @Test fun portfolioWithoutAKey() {
        portfolioShot("""{"ok":true,"state":"no_key","message":"Waiting for the IBKR key.","warnings":[],"accounts":[]}""".toByteArray())
        compose.onNodeWithText("Waiting for the IBKR key.").assertExists()
    }

    @Test fun portfolioOfAnotherLogin() {
        shot { PortfolioScreen(Snapshot(null, null, Problem.Refused, "HTTP 403", checked = true, said = "This board opens with its owner's login only."), null, pfNow) }
        compose.onNodeWithText("This board opens with its owner's login only.").assertExists()
    }

    // SEC 13F (its plan, section 5), on the web's invented run.
    private val f13 = f13Run()

    @Composable
    private fun Sec13f(rows: F13Rows = f13AllRows(f13), live: F13Live? = null, asks: F13Asks = F13Asks(), set: F13UiState.() -> Unit = {}) {
        val ui = remember { F13UiState().apply(set) }
        Sec13fScreen(
            Snapshot("{}".toByteArray(), null), f13, rows, null, null, live, RefreshState.Idle, coNow, ui,
            lists = listOf(WatchList("c", "Core", listOf("ALDR", "DUNE"))),
            asks = asks,
        )
    }

    /** The list is ranked on another thread: the picture waits for [text]. */
    private fun list(text: String) {
        val list = compose.onNode(hasScrollToIndexAction())
        compose.waitUntil(10_000) { runCatching { list.performScrollToNode(hasText(text)) }.isSuccess }
    }

    @Test fun sec13fList() {
        shot { Sec13f() }
        compose.waitUntil(10_000) { compose.onAllNodesWithText("Alder Instruments").fetchSemanticsNodes().isNotEmpty() }
        capture()
    }

    /** Rows of an older quarter, and the two presses under the list. */
    @Test fun sec13fEndOfList() {
        shot { Sec13f(live = F13Live("newer", false)) }
        list("Show 2 rows with no 13F shares")
        capture()
    }

    @Test fun sec13fSortedAndSearched() {
        shot { Sec13f { sort = Sort("value", true); query = "o" } }
        list("Brio Foods Holding")
        capture()
    }

    @Test fun sec13fLoadingAllRows() {
        shot { Sec13f(F13Rows(f13, f13.first, 1)) { showEmpty = true } }
        compose.waitUntil(10_000) { compose.onAllNodesWithText("Loading all rows (1 of 2)…").fetchSemanticsNodes().isNotEmpty() }
        capture()
    }

    @Test fun sec13fFilterSheet() {
        val rows = f13AllRows(f13).lines.map { it.row }
        shot {
            Box(Modifier.fillMaxSize().background(LocalRc.current.card)) {
                FilterSheet(
                    FilterState(gics = Choice("Technology", "Technology", 1)), {}, "", {}, f13.head.meta, LocalDate.parse("2026-12-23"), gicsNodes(rows), themeNodes(f13.head.meta.themes), null,
                    chips = F13_RULES, search = false, earnings = false,
                )
            }
        }
        capture()
    }

    /** The three tabs beside Tickers, on the web's invented answers. */
    private fun f13Tab(place: F13Place, wait: String) {
        val answers = mapOf("v2/filers" to "filer", "etfs" to "etf", "congress" to "congress", "insiders" to "insiders", "reported_by" to "reported_by", "reveals" to "reveals")
        val asks = F13Asks(
            lookup = { path -> F13Got.Ready(f13Sample(answers.entries.first { path.startsWith(it.key) }.value)) },
            type = { _, _ -> F13Got.Ready(f13Sample("type")) },
            names = { mapOf("BRIO" to "Brio Foods Holding", "ALDR" to "Alder Instruments") },
        )
        shot { Sec13f(asks = asks) { this.place = place } }
        list(wait)
    }

    @Test fun sec13fInvestors() {
        f13Tab(F13Place("Investors"), "Harbor Lane Capital")
        capture()
    }

    @Test fun sec13fInvestorsHoldings() {
        f13Tab(F13Place("Investors"), "Holdings, 2026 Q3")
        capture()
    }

    @Test fun sec13fInvestorsCards() {
        f13Tab(F13Place("Investors"), "Late reveals (confidential treatment ended)")
        capture()
    }

    @Test fun sec13fGroup() {
        f13Tab(F13Place("Investors", group = true), "Top holdings: Value")
        capture()
    }

    @Test fun sec13fGroupFlow() {
        f13Tab(F13Place("Investors", group = true), "Net ($)")
        capture()
    }

    @Test fun sec13fEtfs() {
        f13Tab(F13Place("ETFs", etf = "DUNE"), "Holdings, 2026q3")
        capture()
    }

    @Test fun sec13fCongress() {
        f13Tab(F13Place("Congress"), "BRIO")
        capture()
    }

    @Test fun sec13fInsiders() {
        f13Tab(F13Place("Insiders", insidersAll = true), "CASK")
        capture()
    }

    @Composable
    private fun F13Sheet(ticker: String) = Box(Modifier.fillMaxSize().background(LocalRc.current.card)) {
        F13DetailSheet(ticker, F13Open(f13, ticker, f13Detail(f13, ticker)), F13Beside(ticker, f13Extras(F13_SAMPLE.obj("extras")!!)), f13.head, true, {}, {})
    }

    @Test fun sec13fDetail() {
        shot { F13Sheet("CASK") }
        capture()
    }

    /** Totals on lines the build corrected: dotted lines, and the lines themselves as filed and as used (#3167). */
    @Test fun sec13fDetailCorrected() {
        shot { F13Sheet("BRIO") }
        compose.onNodeWithText("Corrected lines, 2026 Q3").performScrollTo()
        capture()
    }

    /** A quarter still arriving: a pale bar and a dashed line. */
    @Test fun sec13fDetailCharts() {
        shot { F13Sheet("ALDR") }
        compose.onNodeWithText("Show all 4 charts").performScrollTo()
        capture()
    }

    @Test fun sec13fDetailBreaks() {
        shot { F13Sheet("CASK") }
        compose.onNodeWithText("5% owners (13D / 13G)").performScrollTo()
        capture()
    }

    @Test fun sec13fDetailOptions() {
        shot { F13Sheet("CASK") }
        compose.onNodeWithText("Convertible notes held").performScrollTo()
        capture()
    }

    @Test fun sec13fDetailLobbying() {
        shot { F13Sheet("CASK") }
        compose.onNodeWithText("Source: LDA.gov", substring = true).performScrollTo()
        capture()
    }

    @Test fun valueChainEmpty() {
        shot { ValueChainScreen(Snapshot("{}".toByteArray(), null), VcData(), null, now) }
        capture()
    }

    @Test fun liveEmpty() {
        QuoteHub.applyFrame(
            """{"seq":1,"feed":{"state":"live","since":"","lines_used":"0","last_error":"","not_live":{}},"quotes":{}}""",
        )
        shot { LiveScreen(emptyList(), null, now) {} }
        capture()
    }

    // ── Live's opened ticker, and the watch list's order ──

    private val opening = Instant.parse("2026-12-09T14:30:00Z").epochSecond

    /** Two sessions of invented minutes: a slow wave with a spike of volume every half hour; the last minute still runs. */
    private fun liveBars(): Bars {
        val t = (0 until 240).map { opening + 60L * it }
        fun close(i: Int) = 100 + 4 * kotlin.math.sin(i / 17.0) + 1.1 * kotlin.math.sin(i / 3.0)
        return Bars(
            t, t.indices.map { close(it - 1) }, t.indices.map { maxOf(close(it), close(it - 1)) + 0.3 }, t.indices.map { minOf(close(it), close(it - 1)) - 0.25 },
            t.indices.map(::close), t.indices.map { if (it % 30 == 0) 48_000.0 else 9_000.0 + 70 * (it % 13) }, t.last() + 20.0, null,
        )
    }

    private val liveNow = (opening + 60 * 239 + 22) * 1000

    private fun liveFrame() {
        val ts = opening + 60 * 239 + 20
        QuoteHub.applyFrame(
            """{"seq":50,"feed":{"state":"live","since":"","lines_used":"4","last_error":"","not_live":{"DUNE":"its line went to the options flow"},"trading_day":true},
               "quotes":{"ALDR":{"last":103.42,"bid":103.4,"ask":103.45,"vol":1284300,"ts":$ts,"seq":50},"BRIO":{"last":0.8421,"bid":0.84,"ask":0.8444,"vol":90210,"ts":${ts - 86_400},"seq":49}}}""",
        )
    }

    @Test fun liveList() {
        liveFrame()
        shot { LiveScreen(listOf(WatchList("mine", "Mine", listOf("ALDR", "BRIO", "CASK", "DUNE"))), "mine", liveNow) {} }
        compose.onNodeWithText("not live (options flow)").assertExists()
        capture()
    }

    /** The last prices stay, and the line says the phone's own fault, not a feed that is down (#1766). */
    @Test fun liveTailscaleOff() {
        liveFrame()
        QuoteHub.applyFailure("", TAILNET_OFF)
        shot { LiveScreen(listOf(WatchList("mine", "Mine", listOf("ALDR", "BRIO"))), "mine", liveNow) {} }
        compose.onNodeWithText("Tailscale is off on this phone").assertExists()
        capture()
    }

    private fun livePane(flow: Boolean, theme: String = "light", set: LiveUiState.() -> Unit = {}) {
        liveFrame()
        val ui = LiveUiState().apply { open("ALDR"); showFlow(flow); bars = liveBars(); set() }
        shot(theme) { Box(Modifier.background(LocalRc.current.card)) { LivePane("ALDR", ui, QuoteHub.feed.value, true, true, liveNow) } }
    }

    @Test fun liveChart() {
        livePane(false)
        capture()
    }

    @Test fun liveChartDragged() {
        livePane(false)
        val chart = compose.onNodeWithContentDescription("ALDR, one-minute candles", substring = true)
        chart.performTouchInput { swipeRight(startX = width * 0.2f, endX = width * 0.8f) }
        chart.performTouchInput { click(center) }
        compose.onNodeWithText("To the newest minute").assertExists()
        compose.onNodeWithText("Minute 9 Dec", substring = true).assertExists()
        capture()
    }

    /** The door's answer for five indicators on 5-minute candles, two of them in panes of their own. */
    private fun liveIndicatorPane(theme: String) {
        val answer = Json.parseToJsonElement(java.io.File("../../web/src/live/bars.sample.json").readText()).jsonObject["answer"].toString()
        livePane(false, theme) {
            bars = parseBars(answer)
            registry = parseRegistry(LIVE_REGISTRY)
            choice = LiveChoice(5, bars!!.ind.map { it.key })
        }
    }

    /** The line colours on the dark card: the one picture of the app in dark. */
    @Test fun liveIndicatorsDark() {
        liveIndicatorPane("dark")
        capture()
    }

    @Test fun liveIndicators() {
        liveIndicatorPane("light")
        compose.onNodeWithText("RSI 14").assertExists()
        compose.onNodeWithText("MACD 0.301 · signal 0.406 · histogram -0.106 (not settled yet)").assertExists()
        capture()
        compose.onNodeWithText("Indicators 5").performClick()
        // Both places under the candles are taken; over them one is free.
        compose.onNodeWithText("+ RSI").assertIsNotEnabled()
        compose.onNodeWithText("+ EMA").performClick()
        compose.onNodeWithText("Indicators 6").assertExists()
        compose.onNodeWithText("+ EMA").assertIsNotEnabled()
        compose.onNodeWithContentDescription("Remove RSI 14").performClick()
        compose.onNodeWithText("Indicators 5").assertExists()
        compose.onNodeWithText("1h").performClick()
        compose.onNodeWithContentDescription("ALDR, 5-minute candles", substring = true).assertExists()   // until the door answers
    }

    @Test fun liveIndicatorMenu() {
        livePane(false) {
            registry = parseRegistry(LIVE_REGISTRY)
            choice = LiveChoice(1, listOf("ema:20", "bb:20:2", "macd:12:26:9"))
        }
        compose.onNodeWithText("Indicators 3").performClick()
        capture()
    }

    @Test fun liveFlow() {
        val step = Json.parseToJsonElement(java.io.File("../../web/src/live/flow.sample.json").readText()).jsonObject["steps"]!!.jsonArray[0].jsonObject
        val flow = parseLiveFlow(step["flow"].toString().replace("1797604318", "${liveNow / 1000 - 1}").replace("1797604200", "${liveNow / 1000 - 119}"))!!
        livePane(true) { table = take(null, flow) }
        compose.onNodeWithContentDescription("Strike 100. Calls: since 19:27 480K 1.2K · 100% ask, today 95.0K 900.", substring = true).assertExists()
        compose.onNodeWithText("102.50").performScrollTo()
        capture()
    }

    private val watchBody = """
        {"ok":true,"payload":{"lists":[{"id":"mine","name":"Mine","symbols":4,"job":false,"fed":""}],
          "list":{"id":"mine","name":"Mine","description":"Invented names","job":"","fed":"","map":false,"served":null},
          "sections":[{"id":"a","name":"Ideas","rows":[
             {"sym":"NASDAQ:ALDR","t":"ALDR","nm":"Alder Systems","cov":"us_equity","day":"2026-12-09","last":103.4,"chgp":1.5,"chg":1.53,"cap":5000000000},
             {"sym":"NYSE:CASK","t":"CASK","nm":"Cask Holdings","cov":"us_equity","last":20.1,"chgp":-3.25,"chg":-0.68,"cap":900000000},
             {"sym":"NYSE:DUNE","t":"DUNE","nm":"Dune Energy","cov":"us_equity","last":61.75,"chgp":4.1,"chg":2.43,"cap":12000000000},
             {"sym":"XETR:ECHO","t":"ECHO","why":"no source for a foreign listing","cov":"foreign"}]}],
          "counts":{"symbols":4,"sections":1,"unsupported":1},"session":"2026-12-09",
          "tabs":[{"key":"price","label":"Price"},{"key":"performance","label":"Performance"}],"tab":"price","asked":null},
         "columns":{"price":[["t","Symbol",null,"sym"],["last","Last","$","num"],["chgp","Chg%",null,"pct"],["chg","Chg","$","signed"],["cap","Mkt cap","$","big"]]}}
    """.trimIndent().toByteArray()

    // Welcome: v1's page of the day on the web's invented answer, then the panels of the macro parts.
    private val dayNow = 1794297600_000L

    /** The macro parts print a day's year once it is another year: without this their pictures changed on 1 January 2027. */
    private val widgetClock = com.revenuechaser.v2.ui.widgetsNow
    @org.junit.Before fun pinTheWidgetClock() { com.revenuechaser.v2.ui.widgetsNow = { dayNow } }
    @org.junit.After fun giveTheWidgetClockBack() { com.revenuechaser.v2.ui.widgetsNow = widgetClock }

    private val opened = mutableListOf<String>()
    private val lost = Snapshot(null, dayNow, com.revenuechaser.v2.repo.Problem.ServerDown, "HTTP 503", checked = true, said = "The store is locked. Wait for the build.")
    private fun welcome(key: String? = "day", snapshot: Snapshot = Snapshot(null, dayNow, null, checked = true), panels: Boolean = false) {
        val macro = kotlinx.serialization.json.Json.parseToJsonElement(java.io.File("../../web/src/hub/macro.fixture.json").readText()) as kotlinx.serialization.json.JsonObject
        val shown = if (!panels) emptyList() else com.revenuechaser.v2.ui.MACRO_WIDGETS.filter { it.part in macro }.map { w ->
            w to com.revenuechaser.v2.ui.PanelState(w.select(macro.getValue(w.part)), snapshot, "2026-11-09", null)
        }
        shot { com.revenuechaser.v2.ui.WelcomeScreen(shown, dayNow, com.revenuechaser.v2.ui.TodayState(key?.let(::todayAnswer), snapshot)) { opened += it } }
    }

    @Test fun welcomeDay() { welcome(); capture() }
    /** Every column of a Welcome table is whole at the owner's letter size; only a long name is cut (#3446). */
    @Test fun welcomeTables() {
        fun table(cols: List<Pair<String, String>>, vararg rows: List<String>) = com.revenuechaser.v2.ui.WBody(
            cols = cols.map { (label, kind) -> com.revenuechaser.v2.ui.Col(label, label, kind) },
            rows = rows.mapIndexed { i, row -> com.revenuechaser.v2.ui.WRow("$i", cols.map { it.first }.zip(row).toMap()) },
        )
        val growth = table(
            listOf("Name" to "text", "Points" to "num", "Rev growth" to "percent", "P/S" to "num", "Market cap" to "money"),
            listOf("Sample Therapeutics, Inc.", "7", "+187.3%", "115.7", "$491.2B"), listOf("Contoso Ltd.", "7", "+27.8%", "24.2", "$15.5B"),
        )
        val stress = table(listOf("Leg" to "text", "Stress z" to "num", "Regime" to "text", "Positions" to "text"), listOf("Composite", "1.40", "High", "28 Dec 2026"))
        val day = Snapshot(null, dayNow, null, checked = true)
        shot { com.revenuechaser.v2.ui.WelcomeScreen(listOf(com.revenuechaser.v2.ui.WIDGETS[0] to growth, com.revenuechaser.v2.ui.STRESS_WIDGET to stress).map { (w, b) -> w to com.revenuechaser.v2.ui.PanelState(b, day, "2026-12-28", null) }, dayNow) }
        compose.onNode(hasScrollToIndexAction()).performScrollToIndex(1)
        capture()
    }

    @Test fun welcomeHeadlines() { welcome(); scrollTo("Boreal Quarry and Cinder Quay"); capture() }
    @Test fun welcomeEarnings() { welcome(); scrollTo("± = the move the options price in"); capture() }
    @Test fun welcomeFiles() { welcome(); scrollTo("Built from stored data"); compose.onNodeWithText("Built from stored data", substring = true).performClick(); scrollTo("The day in short"); capture() }
    @Test fun welcomeNothingStored() { welcome("none"); capture() }
    @Test fun welcomeFailedRead() { welcome(snapshot = lost); capture() }
    @Test fun welcomeNeverRead() {
        welcome(null, lost)
        compose.onNodeWithText("The dashboard did not answer. The store is locked. Wait for the build. HTTP 503").assertExists()
        capture()
    }

    @Test fun everyCardOfTheDayIsDrawnAndOpensItsBoard() {
        welcome()
        for (said in listOf("10 November 2026", "US market closed · opens Tuesday 15:30", "S&P 500", "CPI, Y/Y%", "IPOs · 1 today", "Zentara Quill", "ZQAF", "HTTP 503 from the provider")) {
            scrollTo(said)
            org.junit.Assert.assertTrue(said, compose.onAllNodes(hasText(said, substring = true)).fetchSemanticsNodes().isNotEmpty())
        }
        for (press in listOf("News board →", "Earnings Radar →", "Settings →")) {
            scrollTo(press)
            compose.onNodeWithText(press).performClick()
        }
        org.junit.Assert.assertEquals(listOf("module_news", "module_earnings_radar", "module_settings"), opened)
    }

    @Test fun welcomeCurve() { welcome(panels = true); scrollTo("one step per maturity"); capture() }

    /** #3074: each cluster with its level by the board's word under it. */
    @Test fun welcomeCoMovement() {
        fun cluster(id: String, name: String, word: String, n: Int, corr: Double, move: Double) =
            """"$id":{"cluster_id":"$id","cluster_label":"$name","cut_word":"$word","cluster_n":$n,"mean_corr":$corr,"last_residual_pct":$move,"significant":true,"catchall":false}"""
        val groups = listOf(cluster("120:4", "Oil refiners", "Medium", 8, 0.77, 1.12), cluster("250:7", "Gas producers", "Fine", 7, 0.74, -0.85), cluster("60:1", "Regional banks", "Coarse", 41, 0.52, 0.31))
        val top = com.revenuechaser.v2.ui.ALL_WIDGETS.single { it.id == "comove-top" }
        val body = top.select(kotlinx.serialization.json.Json.parseToJsonElement("""{"groups":{${groups.joinToString(",")}}}"""))
        val snapshot = Snapshot(null, dayNow, null, checked = true)
        shot { com.revenuechaser.v2.ui.WelcomeScreen(listOf(top to com.revenuechaser.v2.ui.PanelState(body, snapshot, "2026-11-09", null)), dayNow, com.revenuechaser.v2.ui.TodayState(todayAnswer("day"), snapshot)) {} }
        scrollTo("Regional banks")
        capture()
    }

    @Test fun welcomeWeek() { welcome(panels = true); scrollTo("Governor Lisa D. Cook"); capture() }

    /** Two market series beside a stock: a level has no unit, a yield brings its own (#3069). */
    private val seriesBody = watchBody.decodeToString().replace(
        """{"sym":"NYSE:CASK","t":"CASK","nm":"Cask Holdings","cov":"us_equity","last":20.1,"chgp":-3.25,"chg":-0.68,"cap":900000000}""",
        """{"sym":"CBOE:VIX","t":"VIX","nm":"Volatility index","cov":"market_series","last":14.82,"chgp":-2.1,"chg":-0.32},{"sym":"TVC:US10Y","t":"US10Y","nm":"10-year yield","cov":"market_series","unit":"%","last":4.12,"chgp":0.49,"chg":0.02}""",
    ).toByteArray()

    private val trendValues = """{"ok":true,"tab":"trend","values":{"NASDAQ:ALDR":{"p3M":12.5,"line":[90,92,91,97,101,103.4]},"NYSE:CASK":{"p3M":-8.1,"line":[22,23,21.5,21,20.6,20.1]},"NYSE:DUNE":{"p3M":3.0,"line":[60,58,57,59,60,61.75]}}}"""

    private fun watchList(watchBody: ByteArray = this.watchBody, tab: String = "price", values: String = trendValues, at: Long = now) {
        val lines = parseTabValues(values.toByteArray())
        shot {
            WatchListScreen(
                Snapshot(watchBody, at, checked = true), parseWatchBoard(watchBody), null, lines, emptyList(), at, false, tab,
                {}, {}, {}, {}, { _, _, _, _ -> }, { _, _ -> }, { _, _ -> }, { _, _, _, _ -> }, { _, _ -> },
            )
        }
    }

    /** Each row with its 3-month line, in avo's own order. */
    @Test fun watchListPrice() {
        watchList()
        capture()
    }

    @Test fun watchListSeries() {
        watchList(seriesBody)
        capture()
        compose.onNodeWithText("$103.40").assertExists()
        compose.onNodeWithText("4.12%").assertExists()
        compose.onNodeWithText("14.82").assertExists()
    }

    /** #3056: the opened row says which period its revenue and EPS are, and when the EPS is before preferred dividends. */
    @Test fun watchListFinancials() {
        val body = watchBody.decodeToString()
            .replace("""{"key":"performance","label":"Performance"}""", """{"key":"financials","label":"Financials"}""")
            .replace(""""columns":{""", """"columns":{"financials":[["t","Symbol",null,"sym"],["rev","Revenue","$","big"],["eps","EPS","$","num"],["pe","P/E",null,"num"]],""")
        watchList(
            body.toByteArray(), "financials",
            """{"ok":true,"tab":"financials","values":{"NASDAQ:ALDR":{"rev":2400000000,"eps":4.13,"pe":25.04,"fb":"TTM to 2026-09-30; EPS is before preferred dividends"},"NYSE:CASK":{"rev":310000000,"eps":1.2,"pe":16.75,"fb":"FY2025"}}}""",
        )
        compose.onNodeWithText("Alder Systems").performClick()
        compose.onNodeWithText("Revenue and EPS: TTM to 30 Sep 2026; EPS is before preferred dividends").assertExists()
        capture()
    }

    @Test fun `a row with a live price says the change from yesterday's close`() {
        val ts = Instant.parse("2026-12-10T16:00:00Z").epochSecond
        QuoteHub.applyFrame(
            """{"seq":1,"feed":{"state":"live","trading_day":true,"closes":${ts + 18_000},"prior":["2026-12-09","2026-12-08"]},"quotes":{"ALDR":{"last":104.434,"ts":$ts,"seq":1}}}""",
        )
        watchList()
        compose.onNodeWithText("1.00%").assertExists()
    }

    /** #3228: while the option flow holds the lines, a row says when its price is from instead of an earlier day's change. */
    @Test fun watchListHeld() {
        val ts = Instant.parse("2026-12-10T16:00:00Z").epochSecond
        QuoteHub.applyFrame(
            """{"seq":1,"feed":{"state":"live","lines_used":"90","trading_day":true,"closes":${ts + 18_000},"prior":["2026-12-09","2026-12-08"],
               "not_live":{"CASK":"options flow holds the lines","DUNE":"options flow holds the lines"}},
               "quotes":{"ALDR":{"last":104.434,"ts":$ts,"seq":1},"DUNE":{"last":62.1,"ts":${ts - 900},"seq":1}}}""",
        )
        watchList(watchBody.decodeToString().replace("\"cov\":\"us_equity\",\"last\"", "\"cov\":\"us_equity\",\"day\":\"2026-12-09\",\"last\"").toByteArray(), at = ts * 1000)
        compose.onNodeWithText("close 9 Dec").assertExists()
        compose.onNodeWithText("16:45").assertExists()
        compose.onNodeWithText("−3.25%").assertDoesNotExist()
        capture()
    }

    @Test fun `a watch list sorted by the day's change ends with the name without figures`() {
        watchList()
        compose.onNodeWithText("Sort").performClick()
        compose.onNodeWithText("Chg%").performClick()
        compose.onNodeWithText("Sort: Chg% ↓").assertExists()
        fun top(name: String) = compose.onNodeWithText(name).fetchSemanticsNode().positionInRoot.y
        org.junit.Assert.assertEquals(listOf("DUNE", "ALDR", "CASK", "ECHO"), listOf("ALDR", "CASK", "DUNE", "ECHO").sortedBy(::top))
    }

    // Settings: the served files and their control, on the web's sample.
    private fun part(body: @Composable () -> Unit) = shot { Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(8.dp)) { body() } }
    private fun press(text: String) = compose.onNodeWithText(text).performScrollTo().performClick()

    @Test fun settingsFileParts() {
        val asked = mutableListOf<Pair<String, Boolean>>()
        val rows = Sample(listOf("security_id", "session_date", "symbol"), listOf(listOf("s1", "2026-10-28", "QWZA"), listOf("s2", "2026-10-28", "—")))
        part { FileParts(filesSample(), spxFresh, false, PartPresses(sample = { t, kept, done -> asked += t to kept; done(if (kept) Result.success(rows) else Result.failure(IllegalStateException("the file is locked"))) })) }
        press("▸ prices.duckdb")
        compose.onNodeWithText("s1  |  s2").assertDoesNotExist()
        press("▸ price_bar_daily")
        compose.onNodeWithText("QWZA  |  —").assertExists()
        press("Refresh the example rows")
        compose.onNodeWithText("the file is locked").assertExists()
        compose.onNodeWithText("QWZA  |  —").assertExists()
        org.junit.Assert.assertEquals(listOf("price_bar_daily" to true, "price_bar_daily" to false), asked)
        compose.onNodeWithText("Served files").performScrollTo()
        capture()
    }

    @Test fun settingsControlParts() {
        val pressed = mutableListOf<Pair<String, Boolean>>()
        var reads = 0
        part {
            ControlParts(controlSample(), spxFresh, false, PartPresses(
                filter = { name, on, done -> pressed += name to on; done(if (on) "the ops store is busy" else null) },
                recount = { status, done -> status("running"); done(JobEnd(true, null)) },
                login = { done -> done(Result.failure(IllegalStateException("no login address is set"))) },
                reread = { reads++ },
            ))
        }
        press("on")
        press("Recount folders")
        press("Log in")
        compose.onNodeWithText("Counted.").assertExists()
        compose.onNodeWithText("no login address is set").assertExists()
        compose.onNodeWithText("not known").assertExists()
        org.junit.Assert.assertEquals(listOf("stock-filter-asymmetric_growth" to false), pressed)
        org.junit.Assert.assertEquals(2, reads)
        compose.onAllNodesWithText("off")[1].performClick()
        compose.onNodeWithText("the ops store is busy").assertExists()
        press("▸ prices.duckdb")
        compose.onNodeWithText("Some queries failed").performScrollTo()
        capture()
    }

    /** #3290: a kind whose check beats its first source stands open; the others open on a tap. */
    @Test fun settingsSourceTest() {
        fun source(name: String, role: String, has: Int?, of: Int?, share: Double?, closest: Boolean = false, note: String? = null) =
            SourceRow(name, role, "Daily", note, has, of, share, reference = share == null && note == null, closest = closest)
        part {
            SourceKinds(listOf(
                SourceKind("earnings_calendar", "Earnings calendar", "same day as the 8-K", "earnings releases", "differ", 40.0, 60, "2026-12-28", null,
                    listOf("Source C is right more often than Source A, the first source."),
                    listOf("Source E"), listOf(source("Source A", "first", 36, 60, 40.0), source("Source B", "fills", 48, 60, 55.0), source("Source C", "check", 42, 60, 60.0, closest = true))),
                SourceKind("eps_estimates", "EPS estimates", "within 1 cent", "same quarters", "one feed", 98.0, 3000, "2026-12-28", null,
                    listOf("Source D gives the same number as Source B: one feed, so this is no check."),
                    listOf("Source E", "Source F"), listOf(source("Source B", "first", 4000, 5000, null), source("Source D", "fills", 4900, 5000, 98.0), source("Source G", "check", null, null, null, note = "no day in common yet"))),
                SourceKind("option_chain", "Option chain", "same open interest", "contracts", "not tested", null, null, null, "never run", emptyList(),
                    emptyList(), listOf(source("Source H", "first", null, null, null), source("Source J", "first", null, null, null))),
            ))
        }
        compose.onNodeWithText("Source C is right more often than Source A, the first source.").assertExists()
        compose.onNodeWithText("no day in common yet").assertDoesNotExist()
        press("▸ EPS estimates")
        compose.onNodeWithText("no day in common yet").assertExists()
        compose.onNodeWithText("Source test").performScrollTo()
        capture()
    }

    @Test fun settingsOldNumbers() {
        val built = Instant.parse("2026-10-30T17:31:00Z").toEpochMilli()
        var reads = 0
        part { ReadLine(PartAge(built, false, "OSError: locked"), built + 61 * 60_000L, FETCH_HELP) { reads++ } }
        press("▸ What am I looking at?")
        compose.onNodeWithText("Stale: these numbers are from 18:31").assertExists()
        press("Refresh")
        org.junit.Assert.assertEquals(1, reads)
        capture()
    }

    /** #3069: a copy stored during a rebuild, opened the next day without a connection. */
    @Test fun settingsStoredNumbers() {
        val built = Instant.parse("2026-10-30T17:31:00Z").toEpochMilli()
        val nextDay = built + 24 * 60 * 60_000L
        part { ReadLine(PartAge(built, true, null).seenIn(Snapshot(ByteArray(0), built, Problem.TailnetOff, checked = true)), nextDay, FETCH_HELP) {} }
        capture()
        compose.onNodeWithText("Stale: these numbers are from 30 Oct 18:31").assertExists()
        compose.onNodeWithText("Refresh").assertExists()
        compose.onNodeWithText("Read 30 Oct 18:31 (Amsterdam)", substring = true).assertExists()
    }

    /** #3217: a run that met many proxies that were down keeps its dataset's name and a short note. */
    @Test fun settingsBuildQueue() {
        val keys = (2..13).joinToString("; ") { "alphavantage-$it: its proxy http://127.0.0.1:${8887 + it} is down, the key is not used today" }
        val queue = parseQueue("""{"active":[{"id":"9","dataset":"prices","status":"running"},{"id":"10","dataset":"fund_estimates","status":"queued"}],"finished":[
            {"id":"8","dataset":"fund_transcripts","status":"skipped","note":"$keys; nothing left to ask"},
            {"id":"7","dataset":"sec_forms","status":"done","note":"3 new files"},
            {"id":"6","dataset":"corporate_actions","status":"failed","note":"HTTP 500 from the source"},
            {"id":"5","dataset":"listings","status":"done"}]}""".toByteArray())!!
        part { BuildQueueRows(queue) }
        capture()
        compose.onNodeWithText("fund_transcripts").assertWidthIsAtLeast(120.dp)
        compose.onNodeWithText("skipped").assertExists()
        compose.onNodeWithText("queued · 2nd in line").assertExists()
        compose.onNodeWithText("alphavantage-3", substring = true).assertDoesNotExist()
    }

    /** #3218: the days stand under the count, and a long value is not cut off. */
    @Test fun settingsLookupAnswer() {
        val failed = "could not read — the file is being replaced by the builder, try again in a minute"
        part {
            LookupAnswer(Lookup("QWZA", "Quartz Works", "0000000001", null, null, null, null, "Industrials", null, null, listOf(
                LookupFile("duckdb", "prices", "Prices", listOf(
                    LookupTable("price_bar_daily", 12431, "1999-12-17", "2026-12-24", null),
                    LookupTable("corporate_action", 6, "2026-12-17", "2026-12-24", null, "days of the notice, not of the split"),
                    LookupTable("listing", 1, null, null, null),
                    LookupTable("quote_daily", null, null, null, failed.substringAfter("— ")),
                ), null, null),
                LookupFile("duckdb", "options", "Options", emptyList(), 4, null),
            ), emptyList()))
        }
        capture()
        compose.onNodeWithText(failed).assertHeightIsAtLeast(30.dp)
        compose.onNodeWithText("12431 rows").assertExists()
        compose.onNodeWithText("17 Dec 1999 → 24 Dec 2026").assertExists()
        compose.onNodeWithText("17 Dec 2026 → 24 Dec 2026 · days of the notice, not of the split").assertExists()
        compose.onNodeWithText("no date kept").assertExists()
    }

    /** #3244: a long name breaks after its underscore or its slash, and is never cut. */
    @Test fun settingsLongNames() {
        val run = RunRow("r1", "", "fetch", "alphavantage/earnings_transcripts", null, "nightly", "done", 1_798_400_000.0, null, 84.2, null, null, emptyList(), null, null)
        part {
            KVLine("etf_holdings_nport_history", "48213 rows", "2019-09-30 → 2026-09-30")
            RunItem(run, open = false) {}
            RunItem(run.copy(runId = "r2", dataset = "alphavantage/earnings_calls", status = "failed"), open = true) {}
        }
        capture()
        compose.onNodeWithText("alphavantage/\u200Bearnings_\u200Btranscripts").assertExists()
    }

    /** #3069: names are offered again after a lookup, also after one that found nothing. */
    @Test fun aSecondLookupByNameIsOfferedItsNames() {
        val looked = mutableListOf<String?>()
        part { LookupForm(listOf(TickerName("ALDR", "Alder Systems"), TickerName("BRIO", "Brio Foods"))) { ticker, _ -> looked += ticker } }
        fun type(text: String) = compose.onNode(hasSetTextAction()).performTextReplacement(text)
        type("Alder")
        compose.onNodeWithText("Alder Systems").performClick()
        press("Look up")   // the list closed on the pick; the press asks for the picked name again
        type("Brio")
        compose.onNodeWithText("Brio Foods").performClick()
        type("ZZZZ")
        press("Look up")
        type("Alder")
        compose.onNodeWithText("Alder Systems").assertExists()
        assertEquals(listOf<String?>("ALDR", "ALDR", "BRIO", "ZZZZ"), looked)
    }

    /** #3048: the last month is the one that is not over; the mark on January opens its days. */
    @Test fun settingsCalendarMonths() {
        val opened = mutableListOf<Level>()
        part { CalendarGrid(barsCalendar, "2026-12-27", Level.Months(2026), CalRange(null, null, null), Applied(emptyMap(), emptyList(), emptyList()), 0, {}) { opened += it } }
        compose.onAllNodesWithText("▸")[0].performClick()
        assertEquals(listOf<Level>(Level.Days(2026, 0)), opened)
        capture()
    }

    @Test fun settingsCalendarDays() {
        part { CalendarGrid(barsCalendar, "2026-12-27", Level.Days(2026, 2), CalRange(null, null, null), Applied(emptyMap(), emptyList(), emptyList()), 0, {}, {}) }
        capture()
        compose.onNodeWithText("31").assertExists()
    }

    private val barsCalendar = CalendarInfo("alpaca/bars", "Alpaca", "from 2016", "2016-01-04", null, listOf("2026-03-12", "2026-12-25"), false, null, 1, null, null, emptyList())

    @Test fun boardBarOpensTheBoardsOfAMainMenu() {
        val shown = androidx.compose.runtime.mutableStateOf("module_welcome")
        shot { RcBottomBar(BAR_GROUPS, shown.value, { shown.value = it }) }
        compose.onNodeWithText("Home").assertIsSelected().assertHeightIsEqualTo(56.dp)
        compose.onNodeWithText("News").assertDoesNotExist()
        compose.onNodeWithText("Market").performClick()
        assertEquals("module_welcome", shown.value)   // the main menu itself opens no board
        compose.onNodeWithText("News").assertIsDisplayed()
        compose.onNodeWithText("VIX").performClick()
        assertEquals("module_vix", shown.value)
        compose.onNodeWithText("Market").assertIsSelected()
        compose.onNodeWithText("News").assertDoesNotExist()
    }

    /** The taps go to the root, so that the open menu's own window lets the next one through is seen only on a phone. */
    @Test fun boardBarHasOneMenuOpenAndClosesIt() {
        val menu = BarMenu()
        var pressed = 0
        var back: OnBackPressedDispatcher? = null
        shot {
            back = LocalOnBackPressedDispatcherOwner.current?.onBackPressedDispatcher
            Column(Modifier.fillMaxSize()) {
                Box(Modifier.weight(1f).fillMaxSize().clickable { pressed++ }) { androidx.compose.material3.Text("the page") }
                RcBottomBar(BAR_GROUPS, "module_welcome", {}, menu = menu)
            }
            RcBarScrim(menu)
        }
        compose.onNodeWithText("Market").performTouchInput { click() }
        compose.onNodeWithText("News").assertIsDisplayed()
        compose.onNodeWithText("Screeners").performTouchInput { click() }
        compose.onNodeWithText("News").assertDoesNotExist()
        compose.onNodeWithText("LEAPS").assertIsDisplayed()
        compose.onNodeWithText("Screeners").performTouchInput { click() }   // the same one closes
        compose.onNodeWithText("LEAPS").assertDoesNotExist()
        compose.onNodeWithText("System").performTouchInput { click() }
        compose.onNodeWithText("the page").performTouchInput { click() }    // the page is not pressed through an open menu
        compose.onNodeWithText("Settings").assertDoesNotExist()
        assertEquals(0, pressed)
        compose.onNodeWithText("Links").performTouchInput { click() }
        compose.onNodeWithText("the page").performTouchInput { swipeUp() }  // nor is it scrolled
        compose.onNodeWithText("Relatedness").assertDoesNotExist()
        assertEquals(0, pressed)
        compose.onNodeWithText("System").performTouchInput { click() }
        compose.onNodeWithText("Settings").assertIsDisplayed()
        compose.runOnUiThread { back!!.onBackPressed() }
        compose.onNodeWithText("Settings").assertDoesNotExist()
    }

    /** #3277: a saved backup, one just picked, a job that takes none; then Save, which the server answers with the question about a paid backup. */
    @Test fun llmBackupPicked() {
        llmBackup { path, _, _ -> throw AssertionError("nothing is saved before Save: $path") }
        capture()
    }

    @OptIn(ExperimentalRoborazziApi::class)
    @Test fun llmBackupPaidAsk() {
        val sent = ArrayList<String>()
        llmBackup { _, body, done ->
            sent += body
            done(Result.success(400 to """{"ok":false,"errors":["${com.revenuechaser.v2.repo.LLM_CONFIRM_PREFIX}: SEC reads"],"paid":"SEC reads · earnings.call may use DeepSeek API (paid, off-peak) (deepseek-v4-flash) when its main model is busy or fails. Estimate: about ${'$'}28 to read every company's newest call once. Every paid writer together stops at the ${'$'}25 day cap. The DeepSeek API runs off-peak only; Claude runs at any hour. While a paid backup may not run, the job waits for its main model."}"""))
        }
        compose.onNodeWithText("Save").performScrollTo().performClick()
        compose.waitForIdle()
        compose.onNodeWithText("Use a paid backup?").assertIsDisplayed()
        assertEquals(1, sent.size)
        captureScreenRoboImage()   // the question is a window of its own
    }

    private fun llmBackup(press: com.revenuechaser.v2.ui.settings.LlmPress) {
        val writers = """[{"provider":"evren","label":"EVREN (no fee)","models":["evren-deepseek-v4.1-flash","evren-deepseek-v4.1-flash-nothink"],"paid":false,"available":true,"missing":null,"selectable":true},
            {"provider":"deepseek","label":"DeepSeek API (paid, off-peak)","models":["deepseek-v4-flash","deepseek-v4-flash-think","deepseek-v4-flash-nothink"],"paid":true,"available":true,"missing":null,"selectable":true}]"""
        fun job(key: String, label: String, backup: String, model: String, none: String = "") =
            """{"job":"$key","label":"$label","where":"sample","provider":"evren","model":"evren-deepseek-v4.1-flash-nothink","paid":false,"writer_key":"${key}_W","model_key":"${key}_M","writers":$writers,
                "backup_provider":"$backup","backup_model":"$model","backup_writers":["evren","deepseek"],"backup_writer_key":${if (none.isEmpty()) "\"${key}_BW\"" else "null"},"backup_model_key":${if (none.isEmpty()) "\"${key}_BM\"" else "null"},"no_backup":"$none"}"""
        val body = """{"ok":true,"paid":["deepseek"],"jobs":[${job("NEWS", "News · headline sentiment", "deepseek", "deepseek-v4-flash-nothink")},
            ${job("CALL", "SEC reads · earnings.call", "none", "none")},${job("HARD", "SEC reads · earnings.hard", "none", "none", "shown for this model only")}]}""".toByteArray()
        val vm = RcViewModel(RuntimeEnvironment.getApplication())
        vm.settings.llm.snapshot.value = Snapshot(body, now, checked = true)
        vm.settings.llm.parsed.value = com.revenuechaser.v2.repo.parseLlmWriters(body)
        shot { com.revenuechaser.v2.ui.settings.LlmSection(vm, press) {} }
        compose.waitForIdle()
        compose.onNodeWithText("None").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("DeepSeek API (paid, off-peak)").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("1 job moved, not saved").assertExists()
    }

    @OptIn(ExperimentalRoborazziApi::class)
    @Test fun boardBarMenu() {
        shot { PreviewFrame() }
        compose.onNodeWithText("Market").performClick()
        compose.waitForIdle()
        captureScreenRoboImage()   // the menu is a window of its own
    }

    @Config(qualifiers = "w360dp-h806dp-xxhdpi")
    @Test fun boardBarNarrowAndLarge() {
        RuntimeEnvironment.setFontScale(1.3f)
        shot { RcBottomBar(BAR_GROUPS, "module_welcome", {}) }
        compose.onNodeWithText("System").performScrollTo().assertIsDisplayed().performClick()
        compose.onNodeWithText("Settings").assertIsDisplayed()
    }

    @Test fun jobStrip() {
        val cancelled = mutableListOf<String>()
        val t = Instant.parse("2026-12-24T09:02:05Z").toEpochMilli()
        shot {
            Column {
                JobStrip(listOf(job("q", "queued"), job("a", "running", phase = "scoring")), JobSaid(false, "News: run failed: the store is locked"), JobSaid(true, "Last timed run: 24 Dec, 12:33 · did not run: no bars for today"), { t }, { cancelled += it.id }, {})
                RcStatusLine("Door · checked 4 s ago · Data: 23 Dec · Last run: 24 Dec, 03:12")
                RcBottomBar(BAR_GROUPS, "module_leaps", {}, jobs = listOf(job("a", "running")))
            }
        }
        compose.onNodeWithText("Running LEAPS · scoring · 2m 5s · +1 more").assertExists()
        compose.onNodeWithContentDescription("running…").assertExists()
        capture()
        compose.onNodeWithText("Cancel").performClick()
        compose.onNodeWithText("Cancel this running job?").assertExists()
        org.junit.Assert.assertEquals(emptyList<String>(), cancelled)
        compose.onNodeWithText("Cancel the job").performClick()
        org.junit.Assert.assertEquals(listOf("a"), cancelled)
    }

    private fun alerts(view: AlertsView, canShow: Boolean = true, saving: Boolean = false, ui: AlertsUiState = AlertsUiState(), names: List<FilterRow> = emptyList()) =
        shot { AlertsScreen(view, names, canShow, saving, ALERTS_NOW, ui) }

    @Test fun alertsArmedAndFired() {
        alerts(AlertsView(ALERTS_KEPT, watch = ALERTS_WATCH, readAtMs = ALERTS_NOW - 4_000))
        compose.onNodeWithText("2 of 3 alerts watched live until 22:00, 1 not.").assertExists()
        compose.onNodeWithContentDescription("Delete AAA at or above 150.00").assertExists()
        // Not the time of the price: a bid, an ask or the volume moves it too (#3071).
        compose.onAllNodesWithText("last quote", substring = true).onFirst().assertExists()
        capture()
    }

    /** The longest names with the state, count and buttons they have live; "Financials" read "F..." on the phone (31 Dec 2026). */
    @Test fun toolbarsKeepTheirNames() {
        val bars = listOf(
            Triple("Implied Probability", "as of 30 Dec", 512), Triple("Credit Report", "report of 18 Dec", 118), Triple("SPX Gamma", "as of 30 Dec", 204),
            Triple("Financials", "as of 30 Dec", 5423), Triple("News", "Economic calendar and headlines", 236), Triple("Sector Rotation", "30 Dec", 64), Triple("Asymmetric Growth", "Refreshing", null),
        )
        val views = ViewsUi(emptyMap(), null, "Default", false, "", emptyList(), null, null, {}, {}, {}, {}, {}, {}, {}, {}, {})
        shot { Column { bars.forEach { (name, state, count) -> RcScreenToolbar(name, state, count, "Refreshing…", {}, views) } } }
        bars.forEach { (name) ->
            val drawn = mutableListOf<androidx.compose.ui.text.TextLayoutResult>()
            compose.onNodeWithText(name).fetchSemanticsNode().config[androidx.compose.ui.semantics.SemanticsActions.GetTextLayoutResult].action!!(drawn)
            assertTrue("$name is whole", !drawn.single().isLineEllipsized(0))
        }
        capture()
    }

    /** The app's own frame round the longest figures a real alert has: a far price, a five-letter ticker, a price in the hundred thousands. */
    @Test fun alertsLongFigures() {
        val armed = listOf(
            PriceAlert("l1", "NVDA", true, 9999.0, "test", true, null),
            PriceAlert("l2", "BRK-A", false, 700_000.0, "buy back below the August low, half the size", true, null),
            PriceAlert("l3", "GOOGL", true, 312.125, "", true, null),
        )
        val quotes = mapOf("NVDA" to 134.7604, "BRK-A" to 748_212.5, "GOOGL" to 298.0301).mapValues { AlertQuote(it.value, ALERTS_WATCH.at) }
        val kept = ALERTS_KEPT.copy(alerts = armed)
        shot {
            Column {
                RcTopBar(LocalRc.current.pos, "Dark", {}, {}, {})
                RcScreenToolbar("Alerts", "armed", 3, "Refresh", {})
                Box(Modifier.weight(1f)) { AlertsScreen(AlertsView(kept, watch = ALERTS_WATCH.copy(tickers = armed.map { it.ticker }, quotes = quotes, notLive = emptyMap()), readAtMs = ALERTS_NOW), emptyList(), true, false, ALERTS_NOW) }
                RcStatusLine("Door · checked just now")
                RcBottomBar(BAR_GROUPS, "module_welcome", {})
            }
        }
        // The owner's phone, 31 Dec 2026: "NVD/A" on two lines, and Refresh short of the page's edge.
        assertTrue("the ticker stands on one line", compose.onNodeWithText("NVDA").getUnclippedBoundsInRoot().run { bottom - top } < 28.dp)
        assertEquals("Refresh ends where the page does", 411f - 12f, compose.onNodeWithText("Refresh").getUnclippedBoundsInRoot().right.value, 1f)
        capture()
    }

    @Test fun alertsOnABoard() {
        val ui = AlertsUiState().apply { board = "module_asymmetric_growth"; cond = "points"; points = "7"; boardTicker = "EEE" }
        val sent = mutableListOf<String>()
        shot { AlertsScreen(AlertsView(ALERTS_KEPT.copy(alerts = emptyList(), fired = emptyList()), watch = ALERTS_WATCH), emptyList(), true, false, ALERTS_NOW, ui, asks = AlertsAsks(press = { path, body, _ -> sent += "$path $body" })) }
        capture()
        compose.onNodeWithText("Set board alert").performScrollTo().performClick()
        org.junit.Assert.assertEquals(listOf("""save {"board":"module_asymmetric_growth","cond":"points","ticker":"EEE","level":7,"note":""}"""), sent)
    }

    @Test fun alertsNotWatchedAndNotificationsOff() {
        alerts(AlertsView(ALERTS_KEPT.copy(fired = emptyList()), watchWhy = "no live lane", readAtMs = ALERTS_NOW, note = "Not done: NOPE is not a ticker we hold prices for."), canShow = false)
        compose.onNodeWithText("Turn on").assertExists()
        capture()
    }

    /** The choices for Mute are in alertsArmedAndFired. */
    @Test fun alertsMuted() {
        val pressed = mutableListOf<Any?>()
        shot { AlertsScreen(AlertsView(ALERTS_KEPT, watch = ALERTS_WATCH, readAtMs = ALERTS_NOW), emptyList(), true, false, ALERTS_NOW, mutedUntil = ALERTS_NOW + 3_600_000, onMute = { pressed += it }) }
        capture()
        compose.onNodeWithContentDescription("Unmute price alerts").performScrollTo().performClick()
        assertEquals(listOf<Any?>(null), pressed)
    }

    @Test fun alertsPricesTurnedOff() {
        shot { AlertsScreen(AlertsView(ALERTS_KEPT, watch = ALERTS_WATCH, readAtMs = ALERTS_NOW), emptyList(), true, false, ALERTS_NOW, priceOff = true) }
        compose.onNodeWithText("Mute price alerts").assertDoesNotExist()
        capture()
    }

    @Test fun alertsTyping() {
        val ui = AlertsUiState().apply { ticker = "NV"; price = "150" }
        alerts(AlertsView(ALERTS_KEPT.copy(alerts = emptyList(), fired = emptyList()), watch = ALERTS_WATCH), saving = true, ui = ui, names = listOf(FilterRow("NVDA", "NVIDIA Corporation"), FilterRow("NVO", "Novo Nordisk")))
        compose.onNodeWithText("NV").performClick()
        capture()
        compose.onNodeWithText("NVDA").performClick()
        org.junit.Assert.assertEquals("NVDA", ui.ticker)
    }
}
