package com.anka.companion

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.provider.OpenableColumns
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import kotlinx.coroutines.launch

data class ChatLine(val sender: String, val text: String)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val tokenStore = SecureTokenStore(applicationContext)
        val api = AnkaApiClient()

        setContent {
            MaterialTheme(
                colorScheme = darkColorScheme(
                    primary = Color(0xFFD9303E),
                    background = Color(0xFF121216),
                    surface = Color(0xFF1B1B22),
                ),
            ) {
                Surface(modifier = Modifier.fillMaxSize()) {
                    var device by remember { mutableStateOf(tokenStore.loadDevice()) }
                    var statusMsg by remember { mutableStateOf("") }
                    val scope = rememberCoroutineScope()

                    if (device == null || !device!!.approved) {
                        PairingScreen(
                            pendingDevice = device,
                            statusMsg = statusMsg,
                            onScanQr = {
                                val scanner = GmsBarcodeScanning.getClient(this)
                                scanner.startScan()
                                    .addOnSuccessListener { barcode ->
                                        val invite = PairingValidator.parsePairingQr(barcode.rawValue.orEmpty())
                                        if (invite == null) {
                                            statusMsg = "Invalid QR: must be HTTPS Tailscale URL with a one-time code."
                                        } else {
                                            scope.launch {
                                                api.requestPair(invite)
                                                    .onSuccess { paired ->
                                                        tokenStore.saveDevice(paired)
                                                        device = paired
                                                        statusMsg = ""
                                                    }
                                                    .onFailure { statusMsg = it.message ?: "Pairing failed" }
                                            }
                                        }
                                    }
                                    .addOnFailureListener { e -> statusMsg = "Scanner error: ${e.message}" }
                            },
                            onPairManual = { url, code ->
                                val cleanUrl = url.trim().trimEnd('/')
                                if (!PairingValidator.isTailscaleHttpsUrl(cleanUrl)) {
                                    statusMsg = "URL must be HTTPS over Tailscale (e.g. https://pc.tailnet.ts.net)."
                                } else if (code.isBlank()) {
                                    statusMsg = "One-time pairing code is required."
                                } else {
                                    scope.launch {
                                        api.requestPair(QrPairingInvite(cleanUrl, code.trim()))
                                            .onSuccess { paired ->
                                                tokenStore.saveDevice(paired)
                                                device = paired
                                                statusMsg = ""
                                            }
                                            .onFailure { statusMsg = it.message ?: "Pairing failed" }
                                    }
                                }
                            },
                            onCheckApproved = {
                                val cur = device ?: return@PairingScreen
                                scope.launch {
                                    api.checkPairStatus(cur)
                                        .onSuccess { approved ->
                                            if (approved) {
                                                val updated = cur.copy(approved = true)
                                                tokenStore.saveDevice(updated)
                                                device = updated
                                                statusMsg = ""
                                            } else {
                                                statusMsg = "Still waiting for approval on PC."
                                            }
                                        }
                                        .onFailure {
                                            tokenStore.clear()
                                            device = null
                                            statusMsg = it.message ?: "Pairing removed."
                                        }
                                }
                            },
                            onCancelPending = {
                                tokenStore.clear()
                                KeystoreAuth.deleteKey()
                                device = null
                                statusMsg = ""
                            },
                        )
                    } else {
                        MainTabsScreen(
                            device = device!!,
                            api = api,
                            tokenStore = tokenStore,
                            onUnpair = {
                                val cur = device!!
                                scope.launch {
                                    api.unpairOnServer(cur, tokenStore)
                                    stopService(Intent(this@MainActivity, AnkaNotificationService::class.java))
                                    tokenStore.clear()
                                    KeystoreAuth.deleteKey()
                                    device = null
                                }
                            },
                        )
                    }
                }
            }
        }
    }
}

@Composable
fun PairingScreen(
    pendingDevice: PairedDeviceConfig?,
    statusMsg: String,
    onScanQr: () -> Unit,
    onPairManual: (String, String) -> Unit,
    onCheckApproved: () -> Unit,
    onCancelPending: () -> Unit,
) {
    var urlText by remember { mutableStateOf("") }
    var codeText by remember { mutableStateOf("") }

    Column(
        modifier = Modifier.fillMaxSize().padding(20.dp),
        verticalArrangement = Arrangement.Center,
    ) {
        Text("Pair ANKA Companion", style = MaterialTheme.typography.headlineSmall)
        Spacer(Modifier.height(12.dp))

        if (pendingDevice != null && !pendingDevice.approved) {
            Text("Waiting for PC Approval", style = MaterialTheme.typography.titleMedium)
            Spacer(Modifier.height(8.dp))
            Text("Confirm this 6-digit number on your PC:", style = MaterialTheme.typography.bodyMedium)
            Text(pendingDevice.verificationCode, style = MaterialTheme.typography.displaySmall, color = Color(0xFFFF525E))
            Spacer(Modifier.height(12.dp))
            Button(onClick = onCheckApproved, modifier = Modifier.fillMaxWidth()) {
                Text("Check Approval Status")
            }
            Spacer(Modifier.height(8.dp))
            OutlinedButton(onClick = onCancelPending, modifier = Modifier.fillMaxWidth()) {
                Text("Cancel Pairing")
            }
        } else {
            Button(onClick = onScanQr, modifier = Modifier.fillMaxWidth()) {
                Text("Scan QR (Google Code Scanner)")
            }
            Spacer(Modifier.height(16.dp))
            OutlinedTextField(
                value = urlText,
                onValueChange = { urlText = it },
                label = { Text("Tailscale HTTPS URL (https://...ts.net)") },
                modifier = Modifier.fillMaxWidth(),
                singleLine = true,
            )
            Spacer(Modifier.height(8.dp))
            OutlinedTextField(
                value = codeText,
                onValueChange = { codeText = it },
                label = { Text("One-Time Pairing Code") },
                modifier = Modifier.fillMaxWidth(),
                singleLine = true,
            )
            Spacer(Modifier.height(12.dp))
            OutlinedButton(
                onClick = { onPairManual(urlText, codeText) },
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("Request Pairing")
            }
        }

        if (statusMsg.isNotEmpty()) {
            Spacer(Modifier.height(10.dp))
            Text(statusMsg, color = Color(0xFFFF6B6B))
        }
    }
}

@Composable
fun MainTabsScreen(
    device: PairedDeviceConfig,
    api: AnkaApiClient,
    tokenStore: SecureTokenStore,
    onUnpair: () -> Unit,
) {
    var selectedTab by remember { mutableIntStateOf(0) }
    var taskRunning by remember { mutableStateOf(false) }
    var activeGoal by remember { mutableStateOf("") }
    var stopFeedback by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    val tabs = listOf("Chat", "Tasks", "Volume", "Files", "History", "Status")

    LaunchedEffect(selectedTab) {
        api.fetchSystemStatus(device, tokenStore).onSuccess { st ->
            taskRunning = st.taskRunning
            activeGoal = st.activeTaskGoal
        }
    }

    Scaffold(
        bottomBar = {
            NavigationBar {
                tabs.forEachIndexed { idx, title ->
                    NavigationBarItem(
                        selected = selectedTab == idx,
                        onClick = { selectedTab = idx },
                        icon = { Text(title.take(1)) },
                        label = { Text(title) },
                    )
                }
            }
        },
    ) { padding ->
        Column(modifier = Modifier.fillMaxSize().padding(padding).padding(14.dp)) {
            if (taskRunning) {
                Button(
                    onClick = {
                        scope.launch {
                            api.sendControl(device, tokenStore, "stop")
                                .onSuccess { msg -> stopFeedback = msg; taskRunning = false }
                                .onFailure { stopFeedback = it.message ?: "Stop failed" }
                        }
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFD9303E)),
                    modifier = Modifier.fillMaxWidth().height(56.dp),
                ) {
                    Text(
                        if (activeGoal.isNotBlank()) "STOP TASK: $activeGoal" else "STOP RUNNING TASK",
                        color = Color.White,
                    )
                }
                Spacer(Modifier.height(8.dp))
            }
            if (stopFeedback.isNotEmpty()) {
                Text(stopFeedback, color = Color(0xFFFFB86C))
                Spacer(Modifier.height(6.dp))
            }
            when (selectedTab) {
                0 -> PhoneChatTab(device, api, tokenStore)
                1 -> TasksRemindersTab(device, api, tokenStore)
                2 -> VolumeTab(device, api, tokenStore)
                3 -> FilesTab(device, api, tokenStore)
                4 -> HistoryTab(device, api, tokenStore)
                else -> StatusTab(device, api, tokenStore, onUnpair)
            }
        }
    }
}

@Composable
fun PhoneChatTab(device: PairedDeviceConfig, api: AnkaApiClient, store: SecureTokenStore) {
    val messages = remember { mutableStateListOf<ChatLine>() }
    var input by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var pcControlMode by remember { mutableStateOf(false) }
    var timedOutPending by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    Column(modifier = Modifier.fillMaxSize()) {
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(
                if (pcControlMode) "Mode: PC Control" else "Phone Chat (Isolated)",
                style = MaterialTheme.typography.titleMedium,
            )
            Switch(checked = pcControlMode, onCheckedChange = { pcControlMode = it })
        }
        Spacer(Modifier.height(8.dp))
        LazyColumn(modifier = Modifier.weight(1f).fillMaxWidth()) {
            items(messages) { item ->
                Text("${item.sender}: ${item.text}", modifier = Modifier.padding(vertical = 4.dp))
            }
        }
        if (timedOutPending) {
            OutlinedButton(
                enabled = !busy,
                onClick = {
                    busy = true
                    scope.launch {
                        api.fetchCommandResult(device, store)
                            .onSuccess { (st, result) ->
                                when (st) {
                                    "running" -> messages.add(ChatLine("ANKA", "Command is still running..."))
                                    "done" -> {
                                        messages.add(ChatLine("ANKA", result.ifBlank { "Command completed." }))
                                        timedOutPending = false
                                    }
                                    else -> {
                                        messages.add(ChatLine("ANKA", "Command result not found."))
                                        timedOutPending = false
                                    }
                                }
                            }
                            .onFailure { messages.add(ChatLine("Error", it.message ?: "Check failed")) }
                        busy = false
                    }
                },
                modifier = Modifier.fillMaxWidth(),
            ) { Text("Check result") }
            Spacer(Modifier.height(6.dp))
        }
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedTextField(
                value = input,
                onValueChange = { input = it },
                placeholder = {
                    Text(if (pcControlMode) "Command PC (use keyboard mic)..." else "Chat with ANKA (use keyboard mic)...")
                },
                modifier = Modifier.weight(1f),
            )
            Button(
                enabled = !busy && input.isNotBlank(),
                onClick = {
                    val text = input.trim()
                    input = ""
                    messages.add(ChatLine("You", text))
                    timedOutPending = false
                    busy = true
                    scope.launch {
                        val res = if (pcControlMode) {
                            api.sendCommand(device, store, text)
                        } else {
                            api.sendChat(device, store, text)
                        }
                        res.onSuccess {
                            messages.add(ChatLine("ANKA", it))
                            if (pcControlMode && (it.contains("Timed out", ignoreCase = true) || it.contains("still running", ignoreCase = true))) {
                                timedOutPending = true
                            }
                        }
                            .onFailure { messages.add(ChatLine("Error", it.message ?: "Request failed")) }
                        busy = false
                    }
                },
            ) { Text("Send") }
        }
    }
}

@Composable
fun TasksRemindersTab(device: PairedDeviceConfig, api: AnkaApiClient, store: SecureTokenStore) {
    var tasksText by remember { mutableStateOf("Loading...") }
    var remindersText by remember { mutableStateOf("Loading...") }
    var newTask by remember { mutableStateOf("") }
    var completeId by remember { mutableStateOf("") }
    var newReminderMsg by remember { mutableStateOf("") }
    var newReminderDue by remember { mutableStateOf("") }
    var feedback by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()

    suspend fun reload() {
        api.fetchTasks(device, store).onSuccess { tasksText = it }.onFailure { tasksText = it.message ?: "Error" }
        api.fetchReminders(device, store).onSuccess { remindersText = it }.onFailure { remindersText = it.message ?: "Error" }
    }

    LaunchedEffect(Unit) { reload() }

    Column(modifier = Modifier.fillMaxSize()) {
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text("Tasks & Reminders", style = MaterialTheme.typography.titleMedium)
            OutlinedButton(onClick = { scope.launch { reload() } }) { Text("Refresh") }
        }
        Spacer(Modifier.height(8.dp))
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            OutlinedTextField(value = newTask, onValueChange = { newTask = it }, label = { Text("New task") }, modifier = Modifier.weight(1f))
            Button(enabled = newTask.isNotBlank(), onClick = {
                val t = newTask.trim(); newTask = ""
                scope.launch {
                    api.addTask(device, store, t)
                        .onSuccess { feedback = it; reload() }
                        .onFailure { feedback = it.message ?: "Failed" }
                }
            }) { Text("Add") }
        }
        Spacer(Modifier.height(6.dp))
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            OutlinedTextField(value = completeId, onValueChange = { completeId = it }, label = { Text("Complete task #ID") }, modifier = Modifier.weight(1f))
            Button(enabled = completeId.trim().toIntOrNull() != null, onClick = {
                val tid = completeId.trim().toInt(); completeId = ""
                scope.launch {
                    api.completeTask(device, store, tid)
                        .onSuccess { feedback = it; reload() }
                        .onFailure { feedback = it.message ?: "Failed" }
                }
            }) { Text("Done") }
        }
        Spacer(Modifier.height(6.dp))
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            OutlinedTextField(value = newReminderMsg, onValueChange = { newReminderMsg = it }, label = { Text("Reminder text") }, modifier = Modifier.weight(1f))
            OutlinedTextField(value = newReminderDue, onValueChange = { newReminderDue = it }, label = { Text("YYYY-MM-DDTHH:MM:SS") }, modifier = Modifier.weight(1f))
            Button(enabled = newReminderMsg.isNotBlank() && newReminderDue.isNotBlank(), onClick = {
                val m = newReminderMsg.trim(); val d = newReminderDue.trim()
                newReminderMsg = ""; newReminderDue = ""
                scope.launch {
                    api.addReminder(device, store, m, d)
                        .onSuccess { feedback = it; reload() }
                        .onFailure { feedback = it.message ?: "Failed" }
                }
            }) { Text("Add") }
        }
        if (feedback.isNotEmpty()) Text(feedback, color = Color(0xFF34D058))
        Spacer(Modifier.height(8.dp))
        Text("To-Dos:", style = MaterialTheme.typography.labelLarge)
        Text(tasksText)
        Spacer(Modifier.height(8.dp))
        Text("Reminders:", style = MaterialTheme.typography.labelLarge)
        Text(remindersText)
    }
}

@Composable
fun VolumeTab(device: PairedDeviceConfig, api: AnkaApiClient, store: SecureTokenStore) {
    var msg by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text("PC Volume", style = MaterialTheme.typography.titleMedium)
        listOf(
            "Volume Up" to "volume up",
            "Volume Down" to "volume down",
            "Mute" to "mute volume",
            "Unmute" to "unmute volume",
        ).forEach { (label, cmd) ->
            Button(modifier = Modifier.fillMaxWidth(), onClick = {
                scope.launch {
                    api.sendCommand(device, store, cmd).onSuccess { msg = it }.onFailure { msg = it.message ?: "Failed" }
                }
            }) { Text(label) }
        }
        if (msg.isNotEmpty()) Text(msg)
    }
}

@Composable
fun FilesTab(device: PairedDeviceConfig, api: AnkaApiClient, store: SecureTokenStore) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var enabled by remember { mutableStateOf(false) }
    var statusMsg by remember { mutableStateOf("Loading...") }
    var busy by remember { mutableStateOf(false) }
    val files = remember { mutableStateListOf<PcFileItem>() }
    var pendingDownloadName by remember { mutableStateOf<String?>(null) }

    suspend fun reload() {
        api.fetchFiles(device, store)
            .onSuccess { resp ->
                enabled = resp.enabled
                files.clear()
                files.addAll(resp.files)
                statusMsg = if (!resp.enabled) {
                    resp.message.ifBlank { "File transfer is disabled until you choose a folder on the PC." }
                } else if (resp.files.isEmpty()) {
                    "Folder is empty."
                } else {
                    ""
                }
            }
            .onFailure {
                enabled = false
                statusMsg = it.message ?: "Failed to check file transfer status"
            }
    }

    val uploadLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri == null || !enabled) return@rememberLauncherForActivityResult
        scope.launch {
            busy = true
            try {
                var displayName = "upload_${System.currentTimeMillis()}"
                var declaredSize = -1L
                context.contentResolver.query(uri, null, null, null, null)?.use { cursor ->
                    if (cursor.moveToFirst()) {
                        val nameIdx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                        val sizeIdx = cursor.getColumnIndex(OpenableColumns.SIZE)
                        if (nameIdx >= 0) {
                            val raw = cursor.getString(nameIdx)
                            if (!raw.isNullOrBlank()) displayName = raw
                        }
                        if (sizeIdx >= 0 && !cursor.isNull(sizeIdx)) {
                            declaredSize = cursor.getLong(sizeIdx)
                        }
                    }
                }
                val maxBytes = 100L * 1024L * 1024L
                if (declaredSize > maxBytes) {
                    statusMsg = "File exceeds the 100 MB limit."
                    return@launch
                }
                val bytes = context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                if (bytes == null) {
                    statusMsg = "Could not read selected file."
                    return@launch
                }
                api.uploadFile(device, store, displayName, bytes)
                    .onSuccess { msg -> statusMsg = msg; reload() }
                    .onFailure { statusMsg = it.message ?: "Upload failed" }
            } finally {
                busy = false
            }
        }
    }

    val downloadLauncher = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("*/*")) { uri ->
        val targetName = pendingDownloadName
        pendingDownloadName = null
        if (uri == null || targetName == null || !enabled) return@rememberLauncherForActivityResult
        scope.launch {
            busy = true
            try {
                api.downloadFile(device, store, targetName)
                    .onSuccess { bytes ->
                        context.contentResolver.openOutputStream(uri)?.use { it.write(bytes) }
                        statusMsg = "Saved '$targetName' (not opened)."
                    }
                    .onFailure { statusMsg = it.message ?: "Download failed" }
            } finally {
                busy = false
            }
        }
    }

    LaunchedEffect(Unit) { reload() }

    Column(modifier = Modifier.fillMaxSize()) {
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text("Files (100 MB max)", style = MaterialTheme.typography.titleMedium)
            OutlinedButton(enabled = !busy, onClick = { scope.launch { reload() } }) { Text("Refresh") }
        }
        Spacer(Modifier.height(8.dp))
        Button(
            enabled = enabled && !busy,
            onClick = { uploadLauncher.launch(arrayOf("*/*")) },
            modifier = Modifier.fillMaxWidth(),
        ) { Text("Send File to PC") }
        Spacer(Modifier.height(8.dp))
        if (statusMsg.isNotEmpty()) Text(statusMsg)
        LazyColumn(modifier = Modifier.weight(1f).fillMaxWidth()) {
            items(files) { item ->
                Row(
                    modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text("${item.name} (${item.sizeBytes} B)", modifier = Modifier.weight(1f))
                    OutlinedButton(
                        enabled = enabled && !busy,
                        onClick = {
                            pendingDownloadName = item.name
                            downloadLauncher.launch(item.name)
                        },
                    ) { Text("Save") }
                }
            }
        }
    }
}

@Composable
fun HistoryTab(device: PairedDeviceConfig, api: AnkaApiClient, store: SecureTokenStore) {
    val items = remember { mutableStateListOf<ActionHistoryItem>() }
    var status by remember { mutableStateOf("Loading...") }
    val scope = rememberCoroutineScope()

    suspend fun reload() {
        api.fetchActionHistory(device, store)
            .onSuccess { list ->
                items.clear()
                items.addAll(list)
                status = if (list.isEmpty()) "No action history recorded yet." else ""
            }
            .onFailure { status = it.message ?: "Failed to load history" }
    }

    LaunchedEffect(Unit) { reload() }

    Column(modifier = Modifier.fillMaxSize()) {
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text("Action History", style = MaterialTheme.typography.titleMedium)
            OutlinedButton(onClick = { scope.launch { reload() } }) { Text("Refresh") }
        }
        Spacer(Modifier.height(8.dp))
        if (status.isNotEmpty()) Text(status)
        LazyColumn(modifier = Modifier.weight(1f).fillMaxWidth()) {
            items(items) { e ->
                val verdict = if (e.approved) "Approved" else "Denied"
                val line = "[${e.timestamp}] [${e.origin}] ${e.actionName} (${e.risk}) -> $verdict" +
                    if (e.summary.isNotBlank()) " | ${e.summary}" else ""
                Text(line, modifier = Modifier.padding(vertical = 4.dp))
            }
        }
    }
}

@Composable
fun StatusTab(
    device: PairedDeviceConfig,
    api: AnkaApiClient,
    store: SecureTokenStore,
    onUnpair: () -> Unit,
) {
    val context = LocalContext.current
    var statusLabel by remember { mutableStateOf("Checking...") }
    var sysStatus by remember { mutableStateOf<SystemStatus?>(null) }
    var alertsEnabled by remember { mutableStateOf(store.isAlertsEnabled()) }
    var controlMsg by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()

    val notifPermLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        alertsEnabled = granted
        store.setAlertsEnabled(granted)
        if (granted) ContextCompat.startForegroundService(context, Intent(context, AnkaNotificationService::class.java))
    }

    suspend fun refresh() {
        api.fetchSystemStatus(device, store)
            .onSuccess { st ->
                sysStatus = st
                statusLabel = "Connected: ${st.status} (${st.state})"
            }
            .onFailure { statusLabel = it.message ?: "Offline / Removed" }
    }

    LaunchedEffect(Unit) { refresh() }

    Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("PC Status", style = MaterialTheme.typography.titleMedium)
        Text(statusLabel)
        Text("6-digit key code: ${device.verificationCode}")
        sysStatus?.let { st ->
            Text("CPU: ${st.cpuPercent}% | RAM: ${st.ramPercent}% (${st.ramUsedGb}/${st.ramTotalGb} GB)")
            Text("Disk: ${st.diskPercent}% used (${st.diskFreeGb} GB free)")
            val batStr = if (st.batteryPercent != null) {
                "${st.batteryPercent}% (${if (st.batteryPlugged == true) "Plugged" else "Battery"})"
            } else {
                "N/A"
            }
            Text("Battery: $batStr")
            if (st.topApps.isNotEmpty()) {
                Text("Top Apps:", style = MaterialTheme.typography.labelLarge)
                st.topApps.forEach { app ->
                    Text("- ${app.name}: ${app.ramMb} MB RAM, ${app.cpuPercent}% CPU")
                }
            }
        }
        Button(onClick = { scope.launch { refresh() } }, modifier = Modifier.fillMaxWidth()) { Text("Refresh Status") }
        Button(
            onClick = {
                scope.launch {
                    api.sendControl(device, store, "stop")
                        .onSuccess { controlMsg = it; refresh() }
                        .onFailure { controlMsg = it.message ?: "Stop failed" }
                }
            },
            colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFD9303E)),
            modifier = Modifier.fillMaxWidth().height(56.dp),
        ) {
            Text("STOP RUNNING TASK", color = Color.White)
        }
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf("pause", "resume").forEach { act ->
                OutlinedButton(modifier = Modifier.weight(1f), onClick = {
                    scope.launch { api.sendControl(device, store, act).onSuccess { controlMsg = it } }
                }) { Text(act.replaceFirstChar { it.uppercase() }) }
            }
        }
        if (controlMsg.isNotEmpty()) Text(controlMsg)
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text("Notifications (Off by default)")
            Switch(
                checked = alertsEnabled,
                onCheckedChange = { enable ->
                    if (!enable) {
                        alertsEnabled = false
                        store.setAlertsEnabled(false)
                        context.stopService(Intent(context, AnkaNotificationService::class.java))
                    } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
                        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                    ) {
                        notifPermLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                    } else {
                        alertsEnabled = true
                        store.setAlertsEnabled(true)
                        ContextCompat.startForegroundService(context, Intent(context, AnkaNotificationService::class.java))
                    }
                },
            )
        }
        Spacer(Modifier.weight(1f))
        OutlinedButton(onClick = onUnpair, modifier = Modifier.fillMaxWidth()) {
            Text("Unpair Device", color = Color(0xFFFF6B6B))
        }
    }
}
