// Guard GX6 — created by GeniusX6 (Adhip Pandey). MIT licence — see LICENSE.
package com.geniusx6.watchtower

import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.RectF
import android.content.res.ColorStateList
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.widget.*
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executors
import java.net.HttpURLConnection
import java.net.URL
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.concurrent.thread

/**
 * Guard GX6 — all-in-one Android app for your Proxmox homelab.
 * Built by GeniusX6 (Adhip Pandey). GX design system (DESIGN.md):
 * gx-red-strong #D81F26 primary, gx-green #22C55E healthy/go,
 * gx-black #070A12 surfaces, full light palette in Settings.
 * Talks to your own Guard GX6 server (/wt/api/state). No account, no cloud.
 * Tabs: Overview · Fleet · Media & VPN · Home · More (Discovery/Insights/Settings)
 * v2.5.0: professional polish — GX tokens, light+dark, one-time tips,
 * loading/empty/error/offline states, 48dp targets. Updater as v2.4.0.
 * It updates this Android app only — the server/backend is separate.
 */
class MainActivity : Activity() {
    // GX design tokens (gx-design-system/DESIGN.md) — GeniusX6
    // (Adhip Pandey). Dark is the default; applyTheme() swaps in the
    // light palette (DESIGN.md section 12) before the shell is built.
    private var bg = Color.parseColor("#070A12")        // surface-0 / gx-black
    private var barBg = Color.parseColor("#0D1219")     // surface-1 (bars)
    private var card = Color.parseColor("#11161F")      // surface-2 (cards)
    private var surface = Color.parseColor("#1A2230")   // surface-3 (buttons)
    private var line = Color.parseColor("#232D3D")      // stroke
    private var fg = Color.parseColor("#F2F5F9")        // text-primary
    private var muted = Color.parseColor("#A8B3C2")     // text-secondary, AA+
    private var accent = Color.parseColor("#D81F26")    // gx-red-strong (AA fill)
    private var accentDark = Color.parseColor("#B71C1C")
    private var danger = Color.parseColor("#FF3B30")    // danger text on black
    private var green = Color.parseColor("#22C55E")     // gx-green / success
    private var amber = Color.parseColor("#FACC15")     // warning
    private var lightTheme = false
    private val prefs by lazy { getSharedPreferences("watchtower", MODE_PRIVATE) }
    private val handler = Handler(Looper.getMainLooper())
    private lateinit var content: LinearLayout
    private lateinit var statusLine: TextView
    private var tab = "overview"
    private var state: JSONObject? = null
    private var detail: String? = null
    private var pveNode: String = ""
    private var pveData: JSONObject? = null
    private var shellOut: String = ""  // "node:<name>" or "guest:<key>"
    private var polling = false
    private var animateNext = true  // fade/slide on tab change only, never on the 10s poll
    private var offline = false     // last poll failed but stale data is on screen
    private var lastOkMs = 0L
    private val tipsHiddenThisSession = mutableSetOf<String>()
    // v2.4.0 updater: own thread so a check/download never queues
    // behind (or blocks) dashboard polling, shell or power actions.
    private val updateIo = Executors.newSingleThreadExecutor()
    private var updateBusy = false
    private var updateDialogShowing = false
    private var pendingUpdatePrompt: ReleaseInfo? = null // found while fingerprint lock is up
    private var pendingInstallFile: File? = null          // downloaded, awaiting permission
    private var awaitingInstallPermission = false
    private var downloadCancelled = false
    private var updateStatusText = ""
    private var updateStatusView: TextView? = null
    private var updateCheckButton: Button? = null

    private fun server(): String = prefs.getString("server", "")!!.trimEnd('/')
    private fun api(path: String) = server() + "/wt/api" + path

    // ---------- appearance: GX dark (default) / light / system ----------
    private fun applyTheme() {
        val systemDark = (resources.configuration.uiMode and
            android.content.res.Configuration.UI_MODE_NIGHT_MASK) ==
            android.content.res.Configuration.UI_MODE_NIGHT_YES
        lightTheme = ThemeLogic.isLight(prefs.getString("theme_mode", ThemeLogic.DARK), systemDark)
        if (lightTheme) {
            bg = Color.parseColor("#F7F8FA"); barBg = Color.WHITE
            card = Color.WHITE; surface = Color.parseColor("#EEF1F5")
            line = Color.parseColor("#D9DEE7"); fg = Color.parseColor("#111827")
            muted = Color.parseColor("#475569"); accent = Color.parseColor("#B91C1C")
            accentDark = Color.parseColor("#991B1B"); danger = Color.parseColor("#B91C1C")
            green = Color.parseColor("#15803D"); amber = Color.parseColor("#A16207")
        }
        window.statusBarColor = bg; window.navigationBarColor = barBg
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = if (lightTheme)
            View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR else 0
    }

    private fun reduceMotion(): Boolean = try {
        android.provider.Settings.Global.getFloat(
            contentResolver, android.provider.Settings.Global.ANIMATOR_DURATION_SCALE, 1f) == 0f
    } catch (e: Exception) { false }

    // ---------- one-time tips: Got it (forever) / Show next time ----------
    private fun tipView(screen: String, refresh: () -> Unit): View? {
        val tip = Tips.forScreen(screen) ?: return null
        val done = prefs.getStringSet("tips_done", emptySet()) ?: emptySet()
        if (!Tips.shouldShow(screen, done, tipsHiddenThisSession)) return null
        return cardView {
            background = GradientDrawable().apply {
                cornerRadius = dp(16).toFloat(); setColor(card)
                setStroke(dp(1), green)
            }
            addView(tv("💡 ${tip.title}", 15f, fg, true))
            addView(tv(tip.body, 14f, muted))
            val row = LinearLayout(this@MainActivity).apply { orientation = LinearLayout.HORIZONTAL }
            row.addView(btn("Got it", primary = true) {
                val next = (prefs.getStringSet("tips_done", emptySet()) ?: emptySet()).toMutableSet()
                next.add(screen); prefs.edit().putStringSet("tips_done", next).apply(); refresh()
            })
            row.addView(btn("Show next time") { tipsHiddenThisSession.add(screen); refresh() })
            addView(row)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (android.os.Build.VERSION.SDK_INT >= 33)
            requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), 1)
        CheckJobService.schedule(this)
        applyTheme()
        buildShell()
        if (server().isEmpty()) showConnect(firstRun = true) else { render(); poll() }
        if (prefs.getBoolean("biometric_lock", false)) biometricUnlock()
        // v2.4.0 updater: background check a moment after the UI is
        // up, throttled to once per 6 hours, silent unless a newer
        // version is found. Never blocks dashboard/shell/power.
        handler.postDelayed({ backgroundUpdateCheck() }, 2_500)
    }

    override fun onResume() {
        super.onResume()
        if (server().isNotEmpty() && !polling) poll()
        // Back from Android Settings after allowing installs: finish
        // the update we already downloaded, no re-download needed.
        if (awaitingInstallPermission) {
            awaitingInstallPermission = false
            val file = pendingInstallFile
            if (file != null && canInstallPackages()) {
                pendingInstallFile = null
                handler.postDelayed({ launchInstaller(file) }, 400)
            } else if (file != null) {
                setUpdateStatus(
                    "Update downloaded, but Android still needs your OK to let " +
                        "Guard GX6 install it. Tap \u201cCheck for updates\u201d and try again " +
                        "when you're ready."
                )
                toast("Install not allowed yet, so the update was not installed.")
            }
        }
    }
    override fun onPause() { super.onPause(); polling = false; handler.removeCallbacksAndMessages(null) }
    override fun onDestroy() {
        downloadCancelled = true
        updateIo.shutdownNow()
        super.onDestroy()
    }

    private fun biometricUnlock() {
        try {
            val prompt = android.hardware.biometrics.BiometricPrompt.Builder(this)
                .setTitle("Guard GX6 locked")
                .setSubtitle("Fingerprint to open — shell & power actions inside")
                .setNegativeButton("Cancel", mainExecutor) { _, _ -> finish() }
                .build()
            prompt.authenticate(android.os.CancellationSignal(), mainExecutor,
                object : android.hardware.biometrics.BiometricPrompt.AuthenticationCallback() {
                    override fun onAuthenticationSucceeded(result: android.hardware.biometrics.BiometricPrompt.AuthenticationResult?) {
                        // An update found while locked prompts only now.
                        val release = pendingUpdatePrompt
                        pendingUpdatePrompt = null
                        if (release != null) handler.postDelayed({ showUpdatePrompt(release) }, 600)
                    }
                    override fun onAuthenticationError(code: Int, msg: CharSequence?) {
                        if (code != 13) toast("Unlock failed: $msg")  // 13 = negative button pressed
                    }
                })
        } catch (e: Exception) { toast("Biometric unavailable: ${e.message}") }
    }

    // ---------- shell ----------
    private fun buildShell() {
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(bg) }
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(6))
        }
        header.addView(EyeView())
        val titles = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(10), 0, 0, 0) }
        titles.addView(tv("GUARD GX6", 20f, fg, true).apply { letterSpacing = 0.12f; heading() })
        titles.addView(tv("by GeniusX6 (Adhip Pandey)", 12f, green, true).apply { letterSpacing = 0.08f })
        header.addView(titles)
        header.addView(Space(this), LinearLayout.LayoutParams(0, 1, 1f))
        header.addView(btn("↻ Refresh") { poll(once = true) }.apply { contentDescription = "Refresh now" })
        root.addView(header)
        statusLine = tv(if (server().isEmpty()) "Not connected yet" else server(), 13f, muted).apply {
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        statusLine.setPadding(dp(16), 0, dp(16), dp(8)); root.addView(statusLine)
        val scroll = ScrollView(this)
        content = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(16), dp(4), dp(16), dp(24)) }
        scroll.addView(content)
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))
        val tabs = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            background = GradientDrawable().apply { setColor(barBg); setStroke(dp(1), line) }
            setPadding(dp(8), dp(8), dp(8), dp(10)); elevation = dp(8).toFloat()
        }
        for ((id, label) in listOf("overview" to "Overview", "fleet" to "Fleet", "media" to "Media", "home" to "Home", "more" to "More")) {
            val selected = tab == id
            val b = TextView(this).apply {
                this.text = label; textSize = 13f; gravity = Gravity.CENTER
                minHeight = dp(48); setPadding(dp(2), dp(12), dp(2), dp(12))
                typeface = if (selected) Typeface.DEFAULT_BOLD else Typeface.DEFAULT
                setTextColor(if (selected) Color.WHITE else muted)
                contentDescription = "$label tab" + if (selected) ", selected" else ""
                isSelected = selected; isFocusable = true
                background = ripple(GradientDrawable().apply {
                    cornerRadius = dp(999).toFloat()
                    if (selected) setColor(accent)
                    else setColor(Color.TRANSPARENT)
                }, if (selected) Color.WHITE else green)
                setOnClickListener { if (tab != id) { tab = id; detail = null; animateNext = true; buildShell(); render() } }
            }
            tabs.addView(b, LinearLayout.LayoutParams(0, -2, 1f).apply { setMargins(dp(2), 0, dp(2), 0) })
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
                    state = s; offline = false; lastOkMs = System.currentTimeMillis()
                    val sm = s.optJSONObject("summary")
                    statusLine.text = "● Connected · ${server()} · health ${sm?.optInt("health", -1)}% · " +
                        SimpleDateFormat("h:mm:ss a", Locale.getDefault()).format(Date())
                    statusLine.setTextColor(green); render()
                }
            } catch (e: Exception) {
                runOnUiThread {
                    offline = true
                    statusLine.text = "● Offline — can't reach ${server()} · check Wi-Fi / Tailscale, then Refresh"
                    statusLine.setTextColor(danger)
                    if (state == null) renderError(e.message ?: "connection failed") else render()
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
        tipView("connect") { showConnect(firstRun) }?.let { content.addView(it) }
        content.addView(cardView {
            addView(tv(if (firstRun) "Welcome to Guard GX6 👁" else "Connect to your server", 20f, fg, true))
            addView(tv("One app for your whole Proxmox homelab: nodes, guests, media & VPN, " +
                "Home Assistant, discovery, backups and alerts.\n\n" +
                "1. Guard GX6 must be installed on your Proxmox (one command, below).\n" +
                "2. Enter its address — home Wi-Fi: http://<lxc-ip>:8123\n" +
                "   Away from home: your Tailscale address, e.g. http://100.x.x.x:8123\n" +
                "3. Tap Test & connect. That's it — no account, nothing leaves your network.", 14f, muted))
            val input = EditText(this@MainActivity).apply {
                hint = "http://<server-ip>:8123"; setText(server().ifEmpty { "http://" })
                setTextColor(fg); setHintTextColor(muted); inputType = InputType.TYPE_TEXT_VARIATION_URI
                contentDescription = "Guard GX6 server address"
                minHeight = dp(56); textSize = 16f; setPadding(dp(16), dp(12), dp(16), dp(12))
                background = GradientDrawable().apply { cornerRadius = dp(12).toFloat(); setColor(if (lightTheme) surface else bg); setStroke(dp(1), line) }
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
            addView(tv("No Guard GX6 yet? Run this ONE command as root on your Proxmox host:", 14f, fg, true))
            val cmd = "bash -c \"\$(curl -fsSL https://raw.githubusercontent.com/Geniusx6techtips/Watchtower/main/scripts/install.sh)\""
            addView(tv(cmd, 12f, green))
            addView(btn("📦 Full install guide — what & how") { showInstallGuide() })
            addView(btn("Copy install command") { copy(cmd); toast("Copied — paste it in your Proxmox shell (Datacenter → node → Shell)") })
            addView(tv("The installer creates its own LXC, asks for your Proxmox / Home Assistant tokens " +
                "(or skip and use the setup guide in the dashboard), and prints the address to enter above.", 13f, muted))
        })
        content.addView(section("App updates"))
        content.addView(updateCard())
    }


    // ---------- full install guide (what + how, inside the app) ----------
    private fun showInstallGuide() {
        content.removeAllViews()
        val cmd = "bash -c \"\$(curl -fsSL https://raw.githubusercontent.com/Geniusx6techtips/Watchtower/main/scripts/install.sh)\""
        content.addView(cardView {
            addView(tv("📦 Install Guard GX6 on Proxmox", 20f, fg, true))
            addView(tv("WHAT one command installs — everything necessary:\n" +
                "• Guard GX6 server (its own LXC, dashboard + this app's backend)\n" +
                "• service-manager agent LXC — system health, updates, failed units\n" +
                "• network-manager agent LXC — gateway/DNS/internet/VPN healing\n" +
                "• service-watcher agent LXC — checks every discovered service\n" +
                "• Proxmox API token — created automatically, you make nothing\n\n" +
                "HOW — 3 steps, about 5 minutes:\n" +
                "1. On a computer/phone browser open your Proxmox: https://<proxmox-ip>:8006 and log in as root.\n" +
                "2. Left side: Datacenter → your node → Shell. Paste the one command below and press Enter.\n" +
                "3. It asks only optional things (Home Assistant, media/VPN, PIN — Enter skips), shows a summary, you confirm once. It prints your Guard GX6 address at the end.\n\n" +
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
                "TROUBLE? App can't connect = check same Wi-Fi or Tailscale on, IP correct, port 8123, Guard GX6 LXC running in Proxmox.", 14f, muted))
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
        if (offline) content.addView(offlineBanner())
        if (detail != null) { renderDetail(s); return }
        tipView(tab) { render() }?.let { content.addView(it) }
        when (tab) {
            "overview" -> renderOverview(s)
            "proxmox" -> renderProxmox(s)
            "fleet" -> renderFleet(s)
            "media" -> renderMedia(s)
            "home" -> renderHome(s)
            else -> renderMore(s)
        }
        if (animateNext) {  // subtle fade + 8dp rise on navigation only
            animateNext = false
            if (!reduceMotion()) for (i in 0 until minOf(content.childCount, 8)) {
                val v = content.getChildAt(i)
                v.alpha = 0f; v.translationY = dp(8).toFloat()
                v.animate().alpha(1f).translationY(0f).setDuration(200).setStartDelay(i * 30L).start()
            }
        }
    }

    private fun renderLoading() {
        content.removeAllViews()
        content.addView(cardView {
            gravity = Gravity.CENTER_HORIZONTAL
            addView(EyeView(dp(64)))
            addView(ProgressBar(this@MainActivity).apply {
                isIndeterminate = true
                indeterminateTintList = ColorStateList.valueOf(green)
                contentDescription = "Loading your homelab"
                layoutParams = LinearLayout.LayoutParams(dp(36), dp(36)).apply { setMargins(0, dp(10), 0, dp(6)) }
            })
            addView(tv("Loading your homelab…", 17f, fg, true).apply { gravity = Gravity.CENTER; heading() })
            addView(tv("Contacting ${server()} — if this takes a while, check Wi-Fi or Tailscale.", 13f, muted)
                .apply { gravity = Gravity.CENTER })
        })
        // Skeleton cards so the layout does not jump when data lands.
        repeat(3) {
            content.addView(cardView {
                contentDescription = "Loading"
                listOf(0.55f, 0.85f, 0.4f).forEach { frac ->
                    addView(View(this@MainActivity).apply {
                        background = GradientDrawable().apply {
                            cornerRadius = dp(6).toFloat(); setColor(surface)
                        }
                        layoutParams = LinearLayout.LayoutParams(
                            (resources.displayMetrics.widthPixels * frac).toInt(), dp(14)
                        ).apply { setMargins(0, dp(5), 0, dp(5)) }
                    })
                }
            })
        }
    }
    private fun emptyCard(title: String, body: String, actionLabel: String? = null,
                          action: (() -> Unit)? = null) = cardView {
        gravity = Gravity.CENTER_HORIZONTAL
        addView(tv("◎", 28f, muted, true).apply {
            gravity = Gravity.CENTER; contentDescription = null
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        })
        addView(tv(title, 16f, fg, true).apply { gravity = Gravity.CENTER; heading() })
        addView(tv(body, 14f, muted).apply { gravity = Gravity.CENTER })
        if (actionLabel != null && action != null) addView(btn(actionLabel, primary = true) { action() })
    }
    private fun offlineBanner(): View = cardView {
        background = GradientDrawable().apply {
            cornerRadius = dp(16).toFloat(); setColor(card); setStroke(dp(1), amber)
        }
        val seen = if (lastOkMs > 0) "Last updated " +
            SimpleDateFormat("h:mm:ss a", Locale.getDefault()).format(Date(lastOkMs)) + ". " else ""
        addView(tv("⚠ Offline — showing last known data", 15f, fg, true))
        addView(tv(seen + "Guard GX6 can't reach ${server()} right now. " +
            "Check Wi-Fi (or Tailscale away from home), then tap Refresh. " +
            "Numbers below may be stale, not live.", 13f, muted))
        addView(btn("Retry now", primary = true) { poll(once = true) })
    }
    private fun renderError(msg: String) {
        content.removeAllViews()
        content.addView(cardView {
            addView(tv("⚠ Can't reach Guard GX6", 18f, danger, true).apply { heading() })
            addView(tv("$msg\n\nCheck: phone on home Wi-Fi (or Tailscale on), " +
                "server address right, Guard GX6 LXC running in Proxmox.", 14f, muted))
            addView(btn("Retry", primary = true) { poll(once = true) })
            addView(btn("Change server address") { showConnect() })
            addView(btn("📦 Proxmox install guide") { showInstallGuide() })
        })
        content.addView(section("App updates"))
        content.addView(updateCard())
    }

    private fun renderOverview(s: JSONObject) {
        val sm = s.optJSONObject("summary") ?: JSONObject()
        val health = sm.optInt("health", 0)
        val hColor = when (HealthLogic.band(health)) { "healthy" -> green; "warning" -> amber; else -> danger }
        // hero: health ring + key numbers, one glance
        content.addView(cardView {
            val row = LinearLayout(this@MainActivity).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
            row.addView(RingView(health, hColor))
            val col = LinearLayout(this@MainActivity).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(10), 0, 0, 0) }
            col.addView(tv("${sm.optInt("running")}/${sm.optInt("guests")} guests up", 18f, fg, true))
            col.addView(tv("${sm.optInt("nodes_online")}/${sm.optInt("nodes")} nodes online", 14f, muted))
            col.addView(tv("${sm.optInt("crit")} critical · ${sm.optInt("warn")} warnings", 14f, if (sm.optInt("crit") > 0) danger else muted))
            col.addView(tv("${sm.optInt("fixes_24h")} auto-fixes today · ${sm.optInt("lan")} LAN devices", 14f, muted))
            row.addView(col); addView(row)
            val btns = LinearLayout(this@MainActivity).apply { orientation = LinearLayout.HORIZONTAL }
            btns.addView(btn("Fix all connections", primary = true) { confirm("Fix all connections?", "Gluetun first, then the media apps.") { post("/media/fix-all", JSONObject(), "Fix-all started") } })
            btns.addView(btn("Scan now") { post("/discovery/rescan", JSONObject(), "Scan started") })
            addView(btns)
        })
        // tap-through stat tiles
        val vpn = s.optJSONObject("media")?.optJSONObject("vpn")
        val ha = s.optJSONObject("ha")
        content.addView(tileRow(
            statTile(if (vpn?.optBoolean("connected") == true) "VPN ✓" else "VPN ✗",
                vpn?.optJSONObject("exit")?.optString("city") ?: "media", if (vpn?.optBoolean("connected") == true) green else danger) { tab = "media"; buildShell(); render() },
            statTile(if (ha?.optBoolean("online") == true) "Home ✓" else "Home ✗",
                "${ha?.optInt("lights_on")} lights on", if (ha?.optBoolean("online") == true) green else danger) { tab = "home"; buildShell(); render() },
            statTile("${arr(s, "discovered").size}", "services found", fg) { tab = "more"; buildShell(); render() }
        ))
        // nodes visual — tap for deep dive
        content.addView(section("Nodes — tap to deep-dive"))
        if (arr(s, "nodes").isEmpty()) content.addView(emptyCard("No nodes yet", "Proxmox nodes appear here once Guard GX6 can reach them. Check the server setup in More.", "Open More") { tab = "more"; buildShell(); render() })
        arr(s, "nodes").forEach { n -> content.addView(nodeCard(n)) }
        // guests grid — tap tile for deep dive
        content.addView(section("Guests — tap to deep-dive"))
        val gs = guests(s).sortedWith(compareBy({ it.optString("status") != "running" }, { it.optInt("vmid") }))
        var i = 0
        while (i < gs.size) {
            val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            for (j in 0..1) {
                if (i + j < gs.size) row.addView(guestTile(gs[i + j]))
                else row.addView(Space(this), LinearLayout.LayoutParams(0, 1, 1f))
            }
            content.addView(row); i += 2
        }
        // alerts / events compact
        val crit = arr(s, "events").filter { it.optString("sev") == "crit" || it.optString("sev") == "warn" }.take(4)
        if (crit.isNotEmpty()) {
            content.addView(section("⚠ Needs attention"))
            crit.forEach { e -> content.addView(cardView {
                addView(tv("${if (e.optString("sev") == "crit") "🔴" else "🟠"} ${e.optString("title")}", 14f, fg, true))
                e.optString("detail").takeIf { it.isNotEmpty() }?.let { addView(tv(it, 13f, muted)) }
            }) }
        }
    }

    private fun nodeCard(n: JSONObject): View = cardView {
        val online = n.optBoolean("online")
        addView(tv("${if (online) "🟢" else "🔴"} ${n.optString("name")}  ${if (online) "" else "· OFFLINE"}", 17f, fg, true))
        if (online) {
            val cpu = (n.optDouble("cpu") * 100).toInt()
            val ramPct = if (n.optLong("maxmem") > 0) (n.optLong("mem") * 100 / n.optLong("maxmem")).toInt() else 0
            val disk = (n.optDouble("rootfs") * 100).toInt()
            addView(tv("CPU $cpu%  ·  RAM ${gb(n.optLong("mem"))}/${gb(n.optLong("maxmem"))} GB ($ramPct%)  ·  Disk $disk%  ·  Up ${uptime(n.optLong("uptime"))}", 13f, muted))
            addView(tv("CPU", 12f, muted)); addView(bar(cpu))
            addView(tv("RAM", 12f, muted)); addView(bar(ramPct))
            val hist = n.optJSONArray("cpu_hist")
            if (hist != null && hist.length() > 1) {
                addView(tv("CPU history", 12f, muted))
                addView(SparkView((0 until hist.length()).map { hist.optDouble(it).toFloat() }, danger))
            }
        } else addView(tv("Not answering — guests on this node are unreachable.", 13f, danger))
        contentDescription = "Node ${n.optString("name")}, ${if (online) "online" else "offline"}. Tap for detail"
        setOnClickListener { detail = "node:" + n.optString("name"); animateNext = true; render() }
    }

    private fun guestTile(g: JSONObject): View {
        val running = g.optString("status") == "running"
        val l = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(dp(12), dp(10), dp(12), dp(10))
            minimumHeight = dp(88); isFocusable = true
            background = ripple(GradientDrawable().apply {
                cornerRadius = dp(16).toFloat(); setColor(card)
                setStroke(dp(1), if (running) green else danger)
            }, if (running) green else danger)
            layoutParams = LinearLayout.LayoutParams(0, -2, 1f).apply { setMargins(dp(4), dp(4), dp(4), dp(4)) }
            contentDescription = "Guest ${g.optString("name")}, ${g.optString("status")}. Tap for detail"
            setOnClickListener { detail = "guest:" + g.optString("key"); animateNext = true; render() }
        }
        l.addView(tv("${if (running) "🟢" else "🔴"} ${g.optString("name")}", 15f, fg, true))
        l.addView(tv("${g.optString("type").uppercase()} ${g.optInt("vmid")} · ${g.optString("primary_ip")}", 12f, muted))
        l.addView(tv("CPU ${String.format("%.1f", g.optDouble("cpu_pct") * 100)}% · RAM ${gb(g.optLong("mem"))} GB" +
            (if (g.has("health") && !g.isNull("health")) " · ♥ ${g.optInt("health")}" else ""), 12f, muted))
        return l
    }

    // ---------- deep-dive pages ----------
    private fun renderDetail(s: JSONObject) {
        val d = detail ?: return
        content.addView(btn("← Back") { detail = null; render() })
        if (d.startsWith("node:")) {
            val n = arr(s, "nodes").find { it.optString("name") == d.removePrefix("node:") } ?: run { detail = null; render(); return }
            content.addView(nodeCard(n))
            content.addView(cardView {
                addView(tv("Node detail", 16f, fg, true))
                addView(tv("Host ${n.optString("host")} · ${n.optString("model")}\n${n.optString("pve")} · kernel ${n.optString("kernel")}\nLoad ${n.optJSONArray("load")} · ${n.optInt("maxcpu")} cores", 13f, muted))
                n.optString("url").takeIf { it.isNotEmpty() }?.let { u -> addView(btn("Open Proxmox") { open(u) }) }
            })
            content.addView(section("Storage on ${n.optString("name")}"))
            arr(s, "storage").filter { it.optString("node") == n.optString("name") }.forEach { st ->
                content.addView(cardView {
                    addView(tv(st.optString("name"), 15f, fg, true))
                    addView(tv("${gb(st.optLong("used"))} / ${gb(st.optLong("total"))} GB · ${(st.optDouble("pct") * 100).toInt()}% · ${st.optString("status")}", 13f, muted))
                    addView(bar((st.optDouble("pct") * 100).toInt()))
                })
            }
            content.addView(section("Guests on this node"))
            guests(s).filter { it.optString("node") == n.optString("name") }.forEach { content.addView(guestCard(it)) }
        } else {
            val g = guests(s).find { it.optString("key") == d.removePrefix("guest:") } ?: run { detail = null; render(); return }
            content.addView(guestCard(g))
            content.addView(cardView {
                addView(tv("Deep dive", 16f, fg, true))
                addView(tv("Node ${g.optString("node")} · ${g.optString("ostype")} · up ${uptime(g.optLong("uptime"))}\n" +
                    "Disk ${gb(g.optLong("disk"))}/${gb(g.optLong("maxdisk"))} GB · ${g.optInt("cores")} cores\n" +
                    "Network ↓${gb(g.optLong("netin"))} GB ↑${gb(g.optLong("netout"))} GB · ping ${String.format("%.0f", g.optDouble("rtt") * 1000)} ms\n" +
                    "Tags: ${g.optString("tags")}", 13f, muted))
                addView(tv("RAM", 12f, muted))
                addView(bar(if (g.optLong("maxmem") > 0) (g.optLong("mem") * 100 / g.optLong("maxmem")).toInt() else 0))
                addView(tv("Disk", 12f, muted))
                addView(bar(if (g.optLong("maxdisk") > 0) (g.optLong("disk") * 100 / g.optLong("maxdisk")).toInt() else 0))
            })
            content.addView(cardView {
                addView(tv("Proxmox power", 16f, fg, true))
                val row = LinearLayout(this@MainActivity).apply { orientation = LinearLayout.HORIZONTAL }
                val running = g.optString("status") == "running"
                fun act(label: String, action: String) = btn(label) {
                    confirm("$label ${g.optString("name")}?", "Sent to Proxmox node ${g.optString("node")}.") {
                        post("/proxmox/guest/action", JSONObject()
                            .put("node", g.optString("node")).put("type", g.optString("type"))
                            .put("vmid", g.optInt("vmid")).put("action", action)
                            .put("pin", prefs.getString("pin", "") ?: ""), "$label sent")
                    }
                }
                if (running) { row.addView(act("Reboot", "reboot")); row.addView(act("Shutdown", "shutdown")); row.addView(act("Stop", "stop")) }
                else row.addView(act("Start", "start"))
                addView(row)
                addView(btn("Take snapshot") {
                    val name = "app-" + java.text.SimpleDateFormat("yyyyMMdd-HHmm", java.util.Locale.US).format(java.util.Date())
                    confirm("Snapshot $name?", "On ${g.optString("name")} (${g.optInt("vmid")}).") {
                        post("/proxmox/snapshot", JSONObject()
                            .put("node", g.optString("node")).put("type", g.optString("type"))
                            .put("vmid", g.optInt("vmid")).put("name", name)
                            .put("pin", prefs.getString("pin", "") ?: ""), "Snapshot started")
                    }
                })
            })
            val svc = arr(s, "discovered").filter { it.optString("guest_key") == g.optString("key") || it.optString("guest") == g.optString("name") }
            if (svc.isNotEmpty()) {
                content.addView(section("Services on this guest"))
                svc.forEach { sv -> content.addView(cardView {
                    addView(tv("${sv.optString("name", sv.optString("title", "Service"))} · :${sv.optInt("port")}", 14f, fg, true))
                    sv.optString("url").takeIf { it.isNotEmpty() }?.let { u -> addView(btn("Open service") { open(u) }) }
                }) }
            }
            val ev = arr(s, "events").filter { it.optString("key") == g.optString("key") }.take(8)
            if (ev.isNotEmpty()) {
                content.addView(section("Recent events"))
                ev.forEach { e -> content.addView(cardView { addView(tv("${e.optString("title")} — ${e.optString("detail")}", 13f, muted)) }) }
            }
        }
    }


    // ---------- Proxmox tab: discs, storage, tasks, updates, shell ----------
    private fun renderProxmox(s: JSONObject) {
        val nodes = arr(s, "nodes").filter { it.optBoolean("online") }
        if (pveNode.isEmpty() && nodes.isNotEmpty()) pveNode = nodes[0].optString("name")
        content.addView(section("Proxmox node"))
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        nodes.forEach { n -> row.addView(btn(n.optString("name"), primary = n.optString("name") == pveNode) {
            pveNode = n.optString("name"); pveData = null; render(); loadPve()
        }) }
        content.addView(row)
        val d = pveData
        if (d == null) {
            content.addView(cardView { addView(tv("Loading discs, storage, tasks, updates…", 14f, muted)) })
            loadPve()
        } else if (d.has("error")) {
            content.addView(cardView { addView(tv("⚠ ${d.optString("error")}\nServer update needed: re-run the one-command installer on Proxmox, or re-deploy it.", 14f, amber)) })
        } else {
            val ver = d.optJSONObject("version")
            content.addView(cardView {
                addView(tv("🧡 $pveNode · Proxmox ${ver?.optString("version")} (${ver?.optString("release")})", 16f, fg, true))
                addView(tv("Shell: ${if (d.optBoolean("shell_ready")) "ready ✓" else "not set up yet"} · Updates waiting: ${arr(d, "updates").size}", 13f, muted))
            })
            content.addView(section("💾 Discs — tap SMART in shell for full health"))
            arr(d, "disks").forEach { disk ->
                val smart = disk.optJSONObject("smart")
                val health = smart?.optString("health", "") ?: ""
                content.addView(cardView {
                    addView(tv("${if (health == "PASSED" || health.isEmpty()) "🟢" else "🔴"} ${disk.optString("devpath")} · ${disk.optString("model")}", 15f, fg, true))
                    addView(tv("${gb(disk.optLong("size"))} GB · ${disk.optString("type")} · ${disk.optString("used")} · SMART: ${health.ifEmpty { "—" }} · wear ${disk.optString("wearout", "—")}", 13f, muted))
                })
            }
            content.addView(section("🗄 Storage"))
            arr(d, "storage").forEach { st ->
                val pct = if (st.optLong("total") > 0) (st.optLong("used") * 100 / st.optLong("total")).toInt() else 0
                content.addView(cardView {
                    addView(tv("${st.optString("storage")} · ${st.optString("type")} · ${if (st.optBoolean("active")) "active" else "inactive"}", 15f, fg, true))
                    addView(tv("${gb(st.optLong("used"))} / ${gb(st.optLong("total"))} GB ($pct%) · free ${gb(st.optLong("avail"))} GB · ${st.optString("content")}", 13f, muted))
                    addView(bar(pct))
                })
            }
            val upd = arr(d, "updates")
            if (upd.isNotEmpty()) {
                content.addView(section("⬆ Updates waiting (${upd.size})"))
                content.addView(cardView { addView(tv(upd.take(12).joinToString("\n") { "${it.optString("Package")} ${it.optString("OldVersion")} → ${it.optString("Version")}" }, 12f, muted)) })
            }
            content.addView(section("⚙ Services"))
            content.addView(cardView {
                addView(tv(arr(d, "services").joinToString("\n") {
                    "${if (it.optString("state") == "running") "🟢" else "🔴"} ${it.optString("name")} — ${it.optString("state")}"
                }.ifEmpty { "—" }, 13f, muted))
            })
            content.addView(section("🌐 Network"))
            content.addView(cardView {
                addView(tv(arr(d, "network").joinToString("\n") {
                    "${it.optString("iface")} · ${it.optString("type")} · ${it.optString("cidr", it.optString("address"))} ${if (it.optBoolean("active")) "✓" else ""}"
                }.ifEmpty { "—" }, 13f, muted))
            })
            content.addView(section("📜 Recent tasks"))
            arr(d, "tasks").take(10).forEach { t ->
                content.addView(cardView {
                    addView(tv("${t.optString("type")} ${t.optString("id")} — ${t.optString("status", "running")}", 13f, fg))
                    addView(tv("${t.optString("user")} · ${java.text.SimpleDateFormat("dd MMM HH:mm", java.util.Locale.US).format(java.util.Date(t.optLong("starttime") * 1000))}", 12f, muted))
                })
            }
        }

        // Backup centre
        content.addView(section("🛡 Backup centre"))
        val nowSec = System.currentTimeMillis() / 1000
        guests(s).sortedBy { it.optJSONObject("backup")?.optLong("last", 0) ?: 0 }.forEach { g ->
            val b = g.optJSONObject("backup")
            val last = b?.optLong("last", 0) ?: 0
            val ageDays = if (last > 0) (nowSec - last) / 86400 else -1
            content.addView(cardView {
                addView(tv("${if (ageDays in 0L..7L) "🟢" else "🟠"} ${g.optString("name")} — " +
                    (if (last > 0) "${ageDays}d ago · ${b?.optString("where")} · ${gb(b?.optLong("size") ?: 0)} GB · ${b?.optInt("count")} copy(ies)" else "no backup found"), 14f, fg))
                addView(btn("Back up now") {
                    confirm("Back up ${g.optString("name")} now?", "Snapshot backup to your backup storage.") {
                        post("/backup", JSONObject().put("key", g.optString("key")), "Backup started")
                    }
                })
            })
        }
        // Docker containers
        val containers = arr(s.optJSONObject("media") ?: JSONObject(), "containers")
        if (containers.isNotEmpty()) {
            content.addView(section("🐳 Docker containers"))
            containers.forEach { c ->
                content.addView(cardView {
                    addView(tv("${if (c.optString("state") == "running") "🟢" else "🔴"} ${c.optString("name")} · ${c.optString("image")}", 14f, fg, true))
                    addView(tv("${c.optString("state")} · restarts ${c.optInt("restarts")} · ${if (c.optBoolean("via_vpn")) "via VPN" else "direct"}", 12f, muted))
                    val row = LinearLayout(this@MainActivity).apply { orientation = LinearLayout.HORIZONTAL }
                    row.addView(btn("Restart") {
                        confirm("Restart ${c.optString("name")}?", "") {
                            post("/media/restart", JSONObject().put("name", c.optString("name")), "Restart sent")
                        }
                    })
                    row.addView(btn("Logs") { runShell("pct exec 100 -- docker logs --tail 60 ${c.optString("name")} 2>&1 | tail -60") })
                    addView(row)
                })
            }
        }
        // Logs + updates
        content.addView(section("📜 Logs & updates"))
        content.addView(cardView {
            val row = LinearLayout(this@MainActivity).apply { orientation = LinearLayout.HORIZONTAL }
            row.addView(btn("Node errors") { runShell("journalctl -p err -n 40 --no-pager") })
            row.addView(btn("Failed units") { runShell("systemctl --failed --no-pager") })
            addView(row)
            val row2 = LinearLayout(this@MainActivity).apply { orientation = LinearLayout.HORIZONTAL }
            row2.addView(btn("Check updates") { runShell("apt-get update -qq && apt list --upgradable 2>/dev/null | head -30") })
            row2.addView(btn("Install updates") {
                confirm("Install Proxmox updates?", "Runs in background on $pveNode. Check progress with the log button. A reboot may be needed after.") {
                    runShell("nohup sh -c 'apt-get update && DEBIAN_FRONTEND=noninteractive apt-get -y dist-upgrade' > /root/wt-upgrade.log 2>&1 & echo started")
                }
            })
            addView(row2)
            addView(btn("Update progress log") { runShell("tail -40 /root/wt-upgrade.log") })
        })
        // Shell — always visible
        content.addView(section("⌨ Shell on $pveNode (root)"))
        content.addView(cardView {
            val input = EditText(this@MainActivity).apply {
                hint = "Type a command, e.g. df -h"
                setTextColor(fg); setHintTextColor(muted); textSize = 15f
                background = GradientDrawable().apply { cornerRadius = dp(10).toFloat(); setColor(bg); setStroke(1, line) }
                setPadding(dp(12), dp(12), dp(12), dp(12))
            }
            addView(input)
            val quick = LinearLayout(this@MainActivity).apply { orientation = LinearLayout.HORIZONTAL }
            listOf("df -h", "lsblk", "pct list", "qm list").forEach { c ->
                quick.addView(btn(c) { input.setText(c); runShell(c) })
            }
            addView(quick)
            val quick2 = LinearLayout(this@MainActivity).apply { orientation = LinearLayout.HORIZONTAL }
            listOf("pvesm status", "free -h", "uptime", "pveversion").forEach { c ->
                quick2.addView(btn(c) { input.setText(c); runShell(c) })
            }
            addView(quick2)
            addView(btn("▶ Run command", primary = true) { runShell(input.text.toString()) })
            if (shellOut.isNotEmpty()) addView(tv(shellOut, 12f, fg).apply {
                typeface = Typeface.MONOSPACE
                background = GradientDrawable().apply { cornerRadius = dp(10).toFloat(); setColor(bg); setStroke(1, line) }
                setPadding(dp(12), dp(12), dp(12), dp(12))
            })
            addView(tv("Shell + power actions use your Guard GX6 PIN if set (More → Settings). Anyone on your LAN/Tailscale can reach this until a PIN is set.", 12f, amber))
        })
    }
    private fun loadPve() {
        if (pveNode.isEmpty()) return
        val node = pveNode
        Thread {
            try {
                val txt = http("GET", server() + "/wt/api/proxmox/node?node=" + java.net.URLEncoder.encode(node, "UTF-8"), null)
                val obj = JSONObject(txt)
                runOnUiThread { if (pveNode == node) { pveData = obj; if (tab == "proxmox" && detail == null) render() } }
            } catch (e: Exception) {
                runOnUiThread { pveData = JSONObject().put("error", e.message ?: "failed"); if (tab == "proxmox") render() }
            }
        }.start()
    }
    private fun runShell(cmd: String) {
        val c = cmd.trim(); if (c.isEmpty()) return
        shellOut = "$ $c\nRunning…"; render()
        Thread {
            try {
                val body = JSONObject().put("node", pveNode).put("cmd", c)
                    .put("pin", prefs.getString("pin", "") ?: "")
                val obj = JSONObject(http("POST", server() + "/wt/api/proxmox/shell", body))
                shellOut = "$ $c\n" + (obj.optString("output").ifEmpty { obj.optString("error", "(no output)") })
            } catch (e: Exception) { shellOut = "$ $c\n⚠ ${e.message}" }
            runOnUiThread { if (tab == "proxmox") render() }
        }.start()
    }

    private fun renderFleet(s: JSONObject) {
        content.addView(section("Guests — VMs & LXCs (${guests(s).size})"))
        if (guests(s).isEmpty()) content.addView(emptyCard("No guests found", "VMs and LXCs from your Proxmox nodes will be listed here."))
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
        contentDescription = "Guest ${g.optString("name")}, ${g.optString("status")}. Tap for detail"
        setOnClickListener { detail = "guest:" + g.optString("key"); animateNext = true; render() }
    }

    private fun renderMedia(s: JSONObject) {
        val m = s.optJSONObject("media") ?: JSONObject()
        val vpn = m.optJSONObject("vpn") ?: JSONObject()
        content.addView(cardView {
            addView(tv(if (vpn.optBoolean("connected")) "🛡 VPN connected" else "⚠ VPN NOT connected", 20f,
                if (vpn.optBoolean("connected")) green else danger, true))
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
        if (arr(m, "containers").isEmpty()) content.addView(emptyCard("No media containers", "Connect the media agent (dashboard → Insights → Setup) and your Docker containers will appear here."))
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
                if (ha.optBoolean("online")) green else danger, true))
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
        if (arr(s, "insights").isEmpty()) content.addView(emptyCard("All clear", "No insights right now — Guard GX6 will flag anything that needs attention here."))
        arr(s, "insights").forEach { i ->
            content.addView(cardView { addView(tv("${when (i.optString("sev")) { "crit" -> "🔴"; "warn" -> "🟠"; else -> "💡" }} ${i.optString("text")}", 14f, fg)) })
        }
        val disc = arr(s, "discovered")
        content.addView(section("Discovery (${disc.size} services)"))
        content.addView(btn("Scan now", primary = true) { post("/discovery/rescan", JSONObject(), "Scan started") })
        if (disc.isEmpty()) content.addView(emptyCard("Nothing discovered yet", "Tap Scan now and services on your guests will be found automatically.", "Scan now") { post("/discovery/rescan", JSONObject(), "Scan started") })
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
            addView(tv("Connection", 16f, fg, true).apply { heading() })
            addView(tv("Server: ${server()}", 14f, muted))
            addView(tv("Alerts: background check every ~15 min, notifies if health drops or a guest/VPN goes down. " +
                "Keep Tailscale on away from home so the app can reach your server.", 13f, muted))
            addView(btn("Change server address") { showConnect() })
            addView(btn("Open web dashboard") { open(server() + "/wt/") })
            addView(btn("📦 Proxmox install guide") { showInstallGuide() })
            val cmd = "bash -c \"\$(curl -fsSL https://raw.githubusercontent.com/Geniusx6techtips/Watchtower/main/scripts/install.sh)\""
            addView(btn("Copy Proxmox install command") { copy(cmd); toast("Copied") })
        })
        content.addView(cardView {
            addView(tv("Security", 16f, fg, true).apply { heading() })
            addView(tv("PIN is sent with protected actions (shell, power, VPN changes) " +
                "and stored only on this phone. Fingerprint lock guards the whole app.", 13f, muted))
            addView(btn("Set Media PIN") {
                val input = EditText(this@MainActivity).apply {
                    hint = "4–8 digit PIN"; minHeight = dp(56); textSize = 16f
                    contentDescription = "Media PIN"
                    inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD
                }
                AlertDialog.Builder(this@MainActivity).setTitle("Media PIN")
                    .setMessage("Sent with protected actions (VPN changes). Stored only on this phone.")
                    .setView(input)
                    .setPositiveButton("Save") { _, _ -> prefs.edit().putString("pin", input.text.toString()).apply(); toast("PIN saved on this phone") }
                    .setNegativeButton("Cancel", null).show()
            })
            addView(btn(if (prefs.getBoolean("biometric_lock", false)) "🔓 Turn fingerprint lock OFF" else "🔒 Turn fingerprint lock ON") {
                prefs.edit().putBoolean("biometric_lock", !prefs.getBoolean("biometric_lock", false)).apply(); render()
            })
        })
        content.addView(cardView {
            addView(tv("Appearance & tips", 16f, fg, true).apply { heading() })
            val mode = ThemeLogic.normalise(prefs.getString("theme_mode", ThemeLogic.DARK))
            addView(tv("Theme: ${ThemeLogic.label(mode)}" +
                if (mode == ThemeLogic.SYSTEM) " (following your phone)" else "", 14f, muted))
            addView(btn("Theme: ${ThemeLogic.label(mode)} — tap for ${ThemeLogic.label(ThemeLogic.next(mode))}") {
                prefs.edit().putString("theme_mode", ThemeLogic.next(mode)).apply()
                applyTheme(); buildShell(); render()
                toast("Theme: ${ThemeLogic.label(ThemeLogic.next(mode))}")
            })
            addView(btn("Show tips again") {
                prefs.edit().remove("tips_done").apply()
                tipsHiddenThisSession.clear(); toast("Tips will show again"); render()
            })
            addView(tv("Home-screen widget: long-press home screen → Widgets → Guard GX6 (health %, guests, VPN).", 12f, muted))
        })
        content.addView(section("About"))
        content.addView(cardView {
            addView(tv("Guard GX6 ${currentVersion()}", 16f, fg, true).apply { heading() })
            addView(tv("Created by GeniusX6 (Adhip Pandey). Free and unlimited.\n" +
                "Talks only to your own Guard GX6 server — no account, no cloud, no tracking.", 13f, muted))
            addView(btn("What's new / Changelog") { showChangelog() })
            addView(btn("Open-source licences") { showLicences() })
        })
        content.addView(section("App updates"))
        content.addView(updateCard())
    }


    // ---------- in-app updater (v2.4.0) ----------
    // Same design as GX6 Find: background check on launch (throttled,
    // silent unless newer), manual check in Settings, prompt with
    // version + changelog summary, in-app download with progress,
    // then Android's installer. Updates this Android app only; the
    // Guard GX6 server/backend is updated separately.

    private fun currentVersion(): String = try {
        @Suppress("DEPRECATION")
        packageManager.getPackageInfo(packageName, 0).versionName
            ?.takeIf { it.isNotBlank() } ?: FALLBACK_VERSION
    } catch (e: Exception) {
        FALLBACK_VERSION
    }

    private fun setUpdateStatus(text: String) {
        updateStatusText = text
        updateStatusView?.apply {
            this.text = text
            visibility = if (text.isBlank()) View.GONE else View.VISIBLE
        }
    }

    /** Settings / connect-screen card: current version, manual check,
     *  What's new. Rebuilt on every render (incl. the 10s poll), so
     *  status text and busy state are kept in fields, not the views. */
    private fun updateCard(): View = cardView {
        addView(tv("Guard GX6 ${currentVersion()}", 16f, fg, true))
        addView(tv("Guard GX6 checks GitHub for a newer Android app in the " +
            "background (at most once every 6 hours) and only speaks up when one " +
            "is found. Updates download inside the app; Android then asks you to " +
            "tap Install once — sideloaded apps can't install silently, and " +
            "that's a good thing. This updates the app only; your Guard GX6 " +
            "server/backend is updated separately.", 13f, muted))
        val status = tv(updateStatusText, 14f, fg).apply {
            setPadding(0, dp(8), 0, dp(3))
            visibility = if (updateStatusText.isBlank()) View.GONE else View.VISIBLE
        }
        updateStatusView = status
        addView(status)
        val check = btn("Check for updates", primary = true) { manualUpdateCheck() }
        check.isEnabled = !updateBusy
        updateCheckButton = check
        addView(check)
    }

    private fun showLicences() {
        if (isFinishing || isDestroyed) return
        val scroll = ScrollView(this)
        scroll.addView(tv(
            "Guard GX6 by GeniusX6 (Adhip Pandey) is free and unlimited, " +
            "licensed under the MIT licence.\n\n" +
            "This app bundles the Kotlin standard library, Copyright (c) " +
            "2010-2026 JetBrains s.r.o. and Kotlin Programming Language " +
            "contributors, licensed under the Apache License, Version 2.0 " +
            "(https://www.apache.org/licenses/LICENSE-2.0). The full licence " +
            "text is in THIRD-PARTY-LICENSES.md in the source repository.\n\n" +
            "Guard GX6 is an independent, unofficial app. It is not " +
            "containrrr/watchtower (the Docker image updater), not 1Password " +
            "Watchtower, or any other product named Watchtower, and is not " +
            "affiliated with them, or with Apple, Google, Samsung, or the " +
            "Home Assistant project. All product and company names are " +
            "trademarks of their respective owners.",
            14f, fg).apply { setPadding(dp(22), dp(10), dp(22), dp(6)) })
        AlertDialog.Builder(this)
            .setTitle("Open-source licences")
            .setView(scroll)
            .setPositiveButton("Close", null)
            .show()
    }

    private fun showChangelog() {
        if (isFinishing || isDestroyed) return
        val scroll = ScrollView(this)
        scroll.addView(tv(Changelog.TEXT, 14f, fg).apply {
            setPadding(dp(22), dp(10), dp(22), dp(6))
        })
        AlertDialog.Builder(this)
            .setTitle("What's new — Guard GX6 ${currentVersion()}")
            .setView(scroll)
            .setPositiveButton("Close", null)
            .show()
    }

    // Background check on launch: throttled to once per 6 hours,
    // completely silent unless a newer version is found. Starts after
    // the UI is up and runs on its own thread, so it never delays or
    // blocks the dashboard, shell or power actions.
    private fun backgroundUpdateCheck() {
        if (updateBusy || updateDialogShowing) return
        val now = System.currentTimeMillis()
        if (now - prefs.getLong("last_update_check_ms", 0L) < UPDATE_CHECK_INTERVAL_MS) return
        updateBusy = true
        updateIo.execute {
            val result = Updater.checkLatest(currentVersion())
            handler.post {
                updateBusy = false
                if (isFinishing || isDestroyed) return@post
                when (result) {
                    is UpdateCheck.Ok -> {
                        prefs.edit().putLong("last_update_check_ms", System.currentTimeMillis()).apply()
                        val release = result.release
                        if (UpdateLogic.isNewer(release.version, currentVersion()) &&
                            release.apk != null &&
                            release.version != prefs.getString("dismissed_update_version", "")
                        ) {
                            // Don't fight the fingerprint lock: hold the
                            // prompt until unlock succeeds.
                            if (prefs.getBoolean("biometric_lock", false)) pendingUpdatePrompt = release
                            else showUpdatePrompt(release)
                        }
                    }
                    is UpdateCheck.Err -> {
                        // Silent in the background. Rate-limiting still
                        // stamps the throttle so we back off properly.
                        if (result.rateLimited) {
                            prefs.edit().putLong("last_update_check_ms", System.currentTimeMillis()).apply()
                        }
                    }
                }
            }
        }
    }

    // Manual check: bypasses the 6-hour throttle and the "Later"
    // dismissal, and always reports a result.
    private fun manualUpdateCheck() {
        if (updateBusy) return
        updateBusy = true
        updateCheckButton?.isEnabled = false
        setUpdateStatus("Checking for updates…")
        updateIo.execute {
            val result = Updater.checkLatest(currentVersion())
            handler.post {
                updateBusy = false
                updateCheckButton?.isEnabled = true
                if (isFinishing || isDestroyed) return@post
                when (result) {
                    is UpdateCheck.Ok -> {
                        prefs.edit().putLong("last_update_check_ms", System.currentTimeMillis()).apply()
                        val release = result.release
                        when {
                            !UpdateLogic.isNewer(release.version, currentVersion()) ->
                                setUpdateStatus(
                                    "You're up to date — Guard GX6 ${currentVersion()} " +
                                        "is the latest version."
                                )
                            release.apk == null -> setUpdateStatus(
                                "Guard GX6 ${release.version} is out, but no Android APK " +
                                    "was attached to the release yet. Try again later, or " +
                                    "download it from GitHub Releases."
                            )
                            else -> {
                                setUpdateStatus(
                                    "Update available: Guard GX6 ${release.version} " +
                                        "(you have ${currentVersion()})."
                                )
                                showUpdatePrompt(release)
                            }
                        }
                    }
                    is UpdateCheck.Err -> {
                        if (result.rateLimited) {
                            prefs.edit().putLong("last_update_check_ms", System.currentTimeMillis()).apply()
                        }
                        setUpdateStatus(result.message)
                    }
                }
            }
        }
    }

    private fun showUpdatePrompt(release: ReleaseInfo) {
        if (isFinishing || isDestroyed || updateDialogShowing || updateBusy) return
        val notes = UpdateLogic.notesSummary(release.notes)
        val message = buildString {
            append("You have Guard GX6 ${currentVersion()}. ")
            append("Version ${release.version} is available.")
            if (notes.isNotBlank()) append("\n\n").append(notes)
            append(
                "\n\nThe update downloads inside the app, then Android asks " +
                    "you to tap Install once — sideloaded apps can't install " +
                    "silently. Your server address, PIN and settings are kept."
            )
        }
        updateDialogShowing = true
        AlertDialog.Builder(this)
            .setTitle("Update available — Guard GX6 ${release.version}")
            .setMessage(message)
            .setPositiveButton("Download & install") { _, _ -> downloadAndInstall(release) }
            .setNegativeButton("Later") { _, _ ->
                prefs.edit().putString("dismissed_update_version", release.version).apply()
                setUpdateStatus(
                    "Guard GX6 ${release.version} is available whenever you're " +
                        "ready — tap “Check for updates” to get it."
                )
            }
            .setOnDismissListener { updateDialogShowing = false }
            .show()
    }

    private fun downloadAndInstall(release: ReleaseInfo) {
        val asset = release.apk ?: return
        if (updateBusy) return
        updateBusy = true
        downloadCancelled = false
        updateCheckButton?.isEnabled = false

        val bar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100
            progress = 0
            progressTintList = ColorStateList.valueOf(green)
            layoutParams = LinearLayout.LayoutParams(-1, dp(8))
        }
        val pctLabel = tv("Starting download…", 14f, muted).apply {
            setPadding(0, dp(10), 0, dp(3))
        }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(24), dp(16), dp(24), dp(4))
            addView(bar)
            addView(pctLabel)
        }
        val dialog = AlertDialog.Builder(this)
            .setTitle("Downloading Guard GX6 ${release.version}")
            .setView(box)
            .setCancelable(false)
            .setNegativeButton("Cancel") { _, _ -> downloadCancelled = true }
            .create()
        dialog.show()
        setUpdateStatus("Downloading Guard GX6 ${release.version}…")

        // Basename only, whatever the release asset is called.
        val safeName = asset.name.substringAfterLast('/').substringAfterLast('\\')
            .ifBlank { "watchtower-v${release.version}-release.apk" }
        val dest = File(File(cacheDir, "updates"), safeName)
        updateIo.execute {
            val file = Updater.downloadApk(
                asset, dest,
                isCancelled = { downloadCancelled },
                onProgress = { pct ->
                    handler.post {
                        if (pct < 0) {
                            bar.isIndeterminate = true
                            pctLabel.text = "Downloading…"
                        } else {
                            bar.isIndeterminate = false
                            bar.progress = pct
                            pctLabel.text = "Downloading… $pct%"
                        }
                    }
                }
            )
            handler.post {
                try { dialog.dismiss() } catch (e: Exception) { }
                updateBusy = false
                updateCheckButton?.isEnabled = true
                if (isFinishing || isDestroyed) return@post
                when {
                    downloadCancelled -> setUpdateStatus(
                        "Download cancelled. You're still on Guard GX6 " +
                            "${currentVersion()} — tap “Check for updates” any " +
                            "time to try again."
                    )
                    file == null -> {
                        setUpdateStatus(
                            "The update download didn't finish. Check your " +
                                "internet connection and tap “Check for updates” " +
                                "to try again."
                        )
                        toast("Update download failed. Nothing was installed.")
                    }
                    canInstallPackages() -> {
                        setUpdateStatus(
                            "Downloaded Guard GX6 ${release.version}. Android's " +
                                "installer is open — tap Install to finish updating."
                        )
                        launchInstaller(file)
                    }
                    else -> {
                        // Downloaded already, so after the user allows
                        // installs in Settings we resume straight to the
                        // installer — no second download.
                        pendingInstallFile = file
                        setUpdateStatus(
                            "Downloaded Guard GX6 ${release.version}. Android " +
                                "needs your OK before Guard GX6 can install it."
                        )
                        showInstallPermissionDialog(release)
                    }
                }
            }
        }
    }

    private fun canInstallPackages(): Boolean =
        if (android.os.Build.VERSION.SDK_INT >= 26) packageManager.canRequestPackageInstalls()
        else true

    private fun showInstallPermissionDialog(release: ReleaseInfo) {
        if (isFinishing || isDestroyed) return
        AlertDialog.Builder(this)
            .setTitle("One Android OK needed")
            .setMessage(
                "Guard GX6 ${release.version} is downloaded and ready. Android " +
                    "doesn't let apps installed outside Google Play update " +
                    "themselves until you allow it once:\n\n" +
                    "On the next screen, turn on “Allow from this source” for " +
                    "Guard GX6, then come back — the install will continue " +
                    "where it left off. You can turn it off again any time in " +
                    "Android Settings."
            )
            .setPositiveButton("Open Settings") { _, _ ->
                awaitingInstallPermission = true
                try {
                    startActivity(
                        Intent(
                            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:$packageName")
                        )
                    )
                } catch (e: Exception) {
                    awaitingInstallPermission = false
                    setUpdateStatus(
                        "Couldn't open Android Settings from here. Open " +
                            "Settings → Apps → Guard GX6 → Install unknown apps, " +
                            "allow it, then tap “Check for updates” again."
                    )
                }
            }
            .setNegativeButton("Not now") { _, _ ->
                setUpdateStatus(
                    "Guard GX6 ${release.version} is downloaded but not " +
                        "installed. Tap “Check for updates” when you're ready."
                )
            }
            .show()
    }

    private fun launchInstaller(file: File) {
        try {
            val uri = ApkProvider.uriFor(file)
            val intent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                // Belt and braces for installers that read the grant
                // from ClipData instead of the intent flag.
                clipData = ClipData.newRawUri("Guard GX6 update", uri)
            }
            startActivity(intent)
        } catch (e: Exception) {
            setUpdateStatus(
                "Couldn't open Android's installer. You can download the " +
                    "update yourself from GitHub Releases instead."
            )
            toast("Couldn't open Android's installer.")
        }
    }

    private companion object {
        // Keep in step with versionName in android/build-apk.sh and
        // android/app/build.gradle.kts (only used if PackageManager fails).
        const val FALLBACK_VERSION = "2.5.0"
        const val UPDATE_CHECK_INTERVAL_MS = 6L * 60 * 60 * 1000 // 6 hours
    }

    // ---------- visual widgets: GX eye logo, health ring, CPU sparkline ----------
    /** Guard GX6 eye logo: white eye, GX-red iris, black pupil, green glint. */
    inner class EyeView(private val size: Int = dp(44)) : View(this@MainActivity) {
        init { contentDescription = "Guard GX6 eye logo" }
        override fun onMeasure(w: Int, h: Int) = setMeasuredDimension(size, size)
        override fun onDraw(c: Canvas) {
            val w = width.toFloat(); val h = height.toFloat()
            val eye = android.graphics.Path().apply {
                moveTo(w * 0.04f, h * 0.5f)
                cubicTo(w * 0.28f, h * 0.12f, w * 0.72f, h * 0.12f, w * 0.96f, h * 0.5f)
                cubicTo(w * 0.72f, h * 0.88f, w * 0.28f, h * 0.88f, w * 0.04f, h * 0.5f)
                close()
            }
            c.drawPath(eye, Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE })
            c.drawCircle(w / 2, h / 2, w * 0.21f, Paint(Paint.ANTI_ALIAS_FLAG).apply { color = accent })
            c.drawCircle(w / 2, h / 2, w * 0.105f, Paint(Paint.ANTI_ALIAS_FLAG).apply { color = bg })
            c.drawCircle(w * 0.56f, h * 0.42f, w * 0.035f, Paint(Paint.ANTI_ALIAS_FLAG).apply { color = green })
        }
    }
    inner class RingView(val pct: Int, val color: Int) : View(this@MainActivity) {
        init { contentDescription = "Health $pct percent" }
        override fun onMeasure(w: Int, h: Int) { val sz = dp(150); setMeasuredDimension(sz, sz) }
        override fun onDraw(c: Canvas) {
            val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeWidth = dp(14).toFloat(); strokeCap = Paint.Cap.ROUND }
            val rect = RectF(dp(12).toFloat(), dp(12).toFloat(), width - dp(12).toFloat(), height - dp(12).toFloat())
            paint.color = line; c.drawArc(rect, 0f, 360f, false, paint)
            paint.color = color; c.drawArc(rect, -90f, pct * 3.6f, false, paint)
            val tp = Paint(Paint.ANTI_ALIAS_FLAG).apply { this.color = fg; textSize = dp(36).toFloat(); typeface = Typeface.DEFAULT_BOLD; textAlign = Paint.Align.CENTER }
            c.drawText("$pct%", width / 2f, height / 2f + dp(6), tp)
            tp.textSize = dp(12).toFloat(); tp.color = muted; tp.typeface = Typeface.DEFAULT
            c.drawText("HEALTH", width / 2f, height / 2f + dp(26), tp)
        }
    }
    inner class SparkView(val data: List<Float>, val color: Int) : View(this@MainActivity) {
        override fun onMeasure(w: Int, h: Int) { setMeasuredDimension(MeasureSpec.getSize(w), dp(44)) }
        override fun onDraw(c: Canvas) {
            if (data.size < 2) return
            val max = maxOf(data.max(), 0.05f)
            val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { this.color = color; style = Paint.Style.STROKE; strokeWidth = dp(2).toFloat() }
            val path = android.graphics.Path()
            data.forEachIndexed { i, v ->
                val x = i * width.toFloat() / (data.size - 1)
                val y = height - (v / max) * (height - dp(6)) - dp(3)
                if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
            }
            val fill = android.graphics.Path(path).apply {
                lineTo(width.toFloat(), height.toFloat()); lineTo(0f, height.toFloat()); close()
            }
            c.drawPath(fill, Paint(Paint.ANTI_ALIAS_FLAG).apply {
                this.color = color; alpha = 36; style = Paint.Style.FILL
            })
            paint.strokeCap = Paint.Cap.ROUND; paint.strokeJoin = Paint.Join.ROUND
            c.drawPath(path, paint)
        }
    }
    private fun statTile(big: String, small: String, color: Int, onTap: () -> Unit): View {
        val l = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER
            setPadding(dp(8), dp(12), dp(8), dp(12))
            minimumHeight = dp(76); isFocusable = true
            contentDescription = "$big, $small. Tap to open"
            background = ripple(GradientDrawable().apply { cornerRadius = dp(16).toFloat(); setColor(card); setStroke(dp(1), line) }, green)
            layoutParams = LinearLayout.LayoutParams(0, -2, 1f).apply { setMargins(dp(4), dp(4), dp(4), dp(4)) }
            setOnClickListener { onTap() }
        }
        l.addView(tv(big, 20f, color, true).apply { gravity = Gravity.CENTER })
        l.addView(tv(small, 12f, muted).apply { gravity = Gravity.CENTER })
        return l
    }
    private fun tileRow(vararg tiles: View): View {
        val r = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        tiles.forEach { r.addView(it) }; return r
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
    private fun TextView.heading(): TextView = apply {
        if (android.os.Build.VERSION.SDK_INT >= 28) isAccessibilityHeading = true
    }
    private fun tv(t: String, size: Float, color: Int, bold: Boolean = false) = TextView(this).apply {
        text = t; textSize = maxOf(size, 12f); setTextColor(color); setPadding(0, dp(3), 0, dp(3))
        setLineSpacing(0f, 1.25f)
        if (bold) typeface = Typeface.DEFAULT_BOLD
    }
    private fun ripple(base: GradientDrawable, tint: Int): RippleDrawable {
        val mask = GradientDrawable().apply { cornerRadius = dp(14).toFloat(); setColor(Color.WHITE) }
        return RippleDrawable(ColorStateList.valueOf(Color.argb(70, Color.red(tint), Color.green(tint), Color.blue(tint))), base, mask)
    }
    private fun btn(label: String, primary: Boolean = false, onClick: () -> Unit) = Button(this).apply {
        text = label; isAllCaps = false; textSize = 15f
        typeface = Typeface.DEFAULT_BOLD
        // GX: 52dp primary, 48dp minimum for everything else.
        minHeight = dp(if (primary) 52 else 48); minimumHeight = dp(if (primary) 52 else 48)
        minWidth = dp(48); minimumWidth = dp(48)
        setPadding(dp(16), dp(10), dp(16), dp(10))
        contentDescription = label
        setTextColor(if (primary) Color.WHITE else fg)
        elevation = 0f
        background = ripple(GradientDrawable().apply {
            cornerRadius = dp(12).toFloat()
            if (primary) setColor(accent)
            else { setColor(surface); setStroke(dp(1), line) }
        }, if (primary) Color.WHITE else green)
        val lp = LinearLayout.LayoutParams(-2, -2); lp.setMargins(0, dp(6), dp(8), dp(2)); layoutParams = lp
        setOnClickListener { onClick() }
    }
    private fun bar(pct: Int): View {
        val outer = FrameLayout(this).apply {
            contentDescription = "$pct percent used"
            background = GradientDrawable().apply { cornerRadius = dp(999).toFloat(); setColor(surface) }
            layoutParams = LinearLayout.LayoutParams(-1, dp(6)).apply { setMargins(0, dp(6), 0, dp(6)) }
        }
        outer.addView(View(this).apply {
            background = GradientDrawable().apply {
                cornerRadius = dp(999).toFloat()
                setColor(if (pct >= 90) danger else if (pct >= 75) amber else green)
            }
            layoutParams = FrameLayout.LayoutParams((resources.displayMetrics.widthPixels * 0.82 * pct.coerceIn(0, 100) / 100).toInt(), -1)
        })
        return outer
    }
    private fun section(t: String) = tv(t.uppercase(), 13f, muted, true).apply {
        letterSpacing = 0.08f; setPadding(dp(2), dp(24), 0, dp(8)); heading()
    }
    private fun cardView(build: LinearLayout.() -> Unit): View {
        val l = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(dp(16), dp(16), dp(16), dp(16))
            elevation = if (lightTheme) dp(2).toFloat() else 0f
            background = GradientDrawable().apply {
                cornerRadius = dp(16).toFloat(); setColor(card); setStroke(dp(1), line)
            }
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply { setMargins(0, dp(6), 0, dp(6)) }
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
