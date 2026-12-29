#!/usr/bin/env bash
# GX6 Sentinel — Android APK build without Gradle/Android Studio.
# Copyright (c) 2026 GeniusX6 (Adhip Pandey) — MIT licence
# Needs: JDK 17, Kotlin compiler, Android SDK platform 34 + build-tools 34.
# Env: JAVA_HOME, KOTLINC_HOME (or kotlinc on PATH), ANDROID_SDK_ROOT.
# Produces a debug-signed APK, plus a release-signed APK when the private
# release-keystore/ folder exists (see SIGNING.md — never commit it).
set -euo pipefail
cd "$(dirname "$0")"
# Default to the shared workspace toolchains when env is not set, so a
# plain ./build-apk.sh works in this workspace; env always wins.
TOOLCHAINS="$(cd ../.. 2>/dev/null && pwd)/.toolchains"
: "${ANDROID_SDK_ROOT:=$TOOLCHAINS/android-sdk}"
: "${JAVA_HOME:=$TOOLCHAINS/jdk-17.0.21.1+2}"
: "${KOTLINC:=$TOOLCHAINS/kotlinc/bin/kotlinc}"
export ANDROID_SDK_ROOT JAVA_HOME KOTLINC
# d8/apksigner/keytool need java on PATH; honour JAVA_HOME when given.
if [ -n "${JAVA_HOME:-}" ] && [ -x "$JAVA_HOME/bin/java" ]; then
  PATH="$JAVA_HOME/bin:$PATH"; export PATH
fi
VERSION_CODE=8
VERSION_NAME=2.4.0
BT="$ANDROID_SDK_ROOT/build-tools/34.0.0"
ANDROID_JAR="$ANDROID_SDK_ROOT/platforms/android-34/android.jar"
KOTLINC="${KOTLINC:-kotlinc}"
OUT="app/build/outputs/apk/debug"
WORK="app/build/manual"
mkdir -p "$OUT" "$WORK/res" "$WORK/classes" "$WORK/dex"

echo "== resources =="
"$BT/aapt2" compile --dir app/src/main/res -o "$WORK/res.zip"
sed 's|<manifest |<manifest package="com.geniusx6.watchtower" |' \
  app/src/main/AndroidManifest.xml > "$WORK/AndroidManifest.xml"
"$BT/aapt2" link -o "$WORK/unsigned.apk" -I "$ANDROID_JAR" \
  --manifest "$WORK/AndroidManifest.xml" \
  --java "$WORK/gen" --min-sdk-version 26 --target-sdk-version 34 \
  --version-code "$VERSION_CODE" --version-name "$VERSION_NAME" "$WORK/res.zip"

echo "== kotlin =="
find app/src/main/java "$WORK/gen" -name '*.kt' -o -name '*.java' > "$WORK/sources.txt"
"$KOTLINC" @"$WORK/sources.txt" -cp "$ANDROID_JAR" -d "$WORK/classes.jar"

echo "== dex =="
"$BT/d8" --lib "$ANDROID_JAR" --min-api 26 --output "$WORK/dex" "$WORK/classes.jar" \
  "$(dirname "$(dirname "$(readlink -f "$(command -v "$KOTLINC" || echo "$KOTLINC")")")")/lib/kotlin-stdlib.jar" 2>/dev/null \
  || "$BT/d8" --lib "$ANDROID_JAR" --min-api 26 --output "$WORK/dex" "$WORK/classes.jar" \
       "${KOTLIN_STDLIB:?set KOTLIN_STDLIB to kotlin-stdlib.jar}"

echo "== package =="
cp "$WORK/unsigned.apk" "$WORK/packaged.apk"
(cd "$WORK/dex" && zip -q ../packaged.apk classes.dex)
"$BT/zipalign" -f 4 "$WORK/packaged.apk" "$WORK/aligned.apk"

echo "== sign (debug key) =="
KS="$WORK/debug.keystore"
if [ ! -f "$KS" ]; then
  keytool -genkeypair -keystore "$KS" -storepass android -keypass android \
    -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 \
    -dname "CN=GeniusX6 (Adhip Pandey), O=GX6 Sentinel, C=AU" >/dev/null 2>&1
fi
"$BT/apksigner" sign --ks "$KS" --ks-pass pass:android --key-pass pass:android \
  --out "$OUT/app-debug.apk" "$WORK/aligned.apk"
"$BT/apksigner" verify --verbose "$OUT/app-debug.apk" | head -5 || true
"$BT/aapt2" dump badging "$OUT/app-debug.apk" | head -8 || true
ls -lh "$OUT/app-debug.apk"; sha256sum "$OUT/app-debug.apk"

if [ -f release-keystore/watchtower-release.keystore ] && [ -f release-keystore/keystore.properties ]; then
  echo "== sign (release key) =="
  PASS=$(sed -n 's/^keystore_password=//p' release-keystore/keystore.properties)
  REL="$OUT/watchtower-v$VERSION_NAME-release.apk"
  "$BT/apksigner" sign \
    --ks release-keystore/watchtower-release.keystore \
    --ks-pass "pass:$PASS" --key-pass "pass:$PASS" \
    --ks-key-alias watchtower \
    --out "$REL" "$WORK/aligned.apk"
  "$BT/apksigner" verify --print-certs "$REL" | head -6
  ls -lh "$REL"; sha256sum "$REL"
else
  echo "== release keystore not present; debug-signed APK only =="
  echo "   (see SIGNING.md — release key is private and never committed;"
  echo "    a debug-signed APK must never be published as a release)"
fi
