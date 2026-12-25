#!/bin/bash
# This job only consumes the tracked public snapshot and the staged dependencies.
set -euo pipefail
: "${STUDIO_RUNTIME:?}" "${STUDIO_ARCH:?}" "${RUNNER_TEMP:?}"
test "$(uname -m)" = "$STUDIO_ARCH"
image="$RUNNER_TEMP/volume"
out="$RUNNER_TEMP/dist"
app="$image/赛博打工崽.app"
studio="$app/Contents/Resources/studio"
mkdir -p "$studio" "$out"
git archive HEAD | tar -xf - -C "$studio"
ditto "$STUDIO_RUNTIME" "$studio/runtime"
python="$studio/runtime/python/bin/python3"
"$python" -B macos/build_app.py "$app"
plutil -lint "$app/Contents/Info.plist"
version=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$app/Contents/Info.plist")
dmg="SaiboStudio-$version-macOS-$STUDIO_ARCH.dmg"
for bin in "$app/Contents/MacOS/SaiboStudio" "$studio/templates/medical-tablet/doctor_camera/observe" "$studio/runtime/metal/render" "$studio/runtime/updater/ApplyUpdate" "$python" "$studio/runtime/node/bin/node" "$studio/runtime/codex/codex"; do
    lipo "$bin" -verify_arch "$STUDIO_ARCH"
done
codesign --force --sign - "$studio/runtime/updater/ApplyUpdate"
codesign --force --sign - "$app"
codesign --verify --strict --verbose=2 "$app"
cp "$app/Contents/Resources/Studio.icns" "$image/.VolumeIcon.icns"
xcrun SetFile -a C "$image"
ln -s /Applications "$image/Applications"
# Give hdiutil a second chance if Spotlight has just opened the new mount.
for attempt in 1 2 3; do
    if hdiutil create -quiet -ov -volname '赛博打工崽' -srcfolder "$image" \
      -format UDZO -imagekey zlib-level=4 -fs HFS+ "$out/$dmg"; then
        break
    fi
    (( attempt < 3 )) || exit 1
    sleep 6
done
cd "$out"
hdiutil verify -quiet "$dmg"
shasum -a 256 "$dmg" | tee "$dmg.sha256"
du -h "$dmg"
echo "STUDIO_DMG=$out/$dmg" >> "$GITHUB_ENV"
