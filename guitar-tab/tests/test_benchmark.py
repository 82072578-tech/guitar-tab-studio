"""backend.benchmark 单元测试：合成音、评分、数据集与 CLI 报告。

所有写操作都在临时目录；``_ASSETS_DIR`` 用 monkeypatch 指向临时目录，避免污染
仓库。SPEC §4.7 / §8 / §9.1。
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import benchmark, onset  # noqa: E402


SR = 22050


def _peak_frequency(samples: np.ndarray, sr: int, f0: float, half_width: float = 15.0):
    """在 f0 ± half_width 内用零填充 FFT + 抛物线插值估计峰值频率。"""
    n = 1 << 17
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(samples.size), n))
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    band = (freqs >= f0 - half_width) & (freqs <= f0 + half_width)
    indices = np.flatnonzero(band)
    if indices.size < 3:
        raise AssertionError(f"FFT 频带过窄：{f0}")
    peak = indices[int(np.argmax(spectrum[indices]))]
    left, center, right = (
        np.log(max(float(spectrum[peak - 1]), 1e-20)),
        np.log(max(float(spectrum[peak]), 1e-20)),
        np.log(max(float(spectrum[peak + 1]), 1e-20)),
    )
    denominator = left - 2.0 * center + right
    offset = 0.5 * (left - right) / denominator if abs(denominator) > 1e-12 else 0.0
    return float((peak + offset) * (freqs[1] - freqs[0])), float(spectrum[peak])


class SynthesizeGuitarNoteTest(unittest.TestCase):
    def test_fundamental_within_20_cents(self) -> None:
        midi = 57
        samples = benchmark.synthesize_guitar_note(midi, 1.0, sr=SR, velocity=0.8, seed=11)
        f0 = 440.0 * 2.0 ** ((midi - 69) / 12.0)
        estimated, _ = _peak_frequency(samples, SR, f0)
        cents = 1200.0 * np.log2(estimated / f0)
        self.assertLess(abs(cents), 20.0, f"基频误差 {cents:.2f} 音分")

    def test_six_harmonics_present(self) -> None:
        midi = 57
        samples = benchmark.synthesize_guitar_note(midi, 1.0, sr=SR, seed=11)
        f0 = 440.0 * 2.0 ** ((midi - 69) / 12.0)
        _, fundamental_peak = _peak_frequency(samples, SR, f0)
        ratios = []
        for harmonic in range(1, 7):
            _, peak = _peak_frequency(samples, SR, f0 * harmonic)
            ratios.append(peak / fundamental_peak)
        # 幅度比 [1.0, 0.5, 0.33, 0.25, 0.2, 0.16]，允许 ±5 音分失谐的泄漏
        for harmonic, ratio in enumerate(ratios, start=1):
            self.assertGreaterEqual(
                ratio, 0.05, f"第 {harmonic} 次谐波能量过低（ratio={ratio:.3f}）"
            )

    def test_decay_envelope(self) -> None:
        samples = benchmark.synthesize_guitar_note(60, 1.2, sr=SR, seed=5)
        quarter = samples.size // 4
        first_rms = float(np.sqrt(np.mean(samples[:quarter] ** 2)))
        last_rms = float(np.sqrt(np.mean(samples[-quarter:] ** 2)))
        self.assertGreater(first_rms, 5.0 * last_rms, "应有明显的拨弦衰减包络")

    def test_deterministic_with_same_seed(self) -> None:
        a = benchmark.synthesize_guitar_note(64, 0.5, sr=SR, seed=42)
        b = benchmark.synthesize_guitar_note(64, 0.5, sr=SR, seed=42)
        c = benchmark.synthesize_guitar_note(64, 0.5, sr=SR, seed=43)
        self.assertEqual(a.dtype, np.float64)
        self.assertEqual(a.ndim, 1)
        np.testing.assert_array_equal(a, b)
        self.assertFalse(np.allclose(a, c))

    def test_peak_bounded_and_length(self) -> None:
        samples = benchmark.synthesize_guitar_note(76, 0.3, sr=SR, velocity=0.9, seed=1)
        self.assertEqual(samples.size, int(round(0.3 * SR)))
        self.assertLessEqual(float(np.max(np.abs(samples))), 0.95)
        self.assertGreater(float(np.max(np.abs(samples))), 0.1)

    def test_invalid_arguments_raise(self) -> None:
        with self.assertRaises(ValueError):
            benchmark.synthesize_guitar_note(20, 0.5)
        with self.assertRaises(ValueError):
            benchmark.synthesize_guitar_note(90, 0.5)
        with self.assertRaises(ValueError):
            benchmark.synthesize_guitar_note(60, 0.0)
        with self.assertRaises(ValueError):
            benchmark.synthesize_guitar_note(60, 0.5, velocity=1.5)


class RenderSequenceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.notes = [
            {"start": 0.1 + 0.5 * i, "duration": 0.3, "midi": midi, "velocity": 0.8}
            for i, midi in enumerate((57, 60, 64, 67))
        ]

    def test_duration_and_peak(self) -> None:
        samples = benchmark.render_sequence(self.notes, sr=SR, seed=3)
        expected_seconds = max(n["start"] + n["duration"] for n in self.notes) + 0.5
        self.assertEqual(samples.size, int(round(expected_seconds * SR)))
        self.assertEqual(samples.dtype, np.float64)
        self.assertLessEqual(float(np.max(np.abs(samples))), 0.95)

    def test_explicit_duration_and_onsets(self) -> None:
        samples = benchmark.render_sequence(self.notes, sr=SR, duration=2.2, seed=3)
        self.assertEqual(samples.size, int(round(2.2 * SR)))
        times = onset.detect_onsets(samples)["times"]
        for note in self.notes:
            error = float(np.min(np.abs(times - note["start"])))
            self.assertLess(error, 0.03, f"midi={note['midi']} 起音误差 {error * 1000:.1f} ms")

    def test_noise_snr_keeps_shape(self) -> None:
        clean = benchmark.render_sequence(self.notes, sr=SR, duration=2.2, seed=3)
        noisy = benchmark.render_sequence(
            self.notes, sr=SR, duration=2.2, noise_snr_db=10.0, seed=3
        )
        self.assertEqual(clean.shape, noisy.shape)
        self.assertTrue(np.all(np.isfinite(noisy)))
        self.assertFalse(np.allclose(clean, noisy))
        self.assertLessEqual(float(np.max(np.abs(noisy))), 0.95)

    def test_invalid_notes_raise(self) -> None:
        bad_cases = [
            [{"start": -0.1, "duration": 0.3, "midi": 60}],
            [{"start": 0.0, "duration": 0.0, "midi": 60}],
            [{"start": 0.0, "duration": 0.3, "midi": 30}],
        ]
        for notes in bad_cases:
            with self.subTest(notes=notes):
                with self.assertRaises(ValueError):
                    benchmark.render_sequence(notes, sr=SR)


class ScoreTest(unittest.TestCase):
    def _truth(self) -> list[dict]:
        return [
            {"start": 0.1, "duration": 0.3, "midi": 57},
            {"start": 0.5, "duration": 0.25, "midi": 60},
        ]

    def test_identical_sequences_perfect(self) -> None:
        truth = self._truth()
        metrics = benchmark.score(truth, [dict(n) for n in truth])
        self.assertEqual(metrics["precision"], 1.0)
        self.assertEqual(metrics["recall"], 1.0)
        self.assertEqual(metrics["f1"], 1.0)
        self.assertEqual(metrics["pitch_accuracy"], 1.0)
        self.assertEqual(metrics["matched"], 2)
        self.assertEqual(metrics["count_truth"], 2)
        self.assertEqual(metrics["count_pred"], 2)

    def test_onset_beyond_tolerance_scores_zero(self) -> None:
        truth = self._truth()
        shifted = [dict(n, start=n["start"] + 0.06) for n in truth]
        metrics = benchmark.score(truth, shifted)
        self.assertEqual(metrics["f1"], 0.0)
        self.assertEqual(metrics["matched"], 0)

    def test_duration_ratio_out_of_range_scores_zero(self) -> None:
        truth = self._truth()
        stretched = [dict(n, duration=n["duration"] * 3.0) for n in truth]
        self.assertEqual(benchmark.score(truth, stretched)["f1"], 0.0)

    def test_wrong_pitch_still_matches_but_lowers_pitch_accuracy(self) -> None:
        truth = self._truth()
        predicted = [dict(n, midi=n["midi"] + 1) for n in truth]
        metrics = benchmark.score(truth, predicted)
        self.assertEqual(metrics["f1"], 1.0)
        self.assertEqual(metrics["pitch_accuracy"], 0.0)

    def test_partial_match(self) -> None:
        truth = self._truth()
        metrics = benchmark.score(truth, [dict(truth[0])])
        self.assertEqual(metrics["precision"], 1.0)
        self.assertEqual(metrics["recall"], 0.5)
        self.assertAlmostEqual(metrics["f1"], 2.0 / 3.0, places=6)
        self.assertEqual(metrics["pitch_accuracy"], 1.0)

    def test_empty_inputs(self) -> None:
        metrics = benchmark.score([], [])
        self.assertEqual(metrics["f1"], 0.0)
        self.assertEqual(metrics["matched"], 0)

    def test_invalid_arguments_raise(self) -> None:
        with self.assertRaises(ValueError):
            benchmark.score([], [], onset_tol=-0.1)
        with self.assertRaises(ValueError):
            benchmark.score([], [], duration_ratio=(2.0, 0.5))


class MakeBenchmarkTest(unittest.TestCase):
    def test_dataset_files_and_truth(self) -> None:
        with tempfile.TemporaryDirectory(prefix="guitar-tab-bench-test-") as tmp:
            out = Path(tmp) / "bench"
            manifest = benchmark.make_benchmark(
                str(out), seconds=1.5, clips=2, seed=5, noisy_snr=10.0
            )
            self.assertTrue(manifest["ok"])
            self.assertEqual(manifest["sr"], SR)
            self.assertEqual(manifest["seed"], 5)
            self.assertEqual(manifest["noisy_snr"], 10.0)
            self.assertEqual(len(manifest["clips"]), 2)
            self.assertTrue((out / "manifest.json").is_file())

            for index, entry in enumerate(manifest["clips"], start=1):
                name = f"clip_{index:02d}"
                self.assertEqual(entry["name"], name)
                for filename in (entry["audio"], entry["truth"], entry["noisy_audio"]):
                    self.assertTrue((out / filename).is_file(), filename)
                self.assertEqual(entry["noisy_audio"], f"{name}_snr10.wav")

                truth = json.loads((out / entry["truth"]).read_text(encoding="utf-8"))
                self.assertIsInstance(truth, list)
                self.assertGreater(len(truth), 0)
                starts = [note["start"] for note in truth]
                self.assertEqual(starts, sorted(starts))
                for note in truth:
                    for key in ("start", "duration", "midi", "velocity"):
                        self.assertIn(key, note)

                from backend import audio_io

                samples, sr = audio_io.load_audio(str(out / entry["audio"]))
                self.assertEqual(sr, SR)
                self.assertLess(abs(samples.size / sr - 1.5), 0.05)

    def test_invalid_arguments_raise(self) -> None:
        with tempfile.TemporaryDirectory(prefix="guitar-tab-bench-test-") as tmp:
            with self.assertRaises(ValueError):
                benchmark.make_benchmark(tmp, seconds=0.0)
            with self.assertRaises(ValueError):
                benchmark.make_benchmark(tmp, clips=0)
            with self.assertRaises(ValueError):
                benchmark.make_benchmark(tmp, noisy_snr=float("nan"))


class CliTest(unittest.TestCase):
    def test_cli_clean_and_noisy_json_report(self) -> None:
        with tempfile.TemporaryDirectory(prefix="guitar-tab-cli-test-") as tmp:
            out = Path(tmp) / "bench"
            stdout = io.StringIO()
            # 固定走 benchmark 内的基线引擎，避免并行开发的 backend.pitch 影响本测试
            with mock.patch.object(benchmark, "_resolve_pitch_engine", return_value=None):
                with contextlib.redirect_stdout(stdout):
                    rc = benchmark.main(
                        [
                            "--out",
                            str(out),
                            "--seconds",
                            "1.5",
                            "--clips",
                            "2",
                            "--seed",
                            "5",
                            "--noisy-snr",
                            "10",
                            "--json",
                        ]
                    )
            self.assertEqual(rc, 0)
            report = json.loads(stdout.getvalue())
            for key in ("ok", "thresholds", "aggregate", "clips", "elapsed_ms"):
                self.assertIn(key, report)
            self.assertEqual(report["thresholds"]["clean_f1"], 0.9)
            self.assertEqual(report["thresholds"]["noisy_f1"], 0.75)
            self.assertEqual(len(report["clips"]), 4)  # 2 clean + 2 noisy
            noisy_names = [clip["name"] for clip in report["clips"] if clip["name"].endswith("_noisy")]
            self.assertEqual(len(noisy_names), 2)
            self.assertIn("x_noisy_aggregate", report)
            for clip in report["clips"]:
                metrics = clip["metrics"]
                for key in ("precision", "recall", "f1", "pitch_accuracy", "matched"):
                    self.assertIn(key, metrics)
                self.assertGreaterEqual(metrics["f1"], 0.0)
                self.assertLessEqual(metrics["f1"], 1.0)
            self.assertTrue((out / "report.json").is_file())
            saved = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["aggregate"]["count_truth"], report["aggregate"]["count_truth"])

    def test_cli_demo_riff_is_transcribable(self) -> None:
        with tempfile.TemporaryDirectory(prefix="guitar-tab-demo-test-") as tmp:
            assets = Path(tmp) / "assets"
            assets.mkdir()
            out = Path(tmp) / "bench"
            stdout = io.StringIO()
            with mock.patch.object(benchmark, "_ASSETS_DIR", assets):
                with mock.patch.object(benchmark, "_resolve_pitch_engine", return_value=None):
                    with contextlib.redirect_stdout(stdout):
                        rc = benchmark.main(
                            [
                                "--out",
                                str(out),
                                "--seconds",
                                "1.5",
                                "--clips",
                                "1",
                                "--demo",
                                "--json",
                            ]
                        )
            self.assertEqual(rc, 0)
            demo = assets / benchmark.DEMO_FILENAME
            self.assertTrue(demo.is_file(), "--demo 应生成 assets/demo_riff.wav")

            from backend import audio_io

            samples, sr = audio_io.load_audio(str(demo))
            self.assertEqual(sr, SR)
            self.assertAlmostEqual(samples.size / sr, benchmark.DEMO_SECONDS, delta=0.05)

            report = json.loads(stdout.getvalue())
            self.assertEqual(Path(report["x_demo"]).name, benchmark.DEMO_FILENAME)

            times = onset.detect_onsets(samples)["times"]
            expected = benchmark._demo_notes()
            self.assertGreaterEqual(times.size, len(expected) - 2)
            for note in expected[:8]:
                error = float(np.min(np.abs(times - note["start"])))
                self.assertLess(error, 0.05, f"demo 音符 start={note['start']} 未检出")

    def test_cli_error_returns_one(self) -> None:
        with tempfile.TemporaryDirectory(prefix="guitar-tab-cli-err-") as tmp:
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                rc = benchmark.main(["--out", str(Path(tmp) / "bench"), "--clips", "0"])
            self.assertEqual(rc, 1)
            self.assertIn("失败", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
