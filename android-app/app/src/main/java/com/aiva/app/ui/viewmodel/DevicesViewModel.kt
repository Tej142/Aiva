package com.aiva.app.ui.viewmodel

import android.content.Context
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.aiva.app.core.media.ImageSaveHelper
import com.aiva.app.core.security.SecureTokenStore
import com.aiva.app.data.model.ArtifactDto
import com.aiva.app.data.model.AuditLogEntryDto
import com.aiva.app.data.model.DeviceApprovalDto
import com.aiva.app.data.model.DeviceDto
import com.aiva.app.data.repository.DeviceRepository
import dagger.hilt.android.lifecycle.HiltViewModel
import dagger.hilt.android.qualifiers.ApplicationContext
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import javax.inject.Inject

data class DangerousConfirmRequest(
    val device: DeviceDto,
    val tool: String,
    val title: String,
    val message: String,
    val params: Map<String, Any?> = emptyMap()
)

@HiltViewModel
class DevicesViewModel @Inject constructor(
    @ApplicationContext private val context: Context,
    private val repo: DeviceRepository,
    private val tokenStore: SecureTokenStore,
    private val okHttpClient: OkHttpClient
) : ViewModel() {

    private val _devices = MutableStateFlow<List<DeviceDto>>(emptyList())
    val devices: StateFlow<List<DeviceDto>> = _devices.asStateFlow()

    private val _approvals = MutableStateFlow<List<DeviceApprovalDto>>(emptyList())
    val approvals: StateFlow<List<DeviceApprovalDto>> = _approvals.asStateFlow()

    private val _auditLogs = MutableStateFlow<List<AuditLogEntryDto>>(emptyList())
    val auditLogs: StateFlow<List<AuditLogEntryDto>> = _auditLogs.asStateFlow()

    private val _isLoading = MutableStateFlow(false)
    val isLoading: StateFlow<Boolean> = _isLoading.asStateFlow()

    private val _statusBanner = MutableStateFlow("")
    val statusBanner: StateFlow<String> = _statusBanner.asStateFlow()

    private val _confirmDialog = MutableStateFlow<DangerousConfirmRequest?>(null)
    val confirmDialog: StateFlow<DangerousConfirmRequest?> = _confirmDialog.asStateFlow()

    private val _previewArtifactUrl = MutableStateFlow<String?>(null)
    val previewArtifactUrl: StateFlow<String?> = _previewArtifactUrl.asStateFlow()

    init {
        refresh()
    }

    fun currentDeviceId(): String = tokenStore.load().deviceId

    fun refresh() {
        viewModelScope.launch {
            _isLoading.value = true
            val res = repo.refreshDevices()
            res.onSuccess { list ->
                _devices.value = list
            }.onFailure { err ->
                _statusBanner.value = "Failed loading devices: ${err.message}"
            }
            _approvals.value = repo.getPendingApprovals()
            _auditLogs.value = repo.getAuditLogs(30)
            _isLoading.value = false
        }
    }

    fun runQuickAction(
        device: DeviceDto,
        tool: String,
        params: Map<String, Any?> = emptyMap(),
        confirmed: Boolean = false
    ) {
        val low = tool.lowercase()
        val isDangerous = low in setOf("sleep", "restart", "shutdown", "hibernate", "close_app")
        if (isDangerous && !confirmed) {
            val contactNote = if (low in setOf("sleep", "shutdown", "hibernate")) {
                " AIVA will lose contact with ${device.name} until it wakes or boots back up (consider Restart instead)."
            } else {
                ""
            }
            _confirmDialog.value = DangerousConfirmRequest(
                device = device,
                tool = tool,
                title = "Confirm ${tool.replace('_', ' ').replaceFirstChar { it.uppercase() }}",
                message = "Run '$tool' on ${device.name}?$contactNote",
                params = params
            )
            return
        }

        viewModelScope.launch {
            _statusBanner.value = "Running $tool on ${device.name}..."
            val res = repo.executeQuickAction(device.id, tool, params, confirmed = confirmed || !isDangerous)
            res.onSuccess { reply ->
                val msg = reply.result["message"]?.toString().orEmpty()
                _statusBanner.value = when (reply.status.lowercase()) {
                    "ok" -> msg.ifBlank { "$tool completed on ${device.name}." }
                    "offline" -> msg.ifBlank { "${device.name} is offline." }
                    else -> if (reply.errorCode == "PC_LOCKED") {
                        "${device.name} is locked. Unlock it first."
                    } else {
                        msg.ifBlank { "${reply.errorCode ?: reply.status}" }
                    }
                }
                val firstImg = reply.artifacts.firstOrNull { it.mimeType.startsWith("image/") }
                if (firstImg != null) {
                    _previewArtifactUrl.value = resolveArtifactUrl(firstImg)
                }
                refresh()
            }.onFailure { err ->
                _statusBanner.value = err.message ?: "Action failed."
            }
        }
    }

    fun confirmPendingDangerousAction() {
        val req = _confirmDialog.value ?: return
        _confirmDialog.value = null
        runQuickAction(req.device, req.tool, req.params, confirmed = true)
    }

    fun dismissConfirmDialog() {
        _confirmDialog.value = null
    }

    fun dismissPreview() {
        _previewArtifactUrl.value = null
    }

    fun savePreviewImage(url: String) {
        viewModelScope.launch {
            val res = ImageSaveHelper.saveToGallery(context, okHttpClient, url, null)
            _statusBanner.value = res.getOrElse { it.message ?: "Save failed." }
        }
    }

    fun renameDevice(deviceId: String, newName: String) {
        if (newName.isBlank()) return
        viewModelScope.launch {
            val res = repo.renameDevice(deviceId, newName)
            _statusBanner.value = if (res.isSuccess) "Renamed device." else "Rename failed."
            refresh()
        }
    }

    fun revokeDevice(deviceId: String) {
        viewModelScope.launch {
            val res = repo.revokeDevice(deviceId)
            _statusBanner.value = if (res.isSuccess) "Device revoked & disconnected." else "Revoke failed."
            refresh()
        }
    }

    fun approveNewDevice(deviceId: String) {
        viewModelScope.launch {
            val ok = repo.approveDevice(deviceId)
            _statusBanner.value = if (ok) "Device approved." else "Approval failed."
            refresh()
        }
    }

    fun denyNewDevice(deviceId: String) {
        viewModelScope.launch {
            val ok = repo.denyDevice(deviceId)
            _statusBanner.value = if (ok) "Device denied and removed." else "Deny failed."
            refresh()
        }
    }

    fun clearBanner() {
        _statusBanner.value = ""
    }

    private fun resolveArtifactUrl(art: ArtifactDto): String {
        val base = tokenStore.load().serverUrl.trimEnd('/')
        val p = art.signedUrl.ifBlank { art.url }
        return if (p.startsWith("http")) p else "$base$p"
    }
}
