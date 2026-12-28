# GuitarTab Studio 纯样本转写流水线
"""``transcribe_samples``：PCM 样本 → 音符 → 指法 → TAB/分析（SPEC.md §4.5）。

与 :func:`backend.transcribe.transcribe_file` 的区别：本模块不接触文件与
ffmpeg，只接收已经解码/重采样好的单声道 ``float`` 样本。桌面/HTTP 服务通过
``transcribe_file`` 调用本模块；Pyodide 离线版直接把 Web Audio 解码后的
PCM 传入，因此手机端与桌面端共享同一套分析实现。

设计约束（与 transcribe.py 相同）：

- 返回 ``{"meta", "notes", "tab", "analysis"}``，不含 ``ok``；
- ``meta`` 键固定 17 个（含 ``instrument`` / ``instrument_label``），仅 ``elapsed_ms`` 允许非确定性；
- ``instrument`` 支持 ``electric``（电吉他，默认）与 ``acoustic``（木吉他原声）；两者共用
  同一套起音/音高/TAB/和弦实现，木吉他模式会在效果器分析中标注「原声参考」；
- 参数非法抛中文 ``ValueError``；
- 依赖 numpy + 标准库（不 import audio_io / subprocess，便于 WASM 环境）。
"""

from __future__ import annotations

import math
import numbers
import time

import numpy as np

from . import __version__
from .chords import detect_chords
from .constants import DEFAULT_INSTRUMENT, INSTRUMENTS
from .denoise import NOISE_REDUCTION_WARNING, reduce_noise_floor
from .effects import analyze_effects
from .onset import detect_onsets, estimate_tempo
from .pitch import MIN_NOTE_DURATION, extract_notes, extract_notes_with_contour
from .techniques import analyze_techniques
from .tab import (
    BPM_MAX,
    BPM_MIN,
    CAPO_MAX,
    DEFAULT_QUANTIZE,
    QUANTIZE_CHOICES,
    TUNINGS,
    assign_positions,
    tab_warnings,
    to_tab,
)

__all__ = ["ENGINES", "transcribe_samples"]

#: ``engine`` 参数可选值（SPEC.md §4.5 / §10.2）。
ENGINES: tuple[str, ...] = ("auto", "numpy", "basic_pitch")

#: 自动模式在缺少 basic-pitch 时的中文回退原因（SPEC.md §10.2）。
_FALLBACK_REASON = "未安装 basic-pitch，已回退 numpy 主路径"

_ERR_TUNING = "调弦取值必须为 " + "/".join(TUNINGS)
_ERR_CAPO_TYPE = f"变调夹必须为 0–{CAPO_MAX} 的整数"
_ERR_CAPO_RANGE = f"变调夹必须在 0–{CAPO_MAX} 品之间"
_ERR_QUANTIZE = "量化取值必须为 0/4/8/16/32"
_ERR_BPM = f"速度必须在 {BPM_MIN:.0f}–{BPM_MAX:.0f} BPM 之间"
_ERR_ENGINE = "引擎取值必须为 auto/numpy/basic_pitch"
_ERR_INSTRUMENT = "乐器取值必须为 electric/acoustic"
_ERR_SAMPLES = "音频样本不能为空"
_ERR_SR = "采样率必须为正整数"

#: 木吉他原声模式下效果器卡片的提示（非设备建模，仅启发式参考）。
_ACOUSTIC_EFFECT_SUMMARY = "木吉他原声模式：未做箱头/效果器建模，以下参数仅作音色参考。"
_ACOUSTIC_EFFECT_WARNING = "原声模式：效果器分析为启发式参考"


# ---------------------------------------------------------------------------
# 参数校验（SPEC.md §4.5 校验顺序）
# ---------------------------------------------------------------------------


def _validate_tuning(tuning) -> str:
    if not isinstance(tuning, str) or tuning not in TUNINGS:
        raise ValueError(_ERR_TUNING)
    return tuning


def _validate_capo(capo) -> int:
    if isinstance(capo, bool) or not isinstance(capo, numbers.Integral):
        raise ValueError(_ERR_CAPO_TYPE)
    value = int(capo)
    if not 0 <= value <= CAPO_MAX:
        raise ValueError(_ERR_CAPO_RANGE)
    return value


def _validate_quantize(quantize) -> int:
    if isinstance(quantize, bool) or not isinstance(quantize, numbers.Integral):
        raise ValueError(_ERR_QUANTIZE)
    value = int(quantize)
    if value not in QUANTIZE_CHOICES:
        raise ValueError(_ERR_QUANTIZE)
    return value


def _validate_bpm(bpm) -> float | None:
    if bpm is None:
        return None
    if isinstance(bpm, bool) or not isinstance(bpm, numbers.Real):
        raise ValueError(_ERR_BPM)
    value = float(bpm)
    if not math.isfinite(value) or not BPM_MIN <= value <= BPM_MAX:
        raise ValueError(_ERR_BPM)
    return value


def _validate_engine(engine) -> str:
    if not isinstance(engine, str) or engine not in ENGINES:
        raise ValueError(_ERR_ENGINE)
    return engine


def _validate_instrument(instrument) -> str:
    if not isinstance(instrument, str) or instrument not in INSTRUMENTS:
        raise ValueError(_ERR_INSTRUMENT)
    return instrument


def validate_params(
    tuning: str = "standard",
    capo: int = 0,
    quantize: int = DEFAULT_QUANTIZE,
    bpm: float | None = None,
    engine: str = "auto",
    instrument: str = DEFAULT_INSTRUMENT,
) -> tuple[str, int, int, float | None, str, str]:
    """按 SPEC §4.5 顺序校验参数，返回规范化后的六元组。"""

    return (
        _validate_tuning(tuning),
        _validate_capo(capo),
        _validate_quantize(quantize),
        _validate_bpm(bpm),
        _validate_engine(engine),
        _validate_instrument(instrument),
    )


# ---------------------------------------------------------------------------
# 可选增强引擎（SPEC.md §10.2；v1 未交付，缺失即回退）
# ---------------------------------------------------------------------------


def _engine_version(module) -> str:
    for attribute in ("VERSION", "__version__"):
        value = getattr(module, attribute, None)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return __version__


def _load_basic_pitch_engine():
    """返回可用的 ``backend.engine_basic_pitch`` 模块；不存在/不可用返回 ``None``。"""

    try:
        from . import engine_basic_pitch  # type: ignore[attr-defined]
    except Exception:  # ImportError（文件不存在）或模块内部导入失败
        return None
    try:
        if bool(engine_basic_pitch.available()):
            return engine_basic_pitch
    except Exception:
        return None
    return None


def _resolve_engine(engine: str) -> tuple[dict, object | None]:
    """按 §10.2 解析引擎，返回 ``(meta.engine, 增强引擎模块或 None)``。"""

    if engine == "numpy":
        return {"name": "numpy", "version": __version__, "fallback_reason": None}, None

    module = _load_basic_pitch_engine()
    if engine == "basic_pitch":
        if module is None:
            raise ValueError("未安装 basic-pitch 增强引擎（backend/engine_basic_pitch.py 不可用）")
        return {
            "name": "basic_pitch",
            "version": _engine_version(module),
            "fallback_reason": None,
        }, module

    # engine == "auto"：有增强引擎则用，否则回退 numpy 并记录中文原因。
    if module is not None:
        return {
            "name": "basic_pitch",
            "version": _engine_version(module),
            "fallback_reason": None,
        }, module
    return {
        "name": "numpy",
        "version": __version__,
        "fallback_reason": _FALLBACK_REASON,
    }, None


def _normalise_engine_notes(notes) -> list[dict]:
    """规范化增强引擎输出，保证满足 SPEC §2.1（升序、不重叠、最短时值）。"""

    if notes is None:
        return []
    if not isinstance(notes, (list, tuple)):
        raise ValueError("增强引擎返回的音符必须为列表")

    entries: list[dict] = []
    for order, note in enumerate(notes):
        if not isinstance(note, dict):
            raise ValueError("增强引擎返回的音符必须为对象")
        try:
            midi = int(note["midi"])
            start = float(note.get("start", 0.0))
            duration = float(note.get("duration", 0.0))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("增强引擎返回的音符字段非法") from exc
        if not 0 <= midi <= 127 or not math.isfinite(start) or start < 0.0:
            continue
        if not math.isfinite(duration) or duration < MIN_NOTE_DURATION:
            continue
        velocity = int(note.get("velocity", 90))
        confidence = float(note.get("confidence", 0.5))
        entries.append(
            {
                "order": order,
                "start": start,
                "duration": duration,
                "midi": midi,
                "velocity": max(1, min(127, velocity)),
                "confidence": max(0.0, min(1.0, confidence)),
            }
        )

    entries.sort(key=lambda item: (item["start"], item["order"]))
    cleaned: list[dict] = []
    for entry in entries:
        if cleaned and entry["start"] < cleaned[-1]["start"] + cleaned[-1]["duration"] - 1e-9:
            # 允许 1e-9 的浮点误差；真实重叠时裁剪前一个音符。
            allowed = entry["start"] - cleaned[-1]["start"]
            if allowed >= MIN_NOTE_DURATION - 1e-12:
                cleaned[-1]["duration"] = max(MIN_NOTE_DURATION, allowed)
            else:
                continue
        cleaned.append(
            {
                "start": float(entry["start"]),
                "duration": float(entry["duration"]),
                "midi": int(entry["midi"]),
                "velocity": int(entry["velocity"]),
                "confidence": float(entry["confidence"]),
            }
        )
    return cleaned


def _extract_notes_with_engine(samples, sr: int, module) -> tuple[list[dict], dict | None]:
    if module is None:
        notes, contour = extract_notes_with_contour(samples, sr=sr)
        return [dict(note) for note in notes], contour
    return _normalise_engine_notes(module.transcribe(samples, sr, MIN_NOTE_DURATION)), None


def _as_mono_float64(samples, sr):
    if samples is None:
        raise ValueError(_ERR_SAMPLES)
    array = np.asarray(samples)
    if array.size == 0:
        raise ValueError(_ERR_SAMPLES)
    array = array.reshape(-1)
    if not np.all(np.isfinite(array)):
        array = np.nan_to_num(array, nan=0.0, posinf=0.0, neginf=0.0)
    array = array.astype(np.float64, copy=False)
    if isinstance(sr, bool) or not isinstance(sr, numbers.Integral) or int(sr) <= 0:
        raise ValueError(_ERR_SR)
    return array, int(sr)


# ---------------------------------------------------------------------------
# 公共 API
# ---------------------------------------------------------------------------


def transcribe_samples(
    samples,
    sr: int,
    tuning: str = "standard",
    capo: int = 0,
    quantize: int = DEFAULT_QUANTIZE,
    bpm: float | None = None,
    engine: str = "auto",
    instrument: str = DEFAULT_INSTRUMENT,
    filename: str | None = None,
) -> dict:
    """把一维单声道 PCM 样本转写为音符、TAB 与实验性分析。

    参数
    ----
    samples:
        一维 PCM，采样率 ``sr``；任意实数 dtype，内部转 float64。
    sr:
        采样率；推荐 22050（与桌面/HTTP 一致）。
    instrument:
        ``electric``（电吉他，默认）或 ``acoustic``（木吉他原声）。
    filename:
        写入 ``meta.filename`` 的文件名（离线版传 ``"offline.wav"``）。

    返回与 :func:`backend.transcribe.transcribe_file` 完全相同的字典结构。
    """

    (
        tuning,
        capo,
        quantize,
        bpm_value,
        engine,
        instrument,
    ) = validate_params(tuning, capo, quantize, bpm, engine, instrument)
    sample_array, sr = _as_mono_float64(samples, sr)
    cleaned, denoise_info = reduce_noise_floor(sample_array, sr)

    engine_info, engine_module = _resolve_engine(engine)

    started = time.perf_counter()

    duration = float(sample_array.size) / float(sr)

    onset_result = detect_onsets(cleaned, sr=sr)
    onset_times = onset_result["times"]
    onset_count = int(onset_times.size)

    if bpm_value is None:
        tempo_bpm = float(estimate_tempo(onset_times, onset_result["strengths"]))
        tempo_source = "auto"
    else:
        tempo_bpm = float(bpm_value)
        tempo_source = "user"

    notes, pitch_contour = _extract_notes_with_engine(cleaned, sr, engine_module)

    positions = assign_positions(notes, tuning=tuning, capo=capo)
    warnings = tab_warnings(notes, tuning=tuning, capo=capo)
    tab = to_tab(
        notes,
        positions=positions,
        tuning=tuning,
        capo=capo,
        quantize=quantize,
        bpm=tempo_bpm,
    )

    # 效果器分析保留原始录音，底噪 / 噪声门参考才有意义。
    effects = analyze_effects(sample_array, sr=sr, bpm=tempo_bpm, instrument=instrument)
    if instrument == "acoustic":
        effects = dict(effects)
        # 可用结果由 analyze_effects 写出原声摘要；过短/静音时保留中文失败原因。
        if effects.get("available"):
            if "木吉他原声模式" not in str(effects.get("summary") or ""):
                effects["summary"] = _ACOUSTIC_EFFECT_SUMMARY
        warnings_effects = list(effects.get("warnings") or [])
        if _ACOUSTIC_EFFECT_WARNING not in warnings_effects:
            warnings_effects.append(_ACOUSTIC_EFFECT_WARNING)
        effects["warnings"] = warnings_effects
        if _ACOUSTIC_EFFECT_WARNING not in warnings:
            warnings.append(_ACOUSTIC_EFFECT_WARNING)

    techniques = analyze_techniques(
        cleaned,
        sr=sr,
        notes=notes,
        positions=positions,
        tab=tab,
        tuning=tuning,
        capo=capo,
        onset_result=onset_result,
        pitch_contour=pitch_contour,
    )

    analysis = {
        "chords": detect_chords(
            cleaned,
            sr=sr,
            duration=duration,
            bpm=tempo_bpm,
            tuning=tuning,
            capo=capo,
        ),
        "effects": effects,
        "techniques": techniques,
    }

    elapsed_ms = int(round((time.perf_counter() - started) * 1000.0))

    meta = {
        "filename": filename or "offline.wav",
        "duration": duration,
        "sr": int(sr),
        "samples": int(sample_array.size),
        "tempo_bpm": tempo_bpm,
        "tempo_source": tempo_source,
        "tuning": tuning,
        "tuning_label": tab["tuning_label"],
        "capo": capo,
        "quantize": quantize,
        "instrument": instrument,
        "instrument_label": INSTRUMENTS[instrument],
        "note_count": len(notes),
        "onset_count": onset_count,
        "warnings": warnings,
        "elapsed_ms": elapsed_ms,
        "engine": engine_info,
    }
    if denoise_info.get("applied") and NOISE_REDUCTION_WARNING not in warnings:
        warnings.append(NOISE_REDUCTION_WARNING)
    return {"meta": meta, "notes": notes, "tab": tab, "analysis": analysis}
