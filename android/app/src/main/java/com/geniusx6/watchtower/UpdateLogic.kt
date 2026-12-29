// GX6 Sentinel — in-app updater, pure logic (v2.4.0).
//
// Version comparison, GitHub "latest release" JSON parsing, Android
// APK asset selection and release-notes summarising. Deliberately
// free of Android imports so it can be unit-tested on a plain JVM
// with kotlinc; the network/download/install parts live in
// Updater.kt. No third-party dependencies (Kotlin stdlib only) — the tiny JSON parser below exists
// so this file needs neither org.json (Android-only) nor any
// third-party library. Same design as GX6 Find's updater, so every
// GX6 app updates the same way.
// Copyright (c) 2026 GeniusX6 (Adhip Pandey) — free, unlimited.
package com.geniusx6.watchtower

data class ReleaseAsset(val name: String, val downloadUrl: String, val sizeBytes: Long)

data class ReleaseInfo(
    val tag: String,          // e.g. "v2.4.0"
    val version: String,      // cleaned, e.g. "2.4.0"
    val title: String,        // release name, may be blank
    val notes: String,        // release body (markdown), may be blank
    val apk: ReleaseAsset?    // chosen Android APK asset, null if none attached
)

object UpdateLogic {

    // "v2.10", "2.10.0", "V2.10.1", "2.10-beta" -> [2, 10] / [2, 10, 1].
    // Suffixes after the numeric part are ignored. Null if the string
    // does not start (after an optional v) with a number — so a
    // non-version tag such as "apk-latest" never parses as a version.
    fun versionParts(raw: String): List<Int>? {
        var s = raw.trim()
        if (s.startsWith("v") || s.startsWith("V")) s = s.substring(1).trim()
        val match = Regex("""^(\d+(?:\.\d+)*)""").find(s) ?: return null
        return match.groupValues[1].split(".").map { it.toIntOrNull() ?: return null }
    }

    fun cleanVersion(raw: String): String =
        versionParts(raw)?.joinToString(".") ?: raw.trim().removePrefix("v").removePrefix("V")

    // Numeric compare: 2.10 > 2.9, 2.4.1 > 2.4, 2.4 == v2.4.0.
    // Returns negative/0/positive, or null if either side is unparseable.
    fun compareVersions(a: String, b: String): Int? {
        val pa = versionParts(a) ?: return null
        val pb = versionParts(b) ?: return null
        for (i in 0 until maxOf(pa.size, pb.size)) {
            val x = pa.getOrElse(i) { 0 }
            val y = pb.getOrElse(i) { 0 }
            if (x != y) return if (x < y) -1 else 1
        }
        return 0
    }

    fun isNewer(latest: String, current: String): Boolean =
        (compareVersions(latest, current) ?: 0) > 0

    // Pick ONLY the GX6 Sentinel Android APK. This repo's releases can
    // carry other assets (checksums, server archives, …), so unlike a
    // single-app repo there is no "any .apk" fallback: the asset must
    // be named like a GX6 Sentinel APK. Preference order matches the
    // existing release naming:
    //   1. watchtower-vX.Y.Z-release.apk  (versioned releases, v2.3.0+)
    //   2. WatchTower.apk                 (the CI "apk-latest" name)
    //   3. any other watchtower*.apk
    // Only https download URLs count.
    fun selectApkAsset(assets: List<ReleaseAsset>): ReleaseAsset? {
        val apks = assets.filter {
            it.name.lowercase().endsWith(".apk") && it.downloadUrl.startsWith("https://")
        }
        if (apks.isEmpty()) return null
        val preferred = Regex("""(?i)^watchtower-v.+-release\.apk$""")
        return apks.firstOrNull { preferred.matches(it.name) }
            ?: apks.firstOrNull { it.name.equals("WatchTower.apk", ignoreCase = true) }
            ?: apks.firstOrNull { it.name.lowercase().startsWith("watchtower") }
    }

    // Short, plain-text summary of markdown release notes for the
    // update prompt: headings/bold/code markers stripped, bullets
    // kept, capped by lines and characters.
    fun notesSummary(body: String, maxLines: Int = 6, maxChars: Int = 420): String {
        val lines = body.replace("\r\n", "\n").split("\n")
            .map { raw ->
                var line = raw.trim()
                line = line.replace(Regex("""^#{1,6}\s*"""), "")
                line = line.replace(Regex("""^[-*]\s+"""), "• ")
                line = line.replace("**", "").replace("__", "").replace("`", "")
                line = line.replace(Regex("""\[([^\]]+)\]\([^)]*\)"""), "$1")
                line.trim()
            }
            .filter { it.isNotBlank() }
        if (lines.isEmpty()) return ""
        var out = lines.take(maxLines).joinToString("\n")
        var truncated = lines.size > maxLines
        if (out.length > maxChars) {
            out = out.substring(0, maxChars).substringBeforeLast(" ", out.substring(0, maxChars))
            truncated = true
        }
        return if (truncated) "$out\n…" else out
    }

    // Parse a GitHub GET /repos/{owner}/{repo}/releases/latest payload.
    // Returns null on malformed JSON or a missing/non-version tag_name.
    fun parseRelease(json: String): ReleaseInfo? {
        val root = try {
            MiniJson.parse(json) as? Map<*, *> ?: return null
        } catch (e: Exception) {
            return null
        }
        val tag = (root["tag_name"] as? String)?.takeIf { it.isNotBlank() } ?: return null
        if (versionParts(tag) == null) return null
        val assets = (root["assets"] as? List<*>)?.mapNotNull { item ->
            val a = item as? Map<*, *> ?: return@mapNotNull null
            val name = a["name"] as? String ?: return@mapNotNull null
            val url = a["browser_download_url"] as? String ?: return@mapNotNull null
            val size = (a["size"] as? Number)?.toLong() ?: 0L
            ReleaseAsset(name, url, size)
        } ?: emptyList()
        return ReleaseInfo(
            tag = tag,
            version = cleanVersion(tag),
            title = (root["name"] as? String)?.trim() ?: "",
            notes = (root["body"] as? String)?.trim() ?: "",
            apk = selectApkAsset(assets)
        )
    }
}

// Minimal JSON parser (objects, arrays, strings with escapes, numbers,
// booleans, null) — just enough for the GitHub releases API, so the
// updater needs no third-party library and stays JVM-testable.
internal object MiniJson {
    fun parse(text: String): Any? {
        val p = Parser(text)
        val value = p.value()
        p.ws()
        if (!p.atEnd()) throw IllegalArgumentException("Trailing content")
        return value
    }

    private class Parser(private val s: String) {
        private var i = 0
        fun atEnd() = i >= s.length
        fun ws() { while (i < s.length && s[i] in " \t\n\r") i++ }

        fun value(): Any? {
            ws()
            if (atEnd()) throw IllegalArgumentException("Unexpected end")
            return when (s[i]) {
                '{' -> obj()
                '[' -> arr()
                '"' -> string()
                't' -> literal("true", true)
                'f' -> literal("false", false)
                'n' -> literal("null", null)
                else -> number()
            }
        }

        private fun literal(word: String, v: Any?): Any? {
            if (!s.startsWith(word, i)) throw IllegalArgumentException("Bad literal")
            i += word.length
            return v
        }

        private fun obj(): Map<String, Any?> {
            val out = LinkedHashMap<String, Any?>()
            i++ // {
            ws()
            if (!atEnd() && s[i] == '}') { i++; return out }
            while (true) {
                ws()
                val key = string()
                ws()
                expect(':')
                out[key] = value()
                ws()
                if (atEnd()) throw IllegalArgumentException("Unclosed object")
                when (s[i]) {
                    ',' -> i++
                    '}' -> { i++; return out }
                    else -> throw IllegalArgumentException("Expected , or }")
                }
            }
        }

        private fun arr(): List<Any?> {
            val out = mutableListOf<Any?>()
            i++ // [
            ws()
            if (!atEnd() && s[i] == ']') { i++; return out }
            while (true) {
                out.add(value())
                ws()
                if (atEnd()) throw IllegalArgumentException("Unclosed array")
                when (s[i]) {
                    ',' -> i++
                    ']' -> { i++; return out }
                    else -> throw IllegalArgumentException("Expected , or ]")
                }
            }
        }

        private fun expect(c: Char) {
            if (atEnd() || s[i] != c) throw IllegalArgumentException("Expected $c")
            i++
        }

        private fun string(): String {
            expect('"')
            val sb = StringBuilder()
            while (true) {
                if (atEnd()) throw IllegalArgumentException("Unclosed string")
                val c = s[i++]
                when (c) {
                    '"' -> return sb.toString()
                    '\\' -> {
                        if (atEnd()) throw IllegalArgumentException("Bad escape")
                        when (val e = s[i++]) {
                            '"' -> sb.append('"')
                            '\\' -> sb.append('\\')
                            '/' -> sb.append('/')
                            'b' -> sb.append('\b')
                            'f' -> sb.append('\u000C')
                            'n' -> sb.append('\n')
                            'r' -> sb.append('\r')
                            't' -> sb.append('\t')
                            'u' -> {
                                if (i + 4 > s.length) throw IllegalArgumentException("Bad \\u")
                                sb.append(s.substring(i, i + 4).toInt(16).toChar())
                                i += 4
                            }
                            else -> throw IllegalArgumentException("Bad escape $e")
                        }
                    }
                    else -> sb.append(c)
                }
            }
        }

        private fun number(): Number {
            val start = i
            if (!atEnd() && s[i] == '-') i++
            while (!atEnd() && (s[i].isDigit() || s[i] in ".eE+-")) i++
            if (start == i) throw IllegalArgumentException("Bad value")
            val text = s.substring(start, i)
            return text.toLongOrNull() ?: text.toDoubleOrNull()
                ?: throw IllegalArgumentException("Bad number $text")
        }
    }
}
