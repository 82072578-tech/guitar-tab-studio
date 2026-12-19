#!/usr/bin/env sh
# GuitarTab Studio 桌面版启动（POSIX）：依次尝试 GUITARTAB_PYTHONW / GT_PYTHONW / .venv / python3
set -u
GT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

GT_PYW=""
for gt_candidate in "${GUITARTAB_PYTHONW:-}" "${GT_PYTHONW:-}" "$GT_ROOT/.venv/bin/python"; do
    [ -n "$gt_candidate" ] || continue
    if [ -x "$gt_candidate" ] || command -v "$gt_candidate" >/dev/null 2>&1; then
        GT_PYW="$gt_candidate"
        break
    fi
done
if [ -z "$GT_PYW" ]; then
    for gt_candidate in python3 python; do
        if command -v "$gt_candidate" >/dev/null 2>&1; then
            GT_PYW="$gt_candidate"
            break
        fi
    done
fi
export PYTHONPATH="$GT_ROOT${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONUTF8=1
if [ -n "$GT_PYW" ]; then
    exec "$GT_PYW" "$GT_ROOT/desktop.py" "$@"
fi
echo "guitar-tab: 未找到 Python 桌面解释器，回退到 py.sh。" >&2
exec "$GT_ROOT/py.sh" "$GT_ROOT/desktop.py" "$@"
