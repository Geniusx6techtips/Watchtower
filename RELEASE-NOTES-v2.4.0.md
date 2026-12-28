In-app updater — Watch Tower now keeps its Android app up to date from GitHub Releases, the same way as every GX6 app.

- Background check on launch (at most once every 6 hours, silent unless a newer version is found; it never blocks the dashboard, shell or power actions). Tapping "Later" stops that version prompting again.
- More → Settings → App updates shows your current version, a "Check for updates" button, and What's new / Changelog.
- An update prompt shows the new version and a short summary of these notes. "Download & install" downloads inside the app with progress, then Android asks you to tap Install once — sideloaded apps can't install silently. The first time, Android may ask you to allow Watch Tower to install apps; allow it once and the install continues where it left off. Your server address, PIN and settings are kept.
- This updates the Android app only. Your Watch Tower server/backend on Proxmox is updated separately, exactly as before.
- Everything from 2.3.0 unchanged: Overview, Fleet, Media & VPN, Home, More (Discovery/Insights/Settings), shell and power actions, background alerts and the home-screen widget.

Install `watchtower-v2.4.0-release.apk` (release-signed). Verify it against `SHA256SUMS.txt`:
`f0a28c15218b9930efd2ca9b13153f97847f57bbb854b6740ff19cd9262b678a  watchtower-v2.4.0-release.apk`

If you are on an old debug-signed build (including the CI `WatchTower.apk`), uninstall it once, then install this release build; later release builds — including in-app updates — upgrade in place. Android may show a Play Protect "unknown app" warning on first install of a sideloaded APK; only tap More details → Install anyway if the checksum matches.

Created by GeniusX6 (Adhip Pandey). Free and unlimited.
