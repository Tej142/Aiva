package com.aiva.app.data.remote

import com.aiva.app.core.security.SecureTokenStore
import com.aiva.app.data.model.ArtifactDto
import com.aiva.app.data.model.ChatSourceDto
import com.google.gson.Gson
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.BufferedReader
import javax.inject.Inject
import javax.inject.Singleton

sealed class ChatStreamEvent {
    data class Status(val text: String) : ChatStreamEvent()
    data class Tool(val name: String, val status: String) : ChatStreamEvent()
    data class Delta(val text: String) : ChatStreamEvent()
    data object DeltaReset : ChatStreamEvent()
    data class AudioChunk(val index: Int, val text: String, val audioBase64: String) : ChatStreamEvent()
    data class Final(
        val response: String,
        val speechText: String,
        val tools: List<String>,
        val sources: List<ChatSourceDto>,
        val artifacts: List<ArtifactDto>,
        val screenshotBase64: String?
    ) : ChatStreamEvent()
    data class Error(val message: String) : ChatStreamEvent()
}

@Singleton
class SseChatClient @Inject constructor(
    private val okHttpClient: OkHttpClient,
    private val tokenStore: SecureTokenStore,
    private val gson: Gson
) {
    fun streamChat(
        message: String,
        sessionId: String = "android",
        includeAudio: Boolean = true
    ): Flow<ChatStreamEvent> = flow {
        val snap = tokenStore.load()
        val url = "${snap.serverUrl.trimEnd('/')}/api/chat/stream"
        val bodyJson = gson.toJson(
            mapOf(
                "message" to message,
                "session_id" to sessionId,
                "include_audio" to includeAudio
            )
        )
        val req = Request.Builder()
            .url(url)
            .post(bodyJson.toRequestBody("application/json".toMediaType()))
            .header("Accept", "text/event-stream")
            .build()

        okHttpClient.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) {
                emit(ChatStreamEvent.Error("Server returned HTTP ${resp.code}"))
                return@use
            }
            val source = resp.body?.charStream() ?: run {
                emit(ChatStreamEvent.Error("Empty stream body"))
                return@use
            }
            BufferedReader(source).use { reader ->
                var currentEvent = "message"
                val dataBuf = StringBuilder()
                while (true) {
                    val line = reader.readLine() ?: break
                    if (line.startsWith("event:")) {
                        currentEvent = line.substring(6).trim()
                    } else if (line.startsWith("data:")) {
                        dataBuf.append(line.substring(5).trim())
                    } else if (line.isBlank() && dataBuf.isNotEmpty()) {
                        val payload = dataBuf.toString()
                        dataBuf.clear()
                        parseSseEvent(currentEvent, payload)?.let { emit(it) }
                        currentEvent = "message"
                    }
                }
                if (dataBuf.isNotEmpty()) {
                    parseSseEvent(currentEvent, dataBuf.toString())?.let { emit(it) }
                }
            }
        }
    }.flowOn(Dispatchers.IO)

    private fun parseSseEvent(event: String, rawJson: String): ChatStreamEvent? {
        return try {
            val obj = JSONObject(rawJson)
            when (event) {
                "status" -> ChatStreamEvent.Status(obj.optString("status", "Working..."))
                "tool" -> ChatStreamEvent.Tool(obj.optString("name", ""), obj.optString("status", "ok"))
                "delta" -> ChatStreamEvent.Delta(obj.optString("delta", ""))
                "delta_reset" -> ChatStreamEvent.DeltaReset
                "audio_chunk" -> ChatStreamEvent.AudioChunk(
                    index = obj.optInt("index", 0),
                    text = obj.optString("text", ""),
                    audioBase64 = obj.optString("audio_base64", "")
                )
                "final" -> {
                    val tools = mutableListOf<String>()
                    obj.optJSONArray("tools")?.let { arr ->
                        for (i in 0 until arr.length()) tools.add(arr.optString(i))
                    }
                    val sources = mutableListOf<ChatSourceDto>()
                    obj.optJSONArray("sources")?.let { arr ->
                        for (i in 0 until arr.length()) {
                            val s = arr.optJSONObject(i) ?: continue
                            sources.add(ChatSourceDto(s.optString("title"), s.optString("url")))
                        }
                    }
                    val artifacts = mutableListOf<ArtifactDto>()
                    obj.optJSONArray("artifacts")?.let { arr ->
                        for (i in 0 until arr.length()) {
                            val a = arr.optJSONObject(i) ?: continue
                            artifacts.add(
                                ArtifactDto(
                                    id = a.optString("id"),
                                    filename = a.optString("filename"),
                                    mimeType = a.optString("mime_type"),
                                    sizeBytes = a.optLong("size_bytes"),
                                    url = a.optString("url"),
                                    signedUrl = a.optString("signed_url"),
                                    expiresAt = a.optDouble("expires_at")
                                )
                            )
                        }
                    }
                    val scB64 = obj.optString("screenshot_base64", "").ifBlank { null }
                    ChatStreamEvent.Final(
                        response = obj.optString("response", ""),
                        speechText = obj.optString("speech_text", ""),
                        tools = tools,
                        sources = sources,
                        artifacts = artifacts,
                        screenshotBase64 = scB64
                    )
                }
                "error" -> ChatStreamEvent.Error(obj.optString("error", "Unknown stream error"))
                else -> null
            }
        } catch (_: Exception) {
            null
        }
    }
}
