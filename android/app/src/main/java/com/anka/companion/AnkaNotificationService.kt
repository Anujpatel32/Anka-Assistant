package com.anka.companion

import android.app.Notification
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
            .setContentText("Connected over Tailscale HTTPS")
            .setVisibility(NotificationCompat.VISIBILITY_SECRET)
            .setOngoing(true)
            .build()
        startForeground(1001, ongoing)

        val store = SecureTokenStore(applicationContext)
        val api = AnkaApiClient()
        pollJob?.cancel()
        pollJob = scope.launch {
            while (isActive) {
                val dev = store.loadDevice()
                if (dev != null && dev.approved && store.isAlertsEnabled()) {
                    val sinceId = store.getLastAlertId()
                    api.fetchMissedAlerts(dev, store, sinceId).onSuccess { (alerts, latestId) ->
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
                NotificationChannel(CHANNEL_STATUS, "ANKA Background Service", NotificationManager.IMPORTANCE_LOW).apply {
                    lockscreenVisibility = Notification.VISIBILITY_SECRET
                },
            )
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL_ALERTS, "ANKA PC Alerts", NotificationManager.IMPORTANCE_DEFAULT).apply {
                    lockscreenVisibility = Notification.VISIBILITY_PRIVATE
                },
            )
        }
    }

    private fun postAlertNotification(alertId: Int, message: String) {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val publicPlaceholder = NotificationCompat.Builder(this, CHANNEL_ALERTS)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("ANKA notification")
            .setContentText("Unlock device to view details")
            .build()

        val notif = NotificationCompat.Builder(this, CHANNEL_ALERTS)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("ANKA PC Alert")
            .setContentText(message)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setPublicVersion(publicPlaceholder)
            .setAutoCancel(true)
            .build()
        nm.notify(2000 + (alertId % 500), notif)
    }

    companion object {
        private const val CHANNEL_STATUS = "anka_bg_status"
        private const val CHANNEL_ALERTS = "anka_pc_alerts"
    }
}
