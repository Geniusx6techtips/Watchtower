// GX6 Sentinel — bundled changelog shown in-app (More → Settings →
// What's new / Changelog). Keep this in step with CHANGELOG.md at
// the repo root when releasing (see RELEASING.md). The update prompt
// itself shows the GitHub release notes; this is the offline copy.
// Copyright (c) 2026 GeniusX6 (Adhip Pandey) — free, unlimited.
package com.geniusx6.watchtower

object Changelog {
    const val TEXT = """2.4.0 — 29 Dec 2026

New name and icon, same app: WatchTower is now GX6 Sentinel, part of
the GX6 family by GeniusX6 (Adhip Pandey). Your settings and data stay,
and updates keep working as before.

In-app updater. GX6 Sentinel now keeps its Android app up to date
from GitHub Releases — the same way as every GX6 app.

• Background check on launch, at most once every 6 hours, after
  the dashboard is already up. It never blocks the dashboard,
  shell or power actions, and stays silent unless a newer version
  is found. Tapping "Later" stops that version prompting again.
• More → Settings → App updates shows your current version, a
  "Check for updates" button, and this What's new / Changelog.
• An update prompt shows the new version and a short summary of
  the release notes. "Download & install" downloads the APK inside
  the app with progress, checks the download size, then hands it
  to Android's installer. Android asks you to tap Install once —
  sideloaded apps can't install silently, and that's a good thing.
  The first time, Android may ask you to allow GX6 Sentinel to
  install apps; allow it once and the install continues where it
  left off.
• This updates the Android app only. Your GX6 Sentinel
  server/backend on Proxmox is updated separately, exactly as
  before — nothing about it changes.
• Everything from 2.3.0 unchanged: Overview, Fleet, Media & VPN,
  Home, More (Discovery/Insights/Settings), shell and power
  actions, background alerts and the home-screen widget.

2.3.0 — 26 Dec 2026

• GX design system (red/green/black), unique eye icon, polished
  UI across the app.
• Release-signed APK (watchtower-v2.3.0-release.apk). If you were
  on an old debug-signed build, uninstall it once, then install
  the release build; later release builds upgrade in place."""
}
