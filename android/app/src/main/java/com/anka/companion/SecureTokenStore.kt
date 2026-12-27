package com.anka.companion

import android.content.Context
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

class SecureTokenStore(context: Context) {
    private val masterKey = MasterKey.Builder(context)
        .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
        .build()

    private val prefs = EncryptedSharedPreferences.create(
        context,
        "anka_secure_pairing",
        masterKey,
        EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
        EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
    )

    fun saveDevice(config: PairedDeviceConfig) {
        prefs.edit()
            .putString("base_url", config.baseUrl)
            .putString("device_id", config.deviceId)
            .putString("verification_code", config.verificationCode)
            .putBoolean("approved", config.approved)
            .apply()
    }

    fun loadDevice(): PairedDeviceConfig? {
        val url = prefs.getString("base_url", null)?.trim().orEmpty()
        val devId = prefs.getString("device_id", null)?.trim().orEmpty()
        val vcode = prefs.getString("verification_code", null)?.trim().orEmpty()
        val approved = prefs.getBoolean("approved", false)
        if (url.isEmpty() || devId.isEmpty() || !PairingValidator.isTailscaleHttpsUrl(url)) {
            return null
        }
        return PairedDeviceConfig(
            baseUrl = url,
            deviceId = devId,
            verificationCode = vcode,
            approved = approved,
        )
    }

    fun saveSession(token: String, expiresInSeconds: Int) {
        val expMs = System.currentTimeMillis() + (expiresInSeconds * 1000L) - 10_000L
        prefs.edit()
            .putString("session_token", token)
            .putLong("session_expires_at", expMs)
            .apply()
    }

    fun loadValidSession(): String? {
        val tok = prefs.getString("session_token", null)?.trim().orEmpty()
        val exp = prefs.getLong("session_expires_at", 0L)
        if (tok.isEmpty() || System.currentTimeMillis() >= exp) return null
        return tok
    }

    fun clearSession() {
        prefs.edit().remove("session_token").remove("session_expires_at").apply()
    }

    fun isAlertsEnabled(): Boolean = prefs.getBoolean("alerts_enabled", false)

    fun setAlertsEnabled(enabled: Boolean) {
        prefs.edit().putBoolean("alerts_enabled", enabled).apply()
    }

    fun getLastAlertId(): Int = prefs.getInt("last_alert_id", 0)

    fun setLastAlertId(id: Int) {
        prefs.edit().putInt("last_alert_id", id).apply()
    }

    fun clear() {
        prefs.edit().clear().apply()
    }
}
