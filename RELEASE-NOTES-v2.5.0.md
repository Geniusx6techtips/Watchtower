# Guard GX6 2.5.0

Same app, new name: **Guard GX6** (formerly GX6 Sentinel) — same
features, settings and icon, tidier everywhere. Professional polish
release; it upgrades in place and updates keep working as before.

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

Install `watchtower-v2.5.0-release.apk` (release-signed, same key as 2.4.0, so it upgrades in place and your server address, PIN and settings are kept). Verify it against `SHA256SUMS.txt`:
`4b0e376bf8e4e60789c25d84707e109e7cddaca026187bed6c3b530712f9c9e8  watchtower-v2.5.0-release.apk`

Android may show a Play Protect "unknown app" warning on first install of a sideloaded APK; only tap More details → Install anyway if the checksum matches.

Guard GX6 is an independent, unofficial app by GeniusX6 (Adhip Pandey). It is not containrrr/watchtower (the Docker image updater), not 1Password Watchtower, or any other product named Watchtower, and is not affiliated with them. All product names are trademarks of their respective owners.

Created by GeniusX6 (Adhip Pandey). Free and unlimited.
