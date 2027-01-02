package com.revenuechaser.v2.ui

import android.content.Context
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.em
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

/** Every number is tabular (contract §3), in Inter: a Text's `style` replaces the theme's, so the family is set here. */
val Tabular = TextStyle(fontFamily = Inter, fontFeatureSettings = "tnum")

/** The width of a column that holds words: it grows with the phone's own letter size, as the words in it do. In dp it broke "Accountin/g" at 1.15. */
val Int.letters: Dp @Composable get() = (this * LocalDensity.current.fontScale).dp  // not sp.toDp(): Android does not enlarge 30 sp and more

@Composable
fun RcTheme(pref: String?, content: @Composable () -> Unit) {
    val dark = when (pref) { "light" -> false; "auto" -> isSystemInDarkTheme(); else -> true }
    val c: RcColors = if (dark) RcDarkColors else RcLightColors
    val scheme = if (dark) {
        darkColorScheme(primary = c.accent, onPrimary = c.onAccent, background = c.bg, surface = c.card, onBackground = c.fg,
            onSurface = c.fg, surfaceVariant = c.card2, onSurfaceVariant = c.muted, outline = c.inputBorder,
            surfaceContainer = c.sidebar, secondaryContainer = c.accentSoft, onSecondaryContainer = c.bright)
    } else {
        lightColorScheme(primary = c.accent, onPrimary = c.onAccent, background = c.bg, surface = c.card, onBackground = c.fg,
            onSurface = c.fg, surfaceVariant = c.card2, onSurfaceVariant = c.muted, outline = c.inputBorder,
            surfaceContainer = c.sidebar, secondaryContainer = c.accentSoft, onSecondaryContainer = c.bright)
    }
    // The *Emphasized styles stay M3's own: in material3 1.4.0 the constructor that sets them is internal and no
    // component reads them (checked in the 1.4.0 classes). shortcut: set them to Inter once a bump makes them public.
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
            // Every text without a style of its own: M3's 0.5 sp between letters and 24 sp a line are for 16 sp reading text, and at 11 to 14 sp they widened every label and pulled a wrapped name apart.
            bodyLarge = t.bodyLarge.copy(fontFamily = Inter, letterSpacing = 0.sp, lineHeight = 1.35.em),
            bodyMedium = t.bodyMedium.copy(fontFamily = Inter, fontSize = 14.sp),
            bodySmall = t.bodySmall.copy(fontFamily = Inter),
            labelLarge = t.labelLarge.copy(fontFamily = Inter),
            labelMedium = t.labelMedium.copy(fontFamily = Inter),
            labelSmall = t.labelSmall.copy(fontFamily = Inter),
        )
    }
    // MaterialTheme's default text style (bodyLarge) now carries Inter, so a Text without a style gets it, at the size it had.
    // No global "tnum": with Inter it gives hyphens a figure width ("Quality - growth"); the web sets tabular-nums per element too.
    CompositionLocalProvider(LocalRc provides c) {
        MaterialTheme(colorScheme = scheme, typography = typography, content = content)
    }
}
