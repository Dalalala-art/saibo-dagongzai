#!/bin/sh
# Run from a checkout. Never install dependencies or modify the login environment.
set -eu
umask 077
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
cd "$ROOT"
export PATH="$ROOT/.venv/bin:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
export CYBERSTUDIO_NODE_MODULES="${CYBERSTUDIO_NODE_MODULES:-$ROOT/node_modules}"
export NODE_PATH="$CYBERSTUDIO_NODE_MODULES"
export PYTHONDONTWRITEBYTECODE=1
PY="${CYBERSTUDIO_PYTHON:-python3}"
WORK="$ROOT/赛博打工崽/workbench"

case "${1:-}" in
  -h|--help)
    printf '%s\n' '用法  ./start.sh [--check | --build | --serve [--port 4899] [--data 目录] [--export 目录]]'
    exit 0 ;;
esac
if ! "$PY" -B -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    echo '需要 Python 3.11 或更新版本。可以用 CYBERSTUDIO_PYTHON 指定解释器路径。' >&2
    exit 1
fi

case "${1:-}" in
  --check) shift; exec "$PY" -B "$ROOT/doctor.py" "$@" ;;
  --build) shift; exec "$PY" -B "$WORK/macos/build.py" "$@" ;;
  --serve) shift ;;
  "") ;;
  *) echo '不认识这个参数，运行 ./start.sh --help 查看用法。' >&2; exit 2 ;;
esac
exec "$PY" -B "$WORK/server.py" --port 4899 "$@"
