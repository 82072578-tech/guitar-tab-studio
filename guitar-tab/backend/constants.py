# GuitarTab Studio 共享常量
"""轻量常量模块：只含分析采样率等基础值。

单独成模块的目的：``onset`` / ``pitch`` / ``chords`` / ``effects`` 只需要
``SR``，不应被迫导入 ``audio_io``（后者依赖 ffmpeg/subprocess），否则
Pyodide/Android 离线版无法复用这些模块。
"""

from __future__ import annotations

#: 统一分析采样率（SPEC.md §4.1）。
SR: int = 22050

#: 支持的乐器模式（木吉他/电吉他共用同一指法与 TAB 引擎）。
INSTRUMENTS: dict[str, str] = {
    "electric": "电吉他",
    "acoustic": "木吉他（原声）",
}
DEFAULT_INSTRUMENT: str = "electric"

__all__ = ["SR", "INSTRUMENTS", "DEFAULT_INSTRUMENT"]
