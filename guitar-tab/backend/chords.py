# -*- coding: utf-8 -*-
"""和弦解读（实验性）：谐波对消 chroma + 三音/七音判定 + 分段 + 常用吉他按法。

设计约束：

- 仅依赖标准库 + numpy，不下载模型；
- 输入 22050 Hz 单声道 float64 波形，输出确定（同输入同输出，无随机数）；
- 对单声部旋律只能推断"隐含和声"，对混音准确度有限，因此结果带 ``warnings``；
- 先检出基频再对消谐波，避免把五次谐波听成三音、把三和弦听成强力和弦；
- 返回结构（HTTP JSON）：

    {
      "available": true,
      "method": "chroma-template-v1",
      "key": {"name": "G 大调", "tonic": "G", "mode": "major", "confidence": 0.61},
      "segments": [{"start", "end", "name", "root", "quality", "confidence"}, ...],
      "progression": ["G", "D", "Em", "C"],
      "palette": [{"name", "root", "quality", "quality_label", "frets", "base_fret",
                    "capo", "tuning"}, ...],
      "confidence": 0.58,
      "warnings": [...]
    }

``segments[*].root`` 为 ``None`` 表示 N.C.（静音/无和弦）；``palette`` 最多 8 个，
``frets`` 为 6→1 弦的绝对品位（``-1`` 表示不弹）。
"""

from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

from .constants import SR
from .frames import bounded_frames

__all__ = ["detect_chords", "chord_diagram", "NOTE_NAMES", "QUALITY_LABELS"]

#: 12 个音级（C=0），与 MIDI 的 ``midi % 12`` 对齐。
NOTE_NAMES: tuple[str, ...] = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")

#: 和弦性质 → 中文说明。
QUALITY_LABELS: dict[str, str] = {
    "major": "大三和弦",
    "minor": "小三和弦",
    "7": "属七和弦",
    "m7": "小七和弦",
    "5": "强力和弦",
}

#: 和弦性质 → 名称后缀。
QUALITY_SUFFIX: dict[str, str] = {"major": "", "minor": "m", "7": "7", "m7": "m7", "5": "5"}

#: 常见开放和弦按法（6→1 弦绝对品位；``-1`` 不弹，``0`` 空弦）。仅标准调弦、capo=0。
_OPEN_SHAPES: dict[tuple[str, str], tuple[int, ...]] = {
    ("C", "major"): (-1, 3, 2, 0, 1, 0),
    ("G", "major"): (3, 2, 0, 0, 0, 3),
    ("D", "major"): (-1, -1, 0, 2, 3, 2),
    ("A", "major"): (-1, 0, 2, 2, 2, 0),
    ("E", "major"): (0, 2, 2, 1, 0, 0),
    ("F", "major"): (1, 3, 3, 2, 1, 1),
    ("B", "major"): (-1, 2, 4, 4, 4, 2),
    ("Am", "minor"): (-1, 0, 2, 2, 1, 0),
    ("Em", "minor"): (0, 2, 2, 0, 0, 0),
    ("Dm", "minor"): (-1, -1, 0, 2, 3, 1),
    ("Bm", "minor"): (-1, 2, 4, 4, 3, 2),
    ("Cm", "minor"): (-1, 3, 5, 5, 4, 3),
    ("Gm", "minor"): (3, 5, 5, 3, 3, 3),
    ("Fm", "minor"): (1, 3, 3, 1, 1, 1),
    ("A7", "7"): (-1, 0, 2, 0, 2, 0),
    ("B7", "7"): (-1, 2, 1, 2, 0, 2),
    ("C7", "7"): (-1, 3, 2, 3, 1, 0),
    ("D7", "7"): (-1, -1, 0, 2, 1, 2),
    ("E7", "7"): (0, 2, 0, 1, 0, 0),
    ("G7", "7"): (3, 2, 0, 0, 0, 1),
    ("Am7", "m7"): (-1, 0, 2, 0, 1, 0),
    ("Dm7", "m7"): (-1, -1, 0, 2, 1, 1),
    ("Em7", "m7"): (0, 2, 0, 0, 0, 0),
    ("Fmaj7", "major"): (-1, -1, 3, 2, 1, 0),
}

#: 可移动把位指法（6→1 弦相对品位；``-1`` 不弹）。E 型根音在第 6 弦，A 型在第 5 弦。
_E_SHAPES: dict[str, tuple[int, ...]] = {
    "major": (0, 2, 2, 1, 0, 0),
    "minor": (0, 2, 2, 0, 0, 0),
    "7": (0, 2, 0, 1, 0, 0),
    "m7": (0, 2, 0, 0, 0, 0),
    "5": (0, 2, 2, -1, -1, -1),
}
_A_SHAPES: dict[str, tuple[int, ...]] = {
    "major": (-1, 0, 2, 2, 2, 0),
    "minor": (-1, 0, 2, 2, 1, 0),
    "7": (-1, 0, 2, 0, 2, 0),
    "m7": (-1, 0, 2, 0, 1, 0),
    "5": (-1, 0, 2, 2, -1, -1),
}

#: 标准调弦空弦 MIDI（6→1 弦）。
_STANDARD_OPEN_MIDI = (40, 45, 50, 55, 59, 64)
_OPEN_E_PC = 4   # E
_OPEN_A_PC = 9   # A

#: 调性检测的 Krumhansl-Schmuckler 音级轮廓（C 为 0）。
_MAJOR_PROFILE = np.array(
    [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88],
    dtype=np.float64,
)
_MINOR_PROFILE = np.array(
    [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17],
    dtype=np.float64,
)

_CHROMA_FRAME = 4096
_CHROMA_HOP = 1024
_F0_MIN = 70.0
_F0_MAX = 720.0
_BASS_FMAX = 250.0
_CANCEL_HARMONICS = 6
_MAX_NOTES_PER_FRAME = 6
_SILENCE_RATIO = 0.06
_MAX_PALETTE = 8
_MAX_SEGMENTS = 400

_WARNING_BASE = "和弦检测为实验性启发式：对单声部旋律只能推断隐含和声，对多声部混音准确度有限。"


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return float(min(high, max(low, value)))


def _rounded(value: float, digits: int = 3) -> float:
    return float(round(float(value), digits))


@lru_cache(maxsize=4)
def _freq_axis(sr: int):
    """返回该采样率下的 FFT 频率轴。"""

    return np.fft.rfftfreq(_CHROMA_FRAME, 1.0 / float(sr))


def _parabolic_freq(magnitude: np.ndarray, index: int, sr: int) -> float:
    left = float(magnitude[index - 1])
    center = float(magnitude[index])
    right = float(magnitude[index + 1])
    denom = left - 2.0 * center + right
    delta = 0.0 if abs(denom) < 1e-12 else 0.5 * (left - right) / denom
    delta = float(min(0.5, max(-0.5, delta)))
    return (float(index) + delta) * float(sr) / float(_CHROMA_FRAME)


def _peak_indices(magnitude: np.ndarray, freqs: np.ndarray, fmin: float, fmax: float) -> np.ndarray:
    if magnitude.size < 5:
        return np.zeros(0, dtype=np.int64)
    interior = np.arange(2, magnitude.size - 2)
    mask = (
        (magnitude[interior] >= magnitude[interior - 1])
        & (magnitude[interior] >= magnitude[interior + 1])
        & (magnitude[interior] >= magnitude[interior - 2])
        & (freqs[interior] >= fmin)
        & (freqs[interior] <= fmax)
    )
    return interior[mask]


def _cancel_harmonics(residual: np.ndarray, f0: float, sr: int) -> None:
    nyquist = 0.5 * float(sr)
    for harmonic in range(1, _CANCEL_HARMONICS + 1):
        freq = f0 * harmonic
        if freq >= nyquist:
            break
        center = int(round(freq * _CHROMA_FRAME / float(sr)))
        width = 2 if harmonic == 1 else 2 + harmonic // 2
        low = max(0, center - width)
        high = min(residual.size, center + width + 1)
        residual[low:high] *= 0.05 if harmonic == 1 else 0.15


def _frame_chroma(magnitude: np.ndarray, freqs: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray]:
    """单帧：检出基频、对消谐波，得到全频/低音 chroma。"""

    chroma = np.zeros(12, dtype=np.float64)
    bass = np.zeros(12, dtype=np.float64)
    peak_max = float(magnitude.max()) if magnitude.size else 0.0
    if peak_max < 1e-12:
        return chroma, bass

    residual = np.array(magnitude, dtype=np.float64, copy=True)
    found: list[tuple[float, float, float]] = []
    floor = 0.10 * peak_max
    for _ in range(_MAX_NOTES_PER_FRAME):
        peaks = _peak_indices(residual, freqs, _F0_MIN, min(_F0_MAX, 0.45 * float(sr)))
        if peaks.size == 0:
            break
        best = int(peaks[int(np.argmax(residual[peaks]))])
        amp = float(residual[best])
        if amp < floor:
            break
        freq = _parabolic_freq(residual, best, sr)
        if freq <= 0.0:
            break
        midi = 69.0 + 12.0 * math.log2(freq / 440.0)
        if any(abs(midi - prev_midi) < 0.55 for prev_midi, _amp, _freq in found):
            residual[max(0, best - 2) : best + 3] = 0.0
            continue
        found.append((midi, amp, freq))
        _cancel_harmonics(residual, freq, sr)

    if not found:
        return chroma, bass
    max_amp = max(item[1] for item in found)
    for midi, amp, freq in found:
        if amp < 0.16 * max_amp:
            continue
        pitch_class = int(round(midi)) % 12
        weight = math.log1p(amp) / math.sqrt(max(freq, 80.0) / 110.0)
        chroma[pitch_class] += weight
        if freq <= _BASS_FMAX:
            bass[pitch_class] += weight
    return chroma, bass


def _normalize_chroma(chroma: np.ndarray) -> np.ndarray:
    total = float(chroma.sum())
    if total < 1e-12:
        return chroma
    return chroma / total


def _extract_frames(samples: np.ndarray, sr: int):
    """逐帧 chroma（单位化）、RMS 与帧中心时间。"""

    if samples.size == 0:
        return np.zeros(0), np.zeros((0, 12)), np.zeros(0)
    if samples.size < _CHROMA_FRAME:
        padded = np.zeros(_CHROMA_FRAME, dtype=np.float64)
        padded[: samples.size] = samples
        frames = padded.reshape(1, -1)
        count = 1
    else:
        count = 1 + (samples.size - _CHROMA_FRAME) // _CHROMA_HOP
        frames = bounded_frames(samples, _CHROMA_FRAME, _CHROMA_HOP, count)

    window = np.hanning(_CHROMA_FRAME)
    freqs = _freq_axis(int(sr))
    chromas = np.zeros((count, 12), dtype=np.float64)
    rms = np.zeros(count, dtype=np.float64)
    for index in range(count):
        raw = np.asarray(frames[index], dtype=np.float64)
        windowed = raw * window
        rms[index] = math.sqrt(float(np.mean(windowed * windowed)))
        magnitude = np.abs(np.fft.rfft(windowed))
        chroma, bass = _frame_chroma(magnitude, freqs, int(sr))
        chroma = _normalize_chroma(chroma)
        if float(bass.sum()) > 1e-12:
            chroma = _normalize_chroma(0.82 * chroma + 0.18 * _normalize_chroma(bass))
        chromas[index] = chroma

    centers = (np.arange(count, dtype=np.float64) * _CHROMA_HOP + _CHROMA_FRAME / 2.0) / float(sr)
    return centers, chromas, rms


def _match_chroma(chroma: np.ndarray):
    """返回（root_pc, quality, 得分, 次优得分）；全零 chroma 返回 ``None``。

    先要求根音足够强，再按三音/七音是否真正出现判定性质，避免把弱泄漏听成七和弦，
    也避免把已出现的三音忽略成强力和弦。
    """

    values = np.asarray(chroma, dtype=np.float64)
    total = float(values.sum())
    if total < 1e-9:
        return None
    values = values / total
    peak = float(values.max())
    ranked: list[tuple[float, int, str]] = []
    for root in range(12):
        root_value = float(values[root])
        fifth = float(values[(root + 7) % 12])
        major_third = float(values[(root + 4) % 12])
        minor_third = float(values[(root + 3) % 12])
        flat_seventh = float(values[(root + 10) % 12])
        major_seventh = float(values[(root + 11) % 12])
        if root_value < max(0.07, 0.22 * peak):
            continue
        third_floor = max(0.055, 0.18 * max(root_value, fifth))
        has_major = major_third >= third_floor and major_third >= minor_third + 0.025
        has_minor = minor_third >= third_floor and minor_third >= major_third + 0.025
        third = major_third if has_major else (minor_third if has_minor else 0.0)
        seventh_floor = max(0.06, 0.28 * third) if third > 0.0 else 1.0
        fifth_floor = max(0.05, 0.16 * root_value)
        has_seventh = (
            (has_major or has_minor)
            and fifth >= fifth_floor
            and flat_seventh >= seventh_floor
            and flat_seventh >= major_seventh + 0.015
            and flat_seventh >= 0.42 * third
            and flat_seventh <= root_value * 1.20
        )
        if has_major and has_seventh:
            quality, tones = "7", (0, 4, 7, 10)
        elif has_minor and has_seventh:
            quality, tones = "m7", (0, 3, 7, 10)
        elif has_major:
            quality, tones = "major", (0, 4, 7)
        elif has_minor:
            quality, tones = "minor", (0, 3, 7)
        else:
            quality, tones = "5", (0, 7)
        tone_pcs = {(root + interval) % 12 for interval in tones}
        mass = float(sum(values[pc] for pc in tone_pcs))
        leftover = max(0.0, 1.0 - mass)
        score = mass - 0.62 * leftover + 0.20 * root_value
        if quality in ("7", "m7"):
            score -= 0.04
            if flat_seventh < 0.08:
                score -= 0.08
        ranked.append((score, root, quality))
    if not ranked:
        root = int(np.argmax(values))
        return root, "5", float(values[root]), 0.0
    ranked.sort(reverse=True)
    best_score, best_root, best_quality = ranked[0]
    second = ranked[1][0] if len(ranked) > 1 else 0.0
    return best_root, best_quality, float(best_score), float(second)


def _segment_confidence(chroma: np.ndarray, root: int, quality: str, best: float, second: float) -> float:
    """把匹配得分与三音完整度映射到 0–1，避免正确和弦只给出一成多的置信。"""

    values = np.asarray(chroma, dtype=np.float64)
    total = float(values.sum())
    if total < 1e-9:
        return 0.0
    values = values / total
    intervals = {
        "major": (0, 4, 7),
        "minor": (0, 3, 7),
        "7": (0, 4, 7, 10),
        "m7": (0, 3, 7, 10),
        "5": (0, 7),
    }.get(quality, (0, 4, 7))
    mass = float(sum(values[(root + interval) % 12] for interval in intervals))
    margin = max(0.0, float(best) - float(second))
    third_bonus = 0.0
    if quality in ("major", "7"):
        third_bonus = min(1.0, float(values[(root + 4) % 12]) / 0.12)
    elif quality in ("minor", "m7"):
        third_bonus = min(1.0, float(values[(root + 3) % 12]) / 0.12)
    else:
        third_bonus = 0.55
    confidence = 0.42 * mass + 0.28 * min(1.0, margin / 0.18) + 0.18 * min(1.0, float(values[root]) / 0.18) + 0.12 * third_bonus
    return _clamp(confidence)


def _detect_key(chroma: np.ndarray):
    """Krumhansl 调性检测；能量过低返回 ``None``。"""

    if float(chroma.sum()) < 1e-9:
        return None
    global_chroma = chroma.astype(np.float64)
    best = None
    second = -1.0
    for mode, profile in (("major", _MAJOR_PROFILE), ("minor", _MINOR_PROFILE)):
        for tonic in range(12):
            expected = np.roll(profile, tonic)
            denominator = float(np.std(global_chroma) * np.std(expected))
            if denominator < 1e-12:
                continue
            corr = float(np.corrcoef(global_chroma, expected)[0, 1])
            if best is None or corr > best[2]:
                second = best[2] if best is not None else -1.0
                best = (mode, tonic, corr)
            elif corr > second:
                second = corr
    if best is None:
        return None
    mode, tonic, corr = best
    relative_tonic = (tonic + 9) % 12 if mode == "major" else (tonic + 3) % 12
    relative_mode = "minor" if mode == "major" else "major"
    nonrelative_second = -1.0
    for mode_name, profile in (("major", _MAJOR_PROFILE), ("minor", _MINOR_PROFILE)):
        for candidate in range(12):
            if candidate == tonic and mode_name == mode:
                continue
            if candidate == relative_tonic and mode_name == relative_mode:
                continue
            expected = np.roll(profile, candidate)
            denominator = float(np.std(global_chroma) * np.std(expected))
            if denominator < 1e-12:
                continue
            candidate_corr = float(np.corrcoef(global_chroma, expected)[0, 1])
            if candidate_corr > nonrelative_second:
                nonrelative_second = candidate_corr
    gap = max(0.0, corr - max(second, -1.0))
    separated = max(0.0, corr - max(nonrelative_second, -1.0))
    confidence = _clamp(0.40 + 0.38 * max(0.0, corr) + 0.70 * separated + 0.35 * gap)
    return {
        "name": NOTE_NAMES[tonic] + ("大调" if mode == "major" else "小调"),
        "tonic": NOTE_NAMES[tonic],
        "mode": mode,
        "confidence": _rounded(confidence, 2),
    }


def chord_diagram(root_pc: int, quality: str, capo: int = 0) -> dict:
    """生成一个和弦的六线按法图。

    ``frets`` 为 6→1 弦绝对品位（``-1`` 不弹，``0`` 空弦）；``base_fret`` 为图起始品，
    用于前端绘制 5 品窗口。对未知性质回退为 ``major``。
    """

    root_pc = int(root_pc) % 12
    quality = quality if quality in QUALITY_LABELS else "major"
    capo = int(max(0, min(12, capo)))
    root_name = NOTE_NAMES[root_pc]
    name = root_name + QUALITY_SUFFIX[quality]
    frets = None
    if capo == 0:
        open_shape = _OPEN_SHAPES.get((name, quality))
        if open_shape is not None or quality in ("major", "minor"):
            if open_shape is not None:
                frets = list(open_shape)

    if frets is None:
        candidates = []
        for open_pc, shapes in ((_OPEN_E_PC, _E_SHAPES), (_OPEN_A_PC, _A_SHAPES)):
            relative = (root_pc - open_pc - capo) % 12
            shape = shapes.get(quality, shapes["major"])
            candidate = [(-1 if offset < 0 else offset + relative + capo) for offset in shape]
            candidates.append(candidate)
        used = [value for value in candidates[0] if value > 0]
        used_a = [value for value in candidates[1] if value > 0]
        key_e = (max(used) if used else 99, sum(used))
        key_a = (max(used_a) if used_a else 99, sum(used_a))
        frets = candidates[0] if key_e <= key_a else candidates[1]

    positive = [value for value in frets if value > 0]
    base_fret = min(positive) if positive else 1
    if base_fret < 1:
        base_fret = 1
    return {
        "name": name,
        "root": root_name,
        "root_pc": root_pc,
        "quality": quality,
        "quality_label": QUALITY_LABELS[quality],
        "frets": [int(value) for value in frets],
        "base_fret": int(base_fret),
        "capo": capo,
        "tuning": "standard",
    }


def _empty_result(warning: str) -> dict:
    return {
        "available": False,
        "method": "chroma-template-v1",
        "key": None,
        "segments": [],
        "progression": [],
        "palette": [],
        "confidence": 0.0,
        "warnings": [warning],
    }


def _segment_count(duration: float, bpm: float | None) -> int:
    if bpm is not None and math.isfinite(float(bpm)) and 30.0 <= float(bpm) <= 300.0:
        beat = 60.0 / float(bpm)
    else:
        beat = 0.5
    segment = min(1.0, max(0.35, beat))
    return max(1, min(200, int(round(duration / segment))))


def detect_chords(
    samples,
    sr: int = SR,
    duration: float | None = None,
    bpm: float | None = None,
    tuning: str = "standard",
    capo: int = 0,
) -> dict:
    """从单声道波形估计分段和弦与常用按法（实验性）。

    参数 ``bpm`` 只影响分段长度；``tuning``/``capo`` 只影响按法图（按法统一以标准调弦
    绘制，capo 会改变把位）。
    """

    array = np.asarray(samples, dtype=np.float64)
    sr = int(sr)
    if duration is None:
        duration = float(array.size) / float(sr)
    duration = float(duration)
    if array.size == 0 or duration < 0.2:
        return _empty_result("音频过短或为空，无法进行和弦解读。")

    centers, chromas, rms = _extract_frames(array, sr)
    if centers.size == 0:
        return _empty_result("音频过短或为空，无法进行和弦解读。")

    reference = float(np.percentile(rms, 95))
    if reference < 1e-6:
        return _empty_result("音频近似静音，无法进行和弦解读。")

    count = _segment_count(duration, bpm)
    bounds = np.linspace(0.0, duration, count + 1)
    raw = []
    for index in range(count):
        start = float(bounds[index])
        end = float(bounds[index + 1])
        mask = (centers >= start) & (centers < end)
        if not bool(np.any(mask)):
            nearest = int(np.argmin(np.abs(centers - start)))
            mask = np.zeros(centers.size, dtype=bool)
            mask[nearest] = True
        seg_rms = float(np.mean(rms[mask]))
        chroma = chromas[mask].mean(axis=0)
        if seg_rms < _SILENCE_RATIO * reference:
            raw.append({"start": start, "end": end, "root": None, "quality": "none", "confidence": 0.0})
            continue
        match = _match_chroma(chroma)
        if match is None:
            raw.append({"start": start, "end": end, "root": None, "quality": "none", "confidence": 0.0})
            continue
        root, quality, best, second = match
        confidence = _segment_confidence(chroma, int(root), quality, best, second)
        raw.append(
            {
                "start": start,
                "end": end,
                "root": int(root),
                "quality": quality,
                "confidence": _rounded(confidence, 2),
            }
        )

    # 3 段多数平滑，抑制单个抖动段；N.C. 不参与平滑。
    smoothed = list(raw)
    for index in range(1, count - 1):
        left, right = raw[index - 1], raw[index + 1]
        if (
            raw[index]["root"] is not None
            and left["root"] == right["root"]
            and left["quality"] == right["quality"]
            and (raw[index]["root"] != left["root"] or raw[index]["quality"] != left["quality"])
        ):
            smoothed[index] = dict(raw[index], root=left["root"], quality=left["quality"])

    segments = []
    for entry in smoothed:
        if not segments:
            segments.append(dict(entry))
            continue
        last = segments[-1]
        if (
            last["root"] == entry["root"]
            and last["quality"] == entry["quality"]
            and abs(last["end"] - entry["start"]) < 1e-9
        ):
            last["end"] = entry["end"]
            last["confidence"] = _rounded(
                (float(last["confidence"]) + float(entry["confidence"])) / 2.0, 2
            )
        else:
            segments.append(dict(entry))

    for entry in segments:
        if entry["root"] is None:
            entry["name"] = "N.C."
        else:
            entry["name"] = NOTE_NAMES[entry["root"]] + QUALITY_SUFFIX[entry["quality"]]

    progression = []
    for entry in segments:
        if entry["root"] is None:
            continue
        if not progression or progression[-1] != entry["name"]:
            progression.append(entry["name"])

    palette = []
    seen = set()
    for entry in segments:
        if entry["root"] is None:
            continue
        key = (entry["root"], entry["quality"])
        if key in seen:
            continue
        seen.add(key)
        palette.append(chord_diagram(entry["root"], entry["quality"], capo=capo))
        if len(palette) >= _MAX_PALETTE:
            break

    key_info = _detect_key(chromas.mean(axis=0))
    detected = [entry for entry in segments if entry["root"] is not None]
    confidence = 0.0
    if detected:
        confidence = _rounded(float(np.mean([entry["confidence"] for entry in detected])), 2)

    warnings = [_WARNING_BASE]
    if not detected:
        warnings.append("未检测到足够和声信息：请确认音频不是静音，或改用和弦更清晰的片段。")
    if default_capo_note := (capo if capo else None):
        warnings.append(f"按法图按标准调弦 + capo {capo} 品绘制；其他调弦请自行平移把位。")

    return {
        "available": bool(detected),
        "method": "chroma-template-v1",
        "key": key_info,
        "segments": segments[:_MAX_SEGMENTS],
        "progression": progression[:_MAX_SEGMENTS],
        "palette": palette,
        "confidence": confidence,
        "warnings": warnings,
    }
