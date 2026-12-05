package com.aiva.app.data.ws

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import com.aiva.app.core.security.SecureTokenStore
import com.aiva.app.core.tools.ToolExecutor
import com.google.gson.Gson
import dagger.hilt.android.qualifiers.ApplicationContext
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import javax.inject.Inject
import javax.inject.Singleton

enum class WsConnectionState {
    DISCONNECTED,
    CONNECTING,
    CONNECTED,
    RECONNECTING,
    APPROVAL_REQUIRED,
    VERIFICATION_REQUIRED,
    REVOKED
}

data class DeviceWsPushEvent(
    val type: String,
    val payload: JSONObject
)

/**
 * Authenticated, auto-reconnecting wss:// WebSocket client for /ws/device:
 * - 15s heartbeat with ping/pong
 * - Exponential backoff 1s..30s + ConnectivityManager network-change resume
 * - Advertises capabilities from pluggable ToolExecutor (empty list in v1)
 * - Cleanly stops on 4003/1008/revoked
 */
@Singleton
class DeviceWebSocketManager @Inject constructor(
    @ApplicationContext context: Context,
    private val tokenStore: SecureTokenStore,
    private val toolExecutor: ToolExecutor,
    private val gson: Gson
) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val wsClient = OkHttpClient.Builder()
        .pingInterval(15, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .build()

    private val connectivityManager =
        context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager

    private val _state = MutableStateFlow(WsConnectionState.DISCONNECTED)
    val state: StateFlow<WsConnectionState> = _state.asStateFlow()

    private val _pushEvents = MutableSharedFlow<DeviceWsPushEvent>(extraBufferCapacity = 32)
    val pushEvents: SharedFlow<DeviceWsPushEvent> = _pushEvents.asSharedFlow()

    private var activeSocket: WebSocket? = null
    private var heartbeatJob: Job? = null
    private var reconnectJob: Job? = null
    private var backoffMs = INITIAL_BACKOFF_MS
    private var shouldBeConnected = false
    private var networkCallbackRegistered = false

    private val networkCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            if (shouldBeConnected && _state.value != WsConnectionState.CONNECTED) {
                backoffMs = INITIAL_BACKOFF_MS
                reconnectNow()
            }
        }
    }

    fun start() {
        val snap = tokenStore.load()
        if (snap.deviceToken.isBlank()) {
            _state.value = WsConnectionState.DISCONNECTED
            return
        }
        shouldBeConnected = true
        registerNetworkCallback()
        if (activeSocket == null && _state.value != WsConnectionState.CONNECTING) {
            connectInternal()
        }
    }

    fun stop() {
        shouldBeConnected = false
        reconnectJob?.cancel()
        heartbeatJob?.cancel()
        activeSocket?.close(1000, "App stopped")
        activeSocket = null
        unregisterNetworkCallback()
        if (_state.value !in listOf(WsConnectionState.REVOKED, WsConnectionState.VERIFICATION_REQUIRED, WsConnectionState.APPROVAL_REQUIRED)) {
            _state.value = WsConnectionState.DISCONNECTED
        }
    }

    fun reconnectNow() {
        if (!shouldBeConnected) return
        reconnectJob?.cancel()
        heartbeatJob?.cancel()
        activeSocket?.cancel()
        activeSocket = null
        connectInternal()
    }

    private fun connectInternal() {
        val snap = tokenStore.load()
        if (snap.deviceToken.isBlank()) {
            _state.value = WsConnectionState.DISCONNECTED
            return
        }
        val wsUrl = SecureTokenStore.toWebSocketUrl(
            snap.serverUrl,
            "/ws/device?token=${java.net.URLEncoder.encode(snap.deviceToken, "UTF-8")}"
        )
        _state.value = if (backoffMs > INITIAL_BACKOFF_MS) WsConnectionState.RECONNECTING else WsConnectionState.CONNECTING

        val req = Request.Builder().url(wsUrl).build()
        activeSocket = wsClient.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                backoffMs = INITIAL_BACKOFF_MS
                _state.value = WsConnectionState.CONNECTED
                sendCapabilities(webSocket)
                startHeartbeat(webSocket)
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                handleIncomingMessage(webSocket, text)
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                heartbeatJob?.cancel()
                webSocket.close(code, reason)
                handleTerminalClose(code, reason)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                heartbeatJob?.cancel()
                if (activeSocket === webSocket) activeSocket = null
                if (!handleTerminalClose(code, reason)) {
                    scheduleReconnect()
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                heartbeatJob?.cancel()
                if (activeSocket === webSocket) activeSocket = null
                scheduleReconnect()
            }
        })
    }

    private fun sendCapabilities(ws: WebSocket) {
        val toolsJson = JSONArray(gson.toJson(toolExecutor.registeredTools()))
        val payload = JSONObject().apply {
            put("v", 2)
            put("type", "capabilities")
            put("tools", toolsJson)
        }
        ws.send(payload.toString())
    }

    private fun startHeartbeat(ws: WebSocket) {
        heartbeatJob?.cancel()
        heartbeatJob = scope.launch {
            while (isActive && activeSocket === ws) {
                delay(HEARTBEAT_INTERVAL_MS)
                val hb = JSONObject().apply {
                    put("v", 2)
                    put("type", "heartbeat")
                    put("timestamp", System.currentTimeMillis())
                    put("state", JSONObject().apply {
                        put("platform", "android")
                    })
                }
                if (!ws.send(hb.toString())) break
            }
        }
    }

    private fun handleIncomingMessage(ws: WebSocket, raw: String) {
        val obj = try {
            JSONObject(raw)
        } catch (_: Exception) {
            return
        }
        when (obj.optString("type").lowercase()) {
            "connected" -> {
                _state.value = WsConnectionState.CONNECTED
            }
            "error" -> {
                val code = obj.optString("code").lowercase()
                when (code) {
                    "verification_required" -> {
                        shouldBeConnected = false
                        _state.value = WsConnectionState.VERIFICATION_REQUIRED
                    }
                    "approval_required", "device_approval_required" -> {
                        shouldBeConnected = false
                        _state.value = WsConnectionState.APPROVAL_REQUIRED
                    }
                    "revoked", "unauthorized" -> {
                        shouldBeConnected = false
                        _state.value = WsConnectionState.REVOKED
                    }
                }
            }
            "revoked" -> {
                shouldBeConnected = false
                _state.value = WsConnectionState.REVOKED
            }
            "command" -> {
                val cmdId = obj.optString("id")
                val toolName = obj.optString("tool").ifBlank { obj.optString("action") }
                val params = obj.optJSONObject("params") ?: JSONObject()

                ws.send(JSONObject().apply {
                    put("v", 2)
                    put("type", "ack")
                    put("id", cmdId)
                }.toString())

                scope.launch {
                    val res = toolExecutor.execute(toolName, params)
                    val reply = JSONObject().apply {
                        put("v", 2)
                        put("type", "result")
                        put("id", cmdId)
                        put("status", res.status)
                        put("error_code", res.errorCode)
                        put("result", JSONObject(res.result))
                        put("artifacts", JSONArray(gson.toJson(res.artifacts)))
                    }
                    ws.send(reply.toString())
                }
            }
            else -> {
                val t = obj.optString("type")
                if (t.isNotBlank()) {
                    _pushEvents.tryEmit(DeviceWsPushEvent(t, obj))
                }
            }
        }
    }

    private fun handleTerminalClose(code: Int, reason: String): Boolean {
        val low = reason.lowercase()
        if (code == 4003 || low.contains("verification_required")) {
            shouldBeConnected = false
            _state.value = WsConnectionState.VERIFICATION_REQUIRED
            return true
        }
        if (low.contains("approval_required")) {
            shouldBeConnected = false
            _state.value = WsConnectionState.APPROVAL_REQUIRED
            return true
        }
        if (code == 1008 || low.contains("revoked") || low.contains("unauthorized")) {
            shouldBeConnected = false
            _state.value = WsConnectionState.REVOKED
            return true
        }
        return false
    }

    private fun scheduleReconnect() {
        if (!shouldBeConnected) {
            _state.value = WsConnectionState.DISCONNECTED
            return
        }
        reconnectJob?.cancel()
        _state.value = WsConnectionState.RECONNECTING
        val delayMs = backoffMs
        backoffMs = (backoffMs * 2).coerceAtMost(MAX_BACKOFF_MS)
        reconnectJob = scope.launch {
            delay(delayMs)
            if (shouldBeConnected) connectInternal()
        }
    }

    private fun registerNetworkCallback() {
        if (networkCallbackRegistered || connectivityManager == null) return
        try {
            val req = NetworkRequest.Builder()
                .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                .build()
            connectivityManager.registerNetworkCallback(req, networkCallback)
            networkCallbackRegistered = true
        } catch (_: Exception) {
        }
    }

    private fun unregisterNetworkCallback() {
        if (!networkCallbackRegistered || connectivityManager == null) return
        try {
            connectivityManager.unregisterNetworkCallback(networkCallback)
        } catch (_: Exception) {
        } finally {
            networkCallbackRegistered = false
        }
    }

    companion object {
        private const val HEARTBEAT_INTERVAL_MS = 15_000L
        private const val INITIAL_BACKOFF_MS = 1_000L
        private const val MAX_BACKOFF_MS = 30_000L
    }
}
