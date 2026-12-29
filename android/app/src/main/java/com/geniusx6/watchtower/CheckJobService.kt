// GX6 Sentinel — created by GeniusX6 (Adhip Pandey). MIT licence — see LICENSE.
package com.geniusx6.watchtower

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/** Background health check (~15 min): notify when health drops, a guest stops, or VPN disconnects. */
class CheckJobService : JobService() {
    override fun onStartJob(params: JobParameters?): Boolean {
        thread {
            try {
                val prefs = getSharedPreferences("watchtower", MODE_PRIVATE)
                val server = prefs.getString("server", "")!!.trimEnd('/')
                if (server.isNotEmpty()) {
                    val c = URL("$server/wt/api/state").openConnection() as HttpURLConnection
                    c.connectTimeout = 8000; c.readTimeout = 12000
                    val s = JSONObject(c.inputStream.bufferedReader().readText())
                    val sm = s.optJSONObject("summary")
                    val health = sm?.optInt("health", 100) ?: 100
                    val down = (sm?.optInt("guests", 0) ?: 0) - (sm?.optInt("running", 0) ?: 0)
                    val vpnOk = s.optJSONObject("media")?.optJSONObject("vpn")?.optBoolean("connected", true) ?: true
                    val lastHealth = prefs.getInt("last_health", 100)
                    val lastDown = prefs.getInt("last_down", 0)
                    if (health < 85 && health < lastHealth) notify("GX6 Sentinel health $health%", "$down guest(s) down. Tap to open.")
                    else if (down > lastDown) notify("A guest went down", "$down guest(s) stopped. Tap to see which.")
                    else if (!vpnOk && prefs.getBoolean("last_vpn_ok", true)) notify("Media VPN disconnected", "Tap GX6 Sentinel → Media → Fix all connections.")
                    // backup stale (>8 days) + storage nearly full
                    val now = System.currentTimeMillis() / 1000
                    val guests = s.optJSONArray("guests")
                    var stale = 0
                    if (guests != null) for (i in 0 until guests.length()) {
                        val b = guests.optJSONObject(i)?.optJSONObject("backup")
                        val last = b?.optLong("last", 0) ?: 0
                        if (last > 0 && now - last > 8 * 86400) stale++
                    }
                    if (stale > 0 && stale > prefs.getInt("last_stale", 0))
                        notify("Backups getting old", "$stale guest(s) not backed up in 8+ days.")
                    val stor = s.optJSONArray("storage")
                    if (stor != null) for (i in 0 until stor.length()) {
                        val st = stor.optJSONObject(i) ?: continue
                        val pct = (st.optDouble("pct", 0.0) * 100).toInt()
                        if (pct >= 90) notify("Storage ${st.optString("name")} $pct% full", "Free space soon or backups will fail.")
                    }
                    prefs.edit().putInt("last_stale", stale)
                        .putInt("last_health", health).putInt("last_down", down)
                        .putBoolean("last_vpn_ok", vpnOk).apply()
                }
            } catch (_: Exception) { /* unreachable (away / Tailscale off): stay quiet */ }
            jobFinished(params, false)
        }
        return true
    }
    override fun onStopJob(params: JobParameters?) = true

    private fun notify(title: String, body: String) {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("alerts", "GX6 Sentinel alerts", NotificationManager.IMPORTANCE_HIGH))
        val pi = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        nm.notify(title.hashCode(), android.app.Notification.Builder(this, "alerts")
            .setSmallIcon(R.drawable.ic_stat_eye)
            .setColor(0xFFE5322D.toInt())
            .setContentTitle(title).setContentText(body).setContentIntent(pi).setAutoCancel(true).build())
    }

    companion object {
        fun schedule(ctx: Context) {
            val js = ctx.getSystemService(JobScheduler::class.java)
            js.schedule(JobInfo.Builder(42, ComponentName(ctx, CheckJobService::class.java))
                .setPeriodic(15 * 60 * 1000L).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPersisted(true).build())
        }
    }
}

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent?) = CheckJobService.schedule(ctx)
}
