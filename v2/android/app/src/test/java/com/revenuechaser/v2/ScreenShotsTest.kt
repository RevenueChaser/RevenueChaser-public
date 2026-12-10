package com.revenuechaser.v2

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import com.github.takahirom.roborazzi.captureRoboImage
import com.revenuechaser.v2.repo.Problem
import com.revenuechaser.v2.repo.Snapshot
import com.revenuechaser.v2.ui.BoardScreen
import com.revenuechaser.v2.ui.DetailSheet
import com.revenuechaser.v2.ui.LocalRc
import com.revenuechaser.v2.ui.RcTheme
import com.revenuechaser.v2.ui.obj
import com.revenuechaser.v2.ui.parsePart
import com.revenuechaser.v2.ui.parseScreener
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.time.Instant
import java.util.Locale
import java.util.TimeZone

/**
 * The Fundamentals screener at avo's phone width (411 x 806 dp, contract §5.2), light theme only, on the invented
 * fixtures in `fixtures/` (plan step 7, F11). CI records them as the `android-screenshots` artifact: the list, the
 * detail sheet, the Turnaround tab with its pool, and the states. Not yet: the filter sheet (the phone has no filters).
 */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], qualifiers = "w411dp-h806dp-xxhdpi")
class ScreenShotsTest {
    @get:Rule val compose = createComposeRule()

    private val now = Instant.parse("2026-12-10T09:00:00Z").toEpochMilli()
    private val body = fixture("fundamentals.json")
    private val board = parseScreener(body, now)!!
    private val head = parsePart(fixture("fund-head.json"))
    private val countries = parsePart(fixture("fund-countries.json"))

    @Before
    fun fixClock() {
        TimeZone.setDefault(TimeZone.getTimeZone("Europe/Amsterdam"))
        Locale.setDefault(Locale.US)
    }

    private fun shot(screen: @Composable () -> Unit) {
        compose.setContent {
            RcTheme("light") { Box(Modifier.fillMaxSize().background(LocalRc.current.bg)) { screen() } }
        }
    }

    private fun capture() {
        compose.waitForIdle()
        compose.onRoot().captureRoboImage()
    }

    @Test fun fundamentalsList() {
        shot { BoardScreen("module_fundamentals", Snapshot(body, null), board, head, countries, now, false, {}) }
        capture()
    }

    @Test fun fundamentalsDetailSheet() {
        val row = board.tabs[0].rows[0]
        shot {
            Box(Modifier.fillMaxSize().background(LocalRc.current.card)) {
                DetailSheet(row, countries?.obj("tickers")?.obj(row.id), now)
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

    @Test fun fundamentalsLoading() {
        shot { BoardScreen("module_fundamentals", null, null, null, null, now, false, {}) }
        capture()
    }

    @Test fun fundamentalsDidNotLoad() {
        shot { BoardScreen("module_fundamentals", Snapshot(null, null, Problem.TailnetOff, "UnknownHostException"), null, null, null, now, false, {}) }
        capture()
    }

    @Test fun fundamentalsStaleCopy() {
        shot { BoardScreen("module_fundamentals", Snapshot(body, null, Problem.ServerDown, "HTTP 502"), board, head, countries, now, false, {}) }
        capture()
    }
}
