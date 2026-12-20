# -*- coding: utf-8 -*-
"""和弦解读单元测试：合成块状和弦 + 分段 + 按法图。"""

from __future__ import annotations

import unittest
from pathlib import Path

import numpy as np

from backend.audio_io import load_audio
from backend.benchmark import render_sequence
from backend.chords import chord_diagram, detect_chords
from backend.effects import analyze_effects


def _block_chords(notes: list[tuple[float, float, list[int]]]) -> np.ndarray:
    """``[(start, duration, [midi...]), ...]`` → 波形。"""

    rendered: list[dict] = []
    for start, duration, midis in notes:
        for midi in midis:
            rendered.append(
                {
                    "start": float(start),
                    "duration": float(duration),
                    "midi": int(midi),
                    "velocity": 96,
                }
            )
    return render_sequence(rendered)


class ChordDetectTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # G → D → Em → C，每个 1.5 s，共 6 s（120 BPM）。
        cls.wave = _block_chords(
            [
                (0.0, 1.5, [43, 47, 50, 55, 59, 67]),   # G
                (1.5, 1.5, [50, 57, 62, 66]),            # D
                (3.0, 1.5, [40, 47, 52, 55, 59]),        # Em
                (4.5, 1.5, [48, 52, 55, 60, 64]),        # C
            ]
        )
        cls.result = detect_chords(cls.wave, bpm=120)

    def test_available_and_schema(self) -> None:
        result = self.result
        self.assertTrue(result["available"])
        self.assertEqual(result["method"], "chroma-template-v1")
        self.assertIsInstance(result["segments"], list)
        self.assertGreater(len(result["segments"]), 0)
        self.assertIsInstance(result["progression"], list)
        self.assertIsInstance(result["palette"], list)
        self.assertIsInstance(result["warnings"], list)
        self.assertIsNotNone(result["key"])
        self.assertTrue(result["key"]["name"].endswith(("大调", "小调")))

    def test_expected_chord_roots(self) -> None:
        expected = [(0.75, 7, "G"), (2.25, 2, "D"), (3.75, 4, "Em"), (5.25, 0, "C")]
        for moment, root_pc, name in expected:
            segment = None
            for entry in self.result["segments"]:
                if entry["start"] <= moment < entry["end"]:
                    segment = entry
                    break
            self.assertIsNotNone(segment, f"{moment}s 处应有分段")
            self.assertIsNotNone(segment["root"], f"{moment}s 处不应是 N.C.：{segment}")
            self.assertEqual(segment["root"] % 12, root_pc, f"{moment}s 处根音不符：{segment}")
            self.assertEqual(segment["name"], name, f"{moment}s 处和弦名不符：{segment}")
            self.assertGreaterEqual(segment["confidence"], 0.70, segment)

    def test_progression_keeps_triad_quality(self) -> None:
        self.assertEqual(self.result["progression"][:4], ["G", "D", "Em", "C"])
        self.assertGreaterEqual(self.result["confidence"], 0.70)
        self.assertEqual([item["name"] for item in self.result["palette"][:4]], ["G", "D", "Em", "C"])

    def test_palette_diagrams(self) -> None:
        self.assertGreater(len(self.result["palette"]), 0)
        for diagram in self.result["palette"]:
            self.assertEqual(set(diagram), {
                "name", "root", "root_pc", "quality", "quality_label", "frets", "base_fret", "capo", "tuning",
            })
            self.assertEqual(len(diagram["frets"]), 6)
            self.assertGreaterEqual(diagram["base_fret"], 1)
            self.assertLessEqual(diagram["base_fret"], 24)
            for fret in diagram["frets"]:
                self.assertGreaterEqual(fret, -1)
                self.assertLessEqual(fret, 24)
            self.assertTrue(any(fret >= 0 for fret in diagram["frets"]))

    def test_deterministic(self) -> None:
        again = detect_chords(self.wave, bpm=120)
        self.assertEqual(self.result, again)

    def test_silence(self) -> None:
        result = detect_chords(np.zeros(22050 * 2, dtype=np.float64), bpm=120)
        self.assertFalse(result["available"])
        self.assertEqual(result["segments"], [])
        self.assertTrue(any("静音" in warning or "过短" in warning for warning in result["warnings"]))

    def test_chord_diagram_shapes(self) -> None:
        major = chord_diagram(7, "major")       # G
        self.assertEqual(major["name"], "G")
        self.assertEqual(major["quality_label"], "大三和弦")
        self.assertEqual(len(major["frets"]), 6)
        self.assertEqual(major["tuning"], "standard")
        self.assertEqual(major["capo"], 0)

        capo = chord_diagram(7, "major", capo=2)
        self.assertEqual(capo["capo"], 2)
        self.assertNotEqual(capo["frets"], major["frets"])
        self.assertLessEqual(max(capo["frets"]), 5, "capo 2 的 G 应在低把位")

        for root_pc, quality in ((9, "minor"), (4, "5"), (0, "7"), (5, "m7")):
            diagram = chord_diagram(root_pc, quality)
            self.assertEqual(len(diagram["frets"]), 6)
            self.assertTrue(any(fret >= 0 for fret in diagram["frets"]))


class ChordQualityTest(unittest.TestCase):
    def test_minor_triad_is_not_power_chord(self) -> None:
        wave = _block_chords([(0.0, 1.6, [45, 52, 57, 60, 64])])  # Am
        result = detect_chords(wave, bpm=60)
        names = [entry["name"] for entry in result["segments"] if entry["name"] != "N.C."]
        self.assertTrue(names)
        self.assertTrue(all(name == "Am" for name in names), names)
        self.assertGreaterEqual(result["confidence"], 0.70)

    def test_seventh_chords_keep_quality(self) -> None:
        wave = _block_chords(
            [
                (0.0, 1.5, [48, 52, 55, 58]),
                (1.5, 1.5, [45, 48, 52, 55]),
                (3.0, 1.5, [43, 47, 50, 53]),
                (4.5, 1.5, [50, 53, 57, 60]),
            ]
        )
        result = detect_chords(wave, bpm=80)
        self.assertEqual(result["progression"][:4], ["C7", "Am7", "G7", "Dm7"])
        self.assertGreaterEqual(result["confidence"], 0.70)

    def test_power_chords_stay_power_chords(self) -> None:
        wave = _block_chords(
            [
                (0.0, 1.6, [40, 47, 52]),
                (1.6, 1.6, [45, 52, 57]),
                (3.2, 1.6, [43, 50, 55]),
                (4.8, 1.6, [50, 57, 62]),
            ]
        )
        result = detect_chords(wave, bpm=75)
        self.assertEqual(result["progression"][:4], ["E5", "A5", "G5", "D5"])

    def test_acoustic_demo_progression_and_confidence(self) -> None:
        demo = Path(__file__).resolve().parents[1] / "assets" / "demo_acoustic.wav"
        samples, sr = load_audio(str(demo))
        result = detect_chords(samples, sr=sr, bpm=60.0)
        self.assertEqual(result["progression"], ["C", "Am", "F", "G"])
        self.assertEqual(result["key"]["tonic"], "C")
        self.assertEqual(result["key"]["mode"], "major")
        self.assertGreaterEqual(result["confidence"], 0.80)
        self.assertGreaterEqual(result["key"]["confidence"], 0.70)
        for moment, name in ((1.0, "C"), (3.0, "Am"), (5.0, "F"), (7.0, "G")):
            segment = next(entry for entry in result["segments"] if entry["start"] <= moment < entry["end"])
            self.assertEqual(segment["name"], name, segment)
            self.assertGreaterEqual(segment["confidence"], 0.80, segment)

    def test_acoustic_demo_without_bpm_keeps_minor_quality(self) -> None:
        demo = Path(__file__).resolve().parents[1] / "assets" / "demo_acoustic.wav"
        samples, sr = load_audio(str(demo))
        result = detect_chords(samples, sr=sr, bpm=None)
        self.assertEqual(result["progression"], ["C", "Am", "F", "G"])
        self.assertNotIn("A5", result["progression"])


class EffectsAnalyzeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.clean = render_sequence(
            [{"start": 0.0, "duration": 2.0, "midi": 52, "velocity": 96}], duration=2.2
        )
        cls.distorted = np.clip(cls.clean * 4.0, -0.95, 0.95)

    def test_schema_and_ranges(self) -> None:
        result = analyze_effects(self.clean)
        self.assertTrue(result["available"])
        self.assertIsInstance(result["summary"], str)
        keys = [entry["key"] for entry in result["parameters"]]
        self.assertEqual(
            keys,
            ["drive", "tone", "reverb", "delay", "compression", "noise_gate"],
        )
        for entry in result["parameters"]:
            self.assertEqual(
                set(entry),
                {"key", "label", "percent", "level", "value_text", "details"},
            )
            self.assertTrue(entry["percent"] is None or 0 <= entry["percent"] <= 100)
            self.assertTrue(entry["details"], entry["key"])
            for detail in entry["details"]:
                self.assertEqual(set(detail), {"label", "value"})
                self.assertTrue(detail["label"] and detail["value"])
        chain = result["chain"]
        self.assertEqual(
            [item["key"] for item in chain],
            ["noise_gate", "compression", "drive", "tone", "delay", "reverb"],
        )
        for item in chain:
            self.assertEqual(set(item), {"key", "label", "enabled", "setting"})
            self.assertIsInstance(item["enabled"], bool)
            self.assertTrue(item["label"] and item["setting"])
        low = result["features"]["eq_percent"]["low"]
        mid = result["features"]["eq_percent"]["mid"]
        high = result["features"]["eq_percent"]["high"]
        self.assertEqual(low + mid + high, 100)
        drive = next(entry for entry in result["parameters"] if entry["key"] == "drive")
        self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in drive["level"]))
        self.assertNotIn(drive["level"], {"clean", "edge", "crunch", "heavy"})

    def test_distortion_raises_drive(self) -> None:
        clean = analyze_effects(self.clean)
        distorted = analyze_effects(self.distorted)
        clean_drive = next(p for p in clean["parameters"] if p["key"] == "drive")["percent"]
        distorted_drive = next(p for p in distorted["parameters"] if p["key"] == "drive")["percent"]
        self.assertGreater(
            distorted_drive, clean_drive, "硬削波信号应比干净信号判为更高失真"
        )

    def test_delay_detected(self) -> None:
        echo = render_sequence(
            [
                {"start": 0.10, "duration": 0.25, "midi": 64, "velocity": 0.9},
                {"start": 0.45, "duration": 0.25, "midi": 64, "velocity": 0.45},
            ],
            duration=0.95,
        )
        result = analyze_effects(echo, bpm=None)
        delay = next(p for p in result["parameters"] if p["key"] == "delay")
        feature_seconds = result["features"]["delay_s"]
        self.assertEqual(delay["level"], "检测到", delay)
        self.assertIsNotNone(feature_seconds)
        self.assertAlmostEqual(float(feature_seconds), 0.35, delta=0.05)

    def test_reverb_tail_detected(self) -> None:
        dry = render_sequence(
            [{"start": 0.0, "duration": 0.30, "midi": 55, "velocity": 0.9}], duration=2.0
        )
        kernel_t = np.arange(int(1.5 * 22050)) / 22050.0
        kernel = np.exp(-3.0 * kernel_t)
        wet = np.convolve(dry, kernel)[: dry.size]
        wet = wet / max(float(np.max(np.abs(wet))), 1e-9) * 0.95
        dry_result = analyze_effects(dry)
        wet_result = analyze_effects(wet)
        dry_pct = next(p for p in dry_result["parameters"] if p["key"] == "reverb")["percent"]
        wet_pct = next(p for p in wet_result["parameters"] if p["key"] == "reverb")["percent"]
        self.assertGreater(wet_pct, dry_pct, "带衰减尾音的信号应判为更湿")

    def test_silence(self) -> None:
        result = analyze_effects(np.zeros(22050, dtype=np.float64))
        self.assertFalse(result["available"])
        self.assertEqual(result["parameters"], [])
        self.assertEqual(result["chain"], [])

    def test_ambiguous_delay_reports_candidate(self) -> None:
        echo = render_sequence(
            [
                {"start": 0.10, "duration": 0.25, "midi": 64, "velocity": 0.9},
                {"start": 0.45, "duration": 0.25, "midi": 64, "velocity": 0.45},
            ],
            duration=0.95,
        )
        # 约 0.35 s 的回声周期与 171 BPM（拍长约 0.351 s）重合。
        result = analyze_effects(echo, bpm=171.0)
        delay = next(p for p in result["parameters"] if p["key"] == "delay")
        self.assertEqual(delay["level"], "与节拍重合")
        labels = {detail["label"] for detail in delay["details"]}
        self.assertIn("候选周期", labels)
        self.assertTrue(any("节拍" in warning for warning in result["warnings"]))

    def test_short_audio_chinese_summary(self) -> None:
        result = analyze_effects(np.zeros(100, dtype=np.float64))
        self.assertFalse(result["available"])
        self.assertIn("过短", result["summary"])
        self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in result["summary"]))

    def test_acoustic_summary_keeps_mode_and_snapshot(self) -> None:
        result = analyze_effects(self.clean, instrument="acoustic")
        self.assertTrue(result["available"])
        self.assertIn("木吉他原声模式", result["summary"])
        self.assertIn("失真约", result["summary"])
        self.assertTrue(any("原声模式" in warning for warning in result["warnings"]))
        self.assertTrue(any("效果器分析" in warning for warning in result["warnings"]))
        delay = next(p for p in result["parameters"] if p["key"] == "delay")
        self.assertNotIn("可能误判", delay["value_text"])

    def test_repeating_phrase_is_not_reported_as_delay(self) -> None:
        from pathlib import Path

        from backend.audio_io import load_audio

        demo = Path(__file__).resolve().parents[1] / "assets" / "demo_acoustic.wav"
        samples, sr = load_audio(str(demo))
        result = analyze_effects(samples, sr=sr, bpm=None)
        delay = next(p for p in result["parameters"] if p["key"] == "delay")
        self.assertNotEqual(delay["level"], "检测到", delay)
        self.assertIsNone(result["features"]["delay_s"])

    def test_non_finite_samples_do_not_crash(self) -> None:
        dirty = np.array(self.clean, copy=True)
        dirty[10] = np.nan
        dirty[20] = np.inf
        result = analyze_effects(dirty)
        self.assertTrue(result["available"])
        self.assertEqual(len(result["parameters"]), 6)


if __name__ == "__main__":
    unittest.main()
