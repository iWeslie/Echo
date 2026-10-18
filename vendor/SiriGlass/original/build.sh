#!/bin/bash
# 一键构建并启动：./build.sh
# 需要：macOS 26+，Xcode 26+（含 macOS 26/27 SDK；NSGlassEffectView 需要）
set -euo pipefail
cd "$(dirname "$0")"

APP="build/SiriGlass.app"
rm -rf build
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

xcrun swiftc -O -wmo -swift-version 5 -parse-as-library \
  -target "$(uname -m)-apple-macos26.0" \
  Sources/*.swift \
  -o "$APP/Contents/MacOS/SiriGlass"

cp Info.plist "$APP/Contents/Info.plist"
codesign --force --sign - --entitlements SiriGlass.entitlements "$APP"

echo "✅ 构建完成：$APP"
[ "${NO_OPEN:-0}" = 1 ] || open "$APP"
