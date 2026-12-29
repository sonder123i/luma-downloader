package app.link.mobile

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.isActive
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import java.util.Locale

internal class AndroidUpdateService : Service() {
    companion object {
        private const val ACTION_START = "app.link.UPDATE_START"
        private const val ACTION_CANCEL = "app.link.UPDATE_CANCEL"
        private const val ACTION_ALLOW_METERED = "app.link.UPDATE_ALLOW_METERED"
        const val ACTION_OPEN_UPDATE = "app.link.UPDATE_OPEN"
        private const val CHANNEL = "luma_update"
        private const val NOTIFICATION_ID = 9003

        fun start(context: Context) {
            val request = Intent(context, AndroidUpdateService::class.java).setAction(ACTION_START)
            ContextCompat.startForegroundService(context, request)
        }

        fun pause(context: Context) {
            runCatching {
                context.startService(
                    Intent(context, AndroidUpdateService::class.java).setAction(ACTION_CANCEL),
                )
            }
        }
    }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var downloadJob: Job? = null
    private lateinit var wake: TransferWakeLock

    override fun onCreate() {
        super.onCreate()
        wake = TransferWakeLock(this, "update")
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, "Luma 应用更新", NotificationManager.IMPORTANCE_LOW),
        )
        scope.launch {
            AndroidUpdateManager.state.collectLatest { snapshot ->
                wake.update(snapshot.phase == AndroidUpdatePhase.DOWNLOADING ||
                    snapshot.phase == AndroidUpdatePhase.VERIFYING ||
                    snapshot.phase == AndroidUpdatePhase.PREPARING)
                if (snapshot.active) updateOngoing(snapshot)
            }
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        return when (intent?.action) {
            ACTION_ALLOW_METERED -> {
                AndroidUpdateManager.allowMetered()
                START_NOT_STICKY
            }
            ACTION_CANCEL -> {
                if (AndroidUpdateManager.state.value.active &&
                    AndroidUpdateManager.state.value.phase != AndroidUpdatePhase.VERIFYING
                ) {
                    downloadJob?.cancel()
                    AndroidUpdateManager.requestCancel()
                }
                if (downloadJob == null) stopSelf()
                START_NOT_STICKY
            }
            else -> startUpdate()
        }
    }

    private fun startUpdate(): Int {
        val initial = AndroidUpdateManager.state.value
        if (!enterForeground(notification(initial, ongoing = true))) {
            AndroidUpdateManager.onServiceStartDenied("系统没有允许启动后台更新，请回到应用内重试。")
            stopSelf()
            return START_NOT_STICKY
        }
        if (downloadJob?.isActive == true) return START_NOT_STICKY
        downloadJob = scope.launch {
            try {
                val result = AndroidUpdateManager.downloadCurrent(applicationContext)
                ensureActive()
                val finished = result.phase == AndroidUpdatePhase.READY ||
                    result.phase == AndroidUpdatePhase.FAILED
                if (finished) {
                    getSystemService(NotificationManager::class.java).notify(
                        NOTIFICATION_ID,
                        notification(result, ongoing = false),
                    )
                    stopForeground(STOP_FOREGROUND_DETACH)
                }
            } finally {
                if (!isActive || AndroidUpdateManager.state.value.phase == AndroidUpdatePhase.IDLE) {
                    stopForeground(STOP_FOREGROUND_REMOVE)
                }
                downloadJob = null
                stopSelf()
            }
        }
        return START_NOT_STICKY
    }

    private fun enterForeground(value: Notification): Boolean {
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                startForeground(
                    NOTIFICATION_ID,
                    value,
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC,
                )
            } else {
                startForeground(NOTIFICATION_ID, value)
            }
            (foregroundServiceType and ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC) != 0
        } catch (_: RuntimeException) {
            false
        }
    }

    private fun updateOngoing(snapshot: AndroidUpdateSnapshot) {
        runCatching {
            getSystemService(NotificationManager::class.java).notify(
                NOTIFICATION_ID,
                notification(snapshot, ongoing = true),
            )
        }
    }

    private fun notification(snapshot: AndroidUpdateSnapshot, ongoing: Boolean): Notification {
        val version = snapshot.manifest?.version.orEmpty()
        val open = PendingIntent.getActivity(
            this,
            NOTIFICATION_ID,
            Intent(this, MainActivity::class.java)
                .setAction(ACTION_OPEN_UPDATE)
                .apply {
                    if (snapshot.phase == AndroidUpdatePhase.READY) {
                        putExtra("ready_token", AndroidUpdateManager.readyToken(this@AndroidUpdateService))
                    }
                }
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val builder = Notification.Builder(this, CHANNEL)
            .setSmallIcon(
                if (ongoing) android.R.drawable.stat_sys_download
                else android.R.drawable.stat_sys_download_done,
            )
            .setContentIntent(open)
            .setOngoing(ongoing)
            .setAutoCancel(!ongoing)
            .setOnlyAlertOnce(true)

        when (snapshot.phase) {
            AndroidUpdatePhase.READY -> builder
                .setContentTitle("新版本 $version 已经下好")
                .setContentText("安装包已通过校验，点这里安装")
            AndroidUpdatePhase.FAILED -> builder
                .setContentTitle("新版本 $version 没有下成")
                .setContentText("点这里查看原因并重试")
            AndroidUpdatePhase.WAITING_FOR_NETWORK -> builder
                .setContentTitle("微光更新等待网络")
                .setContentText(snapshot.status.ifBlank { "连上可用网络后自动继续" })
            AndroidUpdatePhase.VERIFYING -> builder
                .setContentTitle("正在校验新版本 $version")
                .setContentText("正在核对安装包完整性")
            AndroidUpdatePhase.DOWNLOADING -> {
                val size = snapshot.total
                val progress = if (size > 0) (snapshot.done * 100 / size).coerceIn(0, 100).toInt() else 0
                builder
                    .setContentTitle("正在下载新版本 $version")
                    .setContentText(
                        listOfNotNull(
                            if (size > 0) "${formatBytes(snapshot.done)} / ${formatBytes(size)}" else null,
                            snapshot.eta,
                            snapshot.status.takeIf { it.isNotBlank() },
                            if (snapshot.speedBps > 0) "${formatBytes(snapshot.speedBps)}/s" else null,
                        ).joinToString("  ·  ").ifBlank { snapshot.status },
                    )
                    .setProgress(100, progress, false)
            }
            else -> builder
                .setContentTitle("微光 · 应用更新")
                .setContentText(snapshot.status.ifBlank { "正在准备下载…" })
                .setProgress(0, 0, true)
        }

        if (ongoing && snapshot.phase != AndroidUpdatePhase.VERIFYING) {
            val cancel = PendingIntent.getService(
                this,
                NOTIFICATION_ID + 1,
                Intent(this, AndroidUpdateService::class.java).setAction(ACTION_CANCEL),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            builder.addAction(Notification.Action.Builder(null, "暂停下载", cancel).build())
            if (snapshot.phase == AndroidUpdatePhase.WAITING_FOR_NETWORK &&
                NetGuard.get().mode() == "ask"
            ) {
                val allow = PendingIntent.getService(
                    this,
                    NOTIFICATION_ID + 2,
                    Intent(this, AndroidUpdateService::class.java).setAction(ACTION_ALLOW_METERED),
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
                )
                builder.addAction(Notification.Action.Builder(null, "用流量继续", allow).build())
            }
        }
        return builder.build()
    }

    private fun formatBytes(bytes: Long): String {
        if (bytes < 1024) return "$bytes B"
        val units = arrayOf("KB", "MB", "GB")
        var value = bytes.toDouble()
        var index = -1
        while (value >= 1024 && index < units.lastIndex) {
            value /= 1024
            index++
        }
        return String.format(Locale.ROOT, "%.1f %s", value, units[index])
    }

    override fun onDestroy() {
        if (downloadJob?.isActive == true) AndroidUpdateManager.requestCancel()
        downloadJob?.cancel()
        downloadJob = null
        wake.update(false)
        scope.cancel()
        super.onDestroy()
    }
}
