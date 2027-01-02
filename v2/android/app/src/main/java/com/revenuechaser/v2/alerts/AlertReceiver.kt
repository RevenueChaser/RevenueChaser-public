package com.revenuechaser.v2.alerts

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.os.PowerManager
import com.revenuechaser.v2.repo.phoneDoor
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit

/**
 * Android calls this when Tailscale is back after a look that found it off, after a restart of the phone and after an
 * update of the app; and a notification's Mute and Unmute call it. The looks around New York's hours are [AlertWatch]'s own.
 */
class AlertReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val ctx = context.applicationContext
        if (intent.action == MUTE) {
            val now = System.currentTimeMillis()
            var end = MuteFor("", intent.getLongExtra(SPAN, 0), intent.getLongExtra(UNTIL, 0)).end(now)
            if (end in 1..now) end = Mute.today(ctx, now) ?: return AlertNotices.redraw(ctx) // yesterday's button: today's close, and after it none
            return Mute.set(ctx, end.takeIf { it > 0 })
        }
        val back = intent.action == BACK
        AlertNotices.channels(ctx)
        // Before any look: Android lets a restart start the line only for the first seconds.
        if (!back) AlertNotices.known(ctx)?.let { AlertWatch.arrange(ctx, it) }
        if (!back) return AlertWorker.schedule(ctx) // a restart or an update
        val wake = ctx.getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "rc:look")
        wake.acquire(2 * LOOK_MS + SETTLE_MS) // Android holds the phone awake only until this method returns
        val pending: PendingResult? = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                val door = phoneDoor(ctx, OkHttpClient.Builder().callTimeout(LOOK_MS, TimeUnit.MILLISECONDS).build())
                // A tunnel that is just up may need a moment, and is not worth a complaint: the next look makes it.
                if (!AlertWatch.lookAndArrange(ctx, door, "vpn", say = false)) {
                    delay(SETTLE_MS)
                    // Not left to the next look, which may be an hour away; and by then Android has forgotten this call.
                    // A phone that lies still may give a receiver no network; the look by alarm has it.
                    if (!AlertWatch.lookAndArrange(ctx, door, "vpn", say = false)) AlertWatch.lookAt(ctx, System.currentTimeMillis() + AGAIN_MS)
                }
                AlertWatch.nudge()
            } finally {
                pending?.finish()
                if (wake.isHeld) wake.release()
            }
        }
    }

    companion object {
        const val BACK = "com.revenuechaser.v2.alerts.BACK"
        const val MUTE = "com.revenuechaser.v2.alerts.MUTE"
        private const val SPAN = "span"
        private const val UNTIL = "until"
        private const val LOOK_MS = 20_000L
        private const val SETTLE_MS = 5_000L
        private const val AGAIN_MS = 60_000L

        /** What a notification's button does; [choice] null turns the sound on. */
        fun mute(ctx: Context, choice: MuteFor?): PendingIntent = PendingIntent.getBroadcast(
            ctx, if (choice == null) 1 else if (choice.spanMs > 0) 2 else 3, // Android tells intents apart by this number, not by their extras
            Intent(MUTE, null, ctx, AlertReceiver::class.java).putExtra(SPAN, choice?.spanMs ?: 0L).putExtra(UNTIL, choice?.untilMs ?: 0L),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )

        /** Asks Android for one call when a VPN network is up, also while the app is closed. Up already, it calls at once.
         * Android forgets the request 5 s after the call, so a look that finds no VPN asks again. */
        fun onVpn(ctx: Context) {
            // Android fills the network in, so the intent may not be immutable; it names this class and no other.
            val back = PendingIntent.getBroadcast(ctx, 0, Intent(BACK, null, ctx, AlertReceiver::class.java), PendingIntent.FLAG_MUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            val vpn = NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_VPN).removeCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN).build()
            ctx.getSystemService(ConnectivityManager::class.java).registerNetworkCallback(vpn, back)
        }
    }
}
