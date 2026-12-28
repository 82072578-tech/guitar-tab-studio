# -*- coding: utf-8 -*-
"""GuitarTab Studio 桌面版（Tkinter）非 GUI 纯函数测试。

真实窗口的视觉验收走 ``desktop.py --screenshot``（见 README §14 / artifacts/desktop/），
本文件只测试数据格式化、参数解析与界面数据结构，避免在无显示环境创建 Tk 根窗口。
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest import mock

import desktop
from backend.tab import MAX_FRET, TUNINGS


def _fixture() -> dict:
    """与 ``transcribe_file`` 返回结构一致的最小结果（2 个音符）。"""

    return {
        "meta": {
            "filename": "fixture.wav",
            "duration": 1.0,
            "sr": 22050,
            "samples": 22050,
            "tempo_bpm": 120.0,
            "tempo_source": "estimated",
            "tuning": "standard",
            "tuning_label": "标准调弦",
            "capo": 0,
            "quantize": 16,
            "note_count": 2,
            "onset_count": 2,
            "warnings": [],
            "elapsed_ms": 12,
            "engine": {"name": "numpy", "version": None, "fallback_reason": None},
        },
        "notes": [
            {"start": 0.0, "duration": 0.2, "midi": 64, "velocity": 90, "confidence": 0.9},
            {"start": 0.3, "duration": 0.2, "midi": 59, "velocity": 80, "confidence": 0.8},
        ],
        "tab": {
            "tuning": "standard",
            "capo": 0,
            "positions": [
                {"start": 0.0, "duration": 0.2, "midi": 64, "string": 1, "fret": 0},
                {"start": 0.3, "duration": 0.2, "midi": 59, "string": 2, "fret": 0},
            ],
            "measures": [{"index": 0, "ascii": "e|0--"}] * 2,
            "ascii": ["e|0--B|0--", "G|----D|----", "A|----E|----"],
        },
        "analysis": {
            "chords": {
                "available": True,
                "method": "chroma-template-v1",
                "key": {"name": "E小调", "tonic": "E", "mode": "minor", "confidence": 0.88},
                "segments": [
                    {"start": 0.0, "end": 0.5, "name": "E5", "root": 4, "quality": "5", "confidence": 0.42}
                ],
                "progression": ["E5", "A5"],
                "palette": [
                    {
                        "name": "E5",
                        "root": "E",
                        "root_pc": 4,
                        "quality": "5",
                        "quality_label": "强力和弦",
                        "frets": [0, 2, 2, -1, -1, -1],
                        "base_fret": 2,
                        "capo": 0,
                        "tuning": "standard",
                    }
                ],
                "confidence": 0.35,
                "warnings": ["实验性"],
            },
            "effects": {
                "available": True,
                "confidence": "低-中（启发式）",
                "summary": "失真约 10%（偏干净）；音色均衡。",
                "parameters": [
                    {"key": "drive", "label": "失真 / 过载", "percent": 10, "level": "偏干净", "value_text": "约 10/100"},
                    {"key": "tone", "label": "音色（高中低频）", "percent": None, "level": "均衡", "value_text": "高 40% / 中 40% / 低 20%"},
                    {"key": "reverb", "label": "混响", "percent": 0, "level": "偏干", "value_text": "约 0/100"},
                    {"key": "delay", "label": "延迟 / 回声", "percent": 0, "level": "未检测到", "value_text": "未检测到明显回声"},
                    {"key": "compression", "label": "压缩", "percent": 0, "level": "动态足", "value_text": "动态范围约 30 dB"},
                    {"key": "noise_gate", "label": "噪声门参考", "percent": None, "level": "干净", "value_text": "底噪低于 -96 dBFS"},
                ],
                "features": {},
                "warnings": [],
            },
        },
    }


class FormatHelpersTest(unittest.TestCase):
    def test_format_duration(self) -> None:
        self.assertEqual(desktop.format_duration(8.0), "8.0 s")
        self.assertEqual(desktop.format_duration(75.5), "1:15.5")
        self.assertEqual(desktop.format_duration(None), "—")
        self.assertEqual(desktop.format_duration(-1), "—")

    def test_format_file_size(self) -> None:
        self.assertEqual(desktop.format_file_size(0), "0 B")
        self.assertEqual(desktop.format_file_size(1536), "1.5 KB")
        self.assertEqual(desktop.format_file_size(3 * 1024 * 1024), "3.0 MB")
        self.assertEqual(desktop.format_file_size(None), "—")

    def test_midi_to_name(self) -> None:
        self.assertEqual(desktop.midi_to_name(64), "E4")
        self.assertEqual(desktop.midi_to_name(40), "E2")
        self.assertEqual(desktop.midi_to_name(69), "A4")
        self.assertEqual(desktop.midi_to_name(None), "—")

    def test_parse_bpm(self) -> None:
        self.assertIsNone(desktop.parse_bpm(""))
        self.assertIsNone(desktop.parse_bpm(None))
        self.assertEqual(desktop.parse_bpm("120"), 120.0)
        self.assertEqual(desktop.parse_bpm(" 92.5 "), 92.5)
        for bad in ("abc", "0", "301", "-5"):
            with self.assertRaises(ValueError):
                desktop.parse_bpm(bad)

    def test_parse_capo(self) -> None:
        self.assertEqual(desktop.parse_capo("0 品（无）"), 0)
        self.assertEqual(desktop.parse_capo("5 品"), 5)
        with self.assertRaises(ValueError):
            desktop.parse_capo("13 品")
        with self.assertRaises(ValueError):
            desktop.parse_capo("abc")


class ResultViewsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.result = _fixture()

    def test_note_rows_with_positions(self) -> None:
        rows = desktop.note_rows(self.result)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0], ("1", "E4", "0.00", "0.20", "1 弦 0 品", "90"))
        self.assertEqual(rows[1][1], "B3")

    def test_note_rows_limit_and_missing_positions(self) -> None:
        limited = desktop.note_rows(self.result, limit=1)
        self.assertEqual(len(limited), 1)
        broken = _fixture()
        broken["tab"]["positions"] = []
        rows = desktop.note_rows(broken)
        self.assertEqual(rows[0][4], "—")

    def test_chord_view(self) -> None:
        view = desktop.chord_view(self.result["analysis"]["chords"])
        self.assertIn("E小调", view["key_line"])
        self.assertIn("88%", view["key_line"])
        self.assertIn("和弦置信", view["key_line"])
        self.assertIn("35%", view["key_line"])
        self.assertEqual(view["progression"], "E5 → A5")
        self.assertEqual(view["segment_rows"][0][1], "E5")
        self.assertIn("E5", view["palette_line"])
        self.assertIn("x", view["palette_line"])

    def test_chord_view_unavailable(self) -> None:
        view = desktop.chord_view({"available": False})
        self.assertEqual(view["segment_rows"], [])
        self.assertIn("—", view["key_line"])

    def test_effect_rows(self) -> None:
        rows = desktop.effect_rows(self.result["analysis"]["effects"])
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]["label"], "失真 / 过载")
        self.assertEqual(rows[0]["percent"], 10)
        self.assertIsNone(rows[1]["percent"])
        self.assertIn("启发式", self.result["analysis"]["effects"]["confidence"])

    def test_effect_rows_unavailable(self) -> None:
        self.assertEqual(desktop.effect_rows(None), [])
        self.assertEqual(desktop.effect_rows({"available": False}), [])

    def test_effect_detail_chain_and_warning_helpers(self) -> None:
        effects = {
            "available": True,
            "confidence": "低-中（启发式）",
            "summary": "失真约 60/100（明显失真）；延迟约 350 ms。",
            "parameters": [
                {
                    "key": "drive",
                    "label": "失真 / 过载",
                    "percent": 60,
                    "level": "明显失真",
                    "value_text": "约 60/100",
                    "details": [
                        {"label": "波峰因数", "value": "6.0 dB"},
                        {"label": "峰值平台样本", "value": "18.0%"},
                    ],
                }
            ],
            "chain": [
                {"key": "noise_gate", "label": "噪声门", "enabled": False, "setting": "底噪低"},
                {"key": "drive", "label": "失真 / 过载", "enabled": True, "setting": "约 60/100"},
            ],
            "warnings": ["输入可能过载削波。", "延迟与节拍重合。"],
        }
        rows = desktop.effect_rows(effects)
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            rows[0]["details"],
            [{"label": "波峰因数", "value": "6.0 dB"}, {"label": "峰值平台样本", "value": "18.0%"}],
        )
        self.assertEqual(desktop.effect_details_line(rows[0]), "波峰因数 6.0 dB · 峰值平台样本 18.0%")
        self.assertEqual(desktop.effect_details_line({"details": []}), "")
        # 旧版结果没有 details 时仍能渲染，不抛异常
        self.assertEqual(desktop.effect_rows(self.result["analysis"]["effects"])[0]["details"], [])
        self.assertEqual(desktop.effect_details_line(None), "")
        mapped = desktop.effect_rows(
            {
                "available": True,
                "parameters": [
                    {"key": "drive", "label": "失真 / 过载", "percent": 12, "level": "clean", "value_text": "约 12/100"}
                ],
            }
        )
        self.assertEqual(mapped[0]["level"], "偏干净")
        self.assertEqual(mapped[0]["label"], "失真 / 过载")
        chain = desktop.effect_chain_text(effects)
        self.assertIn("○ 噪声门", chain)
        self.assertIn("● 失真 / 过载", chain)
        self.assertIn("→", chain)
        self.assertEqual(desktop.effect_chain_text(None), "")
        self.assertEqual(desktop.effect_chain_text({"available": True}), "")
        warnings = desktop.effect_warnings_text(effects)
        self.assertIn("提示：输入可能过载削波。", warnings)
        self.assertIn("提示：延迟与节拍重合。", warnings)
        self.assertEqual(desktop.effect_warnings_text(None), "")

    def test_posix_audio_commands(self) -> None:
        def which_factory(available: set[str]):
            return lambda name: f"/usr/bin/{name}" if name in available else None

        with mock.patch.object(desktop.sys, "platform", "darwin"), mock.patch.object(
            desktop.shutil, "which", side_effect=which_factory({"afplay"})
        ):
            self.assertEqual(desktop._posix_audio_command("a.wav"), ["afplay", "a.wav"])
        with mock.patch.object(desktop.sys, "platform", "darwin"), mock.patch.object(
            desktop.shutil, "which", side_effect=which_factory(set())
        ):
            self.assertIsNone(desktop._posix_audio_command("a.wav"))
        with mock.patch.object(desktop.sys, "platform", "linux"), mock.patch.object(
            desktop.shutil, "which", side_effect=which_factory({"aplay"})
        ):
            self.assertEqual(desktop._posix_audio_command("a.wav"), ["aplay", "-q", "a.wav"])
        with mock.patch.object(desktop.sys, "platform", "linux"), mock.patch.object(
            desktop.shutil, "which", side_effect=which_factory({"ffplay"})
        ):
            self.assertEqual(
                desktop._posix_audio_command("a.wav"),
                ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", "a.wav"],
            )
        with mock.patch.object(desktop.sys, "platform", "linux"), mock.patch.object(
            desktop.shutil, "which", side_effect=which_factory(set())
        ):
            self.assertIsNone(desktop._posix_audio_command("a.wav"))

    def test_fretboard_points(self) -> None:
        points = desktop.fretboard_points(self.result["tab"])
        self.assertEqual(points, [(1, 0), (2, 0)])
        broken = {"positions": [{"string": 9, "fret": 0}, {"string": 1, "fret": MAX_FRET + 1}, {"string": "x", "fret": 0}]}
        self.assertEqual(desktop.fretboard_points(broken), [])

    def test_note_rows_empty(self) -> None:
        self.assertEqual(desktop.note_rows(None), [])
        self.assertEqual(desktop.note_rows({}), [])


class SkeletonTest(unittest.TestCase):
    def test_demo_path_exists(self) -> None:
        path = desktop.resolve_demo_path()
        self.assertIsNotNone(path)
        self.assertTrue(path.is_file())

    def test_demo_path_missing_dir(self) -> None:
        self.assertIsNone(desktop.resolve_demo_path(Path("C:/__no_such_guitartab_dir__")))

    def test_acoustic_demo_path_exists(self) -> None:
        path = desktop.resolve_demo_path(instrument="acoustic")
        self.assertIsNotNone(path)
        self.assertEqual(path.name, "demo_acoustic.wav")

    def test_instrument_items_match_backend(self) -> None:
        from backend.constants import INSTRUMENTS

        self.assertEqual({key for _label, key in desktop.INSTRUMENT_ITEMS}, set(INSTRUMENTS))
        for label, key in desktop.INSTRUMENT_ITEMS:
            self.assertEqual(INSTRUMENTS[key], label)
        self.assertEqual(desktop.INSTRUMENT_ITEMS[0][1], "electric")

    def test_tuning_items_match_backend(self) -> None:
        for label, key in desktop.TUNING_ITEMS:
            self.assertIn(key, TUNINGS)
            self.assertEqual(TUNINGS[key]["label"], label)

    def test_quantize_items_cover_choices(self) -> None:
        values = {value for _label, value in desktop.QUANTIZE_ITEMS}
        self.assertEqual(values, {0, 4, 8, 16, 32})

    def test_import_does_not_create_tk_root(self) -> None:
        # 导入模块只应注册类/常量，不能在 import 阶段创建窗口（便于无头测试）。
        import tkinter

        self.assertIsNone(tkinter._default_root)

    def test_parser_flags(self) -> None:
        parser = desktop.build_parser()
        args = parser.parse_args(["a.wav", "--screenshot", "x.png", "--expand-notes", "--tab", "effects"])
        self.assertEqual(args.audio, "a.wav")
        self.assertEqual(args.screenshot, "x.png")
        self.assertTrue(args.expand_notes)
        self.assertEqual(args.tab, "effects")
        self.assertIsNone(args.instrument)
        self.assertEqual(parser.parse_args(["--instrument", "acoustic"]).instrument, "acoustic")

    def test_normalize_play_mode_and_result_instrument(self) -> None:
        self.assertEqual(desktop.normalize_play_mode("acoustic"), "acoustic")
        self.assertEqual(desktop.normalize_play_mode("electric"), "electric")
        self.assertIsNone(desktop.normalize_play_mode("ukulele"))
        self.assertIsNone(desktop.normalize_play_mode(""))
        self.assertEqual(desktop.result_instrument({"meta": {"instrument": "acoustic"}}), "acoustic")
        self.assertIsNone(desktop.result_instrument({"meta": {"instrument": "banjo"}}))
        self.assertIsNone(desktop.result_instrument(None))

    def test_wrap_keep_words_does_not_split_terms(self) -> None:
        wrapped = desktop.wrap_keep_words(
            desktop.MODE_HINTS["acoustic"],
            lambda value: len(value),
            16,
        )
        for line in wrapped.splitlines():
            self.assertFalse(line.endswith("和"), wrapped)
            self.assertFalse(line.startswith("弦"), wrapped)
            self.assertNotIn("效\n果", wrapped)
        self.assertIn("和弦解读", wrapped.replace("\n", ""))
        electric = desktop.wrap_keep_words(
            desktop.MODE_HINTS["electric"],
            lambda value: len(value),
            16,
        )
        self.assertNotIn("效\n果", electric)
        self.assertIn("效果器分析", electric.replace("\n", ""))

    def test_mode_and_pdf_contract(self) -> None:
        import inspect

        self.assertEqual(set(desktop.MODE_LABELS), {"electric", "acoustic"})
        self.assertIn("电吉他", desktop.MODE_LABELS["electric"])
        self.assertIn("木吉他", desktop.MODE_LABELS["acoustic"])
        self.assertIn("效果器", desktop.MODE_HINTS["electric"])
        self.assertIn("和弦解读", desktop.MODE_HINTS["acoustic"])
        self.assertIn("效果器", desktop.MODE_FOCUS["electric"])
        self.assertIn("和弦", desktop.MODE_FOCUS["acoustic"])
        self.assertIn("重点", desktop.MODE_TAB_LABELS["electric"][1])
        self.assertIn("效果器分析", desktop.MODE_TAB_LABELS["electric"][1])
        self.assertIn("效果器分析", desktop.MODE_TAB_LABELS["acoustic"][1])
        self.assertIn("重点", desktop.MODE_TAB_LABELS["acoustic"][0])
        self.assertIn("效果器分析", desktop.MODE_BUTTON_TEXT["electric"])
        self.assertEqual(desktop.ACCENT, "#4eb6e8")
        self.assertEqual(desktop.MODE_ACCENT["electric"], "#4eb6e8")
        self.assertEqual(desktop.MODE_ACCENT["acoustic"], "#6fbf8d")
        self.assertEqual(desktop.MODE_CARD["electric"]["name"], "电吉他模式")
        self.assertEqual(desktop.MODE_CARD["acoustic"]["kicker"], "原声 · 和弦优先")
        self.assertIn("效果链", desktop.MODE_CARD["electric"]["focus"])
        source = inspect.getsource(desktop.DesktopApp)
        for token in (
            "def set_mode(",
            "def _sync_mode_from_instrument(",
            "def _apply_mode_ui(",
            "def _require_current_mode_result(",
            "def _resume_mode_analysis(",
            "_pending_mode_reanalyze",
            "另一种模式的旧结果已清除",
            "def export_tab_pdf(",
            "def export_effects_pdf(",
            "def _export_pdf(",
            "self.export_pdf_btn",
            "self.export_effects_pdf_btn",
            "backend.pdf_export",
            'self.mode_buttons',
            "MODE_CARD",
            "self.effects_grid",
            "columnconfigure(1, weight=1, uniform=\"effect\")",
            "def _style_mode_cards(",
            "def _draw_effect_meter(",
            "def _render_effect_chain(",
            "highlightthickness=1",
        ):
            self.assertIn(token, source, f"DesktopApp 缺少模式/PDF 契约：{token}")

    def test_effect_chain_items_and_layout_helpers(self) -> None:
        effects = {
            "available": True,
            "chain": [
                {"key": "noise_gate", "label": "噪声门", "enabled": False, "setting": "底噪低"},
                {"key": "drive", "label": "失真 / 过载", "enabled": True, "setting": "约 60/100"},
            ],
        }
        items = desktop.effect_chain_items(effects)
        self.assertEqual(len(items), 2)
        self.assertFalse(items[0]["enabled"])
        self.assertTrue(items[1]["enabled"])
        self.assertEqual(desktop.effect_chain_items(None), [])
        self.assertIn("● 失真 / 过载", desktop.effect_chain_text(effects))

    def test_ui_scale_env_override(self) -> None:
        previous = os.environ.get("GUITARTAB_UI_SCALE")
        os.environ["GUITARTAB_UI_SCALE"] = "1.5"
        try:
            # 覆盖值优先于系统 DPI，且不需要真实 Tk 根窗口。
            self.assertAlmostEqual(desktop._detect_ui_scale(None), 1.5)
        finally:
            if previous is None:
                os.environ.pop("GUITARTAB_UI_SCALE", None)
            else:
                os.environ["GUITARTAB_UI_SCALE"] = previous


class SampleHistoryTest(unittest.TestCase):
    """桌面版样本历史：最多 5 个、最新在前、去重、删除、缺失记录清理。"""

    def _write(self, folder: Path, name: str, payload: bytes) -> Path:
        path = folder / name
        path.write_bytes(payload)
        return path

    def test_remember_sample_keeps_five_newest(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sources = root / "sources"
            sources.mkdir()
            history = root / "history"
            for index in range(1, 7):
                path = self._write(sources, f"sample-{index}.wav", b"RIFF" + bytes([index]) * 16)
                entries = desktop.remember_sample(path, history)
            self.assertEqual(len(entries), 5)
            self.assertEqual(entries[0]["name"], "sample-6.wav")
            self.assertEqual([item["name"] for item in entries], [f"sample-{i}.wav" for i in range(6, 1, -1)])
            self.assertEqual(len([p for p in history.glob("*.wav")]), 5)
            self.assertTrue((history / "index.json").is_file())
            self.assertFalse((history / entries[-1]["stored"]).name.startswith("sample-1"))
            for entry in entries:
                self.assertTrue(desktop.history_entry_path(entry, history).is_file())

    def test_remember_sample_dedupes_name_and_size(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = self._write(root, "demo.wav", b"RIFF" + b"\x01" * 32)
            second_dir = root / "other"
            second_dir.mkdir()
            second = self._write(second_dir, "demo.wav", b"RIFF" + b"\x01" * 32)
            history = root / "history"
            desktop.remember_sample(first, history)
            entries = desktop.remember_sample(second, history)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["name"], "demo.wav")
            self.assertEqual(len(list(history.glob("*.wav"))), 1)

    def test_delete_sample_removes_file_and_record(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = self._write(root, "take.wav", b"RIFF" + b"\x02" * 24)
            history = root / "history"
            entries = desktop.remember_sample(path, history)
            stored = desktop.history_entry_path(entries[0], history)
            self.assertTrue(stored.is_file())
            remaining = desktop.delete_sample(entries[0]["id"], history)
            self.assertEqual(remaining, [])
            self.assertFalse(stored.exists())
            self.assertEqual(desktop.load_history(history), [])

    def test_load_history_drops_missing_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = self._write(root, "keep.wav", b"RIFF" + b"\x03" * 20)
            second = self._write(root, "gone.wav", b"RIFF" + b"\x04" * 20)
            history = root / "history"
            desktop.remember_sample(first, history)
            entries = desktop.remember_sample(second, history)
            gone = next(entry for entry in entries if entry["name"] == "gone.wav")
            desktop.history_entry_path(gone, history).unlink()
            loaded = desktop.load_history(history)
            self.assertEqual([entry["name"] for entry in loaded], ["keep.wav"])
            self.assertEqual(desktop.load_history(history), loaded)

    def test_missing_source_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            history = Path(temp) / "history"
            entries = desktop.remember_sample(Path(temp) / "missing.wav", history)
            self.assertEqual(entries, [])
            self.assertFalse(history.exists())


class PlaybackAndDropHelpersTest(unittest.TestCase):
    def test_find_active_position(self) -> None:
        positions = [
            {"start": 0.0, "duration": 0.2, "string": 1, "fret": 0},
            {"start": 0.3, "duration": 0.2, "string": 2, "fret": 0},
        ]
        self.assertEqual(desktop.find_active_position(positions, 0.05), 0)
        self.assertEqual(desktop.find_active_position(positions, 0.25), -1)
        self.assertEqual(desktop.find_active_position(positions, 0.35), 1)
        self.assertEqual(desktop.find_active_position([], 0.1), -1)

    def test_tab_highlight_span_matches_ascii_cell(self) -> None:
        from backend.tab import to_tab

        notes = [{"start": 0.0, "duration": 0.4, "midi": 64, "velocity": 90, "confidence": 0.9}]
        tab = to_tab(notes, tuning="standard", capo=0, quantize=16, bpm=120.0)
        position = tab["positions"][0]
        span = desktop.tab_highlight_span(tab, position)
        self.assertIsNotNone(span)
        line, start, end = span
        self.assertEqual(line, position["string"] - 1)
        cell = tab["ascii"][line][start:end]
        self.assertTrue(cell.startswith(str(position["fret"])))

    def test_parse_drop_payload_and_first_supported_audio(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            wav = Path(temp) / "riff clip.wav"
            wav.write_bytes(b"RIFF" + b"\x00" * 12)
            other = Path(temp) / "note.txt"
            other.write_text("x", encoding="utf-8")
            uri = wav.resolve().as_uri()
            paths = desktop.parse_drop_payload(f"# comment\n{uri}\n")
            self.assertEqual(desktop.first_supported_audio(paths), wav.resolve())
            self.assertIsNone(desktop.first_supported_audio([other]))
            braced = desktop.parse_drop_payload("{" + str(wav) + "}")
            self.assertEqual(braced[0], wav)

    def test_export_result_payload_sets_ok(self) -> None:
        payload = desktop.export_result_payload({"meta": {"filename": "a.wav"}, "notes": []})
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["meta"]["filename"], "a.wav")

    def test_playback_slice_and_wav_roundtrip(self) -> None:
        import numpy as np
        import wave

        samples = np.linspace(-0.5, 0.5, 22050, dtype=np.float64)
        begin, end = desktop.playback_slice_bounds(samples.size, 22050, 0.25)
        self.assertEqual(begin, 5512)
        self.assertEqual(end, 22050)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "slice.wav"
            desktop.write_playback_wav(path, samples, 22050, 0.25)
            with wave.open(str(path), "rb") as handle:
                self.assertEqual(handle.getnchannels(), 1)
                self.assertEqual(handle.getframerate(), 22050)
                self.assertEqual(handle.getnframes(), 22050 - 5512)

    def test_desktop_source_wires_playback_drop_and_json(self) -> None:
        import inspect

        source = inspect.getsource(desktop.DesktopApp)
        for token in (
            "def seek_playback(",
            "def _on_waveform_click(",
            "def export_json(",
            "def _enable_drag_drop(",
            "导出 JSON",
            "底噪抑制",
        ):
            self.assertIn(token, source, token)
        self.assertIn("enable_file_drop", inspect.getsource(desktop))

    def test_windows_file_drop_declares_native_signatures(self) -> None:
        """64 位 Windows 未声明 argtypes 会把 HWND/函数指针截断为 32 位。"""
        import inspect

        source = inspect.getsource(desktop._enable_windows_file_drop)
        for token in (
            "CallWindowProcW.argtypes",
            "CallWindowProcW.restype",
            "DragQueryFileW.argtypes",
            "DragQueryFileW.restype",
            "DragFinish.argtypes",
            "DragAcceptFiles.argtypes",
            "ctypes.cast(new_proc, ctypes.c_void_p)",
        ):
            self.assertIn(token, source, token)


class SingleInstanceAndStabilityTest(unittest.TestCase):
    """桌面版单实例锁、线程安全回调队列与 Windows 重绘加固契约。"""

    def tearDown(self) -> None:
        desktop._release_single_instance()

    def test_allow_multiple_flag(self) -> None:
        parser = desktop.build_parser()
        self.assertFalse(parser.parse_args([]).allow_multiple)
        self.assertTrue(parser.parse_args(["--allow-multiple"]).allow_multiple)
        self.assertFalse(parser.parse_args(["--screenshot", "x.png"]).allow_multiple)

    def test_single_instance_lock_blocks_second_and_releases(self) -> None:
        name = f"Local\\GuitarTabStudioTest-{os.getpid()}-{uuid.uuid4().hex[:10]}"
        desktop._release_single_instance()
        self.assertTrue(desktop._acquire_single_instance(name))
        try:
            # 第二实例必须拿不到锁（Windows 命名互斥体已存在）。
            self.assertFalse(desktop._acquire_single_instance(name))
        finally:
            desktop._release_single_instance()
        # 释放后应可再次启动。
        self.assertTrue(desktop._acquire_single_instance(name))
        desktop._release_single_instance()

    def test_ui_callback_queue_preserves_order_and_survives_errors(self) -> None:
        callbacks = desktop.UiCallbackQueue()
        seen: list[int] = []

        def boom() -> None:
            raise RuntimeError("boom")

        callbacks.post(lambda: seen.append(1))
        callbacks.post(boom)
        callbacks.post(lambda: seen.append(3))
        with mock.patch("desktop.traceback.print_exc"):
            failed = callbacks.drain()
        self.assertEqual(seen, [1, 3])
        self.assertEqual(failed, 1)
        self.assertEqual(callbacks.drain(), 0)

    def test_ui_callback_queue_accepts_worker_thread_posts(self) -> None:
        callbacks = desktop.UiCallbackQueue()
        seen: list[int] = []
        done = threading.Event()

        def producer() -> None:
            for index in range(60):
                callbacks.post(lambda value=index: seen.append(value))
            done.set()

        thread = threading.Thread(target=producer)
        thread.start()
        self.assertTrue(done.wait(3.0))
        thread.join(3.0)
        callbacks.drain()
        self.assertEqual(seen, list(range(60)))

    def test_desktop_source_has_single_instance_and_repaint_guards(self) -> None:
        import inspect

        source = inspect.getsource(desktop)
        for token in (
            "SINGLE_INSTANCE_NAME",
            "CreateMutexW",
            "ERROR_ALREADY_EXISTS",
            "def _focus_existing_window",
            "EnumWindows.argtypes",
            "def _force_windows_repaint",
            "RedrawWindow.argtypes",
            "RedrawWindow.restype",
            "RDW_ALLCHILDREN",
            "RDW_UPDATENOW",
            "class UiCallbackQueue",
            "def _post_ui",
            "def _drain_ui_queue",
            "def _schedule_native_repaint",
            "def _repaint_watchdog",
            "--allow-multiple",
        ):
            self.assertIn(token, source, token)
        worker_source = inspect.getsource(desktop.DesktopApp._load_waveform_async) + inspect.getsource(
            desktop.DesktopApp.start_analysis
        )
        # 工作线程禁止直接调用 Tk（root.after），只能通过主线程队列投递。
        self.assertNotIn("self.root.after", worker_source)
        self.assertIn("self._post_ui(", worker_source)
        main_source = inspect.getsource(desktop.main)
        self.assertIn("_acquire_single_instance", main_source)
        self.assertIn("_release_single_instance", main_source)
        self.assertIn("allow_multiple", main_source)
        # 最小化/遮挡恢复后以及模式切换/渲染后要触发强制重绘。
        app_source = inspect.getsource(desktop.DesktopApp)
        for token in ("<Map>", "<Visibility>", "<FocusIn>", "<Configure>", "_schedule_native_repaint("):
            self.assertIn(token, app_source, token)

    @unittest.skipUnless(sys.platform.startswith("win"), "Windows 原生重绘接口")
    def test_force_repaint_requires_native_signatures(self) -> None:
        import inspect

        source = inspect.getsource(desktop._force_windows_repaint)
        for token in (
            "GetAncestor.argtypes",
            "GetAncestor.restype",
            "RedrawWindow.argtypes",
            "RedrawWindow.restype",
            "RDW_INVALIDATE",
            "RDW_ERASE",
            "RDW_ALLCHILDREN",
            "RDW_UPDATENOW",
        ):
            self.assertIn(token, source, token)

    def test_desktop_recording_wiring_and_thread_safety(self) -> None:
        import inspect

        source = inspect.getsource(desktop.DesktopApp)
        for token in (
            "def toggle_recording(",
            "def start_recording(",
            "def stop_recording(",
            "def cancel_recording(",
            "def _on_record_auto_stop(",
            "def _on_record_error(",
            "self.record_btn",
            "self.record_panel",
            "self.record_level_canvas",
            "recording_support(",
            "create_recorder(",
        ):
            self.assertIn(token, source, token)
        callback_source = inspect.getsource(desktop.DesktopApp._on_record_auto_stop) + inspect.getsource(
            desktop.DesktopApp._on_record_error
        )
        self.assertNotIn("self.root.after", callback_source)
        self.assertIn("self._post_ui(", callback_source)

    def test_note_rows_with_techniques_and_summary_line(self) -> None:
        base = _fixture()
        self.assertEqual(desktop.technique_events(base), [])
        self.assertEqual(desktop.note_rows(base)[0][4], "1 弦 0 品")
        self.assertEqual(desktop.technique_summary_line(None), "")

        enriched = _fixture()
        tech = {
            "available": True,
            "summary": "主把位 5–8 品；检出技巧：上滑音 1。",
            "events": [
                {
                    "index": 0,
                    "midi": 64,
                    "string": 1,
                    "fret": 0,
                    "finger": 0,
                    "finger_label": "空弦",
                    "hand_span": [5, 8],
                    "shift": False,
                    "techniques": [],
                },
                {
                    "index": 1,
                    "midi": 59,
                    "string": 2,
                    "fret": 5,
                    "finger": 1,
                    "finger_label": "食指",
                    "hand_span": [5, 8],
                    "shift": True,
                    "techniques": [
                        {"type": "slide_up", "symbol": "/", "label": "上滑音", "reason": "连续上滑"}
                    ],
                },
            ],
        }
        enriched["analysis"]["techniques"] = tech
        rows = desktop.note_rows(enriched)
        self.assertEqual(rows[0][4], "1 弦 0 品 · 空弦")
        self.assertEqual(rows[1][4], "2 弦 5 品 · 1指 · / 上滑音")
        self.assertEqual(desktop.technique_summary_line(tech), "主把位 5–8 品；检出技巧：上滑音 1。")
        active_line = desktop.technique_summary_line(tech, active_index=1)
        self.assertIn("#2 B3", active_line)
        self.assertIn("2弦5品", active_line)
        self.assertIn("1指（食指）", active_line)
        self.assertIn("换把", active_line)
        self.assertIn("/ 上滑音（连续上滑）", active_line)


if __name__ == "__main__":
    unittest.main()
