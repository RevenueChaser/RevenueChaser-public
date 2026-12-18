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
}
