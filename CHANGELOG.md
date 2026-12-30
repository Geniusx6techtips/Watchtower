# Changelog — Guard GX6 Android app

Created by GeniusX6 (Adhip Pandey). Free and unlimited.

This changelog covers the **Android app** (`android/`). The Guard
GX6 server/backend (dashboard, agents, installer) is versioned and
deployed separately — an Android app update never changes your
server, and a server update never changes the app. See
[`RELEASING.md`](RELEASING.md) for how Android releases are published.

## 2.5.0 — 30 Dec 2026

Same app, new name: **Guard GX6** (formerly GX6 Sentinel) — same
features, settings and icon, tidier everywhere. Professional polish
release; your server address, PIN and settings are kept and updates
keep working as before.

- GX design system applied consistently: top/bottom bars, cards,
  buttons, type scale and spacing now match every GX6 app
  (GX black, GX red primary, GX green healthy).
- Light, dark and system themes (More → Settings → Appearance).
  Dark stays the default.
- One-time tips on each screen: tap "Got it" to dismiss for good,
  or "Show next time" to see it again next launch. Bring them back
  any time with "Show tips again".
- Clearer states: skeleton loading, friendly empty screens with a
  next step, plain-English errors, and an offline banner that says
  when data was last updated instead of dressing stale numbers as live.
- Accessibility: 48dp minimum touch targets (52dp primary buttons),
  headings and labels for screen readers, AA contrast, and subtle
  animations that respect reduce-motion.
- Settings tidied into Connection / Security / Appearance & tips,
  with a clear About section (version, What's new, licences).
- The web dashboard gets the same polish: GX tokens, light/dark/
  system theme, one-time tips, offline banner, 48px targets.
- Nothing else changed: Overview, Fleet, Media & VPN, Home, More,
  shell and power actions, fingerprint lock, background alerts,
  widget and the in-app updater (same
  watchtower-vX.Y.Z-release.apk asset) all work as before.
  This updates the Android app and dashboard files only — your
  Guard GX6 server/backend is not deployed or changed by this
  release.

## 2.4.0 — 29 Dec 2026

New name and icon, same app: WatchTower is now **GX6 Sentinel**, part of
the GX6 family by GeniusX6 (Adhip Pandey). Your settings and data stay,
and updates keep working as before.

In-app updater. GX6 Sentinel now keeps its Android app up to date
from GitHub Releases — the same way as every GX6 app, so updates and
changelogs are published once and every installed app sees them.

- Background check on launch, at most once every 6 hours, after the
  dashboard is already up. It never blocks the dashboard, shell or
  power actions, and stays silent unless a newer version is found.
  Tapping "Later" stops that version prompting again.
- More → Settings → **App updates** shows your current version, a
  "Check for updates" button that checks straight away and reports
  the result (including plain-language errors: no internet, GitHub
  rate-limiting), and **What's new / Changelog**. The same card is
  on the connect screen, so it is reachable before you connect.
- An update prompt shows the new version and a short summary of the
  release notes. "Download & install" downloads the APK inside the
  app with progress, checks the download size, then hands it to
  Android's installer. Android asks you to tap Install once —
  sideloaded apps can't install silently, and that's a good thing.
  The first time, Android may ask you to allow GX6 Sentinel to
  install apps; allow it once and the install continues where it
  left off. Your server address, PIN and settings are kept.
- Version comparison is numeric (2.10 is newer than 2.9) and the
  updater picks only the `watchtower-vX.Y.Z-release.apk` Android
  asset from a release — never checksums, server archives or any
  other file a release may carry.
- This updates the Android app only. Your GX6 Sentinel
  server/backend on Proxmox is updated separately, exactly as
  before — nothing about it changes.
- Open-source licences are now listed in the app
  (More → Settings → App updates → Open-source licences) and in
  [`THIRD-PARTY-LICENSES.md`](THIRD-PARTY-LICENSES.md).
- Everything from 2.3.0 unchanged: Overview, Fleet, Media & VPN,
  Home, More (Discovery/Insights/Settings), shell and power
  actions, background alerts and the home-screen widget.

## 2.3.0 — 26 Dec 2026

- GX design system (red/green/black), unique eye icon, polished UI
  across the app.
- Release-signed APK (`watchtower-v2.3.0-release.apk`). If you were
  on an old debug-signed build, uninstall it once, then install the
  release build; later release builds upgrade in place.
