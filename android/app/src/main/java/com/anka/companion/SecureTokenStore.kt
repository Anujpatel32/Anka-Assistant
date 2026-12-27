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

    fun save(config: PairingConfig) {
        prefs.edit()
            .putString("base_url", config.baseUrl)
            .putString("token", config.token)
            .putString("phone_id", config.phoneId)
            .apply()
    }

    fun load(): PairingConfig? {
        val url = prefs.getString("base_url", null)?.trim().orEmpty()
        val tok = prefs.getString("token", null)?.trim().orEmpty()
        val pid = prefs.getString("phone_id", "")?.trim().orEmpty()
        if (url.isEmpty() || tok.isEmpty() || !PairingValidator.isTailscaleHttpsUrl(url)) {
            return null
        }
        return PairingConfig(baseUrl = url, token = tok, phoneId = pid)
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
