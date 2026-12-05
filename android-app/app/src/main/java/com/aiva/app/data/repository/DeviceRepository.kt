package com.aiva.app.data.repository

import com.aiva.app.core.security.SecureTokenStore
import com.aiva.app.data.local.AivaDatabase
import com.aiva.app.data.local.DeviceEntity
import com.aiva.app.data.model.AuditLogEntryDto
import com.aiva.app.data.model.DeviceApprovalDto
import com.aiva.app.data.model.DeviceDto
import com.aiva.app.data.model.EnvelopeReplyDto
import com.aiva.app.data.remote.AivaApiService
import com.google.gson.Gson
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.withContext
import javax.inject.Inject
import javax.inject.Singleton

@Singleton
class DeviceRepository @Inject constructor(
    private val api: AivaApiService,
    private val tokenStore: SecureTokenStore,
    private val db: AivaDatabase,
    private val gson: Gson
) {
    fun observeDevices(): Flow<List<DeviceEntity>> {
        val uid = tokenStore.load().userId
        return if (uid.isBlank()) flowOf(emptyList()) else db.deviceDao().observeForUser(uid)
    }

    suspend fun refreshDevices(): Result<List<DeviceDto>> = withContext(Dispatchers.IO) {
        try {
            val uid = tokenStore.load().userId
            val resp = api.getDevices()
            if (!resp.isSuccessful) {
                return@withContext Result.failure(IllegalStateException("HTTP ${resp.code()}"))
            }
            val list = resp.body()?.devices ?: emptyList()
            if (uid.isNotBlank()) {
                db.deviceDao().clearForUser(uid)
                db.deviceDao().upsertAll(
                    list.map { d ->
                        DeviceEntity(
                            id = d.id,
                            userId = d.userId.ifBlank { uid },
                            name = d.name,
                            platform = d.platform,
                            status = d.status,
                            isOnline = d.isOnline,
                            approved = d.approved,
                            locked = d.state?.locked,
                            batteryPercent = d.state?.battery?.percent,
                            batteryCharging = d.state?.battery?.charging,
                            capabilitiesJson = gson.toJson(d.capabilities),
                            lastSeen = d.lastSeen
                        )
                    }
                )
            }
            Result.success(list)
        } catch (ex: Exception) {
            Result.failure(ex)
        }
    }

    suspend fun executeQuickAction(
        deviceId: String,
        tool: String,
        params: Map<String, Any?> = emptyMap(),
        confirmed: Boolean = false
    ): Result<EnvelopeReplyDto> = withContext(Dispatchers.IO) {
        try {
            val fromDev = tokenStore.load().deviceId.ifBlank { "android" }
            val resp = api.executeDeviceTool(
                deviceId,
                mapOf(
                    "tool" to tool,
                    "params" to params,
                    "from_device" to fromDev,
                    "confirmed" to confirmed
                )
            )
            val body = resp.body()
            if (resp.isSuccessful && body != null) {
                Result.success(body)
            } else {
                Result.failure(IllegalStateException("Command failed (HTTP ${resp.code()})"))
            }
        } catch (ex: Exception) {
            Result.failure(ex)
        }
    }

    suspend fun renameDevice(deviceId: String, newName: String): Result<Unit> = withContext(Dispatchers.IO) {
        try {
            val resp = api.renameDevice(deviceId, mapOf("name" to newName.trim()))
            if (resp.isSuccessful) {
                refreshDevices()
                Result.success(Unit)
            } else {
                Result.failure(IllegalStateException("Rename failed (${resp.code()})"))
            }
        } catch (ex: Exception) {
            Result.failure(ex)
        }
    }

    suspend fun revokeDevice(deviceId: String): Result<Unit> = withContext(Dispatchers.IO) {
        try {
            val resp = api.revokeDevice(deviceId)
            if (resp.isSuccessful) {
                refreshDevices()
                Result.success(Unit)
            } else {
                Result.failure(IllegalStateException("Revoke failed (${resp.code()})"))
            }
        } catch (ex: Exception) {
            Result.failure(ex)
        }
    }

    suspend fun getPendingApprovals(): List<DeviceApprovalDto> = withContext(Dispatchers.IO) {
        runCatching { api.getDeviceApprovals().body()?.approvals ?: emptyList() }.getOrDefault(emptyList())
    }

    suspend fun approveDevice(deviceId: String): Boolean = withContext(Dispatchers.IO) {
        runCatching { api.approveDevice(deviceId).isSuccessful }.getOrDefault(false)
    }

    suspend fun denyDevice(deviceId: String): Boolean = withContext(Dispatchers.IO) {
        runCatching { api.denyDevice(deviceId).isSuccessful }.getOrDefault(false)
    }

    suspend fun getAuditLogs(limit: Int = 40): List<AuditLogEntryDto> = withContext(Dispatchers.IO) {
        runCatching { api.getAuditLogs(limit).body()?.auditLogs ?: emptyList() }.getOrDefault(emptyList())
    }
}
