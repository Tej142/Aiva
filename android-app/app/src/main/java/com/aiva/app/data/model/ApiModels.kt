package com.aiva.app.data.model

import com.google.gson.annotations.SerializedName

data class ApiStatusMessage(
    @SerializedName("status") val status: String = "",
    @SerializedName("message") val message: String = "",
    @SerializedName("error") val error: String = "",
    @SerializedName("code") val code: String = "",
    @SerializedName("gate_state") val gateState: String = ""
)

data class TokenPairDto(
    @SerializedName("access_token") val accessToken: String = "",
    @SerializedName("refresh_token") val refreshToken: String = "",
    @SerializedName("token_type") val tokenType: String = "Bearer",
    @SerializedName("expires_in") val expiresIn: Long = 0
)

data class UserProfileDto(
    @SerializedName("id") val id: String = "",
    @SerializedName("email") val email: String = "",
    @SerializedName("name") val name: String = "",
    @SerializedName("onboarded") val onboarded: Int = 0,
    @SerializedName("gate_state") val gateState: String = "active",
    @SerializedName("auth_source") val authSource: String = "email_otp",
    @SerializedName("is_admin") val isAdmin: Boolean = false,
    @SerializedName("whatsapp_linked") val whatsappLinked: Boolean = false,
    @SerializedName("verified_phone_masked") val verifiedPhoneMasked: String = "",
    @SerializedName("created_at") val createdAt: Double = 0.0
)

data class VerifyOtpResponse(
    @SerializedName("status") val status: String = "",
    @SerializedName("message") val message: String = "",
    @SerializedName("user") val user: UserProfileDto? = null,
    @SerializedName("tokens") val tokens: TokenPairDto? = null
)

data class RefreshResponse(
    @SerializedName("status") val status: String = "",
    @SerializedName("message") val message: String = "",
    @SerializedName("tokens") val tokens: TokenPairDto? = null
)

data class DeviceToolSchemaDto(
    @SerializedName("name") val name: String = "",
    @SerializedName("description") val description: String = "",
    @SerializedName("params") val params: Map<String, Any?> = emptyMap(),
    @SerializedName("danger_level") val dangerLevel: String = "low"
)

data class DeviceBatteryDto(
    @SerializedName("percent") val percent: Int? = null,
    @SerializedName("charging") val charging: Boolean? = null
)

data class DeviceStateDto(
    @SerializedName("locked") val locked: Boolean? = null,
    @SerializedName("paused") val paused: Boolean? = null,
    @SerializedName("battery") val battery: DeviceBatteryDto? = null
)

data class DeviceDto(
    @SerializedName("id") val id: String = "",
    @SerializedName("user_id") val userId: String = "",
    @SerializedName("name") val name: String = "",
    @SerializedName("platform") val platform: String = "windows",
    @SerializedName("app_version") val appVersion: String = "1.0.0",
    @SerializedName("status") val status: String = "offline",
    @SerializedName("is_online") val isOnline: Boolean = false,
    @SerializedName("approved") val approved: Boolean = true,
    @SerializedName("capabilities") val capabilities: List<DeviceToolSchemaDto> = emptyList(),
    @SerializedName("state") val state: DeviceStateDto? = null,
    @SerializedName("last_seen") val lastSeen: Double = 0.0,
    @SerializedName("created_at") val createdAt: Double = 0.0
)

data class AuthMeResponse(
    @SerializedName("status") val status: String = "",
    @SerializedName("user") val user: UserProfileDto? = null,
    @SerializedName("devices") val devices: List<DeviceDto> = emptyList()
)

data class DevicesListResponse(
    @SerializedName("status") val status: String = "",
    @SerializedName("devices") val devices: List<DeviceDto> = emptyList()
)

data class RegisterDeviceResponse(
    @SerializedName("status") val status: String = "",
    @SerializedName("message") val message: String = "",
    @SerializedName("device") val device: DeviceDto? = null,
    @SerializedName("device_token") val deviceToken: String = "",
    @SerializedName("tokens") val tokens: TokenPairDto? = null,
    @SerializedName("requires_approval") val requiresApproval: Boolean = false
)

data class DeviceApprovalDto(
    @SerializedName("id") val id: String = "",
    @SerializedName("device_id") val deviceId: String = "",
    @SerializedName("device_name") val deviceName: String = "",
    @SerializedName("platform") val platform: String = "",
    @SerializedName("status") val status: String = "pending",
    @SerializedName("created_at") val createdAt: Double = 0.0
)

data class DeviceApprovalsResponse(
    @SerializedName("status") val status: String = "",
    @SerializedName("approvals") val approvals: List<DeviceApprovalDto> = emptyList()
)

data class ArtifactDto(
    @SerializedName("id") val id: String = "",
    @SerializedName("filename") val filename: String = "",
    @SerializedName("mime_type") val mimeType: String = "",
    @SerializedName("size_bytes") val sizeBytes: Long = 0,
    @SerializedName("url") val url: String = "",
    @SerializedName("signed_url") val signedUrl: String = "",
    @SerializedName("expires_at") val expiresAt: Double = 0.0
)

data class EnvelopeReplyDto(
    @SerializedName("id") val id: String = "",
    @SerializedName("status") val status: String = "",
    @SerializedName("device_id") val deviceId: String? = null,
    @SerializedName("device_name") val deviceName: String? = null,
    @SerializedName("result") val result: Map<String, Any?> = emptyMap(),
    @SerializedName("error_code") val errorCode: String? = null,
    @SerializedName("last_seen") val lastSeen: Double? = null,
    @SerializedName("requires_confirmation") val requiresConfirmation: Boolean = false,
    @SerializedName("artifacts") val artifacts: List<ArtifactDto> = emptyList()
)

data class AuditLogEntryDto(
    @SerializedName("id") val id: String = "",
    @SerializedName("device_id") val deviceId: String? = null,
    @SerializedName("from_device") val fromDevice: String = "",
    @SerializedName("to_device") val toDevice: String = "",
    @SerializedName("tool") val tool: String = "",
    @SerializedName("action") val action: String = "",
    @SerializedName("status") val status: String = "",
    @SerializedName("error_code") val errorCode: String = "",
    @SerializedName("created_at") val createdAt: Double = 0.0
)

data class AuditLogsResponse(
    @SerializedName("status") val status: String = "",
    @SerializedName("audit_logs") val auditLogs: List<AuditLogEntryDto> = emptyList()
)

data class HistoryItemDto(
    @SerializedName("id") val id: String = "",
    @SerializedName("role") val role: String = "",
    @SerializedName("message") val message: String = "",
    @SerializedName("channel") val channel: String = "hud",
    @SerializedName("created_at") val createdAt: Double = 0.0
)

data class HistoryResponse(
    @SerializedName("status") val status: String = "",
    @SerializedName("history") val history: List<HistoryItemDto> = emptyList()
)

data class ChatSourceDto(
    @SerializedName("title") val title: String = "",
    @SerializedName("url") val url: String = ""
)

data class LiveToolsResponse(
    @SerializedName("status") val status: String = "",
    @SerializedName("cloud_tools") val cloudTools: List<DeviceToolSchemaDto> = emptyList(),
    @SerializedName("device_tools") val deviceTools: List<DeviceToolCatalogGroupDto> = emptyList()
)

data class DeviceToolCatalogGroupDto(
    @SerializedName("device_id") val deviceId: String = "",
    @SerializedName("device_name") val deviceName: String = "",
    @SerializedName("platform") val platform: String = "",
    @SerializedName("tools") val tools: List<DeviceToolSchemaDto> = emptyList()
)

data class TranscribeResponse(
    @SerializedName("status") val status: String = "",
    @SerializedName("text") val text: String = "",
    @SerializedName("error") val error: String? = null
)

data class ReminderDto(
    @SerializedName("id") val id: String = "",
    @SerializedName("text") val text: String = "",
    @SerializedName("due_at") val dueAt: Double = 0.0,
    @SerializedName("status") val status: String = "pending",
    @SerializedName("recurrence") val recurrence: String? = null
)

data class RemindersResponse(
    @SerializedName("status") val status: String = "",
    @SerializedName("reminders") val reminders: List<ReminderDto> = emptyList()
)

data class DiscoveryStatusDto(
    @SerializedName("enabled") val enabled: Boolean = false,
    @SerializedName("worker_running") val workerRunning: Boolean = false,
    @SerializedName("circuit_open") val circuitOpen: Boolean = false,
    @SerializedName("items_saved_today") val itemsSavedToday: Int = 0,
    @SerializedName("counts") val counts: Map<String, Int> = emptyMap(),
    @SerializedName("quotas") val quotas: Map<String, Int> = emptyMap()
)

data class DiscoveryItemDto(
    @SerializedName("id") val id: String = "",
    @SerializedName("kind") val kind: String = "",
    @SerializedName("title") val title: String = "",
    @SerializedName("summary") val summary: String = "",
    @SerializedName("rule") val rule: String = "",
    @SerializedName("source_url") val sourceUrl: String = "",
    @SerializedName("source_domain") val sourceDomain: String = "",
    @SerializedName("status") val status: String = "pending",
    @SerializedName("pinned") val pinned: Boolean = false,
    @SerializedName("confidence") val confidence: Double = 0.0
)

data class DiscoveryItemsResponse(
    @SerializedName("status") val status: String = "",
    @SerializedName("items") val items: List<DiscoveryItemDto> = emptyList()
)

data class DiscoveryTopicDto(
    @SerializedName("id") val id: String = "",
    @SerializedName("topic") val topic: String = "",
    @SerializedName("source") val source: String = "user",
    @SerializedName("priority") val priority: Int = 60
)

data class DiscoveryTopicsResponse(
    @SerializedName("status") val status: String = "",
    @SerializedName("topics") val topics: List<DiscoveryTopicDto> = emptyList()
)
