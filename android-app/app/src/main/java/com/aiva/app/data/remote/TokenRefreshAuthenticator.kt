package com.aiva.app.data.remote

import com.aiva.app.core.security.SecureTokenStore
import com.aiva.app.data.model.RefreshResponse
import com.google.gson.Gson
import okhttp3.Authenticator
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.Route
import javax.inject.Inject
import javax.inject.Singleton

@Singleton
class TokenRefreshAuthenticator @Inject constructor(
    private val tokenStore: SecureTokenStore,
    private val gson: Gson
) : Authenticator {
    private val refreshLock = Any()
    private val bareClient = OkHttpClient()

    override fun authenticate(route: Route?, response: Response): Request? {
        if (response.request.url.encodedPath.startsWith("/api/auth/")) {
            return null
        }
        if (responseCount(response) >= 2) return null

        synchronized(refreshLock) {
            val current = tokenStore.load()
            val reqAuth = response.request.header("Authorization")
            if (current.accessToken.isNotBlank() && reqAuth != "Bearer ${current.accessToken}") {
                return response.request.newBuilder()
                    .header("Authorization", "Bearer ${current.accessToken}")
                    .build()
            }

            if (current.refreshToken.isBlank()) return null

            val refreshUrl = "${current.serverUrl.trimEnd('/')}/api/auth/refresh"
            val payload = gson.toJson(mapOf("refresh_token" to current.refreshToken))
            val req = Request.Builder()
                .url(refreshUrl)
                .post(payload.toRequestBody("application/json".toMediaType()))
                .build()

            return try {
                bareClient.newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful) {
                        if (resp.code == 401) tokenStore.clearAuthKeepServer()
                        return null
                    }
                    val bodyStr = resp.body?.string() ?: return null
                    val parsed = gson.fromJson(bodyStr, RefreshResponse::class.java)
                    val next = parsed?.tokens ?: return null
                    if (next.accessToken.isBlank()) return null

                    tokenStore.save(
                        current.copy(
                            accessToken = next.accessToken,
                            refreshToken = next.refreshToken.ifBlank { current.refreshToken }
                        )
                    )
                    response.request.newBuilder()
                        .header("Authorization", "Bearer ${next.accessToken}")
                        .build()
                }
            } catch (_: Exception) {
                null
            }
        }
    }

    private fun responseCount(response: Response): Int {
        var r: Response? = response
        var count = 1
        while (r?.priorResponse != null) {
            count++
            r = r.priorResponse
        }
        return count
    }
}
