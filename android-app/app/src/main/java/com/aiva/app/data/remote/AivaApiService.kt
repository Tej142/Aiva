package com.aiva.app.data.remote

import com.aiva.app.data.model.ApiStatusMessage
import com.aiva.app.data.model.AuditLogsResponse
import com.aiva.app.data.model.AuthMeResponse
import com.aiva.app.data.model.DeviceApprovalsResponse
import com.aiva.app.data.model.DevicesListResponse
import com.aiva.app.data.model.DiscoveryItemsResponse
import com.aiva.app.data.model.DiscoveryStatusDto
import com.aiva.app.data.model.DiscoveryTopicsResponse
import com.aiva.app.data.model.EnvelopeReplyDto
import com.aiva.app.data.model.HistoryResponse
import com.aiva.app.data.model.LiveToolsResponse
import com.aiva.app.data.model.RefreshResponse
import com.aiva.app.data.model.RegisterDeviceResponse
import com.aiva.app.data.model.RemindersResponse
import com.aiva.app.data.model.TranscribeResponse
import com.aiva.app.data.model.VerifyOtpResponse
import okhttp3.MultipartBody
import okhttp3.ResponseBody
import retrofit2.Response
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.PATCH
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query
import retrofit2.http.Multipart
import retrofit2.http.Part

interface AivaApiService {
    @POST("/api/auth/register")
    suspend fun register(@Body body: Map<String, String>): Response<ApiStatusMessage>

    @POST("/api/auth/login")
    suspend fun login(@Body body: Map<String, String>): Response<ApiStatusMessage>

    @POST("/api/auth/verify-otp")
    suspend fun verifyOtp(@Body body: Map<String, String>): Response<VerifyOtpResponse>

    @POST("/api/auth/refresh")
    suspend fun refreshToken(@Body body: Map<String, String>): Response<RefreshResponse>

    @POST("/api/auth/logout")
    suspend fun logout(@Body body: Map<String, String>): Response<ApiStatusMessage>

    @GET("/api/auth/me")
    suspend fun getMe(): Response<AuthMeResponse>

    @GET("/api/devices")
    suspend fun getDevices(): Response<DevicesListResponse>

    @POST("/api/devices/register")
    suspend fun registerDevice(@Body body: Map<String, @JvmSuppressWildcards Any?>): Response<RegisterDeviceResponse>

    @PATCH("/api/devices/{id}")
    suspend fun renameDevice(@Path("id") deviceId: String, @Body body: Map<String, String>): Response<ApiStatusMessage>

    @DELETE("/api/devices/{id}")
    suspend fun revokeDevice(@Path("id") deviceId: String): Response<ApiStatusMessage>

    @GET("/api/devices/approvals")
    suspend fun getDeviceApprovals(): Response<DeviceApprovalsResponse>

    @POST("/api/devices/{id}/approve")
    suspend fun approveDevice(@Path("id") deviceId: String): Response<ApiStatusMessage>

    @POST("/api/devices/{id}/deny")
    suspend fun denyDevice(@Path("id") deviceId: String): Response<ApiStatusMessage>

    @POST("/api/devices/{id}/request-approval-otp")
    suspend fun requestDeviceApprovalOtp(@Path("id") deviceId: String): Response<ApiStatusMessage>

    @POST("/api/devices/{id}/approve-otp")
    suspend fun approveDeviceWithOtp(@Path("id") deviceId: String, @Body body: Map<String, String>): Response<VerifyOtpResponse>

    @GET("/api/devices/audit-logs")
    suspend fun getAuditLogs(@Query("limit") limit: Int = 50): Response<AuditLogsResponse>

    @POST("/api/devices/{id}/execute")
    suspend fun executeDeviceTool(
        @Path("id") deviceId: String,
        @Body body: Map<String, @JvmSuppressWildcards Any?>
    ): Response<EnvelopeReplyDto>

    @GET("/api/tools")
    suspend fun getLiveTools(): Response<LiveToolsResponse>

    @GET("/api/history")
    suspend fun getHistory(): Response<HistoryResponse>

    @DELETE("/api/history")
    suspend fun clearHistory(): Response<ApiStatusMessage>

    @Multipart
    @POST("/api/voice/transcribe")
    suspend fun transcribeAudio(@Part audio: MultipartBody.Part): Response<TranscribeResponse>

    @POST("/api/voice/tts")
    suspend fun synthesizeTts(@Body body: Map<String, String>): Response<ResponseBody>

    @GET("/api/reminders")
    suspend fun getReminders(@Query("status") status: String? = null): Response<RemindersResponse>

    @POST("/api/reminders")
    suspend fun createReminder(@Body body: Map<String, @JvmSuppressWildcards Any?>): Response<ApiStatusMessage>

    @DELETE("/api/reminders/{id}")
    suspend fun deleteReminder(@Path("id") reminderId: String): Response<ApiStatusMessage>

    @GET("/api/settings")
    suspend fun getSettings(): Response<Map<String, Any?>>

    @POST("/api/settings")
    suspend fun saveSettings(@Body body: Map<String, @JvmSuppressWildcards Any?>): Response<ApiStatusMessage>

    // Discovery Mode
    @GET("/discovery/status")
    suspend fun getDiscoveryStatus(): Response<DiscoveryStatusDto>

    @POST("/discovery/toggle")
    suspend fun toggleDiscovery(@Body body: Map<String, Boolean>): Response<DiscoveryStatusDto>

    @POST("/discovery/run-now")
    suspend fun runDiscoveryNow(@Body body: Map<String, String?>): Response<ApiStatusMessage>

    @GET("/discovery/items")
    suspend fun getDiscoveryItems(
        @Query("status") status: String? = null,
        @Query("q") query: String? = null
    ): Response<DiscoveryItemsResponse>

    @PATCH("/discovery/items/{id}")
    suspend fun patchDiscoveryItem(
        @Path("id") itemId: String,
        @Body body: Map<String, @JvmSuppressWildcards Any?>
    ): Response<ApiStatusMessage>

    @GET("/discovery/topics")
    suspend fun getDiscoveryTopics(): Response<DiscoveryTopicsResponse>

    @POST("/discovery/topics")
    suspend fun addDiscoveryTopic(@Body body: Map<String, @JvmSuppressWildcards Any?>): Response<ApiStatusMessage>

    @DELETE("/discovery/topics/{id}")
    suspend fun deleteDiscoveryTopic(@Path("id") topicId: String): Response<ApiStatusMessage>
}
