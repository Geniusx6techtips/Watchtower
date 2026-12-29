// GX6 Sentinel — created by GeniusX6 (Adhip Pandey). MIT licence — see LICENSE.
package com.geniusx6.watchtower

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.Context
import android.content.Intent
import android.widget.RemoteViews

/** Home-screen widget: health %, guests up, VPN — from the last check. */
class HealthWidget : AppWidgetProvider() {
    override fun onUpdate(ctx: Context, mgr: AppWidgetManager, ids: IntArray) {
        val prefs = ctx.getSharedPreferences("watchtower", Context.MODE_PRIVATE)
        val health = prefs.getInt("last_health", -1)
        val down = prefs.getInt("last_down", 0)
        val vpn = prefs.getBoolean("last_vpn_ok", true)
        for (id in ids) {
            val v = RemoteViews(ctx.packageName, R.layout.widget_health)
            v.setTextViewText(R.id.widget_health, if (health >= 0) "$health%" else "—%")
            v.setTextColor(R.id.widget_health,
                if (health >= 85) 0xFF2ECC71.toInt() else if (health >= 60) 0xFFF5A623.toInt() else 0xFFE5322D.toInt())
            v.setTextViewText(R.id.widget_detail,
                (if (down == 0) "All guests up" else "$down guest(s) down") +
                " · VPN " + (if (vpn) "✓" else "✗"))
            val pi = PendingIntent.getActivity(ctx, 0, Intent(ctx, MainActivity::class.java),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
            v.setOnClickPendingIntent(R.id.widget_root, pi)
            mgr.updateAppWidget(id, v)
        }
    }
}
