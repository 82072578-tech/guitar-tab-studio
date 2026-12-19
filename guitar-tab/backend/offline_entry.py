# GuitarTab Studio 离线（Pyodide / Android）入口
"""Pyodide 端桥接：接受 JS 写入的 float32 PCM 文件，返回与 HTTP API 同构的 JSON。

JS 侧（``frontend/offline.js``）负责：

1. ``AudioContext.decodeAudioData`` 解码任意支持格式；
2. ``OfflineAudioContext`` 重采样为单声道 22050 Hz；
3. ``Float32Array`` 写入 ``/tmp/guitartab-offline.f32``；
4. 调用 :func:`transcribe_f32` 并解析返回的 JSON。

本模块只依赖 numpy + backend.pipeline，不 import audio_io / ffmpeg，
可直接在 Pyodide 中运行（Python 3.13 / numpy 2.2.5 已验证）。
"""

from __future__ import annotations

import json
import sys
import traceback

import numpy as np

from . import __version__
from .pipeline import transcribe_samples

__all__ = ["transcribe_f32", "status", "export_pdf"]

#: 与桌面/HTTP 一致的离线采样率。
OFFLINE_SR = 22050


def _runtime_versions() -> dict:
    """返回运行时版本信息（Pyodide 中可额外拿到 pyodide 版本）。"""

    versions = {
        "python": sys.version.split()[0],
        "pyodide": None,
    }
    try:
        import pyodide  # type: ignore[import-not-found]

        versions["pyodide"] = getattr(pyodide, "__version__", None)
    except Exception:  # noqa: BLE001 - 纯 CPython 下没有 pyodide
        versions["pyodide"] = None
    return versions


def status() -> str:
    """返回能力探测 JSON（供 JS 在加载阶段检查 numpy/版本）。"""

    runtime = _runtime_versions()
    return json.dumps(
        {
            "ok": True,
            "version": __version__,
            "python": runtime["python"],
            "pyodide": runtime["pyodide"],
            "numpy": np.__version__,
            "sr": OFFLINE_SR,
            "pdf": True,
        },
        ensure_ascii=False,
    )


def transcribe_f32(
    samples_path: str,
    sr: int = OFFLINE_SR,
    tuning: str = "standard",
    capo: int = 0,
    quantize: int = 16,
    bpm=None,
    instrument: str = "electric",
    filename: str = "offline.wav",
) -> str:
    """读取 float32 小端 PCM 文件并转写，返回 ``{"ok", "result"|"error"}`` JSON。"""

    try:
        with open(samples_path, "rb") as handle:
            payload = handle.read()
        if not payload:
            raise ValueError("音频样本为空")
        if len(payload) % 4:
            raise ValueError("音频样本长度必须为 float32 的整数倍")
        samples = np.frombuffer(payload, dtype="<f4").astype(np.float64)
        result = transcribe_samples(
            samples,
            int(sr),
            tuning=tuning,
            capo=int(capo),
            quantize=int(quantize),
            bpm=None if bpm is None else float(bpm),
            engine="numpy",
            instrument=instrument,
            filename=filename,
        )
        return json.dumps({"ok": True, "result": result}, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001 - 统一转为可读错误返回给 JS
        return json.dumps(
            {"ok": False, "error": str(exc), "traceback": traceback.format_exc()},
            ensure_ascii=False,
        )


def export_pdf(kind: str, result_json: str, filename: str = "") -> str:
    """离线端生成 PDF：``result_json`` 为转写结果 JSON，返回带 base64 的 JSON 字符串。"""

    try:
        if kind not in ("tab", "effects"):
            raise ValueError("PDF 类型必须为 tab/effects")
        result = json.loads(result_json)
        if not isinstance(result, dict):
            raise ValueError("结果必须为对象")
        from .pdf_export import export_pdf_b64

        payload = export_pdf_b64(kind, result, filename or None)
        return json.dumps(payload, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001 - 统一转为可读错误返回给 JS
        return json.dumps(
            {"ok": False, "error": str(exc), "traceback": traceback.format_exc()},
            ensure_ascii=False,
        )
