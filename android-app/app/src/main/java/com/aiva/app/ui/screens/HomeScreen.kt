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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.CameraAlt
import androidx.compose.material.icons.filled.Computer
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.aiva.app.data.model.DeviceDto
import com.aiva.app.data.ws.WsConnectionState
import com.aiva.app.ui.components.AivaLogoMark
import com.aiva.app.ui.components.VoiceUiState
import com.aiva.app.ui.theme.LocalAivaColors

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun HomeScreen(
    userName: String,
    wsState: WsConnectionState,
    voiceState: VoiceUiState,
    devices: List<DeviceDto>,
    quickBanner: String,
    onQuickAction: (DeviceDto, String) -> Unit,
    onOpenChatWithPrompt: (String) -> Unit,
    onMicClick: () -> Unit,
    onGoDevices: () -> Unit
) {
    val colors = LocalAivaColors.current
    var promptText by remember { mutableStateOf("") }
    val pcDevice = devices.firstOrNull { !it.platform.equals("android", ignoreCase = true) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(20.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(18.dp)
    ) {
        Column(
            modifier = Modifier.widthIn(max = 760.dp).fillMaxWidth(),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            AivaLogoMark(voiceState = voiceState, size = 68.dp)
            Text(
                text = if (userName.isNotBlank()) "Hello, $userName" else "AIVA",
                style = MaterialTheme.typography.headlineMedium,
                color = colors.textPrimary
            )
            Surface(
                shape = RoundedCornerShape(20.dp),
                color = if (wsState == WsConnectionState.CONNECTED) colors.onlineSoftSurface else colors.bgSubtle
            ) {
                Text(
                    text = when (wsState) {
                        WsConnectionState.CONNECTED -> "Phone connected via WSS"
                        WsConnectionState.CONNECTING, WsConnectionState.RECONNECTING -> "Connecting to AIVA cloud..."
                        else -> "Reconnecting..."
                    },
                    style = MaterialTheme.typography.labelMedium,
                    color = if (wsState == WsConnectionState.CONNECTED) colors.statusOnline else colors.textSecondary,
                    modifier = Modifier.padding(horizontal = 14.dp, vertical = 6.dp)
                )
            }

            if (quickBanner.isNotBlank()) {
                Card(
                    colors = CardDefaults.cardColors(containerColor = colors.coralSoftSurface),
                    shape = RoundedCornerShape(14.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(
                        text = quickBanner,
                        style = MaterialTheme.typography.bodyMedium,
                        color = colors.coralSoftForeground,
                        modifier = Modifier.padding(12.dp)
                    )
                }
            }

            // Command Bar
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                OutlinedTextField(
                    value = promptText,
                    onValueChange = { promptText = it },
                    placeholder = { Text("Ask AIVA or control your laptop...") },
                    shape = RoundedCornerShape(28.dp),
                    singleLine = true,
                    modifier = Modifier.weight(1f)
                )
                FilledIconButton(
                    onClick = onMicClick,
                    colors = IconButtonDefaults.filledIconButtonColors(
                        containerColor = if (voiceState == VoiceUiState.LISTENING) colors.sunCoral else colors.bgSubtle,
                        contentColor = if (voiceState == VoiceUiState.LISTENING) colors.accentText else colors.textPrimary
                    )
                ) {
                    Icon(Icons.Default.Mic, contentDescription = "Voice")
                }
                FilledIconButton(
                    onClick = {
                        if (promptText.isNotBlank()) {
                            val q = promptText.trim()
                            promptText = ""
                            onOpenChatWithPrompt(q)
                        }
                    },
                    colors = IconButtonDefaults.filledIconButtonColors(
                        containerColor = colors.accentBrown,
                        contentColor = colors.accentText
                    )
                ) {
                    Icon(Icons.AutoMirrored.Filled.Send, contentDescription = "Send")
                }
            }

            // Target PC Card
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(20.dp),
                colors = CardDefaults.cardColors(containerColor = colors.bgCard),
                border = BorderStroke(1.dp, colors.borderCard)
            ) {
                Column(modifier = Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.Computer, contentDescription = null, tint = colors.accentBrown)
                            Column {
                                Text(
                                    text = pcDevice?.name ?: "No Windows PC linked yet",
                                    style = MaterialTheme.typography.titleMedium,
                                    color = colors.textPrimary
                                )
                                Text(
                                    text = if (pcDevice != null) {
                                        val lockLabel = when (pcDevice.state?.locked) {
                                            true -> "Locked"
                                            false -> "Unlocked"
                                            null -> "Unknown lock"
                                        }
                                        val bat = pcDevice.state?.battery?.percent?.let { " · Battery $it%" }.orEmpty()
                                        "${if (pcDevice.isOnline) "Online" else "Offline"} · $lockLabel$bat"
                                    } else {
                                        "Sign in on AIVA Desktop to connect your laptop."
                                    },
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = colors.textSecondary
                                )
                            }
                        }
                        Button(
                            onClick = onGoDevices,
                            shape = RoundedCornerShape(20.dp),
                            colors = ButtonDefaults.buttonColors(containerColor = colors.bgSubtle, contentColor = colors.textPrimary)
                        ) {
                            Text("Manage")
                        }
                    }

                    if (pcDevice != null) {
                        FlowRow(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            AssistChip(
                                onClick = { onQuickAction(pcDevice, "lock_screen") },
                                label = { Text("Lock Laptop") },
                                leadingIcon = { Icon(Icons.Default.Lock, null) }
                            )
                            AssistChip(
                                onClick = { onQuickAction(pcDevice, "take_screenshot") },
                                label = { Text("Screenshot") },
                                leadingIcon = { Icon(Icons.Default.CameraAlt, null) }
                            )
                            AssistChip(
                                onClick = { onQuickAction(pcDevice, "get_system_status") },
                                label = { Text("System Status") },
                                leadingIcon = { Icon(Icons.Default.Info, null) }
                            )
                        }
                    }
                }
            }

            // Natural language prompt examples
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(20.dp),
                colors = CardDefaults.cardColors(containerColor = colors.bgCard),
                border = BorderStroke(1.dp, colors.borderSubtle)
            ) {
                Column(modifier = Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Try saying or typing", fontWeight = FontWeight.SemiBold, color = colors.textPrimary)
                    listOf(
                        "Aiva, lock my laptop",
                        "Take a screenshot of my laptop and send it to me",
                        "Screenshot my laptop and send it on WhatsApp",
                        "Open Spotify on my laptop"
                    ).forEach { suggestion ->
                        AssistChip(
                            onClick = { onOpenChatWithPrompt(suggestion) },
                            label = { Text(suggestion) }
                        )
                    }
                }
            }
            Spacer(modifier = Modifier.height(12.dp))
        }
    }
}
