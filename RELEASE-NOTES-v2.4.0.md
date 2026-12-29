# GX6 Sentinel 2.4.0

New name and icon, same app: WatchTower is now **GX6 Sentinel**, part of
the GX6 family by GeniusX6 (Adhip Pandey). Your settings and data stay,
and updates keep working as before.

In-app updater — GX6 Sentinel now keeps its Android app up to date from GitHub Releases, the same way as every GX6 app.

- Background check on launch (at most once every 6 hours, silent unless a newer version is found; it never blocks the dashboard, shell or power actions). Tapping "Later" stops that version prompting again.
- More → Settings → App updates shows your current version, a "Check for updates" button, and What's new / Changelog.
- An update prompt shows the new version and a short summary of these notes. "Download & install" downloads inside the app with progress, then Android asks you to tap Install once — sideloaded apps can't install silently. The first time, Android may ask you to allow GX6 Sentinel to install apps; allow it once and the install continues where it left off. Your server address, PIN and settings are kept.
- This updates the Android app only. Your GX6 Sentinel server/backend on Proxmox is updated separately, exactly as before.
- Open-source licences listed in More → Settings → App updates.
- Everything from 2.3.0 unchanged: Overview, Fleet, Media & VPN, Home, More (Discovery/Insights/Settings), shell and power actions, background alerts and the home-screen widget.

Install `watchtower-v2.4.0-release.apk` (release-signed). Verify it against `SHA256SUMS.txt`:
`581836068b60fdf1734fad6550dfbb31f9a92a0224e1d333aaaeaa21e6a953e9  watchtower-v2.4.0-release.apk`

If you are on an old debug-signed build (including the CI `WatchTower.apk`), uninstall it once, then install this release build; later release builds — including in-app updates — upgrade in place. Android may show a Play Protect "unknown app" warning on first install of a sideloaded APK; only tap More details → Install anyway if the checksum matches.

GX6 Sentinel is an independent, unofficial app by GeniusX6 (Adhip Pandey).
It is not containrrr/watchtower (the Docker image updater), not 1Password
Watchtower, or any other product named Watchtower, and is not affiliated
with them. All product names are trademarks of their respective owners.

Created by GeniusX6 (Adhip Pandey). Free and unlimited.
