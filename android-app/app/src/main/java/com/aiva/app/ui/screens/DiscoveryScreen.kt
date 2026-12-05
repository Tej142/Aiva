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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.PushPin
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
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
import com.aiva.app.data.model.DiscoveryItemDto
import com.aiva.app.data.model.DiscoveryStatusDto
import com.aiva.app.data.model.DiscoveryTopicDto
import com.aiva.app.ui.theme.LocalAivaColors

@Composable
fun DiscoveryScreen(
    status: DiscoveryStatusDto,
    items: List<DiscoveryItemDto>,
    topics: List<DiscoveryTopicDto>,
    selectedTab: String,
    banner: String,
    onToggle: (Boolean) -> Unit,
    onRunNow: () -> Unit,
    onSelectTab: (String) -> Unit,
    onItemAction: (String, String) -> Unit,
    onAddTopic: (String) -> Unit,
    onDeleteTopic: (String) -> Unit
) {
    val colors = LocalAivaColors.current
    var newTopic by remember { mutableStateOf("") }

    LazyColumn(
        modifier = Modifier.fillMaxSize().padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item {
            Spacer(modifier = Modifier.height(8.dp))
            Card(
                modifier = Modifier.fillMaxWidth(),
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
                        Column {
                            Text("Discovery Mode", style = MaterialTheme.typography.titleLarge, color = colors.textPrimary)
                            Text(
                                text = "Saved today: ${status.itemsSavedToday} · Pending: ${status.counts["pending"] ?: 0} · Approved: ${status.counts["approved"] ?: 0}",
                                style = MaterialTheme.typography.bodyMedium,
                                color = colors.textSecondary
                            )
                        }
                        Switch(checked = status.enabled, onCheckedChange = onToggle)
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(
                            onClick = onRunNow,
                            shape = RoundedCornerShape(20.dp),
                            colors = ButtonDefaults.buttonColors(containerColor = colors.accentBrown, contentColor = colors.accentText)
                        ) {
                            Icon(Icons.Default.PlayArrow, null)
                            Text(" Run Now")
                        }
                    }
                    if (banner.isNotBlank()) {
                        Text(banner, style = MaterialTheme.typography.bodyMedium, color = colors.accentBrown)
                    }
                }
            }
        }

        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(selected = selectedTab == "pending", onClick = { onSelectTab("pending") }, label = { Text("Pending") })
                FilterChip(selected = selectedTab == "approved", onClick = { onSelectTab("approved") }, label = { Text("Approved") })
                FilterChip(selected = selectedTab == "topics", onClick = { onSelectTab("topics") }, label = { Text("Topics") })
            }
        }

        if (selectedTab == "topics") {
            item {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    OutlinedTextField(
                        value = newTopic,
                        onValueChange = { newTopic = it },
                        label = { Text("Add research topic") },
                        singleLine = true,
                        modifier = Modifier.weight(1f)
                    )
                    Button(
                        onClick = { onAddTopic(newTopic); newTopic = "" },
                        shape = RoundedCornerShape(20.dp)
                    ) {
                        Icon(Icons.Default.Add, contentDescription = "Add topic")
                    }
                }
            }
            items(topics, key = { it.id }) { t ->
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = CardDefaults.cardColors(containerColor = colors.bgCard),
                    border = BorderStroke(1.dp, colors.borderSubtle)
                ) {
                    Row(
                        modifier = Modifier.padding(12.dp).fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(t.topic, fontWeight = FontWeight.SemiBold, color = colors.textPrimary)
                            Text("Source: ${t.source} · Priority ${t.priority}", style = MaterialTheme.typography.labelMedium, color = colors.textMuted)
                        }
                        IconButton(onClick = { onDeleteTopic(t.id) }) {
                            Icon(Icons.Default.Delete, contentDescription = "Delete topic", tint = colors.textMuted)
                        }
                    }
                }
            }
        } else {
            if (items.isEmpty()) {
                item {
                    Card(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(16.dp),
                        colors = CardDefaults.cardColors(containerColor = colors.bgCard)
                    ) {
                        Text(
                            text = "No $selectedTab Discovery notes yet.",
                            modifier = Modifier.padding(16.dp),
                            color = colors.textSecondary
                        )
                    }
                }
            }
            items(items, key = { it.id }) { item ->
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(16.dp),
                    colors = CardDefaults.cardColors(containerColor = colors.bgCard),
                    border = BorderStroke(1.dp, colors.borderCard)
                ) {
                    Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text("${item.kind.uppercase()} · ${item.sourceDomain}", style = MaterialTheme.typography.labelMedium, color = colors.textMuted)
                        Text(item.title, style = MaterialTheme.typography.titleMedium, color = colors.textPrimary)
                        if (item.rule.isNotBlank()) {
                            Text(item.rule, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium, color = colors.accentBrown)
                        }
                        if (item.summary.isNotBlank()) {
                            Text(item.summary, style = MaterialTheme.typography.bodyMedium, color = colors.textSecondary)
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            if (item.status == "pending") {
                                Button(
                                    onClick = { onItemAction(item.id, "approve") },
                                    colors = ButtonDefaults.buttonColors(containerColor = colors.accentBrown, contentColor = colors.accentText)
                                ) {
                                    Icon(Icons.Default.Check, null)
                                    Text(" Approve")
                                }
                                OutlinedButton(onClick = { onItemAction(item.id, "reject") }) {
                                    Icon(Icons.Default.Close, null)
                                    Text(" Reject")
                                }
                            } else {
                                OutlinedButton(onClick = { onItemAction(item.id, if (item.pinned) "unpin" else "pin") }) {
                                    Icon(Icons.Default.PushPin, null)
                                    Text(if (item.pinned) " Unpin" else " Pin")
                                }
                            }
                        }
                    }
                }
            }
        }
        item { Spacer(modifier = Modifier.height(16.dp)) }
    }
}
