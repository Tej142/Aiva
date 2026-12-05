package com.aiva.app.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Launch
import androidx.compose.material.icons.automirrored.filled.VolumeUp
import androidx.compose.material.icons.filled.BatteryStd
import androidx.compose.material.icons.filled.CameraAlt
import androidx.compose.material.icons.filled.Computer
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.LockOpen
import androidx.compose.material.icons.filled.NightsStay
import androidx.compose.material.icons.filled.PhoneAndroid
import androidx.compose.material.icons.filled.PowerSettingsNew
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.RestartAlt
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.aiva.app.data.model.AuditLogEntryDto
import com.aiva.app.data.model.DeviceApprovalDto
import com.aiva.app.data.model.DeviceDto
import com.aiva.app.ui.theme.LocalAivaColors
import com.aiva.app.ui.viewmodel.DangerousConfirmRequest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun DevicesScreen(
    devices: List<DeviceDto>,
    approvals: List<DeviceApprovalDto>,
    auditLogs: List<AuditLogEntryDto>,
    currentDeviceId: String,
    isLoading: Boolean,
    statusBanner: String,
    confirmDialog: DangerousConfirmRequest?,
    previewUrl: String?,
    onRefresh: () -> Unit,
    onQuickAction: (DeviceDto, String, Map<String, Any?>) -> Unit,
    onConfirmDangerous: () -> Unit,
    onDismissConfirm: () -> Unit,
    onRename: (String, String) -> Unit,
    onRevoke: (String) -> Unit,
    onApproveNew: (String) -> Unit,
    onDenyNew: (String) -> Unit,
    onDismissPreview: () -> Unit,
    onSavePreview: (String) -> Unit,
    onClearBanner: () -> Unit
) {
    val colors = LocalAivaColors.current
    var renameTarget by remember { mutableStateOf<DeviceDto?>(null) }
    var renameText by remember { mutableStateOf("") }
    var revokeTarget by remember { mutableStateOf<DeviceDto?>(null) }
    var volumeTarget by remember { mutableStateOf<DeviceDto?>(null) }
    var volumeValue by remember { mutableFloatStateOf(50f) }
    var openAppTarget by remember { mutableStateOf<DeviceDto?>(null) }
    var appNameDraft by remember { mutableStateOf("") }

    LazyColumn(
        modifier = Modifier.fillMaxSize().padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item {
            Spacer(modifier = Modifier.height(8.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column {
                    Text("Devices", style = MaterialTheme.typography.headlineMedium, color = colors.textPrimary)
                    Text("Instant quick actions & device security", style = MaterialTheme.typography.bodyMedium, color = colors.textSecondary)
                }
                IconButton(onClick = onRefresh) {
                    if (isLoading) CircularProgressIndicator(modifier = Modifier.height(20.dp), color = colors.accentBrown)
                    else Icon(Icons.Default.Refresh, contentDescription = "Refresh", tint = colors.accentBrown)
                }
            }
        }

        if (statusBanner.isNotBlank()) {
            item {
                Card(
                    onClick = onClearBanner,
                    colors = CardDefaults.cardColors(containerColor = colors.bgSubtle),
                    shape = RoundedCornerShape(14.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(statusBanner, modifier = Modifier.padding(12.dp), color = colors.textPrimary)
                }
            }
        }

        if (approvals.isNotEmpty()) {
            item {
                Text("Pending Device Approvals", style = MaterialTheme.typography.titleMedium, color = colors.sunCoral)
            }
            items(approvals, key = { it.id }) { ap ->
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(18.dp),
                    colors = CardDefaults.cardColors(containerColor = colors.coralSoftSurface),
                    border = BorderStroke(1.dp, colors.sunCoral)
                ) {
                    Row(
                        modifier = Modifier.padding(14.dp).fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(ap.deviceName, fontWeight = FontWeight.SemiBold, color = colors.textPrimary)
                            Text("Platform: ${ap.platform}", style = MaterialTheme.typography.bodyMedium, color = colors.textSecondary)
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedButton(onClick = { onDenyNew(ap.deviceId) }) { Text("Deny") }
                            Button(
                                onClick = { onApproveNew(ap.deviceId) },
                                colors = ButtonDefaults.buttonColors(containerColor = colors.accentBrown, contentColor = colors.accentText)
                            ) { Text("Approve") }
                        }
                    }
                }
            }
        }

        if (devices.isEmpty() && !isLoading) {
            item {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(20.dp),
                    colors = CardDefaults.cardColors(containerColor = colors.bgCard),
                    border = BorderStroke(1.dp, colors.borderCard)
                ) {
                    Text(
                        text = "No devices registered yet. Sign in on AIVA Windows Desktop to control your laptop from here.",
                        modifier = Modifier.padding(20.dp),
                        color = colors.textSecondary
                    )
                }
            }
        }

        items(devices, key = { it.id }) { dev ->
            val isThisPhone = dev.id == currentDeviceId
            val capNames = dev.capabilities.map { it.name.lowercase() }.toSet()
            val hasCaps = capNames.isNotEmpty()
            val canLock = !hasCaps && !isThisPhone && !dev.platform.equals("android", true) || "lock_screen" in capNames
            val canShot = !hasCaps && !isThisPhone && !dev.platform.equals("android", true) || "take_screenshot" in capNames || "screenshot" in capNames
            val canVol = !hasCaps && !isThisPhone && !dev.platform.equals("android", true) || "set_volume" in capNames || "volume_set" in capNames
            val canOpen = !hasCaps && !isThisPhone && !dev.platform.equals("android", true) || "open_app" in capNames
            val canStatus = !hasCaps && !isThisPhone && !dev.platform.equals("android", true) || "get_system_status" in capNames || "get_device_info" in capNames
            val canSleep = "sleep" in capNames
            val canRestart = "restart" in capNames
            val canShutdown = "shutdown" in capNames

            Card(
                modifier = Modifier.widthIn(max = 760.dp).fillMaxWidth(),
                shape = RoundedCornerShape(20.dp),
                colors = CardDefaults.cardColors(containerColor = colors.bgCard),
                border = BorderStroke(1.dp, colors.borderCard)
            ) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                            Icon(
                                imageVector = if (dev.platform.equals("android", true)) Icons.Default.PhoneAndroid else Icons.Default.Computer,
                                contentDescription = null,
                                tint = colors.accentBrown
                            )
                            Column {
                                Text(
                                    text = dev.name + if (isThisPhone) " (This Phone)" else "",
                                    style = MaterialTheme.typography.titleMedium,
                                    color = colors.textPrimary
                                )
                                Text(
                                    text = "${dev.platform.uppercase()} · Last seen: ${formatEpoch(dev.lastSeen)}",
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = colors.textMuted
                                )
                            }
                        }
                        Row {
                            IconButton(onClick = { renameTarget = dev; renameText = dev.name }) {
                                Icon(Icons.Default.Edit, contentDescription = "Rename", tint = colors.textSecondary)
                            }
                            IconButton(onClick = { revokeTarget = dev }) {
                                Icon(Icons.Default.Delete, contentDescription = "Revoke", tint = colors.statusError)
                            }
                        }
                    }

                    // Status pills: Online/Offline, Locked/Unlocked, Battery
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Surface(
                            shape = RoundedCornerShape(14.dp),
                            color = if (dev.isOnline) colors.onlineSoftSurface else colors.bgSubtle
                        ) {
                            Text(
                                text = if (dev.isOnline) "Online" else "Offline",
                                color = if (dev.isOnline) colors.statusOnline else colors.statusOffline,
                                style = MaterialTheme.typography.labelMedium,
                                modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp)
                            )
                        }
                        dev.state?.locked?.let { locked ->
                            Surface(
                                shape = RoundedCornerShape(14.dp),
                                color = if (locked) colors.coralSoftSurface else colors.bgSubtle
                            ) {
                                Row(
                                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    Icon(
                                        imageVector = if (locked) Icons.Default.Lock else Icons.Default.LockOpen,
                                        contentDescription = null,
                                        tint = if (locked) colors.coralSoftForeground else colors.textSecondary,
                                        modifier = Modifier.height(14.dp)
                                    )
                                    Text(
                                        text = if (locked) "Locked" else "Unlocked",
                                        color = if (locked) colors.coralSoftForeground else colors.textSecondary,
                                        style = MaterialTheme.typography.labelMedium
                                    )
                                }
                            }
                        }
                        dev.state?.battery?.percent?.let { pct ->
                            Surface(shape = RoundedCornerShape(14.dp), color = colors.bgSubtle) {
                                Row(
                                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    Icon(Icons.Default.BatteryStd, null, tint = colors.textSecondary, modifier = Modifier.height(14.dp))
                                    Text(
                                        text = "$pct%${if (dev.state.battery.charging == true) " ⚡" else ""}",
                                        color = colors.textSecondary,
                                        style = MaterialTheme.typography.labelMedium
                                    )
                                }
                            }
                        }
                    }

                    // Quick-action buttons per advertised capability (direct, no LLM)
                    if (!isThisPhone && (canLock || canShot || canVol || canOpen || canStatus || canSleep || canRestart || canShutdown)) {
                        FlowRow(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            if (canLock) {
                                AssistChip(
                                    onClick = { onQuickAction(dev, "lock_screen", emptyMap()) },
                                    label = { Text("Lock") },
                                    leadingIcon = { Icon(Icons.Default.Lock, null) }
                                )
                            }
                            if (canShot) {
                                AssistChip(
                                    onClick = { onQuickAction(dev, "take_screenshot", mapOf("monitor" to "primary")) },
                                    label = { Text("Screenshot") },
                                    leadingIcon = { Icon(Icons.Default.CameraAlt, null) }
                                )
                            }
                            if (canStatus) {
                                AssistChip(
                                    onClick = { onQuickAction(dev, "get_system_status", emptyMap()) },
                                    label = { Text("System Status") },
                                    leadingIcon = { Icon(Icons.Default.Info, null) }
                                )
                            }
                            if (canVol) {
                                AssistChip(
                                    onClick = { volumeTarget = dev },
                                    label = { Text("Volume") },
                                    leadingIcon = { Icon(Icons.AutoMirrored.Filled.VolumeUp, null) }
                                )
                            }
                            if (canOpen) {
                                AssistChip(
                                    onClick = { openAppTarget = dev; appNameDraft = "" },
                                    label = { Text("Open App") },
                                    leadingIcon = { Icon(Icons.AutoMirrored.Filled.Launch, null) }
                                )
                            }
                            if (canSleep) {
                                AssistChip(
                                    onClick = { onQuickAction(dev, "sleep", emptyMap()) },
                                    label = { Text("Sleep") },
                                    leadingIcon = { Icon(Icons.Default.NightsStay, null) }
                                )
                            }
                            if (canRestart) {
                                AssistChip(
                                    onClick = { onQuickAction(dev, "restart", emptyMap()) },
                                    label = { Text("Restart") },
                                    leadingIcon = { Icon(Icons.Default.RestartAlt, null) }
                                )
                            }
                            if (canShutdown) {
                                AssistChip(
                                    onClick = { onQuickAction(dev, "shutdown", emptyMap()) },
                                    label = { Text("Shutdown") },
                                    leadingIcon = { Icon(Icons.Default.PowerSettingsNew, null) }
                                )
                            }
                        }
                    }
                }
            }
        }

        if (auditLogs.isNotEmpty()) {
            item {
                Spacer(modifier = Modifier.height(6.dp))
                Text("Recent Command Audit Log", style = MaterialTheme.typography.titleMedium, color = colors.textPrimary)
            }
            items(auditLogs.take(20), key = { it.id }) { log ->
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = CardDefaults.cardColors(containerColor = colors.bgCard),
                    border = BorderStroke(1.dp, colors.borderSubtle)
                ) {
                    Row(
                        modifier = Modifier.padding(12.dp).fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = log.tool.ifBlank { log.action },
                                fontWeight = FontWeight.SemiBold,
                                color = colors.textPrimary
                            )
                            Text(
                                text = "${log.status}${if (log.errorCode.isNotBlank()) " (${log.errorCode})" else ""}",
                                style = MaterialTheme.typography.bodyMedium,
                                color = colors.textSecondary
                            )
                        }
                        Text(formatEpoch(log.createdAt), style = MaterialTheme.typography.labelMedium, color = colors.textMuted)
                    }
                }
            }
        }
        item { Spacer(modifier = Modifier.height(16.dp)) }
    }

    // Confirmation dialog for dangerous actions
    confirmDialog?.let { req ->
        AlertDialog(
            onDismissRequest = onDismissConfirm,
            title = { Text(req.title) },
            text = { Text(req.message) },
            confirmButton = {
                Button(
                    onClick = onConfirmDangerous,
                    colors = ButtonDefaults.buttonColors(containerColor = colors.statusError)
                ) { Text("Confirm") }
            },
            dismissButton = {
                TextButton(onClick = onDismissConfirm) { Text("Cancel") }
            }
        )
    }

    // Rename dialog
    renameTarget?.let { dev ->
        AlertDialog(
            onDismissRequest = { renameTarget = null },
            title = { Text("Rename Device") },
            text = {
                OutlinedTextField(
                    value = renameText,
                    onValueChange = { renameText = it },
                    label = { Text("Device Name") },
                    singleLine = true
                )
            },
            confirmButton = {
                Button(onClick = { onRename(dev.id, renameText); renameTarget = null }) { Text("Save") }
            },
            dismissButton = {
                TextButton(onClick = { renameTarget = null }) { Text("Cancel") }
            }
        )
    }

    // Revoke confirmation
    revokeTarget?.let { dev ->
        AlertDialog(
            onDismissRequest = { revokeTarget = null },
            title = { Text("Revoke '${dev.name}'?") },
            text = { Text("This immediately disconnects the device and invalidates its token.") },
            confirmButton = {
                Button(
                    onClick = { onRevoke(dev.id); revokeTarget = null },
                    colors = ButtonDefaults.buttonColors(containerColor = colors.statusError)
                ) { Text("Revoke") }
            },
            dismissButton = {
                TextButton(onClick = { revokeTarget = null }) { Text("Cancel") }
            }
        )
    }

    // Volume slider dialog
    volumeTarget?.let { dev ->
        AlertDialog(
            onDismissRequest = { volumeTarget = null },
            title = { Text("Volume on ${dev.name}") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("${volumeValue.toInt()}%")
                    Slider(value = volumeValue, onValueChange = { volumeValue = it }, valueRange = 0f..100f)
                }
            },
            confirmButton = {
                Button(onClick = {
                    onQuickAction(dev, "set_volume", mapOf("level" to volumeValue.toInt()))
                    volumeTarget = null
                }) { Text("Apply") }
            },
            dismissButton = {
                TextButton(onClick = {
                    onQuickAction(dev, "volume_mute", emptyMap())
                    volumeTarget = null
                }) { Text("Mute Toggle") }
            }
        )
    }

    // Open app dialog
    openAppTarget?.let { dev ->
        AlertDialog(
            onDismissRequest = { openAppTarget = null },
            title = { Text("Open App on ${dev.name}") },
            text = {
                OutlinedTextField(
                    value = appNameDraft,
                    onValueChange = { appNameDraft = it },
                    label = { Text("App name (e.g. Spotify, Chrome)") },
                    singleLine = true
                )
            },
            confirmButton = {
                Button(onClick = {
                    if (appNameDraft.isNotBlank()) {
                        onQuickAction(dev, "open_app", mapOf("app_name" to appNameDraft.trim()))
                    }
                    openAppTarget = null
                }) { Text("Open") }
            },
            dismissButton = {
                TextButton(onClick = { openAppTarget = null }) { Text("Cancel") }
            }
        )
    }

    // Screenshot preview modal
    previewUrl?.let { url ->
        ZoomableImageDialog(
            imageUrl = url,
            base64 = null,
            onSave = { onSavePreview(url) },
            onDismiss = onDismissPreview
        )
    }
}

private fun formatEpoch(epochSec: Double): String {
    if (epochSec <= 0.0) return "never"
    val df = SimpleDateFormat("MMM d, HH:mm", Locale.getDefault())
    return df.format(Date((epochSec * 1000).toLong()))
}
