#!/bin/bash
# Staging only. No system-wide installation or changes to the login shell.
set -euo pipefail
arch="$(uname -m)"
dest="${STUDIO_RUNTIME:?Set the staging path}"
case "$arch" in
  arm64) pyarch=aarch64; pysha=608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255
         cxsha=831d567bcae971710c6f8ea876dc25c386d25b1f4c9149fad421e506ab5ade8a; jsarch=arm64 ;;
  x86_64) pyarch=x86_64; pysha=c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995
          cxsha=5254d568880ea6a8d255db68bd43d8e31e92a99e8b48514e23c5f3229a8beb9b; jsarch=x64 ;;
  *) exit 1 ;;
esac
[[ ! -e "$dest" ]]
work="$(mktemp -d)"
mkdir -p "$dest"/{codex,notices,node}
cd "$work"
fetch() {
    curl --proto '=https' --proto-redir '=https' --retry 3 --retry-all-errors -fsSL "$1" -o "$2"
    if [ "$#" -eq 3 ]; then
        [[ "$3" =~ ^[0-9a-f]{64}$ ]]
        printf '%s  %s\n' "$3" "$2" | shasum -a 256 --check
    fi
}
py="cpython-3.12.16%2B20261215-$pyarch-apple-darwin-install_only_stripped.tar.gz"
fetch "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/$py" python.tar.gz "$pysha"
tar -xzf python.tar.gz -C "$dest"
python="$dest/python/bin/python3"
"$python" -I -m pip install -q --no-cache-dir --no-compile --disable-pip-version-check --only-binary=:all: \
  numpy==2.2.6 'pillow>=11,<13' 'faster-whisper>=1.2,<2' 'av>=14,<18' 'onnxruntime==1.22.1' certifi
"$python" -I -m pip freeze --all > "$dest/notices/python-wheels.txt"
"$python" -I -c 'import faster_whisper, av, ctranslate2, onnxruntime, certifi, numpy, PIL;print(ctranslate2.__version__, av.__version__, onnxruntime.__version__)'
# Use only the versioned official tarball. Runner/Homebrew installations may not relocate.
nv=v22.22.0
js="node-$nv-darwin-$jsarch.tar.gz"
fetch "https://nodejs.org/dist/$nv/SHASUMS256.txt" node.txt
fetch "https://nodejs.org/dist/$nv/$js" "$js" "$(awk -v f="$js" '$2==f{print $1}' node.txt)"
tar -xzf "$js" -C "$dest/node" --strip-components=1 "node-$nv-darwin-$jsarch/bin/node" "node-$nv-darwin-$jsarch/LICENSE"
export PATH="$dest/node/bin:$PATH"
npm install --prefix "$dest/node" --no-fund --no-audit --ignore-scripts playwright@1.60.0
export PLAYWRIGHT_BROWSERS_PATH="$dest/browser"
node "$dest/node/node_modules/playwright/cli.js" install chromium --only-shell
# Playwright writes the builder location in its download cache; it isn't needed at runtime.
"$python" -I -c 'import os,pathlib; [p.unlink() for p in (pathlib.Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"])/".links").glob("*") if p.is_file()]'
fetch "https://github.com/openai/codex/releases/download/rust-v0.180.0/codex-$pyarch-apple-darwin.tar.gz" codex.tar.gz "$cxsha"
tar -xzf codex.tar.gz
cp "codex-$pyarch-apple-darwin" "$dest/codex/codex"
for name in LICENSE NOTICE; do
    fetch "https://raw.githubusercontent.com/openai/codex/rust-v0.180.0/$name" "$dest/notices/Codex-$name.txt"
done
"$dest/codex/codex" --version
du -sh "$dest"/*
