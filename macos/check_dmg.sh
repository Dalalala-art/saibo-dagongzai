#!/bin/bash
# Test what actually ships. Do not use tools from the host's Homebrew or Python.
set -euo pipefail
: "${STUDIO_DMG:?}" "${STUDIO_ARCH:?}" "${RUNNER_TEMP:?}"
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
unset PYTHONHOME PYTHONPATH VIRTUAL_ENV
export SAIBO_TEST_LOCAL_MEDIA=1 PYTHONNOUSERSITE=1
mount="$RUNNER_TEMP/mounted"
install="$RUNNER_TEMP/全新 安装"
app="$install/赛博打工崽.app"
mkdir -p "$mount" "$install"
hdiutil attach -readonly -noautoopen -nobrowse -quiet -mountpoint "$mount" "$STUDIO_DMG"
trap 'hdiutil detach -quiet "$mount"' EXIT
test "$(readlink "$mount/Applications")" = /Applications
ditto "$mount/赛博打工崽.app" "$app"
hdiutil detach -quiet "$mount"
trap - EXIT
source install/macos.sh
verify_app "$app" 1.3.0 "$STUDIO_ARCH"
cd "$app/Contents/Resources/studio"
python="$PWD/runtime/python/bin/python3"
"$python" -B tests/smoke.py
"$python" -B -X utf8 macos/start.py --verify
"$python" -B -X utf8 macos/start.py --verify-media
"$python" -B -X utf8 macos/start.py --verify-render
if ! "$python" -I -B -c 'import sys,subprocess;subprocess.run([sys.argv[1],"--smoke-test"],check=True,timeout=95)' "$app/Contents/MacOS/SaiboStudio"; then
    tail -40 "$HOME/Library/Application Support/SaiboStudio/launcher.log" || true
    exit 1
fi
codesign --verify --strict --verbose=2 "$app"
echo "Verified relocated app on $STUDIO_ARCH and sealed resources after launch."
# Only temporary applications on the hosted runner. No system installation.
if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
    "$python" -I -B macos/test_update.py
fi
