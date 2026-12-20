"""起音检测（spectral flux）与速度估计。

契约见 SPEC.md §4.2 / §5.1：
- ``onset_strength``：Hann 窗 2048 帧、hop 256 → FFT 幅度谱 → 相邻帧正向差求和
  （谱通量）→ 3 点滑动平均 → 除以最大值归一化，返回帧中心时间与强度；
- ``detect_onsets``：自适应阈值 ``median + delta * std`` → 局部极大 → 按强度
  从高到低做 ``MIN_GAP`` 非极大抑制 → 时间升序输出，强度再归一到 1.0；
- ``estimate_tempo``：对起音脉冲序列做自相关，在 [min_bpm, max_bpm] 内取基频
  周期并用起音间隔（IOI）精修，返回 1 位小数 BPM。

仅依赖标准库与 numpy；导入无副作用。
"""

from __future__ import annotations

import numpy as np

from backend.constants import SR

FRAME: int = 2048
HOP: int = 256
SMOOTH: int = 3
DELTA: float = 0.8
MIN_GAP: float = 0.03

#: 分块计算 STFT，避免长音频（10 分钟）一次性占用过多内存。
_CHUNK_FRAMES: int = 256
#: estimate_tempo 的脉冲序列时间分辨率（1 ms）。
_PULSE_RATE: float = 1000.0


def _as_1d_float(samples: np.ndarray) -> np.ndarray:
    array = np.asarray(samples, dtype=np.float64)
    if array.ndim != 1:
        array = array.reshape(-1)
    return array


def onset_strength(
    samples: np.ndarray,
    sr: int = SR,
    frame: int = FRAME,
    hop: int = HOP,
) -> tuple[np.ndarray, np.ndarray]:
    """计算谱通量起音强度曲线。

    返回 ``(times, strength)``：帧中心时间（秒，float64）与归一化到 [0, 1] 的强度
    （峰值 1.0；音频短于一帧时返回两个空数组）。
    """
    if sr <= 0:
        raise ValueError("sr 必须为正数")
    if frame < 16:
        raise ValueError("frame 至少为 16 个采样点")
    if hop <= 0:
        raise ValueError("hop 必须为正整数")

    x = _as_1d_float(samples)
    empty = np.zeros(0, dtype=np.float64)
    if x.size < frame:
        return empty, empty.copy()

    # 两端补零一个帧长：保证音频开头的起音也落在窗口中心附近（否则 Hann 窗
    # 在 t=0 处权重为 0，首个起音必然漏检）。帧中心时间相应回移到原始时间轴。
    pad = frame
    x = np.pad(x, (pad, pad))
    n_frames = 1 + (x.size - frame) // hop
    window = np.hanning(frame)
    flux = np.zeros(n_frames, dtype=np.float64)
    previous_spectrum: np.ndarray | None = None

    for start in range(0, n_frames, _CHUNK_FRAMES):
        stop = min(start + _CHUNK_FRAMES, n_frames)
        frame_index = np.arange(start, stop, dtype=np.int64)[:, None]
        sample_index = frame_index * hop + np.arange(frame, dtype=np.int64)[None, :]
        frames = x[sample_index]
        # 去直流，避免录音偏移在相邻帧间产生虚假通量
        frames = frames - frames.mean(axis=1, keepdims=True)
        spectrum = np.abs(np.fft.rfft(frames * window, axis=1))

        if previous_spectrum is None:
            if stop - start > 1:
                flux[start + 1 : stop] = np.maximum(
                    0.0, np.diff(spectrum, axis=0)
                ).sum(axis=1)
        else:
            shifted = np.vstack([previous_spectrum, spectrum[:-1]])
            flux[start:stop] = np.maximum(0.0, spectrum - shifted).sum(axis=1)
        previous_spectrum = spectrum[-1]

    if SMOOTH > 1:
        kernel = np.ones(SMOOTH, dtype=np.float64) / SMOOTH
        flux = np.convolve(flux, kernel, mode="same")

    peak = float(flux.max()) if flux.size else 0.0
    if peak > 0.0:
        flux = flux / peak
    else:
        flux = np.zeros_like(flux)

    times = (
        hop * np.arange(n_frames, dtype=np.float64) + frame / 2.0 - pad
    ) / float(sr)
    return np.asarray(times, dtype=np.float64), np.asarray(flux, dtype=np.float64)


def _local_maxima(values: np.ndarray) -> np.ndarray:
    """返回一维数组的局部极大下标（平台期取最右点，避免重复峰）。"""
    if values.size < 2:
        return np.zeros(0, dtype=np.int64)
    indices: list[int] = []
    if values[0] >= values[1]:
        indices.append(0)
    indices.extend(
        int(i)
        for i in range(1, values.size - 1)
        if values[i] > values[i - 1] and values[i] >= values[i + 1]
    )
    if values[-1] > values[-2]:
        indices.append(values.size - 1)
    return np.asarray(sorted(set(indices)), dtype=np.int64)


def _refine_peak_offset(strength: np.ndarray, index: int) -> float:
    """抛物线插值估计峰值的亚帧偏移（单位：帧，范围 [-0.5, 0.5]）。"""
    if index <= 0 or index >= strength.size - 1:
        return 0.0
    left = float(strength[index - 1])
    center = float(strength[index])
    right = float(strength[index + 1])
    denominator = left - 2.0 * center + right
    if abs(denominator) < 1e-12:
        return 0.0
    offset = 0.5 * (left - right) / denominator
    return float(np.clip(offset, -0.5, 0.5))


def detect_onsets(
    samples: np.ndarray,
    sr: int = SR,
    frame: int = FRAME,
    hop: int = HOP,
    delta: float = DELTA,
    min_gap: float = MIN_GAP,
) -> dict[str, np.ndarray]:
    """检测起音。

    返回 ``{"times": float64[], "strengths": float64[]}``：两数组等长，``times``
    严格升序，``strengths`` 位于 [0, 1] 且最大值为 1.0；无起音时均为空数组。
    """
    if not np.isfinite(delta) or delta < 0:
        raise ValueError("delta 必须为非负有限数")
    if not np.isfinite(min_gap) or min_gap < 0:
        raise ValueError("min_gap 必须为非负有限数")

    times, strength = onset_strength(samples, sr=sr, frame=frame, hop=hop)
    empty = {
        "times": np.zeros(0, dtype=np.float64),
        "strengths": np.zeros(0, dtype=np.float64),
    }
    if strength.size == 0:
        return empty
    peak = float(strength.max())
    if peak <= 0.0:
        return empty

    threshold = float(np.median(strength) + delta * np.std(strength))
    candidates = _local_maxima(strength)
    if candidates.size == 0:
        return empty
    candidates = candidates[strength[candidates] > threshold]
    if candidates.size == 0:
        return empty

    # 按强度从高到低做非极大抑制，强度并列时保留较早者（argsort 稳定）
    order = candidates[np.argsort(-strength[candidates], kind="stable")]
    kept: list[int] = []
    kept_times: list[float] = []
    for index in order:
        candidate_time = float(times[index])
        if kept_times:
            if np.min(np.abs(np.asarray(kept_times) - candidate_time)) < min_gap:
                continue
        kept.append(int(index))
        kept_times.append(candidate_time)

    kept.sort(key=lambda i: times[i])
    frame_hop_s = hop / float(sr)
    out_times = np.asarray(
        [
            float(times[i]) + _refine_peak_offset(strength, i) * frame_hop_s
            for i in kept
        ],
        dtype=np.float64,
    )
    out_strengths = np.asarray([float(strength[i]) for i in kept], dtype=np.float64)
    # 补零分析会让 t=0 附近的帧中心落到负时间；起音时间不应早于音频起点。
    out_times = np.maximum(out_times, 0.0)
    out_times = _refine_onset_times(samples, out_times, sr)
    if out_times.size > 1:
        monotonic = np.concatenate(([True], np.diff(out_times) > 0.0))
        out_times = out_times[monotonic]
        out_strengths = out_strengths[monotonic]
    max_strength = float(out_strengths.max()) if out_strengths.size else 0.0
    if max_strength > 0.0:
        out_strengths = out_strengths / max_strength
    return {"times": out_times, "strengths": out_strengths}


def _refine_onset_times(
    samples: np.ndarray, times: np.ndarray, sr: int
) -> np.ndarray:
    """把谱通量峰回推到局部能量上升沿，减小分析窗造成的系统性偏早。

    通量峰往往出现在拨弦进入 Hann 窗之后、到达窗中心之前，点击轨可偏早
    约 15 ms。用短窗 RMS 从峰前回溯到上升沿，通常能把误差收到几毫秒内。
    """
    if times.size == 0:
        return times
    x = _as_1d_float(samples)
    win = 256
    hop = 64
    if x.size < win or sr <= 0:
        return times
    n_frames = 1 + (x.size - win) // hop
    if n_frames <= 1:
        return times
    index = np.arange(win, dtype=np.int64)[None, :] + hop * np.arange(
        n_frames, dtype=np.int64
    )[:, None]
    rms = np.sqrt(np.mean(x[index] * x[index], axis=1))
    rms_times = (hop * np.arange(n_frames, dtype=np.float64) + win / 2.0) / float(sr)
    refined = np.asarray(times, dtype=np.float64).copy()
    for i, onset in enumerate(times):
        mask = (rms_times >= float(onset) - 0.03) & (rms_times <= float(onset) + 0.02)
        if not np.any(mask):
            continue
        local_t = rms_times[mask]
        local = rms[mask]
        peak = float(local.max())
        threshold = max(0.2 * peak, 1e-4)
        peak_index = int(np.argmax(local))
        walk = peak_index
        while walk > 0 and local[walk] >= threshold:
            walk -= 1
        candidate = float(local_t[min(walk + 1, local_t.size - 1)])
        if abs(candidate - float(onset)) <= 0.025:
            refined[i] = max(0.0, candidate)
    if refined.size > 1:
        for i in range(1, refined.size):
            if refined[i] <= refined[i - 1]:
                refined[i] = refined[i - 1] + 1e-4
    return refined


def estimate_tempo(
    times,
    strengths=None,
    min_bpm: float = 40.0,
    max_bpm: float = 240.0,
    default_bpm: float = 120.0,
) -> float:
    """由起音时间估计速度（BPM，1 位小数）。

    方法：把起音映射为 1 ms 分辨率的加权脉冲序列，用 FFT 计算自相关，在
    ``[60/max_bpm, 60/min_bpm]`` 的延迟范围内找基频周期（取“最靠前且不低于
    最强峰 55%”的局部极大，避免倍周期歧义），再用起音间隔（IOI）精修。
    起音少于 2 个时返回 ``default_bpm``（并夹到 [min_bpm, max_bpm]）。
    """
    if not np.isfinite(min_bpm) or min_bpm <= 0:
        raise ValueError("min_bpm 必须为正数")
    if not np.isfinite(max_bpm) or max_bpm <= min_bpm:
        raise ValueError("max_bpm 必须大于 min_bpm")
    if not np.isfinite(default_bpm) or default_bpm <= 0:
        raise ValueError("default_bpm 必须为正数")

    fallback = float(np.clip(default_bpm, min_bpm, max_bpm))

    onset_times = np.asarray(times, dtype=np.float64).reshape(-1)
    if onset_times.size < 2:
        return round(fallback, 1)
    if np.any(~np.isfinite(onset_times)):
        onset_times = onset_times[np.isfinite(onset_times)]
        if onset_times.size < 2:
            return round(fallback, 1)

    if strengths is None:
        weights = np.ones(onset_times.size, dtype=np.float64)
    else:
        weights = np.asarray(strengths, dtype=np.float64).reshape(-1)
        if weights.size != onset_times.size:
            raise ValueError("strengths 长度必须与 times 一致")
        weights = np.clip(np.nan_to_num(weights, nan=0.0), 0.0, None)
        if float(weights.sum()) <= 0.0:
            weights = np.ones(onset_times.size, dtype=np.float64)

    order = np.argsort(onset_times, kind="stable")
    onset_times = onset_times[order]
    weights = weights[order]

    # 去重（同一毫秒内的重复起音）
    unique_mask = np.concatenate(([True], np.diff(onset_times) > 1e-6))
    onset_times = onset_times[unique_mask]
    weights = weights[unique_mask]
    if onset_times.size < 2:
        return round(fallback, 1)
    onset_times, weights = _cluster_strum_onsets(onset_times, weights)
    if onset_times.size < 2:
        return round(fallback, 1)

    min_lag = int(np.floor(60.0 / float(max_bpm) * _PULSE_RATE))
    max_lag = int(np.ceil(60.0 / float(min_bpm) * _PULSE_RATE))
    min_lag = max(1, min_lag)
    if max_lag <= min_lag:
        return round(fallback, 1)

    span = float(onset_times[-1] - onset_times[0])
    pulse_length = int(np.ceil(span * _PULSE_RATE)) + max_lag + 4
    pulse = np.zeros(pulse_length, dtype=np.float64)
    positions = np.round((onset_times - onset_times[0]) * _PULSE_RATE).astype(np.int64)
    positions = np.clip(positions, 0, pulse_length - 1)
    np.add.at(pulse, positions, weights)

    n_fft = 1
    while n_fft < pulse_length * 2:
        n_fft <<= 1
    spectrum = np.fft.rfft(pulse, n_fft)
    autocorr = np.fft.irfft(spectrum * np.conj(spectrum), n_fft)[:pulse_length]
    if autocorr[0] <= 0.0:
        return round(fallback, 1)
    autocorr = autocorr / autocorr[0]
    max_lag = min(max_lag, autocorr.size - 1)
    if max_lag <= min_lag:
        return round(fallback, 1)

    segment = autocorr[min_lag : max_lag + 1]
    if segment.size == 0:
        return round(fallback, 1)
    local = _local_maxima(segment)
    if local.size == 0:
        best_lag = min_lag + int(np.argmax(segment))
    else:
        peak_lags = min_lag + local
        peak_values = autocorr[peak_lags]
        strongest = float(peak_values.max())
        if strongest <= 0.0:
            return round(fallback, 1)
        qualified = peak_lags[peak_values >= 0.55 * strongest]
        best_lag = int(qualified.min())

    period = best_lag / _PULSE_RATE
    if period <= 0.0:
        return round(fallback, 1)

    # 用起音间隔精修周期：IOI 处于候选周期 1–4 倍附近时取 ioi/k
    iois = np.diff(onset_times)
    estimates: list[np.ndarray] = []
    for multiple in range(1, 5):
        target = period * multiple
        tolerance = max(0.12 * target, 0.004)
        near = iois[np.abs(iois - target) <= tolerance]
        if near.size:
            estimates.append(near / float(multiple))
    if estimates:
        period = float(np.median(np.concatenate(estimates)))
    if period <= 0.0:
        return round(fallback, 1)

    bpm = 60.0 / period
    # 倍频/分频折叠到允许范围（用户可在 UI 里覆盖 BPM）
    guard = 0
    while bpm > float(max_bpm) and guard < 8:
        bpm /= 2.0
        guard += 1
    while bpm < float(min_bpm) and guard < 8:
        bpm *= 2.0
        guard += 1
    bpm = float(np.clip(bpm, min_bpm, max_bpm))
    bpm = _fold_double_time(bpm, onset_times, min_bpm, max_bpm)
    return round(float(np.clip(bpm, min_bpm, max_bpm)), 1)


def _cluster_strum_onsets(
    times: np.ndarray, weights: np.ndarray, gap: float = 0.10
) -> tuple[np.ndarray, np.ndarray]:
    """扫弦会在 ~100 ms 内留下一串起音；速度估计前先收成一次事件。

    仅当间隔分布同时出现大量短间隔与长间隔时才合并，避免把均匀十六分
    音符并掉。
    """
    if times.size < 6:
        return times, weights
    iois = np.diff(times)
    if iois.size == 0:
        return times, weights
    short_ratio = float(np.mean(iois < 0.10))
    long_ratio = float(np.mean(iois >= 0.28))
    if short_ratio < 0.25 or long_ratio < 0.25:
        return times, weights

    clustered_times = [float(times[0])]
    clustered_weights = [float(weights[0])]
    last_raw = float(times[0])
    for time_s, weight in zip(times[1:], weights[1:]):
        time_s = float(time_s)
        weight = float(weight)
        if time_s - last_raw <= gap:
            clustered_weights[-1] = max(clustered_weights[-1], weight)
            last_raw = time_s
        else:
            clustered_times.append(time_s)
            clustered_weights.append(weight)
            last_raw = time_s
    return (
        np.asarray(clustered_times, dtype=np.float64),
        np.asarray(clustered_weights, dtype=np.float64),
    )


def _fold_double_time(
    bpm: float,
    times: np.ndarray,
    min_bpm: float,
    max_bpm: float,
) -> float:
    """十六分音符常被估成双倍速；若半速周期同样稳定则折回。

    起音间隔若密到十六分音符一级（约 < 155 ms），240 BPM 附近的估计更常
    对应 120 BPM 的十六分，而不是 240 BPM 的四分音符点击轨（间隔约 250 ms）。
    """
    if bpm < 220.0 or times.size < 4:
        return bpm
    half = bpm / 2.0
    if half < float(min_bpm) or half > float(max_bpm):
        return bpm
    iois = np.diff(times)
    # 240 BPM 点击轨间隔约 250 ms；120 BPM 十六分音符间隔约 125 ms。
    if iois.size > 0 and float(np.median(iois)) < 0.155:
        return half
    return bpm
