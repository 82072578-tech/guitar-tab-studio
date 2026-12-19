# -*- coding: utf-8 -*-
"""PDF 导出（纯标准库 + 内嵌中文字体）单元测试。"""

from __future__ import annotations

import base64
import re
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.pdf_export import (  # noqa: E402
    _mode_label,
    build_pdf,
    default_pdf_filename,
    export_pdf,
    export_pdf_b64,
)
from backend.transcribe import transcribe_file  # noqa: E402


class PdfExportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.demo = PROJECT_ROOT / "assets" / "demo_acoustic.wav"
        cls.result = transcribe_file(str(cls.demo), instrument="acoustic")
        cls.minimal = {
            "meta": {"filename": "空.wav", "duration": 0.5, "note_count": 0},
            "notes": [],
            "tab": {},
            "analysis": {},
        }

    def _assert_pdf(self, pdf: bytes) -> None:
        self.assertGreater(len(pdf), 100_000, "PDF 应内嵌中文字体")
        self.assertTrue(pdf.startswith(b"%PDF-1.4"))
        self.assertTrue(pdf.rstrip().endswith(b"%%EOF"))
        self.assertIn(b"/Type /Catalog", pdf)
        self.assertIn(b"/FontFile2", pdf, "必须嵌入 TrueType 字体")
        self.assertIn(b"/ToUnicode", pdf, "必须带 ToUnicode 以支持复制/检索中文")
        self.assertIn(b"/CIDFontType2", pdf)
        self.assertIn(b"/MediaBox [0 0 595.28 841.89]", pdf)
        self.assertNotIn(b"reportlab", pdf.lower())

    def test_tab_pdf(self) -> None:
        pdf = build_pdf("tab", self.result)
        self._assert_pdf(pdf)
        self.assertGreaterEqual(pdf.count(b"/Type /Page "), 2, "演示曲至少两页")
        self.assertIn(b"/Contents", pdf)
        self.assertIn(b"GuitarTab", pdf)  # 页眉 ASCII

    def test_effects_pdf(self) -> None:
        pdf = build_pdf("effects", self.result)
        self._assert_pdf(pdf)
        self.assertGreaterEqual(pdf.count(b"/Type /Page "), 1)
        self.assertNotEqual(pdf, build_pdf("tab", self.result))

    def test_minimal_result_does_not_crash(self) -> None:
        for kind in ("tab", "effects"):
            with self.subTest(kind=kind):
                self._assert_pdf(build_pdf(kind, self.minimal))

    def test_default_filenames(self) -> None:
        result = {"meta": {"filename": "C:\\music/带 空格 的曲子?.wav"}}
        self.assertEqual(default_pdf_filename("tab", result), "带 空格 的曲子__tab.pdf")
        self.assertEqual(default_pdf_filename("effects", result), "带 空格 的曲子__effects.pdf")
        self.assertEqual(default_pdf_filename("tab", {"meta": {}}), "guitartab_tab.pdf")
        self.assertEqual(
            default_pdf_filename("tab", {"meta": {"filename": "../../etc/passwd"}}),
            "passwd_tab.pdf",
        )
        with self.assertRaises(ValueError):
            default_pdf_filename("midi", result)

    def test_export_pdf_returns_sanitized_name(self) -> None:
        name, pdf = export_pdf("tab", self.result, "../../自定义 名称")
        self.assertEqual(name, "自定义 名称.pdf")
        self._assert_pdf(pdf)
        name, pdf = export_pdf("effects", self.result)
        self.assertEqual(name, "demo_acoustic_effects.pdf")

    def test_export_pdf_b64(self) -> None:
        payload = export_pdf_b64("effects", self.result)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["filename"], "demo_acoustic_effects.pdf")
        raw = base64.b64decode(payload["base64"])
        self.assertEqual(len(raw), payload["bytes"])
        self._assert_pdf(raw)

    def test_invalid_kind_rejected(self) -> None:
        for kind in ("midi", "", None):
            with self.subTest(kind=kind):
                with self.assertRaises(ValueError):
                    build_pdf(kind, self.result)  # type: ignore[arg-type]

    def test_result_must_be_mapping(self) -> None:
        with self.assertRaises(ValueError):
            build_pdf("tab", [])  # type: ignore[arg-type]

    def test_pdf_uses_pdf_kind_names(self) -> None:
        source = (PROJECT_ROOT / "backend" / "pdf_export.py").read_text(encoding="utf-8")
        self.assertRegex(source, r'PDF_KINDS\s*=\s*\("tab",\s*"effects"\)')
        self.assertIn("效果器分析", source)
        self.assertNotIn("效果器参数表", source)
        self.assertIn('["效果器", "参数值", "分项依据", "状态"]', source)

    def test_pdf_mode_label_marks_acoustic_or_electric(self) -> None:
        self.assertEqual(_mode_label(self.result), "当前模式：木吉他")
        electric = {"meta": {"instrument": "electric", "instrument_label": "电吉他"}}
        self.assertEqual(_mode_label(electric), "当前模式：电吉他")
        self.assertEqual(_mode_label({"meta": {}}), "当前模式：电吉他")
        source = (PROJECT_ROOT / "backend" / "pdf_export.py").read_text(encoding="utf-8")
        self.assertIn("当前模式：木吉他", source)
        self.assertIn("当前模式：电吉他", source)


if __name__ == "__main__":
    unittest.main()
