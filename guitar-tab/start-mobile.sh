#!/usr/bin/env sh
# GuitarTab Studio 局域网模式（POSIX）：监听 0.0.0.0，手机使用横幅显示的局域网地址
set -eu
GT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "$GT_ROOT/py.sh" "$GT_ROOT/run.py" --lan "$@"
