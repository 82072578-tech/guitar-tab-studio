# -*- coding: utf-8 -*-
"""吉他指法细化与技巧识别（实验性，纯标准库 + 可选 numpy）。

输出挂载在转写结果的 ``analysis["techniques"]``（不改动既有冻结键），包含：

- 声学技巧识别：滑音上行/下行（``/`` ``\\``）、击弦（``h``）、勾弦（``p``）、
  推弦（``b``）、揉弦（``~``）、闷音（``PM``）；
- 技巧感知细化指法：同弦对齐（确保滑音/击勾弦在物理同一根弦上完成）、
  左手 4 品把位框（``hand_pos`` / ``hand_span``）、换把标记（``shift``）与
  手指分配（0=空弦、1=食指、2=中指、3=无名指、4=小指）；
- 3 字符格宽对齐的技巧标注六线 TAB（``annotated_ascii``）。

兼容纯 Python 列表输入与 Pyodide WASM，无随机数、不修改输入对象。
"""

from __future__ import annotations

import math
from typing import Any, Final

try:  # pragma: no cover - numpy 缺失时自动回退纯 Python 实现
    import numpy as np  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]

from .constants import SR
from .tab import CELL_WIDTH, EMPTY_CELL, MAX_FRET, TUNINGS

TECHNIQUE_TYPES: Final[tuple[str, ...]] = (
    "hammer_on",
    "pull_off",
    "slide_up",
    "slide_down",
    "bend",
    "vibrato",
    "palm_mute",
)

TECHNIQUE_META: Final[dict[str, dict[str, str]]] = {
    "hammer_on": {"label": "击弦", "symbol": "h", "family": "legato"},
    "pull_off": {"label": "勾弦", "symbol": "p", "family": "legato"},
    "slide_up": {"label": "上滑音", "symbol": "/", "family": "slide"},
    "slide_down": {"label": "下滑音", "symbol": "\\", "family": "slide"},
    "bend": {"label": "推弦", "symbol": "b", "family": "pitch"},
    "vibrato": {"label": "揉弦", "symbol": "~", "family": "pitch"},
    "palm_mute": {"label": "闷音", "symbol": "PM", "family": "articulation"},
}

FINGER_LABELS: Final[dict[int, str]] = {
    0: "空弦",
    1: "食指",
    2: "中指",
    3: "无名指",
    4: "小指",
}

METHOD_NAME: Final[str] = "contour-fingering-v1"
_MAX_ANCHOR: Final[int] = max(1, MAX_FRET - 3)
_TRANSITION_ORDER: Final[tuple[str, ...]] = (
    "slide_up",
    "slide_down",
    "hammer_on",
    "pull_off",
)


# ---------------------------------------------------------------------------
# 基础数学与安全转换工具
# ---------------------------------------------------------------------------


def _to_float_list(values: Any) -> list[float]:
    if values is None:
        return []
    if np is not None and isinstance(values, np.ndarray):
        return [float(v) for v in values.reshape(-1).tolist()]
    if isinstance(values, (list, tuple)):
        out: list[float] = []
        for item in values:
            try:
                out.append(float(item))
            except (TypeError, ValueError):
                out.append(0.0)
        return out
    try:
        return [float(v) for v in values]
    except TypeError:
        return []


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[mid]
    return 0.5 * (ordered[mid - 1] + ordered[mid])


def _freq_to_midi(freq: float) -> float:
    if freq <= 0.0 or not math.isfinite(freq):
        return -1.0
    return 69.0 + 12.0 * math.log2(freq / 440.0)


def _clamp_int(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def _clamp_float(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def _open_midis(tuning: str) -> tuple[int, ...]:
    spec = TUNINGS.get(tuning) or TUNINGS["standard"]
    return tuple(int(m) for m in spec["midi"])


def _same_string_pairs(
    m1: int,
    m2: int,
    open_midi: tuple[int, ...],
    capo: int,
    max_fret: int = MAX_FRET,
) -> list[tuple[int, int, int]]:
    pairs: list[tuple[int, int, int]] = []
    for string_num in range(1, 7):
        open_pitch = open_midi[string_num - 1] + capo
        f1 = m1 - open_pitch
        f2 = m2 - open_pitch
        if 0 <= f1 <= max_fret and 0 <= f2 <= max_fret:
            pairs.append((string_num, f1, f2))
    return pairs


def _slice_rms_and_hf(
    samples: Any,
    sr: int,
    start_s: float,
    end_s: float,
) -> tuple[float, float, float]:
    """返回 ``(early_rms, late_rms, hf_ratio)``，用于闷音判定。"""
    if samples is None or sr <= 0:
        return 0.0, 0.0, 1.0
    n_total = int(samples.size) if (np is not None and isinstance(samples, np.ndarray)) else len(samples)
    if n_total <= 0:
        return 0.0, 0.0, 1.0

    def _window(a_s: float, b_s: float) -> list[float]:
        lo = max(0, int(round(a_s * sr)))
        hi = min(n_total, int(round(b_s * sr)))
        if hi <= lo:
            return []
        if np is not None and isinstance(samples, np.ndarray):
            return [float(v) for v in samples[lo:hi].tolist()]
        return [float(v) for v in samples[lo:hi]]

    def _rms(seg: list[float]) -> float:
        if not seg:
            return 0.0
        return math.sqrt(sum(v * v for v in seg) / len(seg))

    early = _window(start_s, start_s + 0.03)
    late = _window(start_s + 0.06, start_s + 0.11)
    if len(early) < 16 or len(late) < 20:
        return 0.0, 0.0, 1.0
    early_rms = _rms(early)
    late_rms = _rms(late)

    body = _window(start_s, min(end_s, start_s + 0.11))
    if len(body) < 32:
        return early_rms, late_rms, 1.0

    if np is not None:
        arr = np.asarray(body, dtype=np.float64)
        win = np.hanning(arr.size)
        spec = np.abs(np.fft.rfft(arr * win))
        power = spec * spec
        total_p = float(np.sum(power))
        if total_p <= 1e-18:
            return early_rms, late_rms, 1.0
        freqs = np.fft.rfftfreq(arr.size, 1.0 / float(sr))
        hf_p = float(np.sum(power[freqs > 2200.0]))
        return early_rms, late_rms, hf_p / total_p

    # 纯 Python 回退：用一阶差分能量比近似高频能量占比。
    body_rms = _rms(body)
    if body_rms <= 1e-12:
        return early_rms, late_rms, 1.0
    diff_sq = 0.0
    for idx in range(1, len(body)):
        d = body[idx] - body[idx - 1]
        diff_sq += d * d
    diff_rms = math.sqrt(diff_sq / max(1, len(body) - 1))
    hf_ratio = _clamp_float((diff_rms / body_rms) / 4.4, 0.0, 1.0)
    return early_rms, late_rms, hf_ratio


def _voiced_frames_in_window(
    times: list[float],
    freqs: list[float],
    confidence: list[float],
    start_s: float,
    end_s: float,
    min_conf: float = 0.45,
) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    count = min(len(times), len(freqs), len(confidence))
    for i in range(count):
        t = times[i]
        if t < start_s - 1e-6:
            continue
        if t > end_s + 1e-6:
            break
        f = freqs[i]
        if f <= 0.0 or confidence[i] < min_conf:
            continue
        m = _freq_to_midi(f)
        if m > 0.0:
            out.append((t, m))
    return out


# ---------------------------------------------------------------------------
# 单音与过渡技巧声学识别
# ---------------------------------------------------------------------------


def _detect_bend(
    frames: list[tuple[float, float]],
    start_s: float,
    duration_s: float,
    fret: int,
) -> dict[str, Any] | None:
    if duration_s < 0.14 or fret < 1 or len(frames) < 5:
        return None
    head_count = max(1, len(frames) // 4)
    m_start = _median([m for _, m in frames[:head_count]])
    candidates = [(t, m) for t, m in frames if t >= start_s + 0.04]
    if not candidates:
        return None
    peak_t, m_peak = max(candidates, key=lambda item: item[1])
    rise = m_peak - m_start
    if not (0.75 <= rise <= 3.5):
        return None
    bend_semitones = round(rise * 2.0) / 2.0
    if bend_semitones < 0.5:
        bend_semitones = 0.5
    tail_frames = frames[-min(3, len(frames)):]
    m_end = _median([m for _, m in tail_frames])
    released = m_end <= m_start + 0.35 and peak_t < (start_s + duration_s - 0.03)
    reason = (
        f"推弦并释放（约 +{bend_semitones:g} 半音）"
        if released
        else f"音高连续上扬约 +{bend_semitones:g} 半音"
    )
    meta = TECHNIQUE_META["bend"]
    return {
        "type": "bend",
        "label": meta["label"],
        "symbol": meta["symbol"],
        "confidence": round(min(0.95, 0.55 + 0.12 * min(rise, 2.5)), 3),
        "reason": reason,
        "bend_semitones": bend_semitones,
    }


def _detect_vibrato(
    frames: list[tuple[float, float]],
    fret: int,
    duration_s: float,
) -> dict[str, Any] | None:
    if duration_s < 0.24 or fret < 1 or len(frames) < 10:
        return None
    lo = int(len(frames) * 0.15)
    hi = int(len(frames) * 0.90)
    mid_frames = frames[lo:hi]
    if len(mid_frames) < 6:
        return None
    ts = [t for t, _ in mid_frames]
    span = ts[-1] - ts[0]
    if span <= 0.08:
        return None
    m_med = _median([m for _, m in mid_frames])
    cents = [(m - m_med) * 100.0 for _, m in mid_frames]

    # 线性去漂移，防止轻微滑音或音准下滑干扰揉弦周期统计。
    t0 = ts[0]
    xs = [t - t0 for t in ts]
    x_mean = sum(xs) / len(xs)
    y_mean = sum(cents) / len(cents)
    denom = sum((x - x_mean) ** 2 for x in xs)
    slope = 0.0 if denom <= 1e-12 else sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, cents)) / denom
    intercept = y_mean - slope * x_mean
    detrended = [y - (slope * x + intercept) for x, y in zip(xs, cents)]

    p2p = max(detrended) - min(detrended)
    std = math.sqrt(sum(v * v for v in detrended) / len(detrended))
    if not (25.0 <= p2p <= 200.0) or std < 12.0:
        return None

    crossings = 0
    prev_sign = 0
    for val in detrended:
        if val > 8.0:
            sign = 1
        elif val < -8.0:
            sign = -1
        else:
            continue
        if prev_sign != 0 and sign != prev_sign:
            crossings += 1
        prev_sign = sign
    if crossings < 4:
        return None

    rate_hz = (crossings / 2.0) / span
    if not (3.2 <= rate_hz <= 9.0):
        return None
    meta = TECHNIQUE_META["vibrato"]
    return {
        "type": "vibrato",
        "label": meta["label"],
        "symbol": meta["symbol"],
        "confidence": round(min(0.94, 0.52 + 0.06 * min(crossings, 6)), 3),
        "reason": f"音高周期波动约 {rate_hz:.1f} Hz（峰谷 {p2p:.0f} 音分）",
        "vibrato_hz": round(rate_hz, 2),
    }


def _detect_palm_mute(
    samples: Any,
    sr: int,
    start_s: float,
    duration_s: float,
) -> dict[str, Any] | None:
    if samples is None or duration_s > 0.38 or sr <= 0:
        return None
    early_rms, late_rms, hf_ratio = _slice_rms_and_hf(samples, sr, start_s, start_s + duration_s)
    if early_rms < 0.01:
        return None
    decay_ratio = late_rms / max(early_rms, 1e-12)
    if decay_ratio > 0.28 or hf_ratio > 0.14:
        return None
    meta = TECHNIQUE_META["palm_mute"]
    return {
        "type": "palm_mute",
        "label": meta["label"],
        "symbol": meta["symbol"],
        "confidence": round(min(0.9, 0.55 + 0.35 * (1.0 - decay_ratio / 0.28)), 3),
        "reason": f"起音快衰减（比值 {decay_ratio:.2f}）且高频占比低（{hf_ratio * 100:.0f}%）",
    }


def _detect_slide(
    frames: list[tuple[float, float]],
    m1: int,
    m2: int,
) -> tuple[str, float, str] | None:
    delta = m2 - m1
    abs_delta = abs(delta)
    if delta == 0 or abs_delta > 12 or len(frames) < 3:
        return None
    sign = 1.0 if delta > 0 else -1.0
    ts = [t for t, _ in frames]
    ms = [m for _, m in frames]
    if ts[-1] - ts[0] < 0.03:
        return None

    low_m = min(m1, m2) + 0.25
    high_m = max(m1, m2) - 0.25
    intermediate = [m for m in ms if low_m < m < high_m]

    good_steps = 0
    total_steps = max(1, len(ms) - 1)
    for idx in range(len(ms) - 1):
        if sign * (ms[idx + 1] - ms[idx]) >= -0.15:
            good_steps += 1
    mono_ratio = good_steps / total_steps

    # 取方向上最大单调跨度，容忍过渡窗两端略带稳态平台。
    running_ext = ms[0]
    best_span = 0.0
    for val in ms[1:]:
        if (sign > 0 and val < running_ext) or (sign < 0 and val > running_ext):
            running_ext = val
        excursion = sign * (val - running_ext)
        if excursion > best_span:
            best_span = excursion
    net_span = sign * (ms[-1] - ms[0])
    slide_span = max(best_span, net_span)

    min_span = max(0.65, 0.45 * abs_delta)
    if slide_span < min_span or mono_ratio < 0.70 or not intermediate:
        return None

    tech_type = "slide_up" if delta > 0 else "slide_down"
    direction = "上滑" if delta > 0 else "下滑"
    conf = min(0.95, 0.56 + 0.18 * mono_ratio + 0.08 * min(len(intermediate), 3) / 3.0)
    reason = f"过渡窗内连续{direction}约 {slide_span:.1f} 半音（单调占比 {mono_ratio * 100:.0f}%）"
    return tech_type, round(conf, 3), reason


def _local_attack_stats(
    onset_times: list[float],
    onset_strengths: list[float],
    times: list[float],
    rms: list[float],
    prev_end: float,
    curr_start: float,
) -> tuple[float, float, float, bool]:
    has_onsets = bool(onset_times) and bool(onset_strengths)
    med_onset = _median(onset_strengths) if has_onsets else 0.0
    local_onset = 0.0
    if has_onsets:
        count = min(len(onset_times), len(onset_strengths))
        for i in range(count):
            if abs(onset_times[i] - curr_start) <= 0.038:
                if onset_strengths[i] > local_onset:
                    local_onset = onset_strengths[i]

    prev_rms_vals = [rms[i] for i in range(min(len(times), len(rms))) if prev_end - 0.06 <= times[i] <= prev_end]
    curr_rms_vals = [rms[i] for i in range(min(len(times), len(rms))) if curr_start <= times[i] <= curr_start + 0.05]
    prev_rms = sum(prev_rms_vals) / len(prev_rms_vals) if prev_rms_vals else 0.0
    curr_rms = sum(curr_rms_vals) / len(curr_rms_vals) if curr_rms_vals else 0.0
    rms_ratio = (curr_rms / prev_rms) if prev_rms > 1e-9 else (1.0 if curr_rms <= 1e-9 else 2.0)

    soft_attack = has_onsets and (local_onset < 0.65 * max(med_onset, 1e-9))
    return local_onset, med_onset, rms_ratio, soft_attack


def detect_techniques_from_contour(
    times: Any,
    freqs: Any,
    confidence: Any,
    rms: Any,
    notes: list[dict] | None,
    positions: list[dict] | None,
    onset_times: Any = None,
    onset_strengths: Any = None,
    tuning: str = "standard",
    capo: int = 0,
    samples: Any = None,
    sr: int = SR,
) -> tuple[dict[int, list[dict[str, Any]]], list[dict[str, Any]]]:
    """根据帧级音高轮廓、起音强度与可选波形识别单音与过渡技巧。"""
    pos_list = list(positions or [])
    if not pos_list:
        return {}, []

    ts = _to_float_list(times)
    fs = _to_float_list(freqs)
    confs = _to_float_list(confidence)
    rms_list = _to_float_list(rms)
    on_ts = _to_float_list(onset_times)
    on_str = _to_float_list(onset_strengths)
    open_midi = _open_midis(tuning)

    note_techniques: dict[int, list[dict[str, Any]]] = {}
    for idx, pos in enumerate(pos_list):
        start_s = float(pos.get("start", 0.0))
        duration_s = float(pos.get("duration", 0.0))
        fret = int(pos.get("fret", 0))
        end_s = start_s + duration_s
        note_frames = _voiced_frames_in_window(ts, fs, confs, start_s, end_s, min_conf=0.45)

        detected: dict[str, Any] | None = _detect_bend(note_frames, start_s, duration_s, fret)
        if detected is None:
            detected = _detect_vibrato(note_frames, fret, duration_s)
        if detected is None:
            detected = _detect_palm_mute(samples, int(sr), start_s, duration_s)
        if detected is not None:
            note_techniques[idx] = [detected]

    transitions: list[dict[str, Any]] = []
    for idx in range(len(pos_list) - 1):
        prev_pos = pos_list[idx]
        curr_pos = pos_list[idx + 1]
        m1 = int(prev_pos["midi"])
        m2 = int(curr_pos["midi"])
        delta = m2 - m1
        abs_delta = abs(delta)
        if delta == 0 or abs_delta > 12:
            continue

        prev_start = float(prev_pos.get("start", 0.0))
        prev_dur = float(prev_pos.get("duration", 0.0))
        prev_end = prev_start + prev_dur
        curr_start = float(curr_pos.get("start", 0.0))
        gap = curr_start - prev_end
        if gap < -0.02 or gap > 0.14:
            continue

        all_same_pairs = _same_string_pairs(m1, m2, open_midi, capo)
        if not all_same_pairs:
            continue

        win_frames = _voiced_frames_in_window(
            ts, fs, confs, prev_end - 0.07, curr_start + 0.07, min_conf=0.40
        )
        slide_hit = _detect_slide(win_frames, m1, m2)
        if slide_hit is not None:
            tech_type, conf, reason = slide_hit
            meta = TECHNIQUE_META[tech_type]
            transitions.append(
                {
                    "from_index": idx,
                    "to_index": idx + 1,
                    "type": tech_type,
                    "label": meta["label"],
                    "symbol": meta["symbol"],
                    "confidence": conf,
                    "reason": reason,
                    "semitones": abs_delta,
                    "same_string": True,
                    "string": int(prev_pos.get("string", 1)),
                    "from_fret": int(prev_pos.get("fret", 0)),
                    "to_fret": int(curr_pos.get("fret", 0)),
                    "refined": False,
                }
            )
            continue

        if abs_delta > 5 or gap > 0.075:
            continue
        local_onset, med_onset, rms_ratio, soft_attack = _local_attack_stats(
            on_ts, on_str, ts, rms_list, prev_end, curr_start
        )
        has_onsets = bool(on_ts) and bool(on_str)
        legato_ok = (
            soft_attack
            or (rms_ratio <= 1.45 and (not has_onsets or local_onset < 0.65 * max(med_onset, 1e-9)))
        )
        if not legato_ok:
            continue

        tech_type = "hammer_on" if delta > 0 else "pull_off"
        valid_pairs = [
            pair
            for pair in all_same_pairs
            if 1 <= abs(pair[2] - pair[1]) <= 5
            and ((pair[2] > pair[1]) if tech_type == "hammer_on" else (pair[2] < pair[1]))
        ]
        if not valid_pairs:
            continue
        meta = TECHNIQUE_META[tech_type]
        if has_onsets and med_onset > 0.0:
            ratio_text = f"起音强度约为中位值的 {local_onset / med_onset * 100:.0f}%"
            conf = min(0.92, 0.56 + 0.25 * max(0.0, 1.0 - local_onset / max(med_onset, 1e-9)))
        else:
            ratio_text = f"连奏能量跃变比 {rms_ratio:.2f}"
            conf = min(0.84, 0.54 + 0.16 * max(0.0, 1.45 - rms_ratio))
        transitions.append(
            {
                "from_index": idx,
                "to_index": idx + 1,
                "type": tech_type,
                "label": meta["label"],
                "symbol": meta["symbol"],
                "confidence": round(conf, 3),
                "reason": f"同弦连奏（跨 {abs_delta} 品，{ratio_text}）",
                "semitones": abs_delta,
                "same_string": True,
                "string": int(prev_pos.get("string", 1)),
                "from_fret": int(prev_pos.get("fret", 0)),
                "to_fret": int(curr_pos.get("fret", 0)),
                "refined": False,
            }
        )

    return note_techniques, transitions


# ---------------------------------------------------------------------------
# 技巧感知细化指法与把位框
# ---------------------------------------------------------------------------


def _choose_same_string_pair(
    pairs: list[tuple[int, int, int]],
    p1: dict[str, Any],
    p2: dict[str, Any],
    tech_type: str,
) -> tuple[int, int, int]:
    center = 0.5 * (float(p1["fret"]) + float(p2["fret"]))
    s1 = int(p1["string"])
    s2 = int(p2["string"])
    is_slide = tech_type in ("slide_up", "slide_down")

    def _cost(pair: tuple[int, int, int]) -> tuple[float, int, int]:
        string_num, f1, f2 = pair
        dist = abs(0.5 * (f1 + f2) - center)
        string_pen = 0.0 if (string_num == s1 or string_num == s2) else 1.2
        open_slide_pen = 3.0 if (is_slide and (f1 == 0 or f2 == 0)) else 0.0
        high_pen = 0.08 * max(0, max(f1, f2) - 15)
        return (dist + string_pen + open_slide_pen + high_pen, max(f1, f2), string_num)

    return min(pairs, key=_cost)


def _lookahead_anchor(
    refined_pos: list[dict[str, Any]],
    start_idx: int,
    fallback_fret: int,
) -> int:
    frets: list[int] = []
    for j in range(start_idx, min(len(refined_pos), start_idx + 4)):
        f = int(refined_pos[j]["fret"])
        if f >= 1:
            frets.append(f)
    if not frets:
        return _clamp_int(fallback_fret, 1, _MAX_ANCHOR)
    low = min(frets)
    if low <= fallback_fret <= low + 3:
        return _clamp_int(low, 1, _MAX_ANCHOR)
    return _clamp_int(min(fallback_fret, low), 1, _MAX_ANCHOR)


def refine_fingering(
    positions: list[dict] | None,
    tuning: str = "standard",
    capo: int = 0,
    transitions: list[dict[str, Any]] | None = None,
    note_techniques: dict[int, list[dict[str, Any]]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """做同弦对齐、左手 4 品把位框规划与 0–4 手指分配。"""
    raw_positions = list(positions or [])
    if not raw_positions:
        return (
            [],
            [],
            {
                "primary_hand_pos": None,
                "primary_span": [],
                "shift_count": 0,
                "refined_count": 0,
                "open_count": 0,
                "min_fret": 0,
                "max_fret": 0,
            },
        )

    open_midi = _open_midis(tuning)
    tech_map = note_techniques or {}

    refined_pos: list[dict[str, Any]] = []
    for pos in raw_positions:
        s = int(pos["string"])
        f = int(pos["fret"])
        refined_pos.append(
            {
                "string": s,
                "fret": f,
                "base_string": s,
                "base_fret": f,
                "refined": False,
                "midi": int(pos["midi"]),
                "start": float(pos.get("start", 0.0)),
                "duration": float(pos.get("duration", 0.0)),
                "confidence": float(pos.get("confidence", 1.0)),
            }
        )

    # 1) 同弦对齐：滑音/击勾弦优先留在同一根弦，必要时改写弦品并记录 refined=True。
    refined_transitions: list[dict[str, Any]] = []
    incoming_by_idx: dict[int, dict[str, Any]] = {}
    for raw_tr in list(transitions or []):
        from_idx = int(raw_tr.get("from_index", -1))
        to_idx = int(raw_tr.get("to_index", -1))
        if not (0 <= from_idx < len(refined_pos) and 0 <= to_idx < len(refined_pos)):
            continue
        tech_type = str(raw_tr.get("type", ""))
        if tech_type not in _TRANSITION_ORDER:
            continue

        p1 = refined_pos[from_idx]
        p2 = refined_pos[to_idx]
        is_legato = tech_type in ("hammer_on", "pull_off")
        all_pairs = _same_string_pairs(p1["midi"], p2["midi"], open_midi, capo)
        if is_legato:
            valid_pairs = [
                pair
                for pair in all_pairs
                if 1 <= abs(pair[2] - pair[1]) <= 5
                and ((pair[2] > pair[1]) if tech_type == "hammer_on" else (pair[2] < pair[1]))
            ]
        else:
            valid_pairs = [pair for pair in all_pairs if pair[1] != pair[2]]
        if not valid_pairs:
            continue

        already_valid = (
            p1["string"] == p2["string"]
            and any(pair[0] == p1["string"] and pair[1] == p1["fret"] and pair[2] == p2["fret"] for pair in valid_pairs)
        )
        tr_copy = dict(raw_tr)
        if already_valid:
            chosen_s, f1, f2 = p1["string"], p1["fret"], p2["fret"]
            tr_copy["refined"] = False
        else:
            chosen_s, f1, f2 = _choose_same_string_pair(valid_pairs, p1, p2, tech_type)
            p1["string"], p1["fret"] = chosen_s, f1
            p2["string"], p2["fret"] = chosen_s, f2
            p1["refined"] = (p1["string"] != p1["base_string"] or p1["fret"] != p1["base_fret"])
            p2["refined"] = (p2["string"] != p2["base_string"] or p2["fret"] != p2["base_fret"])
            tr_copy["refined"] = bool(p1["refined"] or p2["refined"])

        tr_copy["same_string"] = True
        tr_copy["string"] = chosen_s
        tr_copy["from_fret"] = f1
        tr_copy["to_fret"] = f2
        refined_transitions.append(tr_copy)
        incoming_by_idx[to_idx] = tr_copy

    # 2) 左手 4 品把位框 + 0–4 指号分配。
    initial_anchor = _lookahead_anchor(refined_pos, 0, next((p["fret"] for p in refined_pos if p["fret"] >= 1), 1))
    anchor_fret = initial_anchor
    events: list[dict[str, Any]] = []
    shift_count = 0
    anchor_counts: dict[int, int] = {}

    for idx, pos in enumerate(refined_pos):
        fret = int(pos["fret"])
        inc = incoming_by_idx.get(idx)
        single_techs = [dict(t) for t in tech_map.get(idx, [])]
        has_bend = any(t.get("type") == "bend" for t in single_techs)
        shift = False

        if fret == 0:
            finger = 0
        elif inc is not None and inc["type"] in ("slide_up", "slide_down"):
            src_idx = int(inc["from_index"])
            src_finger = int(events[src_idx]["finger"]) if 0 <= src_idx < len(events) else 1
            finger = src_finger if src_finger >= 1 else 1
            new_anchor = _clamp_int(fret - (finger - 1), 1, _MAX_ANCHOR)
            if new_anchor != anchor_fret:
                anchor_fret = new_anchor
                shift = True
        elif inc is not None and inc["type"] == "hammer_on":
            src_idx = int(inc["from_index"])
            src_ev = events[src_idx] if 0 <= src_idx < len(events) else None
            src_finger = int(src_ev["finger"]) if src_ev is not None else 0
            src_fret = int(src_ev["fret"]) if src_ev is not None else 0
            if src_finger == 0:
                if not (anchor_fret <= fret <= anchor_fret + 4):
                    anchor_fret = _lookahead_anchor(refined_pos, idx, fret)
                    shift = True
                finger = _clamp_int(fret - anchor_fret + 1, 1, 4)
            else:
                step = _clamp_int(fret - src_fret, 1, 3)
                target_finger = src_finger + step
                if target_finger > 4:
                    if src_ev is not None and src_finger >= 2:
                        src_ev["finger"] = max(1, src_finger - 1)
                        src_ev["finger_label"] = FINGER_LABELS[int(src_ev["finger"])]
                        target_finger = int(src_ev["finger"]) + 1
                    else:
                        target_finger = 4
                finger = _clamp_int(target_finger, max(1, (src_ev["finger"] if src_ev else 0) + 1) if (src_ev and src_ev["finger"] < 4) else 4, 4)
                if not (anchor_fret <= fret <= anchor_fret + 4):
                    anchor_fret = _clamp_int(fret - (finger - 1), 1, _MAX_ANCHOR)
                    shift = True
        elif inc is not None and inc["type"] == "pull_off":
            src_idx = int(inc["from_index"])
            src_ev = events[src_idx] if 0 <= src_idx < len(events) else None
            src_finger = int(src_ev["finger"]) if src_ev is not None else 2
            if src_finger <= 1 and src_ev is not None and int(src_ev["fret"]) > fret:
                src_ev["finger"] = 2
                src_ev["finger_label"] = FINGER_LABELS[2]
                src_finger = 2
            if not (anchor_fret <= fret <= anchor_fret + 4):
                anchor_fret = _lookahead_anchor(refined_pos, idx, fret)
                shift = True
            desired = _clamp_int(fret - anchor_fret + 1, 1, 4)
            finger = max(1, min(desired, max(1, src_finger - 1)))
        elif has_bend:
            preferred = 3 if fret >= 3 else (2 if fret == 2 else 1)
            finger = preferred
            if not (anchor_fret <= fret <= anchor_fret + 3):
                new_anchor = _clamp_int(fret - (finger - 1), 1, _MAX_ANCHOR)
                if new_anchor != anchor_fret:
                    anchor_fret = new_anchor
                    shift = True
        else:
            if anchor_fret <= fret <= anchor_fret + 3:
                finger = fret - anchor_fret + 1
            elif fret == anchor_fret + 4:
                finger = 4
            else:
                new_anchor = _lookahead_anchor(refined_pos, idx, fret)
                if new_anchor != anchor_fret:
                    anchor_fret = new_anchor
                    shift = True
                finger = _clamp_int(fret - anchor_fret + 1, 1, 4)

        if shift:
            shift_count += 1
        if fret >= 1:
            anchor_counts[anchor_fret] = anchor_counts.get(anchor_fret, 0) + 1

        note_techs = list(single_techs)
        if inc is not None:
            note_techs.insert(
                0,
                {
                    "type": inc["type"],
                    "label": inc["label"],
                    "symbol": inc["symbol"],
                    "confidence": inc["confidence"],
                    "reason": inc["reason"],
                    "from_index": inc["from_index"],
                },
            )

        events.append(
            {
                "index": idx,
                "start": pos["start"],
                "duration": pos["duration"],
                "midi": pos["midi"],
                "string": pos["string"],
                "fret": fret,
                "base_string": pos["base_string"],
                "base_fret": pos["base_fret"],
                "refined": bool(pos["refined"]),
                "finger": int(finger),
                "finger_label": FINGER_LABELS[int(finger)],
                "hand_pos": int(anchor_fret),
                "hand_span": [int(anchor_fret), int(min(MAX_FRET, anchor_fret + 3))],
                "shift": shift,
                "confidence": pos["confidence"],
                "techniques": note_techs,
            }
        )

    frets_all = [int(ev["fret"]) for ev in events]
    primary_hand_pos: int | None = None
    if anchor_counts:
        primary_hand_pos = min(anchor_counts.items(), key=lambda item: (-item[1], item[0]))[0]
    position_summary = {
        "primary_hand_pos": primary_hand_pos,
        "primary_span": [primary_hand_pos, min(MAX_FRET, primary_hand_pos + 3)] if primary_hand_pos is not None else [],
        "shift_count": shift_count,
        "refined_count": sum(1 for ev in events if ev["refined"]),
        "open_count": sum(1 for ev in events if ev["fret"] == 0),
        "min_fret": min(frets_all) if frets_all else 0,
        "max_fret": max(frets_all) if frets_all else 0,
    }
    return events, refined_transitions, position_summary


# ---------------------------------------------------------------------------
# 3 字符对齐的技巧标注 TAB
# ---------------------------------------------------------------------------


def _format_annotated_cell(
    fret: int,
    transition_symbol: str | None,
    single_type: str | None,
) -> str:
    fret_str = str(int(fret))
    if transition_symbol:
        if len(fret_str) == 1:
            return f"{transition_symbol}{fret_str}-"
        return f"{transition_symbol}{fret_str[:2]}"
    if single_type:
        sym = "." if single_type == "palm_mute" else TECHNIQUE_META[single_type]["symbol"]
        if len(fret_str) == 1:
            return f"{fret_str}{sym}-"
        return f"{fret_str[:2]}{sym}"
    return fret_str.ljust(CELL_WIDTH, "-")


def render_annotated_tab(
    tab: dict[str, Any] | None,
    events: list[dict[str, Any]] | None,
    transitions: list[dict[str, Any]] | None = None,
) -> list[str]:
    """输出与 ``tab["ascii"]`` 逐列对齐的 6 行技巧标注 TAB（每格严格 3 字符）。"""
    if not tab or not isinstance(tab, dict):
        return []
    base_ascii = list(tab.get("ascii") or [])
    if len(base_ascii) != 6:
        return base_ascii
    ev_list = list(events or [])
    if not ev_list:
        return base_ascii

    measures = list(tab.get("measures") or [])
    measure_count = max(1, len(measures))
    raw_quantize = int(tab.get("quantize", 16))
    grid_q = raw_quantize if raw_quantize in (4, 8, 16, 32) else 16
    bpm = float(tab.get("bpm", 120.0)) or 120.0
    slot = (60.0 / bpm) * 4.0 / grid_q

    # 优先从既有首小节推断每小节槽数，兼容非 4/4 拍。
    slots_per_measure = max(1, int(round(grid_q * 4 / 4)))
    if measures and isinstance(measures[0], dict):
        m_rows = measures[0].get("ascii") or []
        if m_rows and "|" in str(m_rows[0]):
            parts = str(m_rows[0]).split("|")
            if len(parts) >= 3 and len(parts[1]) >= CELL_WIDTH:
                slots_per_measure = max(1, len(parts[1]) // CELL_WIDTH)

    tr_by_to: dict[int, dict[str, Any]] = {}
    for tr in list(transitions or []):
        to_idx = int(tr.get("to_index", -1))
        if to_idx >= 0:
            tr_by_to[to_idx] = tr

    cells: list[list[list[str]]] = [
        [[EMPTY_CELL] * slots_per_measure for _ in range(6)] for _ in range(measure_count)
    ]
    winners: dict[tuple[int, int, int], float] = {}

    for ev in ev_list:
        start_s = float(ev.get("start", 0.0))
        column = max(0, int(math.floor(start_s / slot + 0.5)))
        m_idx = min(column // slots_per_measure, measure_count - 1)
        c_idx = min(column % slots_per_measure, slots_per_measure - 1)
        string_num = _clamp_int(int(ev.get("string", 1)), 1, 6)
        key = (m_idx, string_num, c_idx)
        conf = float(ev.get("confidence", 0.0))
        if key in winners and conf <= winners[key]:
            continue
        winners[key] = conf

        idx = int(ev.get("index", -1))
        tr = tr_by_to.get(idx)
        tr_symbol = str(tr["symbol"]) if tr is not None else None
        single_type: str | None = None
        if not tr_symbol:
            for tech in ev.get("techniques") or []:
                t_type = str(tech.get("type", ""))
                if t_type in ("bend", "vibrato", "palm_mute"):
                    single_type = t_type
                    break
        cells[m_idx][string_num - 1][c_idx] = _format_annotated_cell(
            int(ev.get("fret", 0)), tr_symbol, single_type
        )

    labels = [str(line).split("|", 1)[0] if "|" in str(line) else "" for line in base_ascii]
    out_lines: list[str] = []
    for s_idx in range(6):
        segments = ["".join(cells[m_idx][s_idx]) for m_idx in range(measure_count)]
        out_lines.append(labels[s_idx] + "|" + "|".join(segments) + "|")
    return out_lines


# ---------------------------------------------------------------------------
# 总入口
# ---------------------------------------------------------------------------


def _build_counts(
    events: list[dict[str, Any]],
    transitions: list[dict[str, Any]],
) -> dict[str, int]:
    counts = {key: 0 for key in TECHNIQUE_TYPES}
    for tr in transitions:
        t_type = str(tr.get("type", ""))
        if t_type in counts:
            counts[t_type] += 1
    for ev in events:
        for tech in ev.get("techniques") or []:
            t_type = str(tech.get("type", ""))
            if t_type in ("bend", "vibrato", "palm_mute") and t_type in counts:
                counts[t_type] += 1
    return counts


def _build_summary(
    counts: dict[str, int],
    position_summary: dict[str, Any],
) -> str:
    parts: list[str] = []
    primary = position_summary.get("primary_hand_pos")
    span = position_summary.get("primary_span") or []
    if primary is not None and len(span) == 2:
        parts.append(f"主把位 {span[0]}–{span[1]} 品（换把 {position_summary.get('shift_count', 0)} 次）")
    refined_count = int(position_summary.get("refined_count", 0))
    if refined_count > 0:
        parts.append(f"同弦优化 {refined_count} 个音")
    tech_parts = [
        f"{TECHNIQUE_META[k]['label']} {v}"
        for k, v in counts.items()
        if v > 0 and k in TECHNIQUE_META
    ]
    if tech_parts:
        parts.append("检出技巧：" + "、".join(tech_parts))
    else:
        parts.append("未检出明显连奏/滑音/推弦/揉弦/闷音技巧")
    return "；".join(parts) + "。"


def analyze_techniques(
    samples: Any,
    sr: int,
    notes: list[dict] | None,
    positions: list[dict] | None,
    tab: dict[str, Any] | None,
    tuning: str = "standard",
    capo: int = 0,
    onset_result: dict[str, Any] | None = None,
    pitch_contour: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """统一入口：返回 ``analysis["techniques"]`` 字典（永不阻断主流程）。"""
    empty_counts = {key: 0 for key in TECHNIQUE_TYPES}
    empty_summary = {
        "primary_hand_pos": None,
        "primary_span": [],
        "shift_count": 0,
        "refined_count": 0,
        "open_count": 0,
        "min_fret": 0,
        "max_fret": 0,
    }
    pos_list = list(positions or [])
    if not pos_list:
        return {
            "available": False,
            "method": METHOD_NAME,
            "summary": "暂无可弹音符，无法进行指法细化与技巧识别。",
            "counts": empty_counts,
            "position_summary": empty_summary,
            "events": [],
            "transitions": [],
            "annotated_ascii": list((tab or {}).get("ascii") or []),
            "warnings": [],
        }

    try:
        contour = pitch_contour if isinstance(pitch_contour, dict) else {}
        onset_info = onset_result if isinstance(onset_result, dict) else {}
        note_techniques, raw_transitions = detect_techniques_from_contour(
            times=contour.get("times"),
            freqs=contour.get("freqs"),
            confidence=contour.get("confidence"),
            rms=contour.get("rms"),
            notes=list(notes or []),
            positions=pos_list,
            onset_times=onset_info.get("times"),
            onset_strengths=onset_info.get("strengths"),
            tuning=tuning,
            capo=capo,
            samples=samples,
            sr=int(sr) if sr else SR,
        )
        events, refined_transitions, position_summary = refine_fingering(
            pos_list,
            tuning=tuning,
            capo=capo,
            transitions=raw_transitions,
            note_techniques=note_techniques,
        )
        annotated_ascii = render_annotated_tab(tab, events, refined_transitions)
        counts = _build_counts(events, refined_transitions)
        warnings: list[str] = []
        if not _to_float_list(contour.get("times")):
            warnings.append("缺少帧级音高轮廓，仅完成左手把位与指号细化。")
        else:
            warnings.append("技巧识别为启发式声学分析，仅供参考，请结合耳听与指板复核。")
        return {
            "available": True,
            "method": METHOD_NAME,
            "summary": _build_summary(counts, position_summary),
            "counts": counts,
            "position_summary": position_summary,
            "events": events,
            "transitions": refined_transitions,
            "annotated_ascii": annotated_ascii,
            "warnings": warnings,
        }
    except Exception:  # pragma: no cover - 防御性降级，避免影响主转写流程
        return {
            "available": False,
            "method": METHOD_NAME,
            "summary": "技巧识别过程异常，已保留基础 TAB 结果。",
            "counts": empty_counts,
            "position_summary": empty_summary,
            "events": [],
            "transitions": [],
            "annotated_ascii": list((tab or {}).get("ascii") or []),
            "warnings": ["技巧识别已降级跳过。"],
        }


__all__ = [
    "TECHNIQUE_TYPES",
    "TECHNIQUE_META",
    "FINGER_LABELS",
    "detect_techniques_from_contour",
    "refine_fingering",
    "render_annotated_tab",
    "analyze_techniques",
]
