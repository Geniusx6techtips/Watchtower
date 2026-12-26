# Watch Tower Android app

Native Kotlin, no third-party dependencies, no account, no cloud.
Built by GeniusX6 (Adhip Pandey) — GX design system: red/green/black, WatchTower eye logo.
Connects to your own Watch Tower server (`/wt/api/state`).

**Tabs:** Overview (health, down list, nodes, events, Fix-all) ·
Fleet (guests, storage, LAN, backup now, snooze) ·
Media (VPN status/exit/leak check, Fix all, container restart) ·
Home (Home Assistant status, weather, quick toggles, cameras) ·
More (Insights, Discovery track/scan, Settings, PIN, install command).

Background alerts every ~15 min if health drops, a guest stops, or the VPN disconnects.

## Get the APK
GitHub → **Actions → Build Android APK → latest run → Artifacts → watch-tower-apk**.
Install `app-debug.apk` on your phone (allow install from your browser/files app once).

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
