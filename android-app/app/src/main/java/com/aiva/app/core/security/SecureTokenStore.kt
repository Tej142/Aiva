package com.aiva.app.core.security

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import com.aiva.app.BuildConfig
import dagger.hilt.android.qualifiers.ApplicationContext
import java.nio.charset.StandardCharsets
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import javax.inject.Inject
import javax.inject.Singleton

data class AuthSessionSnapshot(
    val accessToken: String = "",
    val refreshToken: String = "",
    val deviceToken: String = "",
    val deviceId: String = "",
    val deviceName: String = "",
    val userId: String = "",
    val userEmail: String = "",
    val userName: String = "",
    val serverUrl: String = BuildConfig.DEFAULT_SERVER_URL
)

/**
 * Stores tokens and session identity encrypted at rest via Android Keystore AES-256-GCM.
 * Never persists plaintext JWTs or device tokens on disk.
 */
@Singleton
class SecureTokenStore @Inject constructor(
    @ApplicationContext context: Context
) {
    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    private val lock = Any()

    fun load(): AuthSessionSnapshot = synchronized(lock) {
        AuthSessionSnapshot(
            accessToken = decrypt(KEY_ACCESS),
            refreshToken = decrypt(KEY_REFRESH),
            deviceToken = decrypt(KEY_DEVICE_TOKEN),
            deviceId = prefs.getString(KEY_DEVICE_ID, "") ?: "",
            deviceName = prefs.getString(KEY_DEVICE_NAME, "") ?: "",
            userId = prefs.getString(KEY_USER_ID, "") ?: "",
            userEmail = prefs.getString(KEY_USER_EMAIL, "") ?: "",
            userName = prefs.getString(KEY_USER_NAME, "") ?: "",
            serverUrl = normalizeServerUrl(prefs.getString(KEY_SERVER_URL, BuildConfig.DEFAULT_SERVER_URL))
        )
    }

    fun save(snapshot: AuthSessionSnapshot) = synchronized(lock) {
        val cleanUrl = normalizeServerUrl(snapshot.serverUrl)
        prefs.edit()
            .putString(KEY_ACCESS, encrypt(snapshot.accessToken))
            .putString(KEY_REFRESH, encrypt(snapshot.refreshToken))
            .putString(KEY_DEVICE_TOKEN, encrypt(snapshot.deviceToken))
            .putString(KEY_DEVICE_ID, snapshot.deviceId)
            .putString(KEY_DEVICE_NAME, snapshot.deviceName)
            .putString(KEY_USER_ID, snapshot.userId)
            .putString(KEY_USER_EMAIL, snapshot.userEmail)
            .putString(KEY_USER_NAME, snapshot.userName)
            .putString(KEY_SERVER_URL, cleanUrl)
            .apply()
    }

    fun updateServerUrl(rawUrl: String): String = synchronized(lock) {
        val normalized = normalizeServerUrl(rawUrl)
        prefs.edit().putString(KEY_SERVER_URL, normalized).apply()
        normalized
    }

    fun clearAuthKeepServer() = synchronized(lock) {
        val server = normalizeServerUrl(prefs.getString(KEY_SERVER_URL, BuildConfig.DEFAULT_SERVER_URL))
        prefs.edit().clear().putString(KEY_SERVER_URL, server).apply()
    }

    private fun getOrCreateKey(): SecretKey {
        val ks = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
        val existing = ks.getEntry(KEY_ALIAS, null) as? KeyStore.SecretKeyEntry
        if (existing != null) return existing.secretKey

        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, ANDROID_KEYSTORE)
        gen.init(
            KeyGenParameterSpec.Builder(
                KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }

    private fun encrypt(plain: String): String {
        if (plain.isEmpty()) return ""
        val cipher = Cipher.getInstance(AES_GCM_TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey())
        val iv = cipher.iv
        val ciphertext = cipher.doFinal(plain.toByteArray(StandardCharsets.UTF_8))
        val combined = ByteArray(1 + iv.size + ciphertext.size)
        combined[0] = iv.size.toByte()
        System.arraycopy(iv, 0, combined, 1, iv.size)
        System.arraycopy(ciphertext, 0, combined, 1 + iv.size, ciphertext.size)
        return Base64.encodeToString(combined, Base64.NO_WRAP)
    }

    private fun decrypt(prefKey: String): String {
        val encoded = prefs.getString(prefKey, null) ?: return ""
        if (encoded.isEmpty()) return ""
        return try {
            val combined = Base64.decode(encoded, Base64.NO_WRAP)
            val ivLen = combined[0].toInt() and 0xFF
            val iv = combined.copyOfRange(1, 1 + ivLen)
            val ciphertext = combined.copyOfRange(1 + ivLen, combined.size)
            val cipher = Cipher.getInstance(AES_GCM_TRANSFORMATION)
            cipher.init(Cipher.DECRYPT_MODE, getOrCreateKey(), GCMParameterSpec(128, iv))
            String(cipher.doFinal(ciphertext), StandardCharsets.UTF_8)
        } catch (_: Exception) {
            ""
        }
    }

    companion object {
        private const val PREFS_NAME = "aiva_secure_tokens"
        private const val ANDROID_KEYSTORE = "AndroidKeyStore"
        private const val KEY_ALIAS = "aiva_token_master_key_v1"
        private const val AES_GCM_TRANSFORMATION = "AES/GCM/NoPadding"

        private const val KEY_ACCESS = "enc_access_token"
        private const val KEY_REFRESH = "enc_refresh_token"
        private const val KEY_DEVICE_TOKEN = "enc_device_token"
        private const val KEY_DEVICE_ID = "device_id"
        private const val KEY_DEVICE_NAME = "device_name"
        private const val KEY_USER_ID = "user_id"
        private const val KEY_USER_EMAIL = "user_email"
        private const val KEY_USER_NAME = "user_name"
        private const val KEY_SERVER_URL = "server_url"

        fun normalizeServerUrl(raw: String?): String {
            val clean = (raw ?: "").trim().trimEnd('/')
            if (clean.isEmpty()) return BuildConfig.DEFAULT_SERVER_URL
            if (clean.startsWith("https://", ignoreCase = true)) return clean
            if (BuildConfig.ALLOW_CLEARTEXT_DEV && clean.startsWith("http://", ignoreCase = true)) {
                return clean
            }
            return BuildConfig.DEFAULT_SERVER_URL
        }

        fun toWebSocketUrl(httpBaseUrl: String, relativePath: String): String {
            val norm = normalizeServerUrl(httpBaseUrl)
            val wsBase = if (norm.startsWith("https://", ignoreCase = true)) {
                "wss://" + norm.substring("https://".length)
            } else {
                "ws://" + norm.substring("http://".length)
            }
            val rel = if (relativePath.startsWith("/")) relativePath else "/$relativePath"
            return wsBase + rel
        }
    }
}
