#!/usr/bin/env sh
# GuitarTab Studio 依赖安装/自检（POSIX）：venv + requirements + ffmpeg 提示
set -u
GT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

GT_BASE=""
for gt_candidate in "${GUITARTAB_PYTHON:-}" "${GT_PYTHON:-}" python3 python; do
    if [ -n "$gt_candidate" ] && { [ -x "$gt_candidate" ] || command -v "$gt_candidate" >/dev/null 2>&1; }; then
        GT_BASE="$gt_candidate"
        break
    fi
done
if [ -z "$GT_BASE" ]; then
    echo "guitar-tab: 未找到 Python 3.10+，请先安装 Python 并重试。" >&2
    exit 9009
fi

if [ ! -d "$GT_ROOT/.venv" ]; then
    echo "guitar-tab: 创建虚拟环境 .venv ..."
    "$GT_BASE" -m venv --system-site-packages "$GT_ROOT/.venv" || exit 1
fi
GT_VENV_PY="$GT_ROOT/.venv/bin/python"
if [ ! -x "$GT_VENV_PY" ]; then
    echo "guitar-tab: .venv 创建失败（$GT_VENV_PY 不存在）。" >&2
    exit 1
fi

if ! "$GT_VENV_PY" -c "import numpy" >/dev/null 2>&1; then
    if [ "${PIP_NO_INDEX:-0}" = "1" ]; then
        echo "guitar-tab: PIP_NO_INDEX=1，跳过在线安装；当前 numpy 不可用。" >&2
    else
        "$GT_VENV_PY" -m pip install --upgrade pip
        "$GT_VENV_PY" -m pip install -r "$GT_ROOT/requirements.txt" || exit 1
    fi
fi

export PYTHONPATH="$GT_ROOT${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONUTF8=1
"$GT_VENV_PY" -c "import sys, numpy; print('Python env ok:', sys.version.split()[0], 'numpy', numpy.__version__)" || exit 1
"$GT_VENV_PY" -c "import numpy, backend, tests; print('Python env ok: backend + tests importable')" || exit 1

GT_FFMPEG=$("$GT_VENV_PY" -c "from backend.audio_io import ffmpeg_path; print(ffmpeg_path() or '')" 2>/dev/null || true)
if [ -z "$GT_FFMPEG" ]; then
    echo "guitar-tab: 未找到 ffmpeg：mp3/m4a 解码不可用（WAV 仍可用）。"
    echo "guitar-tab: 请用系统包管理器安装（macOS: brew install ffmpeg；Debian/Ubuntu: sudo apt install ffmpeg），或设置 GUITARTAB_FFMPEG。"
else
    echo "guitar-tab: ffmpeg: $GT_FFMPEG"
fi
