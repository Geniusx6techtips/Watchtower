// Guard GX6 — pure UI-polish logic (v2.5.0): one-time tips and
// theme choice. No Android imports, so it is unit-testable on a
// plain JVM (see UpdateLogicTest.kt).
// Copyright (c) 2026 GeniusX6 (Adhip Pandey) — free, unlimited.
package com.geniusx6.watchtower

/** A short, one-time hint shown once per screen. */
data class GxTip(val id: String, val title: String, val body: String)

object Tips {
    /** One tip per main screen, in plain English. */
    val ALL: List<GxTip> = listOf(
        GxTip(
            "connect", "Tip: connecting",
            "Home Wi-Fi uses your server's LAN address; away from home, " +
                "turn Tailscale on and use the 100.x address. Nothing " +
                "leaves your own network."
        ),
        GxTip(
            "overview", "Tip: Overview",
            "The ring is your homelab health. Tap any node or guest " +
                "tile for a deep dive, and \"Fix all connections\" heals " +
                "the VPN and media apps in the right order."
        ),
        GxTip(
            "fleet", "Tip: Fleet",
            "Every VM and LXC lives here. Tap a guest for power " +
                "actions and snapshots, or back it up straight from " +
                "its card."
        ),
        GxTip(
            "media", "Tip: Media & VPN",
            "Green means the VPN is up and leak-free. If it ever " +
                "drops, \"Fix all connections\" restarts Gluetun first, " +
                "then the media apps."
        ),
        GxTip(
            "home", "Tip: Home",
            "Quick controls toggle your Home Assistant lights and " +
                "switches. Tap \"Open Home Assistant\" for the full " +
                "dashboard."
        ),
        GxTip(
            "more", "Tip: More",
            "Discovery finds new services automatically. Settings " +
                "holds your server, PIN, fingerprint lock, appearance " +
                "and app updates."
        )
    )

    fun forScreen(id: String): GxTip? = ALL.firstOrNull { it.id == id }

    /**
     * A tip shows until the user taps "Got it" (persisted forever).
     * "Show next time" hides it only for this session, so it comes
     * back on the next launch — never in the same session.
     */
    fun shouldShow(id: String, doneForever: Set<String>, hiddenThisSession: Set<String>): Boolean =
        forScreen(id) != null && id !in doneForever && id !in hiddenThisSession
}

object ThemeLogic {
    const val DARK = "dark"
    const val LIGHT = "light"
    const val SYSTEM = "system"

    /** GX is dark-first: unknown/blank choices fall back to dark. */
    fun normalise(mode: String?): String = when (mode) {
        LIGHT -> LIGHT
        SYSTEM -> SYSTEM
        else -> DARK
    }

    /** True when the light palette should be used. */
    fun isLight(mode: String?, systemInDarkMode: Boolean): Boolean =
        when (normalise(mode)) {
            LIGHT -> true
            SYSTEM -> !systemInDarkMode
            else -> false
        }

    /** Next choice when the user taps the appearance button. */
    fun next(mode: String?): String = when (normalise(mode)) {
        DARK -> LIGHT
        LIGHT -> SYSTEM
        else -> DARK
    }

    fun label(mode: String?): String = when (normalise(mode)) {
        LIGHT -> "Light"
        SYSTEM -> "System"
        else -> "Dark"
    }
}

object HealthLogic {
    /** GX health bands: green >= 85, warning 60-84, danger < 60. */
    fun band(pct: Int): String = when {
        pct >= 85 -> "healthy"
        pct >= 60 -> "warning"
        else -> "danger"
    }
}
