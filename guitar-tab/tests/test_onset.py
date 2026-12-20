"""backend.onset 单元测试：点击轨召回/误检、静音、首拍、BPM 估计。

测试自包含：点击轨与吉他音均由 numpy / backend.benchmark 现场合成，固定种子。
SPEC §4.2 / §5.1 / §9.1。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import onset  # noqa: E402


SR = 22050


def click_track(bpm: float, seconds: float = 8.0, sr: int = SR) -> tuple[np.ndarray, np.ndarray]:
    """合成 1 kHz 短脉冲节拍轨，返回 (波形, 真实起音时间)。"""
    samples = np.zeros(int(round(seconds * sr)), dtype=np.float64)
    period = 60.0 / bpm
    burst_length = int(0.005 * sr)
    burst_t = np.arange(burst_length, dtype=np.float64) / sr
    burst = np.sin(2.0 * np.pi * 1000.0 * burst_t) * 0.8
    times = np.arange(0.0, seconds - 0.01, period)
    for index, start in enumerate(times):
        sample = int(round(start * sr))
        amplitude = 1.0 if index % 2 == 0 else 0.8
        samples[sample : sample + burst_length] += amplitude * burst
    return samples, times


def nearest_error(times: np.ndarray, value: float) -> float:
    if times.size == 0:
        return float("inf")
    return float(np.min(np.abs(times - value)))


class DetectOnsetsTest(unittest.TestCase):
    def test_click_tracks_recall_and_false_positives(self) -> None:
        for bpm in (90.0, 120.0, 160.0):
            with self.subTest(bpm=bpm):
                samples, truth = click_track(bpm)
                result = onset.detect_onsets(samples)
                times = result["times"]
                strengths = result["strengths"]

                self.assertEqual(times.size, strengths.size)
                self.assertEqual(times.dtype, np.float64)
                self.assertEqual(strengths.dtype, np.float64)
                self.assertTrue(np.all(np.diff(times) > 0.0), "times 必须严格升序")
                self.assertGreaterEqual(float(strengths.min()), 0.0)
                self.assertLessEqual(float(strengths.max()), 1.0)
                self.assertAlmostEqual(float(strengths.max()), 1.0, places=6)

                matched = sum(1 for t in truth if nearest_error(times, t) <= 0.03)
                recall = matched / len(truth)
                self.assertGreaterEqual(recall, 0.95, f"{bpm} BPM 召回率 {recall:.3f} < 0.95")

                false_positives = times.size - matched
                allowed = len(samples) / SR / 2.0  # 每 2 秒最多 1 个误检
                self.assertLessEqual(
                    false_positives, allowed, f"{bpm} BPM 误检 {false_positives} > {allowed}"
                )

    def test_first_beat_at_zero_detected(self) -> None:
        samples, _ = click_track(120.0, seconds=2.0)
        times = onset.detect_onsets(samples)["times"]
        self.assertGreater(times.size, 0)
        self.assertGreaterEqual(float(times[0]), 0.0, "起音时间不能早于音频起点")
        self.assertLess(float(times[0]), 0.03, "t=0 的首拍必须被检测到")

    def test_silence_returns_empty(self) -> None:
        result = onset.detect_onsets(np.zeros(SR, dtype=np.float64))
        self.assertEqual(result["times"].size, 0)
        self.assertEqual(result["strengths"].size, 0)
        self.assertEqual(result["times"].dtype, np.float64)
        self.assertEqual(result["strengths"].dtype, np.float64)

    def test_constant_dc_has_no_interior_onsets(self) -> None:
        # 恒定直流在补零边界处必然出现一次台阶（属于信号起止），但段内不应有起音。
        result = onset.detect_onsets(np.ones(SR, dtype=np.float64) * 0.3)
        times = result["times"]
        self.assertLessEqual(times.size, 2)
        self.assertTrue(
            np.all((times < 0.05) | (times > 0.95)), f"直流段内出现误检：{times}"
        )

    def test_too_short_signal_returns_empty(self) -> None:
        result = onset.detect_onsets(np.zeros(100, dtype=np.float64))
        self.assertEqual(result["times"].size, 0)
        times, strength = onset.onset_strength(np.zeros(100, dtype=np.float64))
        self.assertEqual(times.size, 0)
        self.assertEqual(strength.size, 0)

    def test_onset_strength_shape_and_peak(self) -> None:
        samples, _ = click_track(120.0, seconds=4.0)
        times, strength = onset.onset_strength(samples)
        self.assertEqual(times.size, strength.size)
        self.assertTrue(np.all(np.diff(times) > 0.0))
        self.assertAlmostEqual(float(strength.max()), 1.0, places=6)
        self.assertGreaterEqual(float(strength.min()), 0.0)

    def test_accepts_python_list_input(self) -> None:
        samples, _ = click_track(120.0, seconds=2.0)
        result = onset.detect_onsets(samples.tolist())
        self.assertGreater(result["times"].size, 0)

    def test_synthesized_guitar_sequence_onsets(self) -> None:
        from backend import benchmark

        notes = [
            {"start": 0.1 + 0.5 * i, "duration": 0.3, "midi": midi, "velocity": 0.8}
            for i, midi in enumerate((57, 60, 64, 67))
        ]
        samples = benchmark.render_sequence(notes, duration=2.2, seed=3)
        times = onset.detect_onsets(samples)["times"]
        for note in notes:
            error = nearest_error(times, note["start"])
            self.assertLess(error, 0.03, f"midi={note['midi']} 起音误差 {error * 1000:.1f} ms")

    def test_delta_must_be_non_negative_finite(self) -> None:
        samples, _ = click_track(120.0, seconds=1.0)
        for bad in (-0.1, float("nan"), float("inf")):
            with self.subTest(delta=bad):
                with self.assertRaises(ValueError):
                    onset.detect_onsets(samples, delta=bad)


class EstimateTempoTest(unittest.TestCase):
    def test_click_tracks_within_five_percent(self) -> None:
        for bpm in (90.0, 120.0, 160.0):
            with self.subTest(bpm=bpm):
                samples, truth = click_track(bpm)
                detected = onset.detect_onsets(samples)
                estimated = onset.estimate_tempo(detected["times"], detected["strengths"])
                self.assertIsInstance(estimated, float)
                error = abs(estimated - bpm) / bpm
                self.assertLessEqual(error, 0.05, f"{bpm} BPM 估计为 {estimated}")
                self.assertEqual(estimated, round(estimated, 1))
                self.assertGreaterEqual(estimated, 40.0)
                self.assertLessEqual(estimated, 240.0)

    def test_insufficient_samples_return_default(self) -> None:
        self.assertEqual(onset.estimate_tempo([]), 120.0)
        self.assertEqual(onset.estimate_tempo([0.5]), 120.0)
        self.assertEqual(onset.estimate_tempo(np.array([], dtype=np.float64)), 120.0)
        self.assertEqual(onset.estimate_tempo([0.5], default_bpm=100.0), 100.0)

    def test_default_is_clipped_to_range(self) -> None:
        self.assertEqual(onset.estimate_tempo([], default_bpm=10.0), 40.0)
        self.assertEqual(onset.estimate_tempo([], default_bpm=300.0), 240.0)

    def test_strength_length_mismatch_raises(self) -> None:
        with self.assertRaises(ValueError):
            onset.estimate_tempo([0.1, 0.6, 1.1], strengths=[1.0, 0.5])

    def test_invalid_bpm_range_raises(self) -> None:
        with self.assertRaises(ValueError):
            onset.estimate_tempo([0.1, 0.6], min_bpm=0.0)
        with self.assertRaises(ValueError):
            onset.estimate_tempo([0.1, 0.6], min_bpm=200.0, max_bpm=120.0)
        with self.assertRaises(ValueError):
            onset.estimate_tempo([0.1, 0.6], default_bpm=-5.0)

    def test_tempo_ignores_non_finite_times(self) -> None:
        estimated = onset.estimate_tempo([0.0, 0.5, float("nan"), 1.0, 1.5])
        self.assertLessEqual(abs(estimated - 120.0) / 120.0, 0.05)

    def test_sixteenth_notes_prefer_half_time(self) -> None:
        from backend import benchmark

        notes = []
        start = 0.10
        for midi in (52, 55, 57, 59) * 8:
            notes.append(
                {"start": start, "duration": 0.10, "midi": midi, "velocity": 90}
            )
            start += 0.125
        samples = benchmark.render_sequence(notes, duration=start + 0.3, seed=1)
        detected = onset.detect_onsets(samples)
        estimated = onset.estimate_tempo(detected["times"], detected["strengths"])
        self.assertLessEqual(
            abs(estimated - 120.0) / 120.0,
            0.08,
            f"120 BPM 十六分音符应估计为 120 而非双倍速，实际 {estimated}",
        )

    def test_strum_onsets_estimate_bar_pulse(self) -> None:
        from backend.audio_io import load_audio

        demo = Path(__file__).resolve().parents[1] / "assets" / "demo_acoustic.wav"
        samples, _sr = load_audio(str(demo))
        detected = onset.detect_onsets(samples)
        estimated = onset.estimate_tempo(detected["times"], detected["strengths"])
        self.assertLessEqual(
            abs(estimated - 60.0) / 60.0,
            0.08,
            f"木吉他示例扫弦间隔约 1 s，速度应接近 60 BPM，实际 {estimated}",
        )


class OnsetTimingTest(unittest.TestCase):
    def test_guitar_demo_onsets_near_truth(self) -> None:
        from backend.audio_io import load_audio
        from backend.benchmark import _demo_notes

        demo = Path(__file__).resolve().parents[1] / "assets" / "demo_riff.wav"
        samples, _sr = load_audio(str(demo))
        times = onset.detect_onsets(samples)["times"]
        truth = [note["start"] for note in _demo_notes()]
        self.assertEqual(times.size, len(truth))
        errors = [nearest_error(times, start) for start in truth]
        self.assertLessEqual(max(errors), 0.015, f"示例起音最大误差 {max(errors)*1000:.1f} ms")
        self.assertLessEqual(
            float(np.mean(errors)), 0.008, f"示例起音平均误差 {float(np.mean(errors))*1000:.1f} ms"
        )
