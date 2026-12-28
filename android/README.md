# Watch Tower Android app

Native Kotlin, no third-party dependencies, no account, no cloud.
Built by GeniusX6 (Adhip Pandey) — GX design system: red/green/black, WatchTower eye logo.
Connects to your own Watch Tower server (`/wt/api/state`).

**Tabs:** Overview (health, down list, nodes, events, Fix-all) ·
Fleet (guests, storage, LAN, backup now, snooze) ·
Media (VPN status/exit/leak check, Fix all, container restart) ·
Home (Home Assistant status, weather, quick toggles, cameras) ·
More (Insights, Discovery track/scan, Settings incl. App updates, PIN, install command).

Background alerts every ~15 min if health drops, a guest stops, or the VPN disconnects.

## Get the APK
Latest versioned release (release-signed `watchtower-vX.Y.Z-release.apk`):
**https://github.com/Geniusx6techtips/Watchtower/releases/latest**
Install it on your phone (allow install from your browser/files app once).
The CI `apk-latest` / `WatchTower.apk` build is debug-signed, for
testing only — Android will not update it with a release-signed APK.

## Updates (v2.4.0+)
The app updates itself from GitHub Releases, the same way as every
GX6 app: a silent background check on launch (at most once every
6 hours, never blocking the dashboard, shell or power actions), and
**More → Settings → App updates** for your current version, a manual
**Check for updates**, and **What's new / Changelog**. An update
prompt shows the new version and a short release-notes summary;
**Download & install** downloads in-app, then Android asks you to
tap Install once (the first time it may also ask you to allow Watch
Tower to install apps — allow once, the install continues). This
updates the Android app only; the Watch Tower server/backend is
updated separately. See [`../CHANGELOG.md`](../CHANGELOG.md) and
[`../RELEASING.md`](../RELEASING.md).

## Build yourself
```bash
cd android && ./build-apk.sh   # no Gradle needed; JDK 17 + Kotlin + Android SDK 34
# APK: app/build/outputs/apk/debug/app-debug.apk (+ release-signed APK if release-keystore/ exists, see SIGNING.md)
# or: gradle assembleDebug
```
Or open `android/` in Android Studio and press Run.

## Connect
First launch prompts for your server address:
- Home Wi-Fi: `http://<watchtower-lxc-ip>:8123`
- Away: Tailscale address `http://100.x.x.x:8123` (Tailscale app on)

No server yet? One command on your Proxmox host (root shell):
```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/Geniusx6techtips/Watchtower/main/scripts/install.sh)"
```
