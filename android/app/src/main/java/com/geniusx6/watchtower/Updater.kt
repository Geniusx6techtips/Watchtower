// GX6 Sentinel — in-app updater, network + download (v2.4.0).
//
// Checks GitHub Releases for a newer GX6 Sentinel Android app and
// downloads the APK. Framework only (HttpURLConnection), no
// third-party dependencies (Kotlin stdlib only, Apache-2.0). The pure parsing/comparison logic is in
// UpdateLogic.kt. Installing is done by Android's own installer
// prompt — a sideloaded app cannot install silently, so the user
// always taps Install once. This updates the Android app only; the
// GX6 Sentinel server/backend is updated separately (see RELEASING.md).
// Copyright (c) 2026 GeniusX6 (Adhip Pandey) — free, unlimited.
package com.geniusx6.watchtower

import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL

sealed class UpdateCheck {
    data class Ok(val release: ReleaseInfo) : UpdateCheck()
    // Plain-language failure for the manual check; background checks
    // stay silent. rateLimited tells the caller to back off.
    data class Err(val message: String, val rateLimited: Boolean = false) : UpdateCheck()
}

object Updater {
    const val LATEST_API =
        "https://api.github.com/repos/Geniusx6techtips/Watchtower/releases/latest"
    const val RELEASES_PAGE =
        "https://github.com/Geniusx6techtips/Watchtower/releases/latest"

    // Blocking — call from a background thread.
    fun checkLatest(currentVersion: String): UpdateCheck {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(LATEST_API).openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 10_000
                readTimeout = 15_000
                setRequestProperty("Accept", "application/vnd.github+json")
                setRequestProperty("X-GitHub-Api-Version", "2022-11-28")
                // GitHub requires a User-Agent; no personal data in it.
                setRequestProperty("User-Agent", "WatchTower/$currentVersion")
            }
            when (val code = conn.responseCode) {
                in 200..299 -> {
                    val body = conn.inputStream.bufferedReader().use { it.readText() }
                    val release = UpdateLogic.parseRelease(body)
                        ?: return UpdateCheck.Err(
                            "Couldn't check for updates — GitHub sent something " +
                                "unexpected. Try again later."
                        )
                    UpdateCheck.Ok(release)
                }
                403, 429 -> UpdateCheck.Err(
                    "Couldn't check for updates right now — GitHub is rate-limiting " +
                        "checks from this network. Try again later.",
                    rateLimited = true
                )
                404 -> UpdateCheck.Err(
                    "No GX6 Sentinel release found on GitHub yet. Try again later."
                )
                else -> UpdateCheck.Err(
                    "Couldn't check for updates — GitHub answered $code. Try again later."
                )
            }
        } catch (e: Exception) {
            UpdateCheck.Err(
                "Couldn't check for updates. Check your internet connection and try again."
            )
        } finally {
            conn?.disconnect()
        }
    }

    // Blocking download with progress (0..100, or -1 if size unknown).
    // Returns the downloaded file, or null on failure/cancel. The file
    // is written to a .part sibling first and only renamed into place
    // after a size sanity check, so a half-download is never installed.
    fun downloadApk(
        asset: ReleaseAsset,
        dest: File,
        isCancelled: () -> Boolean,
        onProgress: (Int) -> Unit
    ): File? {
        if (!asset.downloadUrl.startsWith("https://")) return null
        var conn: HttpURLConnection? = null
        val part = File(dest.parentFile, dest.name + ".part")
        return try {
            dest.parentFile?.mkdirs()
            conn = (URL(asset.downloadUrl).openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 15_000
                readTimeout = 30_000
                instanceFollowRedirects = true // GitHub redirects to storage
                setRequestProperty("User-Agent", "WatchTower")
                setRequestProperty("Accept", "application/octet-stream")
            }
            if (conn.responseCode !in 200..299) return null
            val total = when {
                asset.sizeBytes > 0 -> asset.sizeBytes
                conn.contentLengthLong > 0 -> conn.contentLengthLong
                else -> 0L
            }
            var done = 0L
            var lastPct = -2
            conn.inputStream.use { input ->
                FileOutputStream(part).use { out ->
                    val buf = ByteArray(64 * 1024)
                    while (true) {
                        if (isCancelled()) return null
                        val n = input.read(buf)
                        if (n < 0) break
                        out.write(buf, 0, n)
                        done += n
                        val pct = if (total > 0) ((done * 100) / total).toInt() else -1
                        if (pct != lastPct) { lastPct = pct; onProgress(pct) }
                    }
                }
            }
            // Sanity: a real GX6 Sentinel APK is far bigger than this,
            // and when GitHub told us the size it must match exactly.
            if (done < 100_000) return null
            if (asset.sizeBytes > 0 && done != asset.sizeBytes) return null
            if (dest.exists()) dest.delete()
            if (!part.renameTo(dest)) return null
            onProgress(100)
            dest
        } catch (e: Exception) {
            null
        } finally {
            try { if (part.exists()) part.delete() } catch (e: Exception) { }
            conn?.disconnect()
        }
    }
}
