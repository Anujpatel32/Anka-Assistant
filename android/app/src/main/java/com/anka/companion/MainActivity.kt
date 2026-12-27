package com.anka.companion

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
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
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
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
                    var paired by remember { mutableStateOf(tokenStore.load()) }
                    var statusMsg by remember { mutableStateOf("") }

                    if (paired == null) {
                        PairingScreen(
                            statusMsg = statusMsg,
                            onScanQr = {
                                val scanner = GmsBarcodeScanning.getClient(this)
                                scanner.startScan()
                                    .addOnSuccessListener { barcode ->
                                        val parsed = PairingValidator.parsePairingQr(barcode.rawValue.orEmpty())
                                        if (parsed != null) {
                                            tokenStore.save(parsed)
                                            paired = parsed
                                            statusMsg = ""
                                        } else {
                                            statusMsg = "Invalid QR: must be an HTTPS Tailscale URL with a token."
                                        }
                                    }
                                    .addOnFailureListener { e ->
                                        statusMsg = "Scanner error: ${e.message}"
                                    }
                            },
                            onPairManual = { url, tok ->
                                if (!PairingValidator.isTailscaleHttpsUrl(url)) {
                                    statusMsg = "URL must be HTTPS over Tailscale (e.g. https://pc.tailnet.ts.net)."
                                } else if (tok.isBlank()) {
                                    statusMsg = "Pairing token is required."
                                } else {
                                    val cfg = PairingConfig(url.trim().trimEnd('/'), tok.trim())
                                    tokenStore.save(cfg)
                                    paired = cfg
                                    statusMsg = ""
                                }
                            },
                        )
                    } else {
                        ChatScreen(
                            config = paired!!,
                            api = api,
                            tokenStore = tokenStore,
                            onUnpair = {
                                stopService(Intent(this, AnkaNotificationService::class.java))
                                tokenStore.clear()
                                paired = null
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
    statusMsg: String,
    onScanQr: () -> Unit,
    onPairManual: (String, String) -> Unit,
) {
    var urlText by remember { mutableStateOf("") }
    var tokenText by remember { mutableStateOf("") }

    Column(
        modifier = Modifier.fillMaxSize().padding(20.dp),
        verticalArrangement = Arrangement.Center,
    ) {
        Text("Pair ANKA Companion", style = MaterialTheme.typography.headlineSmall)
        Spacer(Modifier.height(12.dp))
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
            value = tokenText,
            onValueChange = { tokenText = it },
            label = { Text("Phone Pairing Token") },
            modifier = Modifier.fillMaxWidth(),
            singleLine = true,
        )
        Spacer(Modifier.height(12.dp))
        OutlinedButton(
            onClick = { onPairManual(urlText, tokenText) },
            modifier = Modifier.fillMaxWidth(),
        ) {
            Text("Connect with Pasted Token")
        }
        if (statusMsg.isNotEmpty()) {
            Spacer(Modifier.height(10.dp))
            Text(statusMsg, color = Color(0xFFFF6B6B))
        }
    }
}

@Composable
fun ChatScreen(
    config: PairingConfig,
    api: AnkaApiClient,
    tokenStore: SecureTokenStore,
    onUnpair: () -> Unit,
) {
    val context = LocalContext.current
    val messages = remember { mutableStateListOf<ChatLine>() }
    var input by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var pcMode by remember { mutableStateOf(false) }
    var alertsEnabled by remember { mutableStateOf(tokenStore.isAlertsEnabled()) }
    var statusLabel by remember { mutableStateOf("Status: Checking...") }
    var allowedControls by remember { mutableStateOf(listOf("pause", "resume", "stop")) }
    val scope = rememberCoroutineScope()

    val notifPermLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { granted ->
        if (granted) {
            alertsEnabled = true
            tokenStore.setAlertsEnabled(true)
            ContextCompat.startForegroundService(context, Intent(context, AnkaNotificationService::class.java))
        } else {
            alertsEnabled = false
            tokenStore.setAlertsEnabled(false)
        }
    }

    suspend fun refreshStatusAndMissedAlerts() {
        api.fetchSystemStatus(config)
            .onSuccess { st ->
                statusLabel = "PC: ${st.status} (${st.state})"
                if (st.allowlistedControls.isNotEmpty()) allowedControls = st.allowlistedControls
            }
            .onFailure { statusLabel = "PC: Offline / Unauthorized" }

        val sinceId = tokenStore.getLastAlertId()
        api.fetchMissedAlerts(config, sinceId).onSuccess { (missed, latestId) ->
            missed.forEach { a -> messages.add(ChatLine("Alert", a.message)) }
            if (latestId > sinceId) tokenStore.setLastAlertId(latestId)
        }
    }

    LaunchedEffect(config.baseUrl, config.token) {
        refreshStatusAndMissedAlerts()
    }

    Column(modifier = Modifier.fillMaxSize().padding(14.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(statusLabel, style = MaterialTheme.typography.titleMedium)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                OutlinedButton(onClick = { scope.launch { refreshStatusAndMissedAlerts() } }) { Text("Refresh") }
                OutlinedButton(onClick = onUnpair) { Text("Unpair") }
            }
        }
        Spacer(Modifier.height(6.dp))
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            allowedControls.forEach { act ->
                OutlinedButton(
                    modifier = Modifier.weight(1f),
                    onClick = {
                        scope.launch {
                            api.sendControl(config, act)
                                .onSuccess { messages.add(ChatLine("Control", it)); refreshStatusAndMissedAlerts() }
                                .onFailure { messages.add(ChatLine("Error", it.message ?: "Control failed")) }
                        }
                    },
                ) {
                    Text(act.replaceFirstChar { it.uppercase() })
                }
            }
        }
        Spacer(Modifier.height(6.dp))
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(if (pcMode) "Mode: PC Command (Low-risk only)" else "Mode: Mobile Chat")
            Switch(checked = pcMode, onCheckedChange = { pcMode = it })
        }
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text("Background Alerts (Off by default)")
            Switch(
                checked = alertsEnabled,
                onCheckedChange = { enable ->
                    if (!enable) {
                        alertsEnabled = false
                        tokenStore.setAlertsEnabled(false)
                        context.stopService(Intent(context, AnkaNotificationService::class.java))
                    } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
                        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                    ) {
                        notifPermLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                    } else {
                        alertsEnabled = true
                        tokenStore.setAlertsEnabled(true)
                        ContextCompat.startForegroundService(context, Intent(context, AnkaNotificationService::class.java))
                    }
                },
            )
        }
        Spacer(Modifier.height(8.dp))
        LazyColumn(modifier = Modifier.weight(1f).fillMaxWidth()) {
            items(messages) { item ->
                Text("${item.sender}: ${item.text}", modifier = Modifier.padding(vertical = 4.dp))
            }
        }
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedTextField(
                value = input,
                onValueChange = { input = it },
                placeholder = { Text("Message ANKA (use keyboard mic)...") },
                modifier = Modifier.weight(1f),
            )
            Button(
                enabled = !busy && input.isNotBlank(),
                onClick = {
                    val text = input.trim()
                    input = ""
                    messages.add(ChatLine("You", text))
                    busy = true
                    scope.launch {
                        val res = if (pcMode) api.sendCommand(config, text) else api.sendChat(config, text)
                        res.onSuccess { messages.add(ChatLine("ANKA", it)) }
                            .onFailure { messages.add(ChatLine("Error", it.message ?: "Request failed")) }
                        busy = false
                    }
                },
            ) {
                Text("Send")
            }
        }
    }
}
