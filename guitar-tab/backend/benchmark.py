"""合成电吉他基准集、评分与命令行入口。

契约见 SPEC.md §4.7 / §8：
- ``synthesize_guitar_note``：6 次谐波 + 指数衰减包络 + 拨弦噪声瞬态，峰值 ≤ 0.95；
- ``render_sequence``：把 note 列表渲染成 float64 波形（可选加噪，峰值 ≤ 0.95）；
- ``make_benchmark``：生成 clean / noisy 数据集、truth JSON 与 ``manifest.json``，
  并可用 ``demo=True`` 额外生成 8 秒演示 riff；
- ``score``：按起始时间 ±50 ms 且时值比 ∈ [0.5, 2.0] 做贪心匹配，输出 P/R/F1
  与音高准确率（微平均由 CLI 汇总）；
- ``main``：CLI（``--out/--seed/--json/--demo/--seconds/--clips/--noisy-snr``）。

仅依赖标准库与 numpy。
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import wave
from pathlib import Path

import numpy as np

from backend.audio_io import SR, load_audio
from backend.onset import detect_onsets

#: 默认 CLI 输出目录（相对项目根 guitar-tab/）。
_PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
_ASSETS_DIR: Path = _PROJECT_ROOT / "assets"

DEMO_SECONDS: float = 8.0
DEMO_FILENAME: str = "demo_riff.wav"

#: SPEC §8.5 门禁阈值（报告中原样输出）。
THRESHOLDS: dict[str, float] = {
    "clean_f1": 0.90,
    "clean_pitch": 0.95,
    "noisy_f1": 0.75,
    "speed_30s": 15.0,
}

_HARMONIC_GAINS: tuple[float, ...] = (1.0, 0.5, 0.33, 0.25, 0.2, 0.16)
_C_MAJOR_PENTATONIC: frozenset[int] = frozenset({0, 2, 4, 7, 9})


# ---------------------------------------------------------------------------
# 合成
# ---------------------------------------------------------------------------

def _validate_midi(midi) -> int:
    if isinstance(midi, bool) or not isinstance(midi, (int, np.integer)):
        raise ValueError("midi 必须是整数")
    midi = int(midi)
    if not 40 <= midi <= 84:
        raise ValueError("midi 必须在 40–84 之间（合成器音域）")
    return midi


def synth_guitar_note_array(
    midi: int,
    duration: float,
    sr: int = SR,
    velocity: float = 0.8,
    seed: int = 0,
) -> np.ndarray:
    """``synthesize_guitar_note`` 的实现体（便于内部复用与测试）。"""
    midi = _validate_midi(midi)
    if not np.isfinite(duration) or duration <= 0:
        raise ValueError("duration 必须为正数")
    if not np.isfinite(sr) or sr <= 0:
        raise ValueError("sr 必须为正数")
    if not np.isfinite(velocity) or not 0.0 <= velocity <= 1.0:
        raise ValueError("velocity 必须在 0–1 之间")

    sr = int(sr)
    n_samples = max(1, int(round(duration * sr)))
    t = np.arange(n_samples, dtype=np.float64) / float(sr)
    rng = np.random.default_rng(int(seed) & 0xFFFFFFFF)

    f0 = 440.0 * 2.0 ** ((midi - 69) / 12.0)
    detune_cents = rng.uniform(-5.0, 5.0, size=len(_HARMONIC_GAINS))
    phases = rng.uniform(0.0, 2.0 * np.pi, size=len(_HARMONIC_GAINS))

    wave_out = np.zeros(n_samples, dtype=np.float64)
    for harmonic, gain, cents, phase in zip(
        range(1, len(_HARMONIC_GAINS) + 1), _HARMONIC_GAINS, detune_cents, phases
    ):
        freq = f0 * harmonic * 2.0 ** (cents / 1200.0)
        if freq >= 0.95 * sr / 2.0:  # 防止高于 Nyquist 的谐波混叠
            continue
        wave_out += gain * np.sin(2.0 * np.pi * freq * t + phase)

    # 包络：5 ms 线性起振 + 指数衰减 + 20 ms 余弦淡出
    envelope = np.ones(n_samples, dtype=np.float64)
    attack = min(int(round(0.005 * sr)), n_samples)
    if attack > 0:
        envelope[:attack] = np.linspace(0.0, 1.0, attack, endpoint=False)
    envelope *= np.exp(-3.0 * t / max(float(duration), 1e-9))
    fade = min(int(round(0.02 * sr)), n_samples)
    if fade > 0:
        envelope[-fade:] *= 0.5 * (
            1.0 + np.cos(np.pi * np.arange(fade, dtype=np.float64) / fade)
        )
    wave_out *= envelope * (0.3 + 0.7 * float(velocity))

    # 3 ms 拨弦噪声瞬态
    transient_len = max(1, int(round(0.003 * sr)))
    transient_len = min(transient_len, n_samples)
    noise = rng.standard_normal(transient_len) * 0.04
    noise *= np.hanning(transient_len)
    wave_out[:transient_len] += noise

    peak = float(np.max(np.abs(wave_out))) if n_samples else 0.0
    if peak > 0.95:
        wave_out *= 0.95 / peak
    return np.asarray(wave_out, dtype=np.float64)


def synthesize_guitar_note(
    midi: int,
    duration: float,
    sr: int = SR,
    velocity: float = 0.8,
    seed: int = 0,
) -> np.ndarray:
    """合成一个电吉他音（float64 一维，峰值归一到 ≤ 0.95）。

    - 6 次谐波，幅度比 ``[1.0, 0.5, 0.33, 0.25, 0.2, 0.16]``，每个谐波 ±5 音分内
      随机微失谐（由 ``seed`` 决定）；
    - 5 ms 线性起振 + ``exp(-3t/duration)`` 指数衰减 + 末尾 20 ms 余弦淡出；
    - 力度缩放 ``0.3 + 0.7 * velocity``；附加 3 ms 噪声拨弦瞬态（幅度 0.04）。
    """
    return synth_guitar_note_array(midi, duration, sr=sr, velocity=velocity, seed=seed)


def _note_velocity_scalar(value) -> float:
    """把 velocity（1–127 或 0–1）统一成 0–1。"""
    if value is None:
        return 80.0 / 127.0
    if isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating)):
        raise ValueError("velocity 必须是数字")
    value = float(value)
    if not np.isfinite(value):
        raise ValueError("velocity 必须是有限数")
    if value > 1.0:
        if not 1.0 <= value <= 127.0:
            raise ValueError("velocity 必须在 1–127 或 0–1 之间")
        return value / 127.0
    if value < 0.0:
        raise ValueError("velocity 不能为负")
    return value


def render_sequence(
    notes: list[dict],
    sr: int = SR,
    duration: float | None = None,
    noise_snr_db: float | None = None,
    seed: int = 0,
) -> np.ndarray:
    """把 note 列表渲染成单声道 float64 波形（峰值 ≤ 0.95）。

    ``duration=None`` 时取 ``max(start + duration) + 0.5`` 秒。
    ``noise_snr_db`` 给定时叠加高斯白噪声（按信号平均功率定义 SNR）。
    """
    if not np.isfinite(sr) or sr <= 0:
        raise ValueError("sr 必须为正数")
    sr = int(sr)
    if duration is not None and (not np.isfinite(duration) or duration <= 0):
        raise ValueError("duration 必须为正数或 None")
    if noise_snr_db is not None and not np.isfinite(noise_snr_db):
        raise ValueError("noise_snr_db 必须是有限数或 None")

    note_list = list(notes or [])
    max_end = 0.0
    for index, note in enumerate(note_list):
        if not isinstance(note, dict):
            raise ValueError(f"notes[{index}] 必须是 dict")
        start = float(note.get("start", 0.0))
        length = float(note.get("duration", 0.0))
        if not np.isfinite(start) or start < 0:
            raise ValueError(f"notes[{index}].start 必须是非负数")
        if not np.isfinite(length) or length <= 0:
            raise ValueError(f"notes[{index}].duration 必须为正数")
        max_end = max(max_end, start + length)

    if duration is None:
        duration = max_end + 0.5 if note_list else 0.5
    n_samples = max(1, int(round(float(duration) * sr)))
    mix = np.zeros(n_samples, dtype=np.float64)

    for index, note in enumerate(note_list):
        midi = _validate_midi(note.get("midi"))
        start = float(note["start"])
        length = float(note["duration"])
        velocity = _note_velocity_scalar(note.get("velocity", 80))
        note_seed = (int(seed) * 1_000_003 + index * 7919 + midi * 131) & 0xFFFFFFFF
        tone = synth_guitar_note_array(
            midi, length, sr=sr, velocity=velocity, seed=note_seed
        )
        begin = int(round(start * sr))
        if begin >= n_samples:
            continue
        end = min(begin + tone.size, n_samples)
        mix[begin:end] += tone[: end - begin]

    peak = float(np.max(np.abs(mix))) if mix.size else 0.0
    if peak > 0.95:
        mix *= 0.95 / peak

    if noise_snr_db is not None:
        rng = np.random.default_rng((int(seed) * 131 + 17) & 0xFFFFFFFF)
        signal_power = float(np.mean(mix * mix)) if mix.size else 0.0
        if signal_power > 0.0:
            noise_power = signal_power / (10.0 ** (float(noise_snr_db) / 10.0))
            mix = mix + rng.normal(0.0, math.sqrt(noise_power), size=n_samples)
        else:
            mix = mix + rng.normal(0.0, 1e-6, size=n_samples)
        noisy_peak = float(np.max(np.abs(mix))) if mix.size else 0.0
        if noisy_peak > 0.95:
            mix *= 0.95 / noisy_peak

    return np.asarray(mix, dtype=np.float64)


# ---------------------------------------------------------------------------
# 数据集生成
# ---------------------------------------------------------------------------

def _pentatonic_pool() -> list[int]:
    """MIDI 52–76 内的 C 大调五声音阶（C D E G A）。"""
    return [m for m in range(52, 77) if m % 12 in _C_MAJOR_PENTATONIC]


def _make_melody(seconds: float, seed: int) -> list[dict]:
    """确定性生成单声部五声音阶旋律（音符不重叠，最多 10% 休止）。"""
    rng = np.random.default_rng(int(seed) & 0xFFFFFFFF)
    pool = _pentatonic_pool()
    index = int(rng.integers(0, len(pool)))
    notes: list[dict] = []
    t = 0.15  # 留 0.15 s 前奏，避免首音被分析窗边缘截断
    while True:
        gap = float(rng.uniform(0.2, 0.45))
        rest = bool(rng.random() < 0.10)
        step = int(rng.integers(-2, 3))
        index = int(np.clip(index + step, 0, len(pool) - 1))
        if rest:
            t += gap + float(rng.uniform(0.2, 0.5))
            if t > seconds - 0.3:
                break
            continue
        length = float(rng.uniform(0.18, 0.35))
        length = min(length, max(0.12, gap - 0.02))
        if t + length > seconds - 0.05:
            break
        velocity = int(rng.integers(70, 111))
        notes.append(
            {
                "start": round(t, 6),
                "duration": round(length, 6),
                "midi": int(pool[index]),
                "velocity": velocity,
                "confidence": 1.0,
            }
        )
        t += gap
        if t > seconds - 0.05:
            break
    return notes


def _write_wav(path: Path, samples: np.ndarray, sr: int = SR) -> None:
    """写 16-bit PCM 单声道 WAV。"""
    data = np.asarray(samples, dtype=np.float64).reshape(-1)
    data = np.clip(data, -1.0, 1.0)
    pcm = np.round(data * 32767.0).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sr))
        wf.writeframes(pcm.tobytes())


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1)


def _noisy_tag(noisy_snr: float) -> str:
    if float(noisy_snr).is_integer():
        return str(int(noisy_snr))
    return f"{float(noisy_snr):g}".replace(".", "p")


def _demo_notes() -> list[dict]:
    """8 秒演示 riff（E 小调五声音阶，单声部，每 0.25 s 一个音）。"""
    pattern = [
        52, 52, 55, 57, 59, 57, 55, 52,
        52, 55, 57, 59, 62, 59, 57, 55,
        52, 52, 55, 57, 59, 62, 64, 62,
        59, 57, 55, 52, 52, 55, 52, 52,
    ]
    notes: list[dict] = []
    start = 0.15
    for midi in pattern:
        if start + 0.2 > DEMO_SECONDS - 0.05:
            break
        notes.append(
            {
                "start": round(start, 6),
                "duration": 0.2,
                "midi": int(midi),
                "velocity": 96 if midi <= 57 else 104,
                "confidence": 1.0,
            }
        )
        start += 0.25
    return notes


def _generate_demo_riff(seed: int) -> Path:
    notes = _demo_notes()
    audio = render_sequence(notes, sr=SR, duration=DEMO_SECONDS, seed=int(seed) + 4242)
    path = Path(_ASSETS_DIR) / DEMO_FILENAME
    _write_wav(path, audio, sr=SR)
    return path.resolve()


def make_benchmark(
    out_dir: str,
    seconds: float = 30.0,
    clips: int = 3,
    seed: int = 7,
    noisy_snr: float | None = None,
    demo: bool = False,
) -> dict:
    """生成合成吉他基准数据集，返回 manifest 字典。

    输出（每个 clip）：``clip_01.wav``、``clip_01.json``（truth note 列表）；
    ``noisy_snr=10`` 时额外生成 ``clip_01_snr10.wav``（真值相同）；最后写
    ``manifest.json``。``demo=True`` 时另在 ``guitar-tab/assets/demo_riff.wav``
    生成 8 秒演示 riff。
    """
    if not np.isfinite(seconds) or seconds <= 0:
        raise ValueError("seconds 必须为正数")
    if isinstance(clips, bool) or not isinstance(clips, (int, np.integer)) or clips < 1:
        raise ValueError("clips 必须为 ≥ 1 的整数")
    if noisy_snr is not None and not np.isfinite(noisy_snr):
        raise ValueError("noisy_snr 必须是有限数或 None")
    if not isinstance(out_dir, (str, Path)) or not str(out_dir):
        raise ValueError("out_dir 不能为空")

    out = Path(out_dir).expanduser()
    out.mkdir(parents=True, exist_ok=True)

    manifest: dict = {
        "ok": True,
        "version": 1,
        "sr": SR,
        "seconds": float(seconds),
        "seed": int(seed),
        "clips": [],
    }
    if noisy_snr is not None:
        manifest["noisy_snr"] = float(noisy_snr)

    tag = _noisy_tag(float(noisy_snr)) if noisy_snr is not None else None
    for index in range(1, int(clips) + 1):
        clip_seed = int(seed) * 1000 + index
        notes = _make_melody(float(seconds), clip_seed)
        audio = render_sequence(notes, sr=SR, duration=float(seconds), seed=clip_seed)
        name = f"clip_{index:02d}"
        audio_path = out / f"{name}.wav"
        truth_path = out / f"{name}.json"
        _write_wav(audio_path, audio, sr=SR)
        _write_json(truth_path, notes)
        entry: dict = {
            "name": name,
            "audio": audio_path.name,
            "truth": truth_path.name,
        }
        if noisy_snr is not None:
            noisy = render_sequence(
                notes,
                sr=SR,
                duration=float(seconds),
                noise_snr_db=float(noisy_snr),
                seed=clip_seed + 500000,
            )
            noisy_path = out / f"{name}_snr{tag}.wav"
            _write_wav(noisy_path, noisy, sr=SR)
            entry["noisy_audio"] = noisy_path.name
        manifest["clips"].append(entry)

    if demo:
        demo_path = _generate_demo_riff(int(seed))
        manifest["demo"] = str(demo_path)

    _write_json(out / "manifest.json", manifest)
    return manifest


# ---------------------------------------------------------------------------
# 评分
# ---------------------------------------------------------------------------

def _normalize_notes(notes, label: str) -> list[dict]:
    if notes is None:
        return []
    normalized: list[dict] = []
    for index, note in enumerate(list(notes)):
        if not isinstance(note, dict):
            raise ValueError(f"{label}[{index}] 必须是 dict")
        try:
            start = float(note["start"])
            duration = float(note["duration"])
            midi = int(note["midi"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{label}[{index}] 缺少有效的 start/duration/midi") from exc
        if not (math.isfinite(start) and math.isfinite(duration)) or duration <= 0:
            raise ValueError(f"{label}[{index}] 的 start/duration 非法")
        normalized.append(
            {
                "start": start,
                "duration": duration,
                "midi": midi,
                "velocity": int(note.get("velocity", 0) or 0),
                "confidence": float(note.get("confidence", 0.0) or 0.0),
            }
        )
    return normalized


def score(
    truth_notes: list[dict],
    predicted_notes: list[dict],
    onset_tol: float = 0.05,
    duration_ratio: tuple[float, float] = (0.5, 2.0),
) -> dict:
    """贪心匹配并计算 P/R/F1 与音高准确率。

    规则（SPEC §8.3）：按预测音符 ``start`` 升序，在未匹配 truth 中找
    ``|Δstart| ≤ onset_tol`` 且时值比 ∈ ``duration_ratio`` 的最近候选
    （``|Δstart|`` 最小，并列取 ``|Δmidi|`` 最小）；匹配成功计 matched，
    其中 midi 相同计 pitch_correct。
    """
    if not np.isfinite(onset_tol) or onset_tol < 0:
        raise ValueError("onset_tol 必须为非负数")
    if len(duration_ratio) != 2:
        raise ValueError("duration_ratio 必须是 (low, high) 二元组")
    low, high = float(duration_ratio[0]), float(duration_ratio[1])
    if not (np.isfinite(low) and np.isfinite(high)) or low <= 0 or high <= low:
        raise ValueError("duration_ratio 必须满足 0 < low < high")

    truth = _normalize_notes(truth_notes, "truth_notes")
    pred = _normalize_notes(predicted_notes, "predicted_notes")

    order = np.argsort([note["start"] for note in pred], kind="stable") if pred else []
    used = [False] * len(truth)
    matched = 0
    pitch_correct = 0

    for pred_index in order:
        candidate = pred[int(pred_index)]
        best_index = -1
        best_key: tuple[float, int] | None = None
        for truth_index, reference in enumerate(truth):
            if used[truth_index]:
                continue
            delta = abs(candidate["start"] - reference["start"])
            if delta > onset_tol + 1e-12:
                continue
            ratio = candidate["duration"] / reference["duration"]
            if ratio < low - 1e-9 or ratio > high + 1e-9:
                continue
            key = (delta, abs(candidate["midi"] - reference["midi"]))
            if best_key is None or key < best_key:
                best_key = key
                best_index = truth_index
        if best_index >= 0:
            used[best_index] = True
            matched += 1
            if candidate["midi"] == truth[best_index]["midi"]:
                pitch_correct += 1

    count_truth = len(truth)
    count_pred = len(pred)
    precision = matched / max(1, count_pred)
    recall = matched / max(1, count_truth)
    f1 = 2.0 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
    pitch_accuracy = pitch_correct / max(1, matched)
    return {
        "precision": float(precision),
        "recall": float(recall),
        "f1": float(f1),
        "pitch_accuracy": float(pitch_accuracy),
        "matched": int(matched),
        "count_truth": int(count_truth),
        "count_pred": int(count_pred),
        "onset_tolerance": float(onset_tol),
        "duration_ratio": (low, high),
    }


# ---------------------------------------------------------------------------
# 预测（用于报告）：优先使用 backend.pitch，缺失时用内置轻量基线
# ---------------------------------------------------------------------------

def _resolve_pitch_engine():
    """返回 ``backend.pitch.extract_notes``；模块尚未交付时返回 ``None``。"""
    try:
        from backend.pitch import extract_notes  # type: ignore

        if callable(extract_notes):
            return extract_notes
    except (ImportError, AttributeError):
        return None
    return None


def _dominant_frequency(segment: np.ndarray, sr: int) -> float:
    """Hann 窗 + 补零 FFT + 抛物线插值估计主频（65–1400 Hz）。"""
    segment = np.asarray(segment, dtype=np.float64).reshape(-1)
    if segment.size < 256:
        return 0.0
    segment = segment - float(segment.mean())
    windowed = segment * np.hanning(segment.size)
    n_fft = 1 << int(np.ceil(np.log2(max(segment.size * 4, 4096))))
    magnitude = np.abs(np.fft.rfft(windowed, n_fft))
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / float(sr))
    band = np.flatnonzero((freqs >= 65.0) & (freqs <= 1400.0))
    if band.size == 0:
        return 0.0
    peak = int(band[int(np.argmax(magnitude[band]))])
    offset = 0.0
    if 0 < peak < magnitude.size - 1:
        left = math.log(float(magnitude[peak - 1]) + 1e-12)
        center = math.log(float(magnitude[peak]) + 1e-12)
        right = math.log(float(magnitude[peak + 1]) + 1e-12)
        denominator = left - 2.0 * center + right
        if abs(denominator) > 1e-12:
            offset = float(np.clip(0.5 * (left - right) / denominator, -0.5, 0.5))
    return float((peak + offset) * sr / n_fft)


def _estimate_notes(samples: np.ndarray, sr: int) -> list[dict]:
    """无 pitch 模块时的轻量单音基线：起音分段 + 段内主频 + 能量尾判定。"""
    onset_times = detect_onsets(samples, sr)["times"]
    if onset_times.size == 0:
        return []

    frame, hop = 2048, 256
    if samples.size < frame:
        return []
    n_frames = 1 + (samples.size - frame) // hop
    index = np.arange(frame)[None, :] + hop * np.arange(n_frames)[:, None]
    frames = samples[index]
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    frame_times = (frame / 2.0 + hop * np.arange(n_frames)) / float(sr)
    total_duration = samples.size / float(sr)

    notes: list[dict] = []
    for i, start in enumerate(onset_times):
        end = float(onset_times[i + 1]) if i + 1 < onset_times.size else total_duration
        if end - start < 0.06:
            continue
        segment_start = min(start + 0.015, end - 0.02)
        segment_end = min(start + 0.12, end - 0.005)
        if segment_end <= segment_start:
            continue
        segment = samples[
            int(segment_start * sr) : int(segment_end * sr)
        ]
        freq = _dominant_frequency(segment, sr)
        if freq <= 0.0:
            continue
        midi = int(round(69.0 + 12.0 * np.log2(freq / 440.0)))
        if not 40 <= midi <= 84:
            continue

        window = (frame_times >= start) & (frame_times < end)
        if not np.any(window):
            continue
        window_rms = rms[window]
        peak_rms = float(window_rms.max())
        if peak_rms < 1e-4:
            continue
        audible = np.flatnonzero(window_rms > max(0.05 * peak_rms, 1e-4))
        if audible.size == 0:
            continue
        last_frame = int(audible[-1])
        duration = float(frame_times[window][last_frame] - start) + hop / float(sr) * 0.5
        duration = float(np.clip(duration, 0.06, end - start))
        velocity = int(
            np.clip(round(1.0 + 126.0 * min(1.0, peak_rms / 0.25)), 1, 127)
        )
        notes.append(
            {
                "start": float(start),
                "duration": round(duration, 4),
                "midi": midi,
                "velocity": velocity,
                "confidence": 0.8,
            }
        )
    return notes


def _predict_notes(audio_path: Path) -> tuple[list[dict], str]:
    samples, sr = load_audio(str(audio_path))
    engine = _resolve_pitch_engine()
    if engine is not None:
        notes = engine(samples, sr)
        return _normalize_notes(notes, "predicted_notes"), "backend.pitch"
    return _estimate_notes(samples, sr), "benchmark-fallback"


# ---------------------------------------------------------------------------
# 报告与 CLI
# ---------------------------------------------------------------------------

def _aggregate(entries: list[dict]) -> dict:
    matched = sum(entry["matched"] for entry in entries)
    count_truth = sum(entry["count_truth"] for entry in entries)
    count_pred = sum(entry["count_pred"] for entry in entries)
    pitch_correct = sum(
        int(round(entry["pitch_accuracy"] * entry["matched"])) for entry in entries
    )
    precision = matched / max(1, count_pred)
    recall = matched / max(1, count_truth)
    f1 = 2.0 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
    return {
        "precision": float(precision),
        "recall": float(recall),
        "f1": float(f1),
        "pitch_accuracy": float(pitch_correct / max(1, matched)),
        "matched": int(matched),
        "count_truth": int(count_truth),
        "count_pred": int(count_pred),
    }


def _evaluate_clip(out_dir: Path, entry: dict, truth: list[dict], audio_name: str) -> dict:
    audio_path = out_dir / audio_name
    predicted, engine = _predict_notes(audio_path)
    metrics = score(truth, predicted)
    metrics["engine"] = engine
    return metrics


def _load_truth(path: Path) -> list[dict]:
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if isinstance(payload, dict):
        payload = payload.get("notes", [])
    if not isinstance(payload, list):
        raise ValueError(f"truth JSON 格式非法：{path}")
    return payload


def _build_report(
    manifest: dict,
    out_dir: Path,
    started_at: float,
) -> dict:
    clip_reports: list[dict] = []
    clean_metrics: list[dict] = []
    noisy_metrics: list[dict] = []
    engine_name = "benchmark-fallback"

    for entry in manifest.get("clips", []):
        truth = _load_truth(out_dir / entry["truth"])
        metrics = _evaluate_clip(out_dir, entry, truth, entry["audio"])
        clean_metrics.append(metrics)
        engine_name = metrics.get("engine", engine_name)
        clip_reports.append(
            {
                "name": entry["name"],
                "audio": entry["audio"],
                "truth": entry["truth"],
                "metrics": _public_metrics(metrics),
            }
        )
        if entry.get("noisy_audio"):
            noisy = _evaluate_clip(out_dir, entry, truth, entry["noisy_audio"])
            noisy_metrics.append(noisy)
            clip_reports.append(
                {
                    "name": f"{entry['name']}_noisy",
                    "audio": entry["noisy_audio"],
                    "truth": entry["truth"],
                    "metrics": _public_metrics(noisy),
                }
            )

    report = {
        "ok": True,
        "thresholds": dict(THRESHOLDS),
        "aggregate": _aggregate(clean_metrics),
        "clips": clip_reports,
        "elapsed_ms": int(round((time.perf_counter() - started_at) * 1000.0)),
        "x_engine": engine_name,
        "x_seed": int(manifest.get("seed", 7)),
        "x_sr": SR,
    }
    if noisy_metrics:
        report["x_noisy_aggregate"] = _aggregate(noisy_metrics)
    if manifest.get("demo"):
        report["x_demo"] = manifest["demo"]
    return report


def _public_metrics(metrics: dict) -> dict:
    return {
        "precision": float(metrics["precision"]),
        "recall": float(metrics["recall"]),
        "f1": float(metrics["f1"]),
        "pitch_accuracy": float(metrics["pitch_accuracy"]),
        "matched": int(metrics["matched"]),
        "count_truth": int(metrics["count_truth"]),
        "count_pred": int(metrics["count_pred"]),
        "onset_tolerance": float(metrics["onset_tolerance"]),
        "duration_ratio": [float(metrics["duration_ratio"][0]), float(metrics["duration_ratio"][1])],
    }


def _print_summary(report: dict, out_dir: Path) -> None:
    aggregate = report["aggregate"]
    print(f"GuitarTab Studio 基准报告：{out_dir / 'report.json'}")
    print(f"引擎：{report.get('x_engine')}，耗时：{report['elapsed_ms']} ms")
    print(
        "clean："
        f"precision={aggregate['precision']:.3f} "
        f"recall={aggregate['recall']:.3f} "
        f"f1={aggregate['f1']:.3f} "
        f"pitch={aggregate['pitch_accuracy']:.3f} "
        f"(matched={aggregate['matched']}/{aggregate['count_truth']}, "
        f"pred={aggregate['count_pred']})"
    )
    noisy = report.get("x_noisy_aggregate")
    if noisy:
        print(
            "noisy："
            f"f1={noisy['f1']:.3f} pitch={noisy['pitch_accuracy']:.3f} "
            f"(matched={noisy['matched']}/{noisy['count_truth']})"
        )
    if report.get("x_demo"):
        print(f"演示 riff：{report['x_demo']}")
    thresholds = report["thresholds"]
    verdicts = [
        f"clean_f1 {'达标' if aggregate['f1'] >= thresholds['clean_f1'] else '未达标'}",
        f"clean_pitch {'达标' if aggregate['pitch_accuracy'] >= thresholds['clean_pitch'] else '未达标'}",
    ]
    if noisy:
        verdicts.append(
            f"noisy_f1 {'达标' if noisy['f1'] >= thresholds['noisy_f1'] else '未达标'}"
        )
    print("门禁：" + "；".join(verdicts))


def main(argv: list[str] | None = None) -> int:
    """CLI 入口；正常完成返回 0，生成/预测异常返回 1。"""
    parser = argparse.ArgumentParser(
        prog="python -m backend.benchmark",
        description="GuitarTab Studio 合成电吉他基准数据集与评分",
    )
    parser.add_argument(
        "--out",
        default=str(_PROJECT_ROOT / "artifacts" / "bench"),
        help="输出目录（默认 guitar-tab/artifacts/bench）",
    )
    parser.add_argument("--seed", type=int, default=7, help="随机种子（默认 7）")
    parser.add_argument("--seconds", type=float, default=30.0, help="每个 clip 时长（默认 30 s）")
    parser.add_argument("--clips", type=int, default=3, help="clip 数量（默认 3）")
    parser.add_argument(
        "--noisy-snr",
        type=float,
        default=None,
        help="额外生成加噪集，SNR 单位 dB（例如 10）",
    )
    parser.add_argument("--demo", action="store_true", help="生成 8 秒演示 riff")
    parser.add_argument("--json", action="store_true", help="stdout 输出机器可读 JSON 报告")
    args = parser.parse_args(argv)

    started_at = time.perf_counter()
    out_dir = Path(args.out).expanduser()
    try:
        manifest = make_benchmark(
            str(out_dir),
            seconds=args.seconds,
            clips=args.clips,
            seed=args.seed,
            noisy_snr=args.noisy_snr,
            demo=args.demo,
        )
        report = _build_report(manifest, out_dir, started_at)
        _write_json(out_dir / "report.json", report)
    except Exception as exc:  # noqa: BLE001 - CLI 必须把任何异常转成退出码 1
        print(f"[benchmark] 生成或评分失败：{exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_summary(report, out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
