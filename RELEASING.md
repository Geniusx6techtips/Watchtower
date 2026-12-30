# Guard GX6 — releasing a new Android app version

Created by GeniusX6 (Adhip Pandey). Free and unlimited.

This is the exact, repeatable release process for the **Android app
only**. The in-app updater (v2.4.0+) reads GitHub Releases, so the
tag and asset names below are not decoration — get them exactly
right or installed apps will not see (or will not pick) the update.

**The server/backend is separate.** Publishing an Android release
does not deploy, restart or change the Guard GX6 server, dashboard,
agents or installer on anyone's Proxmox. Backend changes are deployed
by re-running the installer / updating the LXC, exactly as before.
Never bundle a backend deploy into an Android release step.

**Signing key rule, first and always:** the release keystore lives
only in `android/release-keystore/` on the owner's machine
(gitignored). Never commit it, never upload it, never put it or its
password in GitHub Secrets, chat, issues or logs. Back the whole
folder up in two offline places (see `android/SIGNING.md`). If the
key is lost, Android refuses updates signed with a new key and every
user must uninstall/reinstall.

Replace `X.Y.Z` with the new version (e.g. `2.5.0`) in every step.

## 1. Bump the version

Version name and code must match in both build files, and the code
must increase by 1 every release (Android refuses a lower/equal code
as an update):

- `android/build-apk.sh`: `VERSION_NAME=X.Y.Z` and
  `VERSION_CODE=<old + 1>`
- `android/app/build.gradle.kts`: `versionName = "X.Y.Z"` and
  `versionCode = <old + 1>`
- `MainActivity.kt`: `FALLBACK_VERSION = "X.Y.Z"` (only used if
  PackageManager fails, but keep it in step). The version shown in
  Settings is read from the installed package, so there is no other
  in-app string to change.

## 2. Changelog (both copies)

- Add a `## X.Y.Z — <date>` entry at the top of `CHANGELOG.md`,
  newest first. Write the first lines as a plain summary for users.
- Add the same entry to the bundled in-app copy in
  `android/app/src/main/java/com/geniusx6/watchtower/Changelog.kt`
  (shown by More → Settings → What's new / Changelog).
- The update prompt shows a short summary of the GitHub release
  notes (step 7), so keep all three consistent.

## 3. Run the updater tests

```bash
cd android/app/src
kotlinc main/java/com/geniusx6/watchtower/UpdateLogic.kt \
        test/java/com/geniusx6/watchtower/UpdateLogicTest.kt \
        -include-runtime -d /tmp/wt-updater-test.jar
java -jar /tmp/wt-updater-test.jar
# UpdateLogicTest: all N checks passed
```

## 4. Build

```bash
cd android && ./build-apk.sh
```

This produces the debug APK and, because the private release
keystore is present locally, the release-signed APK:

```
app/build/outputs/apk/debug/watchtower-vX.Y.Z-release.apk
```

If it says "release keystore not present", stop — a debug-signed APK
must never be released; users could not update over it.

## 5. Verify the APK before it goes anywhere

Using `aapt2`/`apksigner` from the Android SDK build-tools (the same
ones `build-apk.sh` used):

```bash
aapt2 dump badging app/build/outputs/apk/debug/watchtower-vX.Y.Z-release.apk | head -3
# package: name='com.geniusx6.watchtower' versionCode='<new code>' versionName='X.Y.Z'
```

```bash
apksigner verify --verbose --print-certs \
  app/build/outputs/apk/debug/watchtower-vX.Y.Z-release.apk
```

Check both:

- Verification succeeds (v2/v3 scheme true).
- The signer certificate SHA-256 digest is **identical** to the
  previous release APK and to the digest recorded in
  `android/SIGNING.md`. Same signer = Android accepts it as an
  update keeping user data. Different signer = stop, you signed
  with the wrong key.

## 6. Checksum it

The updater picks the asset named exactly
`watchtower-vX.Y.Z-release.apk` (that naming is already what v2.3.0
shipped — do not rename it):

```bash
sha256sum watchtower-vX.Y.Z-release.apk
```

Append that line to `SHA256SUMS.txt` at the repo root (keep the
previous lines; the filename on the new line must be the asset name
`watchtower-vX.Y.Z-release.apk` so users can verify the file they
actually downloaded):

```bash
sha256sum watchtower-vX.Y.Z-release.apk >> SHA256SUMS.txt
```

## 7. Push the source, then create the GitHub release

Commit and push the source changes (version bump, changelog,
`SHA256SUMS.txt`, code, docs). Confirm `android/release-keystore/`
is still gitignored and nothing secret is in the commit:

```bash
git status
git check-ignore android/release-keystore/watchtower-release.keystore
```

Tag must be `vX.Y.Z` (the updater parses the version from the tag —
existing tags are `v2.3.0`-style), title `Guard GX6 X.Y.Z`, and
attach exactly these two files: `watchtower-vX.Y.Z-release.apk` and
`SHA256SUMS.txt`. The release-notes body is what users see
summarised in the update prompt — start it with a short
plain-language summary, then detail (copy the new `CHANGELOG.md`
entry). Keep a `RELEASE-NOTES-vX.Y.Z.md` in the repo root with the
exact notes used, so the publish step is repeatable.

With the GitHub CLI:

```bash
gh release create vX.Y.Z watchtower-vX.Y.Z-release.apk SHA256SUMS.txt \
  --title "Guard GX6 X.Y.Z" \
  --notes-file RELEASE-NOTES-vX.Y.Z.md
```

(Or use the GitHub web UI: Releases → Draft a new release → tag
`vX.Y.Z` → attach the same two files → Publish.) Never attach the
keystore or `keystore.properties`, and never add them to GitHub
Secrets — releases are built and signed locally, on purpose.

**CI warning:** the `Build Android APK` workflow publishes a
debug-signed `WatchTower.apk` under the `apk-latest` tag on every
`android/**` push. That release **must stay marked as a prerelease**
(`prerelease: true` in `.github/workflows/build-apk.yml`), otherwise
it can become `/releases/latest` and the in-app updater will stop
seeing versioned releases. The debug build is for CI/testing only —
users should install the release-signed APK, because Android will
not update a debug-signed install with a release-signed one.

## 8. Verify what users and the updater will see

```bash
curl -s https://api.github.com/repos/Geniusx6techtips/Watchtower/releases/latest \
  | grep -E '"tag_name"|"name": "watchtower|"browser_download_url"'
```

- `tag_name` is `vX.Y.Z` (not `apk-latest`).
- The assets include `watchtower-vX.Y.Z-release.apk` and
  `SHA256SUMS.txt` with `browser_download_url`s under
  `releases/download/vX.Y.Z/`.

Then download the published asset the way a user would and verify
its checksum against the published sums:

```bash
curl -L -O https://github.com/Geniusx6techtips/Watchtower/releases/download/vX.Y.Z/watchtower-vX.Y.Z-release.apk
curl -L -O https://github.com/Geniusx6techtips/Watchtower/releases/download/vX.Y.Z/SHA256SUMS.txt
sha256sum -c SHA256SUMS.txt --ignore-missing
# watchtower-vX.Y.Z-release.apk: OK
```

Finally, on a phone with the previous version installed:
More → Settings → App updates → Check for updates should offer
X.Y.Z, download it, and Android's installer should accept it as an
update (server address, PIN and settings kept). That one-tap
Install prompt is expected — sideloaded apps cannot install
silently.

Done. The download page users are sent to is always:
https://github.com/Geniusx6techtips/Watchtower/releases/latest

## Deferred: internal legacy names (do not rename casually)

The display name is **Guard GX6** (renamed in 2.5.0; it was
GX6 Sentinel in 2.4.0 — same app, new name). These internal
names deliberately stay for now, because renaming them can break existing
installs and the in-app updater: package `com.geniusx6.watchtower`, repo
name `Watchtower`, update asset `watchtower-vX.Y.Z-release.apk`, CI asset
`WatchTower.apk`, LXC/paths under `watchtower`, and the legacy backend
paths/env/tags/unit named `overwatch` (`/opt/overwatch`, `/etc/overwatch`,
`OVERWATCH_*`, `overwatch-*` Proxmox tags, `overwatch.service`).

Rename plan for a future major version, with a migration shim: ship a
backend that reads both old and new paths/env, move state, retag guests,
install the new systemd unit alongside the old one, verify on a live
homelab, and only then remove the old names. Never use the legacy internal
name in headings, titles, release names or GitHub topics.
