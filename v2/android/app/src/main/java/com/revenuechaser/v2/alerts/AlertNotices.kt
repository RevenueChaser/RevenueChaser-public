package com.revenuechaser.v2.alerts

import android.annotation.SuppressLint
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.edit
import com.revenuechaser.v2.MainActivity
import com.revenuechaser.v2.R
import com.revenuechaser.v2.repo.Door
import java.io.IOException

/** Shows each message once as a notification. The app asks its own door; nothing goes through an outside push service. */
object AlertNotices {
    const val CHANNEL = "price-alerts"
    const val QUIET = "alert-watch"
    /** MainActivity opens this screen when a notification is tapped. */
    const val EXTRA_SCREEN = "screen"
    private const val PREFS = "alerts"
    private const val SHOWN = "shown"
    private const val LAST = "last"        // armed, open and close as this phone last knew them
    private const val CUT = "cut"          // the last day it was said that the door cannot be reached
    private const val CUT_UP = "cut-up"    // whether that notification stands
    private const val NOTES = "notes"      // for the door's log, see note()
    private const val SINCE = "since"      // the first look without an answer
    private const val CUT_LINE = 3

    fun channels(ctx: Context) {
        val ch = NotificationChannel(CHANNEL, "Price alerts", NotificationManager.IMPORTANCE_HIGH)
        ch.description = "A price you set was reached, or your alerts are not watched"
        val quiet = NotificationChannel(QUIET, "Watching", NotificationManager.IMPORTANCE_LOW)
        quiet.description = "The quiet line while New York trades and an alert is armed"
        quiet.setShowBadge(false)
        ctx.getSystemService(NotificationManager::class.java).createNotificationChannels(listOf(ch, quiet))
    }

    /** False while Android would swallow a message: notifications off for the app, or for this channel. */
    fun canShow(ctx: Context): Boolean {
        val nm = NotificationManagerCompat.from(ctx)
        return nm.areNotificationsEnabled() && nm.getNotificationChannel(CHANNEL)?.importance != NotificationManager.IMPORTANCE_NONE
    }

    /** One look at the door, blocking; null when it gave no answer. With [seen] the door holds its answer for up to
     * [wait] seconds, until something new fired. A phone that cannot show a message does not say that it asked.
     * [by] names what asked, and `notes` what the phone could not say earlier ([note]): both for the door's log.
     * [answered] runs before a message is shown. */
    fun look(ctx: Context, door: Door, by: String, seen: String? = null, wait: Int = 0, answered: () -> Unit = {}): Watch? {
        val held = if (seen == null) "" else "&seen=$seen&wait=$wait"
        val notes = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(NOTES, null)
        val (code, body) = try {
            door.getText("$WATCH_PATH?phone=${if (canShow(ctx)) 1 else 0}&by=$by$held${if (notes == null) "" else "&notes=$notes"}")
        } catch (e: IOException) {
            return none(ctx, door, by, e.javaClass.simpleName)
        }
        answered()
        return if (code == 200) parseWatch(body)?.also { reached(ctx, it, notes); take(ctx, it.events) } ?: none(ctx, door, by, "unread") else none(ctx, door, by, "http$code")
    }

    @Synchronized
    private fun none(ctx: Context, door: Door, by: String, why: String): Watch? {
        if (!door.hasVpn()) AlertReceiver.onVpn(ctx)
        val prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        if (!prefs.contains(SINCE)) prefs.edit { putLong(SINCE, System.currentTimeMillis()) }
        note(ctx, by, if (door.hasVpn()) why else "noVpn")
        return null
    }

    /** Kept for the next request that is answered: a look that failed, an alarm that fired. The door sees neither. */
    @Synchronized
    fun note(ctx: Context, by: String, what: String) {
        val prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        prefs.edit(commit = true) { putString(NOTES, addNote(prefs.getString(NOTES, null), by, what, System.currentTimeMillis())) }
    }

    /** When the first look without an answer was, whoever asked; null while the last one was answered. */
    fun missedSince(ctx: Context): Long? =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getLong(SINCE, 0).takeIf { it > 0 }

    /** What [missed] goes by. The Alerts screen knows of an alert that no look has seen yet. */
    fun know(ctx: Context, k: Known) {
        val prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val last = "${k.armed} ${k.open} ${k.close}"
        if (prefs.getString(LAST, null) != last) prefs.edit { putString(LAST, last) }
    }

    fun known(ctx: Context): Known? {
        val (armed, open, close) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(LAST, null)?.split(' ') ?: return null
        return Known(armed.toInt(), open.toDouble(), close.toDouble())
    }

    @Synchronized
    private fun reached(ctx: Context, w: Watch, told: String?) {
        know(ctx, Known(w.armed, w.open, w.close))
        val prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        if (prefs.contains(SINCE)) prefs.edit { remove(SINCE) }
        if (told != null) { // not what was noted meanwhile
            val left = prefs.getString(NOTES, null)?.split(',').orEmpty() - told.split(',').toSet()
            prefs.edit { if (left.isEmpty()) remove(NOTES) else putString(NOTES, left.joinToString(",")) }
        }
        if (prefs.contains(CUT_UP)) {
            prefs.edit { remove(CUT_UP) }
            NotificationManagerCompat.from(ctx).cancel(CUT_LINE)
        }
    }

    /** The door gave no answer: says so when an armed alert could not reach this phone, until it answers again. Only
     * the first of a day makes a sound. */
    @SuppressLint("MissingPermission") // canShow() asked
    @Synchronized
    fun missed(ctx: Context, door: Door, nowMs: Long = System.currentTimeMillis()) {
        if (!canShow(ctx)) return
        val prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val k = known(ctx) ?: return
        val saidToday = prefs.getString(CUT, null) == cutDay(nowMs)
        if (!cutOff(k.armed, k.open, k.close, nowMs) || saidToday && prefs.contains(CUT_UP)) return
        prefs.edit { putString(CUT, cutDay(nowMs)).putBoolean(CUT_UP, true) }
        val text = cutWords(k.armed, !door.hasVpn())
        NotificationManagerCompat.from(ctx).notify(CUT_LINE, alert(ctx, "Price alerts cannot reach this phone", text, text, nowMs, silent = saidToday))
    }

    /** Shows what this phone has not shown yet. While it can show nothing it remembers nothing either: the message
     * comes once notifications are on. */
    @Synchronized
    fun take(ctx: Context, events: List<AlertMessage>) {
        if (!canShow(ctx)) return
        val prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val shown = prefs.getString(SHOWN, null)?.lines()
        fresh(events, shown).forEach { show(ctx, it) }
        val keys = remember(events, shown)
        if (keys != shown) prefs.edit(commit = true) { putString(SHOWN, keys.joinToString("\n")) }
    }

    /** A tap on either notification opens the Alerts screen. */
    fun open(ctx: Context): PendingIntent = PendingIntent.getActivity(
        ctx, 0,
        Intent(ctx, MainActivity::class.java).putExtra(EXTRA_SCREEN, ALERTS_SCREEN)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    @SuppressLint("MissingPermission") // canShow() asked: areNotificationsEnabled() is false without the permission
    private fun show(ctx: Context, m: AlertMessage) {
        val text = listOf(m.text, m.note).filter { it.isNotEmpty() }.joinToString("\n")
        NotificationManagerCompat.from(ctx).notify(m.key, 1, alert(ctx, m.title, m.text, text, (m.atS * 1000).toLong()))
    }

    private fun alert(ctx: Context, title: String, line: String, text: String, atMs: Long, silent: Boolean = false) = NotificationCompat.Builder(ctx, CHANNEL)
        .setSmallIcon(R.drawable.ic_alert)
        .setContentTitle(title)
        .setContentText(line)
        .setStyle(NotificationCompat.BigTextStyle().bigText(text))
        .setWhen(atMs).setShowWhen(true).setSilent(silent)
        .setPriority(NotificationCompat.PRIORITY_HIGH)
        .setCategory(NotificationCompat.CATEGORY_REMINDER)
        .setContentIntent(open(ctx))
        .setAutoCancel(true)
        .build()
}
