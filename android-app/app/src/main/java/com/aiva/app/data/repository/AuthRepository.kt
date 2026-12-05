package com.aiva.app.data.repository

import android.os.Build
import com.aiva.app.BuildConfig
import com.aiva.app.core.security.AuthSessionSnapshot
import com.aiva.app.core.security.SecureTokenStore
import com.aiva.app.core.tools.ToolExecutor
import com.aiva.app.data.local.AivaDatabase
import com.aiva.app.data.model.UserProfileDto
import com.aiva.app.data.remote.AivaApiService
import com.aiva.app.data.ws.DeviceWebSocketManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.withContext
import org.json.JSONObject
import javax.inject.Inject
import javax.inject.Singleton

enum class AppAuthState {
    LOADING,
    SIGNED_OUT,
    VERIFICATION_PENDING,
    DEVICE_APPROVAL_PENDING,
    ACTIVE
}

data class AuthStateUi(
    val authState: AppAuthState = AppAuthState.LOADING,
    val user: UserProfileDto? = null,
    val gateState: String = "",
    val pendingDeviceId: String = "",
    val errorMessage: String = ""
)

@Singleton
class AuthRepository @Inject constructor(
    private val api: AivaApiService,
    private val tokenStore: SecureTokenStore,
    private val toolExecutor: ToolExecutor,
    private val wsManager: DeviceWebSocketManager,
    private val db: AivaDatabase
) {
    private val _state = MutableStateFlow(AuthStateUi())
    val state: StateFlow<AuthStateUi> = _state.asStateFlow()

    fun getServerUrl(): String = tokenStore.load().serverUrl

    fun setServerUrl(url: String): String = tokenStore.updateServerUrl(url)

    suspend fun restoreSession(): AppAuthState = withContext(Dispatchers.IO) {
        val snap = tokenStore.load()
        if (snap.accessToken.isBlank() && snap.refreshToken.isBlank()) {
            _state.value = AuthStateUi(AppAuthState.SIGNED_OUT)
            return@withContext AppAuthState.SIGNED_OUT
        }
        try {
            val resp = api.getMe()
            if (resp.isSuccessful) {
                val me = resp.body()
                val user = me?.user
                if (user != null) {
                    return@withContext finalizeAuthenticatedUser(user, snap)
                }
            }
            if (resp.code() == 401) {
                clearSessionLocal()
                _state.value = AuthStateUi(AppAuthState.SIGNED_OUT)
                return@withContext AppAuthState.SIGNED_OUT
            }
            if (resp.code() == 403) {
                val errBody = resp.errorBody()?.string().orEmpty()
                val gate = runCatching { JSONObject(errBody).optString("gate_state", "number_pending") }.getOrDefault("number_pending")
                _state.value = AuthStateUi(AppAuthState.VERIFICATION_PENDING, gateState = gate)
                return@withContext AppAuthState.VERIFICATION_PENDING
            }
            // Offline fallback: stay active with cached user identity if tokens exist
            if (snap.userId.isNotBlank()) {
                _state.value = AuthStateUi(
                    AppAuthState.ACTIVE,
                    user = UserProfileDto(id = snap.userId, email = snap.userEmail, name = snap.userName)
                )
                wsManager.start()
                return@withContext AppAuthState.ACTIVE
            }
            _state.value = AuthStateUi(AppAuthState.SIGNED_OUT)
            AppAuthState.SIGNED_OUT
        } catch (_: Exception) {
            if (snap.userId.isNotBlank() && snap.accessToken.isNotBlank()) {
                _state.value = AuthStateUi(
                    AppAuthState.ACTIVE,
                    user = UserProfileDto(id = snap.userId, email = snap.userEmail, name = snap.userName)
                )
                wsManager.start()
                AppAuthState.ACTIVE
            } else {
                _state.value = AuthStateUi(AppAuthState.SIGNED_OUT)
                AppAuthState.SIGNED_OUT
            }
        }
    }

    suspend fun requestOtp(email: String, name: String?, isRegister: Boolean): Result<String> = withContext(Dispatchers.IO) {
        try {
            val resp = if (isRegister) {
                api.register(mapOf("email" to email.trim(), "name" to (name ?: "").trim()))
            } else {
                api.login(mapOf("email" to email.trim()))
            }
            if (resp.isSuccessful) {
                Result.success(resp.body()?.message ?: "OTP sent to your email.")
            } else {
                val msg = parseErrorMessage(resp.errorBody()?.string(), "Failed to send OTP.")
                Result.failure(IllegalStateException(msg))
            }
        } catch (ex: Exception) {
            Result.failure(ex)
        }
    }

    suspend fun verifyOtp(email: String, otp: String, name: String?): Result<AppAuthState> = withContext(Dispatchers.IO) {
        try {
            val resp = api.verifyOtp(mapOf("email" to email.trim(), "otp" to otp.trim(), "name" to (name ?: "").trim()))
            val body = resp.body()
            if (!resp.isSuccessful || body?.tokens == null || body.user == null) {
                val msg = parseErrorMessage(resp.errorBody()?.string(), body?.message ?: "OTP verification failed.")
                return@withContext Result.failure(IllegalStateException(msg))
            }
            val current = tokenStore.load()
            val updated = current.copy(
                accessToken = body.tokens.accessToken,
                refreshToken = body.tokens.refreshToken,
                userId = body.user.id,
                userEmail = body.user.email,
                userName = body.user.name
            )
            tokenStore.save(updated)
            val next = finalizeAuthenticatedUser(body.user, updated)
            Result.success(next)
        } catch (ex: Exception) {
            Result.failure(ex)
        }
    }

    suspend fun requestDeviceApprovalOtp(deviceId: String): Result<String> = withContext(Dispatchers.IO) {
        try {
            val resp = api.requestDeviceApprovalOtp(deviceId)
            if (resp.isSuccessful) Result.success(resp.body()?.message ?: "Approval OTP sent.")
            else Result.failure(IllegalStateException(parseErrorMessage(resp.errorBody()?.string(), "Failed to send approval OTP.")))
        } catch (ex: Exception) {
            Result.failure(ex)
        }
    }

    suspend fun approvePendingDeviceWithOtp(deviceId: String, otp: String): Result<AppAuthState> = withContext(Dispatchers.IO) {
        try {
            val resp = api.approveDeviceWithOtp(deviceId, mapOf("otp" to otp.trim()))
            if (!resp.isSuccessful) {
                return@withContext Result.failure(IllegalStateException(parseErrorMessage(resp.errorBody()?.string(), "Invalid OTP.")))
            }
            val snap = tokenStore.load()
            resp.body()?.tokens?.let { tok ->
                if (tok.accessToken.isNotBlank()) {
                    tokenStore.save(snap.copy(accessToken = tok.accessToken, refreshToken = tok.refreshToken.ifBlank { snap.refreshToken }))
                }
            }
            Result.success(restoreSession())
        } catch (ex: Exception) {
            Result.failure(ex)
        }
    }

    suspend fun logout() = withContext(Dispatchers.IO) {
        val snap = tokenStore.load()
        if (snap.refreshToken.isNotBlank()) {
            runCatching { api.logout(mapOf("refresh_token" to snap.refreshToken)) }
        }
        clearSessionLocal()
        _state.value = AuthStateUi(AppAuthState.SIGNED_OUT)
    }

    private suspend fun clearSessionLocal() {
        wsManager.stop()
        tokenStore.clearAuthKeepServer()
        db.chatDao().clearAll()
        db.deviceDao().clearAll()
        db.discoveryDao().clearAll()
    }

    private suspend fun finalizeAuthenticatedUser(user: UserProfileDto, snap: AuthSessionSnapshot): AppAuthState {
        val updatedSnap = snap.copy(userId = user.id, userEmail = user.email, userName = user.name)
        tokenStore.save(updatedSnap)

        if (!user.gateState.equals("active", ignoreCase = true)) {
            _state.value = AuthStateUi(AppAuthState.VERIFICATION_PENDING, user = user, gateState = user.gateState)
            return AppAuthState.VERIFICATION_PENDING
        }

        if (updatedSnap.deviceToken.isBlank()) {
            val modelName = "${Build.MANUFACTURER} ${Build.MODEL}".trim().ifBlank { "Android Phone" }
            val regResp = api.registerDevice(
                mapOf(
                    "name" to modelName,
                    "platform" to "android",
                    "app_version" to BuildConfig.VERSION_NAME,
                    "capabilities" to toolExecutor.registeredTools()
                )
            )
            if (regResp.isSuccessful) {
                val regBody = regResp.body()
                if (regBody?.device != null && regBody.deviceToken.isNotBlank()) {
                    tokenStore.save(
                        updatedSnap.copy(
                            deviceToken = regBody.deviceToken,
                            deviceId = regBody.device.id,
                            deviceName = regBody.device.name,
                            accessToken = regBody.tokens?.accessToken?.ifBlank { updatedSnap.accessToken } ?: updatedSnap.accessToken,
                            refreshToken = regBody.tokens?.refreshToken?.ifBlank { updatedSnap.refreshToken } ?: updatedSnap.refreshToken
                        )
                    )
                    if (regBody.requiresApproval) {
                        _state.value = AuthStateUi(
                            AppAuthState.DEVICE_APPROVAL_PENDING,
                            user = user,
                            pendingDeviceId = regBody.device.id
                        )
                        return AppAuthState.DEVICE_APPROVAL_PENDING
                    }
                }
            } else if (regResp.code() == 403) {
                _state.value = AuthStateUi(AppAuthState.VERIFICATION_PENDING, user = user, gateState = user.gateState)
                return AppAuthState.VERIFICATION_PENDING
            }
        }

        wsManager.start()
        _state.value = AuthStateUi(AppAuthState.ACTIVE, user = user, gateState = user.gateState)
        return AppAuthState.ACTIVE
    }

    private fun parseErrorMessage(raw: String?, fallback: String): String {
        if (raw.isNullOrBlank()) return fallback
        return runCatching {
            val obj = JSONObject(raw)
            obj.optString("message").ifBlank { obj.optString("error").ifBlank { fallback } }
        }.getOrDefault(fallback)
    }
}
