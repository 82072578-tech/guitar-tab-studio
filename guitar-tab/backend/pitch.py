"""YIN 音高追踪与单音旋律音符切分（SPEC.md §4.3 / §5.2）。

实现分两层：

1. :func:`track_pitch`：逐帧 YIN（差分函数 + 累积均值归一化 + 抛物线插值），
   帧长 2048、hop 256、采样率 22050，音高搜索范围 65–1400 Hz。输出
   ``times/freqs/confidence/rms``（等长 float64）；``freqs[i] == 0`` 表示该帧
   无可靠音高（静音、能量过低或非周期噪声）。置信度按 SPEC
   ``confidence = clamp(1 - d'(τ), 0, 1)`` 标定，并用谐波能量校验修正八度错误。
2. :func:`extract_notes`：把连续的有效音高帧切成音符段（SPEC §5.2 冻结规则），
   再做三类工程化修补：

   - 同音高且间隙 < 0.04 s 的相邻段合并（SPEC 规则 3）；
   - 短暂的八度跳变（≤ 120 ms 且与相邻长段相差恰好 12 个半音）回并到相邻段，
     抑制 YIN 在换音/衰减尾部的偶发八度误判；
   - 对同一音高内部由谱能量低谷/新起音分开的重复音重新切分（避免把两次同音
     弹奏合并成一个长音）；
   - 逐帧修正弱基频低八度，并把中高音吸附到邻近谱峰，减轻扫弦时的音高抖动。

输出 note dict 严格为 SPEC §2.1 的五个键，按 ``start`` 升序且互不重叠。

设计约束：只依赖标准库与 numpy，固定随机种子时结果完全可复现（本模块不使用
随机数）。
"""

from __future__ import annotations

import math

import numpy as np

from backend.constants import SR
from backend.onset import detect_onsets

# ---------------------------------------------------------------------------
# SPEC §4.3 冻结常量
# ---------------------------------------------------------------------------

FRAME: int = 2048
HOP: int = 256
FMIN: float = 65.0
FMAX: float = 1400.0
YIN_THRESHOLD: float = 0.15
MIN_NOTE_DURATION: float = 0.06
MAX_MIDI: int = 84

# ---------------------------------------------------------------------------
# 内部标定常量（tests/test_pitch.py 固化；更改需同步更新测试与 SPEC 附录）
# ---------------------------------------------------------------------------

#: 绝对静音门限（RMS，样本已按 32768 归一）。低于此值视为无声帧。
SILENCE_RMS: float = 5e-4
#: 有效帧最低置信度（SPEC §5.2 规则 1）。
MIN_FRAME_CONFIDENCE: float = 0.5
#: 同音高相邻段的合并间隙（SPEC §5.2 规则 3）。
MERGE_GAP: float = 0.04
#: 可被回并的短暂八度跳变的最大时长。
OCTAVE_JUMP_MAX_DURATION: float = 0.12
#: 八度纠错要求候选音高的谐波得分至少为当前候选的多少倍。
OCTAVE_SCORE_RATIO: float = 1.30
#: 重复同音切分：谱能量低谷相对两侧峰值的最低比例。
ENERGY_VALLEY_RATIO: float = 0.55
#: 重复同音切分：两侧峰值至少达到该 RMS 才认为存在两个可听事件。
ENERGY_PEAK_RMS: float = 2e-3
#: 重复同音切分：切点后新起音相对低谷的最小上升倍数（区分“新音 attack”与
#: 单音内部的衰减/拍频起伏）。
ENERGY_RISE_RATIO: float = 1.30
#: 起音对齐容差（秒）：段首帧与 onset 相距在此范围内时用 onset 作为音符起点。
ONSET_ALIGN_TOLERANCE: float = 0.06
#: 分块处理帧数，限制长音频的峰值内存。
_CHUNK_FRAMES: int = 256
#: YIN 谐波能量校验使用的谐波次数与权重（与 benchmark 合成音幅度比一致）。
_HARMONIC_WEIGHTS: tuple[float, ...] = (1.0, 0.5, 0.33, 0.25, 0.2, 0.16)
#: 谱可信度下限：候选基频的前 6 次谐波加权能量相对全谱峰值的比例。低于该
#: 值的帧视为“YIN 锁到了噪声的伪周期”，按无可靠音高处理（freq=0）。
TONALITY_MIN: float = 0.08
#: 频谱峰值搜索容差（bin 数），吸收 ±5 音分微失谐与 FFT 栅栏效应。
_PEAK_BIN_TOLERANCE: int = 2
#: 弱基频抬升：基频能量低于最强 2/3/4 倍频的该比例时，改跟真实基频。
_FUNDAMENTAL_LIFT_RATIO: float = 0.28
#: 把 YIN 频率吸附到邻近谱峰的最大音分偏差。
_SNAP_CENTS: float = 90.0
#: 谱峰吸附要求峰值至少比当前频率处强这么多倍。
_SNAP_MAG_RATIO: float = 1.20
#: 谱峰吸附的最低频率（Hz）；更低音用 YIN 周期，避免粗 FFT 栅栏把低音拉偏。
_SNAP_MIN_HZ: float = 160.0
#: 有声帧频率的中值滤波半宽（帧）。
_PITCH_MEDIAN_RADIUS: int = 2
#: 二次谱分析 FFT 长度，提高中高音谱峰分辨率。
_REFINE_FFT: int = 8192


def _as_1d_float(samples: np.ndarray) -> np.ndarray:
    """把输入统一成 float64 一维数组（与 onset.py 的处理一致）。"""
    array = np.asarray(samples, dtype=np.float64)
    if array.ndim != 1:
        array = array.reshape(-1)
    return array


def _validate_common(
    sr: int, frame: int, hop: int, fmin: float, fmax: float, threshold: float
) -> None:
    """校验音高追踪公共参数（非法时抛 ``ValueError``）。"""
    if isinstance(sr, bool) or not isinstance(sr, (int, np.integer)) or int(sr) <= 0:
        raise ValueError("sr 必须为正整数")
    if isinstance(frame, bool) or not isinstance(frame, (int, np.integer)) or int(frame) < 16:
        raise ValueError("frame 至少为 16 个采样点")
    if isinstance(hop, bool) or not isinstance(hop, (int, np.integer)) or int(hop) <= 0:
        raise ValueError("hop 必须为正整数")
    for name, value in (("fmin", fmin), ("fmax", fmax), ("threshold", threshold)):
        if not np.isfinite(value):
            raise ValueError(f"{name} 必须是有限数")
    if not 0.0 < float(fmin) < float(fmax):
        raise ValueError("必须满足 0 < fmin < fmax")
    if float(fmax) >= float(sr) / 2.0:
        raise ValueError("fmax 必须低于 Nyquist 频率")
    if not 0.0 <= float(threshold) <= 1.0:
        raise ValueError("threshold 必须在 0–1 之间")


def _frame_times(n_frames: int, frame: int, hop: int, sr: int, pad: int) -> np.ndarray:
    """帧中心时间（秒），已扣除两端补零带来的时间偏移。"""
    return (hop * np.arange(n_frames, dtype=np.float64) + frame / 2.0 - pad) / float(sr)


def _iter_frames(
    x: np.ndarray, frame: int, hop: int, chunk: int = _CHUNK_FRAMES
):
    """两端补零一个帧长后逐块产出 ``(start_index, frames)``。

    补零使 60 ms 量级的短音也能得到足够多的分析帧（否则短于一帧的输入直接
    无帧可分析），与 ``onset.onset_strength`` 的时间轴约定保持一致。
    """
    pad = frame
    padded = np.pad(x, (pad, pad), mode="constant")
    n_frames = 1 + (padded.size - frame) // hop
    for start in range(0, n_frames, chunk):
        stop = min(start + chunk, n_frames)
        index = np.arange(start, stop, dtype=np.int64)[:, None] * hop + np.arange(
            frame, dtype=np.int64
        )[None, :]
        yield start, padded[index]


def _difference_cmnd(frames: np.ndarray, tau_max: int) -> np.ndarray:
    """计算每帧的累积均值归一化差分函数 d'(τ)，τ = 1..tau_max。

    用 FFT 自相关加速：``d(τ)=Σ(x[j]-x[j+τ])²`` 展开为平方和与互相关，
    O(n log n) 而非 O(n·τ)。返回形状 ``(n_frames, tau_max)``，第 0 列对应 τ=1。
    """
    n_frames, width = frames.shape
    n_fft = 1 << int(math.ceil(math.log2(2 * width)))
    spectrum = np.fft.rfft(frames, n_fft, axis=1)
    power_spectrum = spectrum.real * spectrum.real + spectrum.imag * spectrum.imag
    autocorrelation = np.fft.irfft(power_spectrum, n_fft, axis=1)[:, :width]

    cumulative = np.zeros((n_frames, width + 1), dtype=np.float64)
    np.cumsum(frames * frames, axis=1, out=cumulative[:, 1:])
    total_power = cumulative[:, width]
    taus = np.arange(1, tau_max + 1, dtype=np.int64)
    # d(τ) = Σ_{j<W-τ} x[j]² + Σ_{j<W-τ} x[j+τ]² - 2·r(τ)
    difference = (
        cumulative[:, width - taus]
        + total_power[:, None]
        - cumulative[:, taus]
        - 2.0 * autocorrelation[:, taus]
    )
    np.maximum(difference, 0.0, out=difference)

    running = np.cumsum(difference, axis=1)
    cmnd = difference * taus[None, :] / np.maximum(running, 1e-12)
    return cmnd


def _parabolic_offset(values: np.ndarray, indices: np.ndarray) -> np.ndarray:
    """对一维曲线在给定下标处做抛物线插值，返回 [-0.5, 0.5] 的亚采样偏移。"""
    n_frames, width = values.shape
    offsets = np.zeros(n_frames, dtype=np.float64)
    inner = (indices > 0) & (indices < width - 1)
    if not np.any(inner):
        return offsets
    rows = np.flatnonzero(inner)
    cols = indices[rows]
    left = values[rows, cols - 1]
    center = values[rows, cols]
    right = values[rows, cols + 1]
    denominator = left - 2.0 * center + right
    valid = np.abs(denominator) > 1e-12
    delta = np.zeros(rows.size, dtype=np.float64)
    delta[valid] = 0.5 * (left[valid] - right[valid]) / denominator[valid]
    offsets[rows] = np.clip(delta, -0.5, 0.5)
    return offsets


def _band_magnitude(
    magnitude: np.ndarray, frequencies: np.ndarray, sr: int, n_fft: int
) -> np.ndarray:
    """在给定频率附近取频谱峰值的幅度（± ``_PEAK_BIN_TOLERANCE`` 个 bin）。

    参数 ``magnitude`` 形状 ``(n_frames, n_bins)``，``frequencies`` 形状
    ``(n_frames, n_candidates, n_harmonics)``；返回同形状的幅度矩阵。
    """
    bins = np.rint(frequencies * n_fft / float(sr)).astype(np.int64)
    n_bins = magnitude.shape[1]
    offsets = np.arange(-_PEAK_BIN_TOLERANCE, _PEAK_BIN_TOLERANCE + 1, dtype=np.int64)
    bins = bins[..., None] + offsets  # (frames, candidates, harmonics, bins)
    bins = np.clip(bins, 0, n_bins - 1)
    frames_index = np.arange(magnitude.shape[0], dtype=np.int64)[
        :, None, None, None
    ]
    gathered = magnitude[frames_index, bins]
    return gathered.max(axis=-1)


def _harmonic_scores(
    magnitude: np.ndarray, base_freqs: np.ndarray, sr: int, n_fft: int
) -> np.ndarray:
    """对每帧的候选基频计算 6 次谐波加权能量得分。

    ``base_freqs`` 形状 ``(n_frames, n_candidates)``；返回
    ``(n_frames, n_candidates)``。超出 Nyquist 的谐波跳过，权重按
    :data:`_HARMONIC_WEIGHTS`。
    """
    harmonics = np.arange(1, len(_HARMONIC_WEIGHTS) + 1, dtype=np.float64)
    frequencies = base_freqs[:, :, None] * harmonics[None, None, :]
    frequencies = np.where(
        frequencies < 0.95 * sr / 2.0, frequencies, 0.0
    )
    amplitude = _band_magnitude(magnitude, frequencies, sr, n_fft)
    weights = np.asarray(_HARMONIC_WEIGHTS, dtype=np.float64)[None, None, :]
    return (amplitude * weights).sum(axis=2)


def _correct_octaves(
    frequencies: np.ndarray,
    lags: np.ndarray,
    cmnd: np.ndarray,
    best_cmnd: np.ndarray,
    magnitude: np.ndarray,
    sr: int,
    n_fft: int,
    fmin: float,
    fmax: float,
    tau_min: int,
    tau_max: int,
) -> tuple[np.ndarray, np.ndarray]:
    """谐波能量校验：在 f/4、f/3、f/2、f、2f…Nf 中挑选最可信基频。

    YIN 在噪声或弱基频下可能锁到真实周期的整数倍（如 1046.5 Hz 的
    1/15 周期 69.8 Hz）或分数倍。这里以候选频率的前 6 次加权谐波能量为
    判据，在 ``f/4、f/3、f/2、f`` 与 ``2f…Nf``（``N = floor(fmax/fmin)``）
    中选出谐波结构最可信者；仅当其得分显著高于 YIN 原始候选
    （≥ :data:`OCTAVE_SCORE_RATIO` 倍）且该候选延迟处确实低差分时才替换。
    最后用该延迟附近的抛物线插值细化频率。返回 ``(修正后频率, 谱可信度)``；
    谱可信度为所选候选的加权谐波能量与全谱峰值能量之比，用于剔除噪声伪周期
    （见 :data:`TONALITY_MIN`）。
    """
    n_frames = frequencies.size
    if n_frames == 0:
        return frequencies, np.zeros(0, dtype=np.float64)
    max_multiple = max(2, int(math.floor(float(fmax) / float(fmin))))
    ratios = np.concatenate(
        (
            np.asarray([0.25, 1.0 / 3.0, 0.5], dtype=np.float64),
            np.arange(1, max_multiple + 1, dtype=np.float64),
        )
    )
    center = 3
    candidates = frequencies[:, None] * ratios[None, :]
    valid = (
        (candidates >= float(fmin))
        & (candidates <= float(fmax))
        & (frequencies > 0.0)[:, None]
    )
    safe = np.where(valid, candidates, frequencies[:, None])
    scores = _harmonic_scores(magnitude, safe, sr, n_fft)
    scores = np.where(valid, scores, -np.inf)

    rows = np.arange(n_frames, dtype=np.int64)[:, None]
    center_scores = scores[:, center]
    chosen = np.argmax(scores, axis=1)
    chosen_score = scores[np.arange(n_frames, dtype=np.int64), chosen]
    chosen_freq = safe[np.arange(n_frames, dtype=np.int64), chosen]

    # 所选候选延迟附近 ±1 个整数延迟内取最低差分，并做抛物线细化。
    chosen_lags = sr / np.maximum(chosen_freq, 1e-12)
    center_lag = np.rint(chosen_lags).astype(np.int64)
    width = cmnd.shape[1]
    lag_index = center_lag - int(tau_min)
    offsets = np.asarray([-1, 0, 1], dtype=np.int64)
    search = np.clip(lag_index[:, None] + offsets[None, :], 0, width - 1)
    local = cmnd[np.arange(n_frames, dtype=np.int64)[:, None], search]
    best_pos = np.argmin(local, axis=1)
    best_index = search[np.arange(n_frames, dtype=np.int64), best_pos]
    chosen_cmnd = local[np.arange(n_frames, dtype=np.int64), best_pos]
    refined = sr / (
        float(tau_min)
        + best_index.astype(np.float64)
        + _parabolic_offset(cmnd, best_index)
    )

    # 谐波得分是最强证据（低信噪比下所选候选的得分可达次优候选的 10 倍以上），
    # 周期差分阈值相应放宽；谱可信度（tonality）负责最终剔除纯噪声帧。
    periodic = chosen_cmnd <= np.maximum(0.8, best_cmnd * 2.5)
    better = center_scores > 0.0
    ratio = np.where(better, chosen_score / np.maximum(center_scores, 1e-12), 0.0)
    fix = (
        (chosen != center)
        & np.isfinite(chosen_score)
        & (ratio >= OCTAVE_SCORE_RATIO)
        & periodic
    )
    corrected = frequencies.copy()
    corrected[fix] = refined[fix]
    # 谱可信度：所选候选的前 6 次谐波能量 / 全谱峰值能量（按权重和归一）。
    peak_index = max(1, int(0.5 * float(fmin) * n_fft / float(sr)))
    peak = magnitude[:, peak_index:].max(axis=1)
    weight_sum = float(np.sum(_HARMONIC_WEIGHTS))
    tonality = chosen_score / np.maximum(peak * weight_sum, 1e-12)
    return corrected, tonality


def track_pitch(
    samples: np.ndarray,
    sr: int = SR,
    frame: int = FRAME,
    hop: int = HOP,
    fmin: float = FMIN,
    fmax: float = FMAX,
    threshold: float = YIN_THRESHOLD,
) -> dict[str, np.ndarray]:
    """逐帧 YIN 音高追踪（SPEC §4.3 / §5.2）。

    参数
    ----
    samples : 一维时域波形（float，已按 32768 归一时 ``rms ∈ [0, 1]``）。
    sr : 采样率，默认 22050。
    frame / hop : 分析帧长与帧移。
    fmin / fmax : 允许音高范围（Hz）。
    threshold : YIN 累积均值归一化差分的绝对阈值。

    返回
    ----
    ``{"times", "freqs", "confidence", "rms"}``，均为等长 float64 数组：
    帧中心时间（秒）、音高（Hz，0 表示无可靠音高）、置信度（0–1）、
    均方根幅度（按 32768 归一）。
    """
    _validate_common(sr, frame, hop, fmin, fmax, threshold)
    sr = int(sr)
    frame = int(frame)
    hop = int(hop)
    x = _as_1d_float(samples)
    if x.size == 0:
        empty = np.zeros(0, dtype=np.float64)
        return {
            "times": empty,
            "freqs": empty.copy(),
            "confidence": empty.copy(),
            "rms": empty.copy(),
        }
    if np.any(~np.isfinite(x)):
        raise ValueError("samples 不能包含 NaN 或 Inf")

    tau_min = max(2, int(math.ceil(sr / float(fmax))))
    tau_max = min(frame - 2, int(math.floor(sr / float(fmin))))
    if tau_max <= tau_min:
        raise ValueError("fmin/fmax 与 frame 组合后没有可用的 YIN 延迟范围")

    n_frames_total = 1 + (x.size + 2 * frame - frame) // hop
    times = _frame_times(n_frames_total, frame, hop, sr, pad=frame)
    freqs = np.zeros(n_frames_total, dtype=np.float64)
    confidence = np.zeros(n_frames_total, dtype=np.float64)
    rms = np.zeros(n_frames_total, dtype=np.float64)
    n_fft = 1 << int(math.ceil(math.log2(2 * frame)))
    window = np.hanning(frame)

    for start, frames in _iter_frames(x, frame, hop):
        stop = start + frames.shape[0]
        raw_rms = np.sqrt(np.mean(frames * frames, axis=1))
        rms[start:stop] = raw_rms

        centered = frames - frames.mean(axis=1, keepdims=True)
        cmnd = _difference_cmnd(centered, tau_max)
        band = cmnd[:, tau_min - 1 : tau_max]
        below = band < float(threshold)
        has_candidate = below.any(axis=1)
        first_below = below.argmax(axis=1)
        band_min = band.argmin(axis=1)

        # YIN 的“首个低于阈值的谷”指首个低于阈值的**局部极小**，而不是首个
        # 采样点：衰减包络会让 d' 在真实周期前几十个采样点就缓慢跌破阈值，
        # 若取首个采样点会把音高系统性地抬高（实测 +50…+80 音分）。
        width = band.shape[1]
        left = np.concatenate([band[:, :1], band[:, :-1]], axis=1)
        right = np.concatenate([band[:, 1:], band[:, -1:]], axis=1)
        local_min = (band <= left) & (band <= right) & below
        positions = np.broadcast_to(
            np.arange(width, dtype=np.int64), band.shape
        )
        next_min_at_or_after = np.minimum.accumulate(
            np.where(local_min, positions, width)[:, ::-1], axis=1
        )[:, ::-1]
        first_min = np.take_along_axis(
            next_min_at_or_after, first_below[:, None], axis=1
        )[:, 0]
        best_index = np.where(
            has_candidate & (first_min < width),
            first_min,
            np.where(has_candidate, first_below, band_min),
        )
        best_value = band[np.arange(frames.shape[0]), best_index]
        best_lag = tau_min + best_index
        # 抛物线插值把整数延迟细化到亚采样精度。
        offsets = _parabolic_offset(band, best_index)
        best_freq = sr / (best_lag.astype(np.float64) + offsets)

        spectrum = np.abs(np.fft.rfft(centered * window, n_fft, axis=1))
        best_freq, tonality = _correct_octaves(
            best_freq,
            best_lag,
            band,
            best_value,
            spectrum,
            sr,
            n_fft,
            fmin,
            fmax,
            tau_min,
            tau_max,
        )

        frame_confidence = np.clip(1.0 - best_value, 0.0, 1.0)
        # 噪声伪周期：YIN 在长延迟处找到的低频“周期”在前 6 次谐波位置没有
        # 能量支撑，判为无可靠音高（freq=0、confidence=0）。
        tonal = tonality >= TONALITY_MIN
        best_freq = np.where(tonal, best_freq, 0.0)
        # 静音帧：freq=0、confidence=0（SPEC §5.2）。
        silent = raw_rms < SILENCE_RMS
        best_freq = np.where(silent, 0.0, best_freq)
        frame_confidence = np.where(silent | ~tonal, 0.0, frame_confidence)

        freqs[start:stop] = best_freq
        confidence[start:stop] = frame_confidence

    freqs = _refine_pitch_frames(x, times, freqs, sr, fmax)
    return {
        "times": np.asarray(times, dtype=np.float64),
        "freqs": np.asarray(freqs, dtype=np.float64),
        "confidence": np.asarray(confidence, dtype=np.float64),
        "rms": np.asarray(rms, dtype=np.float64),
    }


def _spectrum_mag_at(
    spectrum: np.ndarray, freq: float, sr: int, n_fft: int
) -> float:
    """取频谱在 ``freq`` 附近 ±2 bin 的最大幅度。"""
    if freq <= 0.0 or freq >= 0.95 * sr / 2.0:
        return 0.0
    bin_index = int(round(freq * n_fft / float(sr)))
    bin_index = min(max(bin_index, 1), spectrum.size - 2)
    lo = max(0, bin_index - 2)
    hi = min(spectrum.size, bin_index + 3)
    return float(spectrum[lo:hi].max())


def _refine_pitch_frames(
    samples: np.ndarray,
    times: np.ndarray,
    freqs: np.ndarray,
    sr: int,
    fmax: float,
) -> np.ndarray:
    """修正弱基频低八度、把中高音吸附到谱峰，并做短时中值平滑。

    和弦/扫弦时 YIN 容易锁到缺失基频的低八度（例如把 C4 听成 C2），
    或被邻弦拉到半音之间。这里用局部频谱检查基频是否真实存在，再把
    中高音收到最近的稳定谱峰；单音旋律的 YIN 结果通常已经正确，不会被改写。
    """
    if freqs.size == 0:
        return freqs
    x = np.asarray(samples, dtype=np.float64).reshape(-1)
    win_len = FRAME
    n_fft = max(_REFINE_FFT, 1 << int(math.ceil(math.log2(2 * win_len))))
    window = np.hanning(win_len)
    freqs_hz = np.fft.rfftfreq(n_fft, 1.0 / float(sr))
    refined = np.asarray(freqs, dtype=np.float64).copy()
    half = win_len // 2

    for index, (time_s, freq) in enumerate(zip(times, refined)):
        freq = float(freq)
        if freq <= 0.0:
            continue
        center = int(round(float(time_s) * sr))
        start = center - half
        frame = np.zeros(win_len, dtype=np.float64)
        src_lo = max(0, start)
        src_hi = min(x.size, start + win_len)
        if src_hi > src_lo:
            frame[src_lo - start : src_hi - start] = x[src_lo:src_hi]
        spectrum = np.abs(np.fft.rfft(frame * window, n_fft))

        for _ in range(3):
            fundamental = _spectrum_mag_at(spectrum, freq, sr, n_fft)
            best_mag = 0.0
            best_freq = freq
            for multiple in (2, 3, 4):
                candidate = freq * multiple
                if candidate > float(fmax):
                    continue
                mag = _spectrum_mag_at(spectrum, candidate, sr, n_fft)
                if mag > best_mag:
                    best_mag = mag
                    best_freq = candidate
            if best_mag > 0.0 and fundamental < _FUNDAMENTAL_LIFT_RATIO * best_mag:
                freq = best_freq
            else:
                break

        if freq >= _SNAP_MIN_HZ:
            low = freq * 2.0 ** (-_SNAP_CENTS / 1200.0)
            high = freq * 2.0 ** (_SNAP_CENTS / 1200.0)
            band = np.flatnonzero((freqs_hz >= low) & (freqs_hz <= high))
            if band.size:
                peak_bin = int(band[int(np.argmax(spectrum[band]))])
                if 1 <= peak_bin < spectrum.size - 1:
                    left = float(spectrum[peak_bin - 1])
                    center_mag = float(spectrum[peak_bin])
                    right = float(spectrum[peak_bin + 1])
                    denom = left - 2.0 * center_mag + right
                    delta = 0.0 if abs(denom) < 1e-12 else 0.5 * (left - right) / denom
                    peak_freq = (peak_bin + delta) * sr / float(n_fft)
                else:
                    peak_freq = peak_bin * sr / float(n_fft)
                if (
                    peak_freq > 0.0
                    and abs(1200.0 * np.log2(peak_freq / freq)) <= _SNAP_CENTS
                    and _spectrum_mag_at(spectrum, peak_freq, sr, n_fft)
                    >= _SNAP_MAG_RATIO * _spectrum_mag_at(spectrum, freq, sr, n_fft)
                ):
                    freq = float(peak_freq)

        if freq > float(fmax) * 1.05:
            freq = float(fmax)
        refined[index] = freq

    radius = _PITCH_MEDIAN_RADIUS
    smoothed = refined.copy()
    for index, freq in enumerate(refined):
        if freq <= 0.0:
            continue
        lo = max(0, index - radius)
        hi = min(refined.size, index + radius + 1)
        voiced = refined[lo:hi]
        voiced = voiced[voiced > 0.0]
        if voiced.size >= 3:
            smoothed[index] = float(np.median(voiced))
    return smoothed


# ---------------------------------------------------------------------------
# 音符切分
# ---------------------------------------------------------------------------

def _midi_from_freq(freq: np.ndarray) -> np.ndarray:
    """频率转最接近的整数 MIDI；非正频率返回 -1。"""
    out = np.full(freq.shape, -1, dtype=np.int64)
    positive = freq > 0.0
    out[positive] = np.rint(69.0 + 12.0 * np.log2(freq[positive] / 440.0)).astype(
        np.int64
    )
    return out


def _mode_midi(segment: dict, midi: np.ndarray, times: np.ndarray) -> int:
    """段内 MIDI 众数；并列时取靠近段中点者（SPEC §5.2 规则 2）。"""
    lo, hi = segment["start_frame"], segment["end_frame"]
    values = midi[lo:hi]
    values = values[values >= 0]
    if values.size == 0:
        return segment["midi"]
    unique, counts = np.unique(values, return_counts=True)
    best = unique[counts == counts.max()]
    if best.size == 1:
        return int(best[0])
    # 并列时取段内该音高首次出现位置最靠近段中点者。
    midpoint = 0.5 * (float(times[lo]) + float(times[hi - 1]))
    distances = []
    for candidate in best:
        matches = np.flatnonzero(values == candidate)
        first_time = float(times[lo + int(matches[0])]) if matches.size else midpoint
        distances.append(abs(first_time - midpoint))
    return int(best[int(np.argmin(distances))])


def _build_segments(valid: np.ndarray, midi: np.ndarray) -> list[dict]:
    """把连续、同 MIDI 的有效帧切成原始段（半开区间 ``[start, end)``）。"""
    segments: list[dict] = []
    n_frames = valid.size
    index = 0
    while index < n_frames:
        if not valid[index]:
            index += 1
            continue
        stop = index + 1
        while stop < n_frames and valid[stop] and midi[stop] == midi[index]:
            stop += 1
        segments.append(
            {
                "start_frame": index,
                "end_frame": stop,
                "midi": int(midi[index]),
            }
        )
        index = stop
    return segments


def _merge_same_pitch(segments: list[dict], frame_duration: float) -> list[dict]:
    """合并同音高且间隙 < :data:`MERGE_GAP` 的相邻段（SPEC §5.2 规则 3）。"""
    if not segments:
        return []
    merged: list[dict] = [dict(segments[0])]
    for segment in segments[1:]:
        previous = merged[-1]
        gap = (segment["start_frame"] - previous["end_frame"]) * frame_duration
        if segment["midi"] == previous["midi"] and gap < MERGE_GAP:
            previous["end_frame"] = segment["end_frame"]
        else:
            merged.append(dict(segment))
    return merged


def _repair_octave_jumps(
    segments: list[dict], hop: int, sr: int
) -> list[dict]:
    """把短暂的八度跳变回并到相邻的长段（工程化修补，见模块 docstring）。"""
    if len(segments) < 3:
        return [dict(segment) for segment in segments]
    frame_duration = hop / float(sr)
    result = [dict(segment) for segment in segments]
    changed = True
    passes = 0
    while changed and passes < 3:
        changed = False
        passes += 1
        index = 0
        while index < len(result):
            segment = result[index]
            duration = (segment["end_frame"] - segment["start_frame"]) * frame_duration
            if duration > OCTAVE_JUMP_MAX_DURATION:
                index += 1
                continue
            absorbed = False
            for neighbor_index in (index - 1, index + 1):
                if not 0 <= neighbor_index < len(result):
                    continue
                neighbor = result[neighbor_index]
                if abs(segment["midi"] - neighbor["midi"]) != 12:
                    continue
                neighbor_duration = (
                    neighbor["end_frame"] - neighbor["start_frame"]
                ) * frame_duration
                if neighbor_duration < 2.0 * OCTAVE_JUMP_MAX_DURATION:
                    continue
                gap = (
                    max(
                        segment["start_frame"] - neighbor["end_frame"],
                        neighbor["start_frame"] - segment["end_frame"],
                        0,
                    )
                    * frame_duration
                )
                if gap > MERGE_GAP:
                    continue
                low = min(segment["start_frame"], neighbor["start_frame"])
                high = max(segment["end_frame"], neighbor["end_frame"])
                neighbor["start_frame"] = low
                neighbor["end_frame"] = high
                result.remove(segment)
                absorbed = True
                break
            if not absorbed:
                index += 1
    result.sort(key=lambda item: item["start_frame"])
    return result


def _onset_frame_index(onset: float, frame: int, hop: int, sr: int) -> int:
    """把 onset 时间映射到最接近的分析帧下标（与 ``times`` 的补零约定一致）。"""
    return int(round((float(onset) * sr + frame / 2.0) / float(hop)))


def _split_at_onsets(
    segments: list[dict],
    onsets: np.ndarray,
    times: np.ndarray,
    frame: int,
    hop: int,
    sr: int,
    min_note_duration: float,
) -> list[dict]:
    """在段内检测到的起音处切分（重复同音的连奏/断奏边界）。

    谱通量起音是“谱能量变化”的直接度量：同一音高连续两次弹奏时，YIN 的有效
    帧会跨过间隙连成一段，仅靠音高稳定性无法分开；以起音时间切分可恢复音符
    边界，并把新段起点对齐到起音时刻（比帧中心更接近真实起点）。
    """
    if onsets.size == 0:
        return [dict(segment) for segment in segments]
    frame_duration = hop / float(sr)
    min_frames = max(1, int(math.ceil(float(min_note_duration) / frame_duration)))
    refined: list[dict] = []
    for segment in segments:
        lo, hi = segment["start_frame"], segment["end_frame"]
        start_time = max(0.0, float(times[lo]))
        end_time = float(times[hi - 1]) + frame_duration
        cuts: list[tuple[int, float]] = []
        for onset in onsets:
            onset = float(onset)
            if onset < start_time + float(min_note_duration) - 1e-9:
                continue
            if onset > end_time - float(min_note_duration) + 1e-9:
                continue
            cut = _onset_frame_index(onset, frame, hop, sr)
            if cut <= lo or cut >= hi:
                continue
            if cut - lo < min_frames or hi - cut < min_frames:
                continue
            cuts.append((cut, onset))
        if not cuts:
            refined.append(dict(segment))
            continue
        cuts.sort()
        deduped: list[tuple[int, float]] = []
        for cut, onset in cuts:
            if not deduped or cut - deduped[-1][0] >= min_frames:
                deduped.append((cut, onset))
        boundaries = [lo] + [cut for cut, _ in deduped] + [hi]
        for index, (begin, end) in enumerate(zip(boundaries[:-1], boundaries[1:])):
            item = {
                "start_frame": int(begin),
                "end_frame": int(end),
                "midi": int(segment["midi"]),
            }
            if index == 0:
                item["start_time"] = start_time
            else:
                item["start_time"] = deduped[index - 1][1]
            refined.append(item)
    return refined


def _align_starts(
    segments: list[dict],
    onsets: np.ndarray,
    times: np.ndarray,
    hop: int,
    sr: int,
    min_note_duration: float,
) -> list[dict]:
    """把段起点吸附到最近的起音时刻（容差 :data:`ONSET_ALIGN_TOLERANCE`）。

    帧中心时间天然滞后/超前于真实起音（分析窗半宽约 46 ms）；起音检测的峰值
    时间误差通常在 10 ms 内，用它校正起点可显著提升音符边界精度。
    """
    if onsets.size == 0:
        return [dict(segment) for segment in segments]
    frame_duration = hop / float(sr)
    aligned: list[dict] = []
    for segment in segments:
        item = dict(segment)
        lo, hi = item["start_frame"], item["end_frame"]
        start_time = float(item.get("start_time", max(0.0, float(times[lo]))))
        end_time = float(times[hi - 1]) + frame_duration
        nearest = int(np.argmin(np.abs(onsets - start_time)))
        candidate = float(onsets[nearest])
        if (
            abs(candidate - start_time) <= ONSET_ALIGN_TOLERANCE
            and candidate < end_time - float(min_note_duration) + 1e-9
        ):
            start_time = max(0.0, candidate)
        item["start_time"] = start_time
        aligned.append(item)
    return aligned


def _refine_with_energy(
    segments: list[dict],
    rms: np.ndarray,
    times: np.ndarray,
    onsets: np.ndarray,
    hop: int,
    sr: int,
    min_note_duration: float,
) -> list[dict]:
    """谱能量兜底切分：起音检测漏掉的重复同音，用“低谷 + 明显回升”识别。

    仅处理段内没有任何起音的段（正常音符的边界已由起音解释），要求切点处
    RMS 低谷显著低于两侧峰值，且切点后 50 ms 内能量相对低谷明显回升（新音
    的 attack）。单音内部因衰减/拍频产生的浅谷不满足回升条件，不会误切。
    """
    frame_duration = hop / float(sr)
    rise_frames = max(3, int(round(0.05 / frame_duration)))
    min_gap_frames = max(1, int(round(float(min_note_duration) / frame_duration)))
    refined: list[dict] = []
    for segment in segments:
        lo, hi = segment["start_frame"], segment["end_frame"]
        start_time = float(segment.get("start_time", max(0.0, float(times[lo]))))
        end_time = float(times[hi - 1]) + frame_duration
        if hi - lo < 8 or float(min_note_duration) <= 0.0:
            refined.append(dict(segment))
            continue
        internal = onsets[
            (onsets > start_time + 0.5 * float(min_note_duration))
            & (onsets < end_time - 0.5 * float(min_note_duration))
        ]
        if internal.size:
            # 段内有起音说明边界已由起音解释（正常情况下 _split_at_onsets 已切），
            # 不再用能量启发式二次切分。
            refined.append(dict(segment))
            continue

        level = rms[lo:hi].astype(np.float64)
        peak = float(level.max()) if level.size else 0.0
        if peak < ENERGY_PEAK_RMS:
            refined.append(dict(segment))
            continue
        smooth = (
            np.convolve(level, np.ones(3, dtype=np.float64) / 3.0, mode="same")
            if level.size >= 3
            else level
        )
        cuts: list[int] = []
        for offset in range(2, smooth.size - 2):
            value = float(smooth[offset])
            left_peak = float(smooth[:offset].max())
            right_peak = float(smooth[offset + 1 :].max())
            if min(left_peak, right_peak) < ENERGY_PEAK_RMS:
                continue
            if value > ENERGY_VALLEY_RATIO * min(left_peak, right_peak):
                continue
            if not (value <= smooth[offset - 1] and value <= smooth[offset + 1]):
                continue
            post = float(
                smooth[offset + 1 : min(smooth.size, offset + 1 + rise_frames)].max()
            )
            pre = float(smooth[max(0, offset - rise_frames) : offset].max())
            if post < ENERGY_RISE_RATIO * value or pre < ENERGY_RISE_RATIO * value:
                continue
            cut = lo + offset
            if not cuts or cut - cuts[-1] >= min_gap_frames:
                cuts.append(cut)
        if not cuts:
            refined.append(dict(segment))
            continue
        boundaries = [lo] + cuts + [hi]
        for index, (begin, end) in enumerate(zip(boundaries[:-1], boundaries[1:])):
            if end - begin < 3:
                continue
            item = {
                "start_frame": int(begin),
                "end_frame": int(end),
                "midi": int(segment["midi"]),
            }
            item["start_time"] = (
                start_time
                if index == 0
                else max(0.0, float(times[int(begin)]))
            )
            refined.append(item)
    return refined


def _segments_to_notes(
    segments: list[dict],
    midi: np.ndarray,
    times: np.ndarray,
    confidence: np.ndarray,
    rms: np.ndarray,
    hop: int,
    sr: int,
    min_note_duration: float,
    max_midi: int,
) -> list[dict]:
    """把帧段转换为 SPEC §2.1 的 note dict 列表（升序、不重叠）。"""
    frame_duration = hop / float(sr)
    total_duration = times[-1] + frame_duration if times.size else 0.0
    notes: list[dict] = []
    for segment in segments:
        lo, hi = segment["start_frame"], segment["end_frame"]
        if hi <= lo:
            continue
        segment_midi = _mode_midi(segment, midi, times)
        if segment_midi < 0 or segment_midi > int(max_midi):
            continue
        start = float(segment.get("start_time", max(0.0, float(times[lo]))))
        start = max(0.0, start)
        end = min(total_duration, float(times[hi - 1]) + frame_duration)
        duration = end - start
        if duration < float(min_note_duration) - 1e-12:
            continue
        segment_rms = float(np.mean(rms[lo:hi])) if hi > lo else 0.0
        velocity = int(
            np.clip(round(1.0 + 126.0 * min(1.0, segment_rms / 0.25)), 1, 127)
        )
        segment_confidence = float(np.mean(confidence[lo:hi])) if hi > lo else 0.0
        notes.append(
            {
                "start": float(start),
                "duration": float(duration),
                "midi": int(segment_midi),
                "velocity": int(velocity),
                "confidence": float(np.clip(segment_confidence, 0.0, 1.0)),
            }
        )

    notes.sort(key=lambda note: note["start"])
    # 保证严格不重叠（浮点误差容差 1e-9）；重叠时裁剪前者时值。
    for index in range(len(notes) - 1):
        current = notes[index]
        following = notes[index + 1]
        max_end = following["start"]
        if current["start"] + current["duration"] > max_end + 1e-9:
            current["duration"] = max(0.0, max_end - current["start"])
    notes = [
        note
        for note in notes
        if note["duration"] >= float(min_note_duration) - 1e-12
    ]
    return notes


def extract_notes_with_contour(
    samples: np.ndarray,
    sr: int = SR,
    frame: int = FRAME,
    hop: int = HOP,
    fmin: float = FMIN,
    fmax: float = FMAX,
    threshold: float = YIN_THRESHOLD,
    min_note_duration: float = MIN_NOTE_DURATION,
    max_midi: int = MAX_MIDI,
) -> tuple[list[dict], dict[str, np.ndarray]]:
    """提取单声部音符列表，并同时返回帧级音高轮廓供技巧分析复用。"""
    if not np.isfinite(min_note_duration) or float(min_note_duration) <= 0.0:
        raise ValueError("min_note_duration 必须为正数")
    if (
        isinstance(max_midi, bool)
        or not isinstance(max_midi, (int, np.integer))
        or not 1 <= int(max_midi) <= 127
    ):
        raise ValueError("max_midi 必须是 1–127 的整数")

    tracked = track_pitch(
        samples,
        sr=sr,
        frame=frame,
        hop=hop,
        fmin=fmin,
        fmax=fmax,
        threshold=threshold,
    )
    times = tracked["times"]
    freqs = tracked["freqs"]
    confidence = tracked["confidence"]
    rms = tracked["rms"]
    if times.size == 0:
        return [], tracked

    midi = _midi_from_freq(freqs)
    valid = (
        (freqs > 0.0)
        & (confidence >= MIN_FRAME_CONFIDENCE)
        & (midi >= 0)
        & (midi <= int(max_midi))
    )
    segments = _build_segments(valid, midi)
    if not segments:
        return [], tracked

    frame_duration = int(hop) / float(sr)
    segments = _merge_same_pitch(segments, frame_duration)
    segments = _repair_octave_jumps(segments, int(hop), int(sr))
    # 谱通量起音用于：切分重复同音的连奏段、把音符起点对齐到真实起音时刻。
    on_onsets = detect_onsets(
        samples, sr=int(sr), frame=int(frame), hop=int(hop)
    )["times"]
    segments = _split_at_onsets(
        segments,
        on_onsets,
        times,
        int(frame),
        int(hop),
        int(sr),
        float(min_note_duration),
    )
    segments = _align_starts(
        segments,
        on_onsets,
        times,
        int(hop),
        int(sr),
        float(min_note_duration),
    )
    segments = _refine_with_energy(
        segments,
        rms,
        times,
        on_onsets,
        int(hop),
        int(sr),
        float(min_note_duration),
    )
    notes = _segments_to_notes(
        segments,
        midi,
        times,
        confidence,
        rms,
        int(hop),
        int(sr),
        float(min_note_duration),
        int(max_midi),
    )
    return notes, tracked


def extract_notes(
    samples: np.ndarray,
    sr: int = SR,
    frame: int = FRAME,
    hop: int = HOP,
    fmin: float = FMIN,
    fmax: float = FMAX,
    threshold: float = YIN_THRESHOLD,
    min_note_duration: float = MIN_NOTE_DURATION,
    max_midi: int = MAX_MIDI,
) -> list[dict]:
    """从单声部音频提取音符列表（SPEC §4.3 / §5.2 / §2.1）。

    返回 ``[{"start", "duration", "midi", "velocity", "confidence"}, ...]``：
    时间单位秒、按 ``start`` 严格升序、互不重叠；``midi``/``velocity`` 为 int，
    ``start``/``duration``/``confidence`` 为 float。
    """
    notes, _tracked = extract_notes_with_contour(
        samples,
        sr=sr,
        frame=frame,
        hop=hop,
        fmin=fmin,
        fmax=fmax,
        threshold=threshold,
        min_note_duration=min_note_duration,
        max_midi=max_midi,
    )
    return notes
