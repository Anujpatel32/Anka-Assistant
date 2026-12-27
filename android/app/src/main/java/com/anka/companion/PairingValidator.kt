package com.anka.companion

import java.net.URI

data class QrPairingInvite(
    val baseUrl: String,
    val code: String,
)

data class PairedDeviceConfig(
    val baseUrl: String,
    val deviceId: String,
    val verificationCode: String,
    val approved: Boolean,
)

object PairingValidator {
    fun isTailscaleHttpsUrl(rawUrl: String): Boolean {
        val trimmed = rawUrl.trim()
        if (trimmed.isEmpty()) return false
        val uri = try {
            URI(trimmed)
        } catch (_: Exception) {
            return false
        }
        if (!uri.scheme.equals("https", ignoreCase = true)) return false
        val host = uri.host?.lowercase() ?: return false
        if (host.contains("trycloudflare.com") || host.contains("cloudflare")) return false
        if (host.endsWith(".ts.net")) return true

        val parts = host.split(".")
        if (parts.size == 4 && parts.all { it.toIntOrNull() != null }) {
            val octets = parts.map { it.toInt() }
            if (octets[0] == 100 && octets[1] in 64..127 && octets.all { it in 0..255 }) {
                return true
            }
        }
        return false
    }

    fun parsePairingQr(rawValue: String): QrPairingInvite? {
        val trimmed = rawValue.trim()
        val uri = try {
            URI(trimmed)
        } catch (_: Exception) {
            return null
        }
        val base = buildString {
            append(uri.scheme ?: return null)
            append("://")
            append(uri.host ?: return null)
            if (uri.port != -1) append(":${uri.port}")
        }
        if (!isTailscaleHttpsUrl(base)) return null

        val params = (uri.rawQuery ?: "")
            .split("&")
            .mapNotNull { pair ->
                val idx = pair.indexOf('=')
                if (idx <= 0) null
                else pair.substring(0, idx) to java.net.URLDecoder.decode(pair.substring(idx + 1), "UTF-8")
            }
            .toMap()

        val code = params["code"]?.trim().orEmpty()
        if (code.isEmpty()) return null
        return QrPairingInvite(baseUrl = base, code = code)
    }
}
