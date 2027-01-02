package com.yjgame.rivenlens.core

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.yjgame.rivenlens.MainActivity
import com.yjgame.rivenlens.R
import com.yjgame.rivenlens.data.AssetDataStore
import com.yjgame.rivenlens.data.PrefsStore
import com.yjgame.rivenlens.ui.i18n.pickLang
import com.yjgame.rivenlens.ui.i18n.setAppLanguage
import com.yjgame.rivenlens.ui.i18n.tr
import java.util.concurrent.TimeUnit
import kotlin.math.abs

/**
 * Background periodic alert worker (15-min interval) that checks enabled Warframe categories
 * (rare alerts/invasions, Baro arrival, favorite arbitration nodes) and dispatches
 * deduplicated Android notifications safely across API levels.
 */
class AlertWorker(
    appContext: Context,
    params: WorkerParameters
) : CoroutineWorker(appContext, params) {

    companion object {
        const val CHANNEL_ID = "riven_lens_alerts"
        private const val CHANNEL_NAME = "裂罅透镜 · 游戏提醒"
        private const val CHANNEL_DESC = "稀有警报/入侵、虚空商人抵达、收藏仲裁节点等后台推送"
        private const val WORK_NAME = "riven_lens_periodic_alerts"
        private const val DEDUP_PREFS = "riven_lens_alert_dedup"
        private const val DEDUP_RETENTION_MS = 7L * 24L * 3600L * 1000L

        private val RARE_REWARD_KEYWORDS = listOf(
            "catalyst", "reactor", "forma", "exilus", "umbral", "nitain", "riven",
            "催化剂", "反应堆", "福马", "特殊功能槽", "暗影", "泥炭", "裂罅", "土豆"
        )

        fun ensureChannel(context: Context) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
                    ?: return
                if (nm.getNotificationChannel(CHANNEL_ID) == null) {
                    val channel = NotificationChannel(
                        CHANNEL_ID,
                        tr(CHANNEL_NAME, "Riven Lens · Game Alerts"),
                        NotificationManager.IMPORTANCE_DEFAULT
                    ).apply {
                        description = tr(CHANNEL_DESC, "Background alerts for rare alerts/invasions, Baro Ki'Teer arrival, and favorite Arbitrations")
                    }
                    nm.createNotificationChannel(channel)
                }
            }
        }

        fun hasNotificationPermission(context: Context): Boolean {
            return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                ContextCompat.checkSelfPermission(
                    context,
                    Manifest.permission.POST_NOTIFICATIONS
                ) == PackageManager.PERMISSION_GRANTED
            } else {
                true
            }
        }

        fun syncSchedule(context: Context, prefs: PrefsStore) {
            val wm = WorkManager.getInstance(context.applicationContext)
            if (prefs.bgNotifyEnabled) {
                ensureChannel(context.applicationContext)
                val constraints = Constraints.Builder()
                    .setRequiredNetworkType(NetworkType.CONNECTED)
                    .build()
                val req = PeriodicWorkRequestBuilder<AlertWorker>(15, TimeUnit.MINUTES)
                    .setConstraints(constraints)
                    .build()
                wm.enqueueUniquePeriodicWork(
                    WORK_NAME,
                    ExistingPeriodicWorkPolicy.UPDATE,
                    req
                )
            } else {
                wm.cancelUniqueWork(WORK_NAME)
            }
        }

        fun sendTestNotification(context: Context): Boolean {
            val appCtx = context.applicationContext
            setAppLanguage(PrefsStore(appCtx).languageMode)
            ensureChannel(appCtx)
            return postNotification(
                context = appCtx,
                notificationId = 9001,
                title = tr("裂罅透镜 · 测试推送", "Riven Lens · Test Alert"),
                body = tr(
                    "后台提醒渠道运行正常，将在警报/虚空商人/收藏仲裁触发时通知你。",
                    "Background alerts are active and will notify you for rare alerts, Baro Ki'Teer, and favorite Arbitrations."
                )
            )
        }

        private fun postNotification(
            context: Context,
            notificationId: Int,
            title: String,
            body: String
        ): Boolean {
            if (!hasNotificationPermission(context)) return false
            ensureChannel(context)
            val launchIntent = Intent(context, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            }
            val piFlags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            val pendingIntent = PendingIntent.getActivity(context, notificationId, launchIntent, piFlags)

            val notification = NotificationCompat.Builder(context, CHANNEL_ID)
                .setSmallIcon(R.mipmap.ic_launcher)
                .setContentTitle(title)
                .setContentText(body)
                .setStyle(NotificationCompat.BigTextStyle().bigText(body))
                .setPriority(NotificationCompat.PRIORITY_DEFAULT)
                .setAutoCancel(true)
                .setContentIntent(pendingIntent)
                .build()

            return try {
                NotificationManagerCompat.from(context).notify(notificationId, notification)
                true
            } catch (_: SecurityException) {
                false
            }
        }
    }

    override suspend fun doWork(): Result {
        val prefs = PrefsStore(applicationContext)
        setAppLanguage(prefs.languageMode)
        if (!prefs.bgNotifyEnabled) return Result.success()
        if (!hasNotificationPermission(applicationContext)) return Result.success()

        ensureChannel(applicationContext)
        val assetStore = runCatching { AssetDataStore.getInstance(applicationContext) }.getOrNull()
        pruneOldDedupKeys()

        // 1. WorldState checks: rare alerts/invasions & Baro arrival
        if (prefs.bgNotifyAlerts || prefs.bgNotifyBaro) {
            val snapshot = runCatching { WorldStateClient.fetchWorldState(assetStore) }.getOrNull()
            if (snapshot != null) {
                if (prefs.bgNotifyAlerts) {
                    checkAlertsAndInvasions(snapshot)
                }
                if (prefs.bgNotifyBaro) {
                    checkBaroArrival(snapshot)
                }
            }
        }

        // 2. Favorite arbitration nodes
        if (prefs.bgNotifyArbitration && assetStore != null) {
            val favs = prefs.favoriteArbitrationNodes
            if (favs.isNotEmpty()) {
                checkFavoriteArbitrations(assetStore, favs)
            }
        }

        return Result.success()
    }

    private fun checkAlertsAndInvasions(snapshot: WorldStateSnapshot) {
        for (alert in snapshot.alerts) {
            val dedupKey = "alert:${alert.id}"
            if (isAlreadyNotified(dedupKey)) continue
            val summary = buildString {
                if (alert.rewardZh.isNotBlank()) append(alert.rewardZh)
                if (alert.nodeZh.isNotBlank()) {
                    if (isNotEmpty()) append(" · ")
                    append(alert.nodeZh)
                }
                if (alert.missionTypeZh.isNotBlank()) {
                    if (isNotEmpty()) append(" (")
                    append(alert.missionTypeZh)
                    append(")")
                }
            }.ifBlank { alert.titleZh }

            if (postNotification(
                    context = applicationContext,
                    notificationId = stableId(dedupKey),
                    title = "${tr("稀有警报", "Rare Alert")} · ${alert.titleZh.ifBlank { tr("限时警报", "Alert") }}",
                    body = summary
                )
            ) {
                markNotified(dedupKey)
            }
        }

        for (inv in snapshot.invasions) {
            val combinedRewards = "${inv.attackerRewardZh} ${inv.defenderRewardZh}".lowercase()
            val isRare = RARE_REWARD_KEYWORDS.any { kw -> combinedRewards.contains(kw) }
            if (!isRare) continue
            val dedupKey = "invasion:${inv.id}"
            if (isAlreadyNotified(dedupKey)) continue
            val rewardPair = listOf(inv.attackerRewardZh, inv.defenderRewardZh)
                .filter { it.isNotBlank() }
                .joinToString(" vs ")
            val body = "${inv.nodeZh} · $rewardPair"
            if (postNotification(
                    context = applicationContext,
                    notificationId = stableId(dedupKey),
                    title = tr("稀有入侵奖励", "Rare Invasion Reward"),
                    body = body
                )
            ) {
                markNotified(dedupKey)
            }
        }
    }

    private fun checkBaroArrival(snapshot: WorldStateSnapshot) {
        val vt = snapshot.voidTrader ?: return
        if (!vt.active) return
        val dedupKey = "baro:${vt.startEpochSec}"
        if (isAlreadyNotified(dedupKey)) return
        val loc = vt.location.ifBlank { tr("中继站", "Relay") }
        val countSuffix = if (vt.inventoryCount > 0) tr("，共 ${vt.inventoryCount} 件商品", " (${vt.inventoryCount} items)") else ""
        if (postNotification(
                context = applicationContext,
                notificationId = stableId(dedupKey),
                title = tr("虚空商人 Baro Ki'Teer 已抵达", "Baro Ki'Teer Has Arrived"),
                body = "${tr("当前位置", "Location")}: $loc$countSuffix"
            )
        ) {
            markNotified(dedupKey)
        }
    }

    private suspend fun checkFavoriteArbitrations(assetStore: AssetDataStore, favNodes: Set<String>) {
        val schedule = runCatching { ArbitrationClient(assetStore).fetchUpcoming(hoursAhead = 2) }.getOrNull()
            ?: return
        val normalizedFavs = favNodes.map { it.trim().lowercase() }.toSet()
        for (slot in schedule.slots) {
            val candidates = listOf(slot.nodeCode, slot.meta.nodeZh, slot.meta.nodeEn)
                .map { it.trim().lowercase() }
            if (candidates.none { it in normalizedFavs }) continue

            val dedupKey = "arby:${slot.nodeCode}:${slot.startEpochSec}"
            if (isAlreadyNotified(dedupKey)) continue
            val nodeName = pickLang(slot.meta.nodeZh, slot.meta.nodeEn)
            val body = "$nodeName (${slot.meta.planetZh}) · ${slot.meta.missionType} · ${tr("${slot.meta.tier} 级", "Tier ${slot.meta.tier}")}"
            if (postNotification(
                    context = applicationContext,
                    notificationId = stableId(dedupKey),
                    title = tr("收藏仲裁即将开启 / 进行中", "Favorite Arbitration Active / Upcoming"),
                    body = body
                )
            ) {
                markNotified(dedupKey)
            }
        }
    }

    private fun dedupPrefs() =
        applicationContext.getSharedPreferences(DEDUP_PREFS, Context.MODE_PRIVATE)

    private fun isAlreadyNotified(key: String): Boolean {
        return dedupPrefs().contains(key)
    }

    private fun markNotified(key: String) {
        dedupPrefs().edit().putLong(key, System.currentTimeMillis()).apply()
    }

    private fun pruneOldDedupKeys() {
        val prefs = dedupPrefs()
        val now = System.currentTimeMillis()
        val all = prefs.all
        if (all.isEmpty()) return
        val editor = prefs.edit()
        var dirty = false
        for ((k, v) in all) {
            val ts = (v as? Long) ?: 0L
            if (now - ts > DEDUP_RETENTION_MS) {
                editor.remove(k)
                dirty = true
            }
        }
        if (dirty) editor.apply()
    }

    private fun stableId(key: String): Int {
        return 10000 + (abs(key.hashCode()) % 50000)
    }
}
