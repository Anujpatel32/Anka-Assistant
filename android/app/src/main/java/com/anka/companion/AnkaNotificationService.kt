package com.anka.companion

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

class AnkaNotificationService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var pollJob: Job? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        ensureChannels()
        val ongoing = NotificationCompat.Builder(this, CHANNEL_STATUS)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle("ANKA Alerts Active")
            .setContentText("Listening over Tailscale HTTPS")
            .setOngoing(true)
            .build()
        startForeground(1001, ongoing)

        val store = SecureTokenStore(applicationContext)
        val api = AnkaApiClient()
        pollJob?.cancel()
        pollJob = scope.launch {
            while (isActive) {
                val cfg = store.load()
                if (cfg != null && store.isAlertsEnabled()) {
                    val sinceId = store.getLastAlertId()
                    api.fetchMissedAlerts(cfg, sinceId).onSuccess { (alerts, latestId) ->
                        alerts.forEach { alert ->
                            postAlertNotification(alert.id, alert.message)
                        }
                        if (latestId > sinceId) {
                            store.setLastAlertId(latestId)
                        }
                    }
                }
                delay(15_000L)
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        pollJob?.cancel()
        scope.cancel()
        super.onDestroy()
    }

    private fun ensureChannels() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL_STATUS, "ANKA Background Service", NotificationManager.IMPORTANCE_LOW),
            )
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL_ALERTS, "ANKA PC Alerts", NotificationManager.IMPORTANCE_DEFAULT),
            )
        }
    }

    private fun postAlertNotification(alertId: Int, message: String) {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val notif = NotificationCompat.Builder(this, CHANNEL_ALERTS)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("ANKA PC Alert")
            .setContentText(message)
            .setAutoCancel(true)
            .build()
        nm.notify(2000 + (alertId % 500), notif)
    }

    companion object {
        private const val CHANNEL_STATUS = "anka_bg_status"
        private const val CHANNEL_ALERTS = "anka_pc_alerts"
    }
}
