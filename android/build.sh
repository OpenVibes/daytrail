#!/usr/bin/env bash
# Build the Daytrail Android app.
#   ./build.sh test      JVM unit tests
#   ./build.sh debug     debug APK (test hooks on)  -> dist/Daytrail-<ver>-debug.apk
#   ./build.sh release   tests + signed release APK -> dist/Daytrail-<ver>.apk
set -euo pipefail
cd "$(dirname "$0")"
export JAVA_HOME="${JAVA_HOME:-$HOME/.local/opt/jdk-21}"
export PATH="$JAVA_HOME/bin:$PATH"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Android/Sdk}"
export GRADLE_USER_HOME="${GRADLE_USER_HOME:-$PWD/.gradle-home}"   # caches live in the project folder unless set
export ANDROID_USER_HOME="$PWD/.android"
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR" "$ANDROID_USER_HOME"
GRADLE="${GRADLE:-$HOME/.local/opt/gradle-8.11.1/bin/gradle}"
[ -x "$GRADLE" ] || GRADLE=./gradlew
VERSION=$(sed -n 's/.*versionName = "\(.*\)"/\1/p' app/build.gradle.kts)
mkdir -p dist
case "${1:-}" in
  test)    "$GRADLE" --no-daemon -q :app:testDebugUnitTest && echo "unit tests passed" ;;
  debug)   "$GRADLE" --no-daemon -q :app:assembleDebug
           cp app/build/outputs/apk/debug/app-debug.apk "dist/Daytrail-$VERSION-debug.apk"
           echo "dist/Daytrail-$VERSION-debug.apk" ;;
  release) [ -f keystore/keystore.properties ] || { echo "missing keystore/keystore.properties"; exit 1; }
           "$GRADLE" --no-daemon -q :app:testDebugUnitTest :app:assembleRelease
           cp app/build/outputs/apk/release/app-release.apk "dist/Daytrail-$VERSION.apk"
           "$ANDROID_HOME/build-tools/35.0.0/apksigner" verify "dist/Daytrail-$VERSION.apk"
           echo "dist/Daytrail-$VERSION.apk" ;;
  *) echo "usage: $0 test|debug|release"; exit 2 ;;
esac
