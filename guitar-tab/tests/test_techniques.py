# -*- coding: utf-8 -*-
"""``backend.techniques`` 单元测试（纯标准库即可运行，不依赖 numpy）。"""

from __future__ import annotations

import math
import unittest

from backend import tab, techniques

SR = 22050


def _make_contour(
    frame_specs: list[tuple[float, float, float, float]],
) -> tuple[list[float], list[float], list[float], list[float]]:
    times: list[float] = []
    freqs: list[float] = []
    confs: list[float] = []
    rms_vals: list[float] = []
    for t, midi, conf, rms in frame_specs:
        times.append(t)
        freqs.append(0.0 if midi <= 0 else 440.0 * (2.0 ** ((midi - 69.0) / 12.0)))
        confs.append(conf)
        rms_vals.append(rms)
    return times, freqs, confs, rms_vals


def _build_ramp_frames(
    t0: float,
    t1: float,
    m0: float,
    m1: float,
    step: float = 0.01,
    rms: float = 0.08,
) -> list[tuple[float, float, float, float]]:
    count = max(2, int(round((t1 - t0) / step)) + 1)
    out = []
    for i in range(count):
        ratio = i / (count - 1)
        out.append((t0 + ratio * (t1 - t0), m0 + ratio * (m1 - m0), 0.95, rms))
    return out


class TechniqueDetectionTest(unittest.TestCase):
    def test_slide_up_and_same_string_refinement(self) -> None:
        # E4(64)@0.0 -> F#4(66)@0.22，故意把原指法分到不同弦以测试同弦对齐
        positions = [
            {"string": 1, "fret": 0, "midi": 64, "start": 0.0, "duration": 0.22, "confidence": 0.95},
            {"string": 2, "fret": 7, "midi": 66, "start": 0.22, "duration": 0.25, "confidence": 0.95},
        ]
        specs = (
            _build_ramp_frames(0.0, 0.16, 64.0, 64.0)
            + _build_ramp_frames(0.17, 0.28, 64.2, 65.9)
            + _build_ramp_frames(0.29, 0.46, 66.0, 66.0)
        )
        times, freqs, confs, rms = _make_contour(specs)
        note_techs, transitions = techniques.detect_techniques_from_contour(
            times, freqs, confs, rms, positions, positions,
            onset_times=[0.0, 0.22], onset_strengths=[1.0, 0.3],
            tuning="standard", capo=0,
        )
        self.assertEqual(len(transitions), 1)
        self.assertEqual(transitions[0]["type"], "slide_up")
        self.assertEqual(transitions[0]["symbol"], "/")

        events, refined_tr, summary = techniques.refine_fingering(
            positions, "standard", 0, transitions=transitions, note_techniques=note_techs
        )
        self.assertEqual(len(refined_tr), 1)
        self.assertEqual(events[0]["string"], events[1]["string"])
        self.assertEqual(events[1]["fret"] - events[0]["fret"], 2)
        self.assertEqual(events[0]["finger"], events[1]["finger"])
        self.assertTrue(refined_tr[0]["refined"])
        self.assertGreaterEqual(summary["refined_count"], 1)

    def test_slide_down_detection(self) -> None:
        positions = [
            {"string": 2, "fret": 8, "midi": 67, "start": 0.0, "duration": 0.22, "confidence": 0.95},
            {"string": 2, "fret": 5, "midi": 64, "start": 0.23, "duration": 0.25, "confidence": 0.95},
        ]
        specs = (
            _build_ramp_frames(0.0, 0.16, 67.0, 67.0)
            + _build_ramp_frames(0.17, 0.29, 66.7, 64.2)
            + _build_ramp_frames(0.30, 0.47, 64.0, 64.0)
        )
        times, freqs, confs, rms = _make_contour(specs)
        _nt, transitions = techniques.detect_techniques_from_contour(
            times, freqs, confs, rms, positions, positions,
            onset_times=[0.0, 0.23], onset_strengths=[1.0, 0.35],
            tuning="standard", capo=0,
        )
        self.assertEqual(len(transitions), 1)
        self.assertEqual(transitions[0]["type"], "slide_down")
        self.assertEqual(transitions[0]["symbol"], "\\")

    def test_hammer_on_detection_and_finger_order(self) -> None:
        # 5品 -> 7品，无滑动过渡帧且目标起音偏弱 → 击弦
        positions = [
            {"string": 3, "fret": 5, "midi": 60, "start": 0.0, "duration": 0.22, "confidence": 0.95},
            {"string": 2, "fret": 3, "midi": 62, "start": 0.24, "duration": 0.25, "confidence": 0.95},
        ]
        specs = (
            _build_ramp_frames(0.0, 0.21, 60.0, 60.0, rms=0.09)
            + _build_ramp_frames(0.24, 0.48, 62.0, 62.0, rms=0.085)
        )
        times, freqs, confs, rms = _make_contour(specs)
        note_techs, transitions = techniques.detect_techniques_from_contour(
            times, freqs, confs, rms, positions, positions,
            onset_times=[0.0, 0.24, 0.50], onset_strengths=[1.0, 0.25, 0.95],
            tuning="standard", capo=0,
        )
        self.assertEqual(len(transitions), 1)
        self.assertEqual(transitions[0]["type"], "hammer_on")
        self.assertEqual(transitions[0]["symbol"], "h")

        events, refined_tr, _summary = techniques.refine_fingering(
            positions, "standard", 0, transitions=transitions, note_techniques=note_techs
        )
        self.assertEqual(len(refined_tr), 1)
        self.assertEqual(events[0]["string"], events[1]["string"])
        self.assertGreater(events[1]["finger"], events[0]["finger"])

    def test_pull_off_to_open_string(self) -> None:
        positions = [
            {"string": 1, "fret": 2, "midi": 66, "start": 0.0, "duration": 0.22, "confidence": 0.95},
            {"string": 1, "fret": 0, "midi": 64, "start": 0.23, "duration": 0.25, "confidence": 0.95},
        ]
        specs = (
            _build_ramp_frames(0.0, 0.21, 66.0, 66.0, rms=0.09)
            + _build_ramp_frames(0.23, 0.47, 64.0, 64.0, rms=0.08)
        )
        times, freqs, confs, rms = _make_contour(specs)
        note_techs, transitions = techniques.detect_techniques_from_contour(
            times, freqs, confs, rms, positions, positions,
            onset_times=[0.0, 0.23, 0.60], onset_strengths=[1.0, 0.2, 0.9],
            tuning="standard", capo=0,
        )
        self.assertEqual(len(transitions), 1)
        self.assertEqual(transitions[0]["type"], "pull_off")
        self.assertEqual(transitions[0]["symbol"], "p")
        events, _rt, _sum = techniques.refine_fingering(
            positions, "standard", 0, transitions=transitions, note_techniques=note_techs
        )
        self.assertEqual(events[1]["fret"], 0)
        self.assertEqual(events[1]["finger"], 0)
        self.assertGreater(events[0]["finger"], 0)

    def test_bend_and_release_detection(self) -> None:
        positions = [
            {"string": 2, "fret": 7, "midi": 66, "start": 0.0, "duration": 0.42, "confidence": 0.95},
        ]
        specs = (
            _build_ramp_frames(0.0, 0.10, 66.0, 66.0)
            + _build_ramp_frames(0.11, 0.24, 66.2, 68.0)
            + _build_ramp_frames(0.25, 0.41, 67.8, 66.1)
        )
        times, freqs, confs, rms = _make_contour(specs)
        note_techs, _tr = techniques.detect_techniques_from_contour(
            times, freqs, confs, rms, positions, positions, tuning="standard", capo=0
        )
        self.assertIn(0, note_techs)
        bend = note_techs[0][0]
        self.assertEqual(bend["type"], "bend")
        self.assertEqual(bend["symbol"], "b")
        self.assertAlmostEqual(bend["bend_semitones"], 2.0, delta=0.5)
        self.assertIn("释放", bend["reason"])

        events, _rt, _sum = techniques.refine_fingering(positions, "standard", 0, note_techniques=note_techs)
        self.assertEqual(events[0]["finger"], 3)

    def test_vibrato_detection(self) -> None:
        positions = [
            {"string": 3, "fret": 7, "midi": 62, "start": 0.0, "duration": 0.65, "confidence": 0.95},
        ]
        specs = []
        t = 0.0
        while t <= 0.64:
            midi = 62.0 + 0.35 * math.sin(2.0 * math.pi * 5.5 * t)
            specs.append((t, midi, 0.95, 0.08))
            t += 0.012
        times, freqs, confs, rms = _make_contour(specs)
        note_techs, _tr = techniques.detect_techniques_from_contour(
            times, freqs, confs, rms, positions, positions, tuning="standard", capo=0
        )
        self.assertIn(0, note_techs)
        vib = note_techs[0][0]
        self.assertEqual(vib["type"], "vibrato")
        self.assertEqual(vib["symbol"], "~")
        self.assertTrue(4.5 <= vib["vibrato_hz"] <= 6.5)

    def test_palm_mute_detection(self) -> None:
        # 合成低频且 30ms 后快速衰减的短闷音波形
        dur = 0.22
        n = int(SR * dur)
        samples = [
            0.35 * math.exp(-32.0 * (i / SR)) * math.sin(2.0 * math.pi * 165.0 * (i / SR))
            for i in range(n)
        ]
        positions = [
            {"string": 6, "fret": 5, "midi": 45, "start": 0.0, "duration": dur, "confidence": 0.95},
        ]
        times, freqs, confs, rms = _make_contour(_build_ramp_frames(0.0, 0.20, 45.0, 45.0))
        note_techs, _tr = techniques.detect_techniques_from_contour(
            times, freqs, confs, rms, positions, positions,
            tuning="standard", capo=0, samples=samples, sr=SR,
        )
        self.assertIn(0, note_techs)
        self.assertEqual(note_techs[0][0]["type"], "palm_mute")
        self.assertEqual(note_techs[0][0]["symbol"], "PM")

    def test_hand_box_shifts_and_annotated_tab_alignment(self) -> None:
        # 跨越低把位（6弦1/3品）与高把位（1弦19/21品），确保物理上必然触发换把
        notes = [
            {"start": 0.0, "duration": 0.25, "midi": 41, "velocity": 90, "confidence": 0.95},
            {"start": 0.28, "duration": 0.25, "midi": 43, "velocity": 90, "confidence": 0.95},
            {"start": 1.0, "duration": 0.25, "midi": 83, "velocity": 90, "confidence": 0.95},
            {"start": 1.5, "duration": 0.25, "midi": 85, "velocity": 90, "confidence": 0.95},
        ]
        rendered = tab.to_tab(notes, tuning="standard", capo=0, quantize=16, bpm=120.0)
        positions = rendered["positions"]
        specs = (
            _build_ramp_frames(0.0, 0.20, 41.0, 41.0)
            + _build_ramp_frames(0.21, 0.31, 41.3, 42.8)
            + _build_ramp_frames(0.32, 0.52, 43.0, 43.0)
            + _build_ramp_frames(1.0, 1.24, 83.0, 83.0)
            + _build_ramp_frames(1.5, 1.74, 85.0, 85.0)
        )
        times, freqs, confs, rms = _make_contour(specs)
        result = techniques.analyze_techniques(
            samples=None,
            sr=SR,
            notes=notes,
            positions=positions,
            tab=rendered,
            tuning="standard",
            capo=0,
            onset_result={"times": [0.0, 0.28, 1.0, 1.5], "strengths": [1.0, 0.3, 1.0, 0.95]},
            pitch_contour={"times": times, "freqs": freqs, "confidence": confs, "rms": rms},
        )
        self.assertTrue(result["available"])
        self.assertEqual(result["method"], "contour-fingering-v1")
        self.assertGreaterEqual(result["counts"]["slide_up"], 1)
        self.assertGreaterEqual(result["position_summary"]["shift_count"], 1)
        self.assertEqual(len(result["annotated_ascii"]), 6)
        for base_line, ann_line in zip(rendered["ascii"], result["annotated_ascii"]):
            self.assertEqual(len(base_line), len(ann_line))
            self.assertEqual(base_line.count("|"), ann_line.count("|"))
            for seg in ann_line.split("|")[1:-1]:
                self.assertEqual(len(seg) % 3, 0)

    def test_empty_notes_graceful_result(self) -> None:
        empty_tab = tab.to_tab([])
        result = techniques.analyze_techniques(
            samples=None, sr=SR, notes=[], positions=[], tab=empty_tab, tuning="standard", capo=0
        )
        self.assertFalse(result["available"])
        self.assertEqual(result["events"], [])
        self.assertEqual(result["transitions"], [])
        self.assertEqual(result["annotated_ascii"], empty_tab["ascii"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
