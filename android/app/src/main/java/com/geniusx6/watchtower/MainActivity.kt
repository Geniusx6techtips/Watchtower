package com.geniusx6.watchtower

import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.widget.*
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.concurrent.thread

/**
 * GX6 Watch Tower — all-in-one Android app for your Proxmox homelab.
 * Talks to your own Watch Tower server (/wt/api/state). No account, no cloud.
 * Tabs: Overview · Fleet · Media & VPN · Home · More (Discovery/Insights/Settings)
 */
class MainActivity : Activity() {
    private val bg = Color.parseColor("#0B0E14")
    private val card = Color.parseColor("#151B28")
    private val line = Color.parseColor("#26314A")
    private val fg = Color.parseColor("#EDF2FA")
    private val muted = Color.parseColor("#93A4C0")
    private val accent = Color.parseColor("#E5322D")
    private val green = Color.parseColor("#2ECC71")
    private val amber = Color.parseColor("#F5A623")
    private val prefs by lazy { getSharedPreferences("watchtower", MODE_PRIVATE) }
    private val handler = Handler(Looper.getMainLooper())
    private lateinit var content: LinearLayout
    private lateinit var statusLine: TextView
    private var tab = "overview"
    private var state: JSONObject? = null
    private var polling = false

    private fun server(): String = prefs.getString("server", "")!!.trimEnd('/')
    private fun api(path: String) = server() + "/wt/api" + path

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (android.os.Build.VERSION.SDK_INT >= 33)
            requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), 1)
        CheckJobService.schedule(this)
        buildShell()
        if (server().isEmpty()) showConnect(firstRun = true) else { render(); poll() }
    }

    override fun onResume() { super.onResume(); if (server().isNotEmpty() && !polling) poll() }
    override fun onPause() { super.onPause(); polling = false; handler.removeCallbacksAndMessages(null) }

    // ---------- shell ----------
    private fun buildShell() {
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(bg) }
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(6))
        }
        header.addView(tv("👁  Watch Tower", 22f, fg, true))
        header.addView(Space(this), LinearLayout.LayoutParams(0, 1, 1f))
        header.addView(btn("↻ Refresh") { poll(once = true) })
        root.addView(header)
        statusLine = tv(if (server().isEmpty()) "Not connected yet" else server(), 12f, muted)
        statusLine.setPadding(dp(16), 0, dp(16), dp(8)); root.addView(statusLine)
        val scroll = ScrollView(this)
        content = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(14), dp(4), dp(14), dp(20)) }
        scroll.addView(content)
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))
        val tabs = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; setBackgroundColor(card) }
        for ((id, label) in listOf("overview" to "Overview", "fleet" to "Fleet", "media" to "Media", "home" to "Home", "more" to "More")) {
            val b = TextView(this).apply {
                this.text = label; textSize = 13f; gravity = Gravity.CENTER; setPadding(0, dp(14), 0, dp(14))
                setTextColor(if (tab == id) accent else muted)
                setOnClickListener { tab = id; buildShell(); render() }
            }
            tabs.addView(b, LinearLayout.LayoutParams(0, -2, 1f))
        }
        root.addView(tabs)
        setContentView(root)
    }

    // ---------- networking ----------
    private fun poll(once: Boolean = false) {
        if (server().isEmpty()) return
        polling = true
        thread {
            try {
                val s = JSONObject(http("GET", api("/state"), null))
                runOnUiThread {
                    state = s
                    val sm = s.optJSONObject("summary")
                    statusLine.text = "● Connected · ${server()} · health ${sm?.optInt("health", -1)}% · " +
                        SimpleDateFormat("h:mm:ss a", Locale.getDefault()).format(Date())
                    statusLine.setTextColor(green); render()
                }
            } catch (e: Exception) {
                runOnUiThread {
                    statusLine.text = "● Can't reach ${server()} — check Wi-Fi / Tailscale, then Refresh"
                    statusLine.setTextColor(accent)
                    if (state == null) renderError(e.message ?: "connection failed")
                }
            }
            if (!once && polling) handler.postDelayed({ poll() }, 10_000)
        }
    }

    private fun http(method: String, url: String, body: JSONObject?): String {
        val c = URL(url).openConnection() as HttpURLConnection
        c.requestMethod = method; c.connectTimeout = 8000; c.readTimeout = 15000
        prefs.getString("pin", "")?.takeIf { it.isNotEmpty() }?.let { c.setRequestProperty("X-WT-Pin", it) }
        if (body != null) {
            c.doOutput = true; c.setRequestProperty("Content-Type", "application/json")
            c.outputStream.use { it.write(body.toString().toByteArray()) }
        }
        val stream = if (c.responseCode in 200..299) c.inputStream else c.errorStream
        val txt = stream?.bufferedReader()?.readText() ?: ""
        if (c.responseCode !in 200..299) throw RuntimeException(
            try { JSONObject(txt).optString("error", "HTTP ${c.responseCode}") } catch (_: Exception) { "HTTP ${c.responseCode}" })
        return txt
    }

    private fun post(path: String, body: JSONObject, okMsg: String) {
        toast("Working…")
        thread {
            try { http("POST", api(path), body); runOnUiThread { toast(okMsg); poll(once = true) } }
            catch (e: Exception) { runOnUiThread { toast("Failed: ${e.message}") } }
        }
    }

    // ---------- connect / setup prompt ----------
    private fun showConnect(firstRun: Boolean = false) {
        content.removeAllViews()
        content.addView(cardView {
            addView(tv(if (firstRun) "Welcome to Watch Tower 👁" else "Connect to your server", 20f, fg, true))
            addView(tv("One app for your whole Proxmox homelab: nodes, guests, media & VPN, " +
                "Home Assistant, discovery, backups and alerts.\n\n" +
                "1. Watch Tower must be installed on your Proxmox (one command, below).\n" +
                "2. Enter its address — home Wi-Fi: http://<lxc-ip>:8123\n" +
                "   Away from home: your Tailscale address, e.g. http://100.x.x.x:8123\n" +
                "3. Tap Test & connect. That's it — no account, nothing leaves your network.", 14f, muted))
            val input = EditText(this@MainActivity).apply {
                hint = "http://192.168.1.50:8123"; setText(server().ifEmpty { "http://" })
                setTextColor(fg); setHintTextColor(muted); inputType = InputType.TYPE_TEXT_VARIATION_URI
            }
            addView(input)
            addView(btn("Test & connect", primary = true) {
                var url = input.text.toString().trim().trimEnd('/')
                // forgive common typing: https, trailing /wt, paths, spaces
                url = url.replace(" ", "").removeSuffix("/wt").removeSuffix("/wt/")
                if (url.contains("://")) {
                    val rest = url.substringAfter("://").substringBefore("/")
                    url = "http://" + rest
                } else url = "http://" + url.substringBefore("/")
                if (!Regex(":\\d+$").containsMatchIn(url)) url += ":8123"
                toast("Testing $url …")
                thread {
                    try {
                        val s = JSONObject(http("GET", "$url/wt/api/state", null))
                        prefs.edit().putString("server", url).apply()
                        runOnUiThread {
                            state = s; toast("Connected ✓ Health ${s.optJSONObject("summary")?.optInt("health")}%")
                            buildShell(); render(); poll()
                        }
                    } catch (e: Exception) {
                        runOnUiThread { toast("Couldn't connect to $url — ${e.message}. Home Wi-Fi: use the LAN IP. Away: turn Tailscale ON and use the 100.x address.") }
                    }
                }
            })
            addView(tv("No Watch Tower yet? Run this ONE command as root on your Proxmox host:", 14f, fg, true))
            val cmd = "bash -c \"\$(curl -fsSL https://raw.githubusercontent.com/Geniusx6techtips/Watchtower/main/scripts/install.sh)\""
            addView(tv(cmd, 12f, green))
            addView(btn("📦 Full install guide — what & how") { showInstallGuide() })
            addView(btn("Copy install command") { copy(cmd); toast("Copied — paste it in your Proxmox shell (Datacenter → node → Shell)") })
            addView(tv("The installer creates its own LXC, asks for your Proxmox / Home Assistant tokens " +
                "(or skip and use the setup guide in the dashboard), and prints the address to enter above.", 13f, muted))
        })
    }


    // ---------- full install guide (what + how, inside the app) ----------
    private fun showInstallGuide() {
        content.removeAllViews()
        val cmd = "bash -c \"\$(curl -fsSL https://raw.githubusercontent.com/Geniusx6techtips/Watchtower/main/scripts/install.sh)\""
        content.addView(cardView {
            addView(tv("📦 Install Watch Tower on Proxmox", 20f, fg, true))
            addView(tv("WHAT one command installs — everything necessary:\n" +
                "• Watch Tower server (its own LXC, dashboard + this app's backend)\n" +
                "• service-manager agent LXC — system health, updates, failed units\n" +
                "• network-manager agent LXC — gateway/DNS/internet/VPN healing\n" +
                "• service-watcher agent LXC — checks every discovered service\n" +
                "• Proxmox API token — created automatically, you make nothing\n\n" +
                "HOW — 3 steps, about 5 minutes:\n" +
                "1. On a computer/phone browser open your Proxmox: https://<proxmox-ip>:8006 and log in as root.\n" +
                "2. Left side: Datacenter → your node → Shell. Paste the one command below and press Enter.\n" +
                "3. It asks only optional things (Home Assistant, media/VPN, PIN — Enter skips), shows a summary, you confirm once. It prints your Watch Tower address at the end.\n\n" +
                "THEN CONNECT THIS APP:\n" +
                "• Home Wi-Fi: enter http://<printed-ip>:8123 → Test & connect.\n" +
                "• Away from home: turn Tailscale on, use http://100.x.x.x:8123.\n\n" +
                "IT EVOLVES BY ITSELF:\n" +
                "• New LXC/VM you create → appears here within ~10 seconds.\n" +
                "• New service on any guest → auto-discovered within 10 minutes (More → Scan now forces it).\n" +
                "• Nothing to reinstall when your homelab grows.\n\n" +
                "OPTIONAL EXTRAS (dashboard → Insights → Setup, Test button each):\n" +
                "• Home Assistant: long-lived token (HA → Profile → Security).\n" +
                "• Media/VPN: media agent on your Docker media host for Fix-all + VPN control.\n\n" +
                "TROUBLE? App can't connect = check same Wi-Fi or Tailscale on, IP correct, port 8123, Watch Tower LXC running in Proxmox.", 14f, muted))
            addView(tv(cmd, 12f, green))
            addView(btn("Copy the one install command", primary = true) { copy(cmd); toast("Copied — paste in Proxmox: node → Shell") })
            addView(btn("I installed it — connect now") { showConnect() })
            addView(btn("Get the latest APK") { open("https://github.com/Geniusx6techtips/Watchtower/releases/download/apk-latest/WatchTower.apk") })
        })
    }

    // ---------- rendering ----------
    private fun render() {
        val s = state ?: run { if (server().isNotEmpty()) renderLoading(); return }
        content.removeAllViews()
        when (tab) {
            "overview" -> renderOverview(s)
            "fleet" -> renderFleet(s)
            "media" -> renderMedia(s)
            "home" -> renderHome(s)
            else -> renderMore(s)
        }
    }

    private fun renderLoading() { content.removeAllViews(); content.addView(tv("Loading your homelab…", 16f, muted)) }
    private fun renderError(msg: String) {
        content.removeAllViews()
        content.addView(cardView {
            addView(tv("Can't reach Watch Tower", 18f, accent, true))
            addView(tv("$msg\n\nCheck: phone on home Wi-Fi (or Tailscale on), server address right, Watch Tower LXC running.", 14f, muted))
            addView(btn("Change server address") { showConnect() })
            addView(btn("📦 Proxmox install guide") { showInstallGuide() })
            addView(btn("Retry", primary = true) { poll(once = true) })
        })
    }

    private fun renderOverview(s: JSONObject) {
        val sm = s.optJSONObject("summary") ?: JSONObject()
        val health = sm.optInt("health", 0)
        content.addView(cardView {
            addView(tv("Health  $health%", 34f, if (health >= 85) green else if (health >= 60) amber else accent, true))
            addView(bar(health))
            addView(tv("${sm.optInt("running")}/${sm.optInt("guests")} guests running · " +
                "${sm.optInt("nodes_online")}/${sm.optInt("nodes")} nodes online · " +
                "${sm.optInt("crit")} critical · ${sm.optInt("warn")} warnings · " +
                "${sm.optInt("fixes_24h")} auto-fixes (24 h)", 14f, muted))
            val row = LinearLayout(this@MainActivity).apply { orientation = LinearLayout.HORIZONTAL }
            row.addView(btn("Fix all connections", primary = true) { confirm("Fix all connections?", "Gluetun first, then the media apps. Takes a few minutes.") { post("/media/fix-all", JSONObject(), "Fix-all started — Gluetun first") } })
            row.addView(btn("Scan now") { post("/discovery/rescan", JSONObject(), "Scan started — new services appear in ~1 min") })
            addView(row)
        })
        // what's down
        val down = guests(s).filter { it.optString("status") != "running" }
        if (down.isNotEmpty()) {
            content.addView(section("⚠ Down / stopped"))
            down.forEach { g -> content.addView(guestCard(g)) }
        }
        content.addView(section("Nodes"))
        arr(s, "nodes").forEach { n ->
            content.addView(cardView {
                addView(tv("${if (n.optBoolean("online")) "🟢" else "🔴"} ${n.optString("name")}", 16f, fg, true))
                addView(tv("CPU ${(n.optDouble("cpu") * 100).toInt()}% · RAM ${gb(n.optLong("mem"))}/${gb(n.optLong("maxmem"))} GB · " +
                    "disk ${(n.optDouble("rootfs") * 100).toInt()}% · up ${uptime(n.optLong("uptime"))}", 13f, muted))
                addView(bar((n.optDouble("cpu") * 100).toInt()))
                n.optString("url").takeIf { it.isNotEmpty() }?.let { u -> addView(btn("Open Proxmox") { open(u) }) }
            })
        }
        content.addView(section("Latest events"))
        arr(s, "events").take(12).forEach { e ->
            content.addView(cardView {
                addView(tv("${when (e.optString("sev")) { "crit" -> "🔴"; "warn" -> "🟠"; else -> "🟢" }} ${e.optString("title")}", 14f, fg))
                e.optString("detail").takeIf { it.isNotEmpty() }?.let { addView(tv(it, 13f, muted)) }
            })
        }
    }

    private fun renderFleet(s: JSONObject) {
        content.addView(section("Guests — VMs & LXCs (${guests(s).size})"))
        guests(s).sortedByDescending { it.optString("status") == "running" }.forEach { content.addView(guestCard(it)) }
        content.addView(section("Storage"))
        arr(s, "storage").forEach { st ->
            content.addView(cardView {
                addView(tv("${st.optString("node")} / ${st.optString("name")}", 15f, fg, true))
                addView(tv("${gb(st.optLong("used"))} / ${gb(st.optLong("total"))} GB · ${(st.optDouble("pct") * 100).toInt()}% · ${st.optString("status")}", 13f, muted))
                addView(bar((st.optDouble("pct") * 100).toInt()))
            })
        }
        val lan = s.optJSONObject("lan")?.optJSONArray("devices")
        if (lan != null) {
            content.addView(section("LAN devices (${lan.length()})"))
            for (i in 0 until minOf(lan.length(), 40)) {
                val d = lan.optJSONObject(i) ?: continue
                content.addView(cardView { addView(tv("${d.optString("ip", d.optString("host", "?"))}  ${d.optString("name", "")}", 13f, muted)) })
            }
        }
    }

    private fun guestCard(g: JSONObject): View = cardView {
        val running = g.optString("status") == "running"
        addView(tv("${if (running) "🟢" else "🔴"} ${g.optString("name")}  ·  ${g.optString("type").uppercase()} ${g.optInt("vmid")}", 16f, fg, true))
        addView(tv("${g.optString("node")} · ${g.optString("status")} · CPU ${(g.optDouble("cpu_pct") * 100).toInt()}% · " +
            "RAM ${gb(g.optLong("mem"))}/${gb(g.optLong("maxmem"))} GB · ${g.optString("primary_ip")}", 13f, muted))
        g.optJSONObject("backup")?.let { b ->
            val last = b.optLong("last", b.optLong("ts", 0))
            if (last > 0) addView(tv("Last backup: " + SimpleDateFormat("d MMM, h:mm a", Locale.getDefault()).format(Date(last * 1000)), 13f, muted))
        }
        val row = LinearLayout(this@MainActivity).apply { orientation = LinearLayout.HORIZONTAL }
        row.addView(btn("Back up now") {
            confirm("Back up ${g.optString("name")} now?", "Queues a backup on the server.") {
                post("/backup", JSONObject().put("key", g.optString("key")), "Backup queued for ${g.optString("name")}")
            }
        })
        row.addView(btn("Snooze alerts 24 h") { post("/snooze", JSONObject().put("key", g.optString("key")).put("hours", 24), "Snoozed 24 h") })
        g.optString("primary_ip").takeIf { it.isNotEmpty() }?.let { ip -> row.addView(btn("Open") { open("http://$ip") }) }
        addView(row)
    }

    private fun renderMedia(s: JSONObject) {
        val m = s.optJSONObject("media") ?: JSONObject()
        val vpn = m.optJSONObject("vpn") ?: JSONObject()
        content.addView(cardView {
            addView(tv(if (vpn.optBoolean("connected")) "🛡 VPN connected" else "⚠ VPN NOT connected", 20f,
                if (vpn.optBoolean("connected")) green else accent, true))
            val exit = vpn.optJSONObject("exit")
            addView(tv("${vpn.optString("provider")} · ${vpn.optString("countries")} · health ${vpn.optString("health")}" +
                (if (exit != null) "\nExit: ${exit.optString("ip")} ${exit.optString("city")} ${exit.optString("country")}" else "") +
                "\nLeak-free: ${if (vpn.optBoolean("leak_free")) "yes ✓" else "check!"}", 14f, muted))
            addView(btn("Fix all connections", primary = true) {
                confirm("Fix all connections?", "Restarts Gluetun first, waits for the VPN, then restarts the media apps and verifies.") {
                    post("/media/fix-all", JSONObject(), "Fix-all started")
                }
            })
            m.optJSONObject("job")?.let { j -> addView(tv("Job: ${j.optString("kind")} — ${j.optString("state")}", 13f, amber)) }
        })
        content.addView(section("Media containers"))
        arr(m, "containers").forEach { c ->
            content.addView(cardView {
                val name = c.optString("name")
                addView(tv("${if (c.optString("state") == "running") "🟢" else "🔴"} $name", 15f, fg, true))
                addView(tv("${c.optString("state")} · ${c.optString("status")}", 13f, muted))
                addView(btn("Restart $name") {
                    confirm("Restart $name?", "") { post("/media/restart", JSONObject().put("name", name), "Restarting $name") }
                })
            })
        }
    }

    private fun renderHome(s: JSONObject) {
        val ha = s.optJSONObject("ha") ?: JSONObject()
        content.addView(cardView {
            addView(tv(if (ha.optBoolean("online")) "🏠 Home Assistant online" else "🏠 Home Assistant offline", 19f,
                if (ha.optBoolean("online")) green else accent, true))
            val w = ha.optJSONObject("weather")
            addView(tv("${ha.optString("location")} · v${ha.optString("version")} · ${ha.optInt("entities")} entities · " +
                "${ha.optInt("lights_on")} lights on · ${ha.optInt("switches_on")} switches on" +
                (if (w != null) "\n${w.optDouble("temp")}${w.optString("unit")} · ${w.optString("state")} · humidity ${w.optInt("humidity")}%" else "") +
                "\nUnavailable: ${ha.optJSONArray("unavailable")?.length() ?: 0} · updates waiting: ${ha.optJSONArray("updates")?.length() ?: 0}", 14f, muted))
            ha.optString("url").takeIf { it.isNotEmpty() }?.let { u -> addView(btn("Open Home Assistant") { open(u) }) }
        })
        val controls = arr(ha, "controls")
        if (controls.isNotEmpty()) {
            content.addView(section("Quick controls — tap to toggle"))
            controls.forEach { c ->
                val eid = c.optString("entity_id", c.optString("id"))
                val name = c.optString("name", eid)
                val on = c.optString("state") == "on"
                content.addView(cardView {
                    addView(tv("${if (on) "🟢" else "⚪"} $name", 15f, fg, true))
                    addView(btn(if (on) "Turn off" else "Turn on", primary = !on) {
                        post("/ha/call", JSONObject().put("entity_id", eid).put("service", "toggle"), "$name toggled")
                    })
                })
            }
        }
        val cams = arr(ha, "cameras")
        if (cams.isNotEmpty()) {
            content.addView(section("Cameras"))
            cams.forEach { c -> content.addView(cardView { addView(tv("📷 ${c.optString("name", c.optString("entity_id"))} — ${c.optString("state")}", 14f, fg)) }) }
        }
    }

    private fun renderMore(s: JSONObject) {
        content.addView(section("Insights"))
        arr(s, "insights").forEach { i ->
            content.addView(cardView { addView(tv("${when (i.optString("sev")) { "crit" -> "🔴"; "warn" -> "🟠"; else -> "💡" }} ${i.optString("text")}", 14f, fg)) })
        }
        val disc = arr(s, "discovered")
        content.addView(section("Discovery (${disc.size} services)"))
        content.addView(btn("Scan now", primary = true) { post("/discovery/rescan", JSONObject(), "Scan started") })
        disc.take(40).forEach { d ->
            content.addView(cardView {
                val key = d.optString("key", "${d.optString("guest_key")}|${d.optInt("port")}")
                addView(tv("${d.optString("name", d.optString("title", "Service"))} · :${d.optInt("port")}", 14f, fg, true))
                addView(tv("${d.optString("guest", d.optString("ip"))} ${if (d.optBoolean("added")) "· ★ tracked" else ""}", 13f, muted))
                val row = LinearLayout(this@MainActivity).apply { orientation = LinearLayout.HORIZONTAL }
                row.addView(btn(if (d.optBoolean("added")) "Untrack" else "Track ★") {
                    post("/discovery/add", JSONObject().put("key", key).put("added", !d.optBoolean("added")), "Saved")
                })
                d.optString("url").takeIf { it.isNotEmpty() }?.let { u -> row.addView(btn("Open") { open(u) }) }
                addView(row)
            })
        }
        content.addView(section("Settings"))
        content.addView(cardView {
            addView(tv("Server: ${server()}", 14f, fg, true))
            addView(tv("Alerts: background check every ~15 min, notifies if health drops or a guest/VPN goes down. " +
                "Keep Tailscale on away from home so the app can reach your server.", 13f, muted))
            addView(btn("Change server address") { showConnect() })
            addView(btn("📦 Proxmox install guide") { showInstallGuide() })
            addView(btn("Set Media PIN") {
                val input = EditText(this@MainActivity).apply { hint = "4–8 digit PIN"; inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD }
                AlertDialog.Builder(this@MainActivity).setTitle("Media PIN")
                    .setMessage("Sent with protected actions (VPN changes). Stored only on this phone.")
                    .setView(input)
                    .setPositiveButton("Save") { _, _ -> prefs.edit().putString("pin", input.text.toString()).apply(); toast("PIN saved on this phone") }
                    .setNegativeButton("Cancel", null).show()
            })
            addView(btn("Open web dashboard") { open(server() + "/wt/") })
            val cmd = "bash -c \"\$(curl -fsSL https://raw.githubusercontent.com/Geniusx6techtips/Watchtower/main/scripts/install.sh)\""
            addView(btn("Copy Proxmox install command") { copy(cmd); toast("Copied") })
            addView(tv("GX6 Watch Tower v1.1.0 · Built by Adhip Pandey · GeniusX6", 12f, muted))
        })
    }

    // ---------- helpers ----------
    private fun guests(s: JSONObject) = arr(s, "guests")
    private fun arr(o: JSONObject, key: String): List<JSONObject> {
        val a: JSONArray = o.optJSONArray(key) ?: return emptyList()
        return (0 until a.length()).mapNotNull { a.optJSONObject(it) }
    }
    private fun gb(bytes: Long) = String.format(Locale.US, "%.1f", bytes / 1e9)
    private fun uptime(sec: Long) = when { sec > 86400 -> "${sec / 86400}d ${sec % 86400 / 3600}h"; sec > 3600 -> "${sec / 3600}h"; else -> "${sec / 60}m" }
    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
    private fun tv(t: String, size: Float, color: Int, bold: Boolean = false) = TextView(this).apply {
        text = t; textSize = size; setTextColor(color); setPadding(0, dp(3), 0, dp(3))
        if (bold) typeface = Typeface.DEFAULT_BOLD
    }
    private fun btn(label: String, primary: Boolean = false, onClick: () -> Unit) = Button(this).apply {
        text = label; isAllCaps = false; textSize = 14f
        setTextColor(if (primary) Color.WHITE else fg)
        background = GradientDrawable().apply {
            cornerRadius = dp(10).toFloat(); setColor(if (primary) accent else line)
        }
        val lp = LinearLayout.LayoutParams(-2, -2); lp.setMargins(0, dp(6), dp(8), dp(2)); layoutParams = lp
        setOnClickListener { onClick() }
    }
    private fun bar(pct: Int): View {
        val outer = FrameLayout(this).apply {
            background = GradientDrawable().apply { cornerRadius = dp(6).toFloat(); setColor(line) }
            layoutParams = LinearLayout.LayoutParams(-1, dp(10)).apply { setMargins(0, dp(6), 0, dp(6)) }
        }
        outer.addView(View(this).apply {
            background = GradientDrawable().apply {
                cornerRadius = dp(6).toFloat()
                setColor(if (pct >= 90) accent else if (pct >= 75) amber else green)
            }
            layoutParams = FrameLayout.LayoutParams((resources.displayMetrics.widthPixels * 0.82 * pct.coerceIn(0, 100) / 100).toInt(), -1)
        })
        return outer
    }
    private fun section(t: String) = tv(t, 17f, fg, true).apply { setPadding(0, dp(16), 0, dp(6)) }
    private fun cardView(build: LinearLayout.() -> Unit): View {
        val l = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(dp(14), dp(10), dp(14), dp(12))
            background = GradientDrawable().apply {
                cornerRadius = dp(14).toFloat(); setColor(card); setStroke(1, line)
            }
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply { setMargins(0, dp(5), 0, dp(5)) }
        }
        l.build(); return l
    }
    private fun confirm(title: String, msg: String, yes: () -> Unit) {
        AlertDialog.Builder(this).setTitle(title).setMessage(msg)
            .setPositiveButton("Yes, do it") { _, _ -> yes() }
            .setNegativeButton("Cancel", null).show()
    }
    private fun toast(m: String) = Toast.makeText(this, m, Toast.LENGTH_LONG).show()
    private fun copy(t: String) =
        (getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).setPrimaryClip(ClipData.newPlainText("watchtower", t))
    private fun open(url: String) {
        try { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) } catch (_: Exception) { toast("No browser found") }
    }
}
