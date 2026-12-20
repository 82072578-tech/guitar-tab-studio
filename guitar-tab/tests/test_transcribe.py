# -*- coding: utf-8 -*-
"""``backend.transcribe`` 端到端测试（SPEC.md §4.5 / §9.1）。

覆盖：30 s 合成旋律端到端与速度门禁、meta 键完整性、notes/tab schema、
量化/调弦/变调夹/BPM 参数、engine 三模式与回退、空结果 warning、非法参数、
JSON 可序列化与确定性。
"""

from __future__ import annotations

import json
import math
import tempfile
import time
import unittest
import wave
from pathlib import Path

import numpy as np

from backend import benchmark
from backend.audio_io import SR, AudioDecodeError
from backend.tab import MAX_FRET, TUNINGS, string_midi
from backend.transcribe import ENGINES, transcribe_file

#: 合成旋律：C 大调级进（音高均落在标准调弦可弹范围）。
_MELODY = (64, 62, 60, 62, 64, 67, 64, 62)

#: 参考速度：每个音符占一个八分音符（0.5 s）。
BPM = 120.0
STEP = 60.0 / BPM

_META_KEYS = {
    "filename",
    "duration",
    "sr",
    "samples",
    "tempo_bpm",
    "tempo_source",
    "tuning",
    "tuning_label",
    "capo",
    "quantize",
    "note_count",
    "onset_count",
    "warnings",
    "elapsed_ms",
    "engine",
    "instrument",
    "instrument_label",
}
_NOTE_KEYS = {"start", "duration", "midi", "velocity", "confidence"}
_POSITION_KEYS = {"string", "fret", "midi", "start", "duration", "confidence"}
_TAB_KEYS = {"positions", "measures", "ascii", "bpm", "quantize", "tuning", "tuning_label", "capo"}


def _melody_notes(seconds: float, step: float = STEP) -> list[dict]:
    steps = int(round(seconds / step))
    notes = []
    for index in range(steps):
        notes.append(
            {
                "start": index * step,
                "duration": step * 0.9,
                "midi": _MELODY[index % len(_MELODY)],
                "velocity": 0.8,
            }
        )
    return notes


def _write_wav(path: Path, samples: np.ndarray) -> Path:
    pcm = np.clip(np.asarray(samples, dtype=np.float64), -1.0, 1.0)
    pcm = np.round(pcm * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SR)
        handle.writeframes(pcm.tobytes())
    return path


def _strip_volatile(result: dict) -> dict:
    """去掉允许非确定性的字段，便于比较两次结果是否一致。"""

    copy = json.loads(json.dumps(result, ensure_ascii=False))
    copy["meta"].pop("elapsed_ms", None)
    return copy


class TranscribeTest(unittest.TestCase):
    """端到端转写测试：fixture 在临时目录现场合成（SPEC.md §9.1）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="guitartab-test-transcribe-")
        root = Path(cls._tmp.name)
        cls.melody_30s = _write_wav(
            root / "melody_30s.wav",
            benchmark.render_sequence(_melody_notes(30.0), sr=SR, duration=30.0, seed=7),
        )
        cls.melody_6s = _write_wav(
            root / "melody_6s.wav",
            benchmark.render_sequence(_melody_notes(6.0), sr=SR, duration=6.0, seed=7),
        )
        cls.quiet = _write_wav(root / "quiet.wav", np.zeros(int(SR * 1.5), dtype=np.float64))
        cls.low = _write_wav(
            root / "low.wav",
            benchmark.render_sequence(
                [{"start": 0.0, "duration": 2.5, "midi": 45, "velocity": 0.8}],
                sr=SR,
                duration=3.0,
                seed=7,
            ),
        )
        cls.not_audio = root / "note.txt"
        cls.not_audio.write_text("这不是音频文件", encoding="utf-8")
        cls.acoustic_demo = Path(__file__).resolve().parents[1] / "assets" / "demo_acoustic.wav"

        started = time.perf_counter()
        cls.result_30s = transcribe_file(
            str(cls.melody_30s), tuning="standard", capo=0, quantize=16, bpm=BPM, engine="numpy"
        )
        cls.wall_30s = time.perf_counter() - started

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    # -- 辅助断言 -------------------------------------------------------

    def _assert_note_schema(self, notes: list[dict], *, require_non_empty: bool = True) -> None:
        if require_non_empty:
            self.assertGreater(len(notes), 0, "应检出音符")
        previous_end = -1.0
        for note in notes:
            self.assertEqual(set(note), _NOTE_KEYS, "note 键必须恰为 SPEC §2.1 的 5 个")
            self.assertIsInstance(note["midi"], int)
            self.assertGreaterEqual(note["midi"], 28)
            self.assertLessEqual(note["midi"], 84)
            self.assertGreaterEqual(note["duration"], 0.06 - 1e-9, "时值不得短于 0.06 s")
            self.assertGreaterEqual(note["start"], 0.0)
            self.assertGreaterEqual(note["start"], previous_end - 1e-6, "音符必须升序且不重叠")
            self.assertIsInstance(note["velocity"], int)
            self.assertGreaterEqual(note["velocity"], 1)
            self.assertLessEqual(note["velocity"], 127)
            self.assertGreaterEqual(note["confidence"], 0.0)
            self.assertLessEqual(note["confidence"], 1.0)
            previous_end = note["start"] + note["duration"]

    def _assert_tab_schema(self, result: dict) -> None:
        meta, tab = result["meta"], result["tab"]
        self.assertEqual(set(tab), _TAB_KEYS, "tab 键必须恰为 SPEC §4.4 的 8 个")
        self.assertIsInstance(tab["ascii"], list)
        self.assertEqual(len(tab["ascii"]), 6, "TAB 必须恰好 6 行")
        names = TUNINGS[meta["tuning"]]["names"]
        for index, line in enumerate(tab["ascii"]):
            self.assertIsInstance(line, str)
            self.assertTrue(line.startswith(names[index] + "|"), "每行以弦名与竖线开头")
            self.assertTrue(line.endswith("|"), "每行以竖线结尾")
        self.assertTrue(any(ch.isdigit() for ch in "".join(tab["ascii"])), "TAB 文本应含品位数字")

        for measure in tab["measures"]:
            self.assertEqual(
                set(measure), {"index", "start", "end", "bpm", "notes", "ascii"}
            )
            self.assertEqual(len(measure["ascii"]), 6)
            self.assertEqual(measure["bpm"], tab["bpm"])
        for index, measure in enumerate(tab["measures"], start=1):
            self.assertEqual(measure["index"], index)
            self.assertLess(measure["start"], measure["end"])

        for position in tab["positions"]:
            self.assertEqual(
                set(position), _POSITION_KEYS, "position 键必须恰为 SPEC §2.2 的 6 个"
            )
            self.assertIn(position["string"], (1, 2, 3, 4, 5, 6))
            self.assertGreaterEqual(position["fret"], 0)
            self.assertLessEqual(position["fret"], MAX_FRET)
            self.assertEqual(
                position["midi"],
                string_midi(meta["tuning"], position["string"], position["fret"], meta["capo"]),
                "midi 必须等于 空弦+capo+fret（SPEC §2.2）",
            )

    # -- 30 s 端到端 -----------------------------------------------------

    def test_30s_meta_contract(self) -> None:
        meta = self.result_30s["meta"]
        self.assertEqual(set(meta), _META_KEYS, "meta 必须恰为 SPEC §4.5 的 17 键")
        self.assertEqual(meta["filename"], "melody_30s.wav")
        self.assertAlmostEqual(meta["duration"], 30.0, delta=0.01)
        self.assertEqual(meta["sr"], SR)
        self.assertEqual(meta["samples"], 30 * SR)
        self.assertEqual(meta["tempo_bpm"], BPM)
        self.assertEqual(meta["tempo_source"], "user")
        self.assertEqual(meta["instrument"], "electric")
        self.assertEqual(meta["instrument_label"], "电吉他")
        self.assertEqual(meta["tuning"], "standard")
        self.assertEqual(meta["tuning_label"], "标准调弦")
        self.assertEqual(meta["capo"], 0)
        self.assertEqual(meta["quantize"], 16)
        self.assertEqual(meta["note_count"], len(self.result_30s["notes"]))
        self.assertEqual(meta["onset_count"], 60, "30 s / 0.5 s = 60 个起音")
        self.assertEqual(meta["warnings"], [])
        self.assertIsInstance(meta["elapsed_ms"], int)
        self.assertEqual(
            meta["engine"], {"name": "numpy", "version": meta["engine"]["version"], "fallback_reason": None}
        )
        self.assertEqual(meta["engine"]["name"], "numpy")

    def test_30s_notes_schema_and_count(self) -> None:
        notes = self.result_30s["notes"]
        self._assert_note_schema(notes)
        self.assertEqual(len(notes), 60, "60 个音符应全部检出（允许起音对齐）")
        self.assertEqual(self.result_30s["meta"]["note_count"], 60)

    def test_30s_tab_schema(self) -> None:
        self._assert_tab_schema(self.result_30s)
        tab = self.result_30s["tab"]
        self.assertEqual(tab["tuning"], "standard")
        self.assertEqual(tab["capo"], 0)
        self.assertEqual(tab["quantize"], 16)
        self.assertEqual(tab["bpm"], BPM)
        self.assertEqual(len(tab["positions"]), 60)
        # 小节数按真实结束时间计算（末音尾音可能略越过 30 s，允许一个收尾小节）。
        max_end = max(position["start"] + position["duration"] for position in tab["positions"])
        expected_measures = max(1, math.ceil((max_end - 1e-9) / 2.0))
        self.assertEqual(len(tab["measures"]), expected_measures)
        self.assertGreaterEqual(len(tab["measures"]), 15, "120 BPM 4/4 下 30 s 至少 15 小节")
        names = TUNINGS["standard"]["names"]
        for index, line in enumerate(tab["ascii"]):
            self.assertEqual(
                len(line),
                len(names[index]) + 1 + 49 * len(tab["measures"]),
                "整曲 ASCII 长度 = 弦名 + 每小节 48 格 + 小节竖线",
            )

    def test_30s_speed_under_15s(self) -> None:
        meta = self.result_30s["meta"]
        self.assertLess(meta["elapsed_ms"], 15000, "30 s 音频转写必须 < 15 s（SPEC §8.5）")
        self.assertLess(self.wall_30s, 15.0, "端到端墙钟时间必须 < 15 s")

    def test_result_json_serialisable(self) -> None:
        payload = json.dumps(
            {"ok": True, **self.result_30s}, ensure_ascii=False, allow_nan=False
        )
        decoded = json.loads(payload)
        self.assertEqual(set(decoded), {"ok", "meta", "notes", "tab", "analysis"})
        self.assertTrue(decoded["ok"])

    def test_deterministic_except_elapsed(self) -> None:
        first = transcribe_file(str(self.melody_6s), bpm=BPM, engine="numpy")
        second = transcribe_file(str(self.melody_6s), bpm=BPM, engine="numpy")
        self.assertEqual(
            _strip_volatile(first),
            _strip_volatile(second),
            "除 meta.elapsed_ms 外结果必须逐字段一致（SPEC §12）",
        )

    # -- 参数联动 -------------------------------------------------------

    def test_quantize_does_not_change_positions(self) -> None:
        no_snap = transcribe_file(str(self.melody_6s), bpm=BPM, quantize=0, engine="numpy")
        snap16 = transcribe_file(str(self.melody_6s), bpm=BPM, quantize=16, engine="numpy")
        self.assertEqual(no_snap["tab"]["quantize"], 0)
        self.assertEqual(snap16["tab"]["quantize"], 16)
        self.assertEqual(
            no_snap["tab"]["positions"],
            snap16["tab"]["positions"],
            "量化只影响渲染列，position 的 start/duration 保持原值（SPEC §7.3）",
        )
        self.assertEqual(no_snap["meta"]["quantize"], 0)

    def test_tuning_capo_and_bpm_query(self) -> None:
        result = transcribe_file(
            str(self.melody_6s), tuning="drop_d", capo=2, quantize=8, bpm=100.0, engine="numpy"
        )
        meta, tab = result["meta"], result["tab"]
        self.assertEqual(meta["tuning"], "drop_d")
        self.assertEqual(meta["tuning_label"], "Drop D")
        self.assertEqual(meta["capo"], 2)
        self.assertEqual(meta["quantize"], 8)
        self.assertEqual(meta["tempo_bpm"], 100.0)
        self.assertEqual(meta["tempo_source"], "user")
        self.assertEqual(tab["quantize"], 8)
        self.assertEqual(tab["bpm"], 100.0)
        self.assertEqual(tab["capo"], 2)
        self.assertEqual(tab["tuning"], "drop_d")
        self._assert_note_schema(result["notes"])
        for position in tab["positions"]:
            self.assertEqual(
                position["midi"],
                string_midi("drop_d", position["string"], position["fret"], 2),
            )

    def test_auto_tempo_from_onsets(self) -> None:
        result = transcribe_file(str(self.melody_6s), engine="numpy")
        meta = result["meta"]
        self.assertEqual(meta["tempo_source"], "auto")
        self.assertAlmostEqual(
            meta["tempo_bpm"], 120.0, delta=1.0, msg="0.5 s 音符间距应估计为 120 BPM"
        )
        self.assertEqual(result["tab"]["bpm"], meta["tempo_bpm"])

    def test_electric_demo_notes_and_tab(self) -> None:
        demo = Path(__file__).resolve().parents[1] / "assets" / "demo_riff.wav"
        result = transcribe_file(str(demo), instrument="electric", engine="numpy")
        truth = benchmark._demo_notes()
        metrics = benchmark.score(truth, result["notes"])
        self.assertEqual(result["meta"]["instrument"], "electric")
        self.assertEqual(metrics["matched"], 31, metrics)
        self.assertEqual(metrics["pitch_accuracy"], 1.0, metrics)
        self.assertAlmostEqual(result["meta"]["tempo_bpm"], 120.0, delta=2.0)
        self.assertEqual(len(result["tab"]["ascii"]), 6)
        self.assertEqual(len(result["tab"]["positions"]), 31)

    def test_auto_tempo_default_on_silence(self) -> None:
        result = transcribe_file(str(self.quiet), engine="numpy")
        self.assertEqual(result["meta"]["tempo_source"], "auto")
        self.assertEqual(result["meta"]["tempo_bpm"], 120.0, "无起音时回退默认 120 BPM")
        self.assertEqual(result["meta"]["note_count"], 0)

    # -- engine 模式 -----------------------------------------------------

    def test_engine_auto_falls_back_with_reason(self) -> None:
        result = transcribe_file(str(self.melody_6s), bpm=BPM, engine="auto")
        engine = result["meta"]["engine"]
        self.assertEqual(engine["name"], "numpy", "v1 无 basic-pitch 时 auto 回退 numpy")
        self.assertIsInstance(engine["fallback_reason"], str)
        self.assertTrue(engine["fallback_reason"].strip(), "回退必须给出中文原因")
        self.assertIn("numpy", engine["fallback_reason"])

    def test_engine_numpy_has_no_fallback_reason(self) -> None:
        result = transcribe_file(str(self.melody_6s), bpm=BPM, engine="numpy")
        self.assertIsNone(result["meta"]["engine"]["fallback_reason"])

    def test_engine_basic_pitch_unavailable_raises(self) -> None:
        with self.assertRaises(ValueError) as caught:
            transcribe_file(str(self.melody_6s), engine="basic_pitch")
        message = str(caught.exception)
        self.assertTrue(any(token in message for token in ("basic_pitch", "basic-pitch", "未安装")))

    def test_engines_constant(self) -> None:
        self.assertEqual(ENGINES, ("auto", "numpy", "basic_pitch"))

    # -- 空结果 / 越界 ---------------------------------------------------

    def test_empty_audio_returns_warning_not_error(self) -> None:
        result = transcribe_file(str(self.quiet), engine="numpy")
        meta, tab = result["meta"], result["tab"]
        self.assertEqual(result["notes"], [])
        self.assertEqual(meta["note_count"], 0)
        self.assertEqual(meta["onset_count"], 0)
        self.assertTrue(meta["warnings"], "空结果必须通过 warnings 说明而非异常")
        self.assertIn("未检测到音符", meta["warnings"][0])
        self.assertEqual(tab["positions"], [])
        self.assertEqual(len(tab["ascii"]), 6)
        self.assertEqual(len(tab["measures"]), 1)

    def test_out_of_range_notes_skipped_with_warning(self) -> None:
        result = transcribe_file(str(self.low), capo=12, bpm=120.0, engine="numpy")
        meta, tab = result["meta"], result["tab"]
        self.assertGreaterEqual(meta["note_count"], 1, "低音 A2 应能检出")
        self.assertEqual(tab["positions"], [], "capo=12 时 A2 超出可弹音域")
        self.assertTrue(any("超出" in warning for warning in meta["warnings"]))

    # -- 木吉他模式 -----------------------------------------------------

    def test_acoustic_mode_end_to_end(self) -> None:
        self.assertTrue(self.acoustic_demo.is_file(), "缺少 assets/demo_acoustic.wav")
        result = transcribe_file(str(self.acoustic_demo), instrument="acoustic", engine="numpy")
        meta = result["meta"]
        self.assertEqual(set(meta), _META_KEYS)
        self.assertEqual(meta["instrument"], "acoustic")
        self.assertEqual(meta["instrument_label"], "木吉他（原声）")
        self.assertGreater(len(result["notes"]), 0)
        self.assertGreaterEqual(len(result["tab"]["positions"]), 1)
        effects = result["analysis"]["effects"]
        self.assertTrue(effects["available"])
        self.assertIn("木吉他原声模式", effects["summary"])
        self.assertTrue(any("原声模式" in warning for warning in meta["warnings"]))
        self.assertTrue(result["analysis"]["chords"]["available"])
        self.assertGreaterEqual(len(result["analysis"]["chords"]["segments"]), 4)
        self.assertIn("失真约", effects["summary"])
        chord_tones = {53, 55, 57, 59, 60, 62, 64, 65, 67, 69, 71, 72, 76, 79}
        self.assertTrue(all(note["midi"] >= 40 for note in result["notes"]))
        self.assertTrue(
            all(note["midi"] in chord_tones for note in result["notes"]),
            [note["midi"] for note in result["notes"]],
        )
        self.assertFalse(any("超出" in warning for warning in meta["warnings"]))
        self.assertAlmostEqual(meta["tempo_bpm"], 60.0, delta=5.0)
        self.assertEqual(len(result["tab"]["positions"]), len(result["notes"]))

    def test_acoustic_silence_keeps_chinese_unavailable_summary(self) -> None:
        result = transcribe_file(str(self.quiet), instrument="acoustic", engine="numpy")
        effects = result["analysis"]["effects"]
        self.assertFalse(effects["available"])
        self.assertIn("静音", effects["summary"])
        self.assertNotIn("仅作音色参考", effects["summary"])

    def test_acoustic_mode_keeps_standard_tuning_engine(self) -> None:
        result = transcribe_file(str(self.melody_6s), instrument="acoustic", engine="numpy")
        tab = result["tab"]
        self.assertEqual(result["meta"]["instrument"], "acoustic")
        self.assertEqual(tab["tuning"], "standard")

    # -- 非法输入 -------------------------------------------------------

    def test_invalid_source_path(self) -> None:
        with self.assertRaises(ValueError):
            transcribe_file("")
        with self.assertRaises(ValueError):
            transcribe_file("   ")

    def test_unsupported_extension_raises_decode_error(self) -> None:
        with self.assertRaises(AudioDecodeError):
            transcribe_file(str(self.not_audio))

    def test_invalid_parameters_raise_value_error(self) -> None:
        path = str(self.melody_6s)
        cases = [
            {"tuning": "open_c"},
            {"tuning": None},
            {"instrument": "ukulele"},
            {"instrument": None},
            {"instrument": ""},
            {"capo": -1},
            {"capo": 13},
            {"capo": 1.5},
            {"capo": True},
            {"quantize": 3},
            {"quantize": None},
            {"bpm": 10.0},
            {"bpm": 400.0},
            {"bpm": float("nan")},
            {"bpm": float("inf")},
            {"bpm": True},
            {"engine": "magic"},
            {"engine": None},
        ]
        for kwargs in cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    transcribe_file(path, **kwargs)

    def test_quantize_choices_all_accepted(self) -> None:
        for quantize in (0, 4, 8, 16, 32):
            with self.subTest(quantize=quantize):
                result = transcribe_file(
                    str(self.melody_6s), quantize=quantize, bpm=BPM, engine="numpy"
                )
                self.assertEqual(result["tab"]["quantize"], quantize)
                self.assertEqual(len(result["tab"]["ascii"]), 6)


if __name__ == "__main__":
    unittest.main(verbosity=2)
