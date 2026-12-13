# GuitarTab Studio 帧视图工具
"""有界分帧视图：避免 ``sliding_window_view(...)[::hop]`` 在 wasm32 上
因“完整滑窗”的虚拟尺寸超过 2^31 字节而报错（Pyodide/Android 离线版）。

返回 ``(n_frames, frame)`` 的只读视图，元素总量为真实帧数 × 帧长，
不会包含被跳过的滑动窗口。
"""

from __future__ import annotations

import numpy as np

__all__ = ["bounded_frames"]


def bounded_frames(
    samples: np.ndarray,
    frame: int,
    hop: int,
    count: int | None = None,
) -> np.ndarray:
    """把一维样本切成 ``(count, frame)`` 的视图（只读，零拷贝）。"""

    array = np.ascontiguousarray(samples, dtype=np.float64).reshape(-1)
    if frame <= 0 or hop <= 0:
        raise ValueError("frame/hop 必须为正整数")
    if array.size < frame:
        return np.empty((0, frame), dtype=np.float64)
    total = 1 + (array.size - frame) // hop
    if count is not None:
        total = min(total, max(0, int(count)))
    if total <= 0:
        return np.empty((0, frame), dtype=np.float64)
    return np.lib.stride_tricks.as_strided(
        array,
        shape=(total, frame),
        strides=(hop * array.strides[0], array.strides[0]),
        writeable=False,
    )
