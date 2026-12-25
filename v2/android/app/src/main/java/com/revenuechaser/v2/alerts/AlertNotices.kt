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
     * [answered] runs before a message is shown. */
    fun look(ctx: Context, door: Door, seen: String? = null, wait: Int = 0, answered: () -> Unit = {}): Watch? {
        val held = if (seen == null) "" else "&seen=$seen&wait=$wait"
        val (code, body) = try {
            door.getText("$WATCH_PATH?phone=${if (canShow(ctx)) 1 else 0}$held")
        } catch (e: IOException) {
            return null
        }
        answered()
        return if (code == 200) parseWatch(body)?.also { take(ctx, it.events) } else null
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
        NotificationManagerCompat.from(ctx).notify(
            m.key, 1,
            NotificationCompat.Builder(ctx, CHANNEL)
                .setSmallIcon(R.drawable.ic_alert)
                .setContentTitle(m.title)
                .setContentText(m.text)
                .setStyle(NotificationCompat.BigTextStyle().bigText(text))
                .setWhen((m.atS * 1000).toLong()).setShowWhen(true)
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setCategory(NotificationCompat.CATEGORY_REMINDER)
                .setContentIntent(open(ctx))
                .setAutoCancel(true)
                .build(),
        )
    }
}
