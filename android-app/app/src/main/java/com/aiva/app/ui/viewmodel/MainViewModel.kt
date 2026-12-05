package com.aiva.app.ui.viewmodel

import android.content.Context
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.aiva.app.data.repository.AppAuthState
import com.aiva.app.data.repository.AuthRepository
import com.aiva.app.data.repository.AuthStateUi
import com.aiva.app.data.ws.DeviceWebSocketManager
import com.aiva.app.data.ws.WsConnectionState
import dagger.hilt.android.lifecycle.HiltViewModel
import dagger.hilt.android.qualifiers.ApplicationContext
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import javax.inject.Inject

@HiltViewModel
class MainViewModel @Inject constructor(
    @ApplicationContext context: Context,
    private val authRepository: AuthRepository,
    private val wsManager: DeviceWebSocketManager
) : ViewModel() {

    private val prefs = context.getSharedPreferences("aiva_ui_prefs", Context.MODE_PRIVATE)

    val authState: StateFlow<AuthStateUi> = authRepository.state
    val wsState: StateFlow<WsConnectionState> = wsManager.state

    private val _isDarkTheme = MutableStateFlow(prefs.getBoolean("dark_theme", false))
    val isDarkTheme: StateFlow<Boolean> = _isDarkTheme.asStateFlow()

    private val _otpBusy = MutableStateFlow(false)
    val otpBusy: StateFlow<Boolean> = _otpBusy.asStateFlow()

    private val _otpSent = MutableStateFlow(false)
    val otpSent: StateFlow<Boolean> = _otpSent.asStateFlow()

    private val _authBanner = MutableStateFlow("")
    val authBanner: StateFlow<String> = _authBanner.asStateFlow()

    init {
        viewModelScope.launch {
            authRepository.restoreSession()
        }
    }

    fun getServerUrl(): String = authRepository.getServerUrl()

    fun updateServerUrl(url: String) {
        authRepository.setServerUrl(url)
    }

    fun toggleTheme() {
        val next = !_isDarkTheme.value
        _isDarkTheme.value = next
        prefs.edit().putBoolean("dark_theme", next).apply()
    }

    fun requestOtp(email: String, name: String, isRegister: Boolean) {
        if (email.isBlank()) {
            _authBanner.value = "Enter your email address."
            return
        }
        viewModelScope.launch {
            _otpBusy.value = true
            _authBanner.value = ""
            val res = authRepository.requestOtp(email, name, isRegister)
            _otpBusy.value = false
            res.onSuccess { msg ->
                _otpSent.value = true
                _authBanner.value = msg
            }.onFailure { err ->
                _authBanner.value = err.message ?: "Failed sending OTP."
            }
        }
    }

    fun verifyOtp(email: String, otp: String, name: String) {
        if (email.isBlank() || otp.trim().length != 6) {
            _authBanner.value = "Enter the 6-digit OTP sent to your email."
            return
        }
        viewModelScope.launch {
            _otpBusy.value = true
            _authBanner.value = ""
            val res = authRepository.verifyOtp(email, otp, name)
            _otpBusy.value = false
            res.onSuccess { state ->
                if (state == AppAuthState.ACTIVE) {
                    _otpSent.value = false
                }
            }.onFailure { err ->
                _authBanner.value = err.message ?: "OTP verification failed."
            }
        }
    }

    fun resetOtpStep() {
        _otpSent.value = false
        _authBanner.value = ""
    }

    fun refreshSessionStatus() {
        viewModelScope.launch {
            _otpBusy.value = true
            authRepository.restoreSession()
            _otpBusy.value = false
        }
    }

    fun requestDeviceApprovalOtp(deviceId: String) {
        viewModelScope.launch {
            _otpBusy.value = true
            val res = authRepository.requestDeviceApprovalOtp(deviceId)
            _otpBusy.value = false
            _authBanner.value = res.getOrElse { it.message ?: "Failed requesting approval OTP." }
        }
    }

    fun approvePendingDeviceWithOtp(deviceId: String, otp: String) {
        viewModelScope.launch {
            _otpBusy.value = true
            val res = authRepository.approvePendingDeviceWithOtp(deviceId, otp)
            _otpBusy.value = false
            res.onFailure { _authBanner.value = it.message ?: "Invalid approval OTP." }
        }
    }

    fun logout() {
        viewModelScope.launch {
            authRepository.logout()
            _otpSent.value = false
            _authBanner.value = ""
        }
    }
}
