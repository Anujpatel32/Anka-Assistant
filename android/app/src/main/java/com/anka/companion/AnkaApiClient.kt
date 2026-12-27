package com.anka.companion

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

class AnkaApiClient {
    private val http = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .build()

    suspend fun sendChat(config: PairingConfig, message: String): Result<String> = withContext(Dispatchers.IO) {
        if (!PairingValidator.isTailscaleHttpsUrl(config.baseUrl)) {
            return@withContext Result.failure(IllegalArgumentException("HTTPS over Tailscale is required."))
        }
        val bodyJson = JSONObject().put("command", message).toString()
        val req = Request.Builder()
            .url("${config.baseUrl.trimEnd('/')}/chat")
            .header("Authorization", "Bearer ${config.token}")
            .post(bodyJson.toRequestBody("application/json; charset=utf-8".toMediaType()))
            .build()
        try {
            http.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) {
                    return@withContext Result.failure(RuntimeException("HTTP ${resp.code}: token may be invalid or revoked."))
                }
                val reply = JSONObject(raw).optString("reply", "")
                Result.success(reply.ifBlank { "(Empty reply)" })
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }
}
