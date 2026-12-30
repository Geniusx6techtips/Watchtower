// Guard GX6 — plain-JVM tests for updater + polish logic (v2.5.0).
// No JUnit, no dependencies: run with kotlinc (see RELEASING.md):
//   kotlinc UpdateLogic.kt PolishLogic.kt UpdateLogicTest.kt -include-runtime -d /tmp/wt-test.jar
//   java -jar /tmp/wt-test.jar
// Exits non-zero on the first failed check.
// Copyright (c) 2026 GeniusX6 (Adhip Pandey) — free, unlimited.
package com.geniusx6.watchtower

private var checks = 0

private fun expect(cond: Boolean, label: String) {
    checks++
    if (!cond) throw AssertionError("FAILED: $label")
}

fun main() {
    // ---- version parsing / comparison (numeric, not string) ----
    expect(UpdateLogic.versionParts("v2.4.0") == listOf(2, 4, 0), "v2.4.0 parses")
    expect(UpdateLogic.versionParts("2.10") == listOf(2, 10), "2.10 parses")
    expect(UpdateLogic.versionParts("apk-latest") == null, "apk-latest is not a version")
    expect(UpdateLogic.versionParts("") == null, "empty is not a version")
    expect(UpdateLogic.cleanVersion("v2.4.0") == "2.4.0", "cleanVersion strips v")
    expect(UpdateLogic.isNewer("2.10.0", "2.9.0"), "2.10 > 2.9 numerically")
    expect(UpdateLogic.isNewer("v2.4.0", "2.3.0"), "2.4.0 newer than 2.3.0")
    expect(!UpdateLogic.isNewer("2.4.0", "2.4.0"), "same version is not newer")
    expect(!UpdateLogic.isNewer("2.4", "v2.4.0"), "2.4 == 2.4.0")
    expect(!UpdateLogic.isNewer("2.3.9", "2.4.0"), "older is not newer")
    expect(UpdateLogic.isNewer("2.4.1", "2.4.0"), "patch bump is newer")
    expect(!UpdateLogic.isNewer("apk-latest", "2.4.0"), "unparseable latest is not newer")

    // ---- APK asset selection: ONLY the Guard GX6 Android APK ----
    val sums = ReleaseAsset("SHA256SUMS.txt", "https://example.com/SHA256SUMS.txt", 100)
    val serverZip = ReleaseAsset("watchtower-server.zip", "https://example.com/s.zip", 100)
    val otherApk = ReleaseAsset("some-other-app.apk", "https://example.com/o.apk", 100)
    val ciApk = ReleaseAsset("WatchTower.apk", "https://example.com/WatchTower.apk", 100)
    val relApk = ReleaseAsset(
        "watchtower-v2.4.0-release.apk",
        "https://example.com/watchtower-v2.4.0-release.apk", 100
    )
    expect(
        UpdateLogic.selectApkAsset(listOf(sums, serverZip, otherApk, ciApk, relApk)) == relApk,
        "prefers watchtower-vX.Y.Z-release.apk over everything else"
    )
    expect(
        UpdateLogic.selectApkAsset(listOf(sums, otherApk, ciApk)) == ciApk,
        "falls back to WatchTower.apk"
    )
    expect(
        UpdateLogic.selectApkAsset(listOf(sums, serverZip, otherApk)) == null,
        "never picks a non-Watch-Tower APK or a non-APK asset"
    )
    expect(UpdateLogic.selectApkAsset(emptyList()) == null, "no assets -> null")
    expect(
        UpdateLogic.selectApkAsset(
            listOf(ReleaseAsset("watchtower-v2.4.0-release.apk", "http://example.com/x.apk", 1))
        ) == null,
        "http (non-https) download URL is rejected"
    )

    // ---- GitHub latest-release JSON parsing ----
    val json = """
        {"tag_name":"v2.4.0","name":"Guard GX6 2.4.0",
         "body":"## What's new\n- **In-app updater**\n- Fixes",
         "draft":false,"prerelease":false,
         "assets":[
           {"name":"SHA256SUMS.txt","size":120,
            "browser_download_url":"https://example.com/SHA256SUMS.txt"},
           {"name":"watchtower-v2.4.0-release.apk","size":1234567,
            "browser_download_url":"https://example.com/watchtower-v2.4.0-release.apk"}
         ]}
    """.trimIndent()
    val rel = UpdateLogic.parseRelease(json)
    expect(rel != null, "release JSON parses")
    expect(rel!!.tag == "v2.4.0" && rel.version == "2.4.0", "tag/version parsed")
    expect(rel.title == "Guard GX6 2.4.0", "title parsed")
    expect(rel.apk?.name == "watchtower-v2.4.0-release.apk", "APK asset chosen from JSON")
    expect(rel.apk?.sizeBytes == 1234567L, "asset size parsed")
    expect(UpdateLogic.parseRelease("""{"tag_name":"apk-latest","assets":[]}""") == null,
        "non-version tag (apk-latest) does not parse as a release")
    expect(UpdateLogic.parseRelease("not json") == null, "malformed JSON -> null")
    expect(UpdateLogic.parseRelease("""{"name":"no tag"}""") == null, "missing tag -> null")
    val noApk = UpdateLogic.parseRelease(
        """{"tag_name":"v2.5.0","body":"notes","assets":[
             {"name":"SHA256SUMS.txt","size":1,
              "browser_download_url":"https://example.com/SHA256SUMS.txt"}]}"""
    )
    expect(noApk != null && noApk.apk == null, "release without APK parses with apk=null")

    // ---- release-notes summary for the prompt ----
    val summary = UpdateLogic.notesSummary(rel.notes)
    expect(summary.contains("What's new"), "summary keeps heading text")
    expect(summary.contains("• In-app updater"), "summary keeps bullets, strips bold")
    expect(!summary.contains("**") && !summary.contains("##"), "summary strips markdown")
    expect(UpdateLogic.notesSummary("") == "", "empty notes -> empty summary")
    val long = (1..20).joinToString("\n") { "- line $it" }
    expect(UpdateLogic.notesSummary(long).lines().size <= 7, "summary is capped")


    // ---- v2.5.0 one-time tips: Got it vs Show next time ----
    expect(Tips.ALL.size == 6, "one tip per main screen")
    expect(Tips.forScreen("overview") != null, "overview tip exists")
    expect(Tips.forScreen("nope") == null, "unknown screen has no tip")
    expect(Tips.shouldShow("overview", emptySet(), emptySet()), "fresh tip shows")
    expect(!Tips.shouldShow("overview", setOf("overview"), emptySet()), "Got it hides forever")
    expect(!Tips.shouldShow("overview", emptySet(), setOf("overview")), "Show next time hides this session")
    expect(Tips.shouldShow("fleet", setOf("overview"), setOf("overview")), "dismissing one tip keeps others")
    expect(!Tips.shouldShow("nope", emptySet(), emptySet()), "unknown tip never shows")
    expect(Tips.ALL.all { it.title.isNotBlank() && it.body.isNotBlank() }, "tips have title+body")
    expect(Tips.ALL.map { it.id }.distinct().size == Tips.ALL.size, "tip ids unique")

    // ---- v2.5.0 theme choice: dark-first, light, system ----
    expect(ThemeLogic.normalise(null) == "dark", "no choice -> dark")
    expect(ThemeLogic.normalise("bogus") == "dark", "unknown choice -> dark")
    expect(!ThemeLogic.isLight("dark", systemInDarkMode = false), "dark stays dark")
    expect(ThemeLogic.isLight("light", systemInDarkMode = true), "light stays light")
    expect(ThemeLogic.isLight("system", systemInDarkMode = false), "system light phone -> light")
    expect(!ThemeLogic.isLight("system", systemInDarkMode = true), "system dark phone -> dark")
    expect(ThemeLogic.next("dark") == "light" && ThemeLogic.next("light") == "system"
        && ThemeLogic.next("system") == "dark", "theme cycles dark->light->system")

    // ---- GX health bands ----
    expect(HealthLogic.band(100) == "healthy" && HealthLogic.band(85) == "healthy", ">=85 healthy")
    expect(HealthLogic.band(84) == "warning" && HealthLogic.band(60) == "warning", "60-84 warning")
    expect(HealthLogic.band(59) == "danger" && HealthLogic.band(0) == "danger", "<60 danger")

    // ---- 2.5.0 is a valid newer release with the kept asset pattern ----
    expect(UpdateLogic.isNewer("2.5.0", "2.4.0"), "2.5.0 newer than 2.4.0")
    expect(UpdateLogic.selectApkAsset(listOf(
        ReleaseAsset("watchtower-v2.5.0-release.apk", "https://example.com/watchtower-v2.5.0-release.apk", 1)
    ))?.name == "watchtower-v2.5.0-release.apk", "2.5.0 asset pattern kept")

    println("UpdateLogicTest: all $checks checks passed")
}
