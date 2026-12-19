#!/usr/bin/env sh
# GuitarTab Studio 本地网页版启动（POSIX）：默认 http://127.0.0.1:8765
set -eu
GT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "$GT_ROOT/py.sh" "$GT_ROOT/run.py" "$@"
