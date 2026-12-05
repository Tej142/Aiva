package com.aiva.app.ui.viewmodel

import android.content.Context
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.aiva.app.core.media.ImageSaveHelper
import com.aiva.app.core.security.SecureTokenStore
import com.aiva.app.core.voice.VoiceController
import com.aiva.app.data.local.AivaDatabase
import com.aiva.app.data.local.ChatMessageEntity
import com.aiva.app.data.model.ArtifactDto
import com.aiva.app.data.remote.AivaApiService
import com.aiva.app.data.remote.ChatStreamEvent
import com.aiva.app.data.remote.SseChatClient
import com.aiva.app.ui.components.VoiceUiState
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import dagger.hilt.android.lifecycle.HiltViewModel
import dagger.hilt.android.qualifiers.ApplicationContext
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import java.util.UUID
import javax.inject.Inject

data class ChatUiMessage(
    val id: String,
    val role: String,
    val content: String,
    val tools: List<String> = emptyList(),
    val artifacts: List<ArtifactDto> = emptyList(),
    val screenshotBase64: String? = null
)

@HiltViewModel
class ChatViewModel @Inject constructor(
    @ApplicationContext private val context: Context,
    private val api: AivaApiService,
    private val sseClient: SseChatClient,
    private val db: AivaDatabase,
    private val tokenStore: SecureTokenStore,
    private val okHttpClient: OkHttpClient,
    private val gson: Gson,
    val voiceController: VoiceController
) : ViewModel() {

    private val _streamingContent = MutableStateFlow("")
    val streamingContent: StateFlow<String> = _streamingContent.asStateFlow()

    private val _activeToolChip = MutableStateFlow("")
    val activeToolChip: StateFlow<String> = _activeToolChip.asStateFlow()

    private val _isSending = MutableStateFlow(false)
    val isSending: StateFlow<Boolean> = _isSending.asStateFlow()

    private val _speakReplies = MutableStateFlow(true)
    val speakReplies: StateFlow<Boolean> = _speakReplies.asStateFlow()

    private val _saveFeedback = MutableStateFlow("")
    val saveFeedback: StateFlow<String> = _saveFeedback.asStateFlow()

    val voiceState: StateFlow<VoiceUiState> = voiceController.voiceState
    val liveTranscript: StateFlow<String> = voiceController.liveTranscript
    val handsFreeEnabled: StateFlow<Boolean> = voiceController.handsFreeEnabled

    private var activeStreamJob: Job? = null

    val messages: StateFlow<List<ChatUiMessage>> = run {
        val uid = tokenStore.load().userId
        db.chatDao().observeForUser(uid)
            .map { entities -> entities.map { it.toUi() } }
            .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5000), emptyList())
    }

    init {
        voiceController.setCallbacks(
            onTranscript = { text -> sendMessage(text, fromVoice = true) },
            onReplyAudioDone = {
                if (voiceController.handsFreeEnabled.value) {
                    voiceController.startListening()
                }
            }
        )
        loadHistory()
    }

    fun toggleSpeakReplies() {
        _speakReplies.value = !_speakReplies.value
    }

    fun toggleHandsFree() {
        val next = !voiceController.handsFreeEnabled.value
        voiceController.setHandsFree(next)
        if (next) {
            voiceController.startListening()
        }
    }

    fun onMicTapped() {
        if (_isSending.value || voiceState.value == VoiceUiState.SPEAKING) {
            bargeIn()
            voiceController.startListening()
        } else {
            voiceController.startListening()
        }
    }

    fun bargeIn() {
        activeStreamJob?.cancel()
        activeStreamJob = null
        _isSending.value = false
        _activeToolChip.value = ""
        voiceController.bargeInStopAll()
    }

    fun loadHistory() {
        val uid = tokenStore.load().userId
        if (uid.isBlank()) return
        viewModelScope.launch {
            runCatching {
                val resp = api.getHistory()
                if (resp.isSuccessful) {
                    val items = resp.body()?.history.orEmpty()
                    if (items.isNotEmpty()) {
                        val mapped = items.map { h ->
                            ChatMessageEntity(
                                id = h.id.ifBlank { UUID.randomUUID().toString() },
                                userId = uid,
                                role = h.role,
                                content = h.message,
                                createdAt = (h.createdAt * 1000).toLong()
                            )
                        }
                        db.chatDao().upsertAll(mapped)
                    }
                }
            }
        }
    }

    fun clearHistory() {
        val uid = tokenStore.load().userId
        if (uid.isBlank()) return
        viewModelScope.launch {
            runCatching { api.clearHistory() }
            db.chatDao().clearForUser(uid)
        }
    }

    fun sendMessage(rawText: String, fromVoice: Boolean = false) {
        val text = rawText.trim()
        val uid = tokenStore.load().userId
        if (text.isBlank() || uid.isBlank()) return

        activeStreamJob?.cancel()
        voiceController.bargeInStopAll()

        viewModelScope.launch {
            val userMsg = ChatMessageEntity(
                id = UUID.randomUUID().toString(),
                userId = uid,
                role = "user",
                content = text,
                createdAt = System.currentTimeMillis()
            )
            db.chatDao().upsert(userMsg)
        }

        val wantAudio = _speakReplies.value || fromVoice || voiceController.handsFreeEnabled.value
        _isSending.value = true
        _streamingContent.value = ""
        _activeToolChip.value = "Thinking..."
        if (wantAudio) {
            voiceController.setThinking()
        }

        var audioStreamStarted = false
        activeStreamJob = viewModelScope.launch {
            try {
                sseClient.streamChat(text, sessionId = "android_$uid", includeAudio = wantAudio)
                    .collect { ev ->
                        when (ev) {
                            is ChatStreamEvent.Status -> {
                                _activeToolChip.value = humanizeProgressLabel(ev.text)
                            }
                            is ChatStreamEvent.Tool -> {
                                _activeToolChip.value = humanizeToolProgress(ev.name)
                            }
                            is ChatStreamEvent.Delta -> {
                                _streamingContent.value += ev.text
                            }
                            is ChatStreamEvent.DeltaReset -> {
                                _streamingContent.value = ""
                            }
                            is ChatStreamEvent.AudioChunk -> {
                                if (wantAudio) {
                                    if (!audioStreamStarted) {
                                        audioStreamStarted = true
                                        voiceController.beginAudioStream()
                                    }
                                    voiceController.enqueueAudioChunkBase64(ev.audioBase64)
                                }
                            }
                            is ChatStreamEvent.Final -> {
                                if (audioStreamStarted) voiceController.finishAudioStream()
                                else voiceController.setIdle()

                                val reply = ChatMessageEntity(
                                    id = UUID.randomUUID().toString(),
                                    userId = uid,
                                    role = "assistant",
                                    content = ev.response.ifBlank { _streamingContent.value.ifBlank { "Done." } },
                                    toolsJson = gson.toJson(ev.tools),
                                    artifactsJson = gson.toJson(ev.artifacts),
                                    screenshotBase64 = ev.screenshotBase64,
                                    createdAt = System.currentTimeMillis()
                                )
                                db.chatDao().upsert(reply)
                                _streamingContent.value = ""
                                _activeToolChip.value = ""
                                _isSending.value = false
                            }
                            is ChatStreamEvent.Error -> {
                                if (audioStreamStarted) voiceController.finishAudioStream()
                                else voiceController.setIdle()

                                db.chatDao().upsert(
                                    ChatMessageEntity(
                                        id = UUID.randomUUID().toString(),
                                        userId = uid,
                                        role = "assistant",
                                        content = "Connection issue: ${ev.message}",
                                        createdAt = System.currentTimeMillis()
                                    )
                                )
                                _streamingContent.value = ""
                                _activeToolChip.value = ""
                                _isSending.value = false
                            }
                        }
                    }
            } catch (ex: Exception) {
                if (audioStreamStarted) voiceController.finishAudioStream()
                else voiceController.setIdle()
                db.chatDao().upsert(
                    ChatMessageEntity(
                        id = UUID.randomUUID().toString(),
                        userId = uid,
                        role = "assistant",
                        content = "Could not reach AIVA server: ${ex.message ?: "offline"}",
                        createdAt = System.currentTimeMillis()
                    )
                )
                _streamingContent.value = ""
                _activeToolChip.value = ""
                _isSending.value = false
            }
        }
    }

    fun resolveArtifactFullUrl(artifact: ArtifactDto): String {
        val base = tokenStore.load().serverUrl.trimEnd('/')
        val path = artifact.signedUrl.ifBlank { artifact.url }
        return if (path.startsWith("http")) path else "$base$path"
    }

    fun saveImage(imageUrl: String?, base64: String?, filename: String = "AIVA_capture.jpg") {
        viewModelScope.launch {
            val res = ImageSaveHelper.saveToGallery(context, okHttpClient, imageUrl, base64, filename)
            _saveFeedback.value = res.getOrElse { it.message ?: "Failed saving image." }
        }
    }

    fun clearSaveFeedback() {
        _saveFeedback.value = ""
    }

    private fun ChatMessageEntity.toUi(): ChatUiMessage {
        val toolList: List<String> = runCatching {
            gson.fromJson<List<String>>(toolsJson, object : TypeToken<List<String>>() {}.type) ?: emptyList()
        }.getOrDefault(emptyList())
        val artList: List<ArtifactDto> = runCatching {
            gson.fromJson<List<ArtifactDto>>(artifactsJson, object : TypeToken<List<ArtifactDto>>() {}.type) ?: emptyList()
        }.getOrDefault(emptyList())
        return ChatUiMessage(
            id = id,
            role = role,
            content = content,
            tools = toolList,
            artifacts = artList,
            screenshotBase64 = screenshotBase64
        )
    }

    private fun humanizeProgressLabel(raw: String): String {
        val low = raw.lowercase()
        return when {
            low.contains("power") || low.contains("lock") -> "Locking laptop..."
            low.contains("screenshot") -> "Taking screenshot..."
            low.contains("whatsapp") -> "Sending WhatsApp..."
            low.contains("search") -> "Searching web..."
            else -> raw.replaceFirstChar { it.uppercase() }
        }
    }

    private fun humanizeToolProgress(toolName: String): String = when (toolName.lowercase()) {
        "power_control", "lock_screen" -> "Controlling PC power..."
        "screenshot", "take_screenshot" -> "Capturing laptop screen..."
        "open_apps_urls", "open_app", "open_url" -> "Opening on laptop..."
        "media_volume", "set_volume" -> "Adjusting laptop audio..."
        "device_info", "get_system_status" -> "Checking laptop status..."
        "whatsapp_send" -> "Sending on WhatsApp..."
        "web_research" -> "Researching..."
        else -> "Running $toolName..."
    }
}
