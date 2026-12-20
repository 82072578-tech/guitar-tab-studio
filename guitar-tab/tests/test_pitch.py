"""backend.pitch 单元测试：YIN 音高追踪、八度纠错、置信度标定与音符切分。

覆盖 SPEC §4.3 / §5.2 与 t5 验收项：

- ``track_pitch`` 对 82.4–1318.5 Hz 合成音（含 6 次谐波与白噪声）稳定段的
  中位音高误差 ≤ 15 音分、八度错误率 ≤ 2%；
- 静音 / 纯噪声帧置信度 < 0.5 且不产生音符；渐变频高可被追踪；
- ``extract_notes`` 输出 SPEC §2.1 note dict（升序、不重叠、最短 60 ms）；
- 用 ``backend.benchmark`` 的合成器（固定随机种子）生成 clean 旋律
  （≥ 16 音、含断奏/连奏），断言 note F1 ≥ 0.90、音高准确率 ≥ 95%。

全部波形由 numpy / benchmark 现场合成，随机种子固定，测试可复现。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import benchmark, pitch  # noqa: E402


SR = 22050
NOTE_KEYS = {"start", "duration", "midi", "velocity", "confidence"}
STABLE_START = 0.15
STABLE_END = 0.45


# ---------------------------------------------------------------------------
# 合成与断言辅助
# ---------------------------------------------------------------------------


def harmonic_wave(
    f0: float,
    duration: float = 0.6,
    amplitude: float = 0.5,
    noise: float = 0.02,
    seed: int = 1,
) -> np.ndarray:
    """合成带 6 次谐波、指数衰减与白噪声的单音（benchmark 音色的简化版）。

    与 ``benchmark.synth_guitar_note_array`` 使用相同的谐波幅度比
    ``[1.0, 0.5, 0.33, 0.25, 0.2, 0.16]``、5 ms 起振、``exp(-3t/duration)``
    衰减与 20 ms 余弦淡出；额外叠加固定种子的高斯白噪声（幅度 ``noise``）。
    """
    rng = np.random.default_rng(int(seed) & 0xFFFFFFFF)
    n_samples = max(1, int(round(float(duration) * SR)))
    t = np.arange(n_samples, dtype=np.float64) / float(SR)
    out = np.zeros(n_samples, dtype=np.float64)
    for multiple, gain in enumerate((1.0, 0.5, 0.33, 0.25, 0.2, 0.16), start=1):
        freq = float(f0) * multiple
        if freq >= 0.95 * SR / 2.0:
            break
        out += gain * np.sin(2.0 * np.pi * freq * t + rng.uniform(0.0, 2.0 * np.pi))
    envelope = np.ones(n_samples, dtype=np.float64)
    attack = min(int(round(0.005 * SR)), n_samples)
    envelope[:attack] = np.linspace(0.0, 1.0, attack, endpoint=False)
    envelope *= np.exp(-3.0 * t / max(float(duration), 1e-9))
    fade = min(int(round(0.02 * SR)), n_samples)
    envelope[-fade:] *= 0.5 * (
        1.0 + np.cos(np.pi * np.arange(fade, dtype=np.float64) / fade)
    )
    out *= envelope * float(amplitude) / 2.39
    out += rng.normal(0.0, float(noise), n_samples)
    return out


def benchmark_note_wave(
    midi: int, seed: int, snr_db: float | None = 10.0
) -> np.ndarray:
    """用 benchmark 合成器渲染单个 0.6 s 音符（可选白噪声，按 SNR 定义）。"""
    note = {
        "start": 0.0,
        "duration": 0.6,
        "midi": int(midi),
        "velocity": 0.8,
        "confidence": 1.0,
    }
    return benchmark.render_sequence([note], seed=int(seed), noise_snr_db=snr_db)


def cents_errors(freqs: np.ndarray, f0: float) -> np.ndarray:
    """返回相对 ``f0`` 的绝对音分误差（仅统计 >0 的帧）。"""
    values = np.asarray(freqs, dtype=np.float64)
    values = values[values > 0.0]
    if values.size == 0:
        return np.zeros(0, dtype=np.float64)
    return np.abs(1200.0 * np.log2(values / float(f0)))


def octave_error_rate(freqs: np.ndarray, f0: float) -> float:
    """八度错误率：绝对误差 ≥ 600 音分（至少差一个八度）的帧占比。"""
    errors = cents_errors(freqs, f0)
    if errors.size == 0:
        return 0.0
    return float(np.mean(errors >= 600.0))


def assert_track_contract(test_case: unittest.TestCase, result: dict) -> None:
    """断言 track_pitch 的键、dtype、等长与取值范围。"""
    test_case.assertEqual(set(result), {"times", "freqs", "confidence", "rms"})
    arrays = [result[key] for key in ("times", "freqs", "confidence", "rms")]
    for name, array in zip(("times", "freqs", "confidence", "rms"), arrays):
        test_case.assertIsInstance(array, np.ndarray, name)
        test_case.assertEqual(array.dtype, np.float64, name)
        test_case.assertEqual(array.ndim, 1, name)
    sizes = {array.size for array in arrays}
    test_case.assertEqual(len(sizes), 1, "times/freqs/confidence/rms 必须等长")
    test_case.assertTrue(
        np.all(np.diff(result["times"]) > 0.0), "帧时间必须严格升序"
    )
    test_case.assertGreaterEqual(float(result["freqs"].min()), 0.0)
    test_case.assertLessEqual(float(result["freqs"].max()), pitch.FMAX * 1.05)
    test_case.assertGreaterEqual(float(result["confidence"].min()), 0.0)
    test_case.assertLessEqual(float(result["confidence"].max()), 1.0)
    test_case.assertGreaterEqual(float(result["rms"].min()), 0.0)


def assert_note_contract(
    test_case: unittest.TestCase, notes: list[dict], max_midi: int = pitch.MAX_MIDI
) -> None:
    """断言 extract_notes 输出满足 SPEC §2.1 / §5.2 的 note dict 契约。"""
    previous_end = 0.0
    previous_start = -1.0
    for index, note in enumerate(notes):
        label = f"notes[{index}]"
        test_case.assertIsInstance(note, dict, label)
        test_case.assertEqual(set(note), NOTE_KEYS, label)
        test_case.assertIsInstance(note["start"], float, label)
        test_case.assertIsInstance(note["duration"], float, label)
        test_case.assertIsInstance(note["midi"], int, label)
        test_case.assertIsInstance(note["velocity"], int, label)
        test_case.assertIsInstance(note["confidence"], float, label)
        test_case.assertGreaterEqual(note["start"], 0.0, label)
        test_case.assertGreaterEqual(
            note["duration"], pitch.MIN_NOTE_DURATION - 1e-9, label
        )
        test_case.assertGreaterEqual(note["midi"], 0, label)
        test_case.assertLessEqual(note["midi"], int(max_midi), label)
        test_case.assertGreaterEqual(note["velocity"], 1, label)
        test_case.assertLessEqual(note["velocity"], 127, label)
        test_case.assertGreaterEqual(note["confidence"], 0.0, label)
        test_case.assertLessEqual(note["confidence"], 1.0, label)
        test_case.assertGreaterEqual(
            note["start"] + 1e-9, previous_end, f"{label} 与前一音符重叠"
        )
        test_case.assertGreaterEqual(
            note["start"], previous_start, f"{label} 未按 start 升序"
        )
        previous_start = note["start"]
        previous_end = note["start"] + note["duration"]


def legato_staccato_melody() -> list[dict]:
    """16 音旋律：前 8 音连奏（首尾相接），后 8 音断奏（短音 + 间隙）。"""
    pitches = [52, 55, 57, 59, 62, 64, 60, 57, 55, 52, 57, 59, 62, 64, 67, 69]
    notes: list[dict] = []
    start = 0.15
    for index, midi in enumerate(pitches[:8]):
        notes.append(
            {
                "start": round(start, 6),
                "duration": 0.28,
                "midi": int(midi),
                "velocity": 90 + index,
                "confidence": 1.0,
            }
        )
        start += 0.28
    start += 0.30
    for index, midi in enumerate(pitches[8:]):
        notes.append(
            {
                "start": round(start, 6),
                "duration": 0.12,
                "midi": int(midi),
                "velocity": 88 + index,
                "confidence": 1.0,
            }
        )
        start += 0.25
    return notes


# ---------------------------------------------------------------------------
# track_pitch：输出契约、静音/噪声、可复现与参数校验
# ---------------------------------------------------------------------------


class TrackPitchOutputTest(unittest.TestCase):
    """track_pitch 输出形状、静音/噪声门限与参数校验。"""

    def test_output_contract(self) -> None:
        wave = benchmark_note_wave(57, seed=5, snr_db=None)
        result = pitch.track_pitch(wave)
        assert_track_contract(self, result)
        self.assertGreater(result["times"].size, 40)
        # 稳定段应有高置信度、有音高。
        stable = (result["times"] >= STABLE_START) & (result["times"] <= STABLE_END)
        self.assertGreaterEqual(float(np.mean(result["freqs"][stable] > 0.0)), 0.95)
        self.assertGreater(float(np.median(result["confidence"][stable])), 0.9)

    def test_empty_input_returns_empty_arrays(self) -> None:
        result = pitch.track_pitch(np.zeros(0, dtype=np.float64))
        for key in ("times", "freqs", "confidence", "rms"):
            self.assertEqual(result[key].size, 0, key)
            self.assertEqual(result[key].dtype, np.float64, key)

    def test_reproducible_with_fixed_seed(self) -> None:
        wave = benchmark_note_wave(64, seed=17, snr_db=10.0)
        first = pitch.track_pitch(wave)
        second = pitch.track_pitch(wave)
        for key in ("times", "freqs", "confidence", "rms"):
            self.assertTrue(np.array_equal(first[key], second[key]), key)

    def test_invalid_parameters_raise(self) -> None:
        wave = np.zeros(SR, dtype=np.float64)
        cases = [
            {"sr": 0},
            {"frame": 8},
            {"hop": 0},
            {"fmin": 0.0},
            {"fmin": 1500.0},
            {"fmax": SR / 2.0},
            {"threshold": -0.1},
            {"threshold": 1.5},
        ]
        for kwargs in cases:
            with self.subTest(**kwargs):
                with self.assertRaises(ValueError):
                    pitch.track_pitch(wave, **kwargs)
        with self.assertRaises(ValueError):
            pitch.track_pitch(np.array([0.0, np.nan, 0.0]))

    def test_silent_frames_have_zero_confidence(self) -> None:
        result = pitch.track_pitch(np.zeros(SR, dtype=np.float64))
        assert_track_contract(self, result)
        self.assertTrue(np.all(result["freqs"] == 0.0))
        self.assertTrue(np.all(result["confidence"] == 0.0))
        self.assertTrue(np.all(result["rms"] == 0.0))
        self.assertEqual(pitch.extract_notes(np.zeros(SR, dtype=np.float64)), [])

    def test_white_noise_confidence_below_threshold(self) -> None:
        # 白噪声没有稳定周期：YIN 的归一化差分不会长期低于阈值，谱可信度门限
        # 进一步把伪周期帧清零。幅度不影响归一化置信度。
        for seed in (3, 11, 29):
            with self.subTest(seed=seed):
                rng = np.random.default_rng(seed)
                wave = rng.normal(0.0, 0.2, 2 * SR)
                result = pitch.track_pitch(wave)
                self.assertLess(float(result["confidence"].max()), 0.5)
                self.assertEqual(pitch.extract_notes(wave), [])

    def test_accepts_python_list_input(self) -> None:
        wave = benchmark_note_wave(60, seed=2, snr_db=None)
        result = pitch.track_pitch(wave.tolist())
        self.assertGreater(int((result["freqs"] > 0.0).sum()), 0)


# ---------------------------------------------------------------------------
# track_pitch：音准、八度纠错与滑音
# ---------------------------------------------------------------------------


class PitchAccuracyTest(unittest.TestCase):
    """合成音稳定段的音分误差、八度错误率与渐变频高追踪。"""

    def test_synthetic_sweep_pitch_and_octave_rate(self) -> None:
        # 82.4 Hz (MIDI 40) … 1046.5 Hz (MIDI 84) 用 benchmark 合成器 + SNR 10 dB
        # 噪声；1318.5 Hz（MIDI 88，超出 benchmark 40–84 合成音域）用等谐波
        # 结构的自定义合成音，同样叠加噪声。
        cases: list[tuple[float, np.ndarray]] = []
        for midi in (40, 45, 52, 57, 64, 69, 76, 84):
            f0 = 440.0 * 2.0 ** ((midi - 69) / 12.0)
            cases.append((f0, benchmark_note_wave(midi, seed=31 + midi)))
        cases.append((1318.5, harmonic_wave(1318.5, seed=1)))

        all_errors: list[np.ndarray] = []
        for f0, wave in cases:
            with self.subTest(f0=round(f0, 1)):
                result = pitch.track_pitch(wave)
                stable = (result["times"] >= STABLE_START) & (
                    result["times"] <= STABLE_END
                )
                freqs = result["freqs"][stable]
                valid = freqs[freqs > 0.0]
                self.assertGreaterEqual(
                    valid.size / max(1, freqs.size), 0.95, "稳定段有效帧比例过低"
                )
                errors = cents_errors(valid, f0)
                median_error = float(np.median(errors))
                octave_rate = octave_error_rate(valid, f0)
                self.assertLessEqual(
                    median_error, 15.0, f"{f0:.1f} Hz 中位误差 {median_error:.2f} 音分"
                )
                self.assertLessEqual(
                    octave_rate, 0.02, f"{f0:.1f} Hz 八度错误率 {octave_rate:.3f}"
                )
                all_errors.append(errors)

        combined = (
            np.concatenate(all_errors) if all_errors else np.zeros(0)
        )
        combined_octave = float(np.mean(combined >= 600.0))
        self.assertLessEqual(combined_octave, 0.02, "整体八度错误率超过 2%")

    def test_noisy_high_tones_not_octave_shifted(self) -> None:
        # 高音在强噪声下 YIN 会锁到 1/13…1/15 的次谐波周期（如 1046.5 = 13×80.5）；
        # 谐波能量校验必须把音高拉回真实基频。
        for f0 in (1046.5, 1318.5):
            for seed in (1, 2, 3):
                with self.subTest(f0=f0, seed=seed):
                    wave = harmonic_wave(f0, noise=0.02, seed=seed)
                    result = pitch.track_pitch(wave)
                    stable = (result["times"] >= STABLE_START) & (
                        result["times"] <= STABLE_END
                    )
                    freqs = result["freqs"][stable]
                    errors = cents_errors(freqs, f0)
                    self.assertGreater(errors.size, 20)
                    self.assertLessEqual(float(np.median(errors)), 15.0)
                    self.assertEqual(octave_error_rate(freqs, f0), 0.0)
                    self.assertGreater(
                        float(np.median(result["confidence"][stable])), 0.5
                    )

    def test_glide_is_tracked(self) -> None:
        # 220 Hz → 330 Hz 线性滑音（0.2–1.0 s），逐帧频率应跟随瞬时频率。
        n_samples = int(1.12 * SR)
        t = np.arange(n_samples, dtype=np.float64) / SR
        glide_start, glide_end = 0.2, 1.0
        instantaneous = np.where(
            t < glide_start,
            220.0,
            np.where(
                t < glide_end,
                220.0 + (330.0 - 220.0) * (t - glide_start) / (glide_end - glide_start),
                330.0,
            ),
        )
        phase = 2.0 * np.pi * np.cumsum(instantaneous) / SR
        wave = 0.25 * np.sin(phase)

        result = pitch.track_pitch(wave)
        for begin, end in ((0.30, 0.40), (0.55, 0.65), (0.85, 0.95)):
            with self.subTest(window=(begin, end)):
                center = 0.5 * (begin + end)
                expected = 220.0 + 110.0 * (center - glide_start) / (
                    glide_end - glide_start
                )
                stable = (
                    (result["times"] >= begin)
                    & (result["times"] <= end)
                    & (result["freqs"] > 0.0)
                )
                self.assertGreater(int(stable.sum()), 0)
                median = float(np.median(result["freqs"][stable]))
                cents = abs(1200.0 * np.log2(median / expected))
                self.assertLessEqual(cents, 15.0, f"滑音 {center:.2f}s 偏差 {cents:.1f} 音分")
                self.assertGreater(
                    float(np.median(result["confidence"][stable])), 0.8
                )

        notes = pitch.extract_notes(wave)
        within = [note for note in notes if note["start"] < 1.0]
        self.assertGreaterEqual(len(within), 5, "滑音应被切成多个半音级音符")
        self.assertEqual(
            [note["midi"] for note in within], sorted(note["midi"] for note in within)
        )
        self.assertGreaterEqual(len({note["midi"] for note in within}), 5)


# ---------------------------------------------------------------------------
# extract_notes：契约、benchmark F1、切分规则与边界
# ---------------------------------------------------------------------------


class ExtractNotesTest(unittest.TestCase):
    """extract_notes 的 note dict 契约、F1 与各类切分/过滤规则。"""

    def test_note_contract_and_order(self) -> None:
        truth = legato_staccato_melody()
        wave = benchmark.render_sequence(truth, seed=11)
        notes = pitch.extract_notes(wave)
        assert_note_contract(self, notes)
        self.assertGreaterEqual(len(notes), 16)
        self.assertEqual(len(truth), 16)

    def test_legato_staccato_melody_f1(self) -> None:
        truth = legato_staccato_melody()
        wave = benchmark.render_sequence(truth, seed=11)
        notes = pitch.extract_notes(wave)
        metrics = benchmark.score(truth, notes)
        self.assertGreaterEqual(metrics["f1"], 0.90, metrics)
        self.assertGreaterEqual(metrics["pitch_accuracy"], 0.95, metrics)
        self.assertEqual(metrics["count_truth"], 16)
        self.assertGreaterEqual(metrics["count_pred"], 16)

    def test_clean_benchmark_melody_f1(self) -> None:
        # 使用 benchmark 生成器（固定种子 7）：10 s、25 音、含休止/长短音。
        truth = benchmark._make_melody(10.0, seed=7)
        self.assertGreaterEqual(len(truth), 16)
        wave = benchmark.render_sequence(truth, seed=7)
        notes = pitch.extract_notes(wave)
        assert_note_contract(self, notes)
        metrics = benchmark.score(truth, notes)
        self.assertGreaterEqual(metrics["f1"], 0.90, metrics)
        self.assertGreaterEqual(metrics["pitch_accuracy"], 0.95, metrics)

    def test_noisy_benchmark_melody_f1(self) -> None:
        # SPEC §8.4 噪声集门槛：SNR 10 dB 时 note F1 ≥ 0.75。
        truth = benchmark._make_melody(10.0, seed=7)
        wave = benchmark.render_sequence(truth, seed=7, noise_snr_db=10.0)
        notes = pitch.extract_notes(wave)
        assert_note_contract(self, notes)
        metrics = benchmark.score(truth, notes)
        self.assertGreaterEqual(metrics["f1"], 0.75, metrics)
        self.assertGreaterEqual(metrics["pitch_accuracy"], 0.95, metrics)

    def test_min_note_duration_rule(self) -> None:
        # 0.1 s 短音在默认 60 ms 下限下保留（分析窗会把时值展宽到 ~0.15 s）；
        # 把下限提高到 0.2 s 时同一输入必须被丢弃。
        wave = benchmark.render_sequence(
            [{"start": 0.15, "duration": 0.10, "midi": 64, "velocity": 90}],
            seed=3,
        )
        default_notes = pitch.extract_notes(wave)
        self.assertEqual(len(default_notes), 1)
        assert_note_contract(self, default_notes)
        self.assertEqual(pitch.extract_notes(wave, min_note_duration=0.2), [])
        # 输出时值下限被 60 ms 规则保证。
        self.assertGreaterEqual(default_notes[0]["duration"], 0.06)

    def test_very_short_note_is_dropped(self) -> None:
        # 5 ms 脉冲只覆盖 1–2 个分析帧，达不到 60 ms 最短音规则。
        wave = benchmark.render_sequence(
            [{"start": 0.15, "duration": 0.005, "midi": 64, "velocity": 90}],
            seed=3,
        )
        self.assertEqual(pitch.extract_notes(wave), [])

    def test_max_midi_filter(self) -> None:
        # 1318.5 Hz ≈ MIDI 88：默认 MAX_MIDI=84 应被过滤，放宽到 100 后保留。
        wave = harmonic_wave(1318.5, noise=0.0, seed=1)
        self.assertEqual(pitch.extract_notes(wave), [])
        notes = pitch.extract_notes(wave, max_midi=100)
        self.assertGreaterEqual(len(notes), 1)
        self.assertEqual(notes[0]["midi"], 88)
        assert_note_contract(self, notes, max_midi=100)

    def test_repeated_same_pitch_split_into_two_notes(self) -> None:
        # 同一音高弹奏两次（间隔 0.2 s 静音）：起音/能量切分不能合并成一个长音。
        truth = [
            {"start": 0.15, "duration": 0.4, "midi": 57, "velocity": 90},
            {"start": 0.75, "duration": 0.4, "midi": 57, "velocity": 110},
        ]
        wave = benchmark.render_sequence(truth, seed=9)
        notes = pitch.extract_notes(wave)
        self.assertEqual(len(notes), 2, notes)
        assert_note_contract(self, notes)
        self.assertEqual([note["midi"] for note in notes], [57, 57])

    def test_velocity_mapping_from_rms(self) -> None:
        # 力度（RMS）更大的同音高音符应得到更大的 velocity，且始终在 1–127。
        truth = [
            {"start": 0.15, "duration": 0.4, "midi": 57, "velocity": 20},
            {"start": 0.75, "duration": 0.4, "midi": 57, "velocity": 115},
        ]
        wave = benchmark.render_sequence(truth, seed=9)
        notes = pitch.extract_notes(wave)
        self.assertEqual(len(notes), 2)
        low, high = notes[0]["velocity"], notes[1]["velocity"]
        self.assertGreater(high, low)
        self.assertGreaterEqual(low, 1)
        self.assertLessEqual(high, 127)

    def test_sustained_single_note(self) -> None:
        wave = benchmark.render_sequence(
            [{"start": 0.2, "duration": 1.0, "midi": 57, "velocity": 90}],
            seed=5,
        )
        notes = pitch.extract_notes(wave)
        self.assertEqual(len(notes), 1, notes)
        note = notes[0]
        assert_note_contract(self, notes)
        self.assertEqual(note["midi"], 57)
        self.assertGreaterEqual(note["start"], 0.05)
        self.assertLessEqual(note["start"], 0.30)
        self.assertGreaterEqual(note["duration"], 0.80)
        self.assertLessEqual(note["duration"], 1.20)

    def test_silence_and_noise_produce_no_notes(self) -> None:
        self.assertEqual(pitch.extract_notes(np.zeros(2 * SR)), [])
        rng = np.random.default_rng(5)
        self.assertEqual(pitch.extract_notes(rng.normal(0.0, 0.2, 2 * SR)), [])

    def test_empty_and_tiny_input(self) -> None:
        self.assertEqual(pitch.extract_notes(np.zeros(0)), [])
        self.assertEqual(pitch.extract_notes(np.zeros(100)), [])

    def test_invalid_parameters_raise(self) -> None:
        wave = benchmark_note_wave(57, seed=5, snr_db=None)
        for kwargs in (
            {"min_note_duration": 0.0},
            {"min_note_duration": -0.1},
            {"min_note_duration": float("nan")},
            {"max_midi": 0},
            {"max_midi": 128},
            {"max_midi": True},
        ):
            with self.subTest(**kwargs):
                with self.assertRaises(ValueError):
                    pitch.extract_notes(wave, **kwargs)

    def test_demo_riff_matches_known_melody(self) -> None:
        from backend.audio_io import load_audio

        demo = Path(__file__).resolve().parents[1] / "assets" / "demo_riff.wav"
        samples, _sr = load_audio(str(demo))
        notes = pitch.extract_notes(samples)
        truth = benchmark._demo_notes()
        metrics = benchmark.score(truth, notes)
        self.assertEqual(metrics["f1"], 1.0, metrics)
        self.assertEqual(metrics["pitch_accuracy"], 1.0, metrics)
        self.assertEqual([note["midi"] for note in notes], [note["midi"] for note in truth])

    def test_acoustic_strum_avoids_subharmonic_octaves(self) -> None:
        from backend.audio_io import load_audio

        demo = Path(__file__).resolve().parents[1] / "assets" / "demo_acoustic.wav"
        samples, _sr = load_audio(str(demo))
        notes = pitch.extract_notes(samples)
        self.assertGreaterEqual(len(notes), 16)
        chord_tones = {
            60, 64, 67, 72, 76, 79,
            57, 69,
            53, 65,
            55, 59, 62, 71,
        }
        midis = [note["midi"] for note in notes]
        self.assertTrue(all(midi >= 40 for midi in midis), midis)
        off_chord = [midi for midi in midis if midi not in chord_tones]
        self.assertEqual(off_chord, [], f"扫弦示例出现非和弦音：{off_chord}")
        self.assertNotIn(36, midis)
        self.assertNotIn(41, midis)
        self.assertNotIn(78, midis)
