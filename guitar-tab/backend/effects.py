# -*- coding: utf-8 -*-
"""效果器分析（实验性）：从单声道波形读取失真、音色、混响、延迟、压缩与底噪特征。

这不是吉他效果链还原：真实效果器参数（如 Tube Screamer 的 drive/tone、延迟时间、混响
decay）取决于硬件与录音链路，单声道混音后不可逆。这里给出的是"听感特征"的启发式分析，
用于辅助判断"这个音色大概偏干净还是偏失真、偏亮还是偏暖、湿还是干"，结果附 ``warnings``。

输出结构（HTTP JSON）：

    {
      "available": true,
      "confidence": "低-中（启发式）",
      "summary": "电吉他模式：失真约 34%（轻度过载）；音色偏亮；压缩动态足；未检出明显延迟；混响约 28%（适中）。启发式分析，仅供参考。",
      "parameters": [
        {"key": "drive", "label": "失真 / 过载", "percent": 34,
         "level": "轻度过载", "value_text": "强度约 34/100（轻度过载）",
         "details": [{"label": "波峰因数", "value": "10.2 dB"}]},
        ...
      ],
      "chain": [
        {"key": "noise_gate", "label": "噪声门", "enabled": false,
         "setting": "阈值参考 ≈ -90.0 dBFS"},
        ...
      ],
      "features": {"crest_db": 12.4, "clip_ratio": 0.012, ...},
      "warnings": [...]
    }

``chain`` 是按其信号流顺序（噪声门 → 压缩 → 失真 → 音色/EQ → 延迟 → 混响）给出的
建议链，仅描述“建议启用哪些效果参考”，不是真实设备参数或音频渲染。

全部计算确定性（无随机数），数值保留 3 位小数；输入 22050 Hz mono float64。
"""

from __future__ import annotations

import math

import numpy as np

from .constants import SR
from .frames import bounded_frames

__all__ = ["analyze_effects"]

_ENV_FRAME = 1024
_ENV_HOP = 512
_TONE_FRAME = 2048
_TONE_HOP = 1024
_SILENCE_PEAK = 1e-6


def _clamp01(value: float) -> float:
    return float(min(1.0, max(0.0, value)))


def _db(value: float) -> float:
    return 20.0 * math.log10(max(float(value), 1e-9))


def _rounded(value: float, digits: int = 3) -> float:
    return float(round(float(value), digits))


def _envelope(samples: np.ndarray, sr: int):
    """短时 RMS 包络（帧 1024 / 跳 512）。"""

    if samples.size < _ENV_FRAME:
        padded = np.zeros(_ENV_FRAME, dtype=np.float64)
        padded[: samples.size] = samples
        return np.array([math.sqrt(float(np.mean(padded * padded)))], dtype=np.float64)

    count = 1 + (samples.size - _ENV_FRAME) // _ENV_HOP
    frames = bounded_frames(samples, _ENV_FRAME, _ENV_HOP, count)
    return np.sqrt(np.mean(frames * frames, axis=1))


def _tone_balance(samples: np.ndarray, sr: int):
    """累计功率谱并返回（低频%, 中频%, 高频%）与频段能量明细。"""

    if samples.size < _TONE_FRAME:
        padded = np.zeros(_TONE_FRAME, dtype=np.float64)
        padded[: samples.size] = samples
        chunks = [padded]
    else:
        count = 1 + (samples.size - _TONE_FRAME) // _TONE_HOP
        chunks = bounded_frames(samples, _TONE_FRAME, _TONE_HOP, count)

    window = np.hanning(_TONE_FRAME)
    power = None
    for chunk in chunks:
        spectrum = np.abs(np.fft.rfft(np.asarray(chunk, dtype=np.float64) * window)) ** 2
        power = spectrum if power is None else power + spectrum
    if power is None:
        return 0, 0, 0, {"low": 0.0, "mid": 0.0, "high": 0.0}

    freqs = np.fft.rfftfreq(_TONE_FRAME, 1.0 / float(sr))
    upper = min(11000.0, 0.45 * float(sr))
    total_mask = (freqs >= 20.0) & (freqs <= upper)
    total = float(np.sum(power[total_mask])) + 1e-12
    low = float(np.sum(power[(freqs >= 20.0) & (freqs < 200.0)]))
    mid = float(np.sum(power[(freqs >= 200.0) & (freqs < 2000.0)]))
    high = float(np.sum(power[(freqs >= 2000.0) & (freqs <= upper)]))
    low_pct = int(round(100.0 * low / total))
    mid_pct = int(round(100.0 * mid / total))
    high_pct = max(0, 100 - low_pct - mid_pct)
    return low_pct, mid_pct, high_pct, {"low": _rounded(low / total), "mid": _rounded(mid / total), "high": _rounded(high / total)}


def _reverb(env: np.ndarray, sr: int):
    """用包络低位占比估计混响量（0..1），并用峰值后衰减斜率估计 RT60（秒）。

    对"湿"的混音，音符之间的间隔被混响尾音填充，包络 p20 相对 p50 明显抬高；
    干声则低很多。该指标对连奏/持续音会偏高，属启发式分析。
    """

    if env.size < 8 or float(np.max(env)) < _SILENCE_PEAK:
        return 0.0, None
    hop_s = _ENV_HOP / float(sr)
    reference = float(np.max(env))
    peaks = []
    for index in range(1, env.size - 1):
        if env[index] >= env[index - 1] and env[index] > env[index + 1] and env[index] >= 0.12 * reference:
            peaks.append(index)
    peaks = peaks[:60]

    decay_rates = []
    start_offset = max(1, int(round(0.06 / hop_s)))
    end_offset = max(2, int(round(0.40 / hop_s)))
    for index in peaks:
        first = index + start_offset
        last = index + end_offset
        if last >= env.size:
            continue
        tail = env[first:last]
        if tail.size < 2:
            continue
        times = np.arange(tail.size, dtype=np.float64) * hop_s
        levels = np.maximum(tail, 1e-9)
        slope = float(np.polyfit(times, np.log10(levels), 1)[0])
        if slope < -1e-6:
            decay_rates.append(-slope * 20.0)

    p90 = max(float(np.percentile(env, 90)), 1e-9)
    quiet_fraction = float(np.mean(env < 0.05 * p90))
    peak_index = int(np.argmax(env))
    tail_offset = peak_index + int(round(0.35 / hop_s))
    if quiet_fraction >= 0.15 and tail_offset < env.size:
        # 稀疏演奏：用全局峰值后 0.35 s 的残留能量相对峰值判断"湿"程度。
        tail_ratio = float(env[tail_offset]) / p90
        amount = _clamp01((tail_ratio - 0.01) / 0.12)
    else:
        # 密集演奏：音符间隙被演奏本身填满，退化为包络低位占比的粗略估计。
        p20 = float(np.percentile(env, 20))
        p50 = max(float(np.percentile(env, 50)), 1e-9)
        amount = _clamp01((p20 / p50 - 0.30) / 0.45)

    decay_seconds = None
    if decay_rates:
        db_per_second = float(np.median(decay_rates))
        if 2.0 <= db_per_second <= 400.0:
            decay_seconds = _rounded(min(8.0, max(0.15, 60.0 / db_per_second)), 2)
    return _rounded(amount), decay_seconds


def _delay(env: np.ndarray, sr: int):
    """包络起音自相关：返回（周期秒, 相关系数, 反馈比例）或 ``None``。

    在局部峰值中取相关度最高的周期。反馈接近 1 时更像重复乐句而不是衰减回声，
    此时视为未检出，避免把节奏循环误报成延迟。
    """

    if env.size < 8:
        return None
    hop_s = _ENV_HOP / float(sr)
    onset = np.maximum(np.diff(env), 0.0)
    if onset.size < 8 or float(np.std(onset)) < 1e-9:
        return None
    max_lag = min(int(round(1.2 / hop_s)), onset.size - 2)
    min_lag = max(2, int(round(0.08 / hop_s)))
    scored: list[tuple[int, float]] = []
    for lag in range(min_lag, max_lag + 1):
        left = onset[:-lag]
        right = onset[lag:]
        denominator = math.sqrt(float(np.dot(left, left)) * float(np.dot(right, right)))
        if denominator < 1e-12:
            scored.append((lag, 0.0))
            continue
        scored.append((lag, float(np.dot(left, right)) / denominator))
    if not scored:
        return None

    peaks: list[tuple[int, float]] = []
    for index, (lag, corr) in enumerate(scored):
        prev_corr = scored[index - 1][1] if index > 0 else -1.0
        next_corr = scored[index + 1][1] if index + 1 < len(scored) else -1.0
        if corr >= prev_corr and corr >= next_corr and corr >= 0.28:
            peaks.append((lag, corr))
    if not peaks:
        best_lag, best_corr = max(scored, key=lambda item: item[1])
        if best_corr < 0.28:
            return None
        peaks = [(best_lag, best_corr)]

    best_lag, best_corr = max(peaks, key=lambda item: item[1])

    window = onset.size - best_lag
    if window > 0:
        head = float(np.max(onset[:window]))
        echo = float(np.max(onset[best_lag:best_lag + window]))
        feedback = _clamp01(echo / head) if head > 1e-9 else 0.0
    else:
        feedback = 0.0
    # 回声几乎与原音同样响：更像循环乐句，不当成延迟效果。
    if feedback >= 0.95:
        return None
    return _rounded(best_lag * hop_s, 3), _rounded(best_corr, 3), _rounded(feedback)


def _compression(env: np.ndarray):
    """短时 RMS 的 p90/p10 动态范围 → 压缩程度 0..1。"""

    if env.size < 4:
        return 0.0, 0.0
    p10 = max(float(np.percentile(env, 10)), 1e-9)
    p90 = max(float(np.percentile(env, 90)), 1e-9)
    dynamic_db = _db(p90) - _db(p10)
    score = _clamp01((18.0 - dynamic_db) / 14.0)
    return _rounded(score), _rounded(dynamic_db, 2)


def _empty(summary: str) -> dict:
    return {
        "available": False,
        "confidence": "低",
        "summary": summary,
        "parameters": [],
        "chain": [],
        "features": {},
        "warnings": ["效果器分析基于单声道音频特征，不能还原真实硬件参数。"],
    }


def _normalize_instrument(instrument: str | None) -> str:
    return "acoustic" if str(instrument or "").strip().lower() == "acoustic" else "electric"


def _detail(label: str, value: str) -> dict:
    return {"label": label, "value": value}


def analyze_effects(
    samples,
    sr: int = SR,
    bpm: float | None = None,
    instrument: str = "electric",
) -> dict:
    """分析效果器听感参数（实验性）。``instrument`` 只影响摘要与提示，不改 DSP。"""

    try:
        return _analyze_effects(samples, sr=sr, bpm=bpm, instrument=instrument)
    except Exception:  # noqa: BLE001 - 分析失败必须给出中文结果，不能把堆栈抛到界面
        return _empty("效果器分析失败，请更换音频后重试。")


def _analyze_effects(samples, sr: int, bpm: float | None, instrument: str) -> dict:
    instrument = _normalize_instrument(instrument)
    array = np.asarray(samples, dtype=np.float64).reshape(-1)
    if array.size and not np.all(np.isfinite(array)):
        array = np.nan_to_num(array, nan=0.0, posinf=0.0, neginf=0.0)
    sr = int(sr) if sr else SR
    if sr <= 0:
        return _empty("采样率无效，无法进行效果器分析。")
    if array.size < int(0.12 * sr):
        return _empty("音频过短，无法进行效果器分析。")
    peak = float(np.max(np.abs(array))) if array.size else 0.0
    if peak < _SILENCE_PEAK:
        return _empty("音频近似静音，无法进行效果器分析。")

    rms = math.sqrt(float(np.mean(array * array))) + 1e-12
    crest_db = _db(peak) - _db(rms)
    # 相对峰值 99% 的“平台样本”更接近硬削波的平顶特征；旧实现用 0.90*peak
    # 会把干净音符的自然波峰也计为削波（干净的合成拨弦约 0.1%）。
    clipped = float(np.mean(np.abs(array) >= 0.99 * peak))
    crest_score = _clamp01((10.0 - crest_db) / 7.0)
    clip_score = _clamp01(clipped * 40.0)
    drive = _clamp01(0.6 * crest_score + 0.4 * clip_score)

    env = _envelope(array, sr)
    low_pct, mid_pct, high_pct, balance = _tone_balance(array, sr)
    reverb, decay_seconds = _reverb(env, sr)
    delay = _delay(env, sr)
    delay_ambiguous = False
    delay_candidate = delay
    beat = None
    delay_beats = None
    if delay is not None and bpm is not None and 30.0 <= float(bpm) <= 300.0:
        beat = 60.0 / float(bpm)
        nearest = round(delay[0] / beat) * beat
        delay_beats = delay[0] / beat
        if abs(delay[0] - nearest) <= max(0.06 * beat, 0.03):
            delay_ambiguous = True
            delay = None
    compression, dynamic_db = _compression(env)
    noise_floor_raw = _db(float(np.percentile(env, 2)))
    noise_floor = max(noise_floor_raw, -96.0)

    if drive < 0.25:
        drive_label = "偏干净"
        drive_level = "clean"
    elif drive < 0.55:
        drive_label = "轻度过载"
        drive_level = "edge"
    elif drive < 0.8:
        drive_label = "明显失真"
        drive_level = "crunch"
    else:
        drive_label = "重度失真"
        drive_level = "heavy"

    if high_pct >= 30:
        tone_label = "偏亮"
    elif low_pct >= 40:
        tone_label = "偏暖"
    else:
        tone_label = "均衡"

    reverb_pct = int(round(reverb * 100.0))
    if reverb_pct < 20:
        reverb_label = "偏干"
    elif reverb_pct < 55:
        reverb_label = "适中"
    else:
        reverb_label = "偏湿"

    compression_pct = int(round(compression * 100.0))
    if compression_pct < 30:
        compression_label = "动态足"
    elif compression_pct < 65:
        compression_label = "中等压缩"
    else:
        compression_label = "强压缩"

    if noise_floor < -60.0:
        noise_label = "底噪低"
    elif noise_floor < -45.0:
        noise_label = "底噪一般"
    else:
        noise_label = "底噪偏高"

    drive_pct = int(round(drive * 100.0))
    delay_ms = int(round(delay[0] * 1000.0)) if delay is not None else None
    delay_feedback_pct = int(round(delay[2] * 100.0)) if delay is not None else None
    candidate_ms = (
        int(round(delay_candidate[0] * 1000.0)) if delay_candidate is not None else None
    )
    gate_reference = noise_floor + 6.0
    noise_floor_text = (
        f"{noise_floor:.1f} dBFS" if noise_floor_raw >= -96.0 else "低于 -96 dBFS"
    )

    drive_details = [
        _detail("波峰因数", f"{crest_db:.1f} dB"),
        _detail("峰值平台样本", f"{clipped * 100.0:.1f}%"),
    ]
    tone_details = [
        _detail("低频 <200 Hz", f"{low_pct}%"),
        _detail("中频 200–2000 Hz", f"{mid_pct}%"),
        _detail("高频 >2000 Hz", f"{high_pct}%"),
    ]
    reverb_details = [
        _detail("混响量", f"{reverb_pct}/100"),
        _detail(
            "衰减 RT60",
            f"{decay_seconds:.2f} s" if decay_seconds is not None else "未测出稳定衰减",
        ),
    ]
    if delay is not None:
        delay_details = [
            _detail("周期", f"{delay_ms} ms"),
            _detail("自相关", f"{delay[1]:.2f}"),
            _detail("反馈", f"约 {delay_feedback_pct}%"),
        ]
        if delay_beats is not None:
            delay_details.append(_detail("节拍关系", f"约 {delay_beats:.2f} 拍（{float(bpm):.0f} BPM）"))
    elif delay_ambiguous and delay_candidate is not None:
        delay_details = [
            _detail("候选周期", f"{candidate_ms} ms"),
            _detail("自相关", f"{delay_candidate[1]:.2f}"),
            _detail("判定", f"落在 {float(bpm):.0f} BPM 的节拍格内，无法确认"),
        ]
    else:
        delay_details = [_detail("搜索范围", "80–1200 ms 包络自相关")]
    compression_details = [
        _detail("动态范围 p90/p10", f"{dynamic_db:.1f} dB"),
        _detail("压缩量", f"{compression_pct}/100"),
    ]
    noise_details = [
        _detail("底噪 p2", noise_floor_text),
        _detail("噪声门阈值参考", f"≈ {gate_reference:.1f} dBFS（底噪上 6 dB）"),
    ]

    parameters = [
        {
            "key": "drive",
            "label": "失真 / 过载",
            "percent": drive_pct,
            "level": drive_level,
            "value_text": f"强度约 {drive_pct}/100（{drive_label}）",
            "details": drive_details,
        },
        {
            "key": "tone",
            "label": "音色 / EQ",
            "percent": None,
            "level": tone_label,
            "value_text": f"低 {low_pct}% · 中 {mid_pct}% · 高 {high_pct}%（{tone_label}）",
            "details": tone_details,
        },
        {
            "key": "reverb",
            "label": "混响",
            "percent": reverb_pct,
            "level": reverb_label,
            "value_text": (
                f"约 {reverb_pct}/100（{reverb_label}）"
                + (f"，衰减约 {decay_seconds}s" if decay_seconds is not None else "")
            ),
            "details": reverb_details,
        },
        {
            "key": "delay",
            "label": "延迟 / 回声",
            "percent": delay_feedback_pct if delay is not None else 0,
            "level": "检测到" if delay is not None else ("与节拍重合" if delay_ambiguous else "未检测到"),
            "value_text": (
                f"回声周期约 {delay_ms} ms（相关 {delay[1]:.2f}，反馈约 {delay_feedback_pct}%）"
                if delay is not None
                else (
                    "检测到的周期性响应与节拍重合，无法区分延迟与节奏"
                    if delay_ambiguous
                    else "未检测到明显回声（与节拍重合时可能误判）"
                )
            ),
            "details": delay_details,
        },
        {
            "key": "compression",
            "label": "压缩 / 动态",
            "percent": compression_pct,
            "level": compression_label,
            "value_text": f"动态范围约 {dynamic_db:.1f} dB（{compression_label}）",
            "details": compression_details,
        },
        {
            "key": "noise_gate",
            "label": "噪声门参考",
            "percent": None,
            "level": noise_label,
            "value_text": (
                f"底噪约 {noise_floor:.1f} dBFS（{noise_label}，可作噪声门阈值参考）"
                if noise_floor_raw >= -96.0
                else "底噪低于 -96 dBFS（近似静音，可作噪声门阈值参考）"
            ),
            "details": noise_details,
        },
    ]

    tone_advice = {"偏亮": "可略减高频", "偏暖": "可略提高频"}.get(tone_label, "保持均衡")
    chain = [
        {
            "key": "noise_gate",
            "label": "噪声门",
            "enabled": noise_label != "底噪低",
            "setting": f"阈值参考 ≈ {gate_reference:.1f} dBFS",
        },
        {
            "key": "compression",
            "label": "压缩",
            "enabled": compression_pct >= 30,
            "setting": f"约 {compression_pct}/100（{compression_label}）",
        },
        {
            "key": "drive",
            "label": "失真 / 过载",
            "enabled": drive_pct >= 25,
            "setting": f"约 {drive_pct}/100（{drive_label}）",
        },
        {
            "key": "tone",
            "label": "音色 / EQ",
            "enabled": tone_label != "均衡",
            "setting": tone_advice,
        },
        {
            "key": "delay",
            "label": "延迟 / 回声",
            "enabled": delay is not None,
            "setting": (
                f"约 {delay_ms} ms，反馈约 {delay_feedback_pct}%"
                if delay is not None
                else ("与节拍重合，无法确认" if delay_ambiguous else "未检出")
            ),
        },
        {
            "key": "reverb",
            "label": "混响",
            "enabled": reverb_pct >= 20,
            "setting": f"约 {reverb_pct}/100（{reverb_label}）",
        },
    ]

    summary_parts = [
        f"失真约 {int(round(drive * 100.0))}%（{drive_label}）",
        f"音色{tone_label}",
        f"压缩{compression_label}",
    ]
    if delay is not None:
        summary_parts.append(f"延迟约 {int(round(delay[0] * 1000.0))} ms")
    elif delay_ambiguous:
        summary_parts.append("延迟与节拍重合，无法确认")
    else:
        summary_parts.append("未检出明显延迟")
    summary_parts.append(f"混响约 {reverb_pct}%（{reverb_label}）")
    snapshot = "；".join(summary_parts)
    if instrument == "acoustic":
        summary = (
            "木吉他原声模式：未做箱头/效果器建模，以下参数仅作音色参考。"
            + snapshot
            + "。启发式分析，仅供参考。"
        )
    else:
        summary = "电吉他模式：" + snapshot + "。启发式分析，仅供参考。"

    features = {
        "peak": _rounded(peak, 4),
        "rms": _rounded(rms, 4),
        "crest_db": _rounded(crest_db, 2),
        "clip_ratio": _rounded(clipped, 4),
        "eq_percent": {"low": low_pct, "mid": mid_pct, "high": high_pct},
        "eq_ratios": balance,
        "reverb_ratio": _rounded(reverb, 3),
        "reverb_decay_s": decay_seconds,
        "delay_s": delay[0] if delay is not None else None,
        "delay_corr": delay[1] if delay is not None else None,
        "delay_ambiguous": delay_ambiguous,
        "dynamic_range_db": dynamic_db,
        "compression_score": compression,
        "noise_floor_dbfs": _rounded(noise_floor, 1),
    }

    warnings = [
        "效果器分析基于单声道音频特征，不能还原真实硬件参数。",
        "延迟检测与歌曲节拍重合时可能误判；混响在密集混音中区分度有限。",
    ]
    if instrument == "acoustic":
        warnings.append("原声模式：效果器参数为启发式参考")
    if clipped >= 0.01:
        warnings.append(
            f"检测到约 {clipped * 100.0:.1f}% 的峰值平台样本，输入可能过载削波，失真读数会偏高。"
        )
    if delay_ambiguous and delay_candidate is not None:
        warnings.append(
            f"延迟候选约 {candidate_ms} ms，落在 {float(bpm):.0f} BPM 的节拍格内，"
            "无法区分延迟效果与节奏。"
        )
    if array.size < sr:
        warnings.append("音频不足 1 秒，混响与延迟分析的可靠性较低。")
    if reverb_pct >= 20 and decay_seconds is None:
        warnings.append("混响量偏高但未测出稳定衰减（RT60），混响量仅为粗略参考。")
    if noise_floor_raw < -96.0:
        warnings.append("底噪低于 -96 dBFS 显示下限，噪声门阈值参考仅作方向性提示。")

    confidence = "低（启发式）" if array.size < sr else "低-中（启发式）"
    return {
        "available": True,
        "confidence": confidence,
        "summary": summary,
        "parameters": parameters,
        "chain": chain,
        "features": features,
        "warnings": warnings,
    }
