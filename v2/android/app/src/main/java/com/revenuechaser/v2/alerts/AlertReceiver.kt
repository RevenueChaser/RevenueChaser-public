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
 * The looks that need no open app. Android calls this at an alarm around New York's hours ([nextLook]), when Tailscale
 * is back after a look that found it off, after a restart of the phone and after an update of the app. [AlertWorker]'s
 * 15 minutes are only a wish: on 28 Dec 2026 no look came in the 25 minutes after Tailscale was back.
 */
class AlertReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val ctx = context.applicationContext
        val back = intent.action == BACK
        AlertNotices.channels(ctx)
        // Before any look: Android lets an alarm or a restart start the line only for the first seconds.
        if (!back) AlertNotices.known(ctx)?.let { AlertWatch.arrange(ctx, it) }
        if (!back && intent.action != LOOK) return AlertWorker.schedule(ctx) // a restart or an update
        val wake = ctx.getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "rc:look")
        wake.acquire(2 * LOOK_MS + SETTLE_MS) // Android holds the phone awake only until this method returns
        val pending: PendingResult? = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                val door = phoneDoor(ctx, OkHttpClient.Builder().callTimeout(LOOK_MS, TimeUnit.MILLISECONDS).build())
                // A tunnel that is just up may need a moment, and is not worth a complaint: the next look makes it.
                if (back && !AlertWatch.lookAndArrange(ctx, door, "vpn", say = false)) {
                    delay(SETTLE_MS)
                    // Not left to the next look, which may be an hour away; and by then Android has forgotten this call.
                    if (!AlertWatch.lookAndArrange(ctx, door, "vpn", say = false)) AlertWatch.lookAt(ctx, System.currentTimeMillis() + AGAIN_MS)
                }
                if (!back) AlertWatch.lookAndArrange(ctx, door, "alarm")
                AlertWatch.nudge()
            } finally {
                pending?.finish()
                if (wake.isHeld) wake.release()
            }
        }
    }

    companion object {
        const val LOOK = "com.revenuechaser.v2.alerts.LOOK"
        const val BACK = "com.revenuechaser.v2.alerts.BACK"
        private const val LOOK_MS = 20_000L
        private const val SETTLE_MS = 5_000L
        private const val AGAIN_MS = 60_000L

        fun atAlarm(ctx: Context): PendingIntent =
            PendingIntent.getBroadcast(ctx, 0, Intent(LOOK, null, ctx, AlertReceiver::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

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
