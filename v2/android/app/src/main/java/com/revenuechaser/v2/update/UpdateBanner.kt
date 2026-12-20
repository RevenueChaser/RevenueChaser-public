package com.revenuechaser.v2.update

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.revenuechaser.v2.ui.LocalRc

/** "Update ready": one full-width row above the status line (Household's banner, avo 18 Nov 2026: "update gelecek şekilde"). */
@Composable
fun UpdateBanner(info: ReleaseInfo, state: InstallState, onInstall: () -> Unit, modifier: Modifier = Modifier) {
    val c = LocalRc.current
    val busy = state == InstallState.Downloading || state == InstallState.Confirming
    val failed = state is InstallState.Failed
    val (title, sub) = when (state) {
        InstallState.Downloading -> "Downloading ${info.versionName}…" to "Android asks you to confirm next."
        InstallState.Confirming -> "Confirm on Android's screen" to "Install or cancel there; this waits for its answer."
        InstallState.NeedsPermission -> "Allow installs from RevenueChaser" to "Turn it on, come back and tap again."
        is InstallState.Failed -> "Update failed" to "${state.message}. Tap to try again."
        InstallState.Idle -> "Update ready · ${info.versionName}" to "Tap to install."
    }
    Row(
        modifier
            .fillMaxWidth()
            .padding(horizontal = 8.dp, vertical = 4.dp)
            .clip(RoundedCornerShape(6.dp))
            .background(if (failed) c.negSoft else c.accentSoft)
            .clickable(enabled = !busy, role = Role.Button, onClick = onInstall)
            .defaultMinSize(minHeight = 44.dp)
            .padding(horizontal = 10.dp, vertical = 6.dp),
        horizontalArrangement = Arrangement.spacedBy(10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text("⬇", color = if (failed) c.neg else c.accent, fontSize = 16.sp, modifier = Modifier.clearAndSetSemantics {})
        Column(Modifier.weight(1f)) {
            Text(title, color = c.fg, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
            Text(sub, color = c.muted, fontSize = 11.sp, maxLines = 2)
        }
        if (!busy) Text("Install", color = c.accent, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
    }
}
