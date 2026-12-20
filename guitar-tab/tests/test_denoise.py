# -*- coding: utf-8 -*-
"""底噪抑制：干净音频跳过、哼声/嘶声处理后转写恢复、契约不增 meta 键。"""

from __future__ import annotations

import unittest

import numpy as np

from backend.audio_io import load_audio
from backend.constants import SR
from backend.denoise import NOISE_REDUCTION_WARNING, reduce_noise_floor
from backend.pipeline import transcribe_samples
from backend import benchmark
from pathlib import Path


DEMO = Path(__file__).resolve().parents[1] / "assets" / "demo_riff.wav"


def _melody(seconds: float = 6.0) -> np.ndarray:
    notes = [
        {
            "start": index * 0.5,
            "duration": 0.45,
            "midi": (64, 62, 60, 62, 64, 67, 64, 62)[index % 8],
            "velocity": 0.8,
        }
        for index in range(int(seconds / 0.5))
    ]
    return benchmark.render_sequence(notes, sr=SR, duration=seconds, seed=7)


class DenoiseUnitTest(unittest.TestCase):
    def test_clean_melody_is_left_unchanged(self) -> None:
        samples = _melody()
        cleaned, info = reduce_noise_floor(samples, SR)
        self.assertFalse(info["applied"])
        np.testing.assert_array_equal(cleaned, samples)

    def test_hum_and_hiss_are_reduced(self) -> None:
        samples, sr = load_audio(str(DEMO))
        rng = np.random.default_rng(3)
        timeline = np.arange(samples.size) / float(sr)
        noisy = np.clip(
            samples + 0.06 * np.sin(2 * np.pi * 60.0 * timeline) + rng.normal(0.0, 0.04, samples.shape),
            -1.0,
            1.0,
        )
        cleaned, info = reduce_noise_floor(noisy, sr)
        self.assertTrue(info["applied"])
        self.assertTrue(info["hum"] or info["hiss"])
        self.assertEqual(cleaned.size, noisy.size)
        noisy_floor = float(np.percentile(np.abs(noisy), 2))
        clean_floor = float(np.percentile(np.abs(cleaned), 2))
        self.assertLess(clean_floor, noisy_floor)

    def test_empty_and_non_finite_are_safe(self) -> None:
        cleaned, info = reduce_noise_floor(np.zeros(0), SR)
        self.assertEqual(cleaned.size, 0)
        self.assertFalse(info["applied"])
        dirty = np.array([0.0, np.nan, np.inf, -0.2], dtype=np.float64)
        cleaned, info = reduce_noise_floor(dirty, SR)
        self.assertTrue(np.all(np.isfinite(cleaned)))
        self.assertEqual(cleaned.size, 4)


class DenoisePipelineTest(unittest.TestCase):
    def test_clean_fixture_keeps_sixty_notes_and_meta_keys(self) -> None:
        samples = _melody(30.0)
        result = transcribe_samples(samples, SR, bpm=120.0, engine="numpy")
        self.assertEqual(len(result["notes"]), 60)
        self.assertEqual(len(result["meta"]), 17)
        self.assertNotIn(NOISE_REDUCTION_WARNING, result["meta"]["warnings"])

    def test_noisy_demo_recovers_notes_and_warns(self) -> None:
        samples, sr = load_audio(str(DEMO))
        clean = transcribe_samples(samples, sr, engine="numpy")
        rng = np.random.default_rng(3)
        timeline = np.arange(samples.size) / float(sr)
        noisy = np.clip(
            samples + 0.06 * np.sin(2 * np.pi * 60.0 * timeline) + rng.normal(0.0, 0.04, samples.shape),
            -1.0,
            1.0,
        )
        recovered = transcribe_samples(noisy, sr, engine="numpy")
        self.assertIn(NOISE_REDUCTION_WARNING, recovered["meta"]["warnings"])
        self.assertEqual(len(recovered["meta"]), 17)
        clean_midis = [note["midi"] for note in clean["notes"]]
        recovered_midis = [note["midi"] for note in recovered["notes"]]
        self.assertEqual(recovered_midis, clean_midis)
        self.assertFalse(any(midi < 40 for midi in recovered_midis))
        effects = (recovered.get("analysis") or {}).get("effects") or {}
        self.assertTrue(effects.get("available"))
        self.assertIn("noise_floor_dbfs", effects.get("features") or {})
