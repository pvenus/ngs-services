#!/bin/sh
# Build to a staging directory or the owner's Applications directory.
# This never changes OPS itself or the existing owner launcher.
set -eu
out=${1:?Specify an existing output directory}
case "$out" in /*) ;; *) exit 2 ;; esac
test -d "$out"
dest="$out/OPS 브라우저 연결.app"
test ! -e "$dest"
temporary=$(/usr/bin/mktemp -d "$out/.ops-browser-link.XXXXXXXX")
trap 'rm -rf "$temporary"' EXIT
src=$(cd "$(dirname "$0")" && pwd)
app="$temporary/OPS 브라우저 연결.app"
mkdir -p "$app/Contents/MacOS"
cat > "$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
 <key>CFBundleExecutable</key><string>ops-owner-browser-link</string>
 <key>CFBundleIdentifier</key><string>com.vinus.ops.owner-browser-link</string>
 <key>CFBundleName</key><string>OPS 브라우저 연결</string>
 <key>CFBundlePackageType</key><string>APPL</string>
 <key>CFBundleVersion</key><string>1</string>
 <key>LSUIElement</key><true/>
 <key>CFBundleURLTypes</key><array><dict>
  <key>CFBundleURLName</key><string>com.vinus.ops.owner-browser-link</string>
  <key>CFBundleTypeRole</key><string>Viewer</string>
  <key>CFBundleURLSchemes</key><array><string>vinus-ops-owner</string></array>
 </dict></array>
</dict></plist>
PLIST
/usr/bin/plutil -lint "$app/Contents/Info.plist" >/dev/null
sdk=${SDKROOT:-$(/usr/bin/xcrun --sdk macosx --show-sdk-path)}
/usr/bin/xcrun clang -isysroot "$sdk" -fobjc-arc -fno-modules -framework AppKit "$src/ops-owner-browser-link.m" \
    -o "$app/Contents/MacOS/ops-owner-browser-link"
/usr/bin/codesign --force --sign - "$app"
/usr/bin/codesign --verify --strict "$app"
mv "$app" "$dest"
printf '%s\n' "$dest"
