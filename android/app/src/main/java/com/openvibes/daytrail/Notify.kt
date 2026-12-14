package com.openvibes.daytrail

import android.Manifest
import android.app.*
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.work.*
import java.time.*
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.retryWhen
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray

object Notify {
    fun channels(c: Context) {
        c.getSystemService(NotificationManager::class.java)
            .createNotificationChannels(
                listOf(
                    NotificationChannel("scans", "Scans", NotificationManager.IMPORTANCE_DEFAULT),
                    NotificationChannel(
                        "summary",
                        "Daily summary",
                        NotificationManager.IMPORTANCE_DEFAULT,
                    ),
                    NotificationChannel(
                        "live",
                        "Live connection",
                        NotificationManager.IMPORTANCE_MIN,
                    ),
                )
            )
    }

    fun build(c: Context, channel: String, title: String, body: String): Notification {
        channels(c)
        val open =
            Intent(c, MainActivity::class.java)
                .setAction("com.openvibes.daytrail.TODAY")
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        return NotificationCompat.Builder(c, channel)
            .setSmallIcon(R.drawable.ic_stat_trail)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setOngoing(channel == "live")
            .setAutoCancel(channel != "live")
            .setContentIntent(
                PendingIntent.getActivity(
                    c,
                    0,
                    open,
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
                )
            )
            .build()
    }

    fun post(c: Context, channel: String, title: String, body: String) {
        if (
            Build.VERSION.SDK_INT >= 33 &&
                ContextCompat.checkSelfPermission(c, Manifest.permission.POST_NOTIFICATIONS) !=
                    PackageManager.PERMISSION_GRANTED
        )
            return
        c.getSystemService(NotificationManager::class.java)
            .notify(if (channel == "summary") 201 else 202, build(c, channel, title, body))
    }
}

object Scans {
    private val lock = Mutex()

    private fun groups(s: Store) = JSONArray(s.prefs.getString("requests", "[]"))

    suspend fun request(c: Context, api: Api, device: Int?): String =
        lock.withLock {
            val store = Store(c)
            val identity = store.sessionIdentity
            reconcileLocked(c, store)
            val before =
                api.get("scan/status").rows("devices").associateBy { it.getInt("device_id") }
            val pending = groups(store)
            val tracked =
                (0 until pending.length())
                    .flatMap { pending.getJSONObject(it).rows("targets") }
                    .filter { !it.has("scan") }
                    .map { it.getInt("device") }
                    .toSet()
            val candidates =
                if (device != null) listOf(device)
                else
                    api.get("devices")
                        .rows("devices")
                        .filter { it.optBoolean("enabled") }
                        .map { it.getInt("id") }
            if (candidates.isEmpty()) return@withLock "No enabled computers"
            val ids = candidates.filterNot(tracked::contains)
            if (ids.isEmpty()) return@withLock "Already queued"
            val response = api.write("scans/request", json("device_ids" to JSONArray(ids)))
            val targets = JSONArray()
            for (d in response.rows("devices")) {
                val id = d.getInt("id")
                val status = before[id]
                val after =
                    maxOf(
                        status?.obj("last_scan")?.optInt("id") ?: 0,
                        status?.obj("scan")?.optInt("id") ?: 0,
                    )
                targets.put(
                    json("device" to id, "after" to after, "at" to d.str("scan_requested_at"))
                )
            }
            if (identity != store.sessionIdentity) return@withLock "Signed out"
            if (targets.length() > 0) {
                pending.put(json("targets" to targets))
                store.prefs
                    .edit()
                    .putString("requests", pending.toString())
                    .remove("result")
                    .commit()
                Jobs.poll(c)
            }
            if (response.rows("devices").isEmpty()) "No enabled computers" else "Scan requested"
        }

    suspend fun reconcile(c: Context) = lock.withLock { reconcileLocked(c, Store(c)) }

    private suspend fun reconcileLocked(c: Context, store: Store) {
        val pending = groups(store)
        if (pending.length() == 0) return
        val identity = store.sessionIdentity
        val api = store.api() ?: return
        val devices = api.get("scan/status").rows("devices").map { it.getInt("device_id") }.toSet()
        for (i in pending.length() - 1 downTo 0) {
            val targets = pending.getJSONObject(i).rows("targets")
            for (target in targets.filter { !it.has("scan") }) {
                if (target.getInt("device") !in devices) {
                    target.put("scan", json("status" to "failed"))
                    continue
                }
                val history =
                    api.get("scans", mapOf("device" to target.str("device"), "limit" to "200"))
                        .rows("scans")
                requestedScan(history, target.getInt("after"), target.str("at"))?.let {
                    target.put("scan", it)
                }
            }
            if (store.sessionIdentity != identity) return
            val result = scanResult(targets.map { it.optJSONObject("scan") })
            if (result != null) {
                pending.remove(i)
                if (store.prefs.getBoolean("scanAlerts", true))
                    Notify.post(c, "scans", result.message, result.short)
                store.prefs.edit().putString("result", result.short).apply()
            }
        }
        store.prefs.edit().putString("requests", pending.toString()).commit()
    }
}

fun nextEvening(now: ZonedDateTime, minutes: Int): ZonedDateTime {
    val time = LocalTime.of(minutes / 60, minutes % 60)
    val next = now.toLocalDate().atTime(time).atZone(now.zone)
    return if (next.isAfter(now)) next else next.plusDays(1)
}

object Jobs {
    private val network =
        Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

    fun poll(c: Context) {
        WorkManager.getInstance(c)
            .enqueueUniqueWork(
                "scan-followup",
                ExistingWorkPolicy.REPLACE,
                OneTimeWorkRequestBuilder<ScanFollowupWorker>()
                    .setInitialDelay(4, TimeUnit.SECONDS)
                    .setConstraints(network)
                    .build(),
            )
        WorkManager.getInstance(c)
            .enqueueUniquePeriodicWork(
                "scan-poll",
                ExistingPeriodicWorkPolicy.KEEP,
                PeriodicWorkRequestBuilder<ScanWorker>(15, TimeUnit.MINUTES)
                    .setConstraints(network)
                    .build(),
            )
    }

    fun evening(c: Context, replace: Boolean = false) {
        val work = WorkManager.getInstance(c)
        val store = Store(c)
        if (replace) work.cancelAllWorkByTag("evening")
        if (!store.prefs.getBoolean("summaryAlerts", true) || store.token == null) return
        val now = ZonedDateTime.now()
        val next = nextEvening(now, store.prefs.getInt("minutes", 21 * 60))
        val request =
            OneTimeWorkRequestBuilder<EveningWorker>()
                .addTag("evening")
                .setInputData(workDataOf("date" to next.toLocalDate().toString()))
                .setInitialDelay(Duration.between(now, next).toMillis(), TimeUnit.MILLISECONDS)
                .setConstraints(network)
                .build()
        work.enqueueUniqueWork(
            "evening-${next.toLocalDate()}-${next.toLocalTime()}",
            if (replace) ExistingWorkPolicy.REPLACE else ExistingWorkPolicy.KEEP,
            request,
        )
    }

    fun stop(c: Context) {
        WorkManager.getInstance(c).cancelUniqueWork("scan-poll")
        WorkManager.getInstance(c).cancelUniqueWork("scan-followup")
        WorkManager.getInstance(c).cancelAllWorkByTag("evening")
        c.stopService(Intent(c, LiveService::class.java))
    }
}

class ScanWorker(c: Context, p: WorkerParameters) : CoroutineWorker(c, p) {
    override suspend fun doWork() =
        try {
            Scans.reconcile(applicationContext)
            Result.success()
        } catch (e: java.io.IOException) {
            Result.retry()
        }
}

class ScanFollowupWorker(c: Context, p: WorkerParameters) : CoroutineWorker(c, p) {
    override suspend fun doWork(): Result {
        val store = Store(applicationContext)
        val api = store.api() ?: return Result.success()
        try {
            // Follow online requests promptly after the activity goes to the background.
            // Offline requests stay queued and the periodic worker checks them later.
            repeat(24) {
                Scans.reconcile(applicationContext)
                if (store.prefs.getString("requests", "[]") == "[]") return Result.success()
                if (api.get("scan/status").rows("devices").none { liveScan(it, Instant.now()) })
                    return Result.success()
                delay(4000)
            }
        } catch (e: java.io.IOException) {
            return Result.retry()
        }
        return Result.success()
    }
}

class EveningWorker(c: Context, p: WorkerParameters) : CoroutineWorker(c, p) {
    override suspend fun doWork(): Result {
        val c = applicationContext
        val store = Store(c)
        val api = store.api() ?: return Result.success()
        if (!store.prefs.getBoolean("summaryAlerts", true)) return Result.success()
        if (LocalDate.now().toString() == inputData.getString("date")) {
            try {
                val day = Day(api.get("days/today"))
                Notify.post(c, "summary", day.headline, eveningSummary(day.stats))
            } catch (e: java.io.IOException) {
                return Result.retry()
            }
        }
        Jobs.evening(c)
        return Result.success()
    }
}

class LiveService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onCreate() {
        super.onCreate()
        startForeground(
            203,
            Notify.build(this, "live", "Daytrail is connected", "Listening for scan updates"),
        )
        val api = Store(this).api()
        if (api == null) {
            stopSelf()
            return
        }
        scope.launch {
            api.stream()
                .retryWhen { _, _ ->
                    delay(3000)
                    true
                }
                .collect {
                    if (it.str("type") == "scan.finished") {
                        try {
                            Scans.reconcile(this@LiveService)
                        } catch (_: java.io.IOException) {
                            /* Periodic reconciliation will retry. */
                        }
                    }
                }
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }
}
