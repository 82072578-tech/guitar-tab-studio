# GuitarTab Studio 底噪抑制
"""导入 / 录音后、转写前的底噪抑制（numpy + 标准库）。

只处理两类常见采集噪声：

- 工频哼声：50/60 Hz 及其二次谐波；
- 宽带底噪：安静帧频谱平坦时做保守谱门。

干净的拾音 / 示例音频默认跳过，避免改写已经可用的转写结果。
效果器分析仍使用原始样本，以便「底噪 p2 / 噪声门参考」反映真实录音。
"""

from __future__ import annotations

import numpy as np

#: 写入 ``meta.warnings`` 的中文说明（不新增 meta 键）。
NOISE_REDUCTION_WARNING = "已做底噪抑制后再转写。"

_HUM_RATIO_MIN = 0.006
_HISS_FLATNESS_MIN = 0.45
_HISS_HIGH_LOW_MIN = 0.20
_FRAME = 1024
_HOP = 256
_GATE_FFT = 1024
_GATE_HOP = 256
_GATE_OVER = 1.45
_GATE_FLOOR = 0.14
_NOTCH_WIDTH_HZ = 2.4
_MAINS_HZ = (50.0, 60.0, 100.0, 120.0)


def _as_mono(samples) -> np.ndarray:
    array = np.asarray(samples, dtype=np.float64).reshape(-1)
    if array.size and not np.all(np.isfinite(array)):
        array = np.nan_to_num(array, nan=0.0, posinf=0.0, neginf=0.0)
    return array


def _hum_ratio(samples: np.ndarray, sr: int) -> float:
    if samples.size < 32 or sr <= 0:
        return 0.0
    window = np.hanning(samples.size)
    spec = np.abs(np.fft.rfft(samples * window))
    freqs = np.fft.rfftfreq(samples.size, 1.0 / float(sr))
    hum = 0.0
    for target in (50.0, 60.0):
        hum += float(spec[(freqs >= target - 1.5) & (freqs <= target + 1.5)].sum())
    reference = float(spec[(freqs >= 80.0) & (freqs <= 300.0)].sum()) + 1e-12
    return hum / reference


def _quiet_frame_stats(samples: np.ndarray, sr: int) -> dict[str, float]:
    empty = {"flatness": 0.0, "high_low": 0.0, "quiet_rms": 0.0}
    if samples.size < _FRAME or sr <= 0:
        return empty
    n_frames = 1 + (samples.size - _FRAME) // _HOP
    if n_frames < 4:
        return empty
    index = np.arange(_FRAME)[None, :] + _HOP * np.arange(n_frames)[:, None]
    frames = samples[index]
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    cutoff = float(np.percentile(rms, 20))
    quiet = frames[rms <= cutoff]
    if quiet.size == 0:
        return empty
    windowed = quiet * np.hanning(_FRAME)
    spec = np.abs(np.fft.rfft(windowed, axis=1)).mean(axis=0)
    freqs = np.fft.rfftfreq(_FRAME, 1.0 / float(sr))
    low = float(spec[(freqs >= 80.0) & (freqs <= 400.0)].mean()) + 1e-12
    high = float(spec[(freqs >= 2000.0) & (freqs <= min(8000.0, sr * 0.45))].mean()) + 1e-12
    geo = float(np.exp(np.mean(np.log(spec + 1e-12))))
    arith = float(np.mean(spec)) + 1e-12
    return {
        "flatness": geo / arith,
        "high_low": high / low,
        "quiet_rms": float(np.median(rms[rms <= cutoff])),
    }


def _notch_mains(samples: np.ndarray, sr: int) -> np.ndarray:
    spec = np.fft.rfft(samples)
    freqs = np.fft.rfftfreq(samples.size, 1.0 / float(sr))
    gain = np.ones_like(freqs)
    nyquist = sr * 0.5
    for target in _MAINS_HZ:
        if target >= nyquist:
            continue
        distance = np.abs(freqs - target)
        gain *= np.clip(distance / _NOTCH_WIDTH_HZ, 0.0, 1.0)
    restored = np.fft.irfft(spec * gain, n=samples.size)
    return restored.astype(np.float64, copy=False)


def _spectral_gate(samples: np.ndarray, sr: int) -> np.ndarray:
    n_fft = _GATE_FFT
    hop = _GATE_HOP
    if samples.size < n_fft or sr <= 0:
        return samples
    window = np.hanning(n_fft).astype(np.float64)
    pad = n_fft
    padded = np.pad(samples, (pad, pad))
    n_frames = 1 + (padded.size - n_fft) // hop
    if n_frames < 2:
        return samples
    index = np.arange(n_fft)[None, :] + hop * np.arange(n_frames)[:, None]
    frames = padded[index] * window
    spec = np.fft.rfft(frames, axis=1)
    mag = np.abs(spec)
    energy = mag.mean(axis=1)
    thresh = float(np.percentile(energy, 18))
    noise_frames = mag[energy <= thresh]
    noise = np.median(noise_frames if noise_frames.size else mag, axis=0)
    gain = np.clip(1.0 - _GATE_OVER * noise[None, :] / (mag + 1e-12), _GATE_FLOOR, 1.0)
    restored = np.fft.irfft(spec * gain, n=n_fft, axis=1) * window
    out = np.zeros(padded.size, dtype=np.float64)
    weight = np.zeros(padded.size, dtype=np.float64)
    window_sq = window * window
    for frame_index in range(n_frames):
        start = frame_index * hop
        out[start : start + n_fft] += restored[frame_index]
        weight[start : start + n_fft] += window_sq
    out /= np.maximum(weight, 1e-8)
    cleaned = out[pad : pad + samples.size]
    if cleaned.size < samples.size:
        cleaned = np.pad(cleaned, (0, samples.size - cleaned.size))
    return cleaned[: samples.size]


def reduce_noise_floor(samples, sr: int) -> tuple[np.ndarray, dict]:
    """抑制工频哼声与宽带底噪。

    返回 ``(cleaned, info)``。``info["applied"]`` 为真时，调用方应在
    ``meta.warnings`` 追加 :data:`NOISE_REDUCTION_WARNING`。
    干净音频原样返回，``applied`` 为假。
    """

    original = _as_mono(samples)
    info = {
        "applied": False,
        "hum": False,
        "hiss": False,
        "hum_ratio": 0.0,
        "hiss_flatness": 0.0,
    }
    if original.size == 0 or isinstance(sr, bool) or not isinstance(sr, (int, np.integer)) or int(sr) <= 0:
        return original, info
    sr = int(sr)
    hum_ratio = _hum_ratio(original, sr)
    hiss = _quiet_frame_stats(original, sr)
    info["hum_ratio"] = float(hum_ratio)
    info["hiss_flatness"] = float(hiss["flatness"])
    cleaned = original
    if hum_ratio >= _HUM_RATIO_MIN:
        cleaned = _notch_mains(cleaned, sr)
        info["hum"] = True
    if hiss["flatness"] >= _HISS_FLATNESS_MIN or hiss["high_low"] >= _HISS_HIGH_LOW_MIN:
        cleaned = _spectral_gate(cleaned, sr)
        info["hiss"] = True
    if not (info["hum"] or info["hiss"]):
        return original, info
    peak = float(np.max(np.abs(cleaned))) if cleaned.size else 0.0
    if peak > 1.0:
        cleaned = cleaned / peak
    info["applied"] = True
    return cleaned.astype(np.float64, copy=False), info


__all__ = ["NOISE_REDUCTION_WARNING", "reduce_noise_floor"]
