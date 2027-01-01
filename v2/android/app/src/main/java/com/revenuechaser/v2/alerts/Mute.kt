package com.revenuechaser.v2.alerts

import android.content.Context
import androidx.core.app.NotificationCompat
import androidx.core.content.edit
import com.revenuechaser.v2.ui.stamp

/** How long price alerts stay silent: [spanMs] from the press on, or up to [untilMs]. */
data class MuteFor(val words: String, val spanMs: Long = 0, val untilMs: Long = 0) {
    fun end(nowMs: Long): Long = if (spanMs > 0) nowMs + spanMs else untilMs
}

private const val HOUR_MS = 3_600_000L
const val MUTE_OPEN_END = Long.MAX_VALUE

/** What can be chosen. Price alerts fire only while New York trades, so its [closeMs] is also "until tomorrow"; it is
 * left out while the phone does not know the next session. */
fun muteChoices(closeMs: Long?, nowMs: Long): List<MuteFor> = listOfNotNull(
    MuteFor("1 hour", spanMs = HOUR_MS),
    MuteFor("3 hours", spanMs = 3 * HOUR_MS),
    closeMs?.takeIf { it > nowMs }?.let { MuteFor("Until ${stamp(it, nowMs)}", untilMs = it) },
    MuteFor("Until unmuted", untilMs = MUTE_OPEN_END),
)

fun muteWords(untilMs: Long, nowMs: Long): String =
    if (untilMs == MUTE_OPEN_END) "Muted" else "Muted until ${stamp(untilMs, nowMs)}"

/** Price alerts without sound and vibration for a time. They still come; board alerts and problems keep their sound. */
object Mute {
    private const val PREFS = "alert-mute"
    private const val UNTIL = "until"

    /** When the sound comes back; null while nothing is muted. */
    fun until(ctx: Context, nowMs: Long = System.currentTimeMillis()): Long? =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getLong(UNTIL, 0).takeIf { it > nowMs }

    /** [untilMs] null turns the sound on. What stands in the notification bar shows it at once. On the lock of
     * [AlertNotices], so that [expire] takes away no mute that was just set. */
    fun set(ctx: Context, untilMs: Long?) {
        synchronized(AlertNotices) {
            ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit(commit = true) { if (untilMs == null) remove(UNTIL) else putLong(UNTIL, untilMs) }
            AlertNotices.redraw(ctx)
        }
        AlertWatch.redraw()
    }

    /** A mute that has run out is taken away, so that what stands offers Mute again. */
    fun expire(ctx: Context, nowMs: Long = System.currentTimeMillis()) = synchronized(AlertNotices) {
        if (ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getLong(UNTIL, 0) in 1..nowMs) set(ctx, null)
    }

    /** Today's close, for a button: after it the next one may be days away, which its words cannot say at letter size 1.15. */
    fun today(ctx: Context, nowMs: Long): Long? =
        AlertNotices.known(ctx)?.let { (it.close * 1000).toLong() }?.takeIf { it - nowMs in 1..12 * HOUR_MS }

    /** The buttons under a price notification. Android shows three at most, so the other times are on the Alerts screen. */
    fun buttons(ctx: Context, b: NotificationCompat.Builder, nowMs: Long = System.currentTimeMillis()): NotificationCompat.Builder {
        b.clearActions()
        if (until(ctx, nowMs) != null) return b.addAction(0, "Unmute", AlertReceiver.mute(ctx, null))
        b.addAction(0, "Mute 1 h", AlertReceiver.mute(ctx, MuteFor("1 hour", spanMs = HOUR_MS)))
        today(ctx, nowMs)?.let { b.addAction(0, "Mute until ${stamp(it, nowMs)}", AlertReceiver.mute(ctx, MuteFor("", untilMs = it))) }
        return b.addAction(0, "More…", AlertNotices.open(ctx))
    }
}
