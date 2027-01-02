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
    /** The first channel's id stays: what avo set for it in Android's settings holds. Android lets no app change that. */
    const val CHANNEL = "price-alerts"
    const val BOARDS = "board-alerts"
    const val PROBLEMS = "alert-problems"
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
    private const val MESSAGE = 1          // with the message's key; Android's own group line has another

    fun channels(ctx: Context) {
        fun loud(id: String, name: String, words: String) = NotificationChannel(id, name, NotificationManager.IMPORTANCE_HIGH).apply { description = words }
        val price = loud(CHANNEL, "Price alerts", "A price you set was reached")
        val boards = loud(BOARDS, "Board alerts", "A ticker newly meets a condition you set on a board")
        val problems = loud(PROBLEMS, "Alert problems", "Your price alerts are not watched, or cannot reach this phone")
        val quiet = NotificationChannel(QUIET, "Watching", NotificationManager.IMPORTANCE_LOW)
        quiet.description = "The quiet line while New York trades and an alert is armed"
        quiet.setShowBadge(false)
        ctx.getSystemService(NotificationManager::class.java).createNotificationChannels(listOf(price, boards, problems, quiet))
    }

    /** False while Android would swallow every message: notifications off for the app, or for each channel. */
    fun canShow(ctx: Context): Boolean = listOf(CHANNEL, BOARDS, PROBLEMS).any { on(ctx, it) }

    /** False while Android would swallow a price alert: then no line is held for one. */
    fun canShowPrice(ctx: Context): Boolean = on(ctx, CHANNEL)

    private fun on(ctx: Context, channel: String): Boolean {
        val nm = NotificationManagerCompat.from(ctx)
        return nm.areNotificationsEnabled() && nm.getNotificationChannel(channel)?.importance != NotificationManager.IMPORTANCE_NONE
    }

    /** One look at the door, blocking; null when it gave no answer. With [seen] the door holds its answer for up to
     * [wait] seconds, until something new fired. A phone that cannot show a price alert does not say that it asked.
     * [by] names what asked, and `notes` what the phone could not say earlier ([note]): both for the door's log.
     * [answered] runs before a message is shown. */
    fun look(ctx: Context, door: Door, by: String, seen: String? = null, wait: Int = 0, answered: () -> Unit = {}): Watch? {
        val held = if (seen == null) "" else "&seen=$seen&wait=$wait"
        val notes = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(NOTES, null)
        val (code, body) = try {
            door.getText("$WATCH_PATH?phone=${if (canShowPrice(ctx)) 1 else 0}&by=$by$held${if (notes == null) "" else "&notes=$notes"}")
        } catch (e: IOException) {
            return none(ctx, door, by, e.javaClass.simpleName)
        }
        answered()
        return if (code == 200) parseWatch(body)?.also { reached(ctx, it, notes); take(ctx, it.events) } ?: none(ctx, door, by, "unread") else none(ctx, door, by, "http$code")
    }

    @Synchronized
    private fun none(ctx: Context, door: Door, by: String, why: String): Watch? {
        Mute.expire(ctx)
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
        channels(ctx)
        if (!on(ctx, PROBLEMS)) return
        val prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val k = known(ctx) ?: return
        val saidToday = prefs.getString(CUT, null) == cutDay(nowMs)
        if (!cutOff(k.armed, k.open, k.close, nowMs) || saidToday && prefs.contains(CUT_UP)) return
        prefs.edit { putString(CUT, cutDay(nowMs)).putBoolean(CUT_UP, true) }
        val text = cutWords(k.armed, !door.hasVpn())
        NotificationManagerCompat.from(ctx).notify(CUT_LINE, alert(ctx, PROBLEMS, "Price alerts cannot reach this phone", text, text, nowMs, silent = saidToday).build())
    }

    /** Shows what this phone has not shown yet. While it can show nothing it remembers nothing either: the message
     * comes once notifications are on. One of a channel that avo turned off counts as shown; the Alerts screen has it. */
    @Synchronized
    fun take(ctx: Context, events: List<AlertMessage>) {
        channels(ctx) // the first look after an update may come before anything else has made the new ones
        Mute.expire(ctx)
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
        val price = m.price != null
        val b = alert(ctx, if (price) CHANNEL else if (m.ofBoard) BOARDS else PROBLEMS, m.title, m.text, text, (m.atS * 1000).toLong(), silent = price && Mute.until(ctx) != null)
        NotificationManagerCompat.from(ctx).notify(m.key, MESSAGE, (if (price) Mute.buttons(ctx, b) else b).build())
    }

    /** The price notifications that stand get the buttons of now, without a sound. */
    @SuppressLint("MissingPermission") // they stand, so it was given
    @Synchronized
    fun redraw(ctx: Context) {
        val nm = NotificationManagerCompat.from(ctx)
        nm.activeNotifications.filter { it.id == MESSAGE && it.notification.channelId == CHANNEL }.forEach {
            nm.notify(it.tag, it.id, Mute.buttons(ctx, NotificationCompat.Builder(ctx, it.notification)).setSilent(true).build())
        }
    }

    private fun alert(ctx: Context, channel: String, title: String, line: String, text: String, atMs: Long, silent: Boolean = false) = NotificationCompat.Builder(ctx, channel)
        .setSmallIcon(R.drawable.ic_alert)
        .setContentTitle(title)
        .setContentText(line)
        .setStyle(NotificationCompat.BigTextStyle().bigText(text))
        .setWhen(atMs).setShowWhen(true).setSilent(silent)
        .setPriority(NotificationCompat.PRIORITY_HIGH)
        .setCategory(NotificationCompat.CATEGORY_REMINDER)
        .setContentIntent(open(ctx))
        .setAutoCancel(true)
}
