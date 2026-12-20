package com.revenuechaser.v2

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onRoot
import com.github.takahirom.roborazzi.captureRoboImage
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.repo.parseWatchBoard
import com.revenuechaser.v2.ui.ALL_WIDGETS
import com.revenuechaser.v2.ui.LocalRc
import com.revenuechaser.v2.ui.PanelState
import com.revenuechaser.v2.ui.WelcomeScreen
import com.revenuechaser.v2.ui.parseWidget
import com.revenuechaser.v2.ui.RcTheme
import com.revenuechaser.v2.ui.WatchListScreen
import com.revenuechaser.v2.ui.parseWatchLists
import com.revenuechaser.v2.repo.*
import com.revenuechaser.v2.ui.settings.DatabaseSection
import com.revenuechaser.v2.ui.settings.FetchSection
import com.revenuechaser.v2.ui.settings.LlmSection
import com.revenuechaser.v2.ui.settings.LogsSection
import com.revenuechaser.v2.ui.settings.SettingsScreen
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File
import java.util.Locale
import java.util.TimeZone

/**
 * Shots on real homesrv data (android-apps.md §2: never invented rows). The data is avo's own and this repository is
 * public, so it is not committed: the Dell run points RC_REAL_FIXTURES at a door snapshot on its HDD, and anywhere
 * else (CI) these tests are skipped. shortcut: CI never sees these shots; a scrubbed snapshot would let it.
 */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], qualifiers = "w411dp-h806dp-xxhdpi")
class RealDataShotsTest {
    @get:Rule val compose = createComposeRule()
    private val dir = System.getenv("RC_REAL_FIXTURES")?.let(::File)

    @Before fun setUp() {
        assumeTrue("RC_REAL_FIXTURES not set", dir?.isDirectory == true)
        TimeZone.setDefault(TimeZone.getTimeZone("Europe/Amsterdam"))
        Locale.setDefault(Locale.US)
    }

    private fun bytes(name: String) = File(dir, name).readBytes()
    private val now get() = File(dir, "watchlists.json").lastModified()

    private fun shot(name: String, screen: @Composable () -> Unit) {
        compose.setContent {
            RcTheme("light") { Box(Modifier.fillMaxSize().background(LocalRc.current.bg)) { screen() } }
        }
        compose.waitForIdle()
        compose.onRoot().captureRoboImage("build/outputs/roborazzi/real-$name.png")
    }

    /** Welcome from the door's real parts, as saved: `welcome.<part>.json` for module_welcome, `<board>.<part>.json` else. */
    @Test fun realWelcome() = welcome("welcome")

    private fun welcome(name: String) {
        val panels = ALL_WIDGETS.map { w ->
            val f = File(dir, if (w.board == "module_welcome") "welcome.${w.part}.json" else "${w.board}.${w.part}.json")
            val p = if (f.isFile) parseWidget(w.part, w.select, f.readBytes()) else null
            w to PanelState(p?.body, Snapshot(if (f.isFile) f.readBytes() else null, now, checked = true), p?.asof, p?.runId)
        }
        shot(name) { WelcomeScreen(panels, now) }
    }

    /** The whole Welcome list in one picture for review: a tall window, so the lazy list composes every panel. */
    @Test fun realWelcomeWhole() {
        org.robolectric.RuntimeEnvironment.setQualifiers("+w411dp-h5200dp")
        welcome("welcome-whole")
    }

    @Test fun realWatchLists() {
        val boardFile = dir!!.listFiles { f -> f.name.startsWith("board-") }!!.first()
        val body = boardFile.readBytes()
        val board = parseWatchBoard(body)
        val lists = parseWatchLists(bytes("watchlists.json"))
        shot("watchlists") {
            WatchListScreen(
                Snapshot(body, now, checked = true), board, null, null, lists, now, false, board?.payload?.tab ?: "price",
                {}, {}, {}, {}, { _, _, _, _ -> }, { _, _ -> }, { _, _ -> }, { _, _, _, _ -> }, { _, _ -> },
            )
        }
    }

    /** Settings on real door reads (`settings.<route>.json`): the lanes are filled as a finished read would fill them. */
    private fun settingsVm(): RcViewModel {
        val vm = RcViewModel(org.robolectric.RuntimeEnvironment.getApplication())
        fun <T> fill(lane: Lane<T>, file: String, parse: (ByteArray) -> T?) {
            val f = File(dir, "settings.$file.json")
            if (!f.isFile) return
            lane.snapshot.value = Snapshot(f.readBytes(), now, checked = true)
            lane.parsed.value = parse(f.readBytes())
        }
        val s = vm.settings
        fill(s.flow, "api_settings_flow", ::parseFlow)
        fill(s.needs, "api_settings_needs", ::parseNeeds)
        fill(s.boardInputs, "api_settings_board-inputs", ::parseBoardInputs)
        fill(s.fetch, "api_settings_fetch-extras", ::parseFetchExtras)
        fill(s.tickers, "api_settings_tickers", ::parseTickers)
        fill(s.llm, "api_settings_llm-writers", ::parseLlmWriters)
        fill(s.jobs, "api_jobs", ::parseJobs)
        fill(s.queue, "api_build_queue", ::parseQueue)
        fill(s.buildState, "api_build_state", ::parseBuildState)
        fill(s.datasets, "api_build_datasets", ::parseDatasets)
        fill(s.automations, "api_automations", ::parseAutomations)
        fill(s.logs, "api_logs", ::parseLogs)
        fill(s.runs, "api_runs", ::parseRuns)
        return vm
    }

    private fun tall() = org.robolectric.RuntimeEnvironment.setQualifiers("+w411dp-h3600dp")

    @Test fun realSettings() { val vm = settingsVm(); shot("settings") { SettingsScreen(vm, "light", {}, {}, now) } }
    @Test fun realSettingsFetch() { tall(); val vm = settingsVm(); shot("settings-fetch") { FetchSection(vm, now) } }
    @Test fun realSettingsDatabase() { tall(); val vm = settingsVm(); shot("settings-database") { DatabaseSection(vm, now) } }
    @Test fun realSettingsLogs() { val vm = settingsVm(); shot("settings-logs") { LogsSection(vm) } }
    @Test fun realSettingsLlm() { tall(); val vm = settingsVm(); shot("settings-llm") { LlmSection(vm) {} } }

    /** Fundamentals on the real envelope and its `fund-head` part, with the watch lists for the on-list mark. */
    @Test fun realFundamentals() {
        val body = bytes("board.module_fundamentals.json")
        val board = com.revenuechaser.v2.ui.parseScreener(body, now)
        val head = com.revenuechaser.v2.ui.parsePart(bytes("board.module_fundamentals.fund-head.json"))
        val lists = parseWatchLists(bytes("watchlists.json")).orEmpty()
        shot("fundamentals") {
            com.revenuechaser.v2.ui.BoardScreen(
                "module_fundamentals", Snapshot(body, now, checked = true), board, head, null, now, false, {},
                lists = lists,
            )
        }
    }

    /** Value Chain on the real envelope, `vc-head` and the default focal company's graph part (saved as `vc.part_<key>.json`). */
    @Test fun realValueChain() {
        tallVc()
        val body = bytes("vc.boards_module_value_chain.json")
        val data = parseVcData(body)
        val head = parseVcHead(bytes("vc.boards_module_value_chain_part_vc-head.json"))
        shot("valuechain") {
            com.revenuechaser.v2.ui.ValueChainScreen(Snapshot(body, now, checked = true), data, head, now) { path, parse, done ->
                val f = File(dir, "vc.part_" + path.substringAfterLast('/') + ".json")
                done(runCatching { if (f.isFile) parse(200, f.readText()) else parse(404, "") })
            }
        }
    }

    private fun tallVc() = org.robolectric.RuntimeEnvironment.setQualifiers("+w411dp-h2400dp")

    /** Live on the real watch lists; no quote stream in a test, so it shows the connecting line and empty cells. */
    @Test fun realLive() {
        val lists = parseWatchLists(bytes("watchlists.json"))
        shot("live") { com.revenuechaser.v2.ui.LiveScreen(lists, null, now) {} }
    }
}
