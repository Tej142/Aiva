package com.aiva.app.core.voice

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaPlayer
import android.media.MediaRecorder
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.util.Base64
import com.aiva.app.data.remote.AivaApiService
import com.aiva.app.ui.components.VoiceUiState
import dagger.hilt.android.qualifiers.ApplicationContext
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.ByteArrayOutputStream
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.Locale
import javax.inject.Inject
import javax.inject.Singleton
import kotlin.math.sqrt

@Singleton
class VoiceController @Inject constructor(
    @ApplicationContext private val context: Context,
    private val api: AivaApiService
) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    private val _voiceState = MutableStateFlow(VoiceUiState.IDLE)
    val voiceState: StateFlow<VoiceUiState> = _voiceState.asStateFlow()

    private val _liveTranscript = MutableStateFlow("")
    val liveTranscript: StateFlow<String> = _liveTranscript.asStateFlow()

    private val _handsFreeEnabled = MutableStateFlow(false)
    val handsFreeEnabled: StateFlow<Boolean> = _handsFreeEnabled.asStateFlow()

    private var recordJob: Job? = null
    private var speechRecognizer: SpeechRecognizer? = null
    private var activePlayer: MediaPlayer? = null
    private var audioQueue = Channel<ByteArray>(Channel.UNLIMITED)
    private var playbackJob: Job? = null
    private var onFinalTranscript: ((String) -> Unit)? = null
    private var onPlaybackComplete: (() -> Unit)? = null

    fun setHandsFree(enabled: Boolean) {
        _handsFreeEnabled.value = enabled
        if (!enabled && _voiceState.value == VoiceUiState.LISTENING) {
            stopListening(submit = false)
        }
    }

    fun setCallbacks(onTranscript: (String) -> Unit, onReplyAudioDone: () -> Unit) {
        onFinalTranscript = onTranscript
        onPlaybackComplete = onReplyAudioDone
    }

    fun setThinking() {
        _voiceState.value = VoiceUiState.THINKING
    }

    fun setIdle() {
        if (_voiceState.value != VoiceUiState.LISTENING) {
            _voiceState.value = VoiceUiState.IDLE
        }
    }

    /**
     * Interrupts any active TTS playback immediately (barge-in) and starts or toggles listening.
     */
    @SuppressLint("MissingPermission")
    fun startListening() {
        stopPlaybackOnly()
        if (_voiceState.value == VoiceUiState.LISTENING) {
            stopListening(submit = true)
            return
        }

        _liveTranscript.value = ""
        _voiceState.value = VoiceUiState.LISTENING
        startLivePartialRecognizer()

        recordJob?.cancel()
        recordJob = scope.launch(Dispatchers.IO) {
            val wavBytes = capturePcmWithVad()
            withContext(Dispatchers.Main.immediate) {
                stopLivePartialRecognizer()
            }
            if (wavBytes == null || wavBytes.size <= 44) {
                val partial = _liveTranscript.value.trim()
                withContext(Dispatchers.Main.immediate) {
                    if (partial.isNotBlank()) {
                        _voiceState.value = VoiceUiState.THINKING
                        onFinalTranscript?.invoke(partial)
                    } else {
                        _voiceState.value = VoiceUiState.IDLE
                    }
                }
                return@launch
            }

            withContext(Dispatchers.Main.immediate) {
                _voiceState.value = VoiceUiState.THINKING
            }

            val transcribed = runCatching {
                val part = MultipartBody.Part.createFormData(
                    "audio",
                    "speech.wav",
                    wavBytes.toRequestBody("audio/wav".toMediaType())
                )
                val resp = api.transcribeAudio(part)
                if (resp.isSuccessful) resp.body()?.text?.trim().orEmpty() else ""
            }.getOrDefault("")

            val finalText = transcribed.ifBlank { _liveTranscript.value.trim() }
            withContext(Dispatchers.Main.immediate) {
                if (finalText.isNotBlank()) {
                    _liveTranscript.value = finalText
                    onFinalTranscript?.invoke(finalText)
                } else {
                    _voiceState.value = VoiceUiState.IDLE
                }
            }
        }
    }

    fun stopListening(submit: Boolean) {
        if (!submit) {
            _liveTranscript.value = ""
        }
        recordJob?.cancel()
        recordJob = null
        stopLivePartialRecognizer()
        if (!submit && _voiceState.value == VoiceUiState.LISTENING) {
            _voiceState.value = VoiceUiState.IDLE
        }
    }

    fun beginAudioStream() {
        stopPlaybackOnly()
        audioQueue = Channel(Channel.UNLIMITED)
        _voiceState.value = VoiceUiState.SPEAKING
        playbackJob = scope.launch(Dispatchers.IO) {
            for (mp3Bytes in audioQueue) {
                playMp3Blocking(mp3Bytes)
            }
            withContext(Dispatchers.Main.immediate) {
                if (_voiceState.value == VoiceUiState.SPEAKING) {
                    _voiceState.value = VoiceUiState.IDLE
                }
                onPlaybackComplete?.invoke()
            }
        }
    }

    fun enqueueAudioChunkBase64(b64: String) {
        if (b64.isBlank()) return
        runCatching { Base64.decode(b64, Base64.DEFAULT) }
            .getOrNull()
            ?.let { audioQueue.trySend(it) }
    }

    fun finishAudioStream() {
        audioQueue.close()
    }

    fun bargeInStopAll() {
        stopPlaybackOnly()
        stopListening(submit = false)
        _voiceState.value = VoiceUiState.IDLE
    }

    private fun stopPlaybackOnly() {
        playbackJob?.cancel()
        playbackJob = null
        audioQueue.close()
        try {
            activePlayer?.stop()
        } catch (_: Exception) {
        }
        try {
            activePlayer?.release()
        } catch (_: Exception) {
        }
        activePlayer = null
    }

    private suspend fun playMp3Blocking(bytes: ByteArray) = withContext(Dispatchers.IO) {
        val tempFile = File.createTempFile("aiva_tts_", ".mp3", context.cacheDir)
        try {
            tempFile.writeBytes(bytes)
            val player = MediaPlayer()
            activePlayer = player
            val latch = kotlinx.coroutines.CompletableDeferred<Unit>()
            player.setDataSource(tempFile.absolutePath)
            player.setOnCompletionListener { latch.complete(Unit) }
            player.setOnErrorListener { _, _, _ ->
                latch.complete(Unit)
                true
            }
            player.prepare()
            player.start()
            latch.await()
        } catch (_: Exception) {
        } finally {
            try {
                activePlayer?.release()
            } catch (_: Exception) {
            }
            activePlayer = null
            tempFile.delete()
        }
    }

    private fun startLivePartialRecognizer() {
        if (!SpeechRecognizer.isRecognitionAvailable(context)) return
        runCatching {
            speechRecognizer?.destroy()
            val sr = SpeechRecognizer.createSpeechRecognizer(context)
            speechRecognizer = sr
            sr.setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) {}
                override fun onBeginningOfSpeech() {}
                override fun onRmsChanged(rmsdB: Float) {}
                override fun onBufferReceived(buffer: ByteArray?) {}
                override fun onEndOfSpeech() {}
                override fun onError(error: Int) {}
                override fun onEvent(eventType: Int, params: Bundle?) {}
                override fun onPartialResults(partialResults: Bundle?) {
                    val list = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    val txt = list?.firstOrNull()?.trim().orEmpty()
                    if (txt.isNotBlank()) _liveTranscript.value = txt
                }
                override fun onResults(results: Bundle?) {
                    val list = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    val txt = list?.firstOrNull()?.trim().orEmpty()
                    if (txt.isNotBlank()) _liveTranscript.value = txt
                }
            })
            val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                putExtra(RecognizerIntent.EXTRA_LANGUAGE, Locale.getDefault())
            }
            sr.startListening(intent)
        }
    }

    private fun stopLivePartialRecognizer() {
        runCatching {
            speechRecognizer?.stopListening()
            speechRecognizer?.destroy()
        }
        speechRecognizer = null
    }

    @SuppressLint("MissingPermission")
    private suspend fun capturePcmWithVad(): ByteArray? = withContext(Dispatchers.IO) {
        val sampleRate = 16000
        val minBuf = AudioRecord.getMinBufferSize(
            sampleRate,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT
        ).coerceAtLeast(3200)

        val recorder = runCatching {
            AudioRecord(
                MediaRecorder.AudioSource.VOICE_RECOGNITION,
                sampleRate,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
                minBuf * 2
            )
        }.getOrNull() ?: return@withContext null

        if (recorder.state != AudioRecord.STATE_INITIALIZED) {
            recorder.release()
            return@withContext null
        }

        val pcmOut = ByteArrayOutputStream()
        val buf = ShortArray(1600) // 100ms frames
        var speechDetected = false
        var silenceMs = 0L
        val maxRecordMs = 15_000L
        val startMs = System.currentTimeMillis()

        try {
            recorder.startRecording()
            while (coroutineContext.isActive && (System.currentTimeMillis() - startMs) < maxRecordMs) {
                val read = recorder.read(buf, 0, buf.size)
                if (read <= 0) continue

                var sumSq = 0.0
                val byteBuf = ByteBuffer.allocate(read * 2).order(ByteOrder.LITTLE_ENDIAN)
                for (i in 0 until read) {
                    val s = buf[i]
                    byteBuf.putShort(s)
                    sumSq += s.toDouble() * s.toDouble()
                }
                pcmOut.write(byteBuf.array())

                val rms = sqrt(sumSq / read)
                if (rms > 450.0) {
                    speechDetected = true
                    silenceMs = 0L
                } else if (speechDetected) {
                    silenceMs += 100L
                    if (silenceMs >= 1300L) break
                } else if ((System.currentTimeMillis() - startMs) > 6000L) {
                    // Timeout waiting for speech
                    break
                }
            }
        } catch (_: Exception) {
        } finally {
            runCatching { recorder.stop() }
            runCatching { recorder.release() }
        }

        val pcm = pcmOut.toByteArray()
        if (pcm.size < 3200 || !speechDetected) return@withContext null
        wrapWav(pcm, sampleRate, 1, 16)
    }

    private fun wrapWav(pcm: ByteArray, sampleRate: Int, channels: Int, bitsPerSample: Int): ByteArray {
        val totalDataLen = pcm.size + 36
        val byteRate = sampleRate * channels * bitsPerSample / 8
        val header = ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN).apply {
            put("RIFF".toByteArray())
            putInt(totalDataLen)
            put("WAVEfmt ".toByteArray())
            putInt(16)
            putShort(1.toShort())
            putShort(channels.toShort())
            putInt(sampleRate)
            putInt(byteRate)
            putShort((channels * bitsPerSample / 8).toShort())
            putShort(bitsPerSample.toShort())
            put("data".toByteArray())
            putInt(pcm.size)
        }.array()
        return header + pcm
    }
}
