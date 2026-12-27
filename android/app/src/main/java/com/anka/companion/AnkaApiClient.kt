package com.anka.companion

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

data class SystemStatus(
    val app: String,
    val status: String,
    val state: String,
    val allowlistedControls: List<String>,
)

data class MissedAlert(
    val id: Int,
    val timestamp: String,
    val message: String,
)

class AnkaApiClient {
    private val http = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .build()

    private fun ensureTailscaleHttps(config: PairingConfig) {
        if (!PairingValidator.isTailscaleHttpsUrl(config.baseUrl)) {
            throw IllegalArgumentException("HTTPS over Tailscale is required.")
        }
    }

    suspend fun fetchSystemStatus(config: PairingConfig): Result<SystemStatus> = withContext(Dispatchers.IO) {
        try {
            ensureTailscaleHttps(config)
            val req = Request.Builder()
                .url("${config.baseUrl.trimEnd('/')}/system_status")
                .header("Authorization", "Bearer ${config.token}")
                .get()
                .build()
            http.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) {
                    return@withContext Result.failure(RuntimeException("HTTP ${resp.code}: unauthorized or unreachable."))
                }
                val obj = JSONObject(raw)
                val arr = obj.optJSONArray("allowlisted_controls")
                val ctrls = buildList {
                    if (arr != null) {
                        for (i in 0 until arr.length()) add(arr.optString(i))
                    }
                }
                Result.success(
                    SystemStatus(
                        app = obj.optString("app", "ANKA"),
                        status = obj.optString("status", "unknown"),
                        state = obj.optString("state", "idle"),
                        allowlistedControls = ctrls,
                    ),
                )
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun sendControl(config: PairingConfig, action: String): Result<String> = withContext(Dispatchers.IO) {
        try {
            ensureTailscaleHttps(config)
            val bodyJson = JSONObject().put("action", action.trim().lowercase()).toString()
            val req = Request.Builder()
                .url("${config.baseUrl.trimEnd('/')}/control")
                .header("Authorization", "Bearer ${config.token}")
                .post(bodyJson.toRequestBody("application/json; charset=utf-8".toMediaType()))
                .build()
            http.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) {
                    return@withContext Result.failure(RuntimeException("HTTP ${resp.code}: control rejected by server."))
                }
                Result.success("Control '$action' sent.")
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun sendCommand(config: PairingConfig, command: String): Result<String> = withContext(Dispatchers.IO) {
        try {
            ensureTailscaleHttps(config)
            val bodyJson = JSONObject().put("command", command).toString()
            val req = Request.Builder()
                .url("${config.baseUrl.trimEnd('/')}/command")
                .header("Authorization", "Bearer ${config.token}")
                .post(bodyJson.toRequestBody("application/json; charset=utf-8".toMediaType()))
                .build()
            http.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) {
                    return@withContext Result.failure(RuntimeException("HTTP ${resp.code}: command rejected by server."))
                }
                Result.success("Sent to PC (only LOW-risk allowlisted actions run remotely).")
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun fetchMissedAlerts(config: PairingConfig, sinceId: Int): Result<Pair<List<MissedAlert>, Int>> = withContext(Dispatchers.IO) {
        try {
            ensureTailscaleHttps(config)
            val req = Request.Builder()
                .url("${config.baseUrl.trimEnd('/')}/alerts?since_id=$sinceId")
                .header("Authorization", "Bearer ${config.token}")
                .get()
                .build()
            http.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) {
                    return@withContext Result.failure(RuntimeException("HTTP ${resp.code}: failed to fetch missed alerts."))
                }
                val obj = JSONObject(raw)
                val arr = obj.optJSONArray("alerts")
                val alerts = buildList {
                    if (arr != null) {
                        for (i in 0 until arr.length()) {
                            val item = arr.getJSONObject(i)
                            add(
                                MissedAlert(
                                    id = item.optInt("id", 0),
                                    timestamp = item.optString("timestamp", ""),
                                    message = item.optString("message", ""),
                                ),
                            )
                        }
                    }
                }
                Result.success(alerts to obj.optInt("latest_id", sinceId))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun sendChat(config: PairingConfig, message: String): Result<String> = withContext(Dispatchers.IO) {
        try {
            ensureTailscaleHttps(config)
            val bodyJson = JSONObject().put("command", message).toString()
            val req = Request.Builder()
                .url("${config.baseUrl.trimEnd('/')}/chat")
                .header("Authorization", "Bearer ${config.token}")
                .post(bodyJson.toRequestBody("application/json; charset=utf-8".toMediaType()))
                .build()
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
