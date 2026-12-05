package com.aiva.app.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.FolderOpen
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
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
import com.aiva.app.BuildConfig
import com.aiva.app.data.model.DeviceToolCatalogGroupDto
import com.aiva.app.data.model.DeviceToolSchemaDto
import com.aiva.app.data.model.ReminderDto
import com.aiva.app.data.model.UserProfileDto
import com.aiva.app.ui.theme.LocalAivaColors
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

@Composable
fun AutomationScreen(
    reminders: List<ReminderDto>,
    onCreateReminder: (text: String, minutes: Int) -> Unit,
    onDeleteReminder: (String) -> Unit,
    onRefresh: () -> Unit
) {
    val colors = LocalAivaColors.current
    var text by remember { mutableStateOf("") }
    var minutes by remember { mutableStateOf("15") }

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
                    Text("Automation & Reminders", style = MaterialTheme.typography.headlineMedium, color = colors.textPrimary)
                    Text("Scheduled reminders & chained tasks", style = MaterialTheme.typography.bodyMedium, color = colors.textSecondary)
                }
                IconButton(onClick = onRefresh) {
                    Icon(Icons.Default.Refresh, contentDescription = "Refresh", tint = colors.accentBrown)
                }
            }
        }

        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(18.dp),
                colors = CardDefaults.cardColors(containerColor = colors.bgCard),
                border = BorderStroke(1.dp, colors.borderCard)
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text("New Reminder", fontWeight = FontWeight.SemiBold, color = colors.textPrimary)
                    OutlinedTextField(
                        value = text,
                        onValueChange = { text = it },
                        label = { Text("Reminder text") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        OutlinedTextField(
                            value = minutes,
                            onValueChange = { minutes = it.filter(Char::isDigit) },
                            label = { Text("In minutes") },
                            singleLine = true,
                            modifier = Modifier.weight(1f)
                        )
                        Button(
                            onClick = {
                                val mins = minutes.toIntOrNull() ?: 15
                                if (text.isNotBlank()) {
                                    onCreateReminder(text, mins)
                                    text = ""
                                }
                            },
                            shape = RoundedCornerShape(20.dp),
                            colors = ButtonDefaults.buttonColors(containerColor = colors.accentBrown, contentColor = colors.accentText)
                        ) {
                            Icon(Icons.Default.Add, null)
                            Text(" Add")
                        }
                    }
                }
            }
        }

        if (reminders.isEmpty()) {
            item {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(16.dp),
                    colors = CardDefaults.cardColors(containerColor = colors.bgCard)
                ) {
                    Text(
                        text = "No scheduled reminders yet. You can also ask AIVA in Chat to schedule routines.",
                        modifier = Modifier.padding(16.dp),
                        color = colors.textSecondary
                    )
                }
            }
        }

        items(reminders, key = { it.id }) { rem ->
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp),
                colors = CardDefaults.cardColors(containerColor = colors.bgCard),
                border = BorderStroke(1.dp, colors.borderSubtle)
            ) {
                Row(
                    modifier = Modifier.padding(14.dp).fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(rem.text, fontWeight = FontWeight.SemiBold, color = colors.textPrimary)
                        val dt = SimpleDateFormat("MMM d, HH:mm", Locale.getDefault()).format(Date((rem.dueAt * 1000).toLong()))
                        Text("${rem.status} · Due $dt", style = MaterialTheme.typography.bodyMedium, color = colors.textMuted)
                    }
                    IconButton(onClick = { onDeleteReminder(rem.id) }) {
                        Icon(Icons.Default.Delete, contentDescription = "Delete reminder", tint = colors.textMuted)
                    }
                }
            }
        }
        item { Spacer(modifier = Modifier.height(16.dp)) }
    }
}

@Composable
fun ToolsScreen(
    cloudTools: List<DeviceToolSchemaDto>,
    deviceTools: List<DeviceToolCatalogGroupDto>,
    onRefresh: () -> Unit,
    onTryInChat: (String) -> Unit
) {
    val colors = LocalAivaColors.current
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
                    Text("Live Tool Registry", style = MaterialTheme.typography.headlineMedium, color = colors.textPrimary)
                    Text("Cloud & online device tools advertised to AIVA", style = MaterialTheme.typography.bodyMedium, color = colors.textSecondary)
                }
                IconButton(onClick = onRefresh) {
                    Icon(Icons.Default.Refresh, contentDescription = "Refresh", tint = colors.accentBrown)
                }
            }
        }

        deviceTools.forEach { group ->
            item {
                Text("${group.deviceName} (${group.platform})", style = MaterialTheme.typography.titleMedium, color = colors.accentBrown)
            }
            items(group.tools, key = { "${group.deviceId}_${it.name}" }) { tool ->
                ToolSchemaCard(tool = tool, onTry = { onTryInChat("Use ${tool.name} on ${group.deviceName}") })
            }
        }

        if (cloudTools.isNotEmpty()) {
            item {
                Text("Cloud Agent Tools", style = MaterialTheme.typography.titleMedium, color = colors.accentBrown)
            }
            items(cloudTools, key = { "cloud_${it.name}" }) { tool ->
                ToolSchemaCard(tool = tool, onTry = { onTryInChat("Help me with ${tool.name}") })
            }
        }
        item { Spacer(modifier = Modifier.height(16.dp)) }
    }
}

@Composable
private fun ToolSchemaCard(tool: DeviceToolSchemaDto, onTry: () -> Unit) {
    val colors = LocalAivaColors.current
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = colors.bgCard),
        border = BorderStroke(1.dp, colors.borderSubtle)
    ) {
        Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(tool.name, fontWeight = FontWeight.SemiBold, color = colors.textPrimary)
                Surface(shape = RoundedCornerShape(10.dp), color = colors.bgSubtle) {
                    Text(
                        text = tool.dangerLevel,
                        style = MaterialTheme.typography.labelMedium,
                        color = colors.textSecondary,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp)
                    )
                }
            }
            if (tool.description.isNotBlank()) {
                Text(tool.description, style = MaterialTheme.typography.bodyMedium, color = colors.textSecondary)
            }
            OutlinedButton(onClick = onTry, shape = RoundedCornerShape(18.dp)) {
                Text("Use in Chat")
            }
        }
    }
}

@Composable
fun ProjectsScreen(
    onOpenChat: () -> Unit,
    onOpenDiscovery: () -> Unit
) {
    val colors = LocalAivaColors.current
    Column(
        modifier = Modifier.fillMaxSize().padding(24.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center
    ) {
        Card(
            shape = RoundedCornerShape(22.dp),
            colors = CardDefaults.cardColors(containerColor = colors.bgCard),
            border = BorderStroke(1.dp, colors.borderCard)
        ) {
            Column(
                modifier = Modifier.padding(24.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                Icon(Icons.Default.FolderOpen, contentDescription = null, tint = colors.accentBrown)
                Text("Projects", style = MaterialTheme.typography.titleLarge, color = colors.textPrimary)
                Text(
                    text = "Shared project workspaces are not exposed on the cloud API yet. Use Chat or Discovery Mode to organize research and tasks right now.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = colors.textSecondary
                )
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    Button(
                        onClick = onOpenChat,
                        shape = RoundedCornerShape(20.dp),
                        colors = ButtonDefaults.buttonColors(containerColor = colors.accentBrown, contentColor = colors.accentText)
                    ) { Text("Open Chat") }
                    OutlinedButton(onClick = onOpenDiscovery, shape = RoundedCornerShape(20.dp)) {
                        Text("Discovery")
                    }
                }
            }
        }
    }
}

@Composable
fun SettingsScreen(
    user: UserProfileDto?,
    isDarkTheme: Boolean,
    speakReplies: Boolean,
    serverUrl: String,
    onToggleTheme: () -> Unit,
    onToggleSpeakReplies: () -> Unit,
    onSaveServerUrl: (String) -> Unit,
    onRequestMicAndNotifications: () -> Unit,
    onLogout: () -> Unit
) {
    val colors = LocalAivaColors.current
    var urlDraft by remember(serverUrl) { mutableStateOf(serverUrl) }
    var savedMsg by remember { mutableStateOf("") }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        Text("Settings", style = MaterialTheme.typography.headlineMedium, color = colors.textPrimary)

        Card(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(18.dp),
            colors = CardDefaults.cardColors(containerColor = colors.bgCard),
            border = BorderStroke(1.dp, colors.borderCard)
        ) {
            Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("Account", fontWeight = FontWeight.SemiBold, color = colors.textPrimary)
                Text("Name: ${user?.name?.ifBlank { "Not set" } ?: "—"}", color = colors.textSecondary)
                Text("Email: ${user?.email ?: "—"}", color = colors.textSecondary)
                Text("WhatsApp Linked: ${if (user?.whatsappLinked == true) user.verifiedPhoneMasked else "No"}", color = colors.textSecondary)
            }
        }

        Card(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(18.dp),
            colors = CardDefaults.cardColors(containerColor = colors.bgCard),
            border = BorderStroke(1.dp, colors.borderCard)
        ) {
            Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column {
                        Text("Dark Theme", fontWeight = FontWeight.SemiBold, color = colors.textPrimary)
                        Text("Warm plum-charcoal palette", style = MaterialTheme.typography.bodyMedium, color = colors.textSecondary)
                    }
                    Switch(checked = isDarkTheme, onCheckedChange = { onToggleTheme() })
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column {
                        Text("Spoken Replies", fontWeight = FontWeight.SemiBold, color = colors.textPrimary)
                        Text("Play Edge Neural TTS audio in chat", style = MaterialTheme.typography.bodyMedium, color = colors.textSecondary)
                    }
                    Switch(checked = speakReplies, onCheckedChange = { onToggleSpeakReplies() })
                }
                OutlinedButton(onClick = onRequestMicAndNotifications, shape = RoundedCornerShape(20.dp)) {
                    Text("Check Microphone & Notification Permissions")
                }
            }
        }

        Card(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(18.dp),
            colors = CardDefaults.cardColors(containerColor = colors.bgCard),
            border = BorderStroke(1.dp, colors.borderCard)
        ) {
            Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("Backend Connection", fontWeight = FontWeight.SemiBold, color = colors.textPrimary)
                OutlinedTextField(
                    value = urlDraft,
                    onValueChange = { urlDraft = it },
                    label = { Text(if (BuildConfig.DEBUG) "Server URL (HTTPS or dev HTTP)" else "Server URL (HTTPS required)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                Button(
                    onClick = {
                        onSaveServerUrl(urlDraft)
                        savedMsg = "Saved endpoint configuration."
                    },
                    shape = RoundedCornerShape(20.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = colors.accentBrown, contentColor = colors.accentText)
                ) {
                    Text("Save Server URL")
                }
                if (savedMsg.isNotBlank()) {
                    Text(savedMsg, color = colors.statusOnline)
                }
            }
        }

        Button(
            onClick = onLogout,
            modifier = Modifier.fillMaxWidth().height(50.dp),
            shape = RoundedCornerShape(25.dp),
            colors = ButtonDefaults.buttonColors(containerColor = colors.statusError)
        ) {
            Text("Sign Out")
        }
    }
}
