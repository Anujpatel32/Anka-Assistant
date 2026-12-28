package com.anka.companion

import android.os.Build
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.net.URLEncoder
import java.util.concurrent.TimeUnit

data class TopAppUsage(
    val name: String,
    val ramMb: Double,
    val cpuPercent: Double,
)

data class SystemStatus(
    val app: String,
    val status: String,
    val state: String,
    val deviceName: String,
    val allowlistedControls: List<String>,
    val taskRunning: Boolean = false,
    val activeTaskGoal: String = "",
    val cpuPercent: Double = 0.0,
    val ramPercent: Double = 0.0,
    val ramUsedGb: Double = 0.0,
    val ramTotalGb: Double = 0.0,
    val diskPercent: Double = 0.0,
    val diskFreeGb: Double = 0.0,
    val batteryPercent: Int? = null,
    val batteryPlugged: Boolean? = null,
    val topApps: List<TopAppUsage> = emptyList(),
)

data class MissedAlert(
    val id: Int,
    val timestamp: String,
    val message: String,
)

data class ActionHistoryItem(
    val timestamp: String,
    val actionName: String,
    val risk: String,
    val origin: String,
    val approved: Boolean,
    val summary: String,
)

data class PcFileItem(
    val name: String,
    val sizeBytes: Long,
)

data class PcFileListResponse(
    val enabled: Boolean,
    val files: List<PcFileItem>,
    val maxBytes: Long = 100L * 1024L * 1024L,
    val message: String = "",
)

class AnkaApiClient {
    private val http = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .retryOnConnectionFailure(false)
        .build()

    // Longer than the PC server's 25s command timeout; never auto-retries commands.
    private val commandHttp = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(45, TimeUnit.SECONDS)
        .retryOnConnectionFailure(false)
        .build()

    private fun ensureTailscaleHttps(baseUrl: String) {
        if (!PairingValidator.isTailscaleHttpsUrl(baseUrl)) {
            throw IllegalArgumentException("HTTPS over Tailscale is required.")
        }
    }

    suspend fun requestPair(invite: QrPairingInvite): Result<PairedDeviceConfig> = withContext(Dispatchers.IO) {
        try {
            ensureTailscaleHttps(invite.baseUrl)
            val pubB64 = KeystoreAuth.getPublicKeyBase64()
            val bodyJson = JSONObject()
                .put("code", invite.code)
                .put("device_name", "${Build.MANUFACTURER} ${Build.MODEL}".trim())
                .put("public_key_b64", pubB64)
                .toString()
            val req = Request.Builder()
                .url("${invite.baseUrl.trimEnd('/')}/pair/request")
                .post(bodyJson.toRequestBody("application/json; charset=utf-8".toMediaType()))
                .build()
            http.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) {
                    val detail = runCatching { JSONObject(raw).optString("detail") }.getOrDefault("")
                    return@withContext Result.failure(RuntimeException(detail.ifBlank { "Pair rejected (HTTP ${resp.code})" }))
                }
                val obj = JSONObject(raw)
                Result.success(
                    PairedDeviceConfig(
                        baseUrl = invite.baseUrl.trimEnd('/'),
                        deviceId = obj.getString("device_id"),
                        verificationCode = obj.getString("verification_code"),
                        approved = obj.optBoolean("approved", false),
                    ),
                )
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun checkPairStatus(dev: PairedDeviceConfig): Result<Boolean> = withContext(Dispatchers.IO) {
        try {
            ensureTailscaleHttps(dev.baseUrl)
            val req = Request.Builder()
                .url("${dev.baseUrl}/pair/status?device_id=${dev.deviceId}")
                .get()
                .build()
            http.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) {
                    return@withContext Result.failure(RuntimeException("Device not paired or removed (HTTP ${resp.code})."))
                }
                Result.success(JSONObject(raw).optBoolean("approved", false))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    private fun obtainSessionSync(dev: PairedDeviceConfig, store: SecureTokenStore): String {
        store.loadValidSession()?.let { return it }
        ensureTailscaleHttps(dev.baseUrl)

        val chalBody = JSONObject().put("device_id", dev.deviceId).toString()
        val chalReq = Request.Builder()
            .url("${dev.baseUrl}/auth/challenge")
            .post(chalBody.toRequestBody("application/json; charset=utf-8".toMediaType()))
            .build()
        val nonce = http.newCall(chalReq).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw RuntimeException("Challenge failed (HTTP ${resp.code}): device not approved or removed.")
            JSONObject(raw).getString("nonce")
        }

        val sigB64 = KeystoreAuth.signChallenge(nonce, dev.deviceId)
        val sessBody = JSONObject()
            .put("device_id", dev.deviceId)
            .put("nonce", nonce)
            .put("signature_b64", sigB64)
            .toString()
        val sessReq = Request.Builder()
            .url("${dev.baseUrl}/auth/session")
            .post(sessBody.toRequestBody("application/json; charset=utf-8".toMediaType()))
            .build()
        return http.newCall(sessReq).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw RuntimeException("Session exchange failed (HTTP ${resp.code}).")
            val obj = JSONObject(raw)
            val tok = obj.getString("session_token")
            val exp = obj.optInt("expires_in", 900)
            store.saveSession(tok, exp)
            tok
        }
    }

    private fun executeAuthed(
        dev: PairedDeviceConfig,
        store: SecureTokenStore,
        buildReq: (String) -> Request,
    ): String {
        var session = obtainSessionSync(dev, store)
        http.newCall(buildReq(session)).execute().use { resp ->
            if (resp.code == 401 || resp.code == 403) {
                store.clearSession()
                session = obtainSessionSync(dev, store)
                http.newCall(buildReq(session)).execute().use { retry ->
                    val raw = retry.body?.string().orEmpty()
                    if (!retry.isSuccessful) throw RuntimeException("HTTP ${retry.code}: unauthorized or removed.")
                    return raw
                }
            }
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw RuntimeException("HTTP ${resp.code}: request failed.")
            return raw
        }
    }

    suspend fun fetchSystemStatus(dev: PairedDeviceConfig, store: SecureTokenStore): Result<SystemStatus> =
        withContext(Dispatchers.IO) {
            runCatching {
                val raw = executeAuthed(dev, store) { tok ->
                    Request.Builder()
                        .url("${dev.baseUrl}/system_status")
                        .header("Authorization", "Bearer $tok")
                        .header("X-Device-Id", dev.deviceId)
                        .get()
                        .build()
                }
                val obj = JSONObject(raw)
                val arr = obj.optJSONArray("allowlisted_controls")
                val ctrls = buildList {
                    if (arr != null) for (i in 0 until arr.length()) add(arr.optString(i))
                }
                val appsArr = obj.optJSONArray("top_apps")
                val apps = buildList {
                    if (appsArr != null) {
                        for (i in 0 until appsArr.length()) {
                            val a = appsArr.getJSONObject(i)
                            add(
                                TopAppUsage(
                                    name = a.optString("name", ""),
                                    ramMb = a.optDouble("ram_mb", 0.0),
                                    cpuPercent = a.optDouble("cpu_percent", 0.0),
                                ),
                            )
                        }
                    }
                }
                SystemStatus(
                    app = obj.optString("app", "ANKA"),
                    status = obj.optString("status", "unknown"),
                    state = obj.optString("state", "idle"),
                    deviceName = obj.optString("device_name", ""),
                    allowlistedControls = ctrls,
                    taskRunning = obj.optBoolean("task_running", false),
                    activeTaskGoal = obj.optString("active_task_goal", ""),
                    cpuPercent = obj.optDouble("cpu_percent", 0.0),
                    ramPercent = obj.optDouble("ram_percent", 0.0),
                    ramUsedGb = obj.optDouble("ram_used_gb", 0.0),
                    ramTotalGb = obj.optDouble("ram_total_gb", 0.0),
                    diskPercent = obj.optDouble("disk_percent", 0.0),
                    diskFreeGb = obj.optDouble("disk_free_gb", 0.0),
                    batteryPercent = if (obj.isNull("battery_percent")) null else obj.optInt("battery_percent"),
                    batteryPlugged = if (obj.isNull("battery_plugged")) null else obj.optBoolean("battery_plugged"),
                    topApps = apps,
                )
            }
        }

    suspend fun sendChat(dev: PairedDeviceConfig, store: SecureTokenStore, message: String): Result<String> =
        withContext(Dispatchers.IO) {
            runCatching {
                val body = JSONObject().put("command", message).toString()
                val raw = executeAuthed(dev, store) { tok ->
                    Request.Builder()
                        .url("${dev.baseUrl}/chat")
                        .header("Authorization", "Bearer $tok")
                        .header("X-Device-Id", dev.deviceId)
                        .post(body.toRequestBody("application/json; charset=utf-8".toMediaType()))
                        .build()
                }
                JSONObject(raw).optString("reply", "").ifBlank { "(Empty reply)" }
            }
        }

    suspend fun fetchTasks(dev: PairedDeviceConfig, store: SecureTokenStore): Result<String> =
        withContext(Dispatchers.IO) {
            runCatching {
                val raw = executeAuthed(dev, store) { tok ->
                    Request.Builder()
                        .url("${dev.baseUrl}/tasks")
                        .header("Authorization", "Bearer $tok")
                        .header("X-Device-Id", dev.deviceId)
                        .get()
                        .build()
                }
                JSONObject(raw).optString("tasks", "")
            }
        }

    suspend fun fetchReminders(dev: PairedDeviceConfig, store: SecureTokenStore): Result<String> =
        withContext(Dispatchers.IO) {
            runCatching {
                val raw = executeAuthed(dev, store) { tok ->
                    Request.Builder()
                        .url("${dev.baseUrl}/reminders")
                        .header("Authorization", "Bearer $tok")
                        .header("X-Device-Id", dev.deviceId)
                        .get()
                        .build()
                }
                JSONObject(raw).optString("reminders", "")
            }
        }

    suspend fun addTask(
        dev: PairedDeviceConfig,
        store: SecureTokenStore,
        title: String,
        priority: String = "normal",
    ): Result<String> = withContext(Dispatchers.IO) {
        runCatching {
            val body = JSONObject().put("title", title).put("priority", priority).toString()
            val raw = executeAuthed(dev, store) { tok ->
                Request.Builder()
                    .url("${dev.baseUrl}/tasks/add")
                    .header("Authorization", "Bearer $tok")
                    .header("X-Device-Id", dev.deviceId)
                    .post(body.toRequestBody("application/json; charset=utf-8".toMediaType()))
                    .build()
            }
            JSONObject(raw).optString("result", "Task added.")
        }
    }

    suspend fun completeTask(
        dev: PairedDeviceConfig,
        store: SecureTokenStore,
        todoId: Int,
    ): Result<String> = withContext(Dispatchers.IO) {
        runCatching {
            val body = JSONObject().put("todo_id", todoId).toString()
            val raw = executeAuthed(dev, store) { tok ->
                Request.Builder()
                    .url("${dev.baseUrl}/tasks/complete")
                    .header("Authorization", "Bearer $tok")
                    .header("X-Device-Id", dev.deviceId)
                    .post(body.toRequestBody("application/json; charset=utf-8".toMediaType()))
                    .build()
            }
            JSONObject(raw).optString("result", "Task completed.")
        }
    }

    suspend fun addReminder(
        dev: PairedDeviceConfig,
        store: SecureTokenStore,
        message: String,
        dueAt: String,
    ): Result<String> = withContext(Dispatchers.IO) {
        runCatching {
            val body = JSONObject().put("message", message).put("due_at", dueAt).toString()
            val raw = executeAuthed(dev, store) { tok ->
                Request.Builder()
                    .url("${dev.baseUrl}/reminders/add")
                    .header("Authorization", "Bearer $tok")
                    .header("X-Device-Id", dev.deviceId)
                    .post(body.toRequestBody("application/json; charset=utf-8".toMediaType()))
                    .build()
            }
            JSONObject(raw).optString("result", "Reminder added.")
        }
    }

    suspend fun sendCommand(dev: PairedDeviceConfig, store: SecureTokenStore, command: String): Result<String> =
        withContext(Dispatchers.IO) {
            runCatching {
                val tok = obtainSessionSync(dev, store)
                val body = JSONObject().put("command", command).toString()
                val req = Request.Builder()
                    .url("${dev.baseUrl}/command")
                    .header("Authorization", "Bearer $tok")
                    .header("X-Device-Id", dev.deviceId)
                    .post(body.toRequestBody("application/json; charset=utf-8".toMediaType()))
                    .build()
                try {
                    commandHttp.newCall(req).execute().use { resp ->
                        val raw = resp.body?.string().orEmpty()
                        if (!resp.isSuccessful) {
                            if (resp.code == 401 || resp.code == 403) store.clearSession()
                            throw RuntimeException("HTTP ${resp.code}: command rejected.")
                        }
                        JSONObject(raw).optString("result", "").ifBlank { "Command completed." }
                    }
                } catch (e: java.net.SocketTimeoutException) {
                    "Timed out waiting for PC (command may still be running or status is unknown)."
                }
            }
        }

    suspend fun sendControl(dev: PairedDeviceConfig, store: SecureTokenStore, action: String): Result<String> =
        withContext(Dispatchers.IO) {
            runCatching {
                val body = JSONObject().put("action", action.trim().lowercase()).toString()
                val raw = executeAuthed(dev, store) { tok ->
                    Request.Builder()
                        .url("${dev.baseUrl}/control")
                        .header("Authorization", "Bearer $tok")
                        .header("X-Device-Id", dev.deviceId)
                        .post(body.toRequestBody("application/json; charset=utf-8".toMediaType()))
                        .build()
                }
                JSONObject(raw).optString("message", "").ifBlank { "Control '$action' sent." }
            }
        }

    suspend fun fetchMissedAlerts(
        dev: PairedDeviceConfig,
        store: SecureTokenStore,
        sinceId: Int,
    ): Result<Pair<List<MissedAlert>, Int>> = withContext(Dispatchers.IO) {
        runCatching {
            val raw = executeAuthed(dev, store) { tok ->
                Request.Builder()
                    .url("${dev.baseUrl}/alerts?since_id=$sinceId")
                    .header("Authorization", "Bearer $tok")
                    .header("X-Device-Id", dev.deviceId)
                    .get()
                    .build()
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
            alerts to obj.optInt("latest_id", sinceId)
        }
    }

    suspend fun fetchActionHistory(
        dev: PairedDeviceConfig,
        store: SecureTokenStore,
        limit: Int = 30,
    ): Result<List<ActionHistoryItem>> = withContext(Dispatchers.IO) {
        runCatching {
            val raw = executeAuthed(dev, store) { tok ->
                Request.Builder()
                    .url("${dev.baseUrl}/action_history?limit=$limit")
                    .header("Authorization", "Bearer $tok")
                    .header("X-Device-Id", dev.deviceId)
                    .get()
                    .build()
            }
            val arr = JSONObject(raw).optJSONArray("entries")
            buildList {
                if (arr != null) {
                    for (i in 0 until arr.length()) {
                        val item = arr.getJSONObject(i)
                        add(
                            ActionHistoryItem(
                                timestamp = item.optString("timestamp", ""),
                                actionName = item.optString("action_name", ""),
                                risk = item.optString("risk", ""),
                                origin = item.optString("origin", ""),
                                approved = item.optBoolean("approved", false),
                                summary = item.optString("summary", ""),
                            ),
                        )
                    }
                }
            }
        }
    }

    suspend fun fetchFiles(
        dev: PairedDeviceConfig,
        store: SecureTokenStore,
    ): Result<PcFileListResponse> = withContext(Dispatchers.IO) {
        runCatching {
            val raw = executeAuthed(dev, store) { tok ->
                Request.Builder()
                    .url("${dev.baseUrl}/files/list")
                    .header("Authorization", "Bearer $tok")
                    .header("X-Device-Id", dev.deviceId)
                    .get()
                    .build()
            }
            val obj = JSONObject(raw)
            val arr = obj.optJSONArray("files")
            val files = buildList {
                if (arr != null) {
                    for (i in 0 until arr.length()) {
                        val item = arr.getJSONObject(i)
                        add(
                            PcFileItem(
                                name = item.optString("name", ""),
                                sizeBytes = item.optLong("size_bytes", 0L),
                            ),
                        )
                    }
                }
            }
            PcFileListResponse(
                enabled = obj.optBoolean("enabled", false),
                files = files,
                maxBytes = obj.optLong("max_bytes", 100L * 1024L * 1024L),
                message = obj.optString("message", ""),
            )
        }
    }

    suspend fun uploadFile(
        dev: PairedDeviceConfig,
        store: SecureTokenStore,
        filename: String,
        bytes: ByteArray,
    ): Result<String> = withContext(Dispatchers.IO) {
        runCatching {
            val maxBytes = 100L * 1024L * 1024L
            if (bytes.size.toLong() > maxBytes) {
                throw IllegalArgumentException("File exceeds the 100 MB limit.")
            }
            val encodedName = URLEncoder.encode(filename, "UTF-8").replace("+", "%20")
            val raw = executeAuthed(dev, store) { tok ->
                Request.Builder()
                    .url("${dev.baseUrl}/files/upload?name=$encodedName")
                    .header("Authorization", "Bearer $tok")
                    .header("X-Device-Id", dev.deviceId)
                    .post(bytes.toRequestBody("application/octet-stream".toMediaType()))
                    .build()
            }
            val obj = JSONObject(raw)
            val saved = obj.optJSONObject("file")?.optString("name", filename) ?: filename
            "Sent '$saved' to PC."
        }
    }

    suspend fun downloadFile(
        dev: PairedDeviceConfig,
        store: SecureTokenStore,
        filename: String,
    ): Result<ByteArray> = withContext(Dispatchers.IO) {
        runCatching {
            val encodedName = URLEncoder.encode(filename, "UTF-8").replace("+", "%20")
            val tok = obtainSessionSync(dev, store)
            val req = Request.Builder()
                .url("${dev.baseUrl}/files/download?name=$encodedName")
                .header("Authorization", "Bearer $tok")
                .header("X-Device-Id", dev.deviceId)
                .get()
                .build()
            commandHttp.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) {
                    if (resp.code == 401 || resp.code == 403) store.clearSession()
                    throw RuntimeException("HTTP ${resp.code}: download rejected.")
                }
                val data = resp.body?.bytes() ?: ByteArray(0)
                if (data.size.toLong() > 100L * 1024L * 1024L) {
                    throw IllegalArgumentException("File exceeds the 100 MB limit.")
                }
                data
            }
        }
    }

    suspend fun fetchCommandResult(
        dev: PairedDeviceConfig,
        store: SecureTokenStore,
        commandId: String? = null,
    ): Result<Pair<String, String>> = withContext(Dispatchers.IO) {
        runCatching {
            val q = if (!commandId.isNullOrBlank()) {
                "?command_id=${URLEncoder.encode(commandId, "UTF-8").replace("+", "%20")}"
            } else {
                ""
            }
            val tok = obtainSessionSync(dev, store)
            val req = Request.Builder()
                .url("${dev.baseUrl}/command/result$q")
                .header("Authorization", "Bearer $tok")
                .header("X-Device-Id", dev.deviceId)
                .get()
                .build()
            http.newCall(req).execute().use { resp ->
                if (resp.code == 404) {
                    return@runCatching "not_found" to "Command result not found."
                }
                if (!resp.isSuccessful) {
                    if (resp.code == 401 || resp.code == 403) store.clearSession()
                    throw RuntimeException("HTTP ${resp.code}: failed to fetch command result.")
                }
                val obj = JSONObject(resp.body?.string().orEmpty())
                obj.optString("status", "unknown") to obj.optString("result", "")
            }
        }
    }

    suspend fun unpairOnServer(dev: PairedDeviceConfig, store: SecureTokenStore) = withContext(Dispatchers.IO) {
        runCatching {
            executeAuthed(dev, store) { tok ->
                Request.Builder()
                    .url("${dev.baseUrl}/pair/unpair")
                    .header("Authorization", "Bearer $tok")
                    .header("X-Device-Id", dev.deviceId)
                    .post("{}".toRequestBody("application/json; charset=utf-8".toMediaType()))
                    .build()
            }
        }
    }
}
