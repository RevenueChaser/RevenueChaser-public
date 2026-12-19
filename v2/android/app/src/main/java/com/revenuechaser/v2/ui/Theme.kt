package com.revenuechaser.v2.ui

import android.content.Context
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ProvideTextStyle
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.R
import com.revenuechaser.v2.contract.RcColors
import com.revenuechaser.v2.contract.RcDarkColors
import com.revenuechaser.v2.contract.RcLightColors

val LocalRc = staticCompositionLocalOf { RcDarkColors }

/** Inter, self-hosted from res/font/ (SIL OFL 1.1; contract §3). */
val Inter = FontFamily(
    Font(R.font.inter_regular, FontWeight.Normal),
    Font(R.font.inter_medium, FontWeight.Medium),
    Font(R.font.inter_semibold, FontWeight.SemiBold),
    Font(R.font.inter_bold, FontWeight.Bold),
)

/** The web's `rc-theme` (contract §2): no value is dark, the default; `light` and `auto` are stored. */
object ThemePref {
    private const val KEY = "rc-theme"
    fun get(context: Context): String? = context.getSharedPreferences("rc", Context.MODE_PRIVATE).getString(KEY, null)
    fun set(context: Context, value: String?) {
        context.getSharedPreferences("rc", Context.MODE_PRIVATE).edit().apply {
            if (value == null || value == "dark") remove(KEY) else putString(KEY, value)
        }.apply()
    }
    /** dark -> light -> auto -> dark, the order of the web's theme button. */
    fun next(value: String?): String? = when (value) { null -> "light"; "light" -> "auto"; else -> null }
}

/** Every number is tabular (contract §3). */
val Tabular = TextStyle(fontFeatureSettings = "tnum")

@Composable
fun RcTheme(pref: String?, content: @Composable () -> Unit) {
    val dark = when (pref) { "light" -> false; "auto" -> isSystemInDarkTheme(); else -> true }
    val c: RcColors = if (dark) RcDarkColors else RcLightColors
    val scheme = if (dark) {
        darkColorScheme(primary = c.accent, background = c.bg, surface = c.card, onBackground = c.fg,
            onSurface = c.fg, surfaceVariant = c.card2, onSurfaceVariant = c.muted, outline = c.inputBorder,
            surfaceContainer = c.sidebar, secondaryContainer = c.accentSoft, onSecondaryContainer = c.bright)
    } else {
        lightColorScheme(primary = c.accent, background = c.bg, surface = c.card, onBackground = c.fg,
            onSurface = c.fg, surfaceVariant = c.card2, onSurfaceVariant = c.muted, outline = c.inputBorder,
            surfaceContainer = c.sidebar, secondaryContainer = c.accentSoft, onSecondaryContainer = c.bright)
    }
    val typography = MaterialTheme.typography.let { t ->
        t.copy(
            displayLarge = t.displayLarge.copy(fontFamily = Inter),
            displayMedium = t.displayMedium.copy(fontFamily = Inter),
            displaySmall = t.displaySmall.copy(fontFamily = Inter),
            headlineLarge = t.headlineLarge.copy(fontFamily = Inter),
            headlineMedium = t.headlineMedium.copy(fontFamily = Inter),
            headlineSmall = t.headlineSmall.copy(fontFamily = Inter),
            titleLarge = t.titleLarge.copy(fontFamily = Inter),
            titleMedium = t.titleMedium.copy(fontFamily = Inter),
            titleSmall = t.titleSmall.copy(fontFamily = Inter),
            bodyLarge = t.bodyLarge.copy(fontFamily = Inter),
            bodyMedium = t.bodyMedium.copy(fontFamily = Inter),
            bodySmall = t.bodySmall.copy(fontFamily = Inter),
            labelLarge = t.labelLarge.copy(fontFamily = Inter),
            labelMedium = t.labelMedium.copy(fontFamily = Inter),
            labelSmall = t.labelSmall.copy(fontFamily = Inter),
        )
    }
    // No global "tnum": with Inter it gives hyphens a figure width ("Quality - growth"); the web sets tabular-nums per element too.
    val defaultText = typography.bodyMedium.copy(fontSize = 14.sp)
    CompositionLocalProvider(LocalRc provides c) {
        MaterialTheme(colorScheme = scheme, typography = typography) {
            ProvideTextStyle(defaultText) {
                content()
            }
        }
    }
}
