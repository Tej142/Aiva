package com.aiva.app.ui.screens

import android.graphics.BitmapFactory
import android.util.Base64
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.automirrored.filled.VolumeOff
import androidx.compose.material.icons.automirrored.filled.VolumeUp
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.DeleteOutline
import androidx.compose.material.icons.filled.Download
import androidx.compose.material.icons.filled.GraphicEq
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import coil.compose.AsyncImage
import com.aiva.app.ui.components.AivaLogoMark
import com.aiva.app.ui.components.VoiceUiState
import com.aiva.app.ui.theme.LocalAivaColors
import com.aiva.app.ui.viewmodel.ChatUiMessage

private data class ZoomImageTarget(
    val url: String? = null,
    val base64: String? = null,
    val filename: String = "AIVA_capture.jpg"
)

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ChatScreen(
    messages: List<ChatUiMessage>,
    streamingContent: String,
    activeToolChip: String,
    isSending: Boolean,
    voiceState: VoiceUiState,
    liveTranscript: String,
    handsFree: Boolean,
    speakReplies: Boolean,
    saveFeedback: String,
    resolveUrl: (com.aiva.app.data.model.ArtifactDto) -> String,
    onSendText: (String) -> Unit,
    onMicClick: () -> Unit,
    onToggleHandsFree: () -> Unit,
    onToggleSpeakReplies: () -> Unit,
    onBargeInStop: () -> Unit,
    onClearHistory: () -> Unit,
    onSaveImage: (url: String?, base64: String?, filename: String) -> Unit,
    onDismissFeedback: () -> Unit
) {
    val colors = LocalAivaColors.current
    var draft by remember { mutableStateOf("") }
    var zoomTarget by remember { mutableStateOf<ZoomImageTarget?>(null) }
    val listState = rememberLazyListState()

    LaunchedEffect(messages.size, streamingContent) {
        if (messages.isNotEmpty()) {
            listState.animateScrollToItem(messages.size - 1)
        }
    }

    Column(modifier = Modifier.fillMaxSize()) {
        // Top status & voice bar
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 8.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AivaLogoMark(voiceState = voiceState, size = 28.dp)
                Text(
                    text = when (voiceState) {
                        VoiceUiState.LISTENING -> "Listening..."
                        VoiceUiState.THINKING -> "Thinking..."
                        VoiceUiState.SPEAKING -> "Speaking..."
                        VoiceUiState.IDLE -> "Chat with AIVA"
                    },
                    style = MaterialTheme.typography.titleMedium,
                    color = colors.textPrimary
                )
            }
            Row(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically) {
                FilterChip(
                    selected = handsFree,
                    onClick = onToggleHandsFree,
                    label = { Text("Hands-Free") },
                    leadingIcon = { Icon(Icons.Default.GraphicEq, null, modifier = Modifier.size(16.dp)) }
                )
                IconButton(onClick = onToggleSpeakReplies) {
                    Icon(
                        imageVector = if (speakReplies) Icons.AutoMirrored.Filled.VolumeUp else Icons.AutoMirrored.Filled.VolumeOff,
                        contentDescription = "Toggle spoken replies",
                        tint = colors.accentBrown
                    )
                }
                IconButton(onClick = onClearHistory) {
                    Icon(Icons.Default.DeleteOutline, contentDescription = "Clear history", tint = colors.textMuted)
                }
            }
        }

        if (saveFeedback.isNotBlank()) {
            Surface(
                color = colors.bgSubtle,
                modifier = Modifier.fillMaxWidth().clickable { onDismissFeedback() }
            ) {
                Text(
                    text = saveFeedback,
                    style = MaterialTheme.typography.bodyMedium,
                    color = colors.textPrimary,
                    modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp)
                )
            }
        }

        if (voiceState == VoiceUiState.LISTENING && liveTranscript.isNotBlank()) {
            Surface(color = colors.coralSoftSurface, modifier = Modifier.fillMaxWidth()) {
                Text(
                    text = "Heard: $liveTranscript",
                    style = MaterialTheme.typography.bodyMedium,
                    color = colors.coralSoftForeground,
                    modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp)
                )
            }
        }

        // Message list
        LazyColumn(
            state = listState,
            modifier = Modifier.weight(1f).fillMaxWidth().padding(horizontal = 14.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            if (messages.isEmpty() && !isSending) {
                item {
                    Box(modifier = Modifier.fillParentMaxSize(), contentAlignment = Alignment.Center) {
                        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            AivaLogoMark(size = 56.dp)
                            Text("Ask AIVA anything or control your PC", color = colors.textSecondary)
                        }
                    }
                }
            }

            items(messages, key = { it.id }) { msg ->
                val isUser = msg.role == "user"
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = if (isUser) Arrangement.End else Arrangement.Start
                ) {
                    Card(
                        modifier = Modifier.widthIn(max = 520.dp),
                        shape = RoundedCornerShape(18.dp),
                        colors = CardDefaults.cardColors(containerColor = if (isUser) colors.userBubble else colors.bgCard),
                        border = BorderStroke(1.dp, if (isUser) colors.borderCard else colors.borderSubtle)
                    ) {
                        Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            if (msg.tools.isNotEmpty()) {
                                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                    msg.tools.distinct().forEach { tool ->
                                        Surface(shape = RoundedCornerShape(12.dp), color = colors.bgSubtle) {
                                            Text(
                                                text = tool,
                                                style = MaterialTheme.typography.labelMedium,
                                                color = colors.textSecondary,
                                                modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp)
                                            )
                                        }
                                    }
                                }
                            }
                            Text(
                                text = msg.content,
                                style = MaterialTheme.typography.bodyLarge,
                                color = colors.textPrimary
                            )

                            msg.artifacts.filter { it.mimeType.startsWith("image/") }.forEach { art ->
                                val fullUrl = resolveUrl(art)
                                AsyncImage(
                                    model = fullUrl,
                                    contentDescription = art.filename,
                                    contentScale = ContentScale.Crop,
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .heightIn(max = 240.dp)
                                        .clip(RoundedCornerShape(12.dp))
                                        .clickable {
                                            zoomTarget = ZoomImageTarget(url = fullUrl, filename = art.filename.ifBlank { "AIVA_${art.id}.jpg" })
                                        }
                                )
                            }

                            if (!msg.screenshotBase64.isNullOrBlank() && msg.artifacts.none { it.mimeType.startsWith("image/") }) {
                                val bmp = remember(msg.screenshotBase64) {
                                    runCatching {
                                        val bytes = Base64.decode(msg.screenshotBase64, Base64.DEFAULT)
                                        BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
                                    }.getOrNull()
                                }
                                if (bmp != null) {
                                    Image(
                                        bitmap = bmp,
                                        contentDescription = "Screenshot",
                                        contentScale = ContentScale.Crop,
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .heightIn(max = 240.dp)
                                            .clip(RoundedCornerShape(12.dp))
                                            .clickable {
                                                zoomTarget = ZoomImageTarget(base64 = msg.screenshotBase64, filename = "AIVA_screen.jpg")
                                            }
                                    )
                                }
                            }
                        }
                    }
                }
            }

            if (isSending) {
                item {
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (activeToolChip.isNotBlank()) {
                            AssistChip(onClick = {}, label = { Text(activeToolChip) })
                        }
                        if (streamingContent.isNotBlank()) {
                            Card(
                                modifier = Modifier.widthIn(max = 520.dp),
                                shape = RoundedCornerShape(18.dp),
                                colors = CardDefaults.cardColors(containerColor = colors.bgCard),
                                border = BorderStroke(1.dp, colors.borderSubtle)
                            ) {
                                Text(
                                    text = streamingContent,
                                    style = MaterialTheme.typography.bodyLarge,
                                    color = colors.textPrimary,
                                    modifier = Modifier.padding(14.dp)
                                )
                            }
                        }
                    }
                }
            }
        }

        // Composer bar
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            OutlinedTextField(
                value = draft,
                onValueChange = { draft = it },
                placeholder = { Text("Message AIVA...") },
                shape = RoundedCornerShape(28.dp),
                maxLines = 3,
                modifier = Modifier.weight(1f)
            )
            if (isSending || voiceState == VoiceUiState.SPEAKING) {
                FilledIconButton(
                    onClick = onBargeInStop,
                    colors = IconButtonDefaults.filledIconButtonColors(
                        containerColor = colors.statusError,
                        contentColor = Color.White
                    )
                ) {
                    Icon(Icons.Default.Stop, contentDescription = "Stop")
                }
            }
            FilledIconButton(
                onClick = onMicClick,
                colors = IconButtonDefaults.filledIconButtonColors(
                    containerColor = if (voiceState == VoiceUiState.LISTENING) colors.sunCoral else colors.bgSubtle,
                    contentColor = if (voiceState == VoiceUiState.LISTENING) colors.accentText else colors.textPrimary
                )
            ) {
                Icon(Icons.Default.Mic, contentDescription = "Voice input")
            }
            FilledIconButton(
                onClick = {
                    val clean = draft.trim()
                    if (clean.isNotBlank()) {
                        draft = ""
                        onSendText(clean)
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
    }

    // Tap-to-zoom fullscreen dialog + Save button
    zoomTarget?.let { target ->
        ZoomableImageDialog(
            imageUrl = target.url,
            base64 = target.base64,
            onSave = {
                onSaveImage(target.url, target.base64, target.filename)
            },
            onDismiss = { zoomTarget = null }
        )
    }
}

@Composable
fun ZoomableImageDialog(
    imageUrl: String?,
    base64: String?,
    onSave: () -> Unit,
    onDismiss: () -> Unit
) {
    var scale by remember { mutableFloatStateOf(1f) }
    var offsetX by remember { mutableFloatStateOf(0f) }
    var offsetY by remember { mutableFloatStateOf(0f) }

    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false)
    ) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(Color.Black.copy(alpha = 0.92f))
                .pointerInput(Unit) {
                    detectTransformGestures { _, pan, zoom, _ ->
                        scale = (scale * zoom).coerceIn(1f, 5f)
                        if (scale > 1f) {
                            offsetX += pan.x
                            offsetY += pan.y
                        } else {
                            offsetX = 0f
                            offsetY = 0f
                        }
                    }
                }
        ) {
            val imgMod = Modifier
                .align(Alignment.Center)
                .fillMaxWidth()
                .graphicsLayer(
                    scaleX = scale,
                    scaleY = scale,
                    translationX = offsetX,
                    translationY = offsetY
                )

            if (!imageUrl.isNullOrBlank()) {
                AsyncImage(model = imageUrl, contentDescription = "Zoomed screenshot", modifier = imgMod)
            } else if (!base64.isNullOrBlank()) {
                val bmp = remember(base64) {
                    val b = Base64.decode(base64, Base64.DEFAULT)
                    BitmapFactory.decodeByteArray(b, 0, b.size)?.asImageBitmap()
                }
                if (bmp != null) {
                    Image(bitmap = bmp, contentDescription = "Zoomed screenshot", modifier = imgMod)
                }
            }

            Row(
                modifier = Modifier
                    .align(Alignment.TopEnd)
                    .padding(16.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                FilledIconButton(onClick = onSave) {
                    Icon(Icons.Default.Download, contentDescription = "Save to gallery")
                }
                FilledIconButton(onClick = onDismiss) {
                    Icon(Icons.Default.Close, contentDescription = "Close")
                }
            }
        }
    }
}
