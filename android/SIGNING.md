# Android signing & Play Protect — GX6 apps

Created by GeniusX6 (Adhip Pandey). Applies to GX6 Remote and GX6 Sentinel
(same process; each app gets its **own** keystore and alias).

## Why Play Protect warns

Sideloaded APKs from outside Google Play get a Play Protect warning
("unknown app / not verified") — especially debug-signed builds with no
install reputation. **Release signing is step 1, not a full cure:** a
release-signed sideload can still warn until the app is distributed
through Google Play or F-Droid and builds reputation. Never tell users
the warning is "gone" for a direct APK download.

## Release keystore (private — never commit)

- Location (local only, gitignored): `android/release-keystore/`
  - `gx6-remote-release.keystore` (PKCS12, RSA 4096, alias `gx6remote`,
    valid to 2054, CN=GeniusX6 (Adhip Pandey))
  - `keystore.properties` — password + alias, `chmod 600`
- Certificate SHA-256 fingerprint:
  `37:85:83:ED:A3:BF:95:E2:2B:6B:BD:A4:EA:1F:BD:CA:15:6C:42:71:37:AD:AE:10:B3:42:76:69:77:93:45:09`
- **Backup rule:** copy the whole `release-keystore/` folder to two
  offline places (e.g. encrypted USB + password manager attachment).
  If this key is lost, Android will refuse updates signed with a new
  key — users must uninstall/reinstall, and Play listing continuity is
  lost. If it leaks, anyone can sign fake "updates" — rotate by
  publishing a new app identity, so guard it like a password.
- Never commit keystore/passwords; `.gitignore` covers `*.keystore`,
  `*.jks`, and `android/release-keystore/`.

## Build a release-signed APK

```bash
cd android && ./build-apk.sh   # produces aligned.apk (debug-signed copy too)
PASS=$(sed -n 's/keystore_password=//p' release-keystore/keystore.properties)
$ANDROID_SDK_ROOT/build-tools/34.0.0/apksigner sign \
  --ks release-keystore/gx6-remote-release.keystore \
  --ks-pass "pass:$PASS" --key-pass "pass:$PASS" \
  --ks-key-alias gx6remote \
  --out app/build/outputs/apk/debug/gx6-remote-vX.Y-release.apk \
  app/build/manual/aligned.apk
$ANDROID_SDK_ROOT/build-tools/34.0.0/apksigner verify --print-certs \
  app/build/outputs/apk/debug/gx6-remote-vX.Y-release.apk
```

Note: switching from debug-signed to release-signed changes the signing
certificate, so Android refuses in-place upgrade — uninstall the debug
build once, then install the release build. All later release builds
upgrade normally.

## Remove the warning fully — distribution paths

1. **Google Play Console (best for most users)**
   - Developer account (one-off US$25), identity verification.
   - Create app, upload an **AAB** (Android App Bundle) signed with the
     release/upload key; enrol in Play App Signing (Google holds the
     app signing key, your keystore becomes the upload key — back it up
     the same way).
   - Start with **Internal testing** track: add tester emails, share the
     opt-in link — installs from Play, no Play Protect sideload warning,
     fast review. Then closed/open testing → production.
   - Complete data-safety form honestly (GX6 Remote: no account, no
     tracking, E2E encrypted, local network / user-chosen relay).
2. **F-Droid (best for open-source trust)**
   - App must build from source with free tools (it does: Kotlin, no
     proprietary deps). Submit metadata to fdroiddata; F-Droid builds
     and signs with its own key, users install via F-Droid client with
     no sideload warning. Updates follow git tags.
   - Note F-Droid signature differs from Play/GitHub release signature;
     users pick one source and stay with it.
3. **GitHub Releases (current)** — release-signed APK + SHA-256 in the
   release notes so users can verify; warn honestly that Android may
   still show Play Protect "unknown app" on first install: tap
   *More details → Install anyway* only if the checksum matches.

## GX6 Sentinel

Same guide, with its own separate `watchtower-release.keystore`
(alias `watchtower`) in its own gitignored `android/release-keystore/`.
Do not reuse the GX6 Remote key for GX6 Sentinel — one key per app
limits damage if a key is ever compromised. `android/build-apk.sh`
release-signs automatically when that folder is present, producing
`watchtower-vX.Y.Z-release.apk` — the exact asset name the in-app
updater (v2.4.0+) picks from GitHub Releases (see `../RELEASING.md`).
Never put the keystore or its password in GitHub Secrets: releases
are built and signed locally, on purpose.

GX6 Sentinel release key generated 27 Dec 2026 (local only, gitignored,
`android/release-keystore/`, alias `watchtower`, RSA 4096,
CN=GeniusX6 (Adhip Pandey)). Certificate SHA-256 fingerprint:
`18:61:2C:EE:46:75:D3:CA:EC:55:2C:4E:7F:A3:16:97:4A:8A:B7:39:C7:CE:90:2D:73:B8:51:B2:B0:D3:17:C6`
Back up the whole folder offline in two places (see backup rule above).
