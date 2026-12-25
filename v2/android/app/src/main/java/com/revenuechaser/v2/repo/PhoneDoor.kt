package com.revenuechaser.v2.repo

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import com.revenuechaser.v2.BuildConfig
import okhttp3.HttpUrl.Companion.toHttpUrl

/** The door as this phone reaches it: the tailnet counts as off while the phone has no VPN network. */
fun phoneDoor(ctx: Context): Door {
    val cm = ctx.getSystemService(ConnectivityManager::class.java)
    return Door(BuildConfig.DOOR_BASE.toHttpUrl(), vpnUp = {
        cm.allNetworks.any { cm.getNetworkCapabilities(it)?.hasTransport(NetworkCapabilities.TRANSPORT_VPN) == true }
    })
}
