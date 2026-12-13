# GuitarTab Studio 转写流程编排（文件入口）
"""``transcribe_file``：音频文件 → 解码 → :func:`backend.pipeline.transcribe_samples`。

本模块只负责路径校验与音频解码（ffmpeg/wave），其余参数校验、起音/音高/
TAB/分析流水线全部在 :mod:`backend.pipeline`，从而让 Pyodide 离线版复用同一
实现。

设计约束（SPEC.md §4.5）：

- 返回 ``{"meta", "notes", "tab", "analysis"}``，不包含 ``ok``（由 HTTP 层添加）；
- ``meta`` 键固定为 17 个（含乐器字段），仅 ``elapsed_ms`` 允许非确定性；
- 参数非法抛 ``ValueError``（中文消息，HTTP 层映射为 400）；
- 空结果（无音符 / 全部不可弹）不抛异常，通过 ``meta.warnings`` 说明。
"""

from __future__ import annotations

from pathlib import Path

from .audio_io import SR, load_audio
from .pipeline import ENGINES, transcribe_samples, validate_params

__all__ = ["ENGINES", "transcribe_file"]

_ERR_PATH = "音频文件路径不能为空"


def transcribe_file(
    src_path: str,
    tuning: str = "standard",
    capo: int = 0,
    quantize: int = 16,
    bpm: float | None = None,
    engine: str = "auto",
    instrument: str = "electric",
) -> dict:
    """把音频文件转写成音符列表与六线 TAB（SPEC.md §4.5）。

    参数
    ----
    src_path:
        本地音频路径（wav/mp3/flac/m4a/ogg/webm）。
    tuning:
        调弦键，取值见 :data:`backend.tab.TUNINGS`。
    capo:
        变调夹品数，``0..12``。
    quantize:
        量化网格，``0/4/8/16/32``；只影响 TAB 渲染列（§7.3），音符保留原始时间。
    bpm:
        用户指定速度；``None`` 时由 :func:`backend.onset.estimate_tempo` 估计。
    engine:
        ``auto`` / ``numpy`` / ``basic_pitch``（§10.2）。
    instrument:
        ``electric``（电吉他，默认）或 ``acoustic``（木吉他原声）。

    返回
    ----
    ``{"meta": {...}, "notes": [...], "tab": {...}, "analysis": {...}}``；不含 ``ok``
    （HTTP 层添加）。``analysis`` 为实验性扩展：``chords``（和弦解读）与 ``effects``
    （效果器参数估计）。
    """

    # 保持旧入口的校验顺序：先参数、后路径（§4.5）。
    validate_params(tuning, capo, quantize, bpm, engine, instrument)

    if not isinstance(src_path, (str, Path)) or not str(src_path).strip():
        raise ValueError(_ERR_PATH)
    source = Path(src_path)

    samples, sr = load_audio(str(source), SR)

    return transcribe_samples(
        samples,
        sr,
        tuning=tuning,
        capo=capo,
        quantize=quantize,
        bpm=bpm,
        engine=engine,
        instrument=instrument,
        filename=source.name,
    )
