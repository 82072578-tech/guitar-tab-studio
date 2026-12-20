# -*- coding: utf-8 -*-
"""GuitarTab Studio PDF 导出（纯标准库 + 内嵌字体）。

对外接口：

- :func:`build_pdf`：``kind`` 为 ``"tab"``（六线 TAB 谱）或 ``"effects"``（效果器分析），
  返回完整 PDF 字节；
- :func:`default_pdf_filename`：基于结果 ``meta.filename`` 的默认文件名；
- :func:`export_pdf` / :func:`export_pdf_b64`：供 HTTP 与 Pyodide 离线入口调用。

实现要点：

- 不依赖第三方 PDF 库，也不依赖系统字体：字体数据在 ``backend/pdf_font.py`` 中以
  zlib + base64 内嵌（Noto Sans SC 子集，SIL OFL 1.1），PDF 中以 Type0/CIDFontType2 +
  Identity-H 内嵌为 ``FontFile2``，因此桌面、HTTP 服务、Pyodide 离线端渲染一致；
- 中文使用 Identity-H 十六进制字符串，并写入 ``ToUnicode`` CMap，复制/搜索文本正常；
- A4 纵向、自动分页、页脚页码；TAB 以矢量六线谱排版（品位数字居中、拍点与小节线）；
- ``generated_at`` 可注入固定时间，便于测试生成逐字节一致的结果。
"""

from __future__ import annotations

import base64
import json
import re
import struct
import zlib
from datetime import datetime
from pathlib import Path
from typing import Any

__all__ = [
    "PDF_KINDS",
    "build_pdf",
    "default_pdf_filename",
    "export_pdf",
    "export_pdf_b64",
]

PDF_KINDS = ("tab", "effects")

# ---------------------------------------------------------------------------
# 颜色 / 页面几何
# ---------------------------------------------------------------------------

_INK = (0.11, 0.15, 0.20)
_MUTED = (0.40, 0.46, 0.54)
_FAINT = (0.62, 0.67, 0.73)
_ACCENT = (0.04, 0.44, 0.67)
_ACCENT_SOFT = (0.91, 0.96, 0.99)
_LINE = (0.80, 0.84, 0.88)
_GRID = (0.68, 0.73, 0.79)
_ZEBRA = (0.965, 0.975, 0.985)
_NAVY = (0.09, 0.17, 0.26)
_WHITE = (1.0, 1.0, 1.0)

_PAGE_W = 595.28
_PAGE_H = 841.89
_MARGIN_X = 42.0
_MARGIN_TOP = 42.0
_MARGIN_BOTTOM = 50.0
_CONTENT_W = _PAGE_W - 2 * _MARGIN_X

#: PDF 标准字体的字体名（仅用于设置内嵌字体对象名）。
_FONT_RESOURCE = "NotoSansSC-Regular"

#: PDF 内嵌字体不支持/不常用的字符 → 近似 ASCII（避免出现缺字方框）。
_PDF_REPLACEMENTS = {
    "≈": "~",
    "≥": ">=",
    "≤": "<=",
    "⚠": "!",
    "✓": "v",
    "✔": "v",
    "✗": "x",
    "✘": "x",
    "•": "·",
    "…": "...",
    "–": "-",
    "—": "-",
    "→": "->",
    "←": "<-",
    "×": "x",
    "÷": "/",
    "⇪": "^",
    "▶": ">",
    "❚": "|",
    "｜": "|",
    "\u3000": " ",
}


# ---------------------------------------------------------------------------
# TrueType 解析（只读 cmap / hmtx / head / hhea 等必需表）
# ---------------------------------------------------------------------------


def _u16(data: bytes, offset: int) -> int:
    return struct.unpack_from(">H", data, offset)[0]


def _s16(data: bytes, offset: int) -> int:
    return struct.unpack_from(">h", data, offset)[0]


def _u32(data: bytes, offset: int) -> int:
    return struct.unpack_from(">I", data, offset)[0]


class _TrueTypeFont:
    """极小 TrueType 读取器：只解析 PDF 排版需要的字形度量。"""

    def __init__(self, data: bytes) -> None:
        if len(data) < 12 or data[:4] not in (b"\x00\x01\x00\x00", b"OTTO"):
            raise ValueError("内嵌字体不是合法的 TrueType 数据")
        if data[:4] != b"\x00\x01\x00\x00":
            raise ValueError("内嵌字体必须为 TrueType（glyf）轮廓")
        self.data = data
        tables: dict[str, tuple[int, int]] = {}
        num_tables = _u16(data, 4)
        for index in range(num_tables):
            record = 12 + index * 16
            tag = data[record : record + 4].decode("latin-1")
            offset = _u32(data, record + 8)
            length = _u32(data, record + 12)
            tables[tag] = (offset, length)
        for required in ("head", "hhea", "hmtx", "maxp", "cmap"):
            if required not in tables:
                raise ValueError(f"内嵌字体缺少 {required} 表")
        head_off = tables["head"][0]
        self.units_per_em = _u16(data, head_off + 18)
        self.bbox = struct.unpack_from(">hhhh", data, head_off + 36)
        hhea_off = tables["hhea"][0]
        self.ascent = _s16(data, hhea_off + 4)
        self.descent = _s16(data, hhea_off + 6)
        self.num_hmetrics = _u16(data, hhea_off + 34)
        self.num_glyphs = _u16(data, tables["maxp"][0] + 4)
        self.advances = self._read_advances(tables["hmtx"][0])
        self.cmap = self._read_cmap(tables["cmap"][0])
        self._missing = self._pick_missing_gid()

    def _read_advances(self, offset: int) -> list[int]:
        advances: list[int] = []
        last = 0
        for glyph in range(self.num_glyphs):
            if glyph < self.num_hmetrics:
                last = _u16(self.data, offset + glyph * 4)
            advances.append(last)
        return advances

    def _read_cmap(self, offset: int) -> dict[int, int]:
        count = _u16(self.data, offset + 2)
        best: dict[int, int] = {}
        best_score = -1
        for index in range(count):
            record = offset + 4 + index * 8
            platform = _u16(self.data, record)
            encoding = _u16(self.data, record + 2)
            sub_offset = offset + _u32(self.data, record + 4)
            fmt = _u16(self.data, sub_offset)
            mapping: dict[int, int] = {}
            if fmt == 4:
                mapping = self._cmap_format4(sub_offset)
            elif fmt == 12:
                mapping = self._cmap_format12(sub_offset)
            else:
                continue
            score = 10 if fmt == 12 else 5
            if platform == 3 and encoding in (1, 10):
                score += 5
            if platform == 0:
                score += 2
            if score > best_score and mapping:
                best, best_score = mapping, score
        if not best:
            raise ValueError("内嵌字体没有可用的 Unicode cmap")
        return best

    def _cmap_format4(self, offset: int) -> dict[int, int]:
        seg_count_x2 = _u16(self.data, offset + 6)
        seg_count = seg_count_x2 // 2
        end_off = offset + 14
        start_off = end_off + seg_count_x2 + 2
        delta_off = start_off + seg_count_x2
        range_off = delta_off + seg_count_x2
        glyph_off = range_off + seg_count_x2
        mapping: dict[int, int] = {}
        for seg in range(seg_count):
            end_code = _u16(self.data, end_off + seg * 2)
            start_code = _u16(self.data, start_off + seg * 2)
            delta = _s16(self.data, delta_off + seg * 2)
            range_offset = _u16(self.data, range_off + seg * 2)
            if start_code == 0xFFFF and end_code == 0xFFFF:
                continue
            for code in range(start_code, end_code + 1):
                if range_offset == 0:
                    glyph = (code + delta) & 0xFFFF
                else:
                    at = range_off + seg * 2 + range_offset + (code - start_code) * 2
                    if at + 2 > len(self.data):
                        continue
                    glyph = _u16(self.data, at)
                    if glyph:
                        glyph = (glyph + delta) & 0xFFFF
                if glyph:
                    mapping[code] = glyph
        return mapping

    def _cmap_format12(self, offset: int) -> dict[int, int]:
        groups = _u32(self.data, offset + 12)
        mapping: dict[int, int] = {}
        for index in range(groups):
            at = offset + 16 + index * 12
            start = _u32(self.data, at)
            end = _u32(self.data, at + 4)
            start_glyph = _u32(self.data, at + 8)
            for code in range(start, end + 1):
                mapping[code] = start_glyph + (code - start)
        return mapping

    def _pick_missing_gid(self) -> int:
        return self.cmap.get(ord("?"), 0)

    def glyph_for(self, char: str) -> tuple[int, int]:
        """返回 ``(gid, unicode)``；字体不含的字符回退到 ``?``。"""

        code = ord(char)
        gid = self.cmap.get(code)
        if gid:
            return gid, code
        fallback = self._missing
        return fallback, ord("?")

    def char_width(self, char: str, size: float) -> float:
        gid, _ = self.glyph_for(char)
        advance = self.advances[gid] if gid < len(self.advances) else self.units_per_em
        return advance * size / float(self.units_per_em or 1000)

    def text_width(self, text: str, size: float) -> float:
        return sum(self.char_width(ch, size) for ch in text)

    def fit(self, text: str, size: float, max_width: float) -> str:
        text = prose(text)
        if self.text_width(text, size) <= max_width:
            return text
        ellipsis = "..."
        if self.text_width(ellipsis, size) > max_width:
            return ""
        out: list[str] = []
        width = 0.0
        for ch in text:
            w = self.char_width(ch, size)
            if width + w + self.text_width(ellipsis, size) > max_width:
                break
            out.append(ch)
            width += w
        return "".join(out) + ellipsis


_font: _TrueTypeFont | None = None
_font_lock = __import__("threading").Lock()


def _get_font() -> _TrueTypeFont:
    global _font
    if _font is None:
        with _font_lock:
            if _font is None:
                from .pdf_font import font_bytes

                _font = _TrueTypeFont(font_bytes())
    return _font


def prose(text: Any) -> str:
    """把任意文本清洗为 PDF 字体可渲染的字符串（替换缺字/折叠空白）。"""

    value = "" if text is None else str(text)
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    for ch in value:
        if ch == "\n":
            out.append(" ")
            continue
        if ch in "\t\f\v":
            out.append(" ")
            continue
        if ord(ch) < 0x20:
            continue
        if ch in _PDF_REPLACEMENTS:
            out.append(_PDF_REPLACEMENTS[ch])
            continue
        gem = _get_font().cmap.get(ord(ch))
        if gem:
            out.append(ch)
        elif ch.isascii():
            out.append(ch)
        else:
            out.append("?")
    return "".join(out)


# ---------------------------------------------------------------------------
# PDF 文档构建
# ---------------------------------------------------------------------------


def _pdf_string(value: str) -> str:
    """PDF 文本串（ASCII 字面量转义）。"""

    return "(" + value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")"


def _pdf_utf16_hex(value: str) -> str:
    data = b"\xfe\xff" + value.encode("utf-16-be")
    return "<" + data.hex().upper() + ">"


def _pdf_date(value: datetime) -> str:
    offset = value.utcoffset()
    minutes = int(offset.total_seconds() // 60) if offset is not None else 0
    sign = "+" if minutes >= 0 else "-"
    minutes = abs(minutes)
    zone = f"{sign}{minutes // 60:02d}'{minutes % 60:02d}'"
    return value.strftime("D:%Y%m%d%H%M%S") + zone


class _PdfDocument:
    def __init__(self, title: str, generated_at: datetime) -> None:
        self.font = _get_font()
        self.title = title
        self.generated_at = generated_at
        self.pages: list[list[str]] = []
        self.used: dict[int, int] = {}
        self.ops: list[str] = []
        self.y = _PAGE_H - _MARGIN_TOP
        self.new_page()

    # -- 页面/坐标 ---------------------------------------------------------

    def new_page(self) -> None:
        self.ops = []
        self.pages.append(self.ops)
        self.y = _PAGE_H - _MARGIN_TOP

    def ensure(self, height: float) -> None:
        if self.y - height < _MARGIN_BOTTOM:
            self.new_page()

    def _rect(self, x: float, y: float, w: float, h: float, fill: tuple | None = None) -> None:
        if fill is None:
            self.ops.append(
                "%.2f %.2f %.2f RG %.2f %.2f %.2f %.2f %.2f re S" % (*_LINE, x, y, w, h)
            )
        else:
            self.ops.append("%.3f %.3f %.3f rg %.2f %.2f %.2f %.2f re f" % (*fill, x, y, w, h))

    def _line(self, x1: float, y1: float, x2: float, y2: float, color: tuple, width: float = 0.6) -> None:
        self.ops.append(
            "%.3f %.3f %.3f RG %.2f w %.2f %.2f m %.2f %.2f l S" % (*color, width, x1, y1, x2, y2)
        )

    # -- 文本 --------------------------------------------------------------

    def text(self, x: float, y: float, value: Any, size: float = 9.5, color: tuple = _INK) -> float:
        text = prose(value)
        if not text:
            return 0.0
        chunks: list[str] = []
        for ch in text:
            gid, code = self.font.glyph_for(ch)
            self.used.setdefault(gid, code)
            chunks.append("%04X" % gid)
        self.ops.append(
            "BT /F1 %.2f Tf %.3f %.3f %.3f rg 1 0 0 1 %.2f %.2f Tm <%s> Tj ET"
            % (size, *color, x, y, "".join(chunks))
        )
        return self.font.text_width(text, size)

    def text_right(self, right: float, y: float, value: Any, size: float = 9.0, color: tuple = _MUTED) -> None:
        text = self.font.fit(value, size, _CONTENT_W)
        self.text(right - self.font.text_width(text, size), y, text, size, color)

    def text_center(self, center: float, y: float, value: Any, size: float = 9.5, color: tuple = _INK) -> None:
        text = prose(value)
        self.text(center - self.font.text_width(text, size) / 2.0, y, text, size, color)

    def wrap(self, value: Any, size: float, width: float) -> list[str]:
        text = prose(value)
        if not text:
            return []
        lines: list[str] = []
        current = ""
        current_w = 0.0
        for ch in text:
            if ch == "\n":
                lines.append(current)
                current, current_w = "", 0.0
                continue
            w = self.font.char_width(ch, size)
            if current and current_w + w > width:
                # 行首避头标点：允许标点悬挂到上一行末尾，避免行首出现孤立标点。
                if ch in "，。、；：！？）》」』%.,;:!?)":
                    current += ch
                    current_w += w
                    lines.append(current)
                    current, current_w = "", 0.0
                    continue
                lines.append(current)
                current, current_w = "", 0.0
            current += ch
            current_w += w
        if current:
            lines.append(current)
        return lines

    def paragraph(
        self,
        value: Any,
        size: float = 9.5,
        color: tuple = _INK,
        width: float = _CONTENT_W,
        x: float = _MARGIN_X,
        indent: float = 0.0,
        line_height: float | None = None,
        gap: float = 0.0,
    ) -> None:
        line_h = line_height or size * 1.62
        lines = self.wrap(value, size, width - indent)
        for index, line in enumerate(lines):
            self.ensure(line_h)
            if index > 0 or gap:
                self.y -= gap if index == 0 else 0.0
            self.text(x + indent, self.y - size, line, size, color)
            self.y -= line_h

    def callout(self, value: Any, fill: tuple = _ACCENT_SOFT, bar: tuple = _ACCENT, size: float = 9.5) -> None:
        """浅色底、左侧色条的提示块（自动分页会拆成多块）。"""

        line_h = size * 1.62
        lines = self.wrap(value, size, _CONTENT_W - 22)
        if not lines:
            return
        index = 0
        while index < len(lines):
            self.ensure(line_h + 10)
            capacity = max(1, int((self.y - _MARGIN_BOTTOM - 10) // line_h))
            chunk = lines[index : index + capacity]
            index += len(chunk)
            height = len(chunk) * line_h + 10
            self._rect(_MARGIN_X, self.y - height, _CONTENT_W, height, fill)
            self._rect(_MARGIN_X, self.y - height, 3, height, bar)
            for row, line in enumerate(chunk):
                self.text(_MARGIN_X + 12, self.y - 7 - size - row * line_h, line, size, _INK)
            self.y -= height + 8

    # -- 结构元素 ----------------------------------------------------------

    def header(self, title: str, subtitle: str, meta_right: str, mode_line: str) -> None:
        self.text(_MARGIN_X, self.y - 8, "GUITARTAB STUDIO", 8.2, _ACCENT)
        self.text_right(_PAGE_W - _MARGIN_X, self.y - 8, meta_right, 8.2, _MUTED)
        self.y -= 24
        self.text(_MARGIN_X, self.y - 24, title, 23, _NAVY)
        self.y -= 34
        fitted = self.font.fit(subtitle, 11, _CONTENT_W)
        self.text(_MARGIN_X, self.y - 11, fitted, 11, _MUTED)
        self.y -= 20
        self._line(_MARGIN_X, self.y, _PAGE_W - _MARGIN_X, self.y, _LINE, 0.8)
        self.y -= 7
        self.text(_MARGIN_X, self.y - 9, mode_line, 9.2, _ACCENT)
        self.y -= 22

    def section_title(self, text: str, note: str = "") -> None:
        self.ensure(30)
        self.y -= 4
        self.text(_MARGIN_X, self.y - 11.5, text, 12.5, _NAVY)
        self._line(_MARGIN_X, self.y - 17, _MARGIN_X + 34, self.y - 17, _ACCENT, 2.0)
        if note:
            self.text_right(_PAGE_W - _MARGIN_X, self.y - 11.5, note, 8.2, _MUTED)
        self.y -= 27

    def meta_grid(self, items: list[tuple[str, str]], columns: int = 2) -> None:
        gap = 16.0
        cell_w = (_CONTENT_W - gap * (columns - 1)) / columns
        label_w = 52.0
        row_h = 21.0
        for start in range(0, len(items), columns):
            self.ensure(row_h)
            row = items[start : start + columns]
            for col, (label, value) in enumerate(row):
                x = _MARGIN_X + col * (cell_w + gap)
                self.text(x, self.y - 9, label, 8.2, _FAINT)
                fitted = self.font.fit(value, 9.4, cell_w - label_w)
                self.text(x + label_w, self.y - 9.2, fitted, 9.4, _INK)
            self.y -= row_h

    def table(
        self,
        headers: list[str],
        rows: list[list[Any]],
        widths: list[float],
        font_size: float = 9.0,
        aligns: list[str] | None = None,
        empty_text: str = "（无数据）",
    ) -> None:
        if sum(widths) > _CONTENT_W:
            scale = _CONTENT_W / sum(widths)
            widths = [w * scale for w in widths]
        aligns = aligns or ["left"] * len(headers)
        pad_x, pad_y = 4.0, 4.0
        line_h = font_size * 1.5

        def row_height(cells: list[str]) -> float:
            count = 1
            for cell, width in zip(cells, widths):
                count = max(count, len(self.wrap(cell, font_size, width - pad_x * 2)))
            return count * line_h + pad_y * 2

        def draw_row(cells: list[str], y_top: float, height: float, fill: tuple | None, text_color: tuple) -> None:
            if fill is not None:
                self._rect(_MARGIN_X, y_top - height, sum(widths), height, fill)
            x = _MARGIN_X
            for col, (cell, width, align) in enumerate(zip(cells, widths, aligns)):
                lines = self.wrap(cell, font_size, width - pad_x * 2)
                for row_index, line in enumerate(lines):
                    y = y_top - pad_y - font_size - row_index * line_h
                    if align == "center":
                        x_text = x + (width - self.font.text_width(line, font_size)) / 2.0
                    elif align == "right":
                        x_text = x + width - pad_x - self.font.text_width(line, font_size)
                    else:
                        x_text = x + pad_x
                    self.text(x_text, y, line, font_size, text_color)
                # 列分隔线（浅色）
                if col < len(widths) - 1:
                    self._line(x + width, y_top, x + width, y_top - height, _LINE, 0.35)
                x += width
            self._line(_MARGIN_X, y_top - height, _MARGIN_X + sum(widths), y_top - height, _LINE, 0.4)

        def draw_header() -> None:
            cells = [prose(item) for item in headers]
            height = row_height(cells)
            self.ensure(height + 2)
            draw_row(cells, self.y, height, _NAVY, _WHITE)
            self.y -= height

        if not rows:
            self.paragraph(empty_text, size=9.2, color=_MUTED)
            return
        self.ensure(row_height([prose(item) for item in headers]) + 2)
        draw_header()
        for index, row in enumerate(rows):
            cells = [prose(item) for item in row]
            height = row_height(cells)
            if self.y - height < _MARGIN_BOTTOM:
                self.new_page()
                draw_header()
            draw_row(cells, self.y, height, _ZEBRA if index % 2 else _WHITE, _INK)
            self.y -= height
        self.y -= 6

    def bullets(self, items: list[Any]) -> None:
        line_h = 9.2 * 1.62
        for item in items:
            lines = self.wrap(item, 9.2, _CONTENT_W - 14)
            for index, line in enumerate(lines):
                self.ensure(line_h)
                if index == 0:
                    self.text(_MARGIN_X, self.y - 9.2, "·", 9.2, _ACCENT)
                self.text(_MARGIN_X + 12, self.y - 9.2, line, 9.2, _MUTED)
                self.y -= line_h
            self.y -= 1.5

    def new_page_section(self, text: str) -> None:
        self.new_page()
        self.section_title(text)

    # -- 输出 --------------------------------------------------------------

    def _text_op(self, x: float, y: float, value: str, size: float, color: tuple) -> str:
        chunks: list[str] = []
        for ch in prose(value):
            gid, code = self.font.glyph_for(ch)
            self.used.setdefault(gid, code)
            chunks.append("%04X" % gid)
        return "BT /F1 %.2f Tf %.3f %.3f %.3f rg 1 0 0 1 %.2f %.2f Tm <%s> Tj ET" % (
            size,
            *color,
            x,
            y,
            "".join(chunks),
        )

    def _add_footers(self) -> None:
        total = len(self.pages)
        for index, ops in enumerate(self.pages):
            ops.append("0.800 0.840 0.880 RG 0.6 w 42.00 34.00 m 553.28 34.00 l S")
            ops.append(self._text_op(_MARGIN_X, 22, "GuitarTab Studio · " + self.title, 8.0, _MUTED))
            page_label = f"第 {index + 1} 页 / 共 {total} 页"
            width = self.font.text_width(page_label, 8.0)
            ops.append(self._text_op(_PAGE_W - _MARGIN_X - width, 22, page_label, 8.0, _MUTED))

    def to_bytes(self) -> bytes:
        self._add_footers()
        font = self.font
        objects: list[bytes] = [b""]

        def add(body: bytes) -> int:
            objects.append(body)
            return len(objects) - 1

        def stream(entries: str, data: bytes) -> bytes:
            return (
                ("<< %s /Length %d >>\nstream\n" % (entries, len(data))).encode("ascii")
                + data
                + b"\nendstream"
            )

        # 预留固定对象编号：1 Catalog / 2 Pages / 3 Type0 / 4 CIDFont /
        # 5 FontDescriptor / 6 FontFile2 / 7 ToUnicode / 8 Info，之后是页面与内容流。
        catalog_id, pages_id = 1, 2
        type0_id, cid_id, descriptor_id = 3, 4, 5
        fontfile_id, tounicode_id, info_id = 6, 7, 8
        objects.extend([b""] * 8)
        page_ids: list[int] = []
        content_ids: list[int] = []
        for ops in self.pages:
            content = zlib.compress("\n".join(ops).encode("ascii", "replace"), 6)
            content_id = len(objects)
            objects.append(stream("/Filter /FlateDecode", content))
            page_id = len(objects)
            objects.append(
                (
                    "<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.2f %.2f] "
                    "/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>"
                    % (pages_id, _PAGE_W, _PAGE_H, type0_id, content_id)
                ).encode("ascii")
            )
            content_ids.append(content_id)
            page_ids.append(page_id)

        # 宽度数组 /W：按连续 gid 分组，仅嵌入实际用到的字形（默认宽度 DW=1000）。
        gids = sorted(gid for gid in self.used if 0 <= gid < font.num_glyphs)
        width_parts: list[str] = []
        index = 0
        upem = float(font.units_per_em or 1000)
        while index < len(gids):
            start = gids[index]
            run = [start]
            index += 1
            while index < len(gids) and gids[index] == run[-1] + 1:
                run.append(gids[index])
                index += 1
            widths = " ".join(str(int(round(font.advances[gid] * 1000.0 / upem))) for gid in run)
            width_parts.append("%d [%s]" % (start, widths))
        widths_array = "[" + " ".join(width_parts) + "]"

        # ToUnicode CMap（每个 beginbfchar 块最多 100 条）。
        entries = [
            "<%04X> <%s>" % (gid, chr(code).encode("utf-16-be").hex().upper())
            for gid, code in sorted(self.used.items())
            if gid > 0 and 0 <= code <= 0x10FFFF
        ]
        cmap_lines = [
            "/CIDInit /ProcSet findresource begin",
            "12 dict begin",
            "begincmap",
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
            "/CMapName /Adobe-Identity-UCS def",
            "/CMapType 2 def",
            "1 begincodespacerange",
            "<0000> <FFFF>",
            "endcodespacerange",
        ]
        for start in range(0, len(entries), 100):
            chunk = entries[start : start + 100]
            cmap_lines.append("%d beginbfchar" % len(chunk))
            cmap_lines.extend(chunk)
            cmap_lines.append("endbfchar")
        cmap_lines += [
            "endcmap",
            "CMapName currentdict /CMap defineresource pop",
            "end",
            "end",
        ]
        cmap_stream = zlib.compress(("\n".join(cmap_lines) + "\n").encode("ascii"), 6)
        font_data = zlib.compress(font.data, 9)
        date = _pdf_date(self.generated_at)
        x0, y0, x1, y1 = font.bbox
        scale = 1000.0 / upem
        bbox = " ".join("%d" % int(round(v * scale)) for v in (x0, y0, x1, y1))
        ascent = int(round(font.ascent * scale))
        descent = int(round(font.descent * scale))

        objects[catalog_id] = (
            "<< /Type /Catalog /Pages %d 0 R /Lang (zh-CN) "
            "/ViewerPreferences << /DisplayDocTitle true >> >>" % pages_id
        ).encode("ascii")
        objects[pages_id] = (
            "<< /Type /Pages /Kids [%s] /Count %d >>"
            % (" ".join("%d 0 R" % pid for pid in page_ids), len(page_ids))
        ).encode("ascii")
        objects[type0_id] = (
            "<< /Type /Font /Subtype /Type0 /BaseFont /%s /Encoding /Identity-H "
            "/DescendantFonts [%d 0 R] /ToUnicode %d 0 R >>" % (_FONT_RESOURCE, cid_id, tounicode_id)
        ).encode("ascii")
        objects[cid_id] = (
            "<< /Type /Font /Subtype /CIDFontType2 /BaseFont /%s "
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
            "/FontDescriptor %d 0 R /DW 1000 /W %s /CIDToGIDMap /Identity >>"
            % (_FONT_RESOURCE, descriptor_id, widths_array)
        ).encode("ascii")
        objects[descriptor_id] = (
            "<< /Type /FontDescriptor /FontName /%s /Flags 4 /FontBBox [%s] "
            "/ItalicAngle 0 /Ascent %d /Descent %d /CapHeight 700 /StemV 80 /FontFile2 %d 0 R >>"
            % (_FONT_RESOURCE, bbox, ascent, descent, fontfile_id)
        ).encode("ascii")
        objects[fontfile_id] = stream(
            "/Filter /FlateDecode /Length1 %d" % len(font.data), font_data
        )
        objects[tounicode_id] = stream("/Filter /FlateDecode", cmap_stream)
        objects[info_id] = (
            "<< /Title %s /Author %s /Subject %s /Creator %s /Producer %s "
            "/CreationDate (%s) /ModDate (%s) >>"
            % (
                _pdf_utf16_hex(self.title + " · GuitarTab Studio"),
                _pdf_utf16_hex("GuitarTab Studio"),
                _pdf_utf16_hex(self.title),
                _pdf_string("GuitarTab Studio"),
                _pdf_string("GuitarTab Studio PDF (stdlib + embedded Noto Sans SC)"),
                date,
                date,
            )
        ).encode("ascii")

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets: list[int] = [0]
        for object_id in range(1, len(objects)):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % object_id
            out += objects[object_id]
            out += b"\nendobj\n"
        xref_offset = len(out)
        out += b"xref\n0 %d\n" % len(objects)
        out += b"0000000000 65535 f \n"
        for offset in offsets[1:]:
            out += b"%010d 00000 n \n" % offset
        out += (
            b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objects), catalog_id, info_id, xref_offset)
        )
        return bytes(out)


# ---------------------------------------------------------------------------
# 内容构建
# ---------------------------------------------------------------------------


def _mode_key(result: dict) -> str:
    meta = result.get("meta") if isinstance(result, dict) else None
    value = str((meta or {}).get("instrument") or "electric").strip().lower()
    return "acoustic" if value == "acoustic" else "electric"


def _mode_label(result: dict) -> str:
    if _mode_key(result) == "acoustic":
        return "当前模式：木吉他"
    return "当前模式：电吉他"


def _meta(result: dict) -> dict:
    value = result.get("meta") if isinstance(result, dict) else None
    return value if isinstance(value, dict) else {}


def _format_number(value: Any, digits: int = 2) -> str:
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def _format_int(value: Any) -> str:
    try:
        return str(int(value))
    except (TypeError, ValueError):
        return "—"


def _filename(result: dict) -> str:
    meta = _meta(result)
    name = str(meta.get("filename") or "未命名音频")
    return Path(name.replace("\\", "/")).name or "未命名音频"


def _common_meta_rows(result: dict) -> list[tuple[str, str]]:
    meta = _meta(result)
    tab = result.get("tab") if isinstance(result, dict) else None
    tab = tab if isinstance(tab, dict) else {}
    measures = tab.get("measures") if isinstance(tab.get("measures"), list) else []
    engine = meta.get("engine") if isinstance(meta.get("engine"), dict) else {}
    engine_name = str(engine.get("name") or "numpy")
    engine_version = str(engine.get("version") or "") if engine.get("version") else ""
    engine_text = (engine_name + (" " + engine_version if engine_version else "")).strip()
    instrument = meta.get("instrument_label") or ("木吉他" if _mode_key(result) == "acoustic" else "电吉他")
    tempo_source = "手动" if str(meta.get("tempo_source")) == "user" else "自动"
    quantize = meta.get("quantize")
    quantize_text = f"1/{int(quantize)}" if isinstance(quantize, (int, float)) and quantize else "不量化"
    return [
        ("源文件", _filename(result)),
        ("演奏模式", _mode_label(result)),
        ("乐器", str(instrument)),
        ("调弦", str(meta.get("tuning_label") or meta.get("tuning") or "—")),
        ("变调夹", f"{_format_int(meta.get('capo', 0))} 品"),
        ("量化", quantize_text),
        ("速度", f"{_format_number(meta.get('tempo_bpm', 0), 1)} BPM（{tempo_source}）"),
        ("时长", f"{_format_number(meta.get('duration', 0), 2)} s"),
        ("音符", f"{_format_int(meta.get('note_count', 0))} 个"),
        ("小节", f"{len(measures)} 个"),
        ("引擎", engine_text or "numpy"),
        ("导出时间", _format_datetime(result)),
    ]


def _format_datetime(result: dict) -> str:
    # 结果里不存导出时间；实际的导出时间由文档头右侧与 Info 给出，这里仅作占位。
    # 调用方在 _build_* 中用文档时间覆盖。
    return "—"


def _chords_data(result: dict) -> dict:
    analysis = result.get("analysis") if isinstance(result, dict) else None
    chords = (analysis or {}).get("chords") if isinstance(analysis, dict) else None
    return chords if isinstance(chords, dict) else {}


def _effects_data(result: dict) -> dict:
    analysis = result.get("analysis") if isinstance(result, dict) else None
    effects = (analysis or {}).get("effects") if isinstance(analysis, dict) else None
    return effects if isinstance(effects, dict) else {}


def _tuning_names(meta: dict, tab: dict) -> list[str]:
    tuning = str(tab.get("tuning") or meta.get("tuning") or "standard")
    try:
        from .tab import TUNINGS

        names = TUNINGS.get(tuning, {}).get("names")
        if names:
            return list(names)
    except Exception:  # pragma: no cover - 后端常量不可用时退回标准调弦
        pass
    return ["e", "B", "G", "D", "A", "E"]


def _chords_for_measure(chords: dict, measure: dict) -> list[str]:
    segments = chords.get("segments") if isinstance(chords.get("segments"), list) else []
    try:
        start = float(measure.get("start", 0.0))
        end = float(measure.get("end", start))
    except (TypeError, ValueError):
        return []
    if end <= start:
        return []
    names: list[str] = []
    for segment in segments:
        if not isinstance(segment, dict):
            continue
        try:
            seg_start = float(segment.get("start", 0.0))
            seg_end = float(segment.get("end", seg_start))
        except (TypeError, ValueError):
            continue
        if seg_end <= start or seg_start >= end:
            continue
        name = str(segment.get("name") or "").strip()
        if name and (not names or names[-1] != name):
            names.append(name)
    return names


def _build_tab_document(doc: _PdfDocument, result: dict) -> None:
    meta = _meta(result)
    tab = result.get("tab") if isinstance(result, dict) else None
    tab = tab if isinstance(tab, dict) else {}
    chords = _chords_data(result)
    generated = doc.generated_at.strftime("%Y-%m-%d %H:%M")
    doc.header(
        "六线 TAB 谱",
        _filename(result),
        "导出时间 " + generated,
        _mode_label(result) + " · 启发式转写结果，可导出 PDF 归档或打印",
    )

    items = _common_meta_rows(result)
    items[-1] = ("导出时间", generated)
    doc.section_title("曲目信息")
    doc.meta_grid(items, columns=2)

    if _mode_key(result) == "acoustic":
        doc.section_title("和弦解读", note="木吉他模式重点")
        key = chords.get("key") if isinstance(chords.get("key"), dict) else {}
        progression = chords.get("progression") if isinstance(chords.get("progression"), list) else []
        if chords.get("available") and (key or progression):
            key_line = "调性：" + str(key.get("name") or "—")
            if key.get("confidence") is not None:
                key_line += "（置信 " + str(int(round(float(key.get("confidence") or 0) * 100))) + "%）"
            if chords.get("confidence") is not None:
                key_line += "　和弦置信 " + str(int(round(float(chords.get("confidence") or 0) * 100))) + "%"
            if progression:
                key_line += "　和弦进行：" + " → ".join(str(item) for item in progression)
            doc.callout(key_line)
            segments = chords.get("segments") if isinstance(chords.get("segments"), list) else []
            rows = []
            for segment in segments[:80]:
                if not isinstance(segment, dict):
                    continue
                try:
                    seg_start = float(segment.get("start", 0.0))
                    seg_end = float(segment.get("end", seg_start))
                except (TypeError, ValueError):
                    continue
                rows.append(
                    [
                        f"{seg_start:.2f} – {seg_end:.2f} s",
                        str(segment.get("name") or "—"),
                        f"{int(round(float(segment.get('confidence') or 0) * 100))}%",
                    ]
                )
            if rows:
                doc.table(["时间段", "和弦", "置信度"], rows, [210, 140, _CONTENT_W - 350], 8.8)
            for warning in chords.get("warnings") if isinstance(chords.get("warnings"), list) else []:
                doc.paragraph("注意：" + str(warning), size=8.6, color=_MUTED)
        else:
            doc.paragraph("未检测到可用和弦信息；六线 TAB 仍可在下文中查看。", size=9.2, color=_MUTED)

    doc.section_title("六线 TAB", note="数字为品位 · 0 为空弦")
    positions = tab.get("positions") if isinstance(tab.get("positions"), list) else []
    measures = tab.get("measures") if isinstance(tab.get("measures"), list) else []
    names = _tuning_names(meta, tab)
    doc.paragraph(
        "调弦：" + str(meta.get("tuning_label") or meta.get("tuning") or "—")
        + "（高音到低音 " + " ".join(names) + "） · 变调夹 "
        + _format_int(meta.get("capo", 0)) + " 品 · 浅竖线为拍点，深竖线为小节线。",
        size=8.8,
        color=_MUTED,
    )
    if not measures or not positions:
        doc.callout("未检测到音符，TAB 为空谱。可调整参数（调弦/变调夹/量化/BPM）后重新分析。")
    else:
        doc.y -= 4
        x_left = _MARGIN_X
        x_right = _PAGE_W - _MARGIN_X
        label_w = 24.0
        usable = (x_right - x_left) - label_w - 8.0
        line_gap = 10.6
        grid_height = line_gap * 5
        measure_height = grid_height + 48
        for measure_index, measure in enumerate(measures):
            if not isinstance(measure, dict):
                continue
            if doc.y - measure_height < _MARGIN_BOTTOM + 4:
                doc.new_page()
                doc.section_title("六线 TAB（续）", note="数字为品位 · 0 为空弦")
            doc.ensure(measure_height)
            top = doc.y
            try:
                start = float(measure.get("start", 0.0))
                end = float(measure.get("end", start))
            except (TypeError, ValueError):
                start, end = 0.0, 0.0
            index = measure.get("index", measure_index)
            doc.text(x_left, top - 10, f"小节 {index}", 10.2, _INK)
            doc.text(x_left + 58, top - 10, f"{start:.2f} – {end:.2f} s", 8.2, _MUTED)
            chord_names = _chords_for_measure(chords, measure)
            if chord_names:
                doc.text_right(x_right, top - 10, "和弦 " + " / ".join(chord_names[:8]), 8.2, _ACCENT)
            grid_top = top - 24
            # 浅色底 + 六线 + 拍点
            doc._rect(x_left, grid_top - grid_height - 11, x_right - x_left, grid_height + 22, (0.985, 0.988, 0.992))
            for string_index, name in enumerate(names[:6]):
                y = grid_top - string_index * line_gap
                doc.text(x_left + 4, y - 3.0, name, 7.4, _MUTED)
                doc._line(x_left + label_w, y, x_right, y, _GRID, 0.55)
            for beat in range(1, 4):
                x = x_left + label_w + usable * beat / 4.0
                doc._line(x, grid_top, x, grid_top - grid_height, _LINE, 0.35)
            doc._line(x_left + label_w, grid_top, x_left + label_w, grid_top - grid_height, _NAVY, 0.9)
            doc._line(x_right, grid_top, x_right, grid_top - grid_height, _NAVY, 0.9)
            span = max(0.001, end - start)
            for note in measure.get("notes") if isinstance(measure.get("notes"), list) else []:
                if not isinstance(note, dict):
                    continue
                try:
                    string_no = int(note.get("string"))
                    fret = int(note.get("fret"))
                    note_start = float(note.get("start", start))
                except (TypeError, ValueError):
                    continue
                if not 1 <= string_no <= 6 or not 0 <= fret <= 24:
                    continue
                ratio = max(0.0, min(1.0, (note_start - start) / span))
                x = x_left + label_w + 6.0 + ratio * (usable - 12.0)
                y = grid_top - (string_no - 1) * line_gap
                fret_text = str(fret)
                box_w = max(10.0, doc.font.text_width(fret_text, 8.6) + 5.0)
                doc._rect(x - box_w / 2.0, y - 5.0, box_w, 10.0, (0.985, 0.988, 0.992))
                doc.text_center(x, y - 3.1, fret_text, 8.6, _NAVY)
            doc.y = grid_top - grid_height - 20
        meta_warnings = meta.get("warnings") if isinstance(meta.get("warnings"), list) else []
        if meta_warnings:
            doc.y -= 2
            doc.section_title("分析提示")
            doc.bullets(meta_warnings)


def _build_features_rows(effects: dict) -> list[list[str]]:
    features = effects.get("features") if isinstance(effects.get("features"), dict) else {}
    rows: list[list[str]] = []

    def add(label: str, value: Any) -> None:
        rows.append([label, str(value)])

    if "peak" in features:
        add("峰值 Peak", _format_number(features.get("peak"), 3))
    if "rms" in features:
        add("均方根 RMS", _format_number(features.get("rms"), 3))
    if "crest_db" in features:
        add("波峰因数", _format_number(features.get("crest_db"), 2) + " dB")
    if "clip_ratio" in features:
        add("削波样本比例", _format_number(float(features.get("clip_ratio") or 0) * 100.0, 2) + "%")
    eq = features.get("eq_percent") if isinstance(features.get("eq_percent"), dict) else None
    if eq:
        add(
            "频段能量占比",
            "低 " + str(eq.get("low", "—")) + "% · 中 " + str(eq.get("mid", "—"))
            + "% · 高 " + str(eq.get("high", "—")) + "%",
        )
    if "reverb_ratio" in features:
        value = float(features.get("reverb_ratio") or 0) * 100.0
        add("混响能量占比", _format_number(value, 1) + "%")
    if features.get("reverb_decay_s") is not None:
        add("混响衰减 RT60", _format_number(features.get("reverb_decay_s"), 2) + " s")
    if features.get("delay_s") is not None:
        add("候选延迟周期", _format_number(float(features.get("delay_s") or 0) * 1000.0, 0) + " ms")
    if features.get("delay_corr") is not None:
        add("延迟自相关", _format_number(features.get("delay_corr"), 2))
    if "delay_ambiguous" in features:
        add("延迟是否与节拍歧义", "是" if features.get("delay_ambiguous") else "否")
    if "dynamic_range_db" in features:
        add("动态范围 p90/p10", _format_number(features.get("dynamic_range_db"), 2) + " dB")
    if "compression_score" in features:
        add("压缩评分", _format_number(features.get("compression_score"), 2))
    if "noise_floor_dbfs" in features:
        add("底噪 p2", _format_number(features.get("noise_floor_dbfs"), 1) + " dBFS")
    return rows


def _build_effects_document(doc: _PdfDocument, result: dict) -> None:
    effects = _effects_data(result)
    generated = doc.generated_at.strftime("%Y-%m-%d %H:%M")
    doc.header(
        "效果器分析",
        _filename(result),
        "导出时间 " + generated,
        _mode_label(result) + " · 单声道音频特征启发式分析，不是真实硬件参数",
    )
    items = _common_meta_rows(result)
    items[-1] = ("导出时间", generated)
    doc.section_title("音频与导出信息")
    doc.meta_grid(items, columns=2)

    acoustic = _mode_key(result) == "acoustic"
    if acoustic:
        doc.callout("当前模式：木吉他。效果器分析仅作辅助参考；请优先查看参数与和弦解读。")
    else:
        doc.callout("当前模式：电吉他。效果器分析为当前模式的重点结果。")
    if not effects or not effects.get("available"):
        doc.section_title("效果器分析")
        reason = str((effects or {}).get("summary") or "").strip()
        doc.callout(reason or "未得到可用的效果器分析结果（音频过短、过轻，或结果不包含 effects）。")
        return

    doc.section_title("分析摘要")
    confidence = effects.get("confidence")
    if confidence:
        doc.paragraph("置信度：" + str(confidence), size=9.4, color=_ACCENT)
    summary = effects.get("summary")
    if summary:
        doc.callout(str(summary))

    chain = effects.get("chain") if isinstance(effects.get("chain"), list) else []
    chain_rows: list[list[str]] = []
    for index, item in enumerate(chain):
        if not isinstance(item, dict):
            continue
        chain_rows.append(
            [
                str(index + 1),
                str(item.get("label") or item.get("key") or "—"),
                "启用" if item.get("enabled") else "未启用",
                str(item.get("setting") or "—"),
            ]
        )
    doc.section_title("建议效果链", note="按信号流顺序；未启用项为当前分析结果")
    doc.table(
        ["序号", "效果器", "状态", "参数 / 说明"],
        chain_rows,
        [44, 130, 58, _CONTENT_W - 232],
        font_size=9.0,
        aligns=["center", "left", "center", "left"],
        empty_text="无效果链信息。",
    )

    parameters = effects.get("parameters") if isinstance(effects.get("parameters"), list) else []
    param_rows: list[list[str]] = []
    for parameter in parameters:
        if not isinstance(parameter, dict):
            continue
        details = parameter.get("details") if isinstance(parameter.get("details"), list) else []
        detail_text = "；".join(
            str(item.get("label")) + " " + str(item.get("value"))
            for item in details
            if isinstance(item, dict)
        )
        value_text = str(parameter.get("value_text") or "—")
        if parameter.get("percent") is not None:
            value_text += "（" + str(parameter.get("percent")) + "/100）"
        level = str(parameter.get("level") or "—").strip() or "—"
        level = {"clean": "偏干净", "edge": "轻度过载", "crunch": "明显失真", "heavy": "重度失真"}.get(level, level)
        param_rows.append(
            [
                str(parameter.get("label") or parameter.get("key") or "—"),
                value_text,
                detail_text or "—",
                level,
            ]
        )
    doc.section_title("效果器分析", note="百分比为启发式分析结果")
    doc.table(
        ["效果器", "参数值", "分项依据", "状态"],
        param_rows,
        [78, 168, _CONTENT_W - 318, 72],
        font_size=8.6,
        empty_text="无效果器分析结果。",
    )

    feature_rows = _build_features_rows(effects)
    if feature_rows:
        doc.section_title("音频特征明细")
        doc.table(["特征", "数值"], feature_rows, [190, _CONTENT_W - 190], font_size=9.0)

    warnings = effects.get("warnings") if isinstance(effects.get("warnings"), list) else []
    doc.section_title("提示与限制")
    if warnings:
        doc.bullets(warnings)
    else:
        doc.bullets(["效果器分析基于单声道音频特征，不能还原真实硬件参数；仅供参考。"])


# ---------------------------------------------------------------------------
# 公共接口
# ---------------------------------------------------------------------------


def default_pdf_filename(kind: str, result: dict) -> str:
    """基于结果文件名生成默认导出名；过滤路径分隔符与控制字符。"""

    if kind not in PDF_KINDS:
        raise ValueError("PDF 类型必须为 tab/effects")
    meta = _meta(result)
    raw = str(meta.get("filename") or "guitartab")
    name = raw.replace("\\", "/").rsplit("/", 1)[-1]
    stem = Path(name).stem if "." in name else name
    stem = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', "_", stem).strip(" .") or "guitartab"
    if len(stem) > 80:
        stem = stem[:80]
    return stem + ("_effects.pdf" if kind == "effects" else "_tab.pdf")


def build_pdf(kind: str, result: dict, generated_at: datetime | None = None) -> bytes:
    """生成 PDF 字节。

    :param kind: ``"tab"`` 或 ``"effects"``；
    :param result: ``transcribe`` 结果字典（至少包含 ``meta``）；
    :param generated_at: 可注入的导出时间（默认本地当前时间）。
    """

    if kind not in PDF_KINDS:
        raise ValueError("PDF 类型必须为 tab/effects")
    if not isinstance(result, dict):
        raise ValueError("结果必须为对象")
    when = generated_at or datetime.now().astimezone()
    if when.tzinfo is None:
        when = when.astimezone()
    title = "六线 TAB 谱" if kind == "tab" else "效果器分析"
    doc = _PdfDocument(title, when)
    if kind == "tab":
        _build_tab_document(doc, result)
    else:
        _build_effects_document(doc, result)
    return doc.to_bytes()


def export_pdf(kind: str, result: dict, filename: str | None = None) -> tuple[str, bytes]:
    """生成 PDF 并返回 ``(filename, bytes)``；HTTP 与离线入口共用。"""

    pdf = build_pdf(kind, result)
    name = filename or default_pdf_filename(kind, result)
    name = Path(name.replace("\\", "/")).name
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return name, pdf


def export_pdf_b64(kind: str, result: dict, filename: str | None = None) -> dict:
    """离线入口用：返回 ``{"ok", "filename", "base64", "bytes"}``。"""

    name, pdf = export_pdf(kind, result, filename)
    return {
        "ok": True,
        "filename": name,
        "base64": base64.b64encode(pdf).decode("ascii"),
        "bytes": len(pdf),
    }


def _self_test() -> None:  # pragma: no cover - 手动验证入口
    sample = {
        "meta": {
            "filename": "demo_riff.wav",
            "duration": 8.0,
            "tempo_bpm": 120.0,
            "tuning": "standard",
            "tuning_label": "标准调弦",
            "capo": 0,
            "quantize": 16,
            "instrument": "electric",
            "instrument_label": "电吉他",
            "note_count": 2,
        },
        "tab": {
            "tuning": "standard",
            "positions": [{"string": 4, "fret": 2, "start": 0.1}],
            "measures": [
                {
                    "index": 1,
                    "start": 0.0,
                    "end": 2.0,
                    "notes": [{"string": 4, "fret": 2, "start": 0.1}],
                }
            ],
        },
        "analysis": {"chords": {}, "effects": {}},
    }
    data = build_pdf("tab", sample)
    print("tab pdf", len(data), data[:8], data[-6:])


if __name__ == "__main__":  # pragma: no cover
    _self_test()
