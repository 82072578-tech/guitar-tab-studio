#!/usr/bin/env sh
# GuitarTab Studio POSIX Python 启动器：优先 GUITARTAB_PYTHON / GT_PYTHON 与 .venv，
# 其次 python3 / python；必须能找到 numpy，否则给出安装提示。
set -u

GT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
GT_VERBOSE="${GUITARTAB_VERBOSE:-0}"

gt_check_python() {
    gt_candidate="$1"
    [ -n "$gt_candidate" ] || return 1
    if [ ! -x "$gt_candidate" ] && ! command -v "$gt_candidate" >/dev/null 2>&1; then
        return 1
    fi
    "$gt_candidate" -c "import numpy" >/dev/null 2>&1 || return 1
    if [ "$GT_VERBOSE" = "1" ]; then
        "$gt_candidate" -c "import sys, numpy; print('guitar-tab: Python', sys.version.split()[0], 'numpy', numpy.__version__, sys.executable)" >&2 || true
    fi
    return 0
}

GT_PY=""
for gt_candidate in "${GUITARTAB_PYTHON:-}" "${GT_PYTHON:-}" "$GT_ROOT/.venv/bin/python"; do
    if gt_check_python "$gt_candidate"; then
        GT_PY="$gt_candidate"
        break
    fi
done
if [ -z "$GT_PY" ]; then
    for gt_candidate in python3 python; do
        if gt_check_python "$gt_candidate"; then
            GT_PY="$gt_candidate"
            break
        fi
    done
fi
if [ -z "$GT_PY" ]; then
    echo "guitar-tab: 未找到带 numpy 的 Python 3.10+（No Python with numpy found）" >&2
    echo "guitar-tab: 请安装 Python 并运行 ./guitar-tab/setup_deps.sh，或设置 GUITARTAB_PYTHON。" >&2
    exit 9009
fi

export PYTHONPATH="$GT_ROOT${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONUTF8=1
exec "$GT_PY" "$@"
