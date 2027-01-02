package com.revenuechaser.v2.ui

import androidx.compose.foundation.layout.size
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.revenuechaser.v2.alerts.ALERTS_SCREEN

/** One board the frame can show: its wire key, label, v1 nav icon path (24x24) and whether v2 draws it itself. */
data class BoardRef(val key: String, val name: String, val icon: String, val native: Boolean)

/** v1's nav icon paths (app/dashboard.py `NAV_ICONS`), plus the live sparkline the v1 nav has no entry for. */
private const val ICON_WELCOME = "M3 11l9-8 9 8M5 10v10h14V10"
private const val ICON_WATCHLISTS = "M6 4h12v16l-6-4-6 4zM9 9h6"
/** v2's own, the web's briefcase: v1 has no Portfolio tab. */
private const val ICON_PORTFOLIO = "M3 8h18v12H3zM9 8V5h6v3M3 13h18M12 12v2"
private const val ICON_FUNDAMENTALS = "M6 3h9l4 4v14H6zM9 12h7M9 16h7M9 8h3"
private const val ICON_ROTATION = "M20 12a8 8 0 0 1-14 5M4 12a8 8 0 0 1 14-5M18 3v4h-4M6 21v-4h4"
private const val ICON_SWING = "M3 14l4-6 4 8 4-10 4 6 2-2"
private const val ICON_ASYMMETRIC = "M3 17l6-6 4 4 8-8M15 7h6v6"
private const val ICON_COMOVEMENT = "M3 16l5-5 4 3 9-8M3 20l5-4 4 2 9-6"
private const val ICON_SEC_13F = "M3 21h18M5 21V9l7-5 7 5v12M9 21v-6h6v6"
private const val ICON_NEWS = "M4 5h13v14H6a2 2 0 0 1-2-2zM17 9h3v8a2 2 0 0 1-2 2M8 9h5M8 13h5"
private const val ICON_OIPD = "M3 19h18M4 18c3 0 4-12 8-12s5 12 8 12"
private const val ICON_FINANCIALS = "M5 20V10M10 20V4M15 20v-8M20 20v-5"
private const val ICON_CREDIT = "M6 3h9l4 4v14H6zM9 10h7M9 14h7M9 18h4"
private const val ICON_SPX_GAMMA = "M3 12c3-6 6-6 9 0s6 6 9 0"
private const val ICON_EARNINGS = "M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0M8 12a4 4 0 1 0 8 0a4 4 0 1 0-8 0M12 12l6-6"
/** Not a v1 mark: v1 has no VIX tab, and its wave is SPX Gamma's. */
private const val ICON_VIX = "M3 12h3l3-7 4 14 3-7h5"
/** Nor this one, the web's: a fall, a floor and a rise. */
private const val ICON_LIFECYCLE = "M3 4l6 13h6l6-8M17 9h4v4"
/** Not a v1 mark either: a clock that runs backwards, as on the web. */
private const val ICON_BACKTEST = "M4 12a8 8 0 1 0 3-6.2M4 4v5h5M12 8v4l3 2"
/** The two lists of companies (#3544, #3545), the web's: three sheets on a pile, and a dial. */
private const val ICON_ON_BOARDS = "M12 3l9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5"
private const val ICON_VOLATILITY = "M4 18a9 9 0 1 1 16 0M12 15l4-6M7 18h10"
private const val ICON_LEAPS = "M4 6h16v14H4zM4 10h16M8 3v4M16 3v4"
private const val ICON_RELATEDNESS =
    "M4 6a2 2 0 1 0 4 0a2 2 0 1 0-4 0M16 6a2 2 0 1 0 4 0a2 2 0 1 0-4 0M10 18a2 2 0 1 0 4 0a2 2 0 1 0-4 0M7 8l4 8M17 8l-4 8M8 6h8"
private const val ICON_VALUE_CHAIN = "M10 14l4-4M8 17l-2 2a3 3 0 0 1-4-4l3-3a3 3 0 0 1 4 0M16 7l2-2a3 3 0 0 1 4 4l-3 3a3 3 0 0 1-4 0"
private const val ICON_SETTINGS = "M9 12a3 3 0 1 0 6 0a3 3 0 1 0-6 0M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2"
private const val ICON_LIVE = "M3 12h4l3-8 4 16 3-8h4"
/** A bell; v1 has no Alerts tab. The web's path. */
private const val ICON_ALERTS = "M6 17V11a6 6 0 0 1 12 0v6l2 2H4zM10 22h4"

/** The Screeners menu's own: a funnel. */
private const val ICON_SCREENERS = "M4 5h16l-6 8v7l-4-2v-5z"

/** Stroke-only v1 icon on a 24x24 viewport; path nodes are remembered per path string. */
@Composable
fun V1Icon(path: String, tint: Color, size: Dp = 16.dp) {
    val nodes = remember(path) { PathParser().parsePathString(path).toNodes() }
    val vector = remember(path, tint, size) {
        ImageVector.Builder(
            name = "v1",
            defaultWidth = size,
            defaultHeight = size,
            viewportWidth = 24f,
            viewportHeight = 24f,
        ).addPath(
            pathData = nodes,
            fill = null,
            stroke = SolidColor(tint),
            strokeLineWidth = 1.6f,
            strokeLineCap = StrokeCap.Round,
            strokeLineJoin = StrokeJoin.Round,
        ).build()
    }
    Icon(vector, contentDescription = null, tint = tint, modifier = Modifier.size(size))
}

/** A page of the pager: one board, or a group that shows the board last opened of it. */
sealed interface Dest {
    val label: String

    data class Single(val board: BoardRef) : Dest {
        override val label: String get() = board.name
    }

    data class Group(override val label: String, val boards: List<BoardRef>) : Dest
}

/** The frame's destinations (avo decision D2: grows as native screens land; Research is not shown yet). */
val DESTS: List<Dest> = listOf(
    Dest.Single(BoardRef("module_welcome", "Welcome", ICON_WELCOME, native = true)),
    Dest.Single(BoardRef("module_watchlists", "Watch lists", ICON_WATCHLISTS, native = true)),
    Dest.Group(
        label = "Screeners",
        boards = listOf(
            BoardRef("module_fundamentals", "Fundamentals", ICON_FUNDAMENTALS, native = true),
            BoardRef("module_swing_potential", "Swing Potential", ICON_SWING, native = true),
            BoardRef("module_asymmetric_growth", "Asymmetric Growth", ICON_ASYMMETRIC, native = true),
            BoardRef("module_lifecycle", "Lifecycle", ICON_LIFECYCLE, native = true),
        ),
    ),
    Dest.Group(
        label = "More",
        boards = listOf(
            BoardRef("module_value_chain", "Value Chain", ICON_VALUE_CHAIN, native = true),
            BoardRef(PF_BOARD, "Portfolio", ICON_PORTFOLIO, native = true),
            BoardRef(ROTATION_BOARD, "Sector Rotation", ICON_ROTATION, native = true),
            BoardRef(CO_BOARD, "Co-movement", ICON_COMOVEMENT, native = true),
            BoardRef(REL_BOARD, "Relatedness", ICON_RELATEDNESS, native = true),
            BoardRef(F13_BOARD, "SEC 13F", ICON_SEC_13F, native = true),
            BoardRef(LEAPS_BOARD, "LEAPS", ICON_LEAPS, native = true),
            BoardRef(ON_BOARDS_BOARD, "On several boards", ICON_ON_BOARDS, native = true),
            BoardRef(VOLATILITY_BOARD, "Volatility", ICON_VOLATILITY, native = true),
            BoardRef(NEWS_BOARD, "News", ICON_NEWS, native = true),
            BoardRef(EARN_BOARD, "Earnings Radar", ICON_EARNINGS, native = true),
            BoardRef(OIPD_BOARD, "Implied Probability", ICON_OIPD, native = true),
            BoardRef(FIN_BOARD, "Financials", ICON_FINANCIALS, native = true),
            BoardRef(CREDIT_BOARD, "Credit Report", ICON_CREDIT, native = true),
            BoardRef(SPX_BOARD, "SPX Gamma", ICON_SPX_GAMMA, native = true),
            BoardRef(VIX_BOARD, "VIX", ICON_VIX, native = true),
            BoardRef(BACKTEST_BOARD, "Backtest", ICON_BACKTEST, native = true),
            BoardRef("live", "Live", ICON_LIVE, native = true),
            BoardRef(ALERTS_SCREEN, "Alerts", ICON_ALERTS, native = true),
            BoardRef("module_settings", "Settings", ICON_SETTINGS, native = true),
        ),
    ),
)

/** One main menu of the bottom bar: a tap on it opens its boards. */
data class BarGroup(val label: String, val icon: String, val boards: List<BoardRef>)

/** The web menu's groups and order (`v2/web/src/components/boards.tsx`; avo's own, 25 Dec 2026); Live has no place there and
 * stands after Portfolio. */
private val BAR_ORDER = listOf(
    Triple("Home", ICON_WELCOME, listOf("module_welcome", "module_watchlists", PF_BOARD, "live", ALERTS_SCREEN)),
    Triple("Market", ICON_NEWS, listOf(NEWS_BOARD, SPX_BOARD, VIX_BOARD, ROTATION_BOARD, CREDIT_BOARD)),
    Triple("Screeners", ICON_SCREENERS, listOf(ON_BOARDS_BOARD, "module_fundamentals", "module_swing_potential", "module_asymmetric_growth", "module_lifecycle", LEAPS_BOARD, VOLATILITY_BOARD)),
    Triple("Company", ICON_FINANCIALS, listOf(FIN_BOARD, EARN_BOARD, OIPD_BOARD, F13_BOARD)),
    Triple("Links", ICON_RELATEDNESS, listOf("module_value_chain", REL_BOARD, CO_BOARD)),
    Triple("System", ICON_SETTINGS, listOf(BACKTEST_BOARD, "module_settings")),
)

private val ALL_BOARDS: List<BoardRef> = DESTS.flatMap { (it as? Dest.Group)?.boards ?: listOf((it as Dest.Single).board) }

/** `module_leaps` is LEAPS; a job that is no board keeps its own name. */
fun boardName(key: String): String = ALL_BOARDS.firstOrNull { it.key == key }?.name ?: key

/** The bottom bar's main menus. A board that [BAR_ORDER] lacks is in none; `NavTest` fails on it. */
val BAR_GROUPS: List<BarGroup> = BAR_ORDER.map { (label, icon, keys) ->
    BarGroup(label, icon, keys.mapNotNull { key -> ALL_BOARDS.firstOrNull { it.key == key } })
}

/** Every board in the bar's order, as the search lists them. */
val BAR_BOARDS: List<BoardRef> = BAR_GROUPS.flatMap { it.boards }

/** The destination that holds the board [key], -1 for none. */
fun destOf(key: String): Int = DESTS.indexOfFirst { d ->
    when (d) {
        is Dest.Single -> d.board.key == key
        is Dest.Group -> d.boards.any { it.key == key }
    }
}
