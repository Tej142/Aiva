package com.aiva.app.data.remote

import com.aiva.app.core.security.SecureTokenStore
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.Interceptor
import okhttp3.Response
import javax.inject.Inject
import javax.inject.Singleton

/**
 * Dynamically rewrites base host to the user's configured ServerUrl and injects Authorization Bearer header.
 */
@Singleton
class AuthInterceptor @Inject constructor(
    private val tokenStore: SecureTokenStore
) : Interceptor {
    override fun intercept(chain: Interceptor.Chain): Response {
        val original = chain.request()
        val snapshot = tokenStore.load()
        val configuredBase = snapshot.serverUrl.toHttpUrlOrNull()

        val targetUrl = if (configuredBase != null) {
            original.url.newBuilder()
                .scheme(configuredBase.scheme)
                .host(configuredBase.host)
                .port(configuredBase.port)
                .build()
        } else {
            original.url
        }

        val builder = original.newBuilder().url(targetUrl)
        val path = original.url.encodedPath
        val isPublicAuth = path == "/api/auth/register" ||
            path == "/api/auth/login" ||
            path == "/api/auth/verify-otp" ||
            path == "/api/auth/refresh" ||
            path == "/api/auth/logout"

        if (!isPublicAuth && snapshot.accessToken.isNotBlank() && original.header("Authorization") == null) {
            builder.header("Authorization", "Bearer ${snapshot.accessToken}")
        }
        return chain.proceed(builder.build())
    }
}
