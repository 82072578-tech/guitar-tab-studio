# -*- coding: utf-8 -*-
"""GuitarTab Studio 桌面版（Tkinter，独立于浏览器）。

设计目标（用户 2026-12-12 需求）：

- **独立于浏览器**：不启动 HTTP 服务，直接调用 ``backend`` 管线；单个原生窗口；
- **音符常态折叠**：「音符」列表默认只显示前 ``PREVIEW_NOTES`` 行（常态折叠一部分），
  点「展开全部」后只把更多行装进**同高**的列表里（内部滚动），窗口与布局不会被拉长；
- **界面简洁**：左侧固定为「音频 / 参数 / 摘要 / 波形」，右侧为
  「TAB / 音符 / 和弦·效果器·指板」三块，信息分层、无多余装饰。

启动：``guitar-tab\\start-desktop.cmd``（或 ``guitar-tab\\py.cmd desktop.py``）。
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
import wave
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont
from urllib.parse import unquote, urlparse

from backend.audio_io import AudioDecodeError, SUPPORTED_EXTS, load_audio
from backend.constants import DEFAULT_INSTRUMENT, INSTRUMENTS
from backend.mic_record import RecorderError, create_recorder, recording_support
from backend.tab import CELL_WIDTH, DEFAULT_QUANTIZE, MAX_FRET, QUANTIZE_CHOICES, TUNINGS
from backend.transcribe import transcribe_file

# ---------------------------------------------------------------------------
# 常量 / 主题
# ---------------------------------------------------------------------------

APP_TITLE = "GuitarTab Studio · 桌面版"
APP_VERSION = "1.0.0-desktop"
PROJECT_ROOT = Path(__file__).resolve().parent
PREVIEW_NOTES = 5          # 音符列表默认只显示前 5 行（“常态折叠一部分”）
MAX_FILE_BYTES = 64 * 1024 * 1024
HISTORY_LIMIT = 5          # 最近选择的音频样本最多保存 5 个

BG = "#0b1016"
PANEL = "#141b24"
CARD = "#1a232e"
BORDER = "#2a3848"
BORDER_SOFT = "#223140"
INSET = "#0e141c"
TEXT = "#e8eef5"
MUTED = "#93a3b5"
ACCENT = "#4eb6e8"
ACCENT_SOFT = "#3ecf96"
WARN = "#ffb45c"
MONO = "#dbeafe"
PANEL_DARK = "#0e141c"
ACOUSTIC_BG = "#0c110e"
METER_TRACK = "#223146"
METER_TRACK_ACOUSTIC = "#24342b"

FONT = "Microsoft YaHei UI"
MONO_FONT = "Consolas"

_UI_FONT_CANDIDATES = (
    "Microsoft YaHei UI",
    "Microsoft YaHei",
    "Segoe UI",
    "Noto Sans CJK SC",
    "PingFang SC",
    "Arial",
)
_MONO_FONT_CANDIDATES = (
    "Consolas",
    "Cascadia Mono",
    "Cascadia Code",
    "DejaVu Sans Mono",
    "Courier New",
    "monospace",
)


def _pick_font_family(root: tk.Misc, candidates: tuple[str, ...]) -> str:
    """选择本机可用的字体族，找不到时退回 Tk 默认字体族。"""
    try:
        families = set(tkfont.families(root))
    except tk.TclError:
        families = set()
    for name in candidates:
        if name in families:
            return name
    try:
        return tkfont.nametofont("TkDefaultFont").actual("family")
    except tk.TclError:
        return "TkDefaultFont"

NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")

TUNING_ITEMS = [(spec["label"], key) for key, spec in TUNINGS.items()]
INSTRUMENT_ITEMS = [(label, key) for key, label in INSTRUMENTS.items()]
MODE_LABELS = {"electric": "电吉他模式", "acoustic": "木吉他模式"}
MODE_HINTS = {
    "electric": "电吉他模式 · 效果器分析优先：分析后自动切到「效果器分析」标签页；TAB、和弦与指板仍可查看。",
    "acoustic": "木吉他模式 · 参数与和弦解读优先：分析后自动切到「和弦解读」标签页；效果器分析仅作辅助参考。",
}
MODE_FOCUS = {
    "electric": "当前可做：查看失真/音色/延迟与建议效果链，导出效果器分析 PDF。",
    "acoustic": "当前可做：查看调弦、变调夹、和弦进行与指法；效果器分析只作音色参考。",
}
KEEP_WORDS = (
    "「效果器分析」",
    "「和弦解读」",
    "效果器分析",
    "和弦解读",
    "建议效果链",
    "电吉他模式",
    "木吉他模式",
    "自动检测",
    "标签页",
    "效果器",
    "和弦",
    "解读",
    "建议",
    "效果链",
    "调弦",
    "变调夹",
    "指法",
    "指板",
    "底噪抑制",
    "音色",
    "参考",
    "失真",
    "延迟",
    "混响",
    "木吉他",
    "电吉他",
    "模式",
    "参数",
    "优先",
    "进行",
    "查看",
    "辅助",
    "分析",
)


def tokenize_keep_words(text: str) -> list[str]:
    """把中文说明拆成不可从中间断开的词，其余按单字保留。"""

    source = str(text or "")
    words = tuple(sorted(KEEP_WORDS, key=len, reverse=True))
    tokens: list[str] = []
    index = 0
    while index < len(source):
        matched = next((word for word in words if source.startswith(word, index)), "")
        if matched:
            tokens.append(matched)
            index += len(matched)
        else:
            tokens.append(source[index])
            index += 1
    return tokens


def wrap_keep_words(text: str, measure, wraplength: int) -> str:
    """按像素宽度换行，但不把 KEEP_WORDS 中的词拆到两行。"""

    limit = max(1, int(wraplength))
    lines: list[str] = []
    current = ""
    for token in tokenize_keep_words(text):
        candidate = current + token
        if current and measure(candidate) > limit:
            lines.append(current)
            current = token
        else:
            current = candidate
    if current:
        lines.append(current)
    return "\n".join(lines)
MODE_TAB_LABELS = {
    "electric": ("和弦解读", "效果器分析 · 重点", "指板位置"),
    "acoustic": ("和弦解读 · 重点", "效果器分析 · 音色参考", "指板位置"),
}
MODE_CARD = {
    "electric": {
        "kicker": "电声 · 效果优先",
        "name": "电吉他模式",
        "focus": "失真、音色、延迟、效果链、六线 TAB",
    },
    "acoustic": {
        "kicker": "原声 · 和弦优先",
        "name": "木吉他模式",
        "focus": "调弦、变调夹、和弦进行、指法按法",
    },
}
MODE_BUTTON_TEXT = {
    "electric": "电吉他模式\n效果器分析优先",
    "acoustic": "木吉他模式\n和弦优先",
}
MODE_INK = {"electric": "#04141c", "acoustic": "#082015"}
EFFECT_LEVEL_LABELS = {
    "clean": "偏干净",
    "edge": "轻度过载",
    "crunch": "明显失真",
    "heavy": "重度失真",
}
EFFECT_PARAM_LABELS = {
    "drive": "失真 / 过载",
    "tone": "音色（高中低频）",
    "reverb": "混响",
    "delay": "延迟 / 回声",
    "compression": "压缩",
    "noise_gate": "噪声门",
}
MODE_ACCENT = {"electric": ACCENT, "acoustic": "#6fbf8d"}
QUANTIZE_ITEMS = [
    ("1/16（默认）", 16),
    ("1/8", 8),
    ("1/4", 4),
    ("1/32", 32),
    ("不吸附", 0),
]


# ---------------------------------------------------------------------------
# 纯函数辅助（不依赖 Tk，便于单元测试）
# ---------------------------------------------------------------------------


def midi_to_name(midi: int | None) -> str:
    """MIDI 音高 → 科学音名（C4 = 60）；非法值返回 ``—``。"""
    if midi is None:
        return "—"
    try:
        value = int(midi)
    except (TypeError, ValueError):
        return "—"
    return f"{NOTE_NAMES[value % 12]}{value // 12 - 1}"


def format_duration(seconds: float | None) -> str:
    """秒 → ``8.0 s`` / ``1:15.5``；非法值返回 ``—``。"""
    if seconds is None:
        return "—"
    try:
        value = float(seconds)
    except (TypeError, ValueError):
        return "—"
    if value < 0:
        return "—"
    if value < 60:
        return f"{value:.1f} s"
    minutes = int(value // 60)
    return f"{minutes}:{value - minutes * 60:04.1f}"


def format_file_size(size: int | None) -> str:
    if size is None:
        return "—"
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024.0
    return "—"


def parse_bpm(text: str | None) -> float | None:
    """BPM 输入解析：空串 = 自动；否则 30–300，非法抛 ``ValueError``。"""
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError("BPM 需为数字，或留空自动检测。") from exc
    if not 30.0 <= value <= 300.0:
        raise ValueError("BPM 需在 30–300 之间。")
    return value


def normalize_play_mode(value: object) -> str | None:
    """演奏模式：仅接受 electric / acoustic；非法返回 ``None``。"""

    text = str(value or "").strip().lower()
    if text in INSTRUMENTS:
        return text
    return None


def result_instrument(result: dict | None) -> str | None:
    """读取转写结果里的乐器模式；缺失或非法返回 ``None``。"""

    if not isinstance(result, dict):
        return None
    meta = result.get("meta") if isinstance(result.get("meta"), dict) else {}
    return normalize_play_mode(meta.get("instrument"))


def parse_capo(text: str | None) -> int:
    """变调夹显示文字 → 品数；非法抛 ``ValueError``。"""
    raw = (text or "").strip()
    if not raw:
        return 0
    try:
        value = int(raw.split()[0])
    except (ValueError, IndexError) as exc:
        raise ValueError("变调夹需为 0–12 的整数。") from exc
    if not 0 <= value <= 12:
        raise ValueError("变调夹需在 0–12 品之间。")
    return value


def resolve_demo_path(root: Path | None = None, instrument: str = DEFAULT_INSTRUMENT) -> Path | None:
    """示例音频路径（按乐器选择，canonical 优先，回退旧路径）；不存在返回 ``None``。"""
    base = Path(root) if root is not None else PROJECT_ROOT
    if instrument == "acoustic":
        candidates = (base / "assets" / "demo_acoustic.wav", base / "frontend" / "demo_acoustic.wav")
    else:
        candidates = (base / "assets" / "demo_riff.wav", base / "frontend" / "demo.wav")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


_TECH_COLORS: dict[str, str] = {
    "slide_up": "#ffb45c",
    "slide_down": "#ffb45c",
    "hammer_on": "#3dd6b5",
    "pull_off": "#3dd6b5",
    "bend": "#ff8577",
    "vibrato": "#b993ff",
    "palm_mute": "#9fb0c3",
}

_FINGER_SHORT: dict[int, str] = {
    0: "0空",
    1: "1食",
    2: "2中",
    3: "3无",
    4: "4小",
}


def technique_events(result: dict | None) -> list[dict]:
    """返回可用的细化指法事件列表；缺失或不可用时返回 ``[]``。"""
    if not isinstance(result, dict):
        return []
    tech = ((result.get("analysis") or {}).get("techniques")) or {}
    if not isinstance(tech, dict) or not tech.get("available"):
        return []
    events = tech.get("events")
    return [item for item in events if isinstance(item, dict)] if isinstance(events, list) else []


def technique_summary_line(techniques: dict | None, active_index: int = -1) -> str:
    """生成 TAB 顶部的技巧/指法摘要行（激活音符时显示单音详情）。"""
    if not isinstance(techniques, dict) or not techniques.get("available"):
        return ""
    events = techniques.get("events") or []
    if active_index >= 0 and isinstance(events, list):
        target = None
        for idx, item in enumerate(events):
            if not isinstance(item, dict):
                continue
            ev_idx = int(item.get("index", idx))
            if ev_idx == active_index:
                target = item
                break
        if target is not None:
            parts = [
                f"#{int(target.get('index', active_index)) + 1} {midi_to_name(target.get('midi'))}",
                f"{target.get('string', '—')}弦{target.get('fret', '—')}品",
            ]
            finger = target.get("finger")
            if isinstance(finger, int):
                if finger == 0:
                    parts.append("空弦")
                else:
                    fl = str(target.get("finger_label") or "").strip()
                    parts.append(f"{finger}指（{fl}）" if fl else f"{finger}指")
            hand_span = target.get("hand_span") or []
            if isinstance(hand_span, (list, tuple)) and len(hand_span) == 2:
                parts.append(f"把位 {hand_span[0]}–{hand_span[1]}品" + ("（换把）" if target.get("shift") else ""))
            techs = target.get("techniques") or []
            if isinstance(techs, list) and techs:
                first = techs[0] if isinstance(techs[0], dict) else {}
                sym = str(first.get("symbol") or "").strip()
                label = str(first.get("label") or "").strip()
                reason = str(first.get("reason") or "").strip()
                tag = f"{sym} {label}".strip()
                if reason:
                    tag = f"{tag}（{reason}）"
                if tag:
                    parts.append(tag)
            return " · ".join(parts)
    return str(techniques.get("summary") or "").strip()


def note_rows(result: dict | None, limit: int | None = None) -> list[tuple[str, ...]]:
    """把转写结果转成表格行：``(#, 音名, 开始, 时长, 弦/品, 力度)``。"""
    if not result:
        return []
    notes = result.get("notes") or []
    positions = (result.get("tab") or {}).get("positions") or []
    events = technique_events(result)
    event_map = {int(ev.get("index", idx)): ev for idx, ev in enumerate(events)}
    rows: list[tuple[str, ...]] = []
    for index, note in enumerate(notes):
        ev = event_map.get(index)
        position = positions[index] if index < len(positions) else None
        if ev is not None:
            string = ev.get("string")
            fret = ev.get("fret")
            parts = [f"{string} 弦 {fret} 品"]
            finger = ev.get("finger")
            if isinstance(finger, int):
                parts.append("空弦" if finger == 0 else f"{finger}指")
            techs = ev.get("techniques") or []
            if isinstance(techs, list) and techs and isinstance(techs[0], dict):
                sym = str(techs[0].get("symbol") or "").strip()
                label = str(techs[0].get("label") or "").strip()
                tag = f"{sym} {label}".strip()
                if tag:
                    parts.append(tag)
            fingering = " · ".join(parts)
        elif position:
            string = position.get("string")
            fret = position.get("fret")
            fingering = f"{string} 弦 {fret} 品"
        else:
            fingering = "—"
        rows.append(
            (
                str(index + 1),
                midi_to_name(note.get("midi")),
                f"{float(note.get('start', 0.0)):.2f}",
                f"{float(note.get('duration', 0.0)):.2f}",
                fingering,
                str(note.get("velocity", "—")),
            )
        )
        if limit is not None and len(rows) >= limit:
            break
    return rows


def chord_view(chords: dict | None) -> dict:
    """和弦分析结果 → 界面可直接使用的文本结构。"""
    empty = {"key_line": "调性：—", "progression": "—", "segment_rows": [], "palette_line": "按法：—"}
    if not chords or not chords.get("available"):
        return empty
    key = chords.get("key") or {}
    name = key.get("name") or "—"
    confidence = key.get("confidence")
    key_line = f"调性：{name}"
    if isinstance(confidence, (int, float)):
        key_line += f" · 置信 {round(confidence * 100)}%"
    chord_confidence = chords.get("confidence")
    if isinstance(chord_confidence, (int, float)):
        key_line += f" · 和弦置信 {round(chord_confidence * 100)}%"
    progression = " → ".join(chords.get("progression") or []) or "—"
    segment_rows: list[tuple[str, ...]] = []
    for segment in (chords.get("segments") or [])[:200]:
        confidence_value = segment.get("confidence")
        percent = f"{round(confidence_value * 100)}%" if isinstance(confidence_value, (int, float)) else "—"
        segment_rows.append(
            (
                f"{float(segment.get('start', 0.0)):.2f}–{float(segment.get('end', 0.0)):.2f} s",
                str(segment.get("name") or "N.C."),
                percent,
            )
        )
    palette_parts: list[str] = []
    for item in (chords.get("palette") or [])[:8]:
        frets = " ".join("x" if int(fret) < 0 else str(int(fret)) for fret in item.get("frets") or [])
        base = item.get("base_fret") or 0
        suffix = f"（{base} 品起）" if int(base) > 1 else ""
        palette_parts.append(f"{item.get('name', '?')} {frets or '—'}{suffix}")
    return {
        "key_line": key_line,
        "progression": progression,
        "segment_rows": segment_rows,
        "palette_line": "按法：" + (" ｜ ".join(palette_parts) if palette_parts else "—"),
    }


def effect_rows(effects: dict | None) -> list[dict]:
    """效果器结果 → 行列表 ``{label, value, percent, level, details}``。"""
    if not effects or not effects.get("available"):
        return []
    rows: list[dict] = []
    for entry in effects.get("parameters") or []:
        percent = entry.get("percent")
        details: list[dict[str, str]] = []
        for item in entry.get("details") or []:
            if not isinstance(item, dict):
                continue
            label = item.get("label")
            value = item.get("value")
            if label is None and value is None:
                continue
            details.append({"label": str(label or ""), "value": str(value if value is not None else "")})
        raw_level = str(entry.get("level") or "").strip()
        level = EFFECT_LEVEL_LABELS.get(raw_level, raw_level)
        key = str(entry.get("key") or "")
        rows.append(
            {
                "label": EFFECT_PARAM_LABELS.get(key) or str(entry.get("label") or key or "—"),
                "value": str(entry.get("value_text") or level or "—"),
                "level": level,
                "percent": percent if isinstance(percent, (int, float)) else None,
                "details": details,
            }
        )
    return rows


def effect_details_line(entry: dict | None) -> str:
    """单行展示一条参数的细项：``波峰因数 14.1 dB · 峰值平台样本 0.0%``。"""
    if not entry:
        return ""
    parts: list[str] = []
    for item in entry.get("details") or []:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") if item.get("value") is not None else "").strip()
        if label and value:
            parts.append(f"{label} {value}")
        elif label or value:
            parts.append(label or value)
    return " · ".join(parts)


def effect_chain_items(effects: dict | None) -> list[dict]:
    """建议效果链条目：``{label, setting, enabled}``，供桌面芯片与文本共用。"""
    if not effects:
        return []
    items: list[dict] = []
    for item in effects.get("chain") or []:
        if not isinstance(item, dict):
            continue
        items.append(
            {
                "label": str(item.get("label") or item.get("key") or "—"),
                "setting": str(item.get("setting") or ""),
                "enabled": bool(item.get("enabled")),
            }
        )
    return items


def effect_chain_text(effects: dict | None) -> str:
    """按信号流顺序的建议效果链，启用项用 ●、未启用项用 ○ 标记。"""
    parts: list[str] = []
    for item in effect_chain_items(effects):
        mark = "●" if item.get("enabled") else "○"
        setting = item.get("setting") or ""
        parts.append(f"{mark} {item['label']}" + (f"：{setting}" if setting else ""))
    return " → ".join(parts)


def effect_warnings_text(effects: dict | None) -> str:
    """效果器分析的上下文提示，逐行拼接。"""
    if not effects:
        return ""
    return "\n".join(f"提示：{item}" for item in effects.get("warnings") or [] if str(item).strip())


def _posix_audio_command(path: str) -> list[str] | None:
    """非 Windows 平台选择本机可用的试听命令（macOS: afplay；Linux: paplay/aplay/ffplay）。"""
    if sys.platform == "darwin":
        return ["afplay", path] if shutil.which("afplay") else None
    candidates = (
        ("paplay", [path]),
        ("aplay", ["-q", path]),
        ("ffplay", ["-nodisp", "-autoexit", "-loglevel", "quiet", path]),
    )
    for exe, args in candidates:
        if shutil.which(exe):
            return [exe, *args]
    return None


def fretboard_points(tab: dict | None) -> list[tuple[int, int]]:
    """TAB 位置 → ``(string 1..6, fret 0..24)`` 列表（用于指板绘制/测试）。"""
    if not tab:
        return []
    points: list[tuple[int, int]] = []
    for position in tab.get("positions") or []:
        try:
            string = int(position.get("string"))
            fret = int(position.get("fret"))
        except (TypeError, ValueError):
            continue
        if 1 <= string <= 6 and 0 <= fret <= MAX_FRET:
            points.append((string, fret))
    return points


def find_active_position(positions: list | None, seconds: float) -> int:
    """返回 ``seconds`` 时刻正在发声的位置下标；没有则 ``-1``。"""

    if not positions:
        return -1
    try:
        now = float(seconds)
    except (TypeError, ValueError):
        return -1
    best = -1
    for index, position in enumerate(positions):
        try:
            start = float(position.get("start", 0.0))
            duration = float(position.get("duration", 0.0))
        except (TypeError, ValueError, AttributeError):
            continue
        if start <= now + 1e-9:
            best = index
        else:
            break
    if best < 0:
        return -1
    position = positions[best]
    try:
        start = float(position.get("start", 0.0))
        duration = float(position.get("duration", 0.0))
    except (TypeError, ValueError, AttributeError):
        return -1
    if now > start + duration + 1e-9:
        return -1
    return best


def tab_highlight_span(tab: dict | None, position: dict | None) -> tuple[int, int, int] | None:
    """当前指法在 ASCII TAB 中的 ``(行 0..5, 起始列, 结束列)``。"""

    if not tab or not position:
        return None
    ascii_lines = tab.get("ascii") or []
    if len(ascii_lines) != 6:
        return None
    try:
        string = int(position.get("string"))
        start = float(position.get("start", 0.0))
        bpm = float(tab.get("bpm") or 0.0)
        quantize = int(tab.get("quantize") or 16)
    except (TypeError, ValueError):
        return None
    if not 1 <= string <= 6 or bpm <= 0:
        return None
    grid_q = quantize if quantize in (4, 8, 16, 32) else 16
    slot = (60.0 / bpm) * 4.0 / grid_q
    slots_per_measure = max(1, int(round(grid_q * 4 / 4.0)))
    column = int(start / slot + 0.5)
    if column < 0:
        column = 0
    measure = column // slots_per_measure
    cell = column % slots_per_measure
    line = ascii_lines[string - 1]
    prefix = line.find("|")
    if prefix < 0:
        return None
    measure_width = slots_per_measure * CELL_WIDTH
    col_start = prefix + 1 + measure * (measure_width + 1) + cell * CELL_WIDTH
    col_end = col_start + CELL_WIDTH
    if col_end > len(line):
        return None
    return string - 1, col_start, col_end


def parse_drop_payload(data: object) -> list[Path]:
    """解析拖放载荷：Windows 路径列表、URI 列表或 Tcl 列表。"""

    if data is None:
        return []
    if isinstance(data, (list, tuple)):
        raw_items = [str(item) for item in data]
    else:
        text = str(data).strip()
        if not text:
            return []
        raw_items = _split_drop_tokens(text)
    paths: list[Path] = []
    for item in raw_items:
        token = item.strip().strip('"')
        if not token or token.startswith("#"):
            continue
        if token.startswith("file:"):
            parsed = urlparse(token)
            path_text = unquote(parsed.path or "")
            if sys.platform.startswith("win") and path_text.startswith("/") and len(path_text) > 2 and path_text[2] == ":":
                path_text = path_text[1:]
            token = path_text
        paths.append(Path(token))
    return paths


def _split_drop_tokens(text: str) -> list[str]:
    """拆拖放字符串：保留 ``{带 空格 的路径}``、引号路径和 URI 行。"""

    items: list[str] = []
    for raw_line in text.replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("file:"):
            items.append(line)
            continue
        index = 0
        length = len(line)
        while index < length:
            while index < length and line[index].isspace():
                index += 1
            if index >= length:
                break
            if line[index] == "{":
                end = line.find("}", index + 1)
                if end < 0:
                    items.append(line[index + 1 :])
                    break
                items.append(line[index + 1 : end])
                index = end + 1
                continue
            if line[index] == '"':
                end = line.find('"', index + 1)
                if end < 0:
                    items.append(line[index + 1 :])
                    break
                items.append(line[index + 1 : end])
                index = end + 1
                continue
            end = index
            while end < length and not line[end].isspace():
                end += 1
            items.append(line[index:end])
            index = end
    return items


def first_supported_audio(paths: list[Path] | tuple[Path, ...] | None) -> Path | None:
    """从拖放路径中取第一个受支持的音频文件。"""

    for path in paths or []:
        try:
            candidate = Path(path)
        except TypeError:
            continue
        if candidate.suffix.lower() in SUPPORTED_EXTS and candidate.is_file():
            return candidate
    return None


def playback_slice_bounds(sample_count: int, sr: int, start_s: float) -> tuple[int, int]:
    """把起播时间换成样本切片 ``[start, end)``。"""

    if sample_count <= 0 or sr <= 0:
        return 0, 0
    start = int(max(0.0, float(start_s)) * sr)
    start = min(start, max(0, sample_count - 1))
    return start, sample_count


def write_playback_wav(path: str | Path, samples, sr: int, start_s: float = 0.0) -> Path:
    """把单声道样本从 ``start_s`` 起写成 16-bit WAV，供桌面试听与定位。"""

    import numpy as np

    array = np.asarray(samples, dtype=np.float64).reshape(-1)
    begin, end = playback_slice_bounds(int(array.size), int(sr), start_s)
    clip = np.clip(array[begin:end], -1.0, 1.0)
    pcm = np.round(clip * 32767.0).astype("<i2")
    target = Path(path)
    with wave.open(str(target), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(int(sr))
        handle.writeframes(pcm.tobytes())
    return target


def export_result_payload(result: dict | None) -> dict:
    """桌面 JSON 导出与网页一致：带 ``ok`` 的完整分析结果。"""

    payload = dict(result or {})
    payload["ok"] = True
    return payload


def history_directory() -> Path:
    """样本历史目录：可用 ``GUITARTAB_HOME`` 覆盖，默认在用户数据目录下。"""
    override = os.environ.get("GUITARTAB_HOME")
    if override:
        return Path(override).expanduser() / "history"
    if sys.platform.startswith("win"):
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / "GuitarTabStudio" / "history"
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"
    return base / "GuitarTabStudio" / "history"


def _history_index_path(directory: Path) -> Path:
    return Path(directory) / "index.json"


def _write_history_index(directory: Path, entries: list[dict]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    index_path = _history_index_path(directory)
    temp_path = index_path.with_name(index_path.name + ".tmp")
    temp_path.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temp_path, index_path)


def load_history(directory: Path | str | None = None) -> list[dict]:
    """读取样本历史（最新在前），清理缺失文件记录并裁剪到上限。"""
    folder = Path(directory) if directory else history_directory()
    try:
        raw = json.loads(_history_index_path(folder).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    entries: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        sample_id = item.get("id")
        stored = item.get("stored")
        if not isinstance(sample_id, str) or not isinstance(stored, str) or not sample_id or not stored:
            continue
        if not (folder / stored).is_file():
            continue
        entries.append(item)
    entries = entries[:HISTORY_LIMIT]
    if entries != raw:
        try:
            _write_history_index(folder, entries)
        except OSError:
            pass
    return entries


def history_entry_path(entry: dict, directory: Path | str | None = None) -> Path:
    folder = Path(directory) if directory else history_directory()
    return folder / str(entry.get("stored", ""))


def remember_sample(
    path: Path | str,
    directory: Path | str | None = None,
    limit: int = HISTORY_LIMIT,
) -> list[dict]:
    """把一个音频样本副本保存进历史（最多 ``limit`` 个，最新在前）。"""
    source = Path(path)
    folder = Path(directory) if directory else history_directory()
    entries = load_history(folder)
    try:
        size = source.stat().st_size
        if not source.is_file():
            return entries
    except OSError:
        return entries
    sample_id = uuid.uuid4().hex[:12]
    suffix = source.suffix.lower() or ".bin"
    stored = f"{sample_id}{suffix}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, folder / stored)
    except OSError:
        return entries
    kept: list[dict] = []
    for entry in entries:
        if entry.get("name") == source.name and int(entry.get("size", -1)) == int(size):
            try:
                (folder / str(entry.get("stored", ""))).unlink()
            except OSError:
                pass
        else:
            kept.append(entry)
    entries = kept
    entries.insert(
        0,
        {
            "id": sample_id,
            "name": source.name,
            "size": int(size),
            "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "stored": stored,
        },
    )
    for dropped in entries[limit:]:
        try:
            (folder / str(dropped.get("stored", ""))).unlink()
        except OSError:
            pass
    entries = entries[:limit]
    try:
        _write_history_index(folder, entries)
    except OSError:
        pass
    return entries


def delete_sample(sample_id: str, directory: Path | str | None = None) -> list[dict]:
    """删除一条历史样本（文件 + 记录），返回剩余列表。"""
    folder = Path(directory) if directory else history_directory()
    kept: list[dict] = []
    for entry in load_history(folder):
        if entry.get("id") == sample_id:
            try:
                (folder / str(entry.get("stored", ""))).unlink()
            except OSError:
                pass
        else:
            kept.append(entry)
    try:
        _write_history_index(folder, kept)
    except OSError:
        pass
    return kept


# ---------------------------------------------------------------------------
# 拖放导入（无第三方依赖：Windows WM_DROPFILES；Linux XDND；可选 tkdnd）
# ---------------------------------------------------------------------------

_DROP_KEEPALIVE: list[object] = []


class UiCallbackQueue:
    """后台线程 → Tk 主线程的安全回调队列。

    Tk 不是线程安全的：工作线程只允许调用 :meth:`post` 入队，
    由主线程通过 ``after`` 定时调用 :meth:`drain` 执行回调。单个回调
    抛错不会打断队列，剩余回调留待下一次 drain。
    """

    def __init__(self) -> None:
        self._items: "queue.Queue" = queue.Queue()

    def post(self, callback) -> None:
        self._items.put(callback)

    def drain(self) -> int:
        failed = 0
        while True:
            try:
                callback = self._items.get_nowait()
            except queue.Empty:
                return failed
            try:
                callback()
            except Exception:  # noqa: BLE001 - 回调错误记录后继续处理后续 UI 更新
                failed += 1
                traceback.print_exc()


# 强制顶层窗口连同所有子 HWND 立即重绘（Windows Tk 8.6 在遮挡/移动后
# 偶发部分子控件不刷新，表现为黑块或半截文字）。
RDW_INVALIDATE = 0x0001
RDW_ERASE = 0x0004
RDW_ALLCHILDREN = 0x0080
RDW_UPDATENOW = 0x0100
GA_ROOT = 2


def _force_windows_repaint(root: tk.Misc) -> bool:
    """让 Tk 顶层窗口及其全部子窗口同步重绘；非 Windows 直接返回 False。"""

    if not sys.platform.startswith("win"):
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        user32.RedrawWindow.argtypes = [
            wintypes.HWND,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.UINT,
        ]
        user32.RedrawWindow.restype = wintypes.BOOL
        root.update_idletasks()
        hwnd = int(root.winfo_id())
        wrapper = user32.GetAncestor(hwnd, GA_ROOT)
        target = int(wrapper) if wrapper else hwnd
        flags = RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN | RDW_UPDATENOW
        user32.RedrawWindow(target, None, None, flags)
        user32.RedrawWindow(hwnd, None, None, flags)
        root.update_idletasks()
        return True
    except Exception:  # noqa: BLE001 - 重绘是兜底能力，失败不能影响主流程
        return False


def enable_file_drop(widget: tk.Misc, callback) -> bool:
    """让窗口接收音频文件拖放。成功返回 True。"""

    try:
        widget.tk.call("package", "require", "tkdnd")
        widget.tk.call("tkdnd::drop_target", "register", widget, "DND_Files")

        def _on_tkdnd(data: str) -> str:
            callback(parse_drop_payload(widget.tk.splitlist(data)))
            return "copy"

        widget.drop_target_register = getattr(widget, "drop_target_register", None)
        widget.dnd_bind = getattr(widget, "dnd_bind", None)
        command = widget.register(_on_tkdnd)
        widget.tk.call("bind", widget._w, "<<Drop>>", command + " %D")
        return True
    except tk.TclError:
        pass
    if sys.platform.startswith("win"):
        return _enable_windows_file_drop(widget, callback)
    if sys.platform.startswith("linux"):
        return _enable_linux_file_drop(widget, callback)
    return False


def _enable_windows_file_drop(widget: tk.Misc, callback) -> bool:
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return False

    widget.update_idletasks()
    hwnd = int(widget.winfo_id())
    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32
    WM_DROPFILES = 0x0233
    GWL_WNDPROC = -4
    shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
    shell32.DragAcceptFiles.restype = None
    shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
    shell32.DragQueryFileW.restype = wintypes.UINT
    shell32.DragFinish.argtypes = [wintypes.HANDLE]
    shell32.DragFinish.restype = None
    user32.CallWindowProcW.argtypes = [
        ctypes.c_void_p,
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.CallWindowProcW.restype = ctypes.c_ssize_t
    try:
        shell32.DragAcceptFiles(hwnd, True)
    except Exception:
        return False

    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    if ctypes.sizeof(ctypes.c_void_p) == 8:
        get_long = user32.GetWindowLongPtrW
        set_long = user32.SetWindowLongPtrW
    else:
        get_long = user32.GetWindowLongW
        set_long = user32.SetWindowLongW
    get_long.argtypes = [wintypes.HWND, ctypes.c_int]
    get_long.restype = ctypes.c_void_p
    set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    set_long.restype = ctypes.c_void_p
    old_proc = get_long(hwnd, GWL_WNDPROC)

    def _handler(handle, message, wparam, lparam):
        if message == WM_DROPFILES:
            count = shell32.DragQueryFileW(wparam, 0xFFFFFFFF, None, 0)
            paths: list[Path] = []
            for index in range(int(count)):
                length = shell32.DragQueryFileW(wparam, index, None, 0) + 1
                buffer = ctypes.create_unicode_buffer(length)
                shell32.DragQueryFileW(wparam, index, buffer, length)
                paths.append(Path(buffer.value))
            shell32.DragFinish(wparam)
            try:
                widget.after(0, lambda dropped=paths: callback(dropped))
            except tk.TclError:
                pass
            return 0
        return user32.CallWindowProcW(old_proc, handle, message, wparam, lparam)

    new_proc = WNDPROC(_handler)
    set_long(hwnd, GWL_WNDPROC, ctypes.cast(new_proc, ctypes.c_void_p))
    _DROP_KEEPALIVE.extend((new_proc, old_proc, callback))
    return True


def _enable_linux_file_drop(widget: tk.Misc, callback) -> bool:
    """用独立 X 连接读取 XDND ClientMessage，避免抢走 Tk 自己的事件。"""

    try:
        import ctypes
        import ctypes.util
    except Exception:
        return False
    lib_name = ctypes.util.find_library("X11")
    if not lib_name:
        return False
    try:
        x11 = ctypes.cdll.LoadLibrary(lib_name)
    except OSError:
        return False

    widget.update_idletasks()
    window_id = int(widget.winfo_id())
    x11.XOpenDisplay.restype = ctypes.c_void_p
    display = x11.XOpenDisplay(None)
    if not display:
        return False

    Atom = ctypes.c_ulong
    Window = ctypes.c_ulong
    x11.XInternAtom.restype = Atom
    x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]

    def atom(name: str) -> int:
        return int(x11.XInternAtom(display, name.encode("ascii"), 0))

    atoms = {
        "aware": atom("XdndAware"),
        "enter": atom("XdndEnter"),
        "position": atom("XdndPosition"),
        "status": atom("XdndStatus"),
        "drop": atom("XdndDrop"),
        "leave": atom("XdndLeave"),
        "finished": atom("XdndFinished"),
        "selection": atom("XdndSelection"),
        "action": atom("XdndActionCopy"),
        "uri": atom("text/uri-list"),
        "plain": atom("text/plain"),
    }
    version = ctypes.c_ulong(5)
    xa_atom = 4
    for target in {window_id, int(widget.winfo_id())}:
        x11.XChangeProperty(
            display,
            Window(target),
            Atom(atoms["aware"]),
            Atom(xa_atom),
            32,
            0,
            ctypes.byref(version),
            1,
        )
    parent = x11.XDefaultRootWindow(display)
    # 同时挂到父窗口，兼容部分窗口管理器把 drop 送到装饰框。
    try:
        root_id = int(widget.winfo_toplevel().winfo_id())
        x11.XChangeProperty(
            display,
            Window(root_id),
            Atom(atoms["aware"]),
            Atom(xa_atom),
            32,
            0,
            ctypes.byref(version),
            1,
        )
        window_id = root_id
    except Exception:
        pass
    x11.XFlush(display)

    class XClientMessageEvent(ctypes.Structure):
        _fields_ = [
            ("type", ctypes.c_int),
            ("serial", ctypes.c_ulong),
            ("send_event", ctypes.c_int),
            ("display", ctypes.c_void_p),
            ("window", Window),
            ("message_type", Atom),
            ("format", ctypes.c_int),
            ("data", ctypes.c_long * 5),
        ]

    class XSelectionEvent(ctypes.Structure):
        _fields_ = [
            ("type", ctypes.c_int),
            ("serial", ctypes.c_ulong),
            ("send_event", ctypes.c_int),
            ("display", ctypes.c_void_p),
            ("requestor", Window),
            ("selection", Atom),
            ("target", Atom),
            ("property", Atom),
            ("time", ctypes.c_ulong),
        ]

    class XEvent(ctypes.Union):
        _fields_ = [
            ("type", ctypes.c_int),
            ("xclient", XClientMessageEvent),
            ("xselection", XSelectionEvent),
            ("pad", ctypes.c_long * 24),
        ]

    ClientMessage = 33
    SelectionNotify = 31
    state = {"source": 0, "version": 5}

    def send_client(target: int, message_type: int, data: list[int]) -> None:
        event = XEvent()
        event.xclient.type = ClientMessage
        event.xclient.display = display
        event.xclient.window = target
        event.xclient.message_type = message_type
        event.xclient.format = 32
        for index in range(5):
            event.xclient.data[index] = data[index] if index < len(data) else 0
        x11.XSendEvent(display, Window(target), 0, 0, ctypes.byref(event))
        x11.XFlush(display)

    def read_uri_list() -> list[Path]:
        actual_type = Atom()
        actual_format = ctypes.c_int()
        nitems = ctypes.c_ulong()
        bytes_after = ctypes.c_ulong()
        prop = ctypes.c_void_p()
        x11.XGetWindowProperty(
            display,
            Window(window_id),
            Atom(atoms["selection"]),
            0,
            65536,
            1,
            Atom(0),
            ctypes.byref(actual_type),
            ctypes.byref(actual_format),
            ctypes.byref(nitems),
            ctypes.byref(bytes_after),
            ctypes.byref(prop),
        )
        if not prop.value:
            return []
        raw = ctypes.string_at(prop.value, int(nitems.value))
        x11.XFree(prop)
        try:
            text = raw.decode("utf-8", errors="replace")
        except Exception:
            text = ""
        return parse_drop_payload(text)

    def poll() -> None:
        try:
            if not widget.winfo_exists():
                return
        except tk.TclError:
            return
        event = XEvent()
        while x11.XCheckTypedWindowEvent(display, Window(window_id), ClientMessage, ctypes.byref(event)):
            message = int(event.xclient.message_type)
            if message == atoms["enter"]:
                state["source"] = int(event.xclient.data[0])
                state["version"] = int(event.xclient.data[1]) >> 24
            elif message == atoms["position"]:
                source = int(event.xclient.data[0]) or state["source"]
                send_client(source, atoms["status"], [window_id, 1, 0, 0, atoms["action"]])
            elif message == atoms["drop"]:
                source = int(event.xclient.data[0]) or state["source"]
                timestamp = int(event.xclient.data[2]) if state["version"] >= 1 else 0
                x11.XConvertSelection(
                    display,
                    Atom(atoms["selection"]),
                    Atom(atoms["uri"]),
                    Atom(atoms["selection"]),
                    Window(window_id),
                    timestamp,
                )
                x11.XFlush(display)
                state["source"] = source
            elif message == atoms["leave"]:
                state["source"] = 0
        while x11.XCheckTypedWindowEvent(display, Window(window_id), SelectionNotify, ctypes.byref(event)):
            paths = read_uri_list()
            source = state.get("source") or 0
            if source:
                send_client(int(source), atoms["finished"], [window_id, 1, atoms["action"], 0, 0])
            if paths:
                try:
                    widget.after(0, lambda dropped=paths: callback(dropped))
                except tk.TclError:
                    pass
        try:
            widget.after(40, poll)
        except tk.TclError:
            return

    _DROP_KEEPALIVE.extend((x11, display, callback, poll))
    try:
        widget.after(80, poll)
    except tk.TclError:
        return False
    return True


# ---------------------------------------------------------------------------
# 桌面主窗口
# ---------------------------------------------------------------------------


class DesktopApp:
    """单窗口 Tkinter 应用：直接调用 backend，不启动 HTTP 服务。"""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.scale = _detect_ui_scale(root)
        global FONT, MONO_FONT
        FONT = _pick_font_family(root, _UI_FONT_CANDIDATES)
        MONO_FONT = _pick_font_family(root, _MONO_FONT_CANDIDATES)
        self.audio_path: Path | None = None
        self.result: dict | None = None
        self.busy = False
        self._analysis_seq = 0
        self._pending_mode_reanalyze = False
        self.notes_expanded = False
        self.wave_samples = None
        self.wave_sr = 0
        self.wave_duration = 0.0
        self._temp_playback: str | None = None
        self._play_after: str | None = None
        self._play_tick: str | None = None
        self._play_proc: subprocess.Popen | None = None
        self._play_offset = 0.0
        self._play_started = 0.0
        self._active_index = -1
        self._tab_view_mode = "refined"
        self.technique_summary_var = tk.StringVar(value="")
        self._play_wav_path: str | None = None
        self._worker: threading.Thread | None = None
        self._closed = False
        self._ui_queue = UiCallbackQueue()
        self._ui_poll_after: str | None = None
        self._repaint_after: str | None = None
        self._repaint_watchdog_after: str | None = None
        self._waveform_seq = 0
        self._recorder = None
        self._recording = False
        self._record_tick_after: str | None = None
        self._record_temp_dir: str | None = None
        self._record_level = 0.0

        self._full_note_rows: list[tuple[str, ...]] = []
        self.history_dir = history_directory()
        self.history_entries = load_history(self.history_dir)
        self._history_paths: list[Path] = []

        self.root.title(APP_TITLE)
        self.root.configure(bg=BG)
        self._set_window_geometry()
        self._set_icon()

        self._init_vars()
        self._init_style()
        self._build_layout()
        self._refresh_history_ui()
        self._bind_events()
        self._enable_drag_drop()
        self._clear_results()
        self._start_ui_queue_poll()
        self._start_repaint_watchdog()
        self._set_status("就绪：打开或拖入音频，也可载入示例，然后点击「开始分析」。")

    # -- 初始化 ----------------------------------------------------------

    def _s(self, value: float) -> int:
        """把 96 DPI 下的设计像素换算为当前 DPI 的物理像素。"""
        return int(round(float(value) * self.scale))

    def _set_window_geometry(self) -> None:
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = min(self._s(1280), screen_w - self._s(32))
        height = min(self._s(1100), screen_h - self._s(48))
        width = max(width, min(self._s(1080), screen_w - self._s(20)))
        height = max(height, min(self._s(820), screen_h - self._s(40)))
        self.root.minsize(
            min(self._s(1080), screen_w - self._s(20)),
            min(self._s(760), screen_h - self._s(40)),
        )
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 2 - self._s(8))
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _set_icon(self) -> None:
        for candidate in (
            PROJECT_ROOT / "frontend" / "guitar.ico",
            PROJECT_ROOT / "guitar.ico",
        ):
            if candidate.is_file():
                try:
                    self.root.iconbitmap(default=str(candidate))
                    return
                except tk.TclError:
                    return

    def _init_vars(self) -> None:
        self.file_var = tk.StringVar(value="未选择音频文件")
        self.file_meta_var = tk.StringVar(value="支持 wav / mp3 / flac / m4a / ogg / webm，最大 64 MB")
        self.record_status_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="就绪")
        self.engine_var = tk.StringVar(value="")
        self.instrument_var = tk.StringVar(value=INSTRUMENT_ITEMS[0][0])
        self.mode_var = tk.StringVar(value="electric")
        self.mode_hint_var = tk.StringVar(value=MODE_HINTS["electric"])
        self.mode_current_var = tk.StringVar(value="当前：电吉他模式")
        self.mode_focus_var = tk.StringVar(value=MODE_FOCUS["electric"])
        self.tuning_var = tk.StringVar(value=TUNING_ITEMS[0][0])
        self.capo_var = tk.StringVar(value="0 品（无）")
        self.quantize_var = tk.StringVar(value=QUANTIZE_ITEMS[0][0])
        self.bpm_var = tk.StringVar(value="")
        self.history_var = tk.StringVar(value="")
        self.history_count_var = tk.StringVar(value=f"历史 0/{HISTORY_LIMIT}")
        self.notes_title_var = tk.StringVar(value="音符")
        self.notes_toggle_var = tk.StringVar(value="展开全部")
        self.chord_key_var = tk.StringVar(value="调性：—")
        self.chord_prog_var = tk.StringVar(value="进行：—")
        self.chord_palette_var = tk.StringVar(value="按法：—")
        self.effects_summary_var = tk.StringVar(value="分析后显示效果器分析结果。")
        self.effects_chain_var = tk.StringVar(value="")
        self.effects_warnings_var = tk.StringVar(value="")
        self.effect_percent: list[tk.IntVar] = [tk.IntVar(value=0) for _ in range(6)]
        self.effect_labels: list[tk.StringVar] = [tk.StringVar(value="—") for _ in range(6)]
        self.effect_values: list[tk.StringVar] = [tk.StringVar(value="—") for _ in range(6)]
        self.effect_level_vars: list[tk.StringVar] = [tk.StringVar(value="") for _ in range(6)]
        self.effect_detail_vars: list[tk.StringVar] = [tk.StringVar(value="") for _ in range(6)]
        self._effect_meter_state: list[dict] = [{"percent": 0, "unknown": True} for _ in range(6)]
        self._accent_bars: list[tk.Frame] = []
        self._effect_meters: list[tk.Canvas] = []
        self._effect_cards: list[tk.Frame] = []
        self.stat_vars = {key: tk.StringVar(value="—") for key in ("notes", "measures", "duration", "bpm", "instrument", "tuning", "capo", "engine", "elapsed")}
        self.hint_var = tk.StringVar(
            value=f"{platform.system()} {platform.release()} · Python {sys.version_info.major}.{sys.version_info.minor} · numpy · ffmpeg · 本地离线"
        )

    def _init_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", background=BG, foreground=TEXT, font=(FONT, 10))
        style.configure("Header.TFrame", background=PANEL)
        style.configure("Side.TFrame", background=BG)
        style.configure("Status.TFrame", background=BG)
        style.configure("Card.TFrame", background=PANEL)
        style.configure("Card.TLabelframe", background=PANEL)
        style.configure("Muted.TLabel", background=PANEL, foreground=MUTED, font=(FONT, 9))
        style.configure("CardTitle.TLabel", background=PANEL, foreground=TEXT, font=(FONT, 10, "bold"))
        style.configure(
            "TButton",
            background=CARD,
            foreground=TEXT,
            borderwidth=1,
            relief="solid",
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=(self._s(12), self._s(6)),
            font=(FONT, 9, "bold"),
        )
        style.map(
            "TButton",
            background=[("active", "#1e2a38"), ("pressed", "#17202b"), ("disabled", PANEL)],
            foreground=[("active", "#ffffff"), ("disabled", "#55657d")],
            bordercolor=[("active", "#3d5166"), ("disabled", BORDER_SOFT)],
        )
        style.configure(
            "Accent.TButton",
            background=ACCENT,
            foreground="#04141c",
            borderwidth=1,
            relief="solid",
            bordercolor=ACCENT,
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            font=(FONT, 10, "bold"),
            padding=(self._s(14), self._s(6)),
        )
        style.map(
            "Accent.TButton",
            background=[("active", ACCENT), ("pressed", ACCENT), ("disabled", "#173248")],
            foreground=[("disabled", "#4b657a")],
            bordercolor=[("disabled", "#173248")],
        )
        style.configure(
            "Ghost.TButton",
            background=PANEL,
            foreground="#c8d4e3",
            borderwidth=1,
            relief="solid",
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=(self._s(10), self._s(5)),
            font=(FONT, 9),
        )
        style.map(
            "Ghost.TButton",
            background=[("active", "#1e2a38"), ("pressed", "#17202b"), ("disabled", PANEL)],
            foreground=[("active", "#ffffff"), ("disabled", "#55657d")],
            bordercolor=[("active", "#3d5166"), ("disabled", BORDER_SOFT)],
        )
        style.configure(
            "Record.TButton",
            background="#3a1920",
            foreground="#ffd7d7",
            borderwidth=1,
            relief="solid",
            bordercolor="#ff7a7a",
            lightcolor="#ff7a7a",
            darkcolor="#ff7a7a",
            padding=(self._s(10), self._s(5)),
            font=(FONT, 9, "bold"),
        )
        style.map(
            "Record.TButton",
            background=[("active", "#4d212a"), ("pressed", "#2d1218"), ("disabled", PANEL)],
            foreground=[("active", "#ffeaea"), ("disabled", "#55657d")],
            bordercolor=[("active", "#ff9494"), ("disabled", BORDER_SOFT)],
        )
        style.configure(
            "TCombobox",
            fieldbackground=INSET,
            background=CARD,
            foreground=TEXT,
            arrowcolor="#b9c7d8",
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=4,
        )
        style.map("TCombobox", fieldbackground=[("readonly", INSET)], foreground=[("readonly", TEXT)])
        style.configure("TEntry", fieldbackground=INSET, foreground=TEXT, insertcolor=TEXT, bordercolor=BORDER, padding=4)
        style.configure(
            "Treeview",
            background=INSET,
            fieldbackground=INSET,
            foreground=TEXT,
            rowheight=self._s(28),
            borderwidth=0,
            font=(FONT, 9),
        )
        style.configure("Treeview.Heading", background=INSET, foreground=MUTED, font=(FONT, 9, "bold"), borderwidth=0)
        style.map("Treeview", background=[("selected", "#1e3a5f")], foreground=[("selected", "#ffffff")])
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background=PANEL,
            foreground=MUTED,
            padding=(self._s(14), self._s(6)),
            font=(FONT, 9, "bold"),
        )
        style.map("TNotebook.Tab", background=[("selected", CARD)], foreground=[("selected", ACCENT)])
        style.configure("TProgressbar", background=ACCENT, troughcolor=METER_TRACK, borderwidth=0, thickness=self._s(6))
        style.configure(
            "Effect.Horizontal.TProgressbar",
            background=ACCENT,
            troughcolor=METER_TRACK,
            borderwidth=0,
            thickness=self._s(6),
        )
        style.configure("Vertical.TScrollbar", background="#1c2838", troughcolor=BG, arrowcolor=MUTED, borderwidth=0)
        style.configure("Horizontal.TScrollbar", background="#1c2838", troughcolor=BG, arrowcolor=MUTED, borderwidth=0)

    # -- 布局 ------------------------------------------------------------

    def _build_layout(self) -> None:
        self.root.grid_rowconfigure(0, weight=0)
        self.root.grid_rowconfigure(1, weight=1)
        self.root.grid_rowconfigure(2, weight=0)
        self.root.grid_columnconfigure(0, weight=0, minsize=self._s(348))
        self.root.grid_columnconfigure(1, weight=1)

        self._build_header()
        self._build_sidebar()
        self._build_workspace()
        self._build_statusbar()
        self._apply_ui_scale()
        self._apply_mode_ui()

    def set_mode(self, mode_key: str, reanalyze: bool = True) -> None:
        """切换演奏模式（电吉他 / 木吉他），可选立即按新乐器重新分析。"""

        mode = normalize_play_mode(mode_key)
        if mode is None:
            messagebox.showerror("模式无效", "请选择电吉他模式或木吉他模式。", parent=self.root)
            self._apply_mode_ui()
            return
        previous = normalize_play_mode(self.mode_var.get()) or DEFAULT_INSTRUMENT
        changed = previous != mode
        label = INSTRUMENTS.get(mode)
        if label and self.instrument_var.get() != label:
            self.instrument_var.set(label)
        self.mode_var.set(mode)
        self._apply_mode_ui()
        if not changed:
            return
        if self._recording:
            self._set_status("正在录音，请先停止或取消录音后再切换模式。")
            return
        current_result = result_instrument(self.result)
        if self.result is not None and current_result != mode:
            self._clear_results()
            self._set_status(f"已切换到{MODE_LABELS[mode]}，另一种模式的旧结果已清除。")
        if reanalyze and self.audio_path is not None:
            if self.busy:
                self._pending_mode_reanalyze = True
                self._analysis_seq += 1
                self._set_status(f"已切换到{MODE_LABELS[mode]}，当前分析结束后将按新模式重新分析。")
            else:
                self._set_status(f"已切换到{MODE_LABELS[mode]}，正在按当前模式重新分析…")
                self.start_analysis()
        elif changed:
            self._set_status(f"已切换到{MODE_LABELS[mode]}。")

    def _sync_mode_from_instrument(self) -> None:
        key = dict(INSTRUMENT_ITEMS).get(self.instrument_var.get())
        if key is None:
            messagebox.showerror("乐器无效", "请选择电吉他或木吉他（原声）。", parent=self.root)
            label = INSTRUMENTS.get(normalize_play_mode(self.mode_var.get()) or DEFAULT_INSTRUMENT)
            if label:
                self.instrument_var.set(label)
            return
        self.set_mode(key, reanalyze=True)

    def _wrap_mode_text(self, text: str, wraplength: int = 280) -> str:
        try:
            font = tkfont.Font(family=FONT, size=8)
            return wrap_keep_words(text, font.measure, wraplength)
        except tk.TclError:
            return wrap_keep_words(text, lambda value: len(value) * 8, wraplength)

    def _apply_mode_ui(self) -> None:
        mode = normalize_play_mode(self.mode_var.get()) or DEFAULT_INSTRUMENT
        self._style_mode_cards(mode)
        if hasattr(self, "mode_hint_var"):
            self.mode_hint_var.set(self._wrap_mode_text(MODE_HINTS[mode]))
        if hasattr(self, "mode_current_var"):
            self.mode_current_var.set("当前：" + MODE_LABELS[mode])
        if hasattr(self, "mode_focus_var"):
            self.mode_focus_var.set(self._wrap_mode_text(MODE_FOCUS[mode]))
        accent = MODE_ACCENT[mode]
        try:
            self.root.configure(bg=ACOUSTIC_BG if mode == "acoustic" else BG)
        except tk.TclError:
            pass
        try:
            style = ttk.Style(self.root)
            ink = MODE_INK.get(mode, "#04141c")
            style.configure("Accent.TButton", background=accent, foreground=ink, bordercolor=accent, lightcolor=accent, darkcolor=accent)
            style.map("Accent.TButton", background=[("active", accent), ("pressed", accent), ("disabled", "#173248")])
            style.map("TNotebook.Tab", background=[("selected", CARD)], foreground=[("selected", accent)])
            track = METER_TRACK_ACOUSTIC if mode == "acoustic" else METER_TRACK
            style.configure("TProgressbar", background=accent, troughcolor=track)
            style.configure("Effect.Horizontal.TProgressbar", background=accent, troughcolor=track)
        except tk.TclError:
            pass
        for bar in getattr(self, "_accent_bars", []):
            try:
                bar.configure(bg=accent)
            except tk.TclError:
                pass
        for index in range(len(getattr(self, "_effect_meters", []))):
            self._draw_effect_meter(index)
        brand = getattr(self, "brand_mark", None)
        if brand is not None:
            try:
                brand.configure(bg=accent)
            except tk.TclError:
                pass
        current_label = getattr(self, "mode_current_label", None)
        if current_label is not None:
            try:
                current_label.configure(fg=accent, highlightbackground=accent)
            except tk.TclError:
                pass
        try:
            self.root.title(f"{APP_TITLE} · {MODE_LABELS[mode]}")
        except tk.TclError:
            pass
        notebook = getattr(self, "notebook", None)
        if notebook is not None:
            labels = MODE_TAB_LABELS[mode]
            try:
                notebook.tab(0, text=labels[0])
                notebook.tab(1, text=labels[1])
                notebook.tab(2, text=labels[2])
            except tk.TclError:
                pass
            notebook.select(0 if mode == "acoustic" else 1)
        if hasattr(self, "wave_canvas"):
            self._draw_waveform()
        if hasattr(self, "fret_canvas"):
            self._draw_fretboard()
        self._schedule_native_repaint(70)

    def _mode_accent(self) -> str:
        mode = normalize_play_mode(self.mode_var.get()) or DEFAULT_INSTRUMENT
        return MODE_ACCENT.get(mode, ACCENT)

    def _style_mode_cards(self, mode: str) -> None:
        """按网页模式卡片：未选中为实色底 + 1px 边框，选中为模式强调色。"""
        for key, card in getattr(self, "mode_buttons", {}).items():
            active = key == mode
            accent = MODE_ACCENT.get(key, ACCENT)
            ink = MODE_INK.get(key, "#04141c")
            bg = accent if active else INSET
            border = accent if active else BORDER
            try:
                card.configure(bg=bg, highlightbackground=border, highlightcolor=border)
            except tk.TclError:
                continue
            parts = getattr(self, "mode_card_parts", {}).get(key, {})
            colors = {
                "kicker": ink if active else MUTED,
                "name": ink if active else TEXT,
                "focus": ink if active else MUTED,
            }
            for name, label in parts.items():
                try:
                    label.configure(bg=bg, fg=colors.get(name, TEXT if active else MUTED))
                except tk.TclError:
                    pass

    def _draw_effect_meter(self, index: int) -> None:
        meters = getattr(self, "_effect_meters", [])
        if index < 0 or index >= len(meters):
            return
        canvas = meters[index]
        try:
            canvas.delete("all")
            width = max(1, canvas.winfo_width())
            height = max(1, canvas.winfo_height())
        except tk.TclError:
            return
        mode = normalize_play_mode(self.mode_var.get()) or DEFAULT_INSTRUMENT
        track = METER_TRACK_ACOUSTIC if mode == "acoustic" else METER_TRACK
        canvas.create_rectangle(0, 0, width, height, fill=track, outline="")
        state = self._effect_meter_state[index] if index < len(self._effect_meter_state) else {"percent": 0, "unknown": True}
        if state.get("unknown"):
            return
        percent = max(0, min(100, int(state.get("percent") or 0)))
        fill_w = int(round(width * percent / 100.0))
        if fill_w > 0:
            canvas.create_rectangle(0, 0, fill_w, height, fill=self._mode_accent(), outline="")

    def _render_effect_chain(self, effects: dict | None) -> None:
        row = getattr(self, "effects_chain_row", None)
        if row is None:
            return
        for child in row.winfo_children():
            if child is getattr(self, "effects_chain_empty", None):
                continue
            child.destroy()
        items = effect_chain_items(effects)
        if not items:
            self.effects_chain_var.set("分析后显示建议效果链。")
            if hasattr(self, "effects_chain_empty") and not self.effects_chain_empty.winfo_manager():
                self.effects_chain_empty.grid(row=0, column=0, columnspan=3, sticky="w")
            return
        self.effects_chain_var.set("")
        if hasattr(self, "effects_chain_empty") and self.effects_chain_empty.winfo_manager():
            self.effects_chain_empty.grid_forget()
        for index, item in enumerate(items, start=1):
            chip = tk.Frame(
                row,
                bg=INSET,
                highlightbackground=self._mode_accent() if item.get("enabled") else BORDER_SOFT,
                highlightthickness=1,
                padx=6,
                pady=3,
            )
            grid_row, grid_col = divmod(index - 1, 3)
            chip.grid(row=grid_row, column=grid_col, sticky="ew", padx=(0, 6), pady=(0, 4))
            fg = TEXT if item.get("enabled") else MUTED
            tk.Label(chip, text=str(index), bg=INSET, fg=MUTED, font=(FONT, 8)).pack(side="left", padx=(0, 4))
            tk.Label(chip, text=item.get("label") or "—", bg=INSET, fg=fg, font=(FONT, 8, "bold")).pack(side="left")
            setting = str(item.get("setting") or "").strip()
            if setting:
                tk.Label(chip, text=setting, bg=INSET, fg=MUTED, font=(FONT, 8)).pack(side="left", padx=(4, 0))

    def _apply_ui_scale(self) -> None:
        """按 DPI 缩放已构建控件的像素级选项（内存布局一次完成，避免重复缩放）。"""
        factor = self.scale
        if abs(factor - 1.0) < 1e-6:
            return

        def scaled_int(value: object) -> int:
            try:
                return int(round(float(value) * factor))  # type: ignore[arg-type]
            except (TypeError, ValueError):
                return 0

        def scaled_pads(value: object) -> str:
            parts: list[str] = []
            for chunk in str(value).split():
                try:
                    parts.append(str(int(round(float(chunk) * factor))))
                except ValueError:
                    parts.append(chunk)
            return " ".join(parts)

        def walk(widget: tk.Widget) -> None:
            for option in ("padx", "pady"):
                try:
                    raw = widget.cget(option)
                except tk.TclError:
                    continue
                number = scaled_int(raw)
                if number > 0:
                    try:
                        widget.configure(**{option: number})
                    except tk.TclError:
                        pass
            for option in ("wraplength", "highlightthickness"):
                try:
                    raw = widget.cget(option)
                except tk.TclError:
                    continue
                number = scaled_int(raw)
                if number > 0:
                    try:
                        widget.configure(**{option: number})
                    except tk.TclError:
                        pass
            try:
                number = scaled_int(widget.cget("length"))
                if number > 0:
                    widget.configure(length=number)
            except tk.TclError:
                pass
            if isinstance(widget, (tk.Frame, tk.Canvas)):
                for option in ("width", "height"):
                    try:
                        raw = widget.cget(option)
                    except tk.TclError:
                        continue
                    number = scaled_int(raw)
                    if number > 0:
                        try:
                            widget.configure(**{option: number})
                        except tk.TclError:
                            pass

            try:
                grid_info = widget.grid_info()
            except tk.TclError:
                grid_info = {}
            updates = {
                option: scaled_pads(grid_info[option])
                for option in ("padx", "pady", "ipadx", "ipady")
                if grid_info.get(option) not in (None, "")
            }
            if updates:
                try:
                    widget.grid_configure(**updates)
                except tk.TclError:
                    pass

            try:
                pack_info = widget.pack_info()
            except tk.TclError:
                pack_info = {}
            updates = {
                option: scaled_pads(pack_info[option])
                for option in ("padx", "pady", "ipadx", "ipady")
                if pack_info.get(option) not in (None, "")
            }
            if updates:
                try:
                    widget.pack_configure(**updates)
                except tk.TclError:
                    pass

            for child in widget.winfo_children():
                walk(child)

        for child in self.root.winfo_children():
            walk(child)

    def _build_header(self) -> None:
        header = tk.Frame(self.root, bg=PANEL, highlightbackground=BORDER, highlightthickness=1, padx=12, pady=8)
        header.grid(row=0, column=0, columnspan=2, sticky="ew", padx=12, pady=(12, 0))

        brand = tk.Label(header, text="GT", bg=ACCENT, fg="#04141c", font=(FONT, 13, "bold"), padx=8, pady=3)
        brand.pack(side="left")
        self.brand_mark = brand
        tk.Label(header, text="GuitarTab Studio", bg=PANEL, fg=TEXT, font=(FONT, 15, "bold")).pack(side="left", padx=(10, 0))
        tk.Label(header, text="桌面版 · 音频 → 电吉他 / 木吉他六线 TAB", bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(
            side="left", padx=(10, 0), pady=(3, 0)
        )

        self.analyze_btn = ttk.Button(header, text="开始分析", style="Accent.TButton", command=self.start_analysis, state="disabled")
        self.analyze_btn.pack(side="right", padx=(8, 0))
        self.demo_btn = ttk.Button(header, text="载入示例", style="Ghost.TButton", command=self.load_demo)
        self.demo_btn.pack(side="right", padx=(8, 0))
        self.open_btn = ttk.Button(header, text="打开音频", style="Ghost.TButton", command=self.choose_file)
        self.open_btn.pack(side="right", padx=(8, 0))
        self.record_btn = ttk.Button(header, text="● 录音", style="Ghost.TButton", command=self.toggle_recording)
        self.record_btn.pack(side="right", padx=(8, 0))
        self.play_btn = ttk.Button(header, text="▶ 试听", style="Ghost.TButton", command=self.toggle_playback, state="disabled")
        self.play_btn.pack(side="right", padx=(8, 0))

    def _build_sidebar(self) -> None:
        side = tk.Frame(self.root, bg=BG, padx=12, width=348)
        side.grid(row=1, column=0, sticky="nsew", pady=(8, 8))
        side.grid_propagate(False)
        side.grid_rowconfigure(3, weight=1)
        side.grid_columnconfigure(0, weight=1)

        audio_card = self._make_card(side, "1 · 音频")
        audio_card.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        body = audio_card._body  # type: ignore[attr-defined]
        tk.Label(body, textvariable=self.file_var, bg=PANEL, fg=TEXT, anchor="w", font=(FONT, 10, "bold"), wraplength=250).pack(fill="x")
        tk.Label(body, textvariable=self.file_meta_var, bg=PANEL, fg=MUTED, anchor="w", font=(FONT, 8), wraplength=250, justify="left").pack(fill="x", pady=(4, 0))
        self.record_panel = tk.Frame(body, bg=INSET, highlightbackground="#5b2a34", highlightthickness=1, padx=8, pady=6)
        record_top = tk.Frame(self.record_panel, bg=INSET)
        record_top.pack(fill="x")
        self.record_status_label = tk.Label(
            record_top,
            textvariable=self.record_status_var,
            bg=INSET,
            fg="#ffd7d7",
            anchor="w",
            font=(FONT, 8, "bold"),
        )
        self.record_status_label.pack(side="left", fill="x", expand=True)
        self.record_cancel_btn = self._mini_button(record_top, "取消", self.cancel_recording)
        self.record_cancel_btn.pack(side="right", padx=(6, 0))
        self.record_level_canvas = tk.Canvas(self.record_panel, bg=INSET, height=6, highlightthickness=0)
        self.record_level_canvas.pack(fill="x", pady=(6, 0))
        self.record_level_canvas.bind("<Configure>", lambda _event: self._draw_record_level())
        hist_row = tk.Frame(body, bg=PANEL)
        hist_row.pack(fill="x", pady=(8, 0))
        self._history_row = hist_row
        tk.Label(hist_row, textvariable=self.history_count_var, bg=PANEL, fg=MUTED, font=(FONT, 8)).pack(side="left")
        self.history_box = ttk.Combobox(hist_row, textvariable=self.history_var, state="readonly", width=12, values=())
        self.history_box.pack(side="left", fill="x", expand=True, padx=(6, 0))
        self.history_load_btn = self._mini_button(hist_row, "载入", self.history_load_selected)
        self.history_load_btn.pack(side="left", padx=(6, 0))
        self.history_delete_btn = self._mini_button(hist_row, "删除", self.history_delete_selected)
        self.history_delete_btn.pack(side="left", padx=(4, 0))

        params_card = self._make_card(side, "2 · 参数")
        params_card.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        body = params_card._body  # type: ignore[attr-defined]
        body.columnconfigure(1, weight=1)
        mode_row = tk.Frame(body, bg=PANEL)
        mode_row.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        tk.Label(mode_row, text="演奏模式", bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(side="left")
        self.mode_current_label = tk.Label(
            mode_row,
            textvariable=self.mode_current_var,
            bg=INSET,
            fg=ACCENT,
            font=(FONT, 8, "bold"),
            padx=8,
            pady=2,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        self.mode_current_label.pack(side="right")
        mode_switch = tk.Frame(body, bg=PANEL)
        mode_switch.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        mode_switch.columnconfigure(0, weight=1)
        self.mode_buttons: dict[str, tk.Frame] = {}
        self.mode_card_parts: dict[str, dict[str, tk.Label]] = {}
        for row, mode_key in enumerate(("electric", "acoustic")):
            spec = MODE_CARD[mode_key]
            card = tk.Frame(
                mode_switch,
                bg=INSET,
                highlightbackground=BORDER,
                highlightthickness=1,
                cursor="hand2",
                padx=10,
                pady=8,
            )
            card.grid(row=row, column=0, sticky="ew", pady=(0, 6) if row == 0 else (0, 0))
            kicker = tk.Label(card, text=spec["kicker"], bg=INSET, fg=MUTED, font=(FONT, 8, "bold"), anchor="w")
            name = tk.Label(card, text=spec["name"], bg=INSET, fg=TEXT, font=(FONT, 10, "bold"), anchor="w")
            focus = tk.Label(
                card,
                text=spec["focus"],
                bg=INSET,
                fg=MUTED,
                font=(FONT, 8),
                anchor="w",
                justify="left",
                wraplength=280,
            )
            kicker.pack(fill="x")
            name.pack(fill="x", pady=(1, 1))
            focus.pack(fill="x")
            for widget in (card, kicker, name, focus):
                widget.bind("<Button-1>", lambda _event, key=mode_key: self.set_mode(key))
            self.mode_buttons[mode_key] = card
            self.mode_card_parts[mode_key] = {"kicker": kicker, "name": name, "focus": focus}
        tk.Label(
            body,
            textvariable=self.mode_hint_var,
            bg=PANEL,
            fg=MUTED,
            font=(FONT, 8),
            anchor="w",
            wraplength=0,
            justify="left",
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(0, 2))
        tk.Label(
            body,
            textvariable=self.mode_focus_var,
            bg=PANEL,
            fg=TEXT,
            font=(FONT, 8),
            anchor="w",
            wraplength=0,
            justify="left",
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(0, 6))
        rows = (
            ("乐器", self.instrument_var, [item[0] for item in INSTRUMENT_ITEMS], 4),
            ("调弦", self.tuning_var, [item[0] for item in TUNING_ITEMS], 5),
            ("变调夹", self.capo_var, ["0 品（无）"] + [f"{i} 品" for i in range(1, 13)], 6),
            ("量化", self.quantize_var, [item[0] for item in QUANTIZE_ITEMS], 7),
        )
        for label, variable, values, row in rows:
            ttk.Label(body, text=label, style="Muted.TLabel").grid(row=row, column=0, sticky="w", pady=3)
            box = ttk.Combobox(body, textvariable=variable, values=values, state="readonly", width=14)
            box.grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=3)
            if label == "乐器":
                self.instrument_box = box
            elif label == "调弦":
                self.tuning_box = box
            elif label == "变调夹":
                self.capo_box = box
            else:
                self.quantize_box = box
        self.instrument_box.bind("<<ComboboxSelected>>", lambda _event: self._sync_mode_from_instrument())
        ttk.Label(body, text="BPM", style="Muted.TLabel").grid(row=8, column=0, sticky="w", pady=3)
        self.bpm_entry = ttk.Entry(body, textvariable=self.bpm_var, width=10)
        self.bpm_entry.grid(row=8, column=1, sticky="ew", padx=(8, 0), pady=3)
        tk.Label(
            body,
            text=self._wrap_mode_text("BPM 留空=自动检测（30–300）。当前模式会决定优先看效果器分析还是和弦/调弦。"),
            bg=PANEL,
            fg=MUTED,
            font=(FONT, 8),
            anchor="w",
            wraplength=0,
            justify="left",
        ).grid(row=9, column=0, columnspan=2, sticky="w", pady=(6, 0))

        summary_card = self._make_card(side, "3 · 摘要")
        summary_card.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        body = summary_card._body  # type: ignore[attr-defined]
        items = [
            ("notes", "音符"),
            ("measures", "小节"),
            ("duration", "时长"),
            ("bpm", "速度"),
            ("instrument", "乐器"),
            ("tuning", "调弦"),
            ("capo", "变调夹"),
            ("engine", "引擎"),
            ("elapsed", "耗时"),
        ]
        for column in range(3):
            body.columnconfigure(column, weight=1)
        for index, (key, label) in enumerate(items):
            row, column = divmod(index, 3)
            cell = tk.Frame(body, bg=INSET, highlightbackground=BORDER_SOFT, highlightthickness=1, padx=8, pady=6)
            cell.grid(row=row, column=column, sticky="nsew", padx=(0, 6), pady=(0, 6))
            tk.Label(cell, text=label, bg=INSET, fg="#7e8ea2", font=(FONT, 8)).pack(anchor="w")
            tk.Label(cell, textvariable=self.stat_vars[key], bg=INSET, fg="#f2f7fe", font=(FONT, 9, "bold")).pack(anchor="w")

        wave_card = self._make_card(side, "4 · 波形")
        wave_card.grid(row=3, column=0, sticky="nsew")
        body = wave_card._body  # type: ignore[attr-defined]
        self.wave_canvas = tk.Canvas(body, bg=INSET, highlightbackground=BORDER_SOFT, highlightthickness=1, height=70)
        self.wave_canvas.pack(fill="both", expand=True)
        self.wave_canvas.bind("<Configure>", lambda _event: self._draw_waveform())
        self.wave_canvas.bind("<Button-1>", self._on_waveform_click)
        self.analysis_warnings_var = tk.StringVar(value="")
        tk.Label(
            body,
            text="可拖入音频；点击波形定位。播放时联动音符、TAB 与指板。",
            bg=PANEL,
            fg=MUTED,
            font=(FONT, 8),
            anchor="w",
            wraplength=280,
            justify="left",
        ).pack(fill="x", pady=(4, 0))
        tk.Label(
            body,
            textvariable=self.analysis_warnings_var,
            bg=PANEL,
            fg=WARN,
            font=(FONT, 8),
            anchor="w",
            wraplength=280,
            justify="left",
        ).pack(fill="x", pady=(2, 0))

        self.progress = ttk.Progressbar(summary_card._body, mode="indeterminate", length=200)  # type: ignore[attr-defined]
        self.progress.pack_forget()

    def _build_workspace(self) -> None:
        workspace = tk.Frame(self.root, bg=BG)
        workspace.grid(row=1, column=1, sticky="nsew", padx=(0, 12), pady=(8, 8))
        workspace.grid_rowconfigure(0, minsize=self._s(112), weight=0)
        workspace.grid_rowconfigure(1, minsize=self._s(136), weight=0)
        workspace.grid_rowconfigure(2, minsize=self._s(500), weight=1)
        workspace.grid_columnconfigure(0, weight=1)

        self._build_tab_card(workspace).grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        self._build_notes_card(workspace).grid(row=1, column=0, sticky="nsew", pady=(0, 8))
        self._build_analysis_area(workspace).grid(row=2, column=0, sticky="nsew")

    def _build_tab_card(self, parent: tk.Frame) -> tk.Frame:
        card = self._make_card(parent, "六线 TAB")
        card.grid_propagate(True)
        head = card._head  # type: ignore[attr-defined]
        self.copy_btn = ttk.Button(head, text="复制", style="Ghost.TButton", command=self.copy_tab, state="disabled")
        self.copy_btn.pack(side="right", padx=(6, 0))
        self.export_btn = ttk.Button(head, text="导出 TXT", style="Ghost.TButton", command=self.export_txt, state="disabled")
        self.export_btn.pack(side="right", padx=(6, 0))
        self.export_json_btn = ttk.Button(head, text="导出 JSON", style="Ghost.TButton", command=self.export_json, state="disabled")
        self.export_json_btn.pack(side="right", padx=(6, 0))
        self.export_pdf_btn = ttk.Button(
            head, text="导出 PDF", style="Ghost.TButton", command=self.export_tab_pdf, state="disabled"
        )
        self.export_pdf_btn.pack(side="right", padx=(6, 0))
        self.tab_view_btn = ttk.Button(
            head, text="技巧标注", style="Ghost.TButton", command=self.toggle_tab_view, state="disabled"
        )
        self.tab_view_btn.pack(side="right", padx=(6, 0))

        body = card._body  # type: ignore[attr-defined]
        self.technique_summary_label = tk.Label(
            body,
            textvariable=self.technique_summary_var,
            bg=PANEL,
            fg=MUTED,
            font=(FONT, 8),
            anchor="w",
        )
        self.technique_summary_label.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        self.tab_text = tk.Text(
            body,
            height=5,
            wrap="none",
            bg=INSET,
            fg=MONO,
            insertbackground=TEXT,
            relief="flat",
            bd=0,
            highlightbackground=BORDER_SOFT,
            highlightthickness=1,
            font=(MONO_FONT, 10),
            padx=10,
            pady=8,
        )
        ysb = ttk.Scrollbar(body, orient="vertical", command=self.tab_text.yview)
        xsb = ttk.Scrollbar(body, orient="horizontal", command=self.tab_text.xview)
        self.tab_text.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        self.tab_text.grid(row=1, column=0, sticky="nsew")
        ysb.grid(row=1, column=1, sticky="ns")
        xsb.grid(row=2, column=0, sticky="ew")
        body.grid_rowconfigure(1, weight=1)
        body.grid_columnconfigure(0, weight=1)
        self.tab_text.insert("1.0", "载入音频并分析后，这里显示六线 TAB。\n\n提示：默认只显示可见区域，可用右侧滚动条查看长曲。")
        self.tab_text.configure(state="disabled")
        return card

    def _build_notes_card(self, parent: tk.Frame) -> tk.Frame:
        card = self._make_card(parent, "音符")
        head = card._head  # type: ignore[attr-defined]
        tk.Label(head, textvariable=self.notes_title_var, bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(side="left", padx=(8, 0))
        self.notes_toggle_btn = ttk.Button(head, textvariable=self.notes_toggle_var, style="Ghost.TButton", command=self.toggle_notes, state="disabled")
        self.notes_toggle_btn.pack(side="right")
        tk.Label(
            head,
            text="默认折叠为前 5 行；展开只加载更多行，列表高度不变",
            bg=PANEL,
            fg=MUTED,
            font=(FONT, 8),
        ).pack(side="right", padx=(0, 12))

        body = card._body  # type: ignore[attr-defined]
        columns = ("index", "name", "start", "duration", "fingering", "velocity")
        headings = ("#", "音名", "开始", "时长", "弦 / 品", "力度")
        widths = (self._s(48), self._s(64), self._s(76), self._s(76), self._s(110), self._s(60))
        self.notes_tree = ttk.Treeview(body, columns=columns, show="headings", height=PREVIEW_NOTES, selectmode="none")
        for column, heading, width in zip(columns, headings, widths):
            self.notes_tree.heading(column, text=heading)
            anchor = "center" if column in ("index", "name", "velocity") else "w"
            self.notes_tree.column(column, width=width, anchor=anchor, stretch=column == "fingering")
        notes_ysb = ttk.Scrollbar(body, orient="vertical", command=self.notes_tree.yview)
        self.notes_tree.configure(yscrollcommand=notes_ysb.set)
        self.notes_tree.pack(side="left", fill="both", expand=True)
        self.notes_ysb = notes_ysb
        notes_ysb.pack(side="right", fill="y")
        self.notes_tree.tag_configure("active", background="#1e3a5f", foreground="#ffffff")
        self.notes_tree.bind("<ButtonRelease-1>", self._on_note_click)
        return card

    def _build_analysis_area(self, parent: tk.Frame) -> ttk.Notebook:
        notebook = ttk.Notebook(parent)
        self.notebook = notebook

        chord_tab = tk.Frame(notebook, bg=PANEL, padx=12, pady=10)
        self.chord_tab = chord_tab
        top = tk.Frame(chord_tab, bg=PANEL)
        top.pack(fill="x")
        tk.Label(top, textvariable=self.chord_key_var, bg=PANEL, fg=ACCENT, font=(FONT, 10, "bold"), anchor="w").pack(side="left")
        tk.Label(
            top,
            text="实验性",
            bg=INSET,
            fg=WARN,
            font=(FONT, 8),
            padx=6,
            pady=1,
            highlightbackground=BORDER,
            highlightthickness=1,
        ).pack(side="right")
        tk.Label(
            chord_tab, textvariable=self.chord_prog_var, bg=PANEL, fg=MUTED, font=(FONT, 9), anchor="w", justify="left", wraplength=760
        ).pack(fill="x", pady=(6, 8))
        chord_body = tk.Frame(chord_tab, bg=PANEL)
        chord_body.pack(fill="both", expand=True)
        self.chord_tree = ttk.Treeview(chord_body, columns=("time", "name", "confidence"), show="headings", height=3, selectmode="none")
        for column, heading, width, anchor in (
            ("time", "时间段", self._s(150), "w"),
            ("name", "和弦", self._s(90), "center"),
            ("confidence", "置信度", self._s(80), "center"),
        ):
            self.chord_tree.heading(column, text=heading)
            self.chord_tree.column(column, width=width, anchor=anchor, stretch=column == "time")
        chord_ysb = ttk.Scrollbar(chord_body, orient="vertical", command=self.chord_tree.yview)
        self.chord_tree.configure(yscrollcommand=chord_ysb.set)
        self.chord_tree.pack(side="left", fill="both", expand=True)
        chord_ysb.pack(side="right", fill="y")
        tk.Label(
            chord_tab, textvariable=self.chord_palette_var, bg=PANEL, fg=MUTED, font=(FONT, 8), anchor="w", justify="left", wraplength=840
        ).pack(fill="x", pady=(6, 0))
        self.chord_empty = tk.Label(
            chord_tab, text="分析后显示调性、和弦进行与吉他按法。", bg=PANEL, fg=MUTED, font=(FONT, 9), anchor="w"
        )
        self.chord_empty.pack(fill="x")

        effects_tab = tk.Frame(notebook, bg=PANEL, padx=12, pady=6)
        self.effects_tab = effects_tab
        effects_head = tk.Frame(effects_tab, bg=PANEL)
        effects_head.pack(fill="x")
        tk.Label(
            effects_head, text="启发式分析，不是真实设备建模，仅供参考。", bg=PANEL, fg=MUTED, font=(FONT, 8), anchor="w"
        ).pack(side="left")
        self.export_effects_pdf_btn = ttk.Button(
            effects_head,
            text="导出效果器分析 PDF",
            style="Ghost.TButton",
            command=self.export_effects_pdf,
            state="disabled",
        )
        self.export_effects_pdf_btn.pack(side="right")
        tk.Label(
            effects_tab, textvariable=self.effects_summary_var, bg=PANEL, fg=TEXT, font=(FONT, 9), anchor="w", justify="left", wraplength=760
        ).pack(fill="x", pady=(4, 6))
        self.effects_chain_box = tk.Frame(
            effects_tab, bg=INSET, highlightbackground=BORDER, highlightthickness=1, padx=8, pady=4
        )
        self.effects_chain_box.pack(fill="x", pady=(0, 6))
        tk.Label(
            self.effects_chain_box,
            text="建议效果链（按信号流顺序；灰显 = 当前信号中未启用）",
            bg=INSET,
            fg=MUTED,
            font=(FONT, 8),
            anchor="w",
        ).pack(fill="x")
        self.effects_chain_row = tk.Frame(self.effects_chain_box, bg=INSET)
        self.effects_chain_row.pack(fill="x", pady=(6, 0))
        for column in range(3):
            self.effects_chain_row.columnconfigure(column, weight=1)
        self.effects_chain_empty = tk.Label(
            self.effects_chain_row,
            textvariable=self.effects_chain_var,
            bg=INSET,
            fg=MUTED,
            font=(FONT, 8),
            anchor="w",
        )
        self.effects_chain_empty.grid(row=0, column=0, columnspan=3, sticky="w")
        self.effects_warnings_label = tk.Label(
            effects_tab,
            textvariable=self.effects_warnings_var,
            bg=PANEL,
            fg=WARN,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=760,
        )
        rows_wrap = tk.Frame(effects_tab, bg=PANEL)
        self.effects_rows_wrap = rows_wrap
        rows_canvas = tk.Canvas(rows_wrap, bg=PANEL, highlightthickness=0)
        rows_scroll = ttk.Scrollbar(rows_wrap, orient="vertical", command=rows_canvas.yview)
        rows_frame = tk.Frame(rows_canvas, bg=PANEL)
        rows_window = rows_canvas.create_window((0, 0), window=rows_frame, anchor="nw")

        def _sync_effect_rows(_event=None) -> None:
            rows_canvas.configure(scrollregion=rows_canvas.bbox("all"))
            rows_canvas.itemconfigure(rows_window, width=max(1, rows_canvas.winfo_width()))

        rows_frame.bind("<Configure>", _sync_effect_rows)
        rows_canvas.bind("<Configure>", _sync_effect_rows)
        rows_canvas.configure(yscrollcommand=rows_scroll.set)
        rows_canvas.pack(side="left", fill="both", expand=True)
        rows_scroll.pack(side="right", fill="y")
        self.effects_rows_canvas = rows_canvas
        self.effects_grid = rows_frame
        self.effects_grid.columnconfigure(0, weight=1, uniform="effect")
        self.effects_grid.columnconfigure(1, weight=1, uniform="effect")
        self._effect_widgets: dict[int, tuple[tk.Canvas, tk.Label]] = {}
        self._effect_meters = []
        self._effect_cards = []
        for index in range(6):
            card = tk.Frame(
                self.effects_grid,
                bg=INSET,
                highlightbackground=BORDER,
                highlightthickness=1,
                padx=8,
                pady=5,
            )
            row, column = divmod(index, 2)
            card.grid(row=row, column=column, sticky="nsew", padx=(0, 8) if column == 0 else (0, 0), pady=(0, 4))
            head = tk.Frame(card, bg=INSET)
            head.pack(fill="x")
            tk.Label(
                head,
                textvariable=self.effect_labels[index],
                bg=INSET,
                fg=MUTED,
                font=(FONT, 9),
                anchor="w",
            ).pack(side="left")
            value = tk.Label(
                head,
                textvariable=self.effect_values[index],
                bg=INSET,
                fg=TEXT,
                font=(FONT, 9, "bold"),
                anchor="e",
                justify="right",
            )
            value.pack(side="right")
            meter = tk.Canvas(card, bg=INSET, height=6, highlightthickness=0)
            meter.pack(fill="x", pady=(6, 0))
            meter.bind("<Configure>", lambda _event, i=index: self._draw_effect_meter(i))
            tk.Label(
                card,
                textvariable=self.effect_level_vars[index],
                bg=INSET,
                fg=MUTED,
                font=(FONT, 8),
                anchor="w",
            ).pack(fill="x", pady=(3, 0))
            tk.Label(
                card,
                textvariable=self.effect_detail_vars[index],
                bg=INSET,
                fg="#7d8fa8",
                font=(FONT, 8),
                anchor="w",
                justify="left",
                wraplength=320,
            ).pack(fill="x", pady=(1, 0))
            self._effect_meters.append(meter)
            self._effect_cards.append(card)
            self._effect_widgets[index] = (meter, value)
        self.effects_warnings_label.pack(side="bottom", fill="x", pady=(6, 0))
        self.effects_empty = tk.Label(
            effects_tab, text="分析后显示失真 / 音色 / 混响 / 延迟 / 压缩 / 噪声门参考。", bg=PANEL, fg=MUTED, font=(FONT, 9), anchor="w"
        )
        self.effects_empty.pack(side="bottom", fill="x")
        rows_wrap.pack(fill="both", expand=True)

        fret_tab = tk.Frame(notebook, bg=PANEL, padx=10, pady=8)
        self.fret_tab = fret_tab
        self.fret_canvas = tk.Canvas(fret_tab, bg=INSET, highlightbackground=BORDER_SOFT, highlightthickness=1)
        self.fret_canvas.pack(fill="both", expand=True)
        self.fret_canvas.bind("<Configure>", lambda _event: self._draw_fretboard())
        tk.Label(
            fret_tab, text="圆点 = 推算品位；0 = 空弦；指板 0–24 品。", bg=PANEL, fg=MUTED, font=(FONT, 8), anchor="w"
        ).pack(fill="x", pady=(4, 0))

        notebook.add(chord_tab, text="和弦解读")
        notebook.add(effects_tab, text="效果器分析")
        notebook.add(fret_tab, text="指板位置")
        return notebook

    def _build_statusbar(self) -> None:
        bar = tk.Frame(self.root, bg=BG, padx=12, pady=4)
        bar.grid(row=2, column=0, columnspan=2, sticky="ew")
        tk.Label(bar, textvariable=self.status_var, bg=BG, fg=MUTED, font=(FONT, 8), anchor="w").pack(side="left")
        tk.Label(bar, textvariable=self.hint_var, bg=BG, fg="#5b6c84", font=(FONT, 8), anchor="e").pack(side="right")

    def _make_card(self, parent: tk.Widget, title: str) -> tk.Frame:
        """带标题的卡片：``_head`` 为标题行，``_body`` 为内容区。"""
        outer = tk.Frame(parent, bg=PANEL, highlightbackground=BORDER, highlightthickness=1, bd=0)
        inner = tk.Frame(outer, bg=PANEL)
        inner.pack(fill="both", expand=True, padx=12, pady=10)
        head = tk.Frame(inner, bg=PANEL)
        head.pack(fill="x")
        accent = tk.Frame(head, bg=ACCENT, width=2, height=12)
        accent.pack(side="left", padx=(0, 8), pady=(2, 0))
        self._accent_bars.append(accent)
        tk.Label(head, text=title, bg=PANEL, fg=TEXT, font=(FONT, 10, "bold")).pack(side="left")
        divider = tk.Frame(inner, bg=BORDER_SOFT, height=1)
        divider.pack(fill="x", pady=(8, 0))
        body = tk.Frame(inner, bg=PANEL)
        body.pack(fill="both", expand=True, pady=(8, 0))
        outer._head = head  # type: ignore[attr-defined]
        outer._body = body  # type: ignore[attr-defined]
        outer._accent = accent  # type: ignore[attr-defined]
        return outer

    def _mini_button(self, parent: tk.Widget, text: str, command) -> tk.Button:
        """卡片内的小号扁平按钮（历史「载入 / 删除」等）。"""
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=CARD,
            fg=TEXT,
            activebackground="#1e2a38",
            activeforeground=TEXT,
            relief="flat",
            bd=0,
            font=(FONT, 8),
            padx=8,
            pady=3,
            cursor="hand2",
            highlightbackground=BORDER,
            highlightthickness=1,
        )

    # -- 样本历史 --------------------------------------------------------

    def _refresh_history_ui(self) -> None:
        entries = self.history_entries
        values = [f"{entry.get('name', '?')} · {format_file_size(entry.get('size'))}" for entry in entries]
        self._history_paths = [history_entry_path(entry, self.history_dir) for entry in entries]
        self.history_box.configure(values=values, state="readonly" if values else "disabled")
        if self.history_var.get() not in values:
            self.history_var.set(values[0] if values else "")
        state = "normal" if values else "disabled"
        self.history_load_btn.configure(state=state)
        self.history_delete_btn.configure(state=state)
        self.history_count_var.set(f"历史 {len(entries)}/{HISTORY_LIMIT}")

    def history_load_selected(self) -> None:
        if self._recording:
            self._set_status("正在录音，请先停止或取消录音后再载入历史样本。")
            return
        index = self.history_box.current()
        if index < 0 or index >= len(self._history_paths):
            return
        path = self._history_paths[index]
        if not path.is_file():
            self.history_entries = load_history(self.history_dir)
            self._refresh_history_ui()
            self._set_status("该历史样本文件已不存在，已从记录移除。")
            return
        self.load_path(path, auto_analyze=True, remember=False)

    def history_delete_selected(self) -> None:
        index = self.history_box.current()
        if index < 0 or index >= len(self.history_entries):
            return
        entry = self.history_entries[index]
        self.history_entries = delete_sample(str(entry.get("id", "")), self.history_dir)
        self._refresh_history_ui()
        self._set_status(f"已删除历史样本：{entry.get('name', '')}")

    # -- 事件 ------------------------------------------------------------

    def _post_ui(self, callback) -> None:
        """线程安全：后台线程只把回调排入队列，由主线程轮询执行。"""

        self._ui_queue.post(callback)

    def _start_ui_queue_poll(self) -> None:
        if self._ui_poll_after is None and not self._closed:
            try:
                self._ui_poll_after = self.root.after(40, self._drain_ui_queue)
            except tk.TclError:
                self._ui_poll_after = None

    def _drain_ui_queue(self) -> None:
        self._ui_poll_after = None
        if self._closed:
            return
        self._ui_queue.drain()
        if not self._closed:
            try:
                self._ui_poll_after = self.root.after(40, self._drain_ui_queue)
            except tk.TclError:
                self._ui_poll_after = None

    def _start_repaint_watchdog(self) -> None:
        if not sys.platform.startswith("win") or self._closed:
            return
        try:
            self._repaint_watchdog_after = self.root.after(3500, self._repaint_watchdog)
        except tk.TclError:
            self._repaint_watchdog_after = None

    def _repaint_watchdog(self) -> None:
        self._repaint_watchdog_after = None
        if self._closed:
            return
        try:
            if self.root.state() != "iconic":
                _force_windows_repaint(self.root)
        except tk.TclError:
            pass
        if not self._closed:
            try:
                self._repaint_watchdog_after = self.root.after(3500, self._repaint_watchdog)
            except tk.TclError:
                self._repaint_watchdog_after = None

    def _on_window_paint_event(self, _event=None) -> None:
        self._schedule_native_repaint(60)

    def _on_window_configure(self, _event=None) -> None:
        self._schedule_native_repaint(90)

    def _schedule_native_repaint(self, delay_ms: int = 80) -> None:
        if self._closed or not sys.platform.startswith("win"):
            return
        try:
            if self._repaint_after is not None:
                self.root.after_cancel(self._repaint_after)
        except (tk.TclError, ValueError):
            pass
        try:
            self._repaint_after = self.root.after(delay_ms, self._force_native_repaint)
        except tk.TclError:
            self._repaint_after = None

    def _force_native_repaint(self) -> None:
        self._repaint_after = None
        if self._closed:
            return
        try:
            _force_windows_repaint(self.root)
        except tk.TclError:
            pass

    def _bind_events(self) -> None:
        self.root.bind("<Control-o>", lambda _event: self.choose_file())
        self.root.bind("<Control-Return>", lambda _event: self.start_analysis())
        self.root.bind("<F5>", lambda _event: self.load_demo())
        self.root.bind("<space>", self._on_space)
        for sequence in ("<Map>", "<Visibility>", "<FocusIn>", "<Expose>"):
            self.root.bind(sequence, self._on_window_paint_event, add="+")
        self.root.bind("<Configure>", self._on_window_configure, add="+")
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _enable_drag_drop(self) -> None:
        def handle(paths) -> None:
            if self._recording:
                self._set_status("正在录音，请先停止或取消录音后再拖入音频。")
                return
            parsed = paths if paths and isinstance(paths[0], Path) else parse_drop_payload(paths)
            chosen = first_supported_audio(parsed)
            if chosen is None:
                messagebox.showerror(
                    "格式不支持",
                    "拖入的文件不是支持的音频。\n支持 wav / mp3 / flac / m4a / ogg / webm。",
                    parent=self.root,
                )
                return
            self.load_path(chosen)

        enable_file_drop(self.root, handle)

    def _on_space(self, event) -> str | None:
        widget = event.widget
        klass = ""
        try:
            klass = str(widget.winfo_class())
        except Exception:
            klass = ""
        if klass in {"Entry", "TEntry", "TCombobox", "Text"}:
            return None
        if self._recording or self.result is None:
            return None
        self.toggle_playback()
        return "break"

    # -- 录音 ------------------------------------------------------------

    def toggle_recording(self) -> None:
        if self._recording:
            self.stop_recording()
        else:
            self.start_recording()

    def _draw_record_level(self) -> None:
        canvas = getattr(self, "record_level_canvas", None)
        if canvas is None:
            return
        try:
            canvas.delete("all")
            width = max(1, canvas.winfo_width())
            height = max(1, canvas.winfo_height())
        except tk.TclError:
            return
        mode = normalize_play_mode(self.mode_var.get()) or DEFAULT_INSTRUMENT
        track = METER_TRACK_ACOUSTIC if mode == "acoustic" else METER_TRACK
        canvas.create_rectangle(0, 0, width, height, fill=track, outline="")
        level = max(0.0, min(1.0, float(self._record_level or 0.0)))
        fill_w = int(round(width * level))
        if fill_w > 0:
            color = "#ff7a7a" if level >= 0.92 else self._mode_accent()
            canvas.create_rectangle(0, 0, fill_w, height, fill=color, outline="")

    def _show_record_panel(self, visible: bool) -> None:
        panel = getattr(self, "record_panel", None)
        if panel is None:
            return
        if visible:
            if not panel.winfo_manager():
                anchor = getattr(self, "_history_row", None)
                if anchor is not None and anchor.winfo_manager():
                    panel.pack(fill="x", pady=(6, 0), before=anchor)
                else:
                    panel.pack(fill="x", pady=(6, 0))
        elif panel.winfo_manager():
            panel.pack_forget()

    def _cancel_record_tick(self) -> None:
        handle = getattr(self, "_record_tick_after", None)
        if handle is not None:
            try:
                self.root.after_cancel(handle)
            except (tk.TclError, ValueError):
                pass
            self._record_tick_after = None

    def _reset_record_ui(self) -> None:
        self._cancel_record_tick()
        self._recording = False
        self._record_level = 0.0
        self.record_status_var.set("")
        self._show_record_panel(False)
        self._draw_record_level()
        if hasattr(self, "record_btn"):
            self.record_btn.configure(text="● 录音", style="Ghost.TButton")
        self._update_action_state()

    def _on_record_auto_stop(self) -> None:
        self._post_ui(lambda: self.stop_recording() if self._recording else None)

    def _on_record_error(self, message: str) -> None:
        self._post_ui(lambda text=message: self._handle_record_error(text))

    def _handle_record_error(self, message: str) -> None:
        recorder = self._recorder
        self._recorder = None
        if recorder is not None:
            try:
                recorder.cancel()
            except Exception:
                pass
        self._reset_record_ui()
        detail = str(message or "未知录音错误").strip()
        self._set_status("录音失败：" + detail)
        self._set_hint("录音失败")
        if not self._closed:
            messagebox.showerror("录音失败", detail, parent=self.root)

    def _on_record_tick(self) -> None:
        self._record_tick_after = None
        if not self._recording or self._recorder is None:
            return
        elapsed = float(getattr(self._recorder, "elapsed_s", 0.0))
        level = float(getattr(self._recorder, "current_level", 0.0))
        self._record_level = level
        label = format_duration(elapsed)
        self.record_btn.configure(text=f"■ 停止 {label}")
        self.record_status_var.set(f"录音中 {label} · 音量 {int(round(level * 100))}%（最长 5 分钟）")
        self._draw_record_level()
        if not self._closed and self._recording:
            try:
                self._record_tick_after = self.root.after(100, self._on_record_tick)
            except tk.TclError:
                self._record_tick_after = None

    def start_recording(self) -> None:
        if self._recording:
            return
        if self.busy:
            self._set_status("正在分析中，请稍候再开始录音。")
            return
        supported, reason = recording_support()
        if not supported:
            self._set_status("无法录音：" + reason)
            messagebox.showerror("无法录音", reason, parent=self.root)
            return
        self._stop_playback()
        recorder = create_recorder(
            on_auto_stop=self._on_record_auto_stop,
            on_error=self._on_record_error,
        )
        try:
            recorder.start()
        except Exception as exc:  # noqa: BLE001
            try:
                recorder.cancel()
            except Exception:
                pass
            detail = str(exc).strip() or "无法打开麦克风。"
            self._set_status("录音失败：" + detail)
            messagebox.showerror("录音失败", detail, parent=self.root)
            return
        self._recorder = recorder
        self._recording = True
        self._record_level = 0.0
        self.record_btn.configure(text="■ 停止 0.0 s", style="Record.TButton")
        self.record_status_var.set("录音中 0.0 s · 音量 0%（最长 5 分钟）")
        self._show_record_panel(True)
        self._draw_record_level()
        self._update_action_state()
        self._set_status("正在录音…再次点击「停止」结束并自动分析，或点「取消」丢弃。")
        self._set_hint("录音中…")
        self._cancel_record_tick()
        try:
            self._record_tick_after = self.root.after(100, self._on_record_tick)
        except tk.TclError:
            self._record_tick_after = None

    def stop_recording(self) -> None:
        recorder = self._recorder
        if not self._recording or recorder is None:
            self._reset_record_ui()
            return
        self._recorder = None
        self._reset_record_ui()
        if not self._record_temp_dir:
            self._record_temp_dir = tempfile.mkdtemp(prefix="guitartab-rec-")
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = Path(self._record_temp_dir) / f"录音_{stamp}.wav"
        try:
            info = recorder.stop(target)
        except RecorderError as exc:
            detail = str(exc).strip() or "录音失败。"
            self._set_status("录音失败：" + detail)
            self._set_hint("录音失败")
            messagebox.showerror("录音失败", detail, parent=self.root)
            return
        except Exception as exc:  # noqa: BLE001
            detail = str(exc).strip() or "保存录音失败。"
            self._set_status("录音失败：" + detail)
            self._set_hint("录音失败")
            messagebox.showerror("录音失败", detail, parent=self.root)
            return
        max_peak = float(info.get("max_peak", 0.0))
        duration = float(info.get("duration", 0.0))
        self.load_path(target, auto_analyze=True, remember=True)
        if max_peak < 0.002:
            self._set_status(
                f"录音完成（{format_duration(duration)}），但音量极低（接近静音），请检查麦克风输入音量或是否静音。"
            )
        else:
            self._set_status(f"录音完成（{format_duration(duration)}），正在自动分析…")

    def cancel_recording(self) -> None:
        recorder = self._recorder
        self._recorder = None
        if recorder is not None:
            try:
                recorder.cancel()
            except Exception:
                pass
        self._reset_record_ui()
        self._set_status("已取消本次录音。")
        self._set_hint("已取消录音")

    # -- 文件与参数 ------------------------------------------------------

    def choose_file(self) -> None:
        if self._recording:
            self._set_status("正在录音，请先停止或取消录音后再选择文件。")
            return
        path = filedialog.askopenfilename(
            title="选择音频文件",
            filetypes=[
                ("音频文件", "*.wav *.mp3 *.flac *.m4a *.ogg *.webm"),
                ("所有文件", "*.*"),
            ],
        )
        if path:
            self.load_path(Path(path))

    def load_demo(self) -> None:
        if self._recording:
            self._set_status("正在录音，请先停止或取消录音后再载入示例。")
            return
        instrument_key = dict(INSTRUMENT_ITEMS).get(self.instrument_var.get(), DEFAULT_INSTRUMENT)
        path = resolve_demo_path(instrument=instrument_key)
        if path is None:
            expected = "assets/demo_acoustic.wav" if instrument_key == "acoustic" else "assets/demo_riff.wav"
            messagebox.showwarning(
                "示例不可用",
                f"未找到 {expected}。\n可运行 guitar-tab\\py.cmd tools/make_demo_acoustic.py 生成木吉他示例，"
                "或使用 guitar-tab\\py.cmd -m backend.benchmark --demo 生成电吉他示例。",
                parent=self.root,
            )
            return
        self.load_path(path, auto_analyze=True, remember=False)

    def load_path(self, path: Path, auto_analyze: bool = False, remember: bool = True) -> None:
        suffix = path.suffix.lower()
        if suffix not in SUPPORTED_EXTS:
            messagebox.showerror("格式不支持", f"不支持的文件类型：{suffix or '（无扩展名）'}。\n支持 wav / mp3 / flac / m4a / ogg / webm。", parent=self.root)
            return
        try:
            size = path.stat().st_size
        except OSError as exc:
            messagebox.showerror("无法读取文件", str(exc), parent=self.root)
            return
        if size > MAX_FILE_BYTES:
            messagebox.showerror("文件过大", "文件超过 64 MB 上限，请截取更短的片段。", parent=self.root)
            return
        self.audio_path = path
        self.file_var.set(path.name)
        self.file_meta_var.set(f"{format_file_size(size)} · {path.parent}")
        self._clear_results()
        self._load_waveform_async(path)
        self._set_status(f"已载入 {path.name}，点击「开始分析」。")
        self._update_action_state()
        self._set_hint(f"就绪 · {path.name}")
        if remember:
            self.history_entries = remember_sample(path, self.history_dir)
            self._refresh_history_ui()
        if auto_analyze:
            self.root.after(120, self.start_analysis)

    def _load_waveform_async(self, path: Path) -> None:
        self._waveform_seq += 1
        seq = self._waveform_seq

        def apply(samples, sr: int) -> None:
            if self._closed or seq != self._waveform_seq:
                return
            self._set_waveform(samples, sr)

        def worker() -> None:
            try:
                samples, sr = load_audio(str(path))
                payload = (samples, sr)
            except Exception:
                payload = (None, 0)
            self._post_ui(lambda result=payload: apply(*result))

        threading.Thread(target=worker, daemon=True).start()

    def _set_waveform(self, samples, sr: int) -> None:
        self.wave_samples = samples
        self.wave_sr = sr
        self.wave_duration = (len(samples) / sr) if samples is not None and sr else 0.0
        self._draw_waveform()

    def _params(self) -> dict:
        instrument = dict(INSTRUMENT_ITEMS).get(self.instrument_var.get())
        if instrument is None:
            raise ValueError("未知乐器。")
        tuning = dict(TUNING_ITEMS).get(self.tuning_var.get())
        if tuning is None:
            raise ValueError("未知调弦。")
        capo = parse_capo(self.capo_var.get())
        quantize = dict(QUANTIZE_ITEMS).get(self.quantize_var.get(), DEFAULT_QUANTIZE)
        bpm = parse_bpm(self.bpm_var.get())
        return {"instrument": instrument, "tuning": tuning, "capo": capo, "quantize": quantize, "bpm": bpm}

    # -- 分析 ------------------------------------------------------------

    def start_analysis(self) -> None:
        if self._recording:
            self._set_status("正在录音，请先停止或取消录音后再分析。")
            return
        if self.busy or self.audio_path is None:
            return
        try:
            params = self._params()
        except ValueError as exc:
            messagebox.showerror("参数有误", str(exc), parent=self.root)
            return
        self.busy = True
        self._analysis_seq += 1
        seq = self._analysis_seq
        self._stop_playback()
        self._update_action_state()
        self._render_effects({})
        self.effects_summary_var.set("正在重新进行效果器分析，旧结果已清除。")
        if hasattr(self, "copy_btn"):
            self.copy_btn.configure(state="disabled")
        if hasattr(self, "export_btn"):
            self.export_btn.configure(state="disabled")
        if hasattr(self, "export_pdf_btn"):
            self.export_pdf_btn.configure(state="disabled")
        if hasattr(self, "tab_view_btn"):
            self.tab_view_btn.configure(state="disabled")
        if hasattr(self, "technique_summary_var"):
            self.technique_summary_var.set("")
        if hasattr(self, "export_effects_pdf_btn"):
            self.export_effects_pdf_btn.configure(state="disabled")
        self._set_status("正在分析：解码 → 底噪抑制 → 起音 → 音高 → 指法 → 和弦/效果器分析…")
        self._set_hint("分析中…")
        self._start_progress()
        path = self.audio_path

        def worker() -> None:
            try:
                result = transcribe_file(
                    str(path),
                    instrument=params["instrument"],
                    tuning=params["tuning"],
                    capo=params["capo"],
                    quantize=params["quantize"],
                    bpm=params["bpm"],
                    engine="auto",
                )
                self._post_ui(lambda r=result, s=seq: self._on_result(r, s))
            except Exception as exc:  # noqa: BLE001 - GUI 边界统一提示
                self._post_ui(lambda e=exc, s=seq: self._on_error(e, s))

        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()

    def _resume_mode_analysis(self) -> bool:
        if not self._pending_mode_reanalyze:
            return False
        self._pending_mode_reanalyze = False
        if self.audio_path is None:
            return False
        self.start_analysis()
        return True

    def _on_result(self, result: dict, seq: int | None = None) -> None:
        if seq is not None and seq != self._analysis_seq:
            self.busy = False
            self._stop_progress()
            self._update_action_state()
            self._resume_mode_analysis()
            return
        current = normalize_play_mode(self.mode_var.get()) or DEFAULT_INSTRUMENT
        incoming = result_instrument(result)
        if incoming != current:
            self.busy = False
            self._stop_progress()
            self._clear_results()
            self._update_action_state()
            self._set_status("分析结果与当前模式不一致，已丢弃，正在按当前模式重新分析…")
            if self.audio_path is not None:
                self.start_analysis()
            return
        self.busy = False
        self.result = result
        self._stop_progress()
        self._render_result(result)
        self._update_action_state()
        meta = result.get("meta") or {}
        elapsed = meta.get("elapsed_ms")
        engine = (meta.get("engine") or {}).get("name", "numpy")
        warning_note = ""
        warnings = [str(item) for item in (meta.get("warnings") or []) if str(item).strip()]
        if warnings:
            warning_note = " · " + warnings[0]
        self._set_status(
            f"分析完成：{MODE_LABELS[current]} · {meta.get('note_count', 0)} 个音符 · {engine} · {elapsed} ms{warning_note}"
        )
        self._set_hint(f"完成 · {MODE_LABELS[current]} · {engine} · {format_duration(meta.get('duration'))}")
        self._resume_mode_analysis()

    def _on_error(self, exc: Exception, seq: int | None = None) -> None:
        if seq is not None and seq != self._analysis_seq:
            self.busy = False
            self._stop_progress()
            self._update_action_state()
            self._resume_mode_analysis()
            return
        self.busy = False
        self._stop_progress()
        self._update_action_state()
        if self._resume_mode_analysis():
            return
        message = str(exc).strip() or "分析失败，请更换音频后重试。"
        if not any("\u4e00" <= ch <= "\u9fff" for ch in message):
            message = "分析失败：" + message
        if isinstance(exc, AudioDecodeError):
            title = "无法解码音频"
        elif isinstance(exc, ValueError):
            title = "分析失败"
        else:
            title = "分析失败"
        current = normalize_play_mode(self.mode_var.get()) or DEFAULT_INSTRUMENT
        if self.result is None or result_instrument(self.result) != current:
            self._clear_results()
            self.effects_summary_var.set("效果器分析失败：" + message)
        else:
            self._render_effects((self.result.get("analysis") or {}).get("effects") or {})
            self._update_action_state()
        self._set_status(f"失败：{message}")
        self._set_hint("分析失败，可重试或更换音频")
        messagebox.showerror(title, message, parent=self.root)

    def _start_progress(self) -> None:
        self.progress = getattr(self, "progress", None)
        if self.progress is not None:
            self.progress.pack_forget()

    def _stop_progress(self) -> None:
        pass

    # -- 渲染 ------------------------------------------------------------

    def _render_result(self, result: dict) -> None:
        meta = result.get("meta") or {}
        tab = result.get("tab") or {}
        analysis = result.get("analysis") or {}
        self._render_stats(meta)
        self._render_tab(tab)
        self._render_chord_view(analysis.get("chords") or {})
        self._render_effects(analysis.get("effects") or {})
        self.notes_expanded = False
        self._full_note_rows = note_rows(result)
        self._render_notes()
        self.notes_toggle_btn.configure(state="normal" if len(self._full_note_rows) > PREVIEW_NOTES else "disabled")
        self._draw_fretboard()
        self._draw_waveform()
        self.notes_title_var.set(f"音符 · {len(self._full_note_rows)}")
        self.copy_btn.configure(state="normal")
        self.export_btn.configure(state="normal")
        if hasattr(self, "export_json_btn"):
            self.export_json_btn.configure(state="normal")
        self.export_pdf_btn.configure(state="normal")
        if hasattr(self, "tab_view_btn"):
            self.tab_view_btn.configure(state="normal")
        effects = analysis.get("effects") or {}
        self.export_effects_pdf_btn.configure(state="normal" if effects.get("available") else "disabled")
        warnings = [str(item) for item in (meta.get("warnings") or []) if str(item).strip()]
        if hasattr(self, "analysis_warnings_var"):
            self.analysis_warnings_var.set("；".join(warnings))
        self._active_index = -1
        self._apply_mode_ui()
        self._update_play_state()
        self._schedule_native_repaint(90)

    def _render_stats(self, meta: dict) -> None:
        tuning_key = meta.get("tuning")
        label = TUNINGS.get(tuning_key, {}).get("label", tuning_key or "—") if isinstance(tuning_key, str) else "—"
        engine = (meta.get("engine") or {}).get("name", "—")
        instrument_key = meta.get("instrument", DEFAULT_INSTRUMENT)
        instrument_label = meta.get("instrument_label") or INSTRUMENTS.get(instrument_key, str(instrument_key))
        self.stat_vars["notes"].set(str(meta.get("note_count", "—")))
        self.stat_vars["measures"].set("—")
        self.stat_vars["duration"].set(format_duration(meta.get("duration")))
        self.stat_vars["bpm"].set(str(meta.get("tempo_bpm", "—")))
        self.stat_vars["instrument"].set(str(instrument_label))
        self.stat_vars["tuning"].set(label)
        self.stat_vars["capo"].set(str(meta.get("capo", "—")))
        self.stat_vars["engine"].set(str(engine))
        self.stat_vars["elapsed"].set(f"{meta.get('elapsed_ms', '—')} ms")

    def _current_techniques(self) -> dict:
        analysis = (self.result or {}).get("analysis") or {}
        tech = analysis.get("techniques") or {}
        return tech if isinstance(tech, dict) else {}

    def _displayed_tab_lines(self, tab: dict) -> list[str]:
        tech = self._current_techniques()
        annotated = tech.get("annotated_ascii") or []
        if self._tab_view_mode == "refined" and tech.get("available") and isinstance(annotated, list) and len(annotated) == 6:
            return [str(line) for line in annotated]
        return [str(line) for line in (tab.get("ascii") or [])]

    def toggle_tab_view(self) -> None:
        self._tab_view_mode = "standard" if self._tab_view_mode == "refined" else "refined"
        if hasattr(self, "tab_view_btn"):
            self.tab_view_btn.configure(text="技巧标注" if self._tab_view_mode == "refined" else "标准 TAB")
        if self.result is not None:
            tab = (self.result or {}).get("tab") or {}
            self._render_tab(tab)
            self._draw_fretboard()
            self._sync_playhead_views()

    def _render_tab(self, tab: dict) -> None:
        lines = self._displayed_tab_lines(tab)
        text = "\n".join(lines) if lines else "（没有可显示的 TAB）"
        self.tab_text.configure(state="normal")
        self.tab_text.delete("1.0", "end")
        self.tab_text.insert("1.0", text)
        self.tab_text.tag_configure("playhead", background=self._mode_accent(), foreground="#04121f")
        self.tab_text.configure(state="disabled")
        if hasattr(self, "technique_summary_var"):
            self.technique_summary_var.set(technique_summary_line(self._current_techniques(), self._active_index))
        if hasattr(self, "tab_view_btn"):
            self.tab_view_btn.configure(text="技巧标注" if self._tab_view_mode == "refined" else "标准 TAB")
        # measures 统计（若可用）
        measures = tab.get("measures") or []
        if measures:
            self.stat_vars["measures"].set(str(len(measures)))
        self._highlight_tab_position(None)

    def _visible_note_slice(self) -> tuple[int, list[tuple[str, ...]]]:
        rows = self._full_note_rows
        if self.notes_expanded or len(rows) <= PREVIEW_NOTES:
            return 0, rows
        if self._active_index >= 0:
            start = max(0, min(self._active_index - 1, len(rows) - PREVIEW_NOTES))
            return start, rows[start : start + PREVIEW_NOTES]
        return 0, rows[:PREVIEW_NOTES]

    def _render_notes(self) -> None:
        for item in self.notes_tree.get_children():
            self.notes_tree.delete(item)
        start, rows = self._visible_note_slice()
        for offset, row in enumerate(rows):
            index = start + offset
            tags = ("active",) if index == self._active_index else ()
            self.notes_tree.insert("", "end", iid=str(index), values=row, tags=tags)
        total = len(self._full_note_rows)
        shown = len(rows)
        self.notes_toggle_var.set("收起" if self.notes_expanded else f"展开全部（{total}）")
        self.notes_title_var.set(f"音符 · 显示 {shown}/{total}" if total else "音符")

    def toggle_notes(self) -> None:
        if len(self._full_note_rows) <= PREVIEW_NOTES:
            return
        self.notes_expanded = not self.notes_expanded
        self._render_notes()
        # 展开/收起只改变加载行数，不改变 Treeview 高度（内部滚动）。

    def _render_chord_view(self, chords: dict) -> None:
        view = chord_view(chords)
        if not chords or not chords.get("available"):
            self.chord_key_var.set("调性：—")
            self.chord_prog_var.set("进行：—")
            self.chord_palette_var.set("按法：—")
            for item in self.chord_tree.get_children():
                self.chord_tree.delete(item)
            if not self.chord_empty.winfo_manager():
                self.chord_empty.pack(fill="x")
            return
        if self.chord_empty.winfo_manager():
            self.chord_empty.pack_forget()
        self.chord_key_var.set(view["key_line"])
        self.chord_prog_var.set("进行：" + view["progression"])
        self.chord_palette_var.set(view["palette_line"])
        for item in self.chord_tree.get_children():
            self.chord_tree.delete(item)
        for row in view["segment_rows"]:
            self.chord_tree.insert("", "end", values=row)

    def _render_effects(self, effects: dict) -> None:
        effects = effects or {}
        rows = effect_rows(effects)
        self.effects_warnings_var.set(effect_warnings_text(effects))
        if not rows:
            summary = str(effects.get("summary") or "").strip()
            self.effects_summary_var.set(summary or "分析后显示效果器分析结果。")
            self._render_effect_chain({})
            for index in range(6):
                self.effect_labels[index].set("—")
                self.effect_values[index].set("—")
                self.effect_level_vars[index].set("")
                self.effect_detail_vars[index].set("")
                self.effect_percent[index].set(0)
                self._effect_meter_state[index] = {"percent": 0, "unknown": True}
                self._draw_effect_meter(index)
            wrap = getattr(self, "effects_rows_wrap", None)
            if wrap is not None and wrap.winfo_manager():
                wrap.pack_forget()
            if not self.effects_empty.winfo_manager():
                self.effects_empty.pack(side="bottom", fill="x")
            self._schedule_native_repaint(90)
            return
        if self.effects_empty.winfo_manager():
            self.effects_empty.pack_forget()
        wrap = getattr(self, "effects_rows_wrap", None)
        if wrap is not None and not wrap.winfo_manager():
            wrap.pack(fill="both", expand=True)
        summary = effects.get("summary") or "启发式分析，仅供参考。"
        confidence = effects.get("confidence")
        if confidence:
            summary = f"置信度：{confidence} · {summary}"
        self.effects_summary_var.set(summary)
        self._render_effect_chain(effects)
        for index in range(6):
            if index < len(rows):
                row = rows[index]
                self.effect_labels[index].set(row["label"])
                self.effect_values[index].set(row["value"])
                self.effect_level_vars[index].set(row.get("level") or "")
                self.effect_detail_vars[index].set(effect_details_line(row))
                percent = row["percent"]
                known = percent is not None
                self.effect_percent[index].set(int(percent) if known else 0)
                self._effect_meter_state[index] = {"percent": int(percent) if known else 0, "unknown": not known}
            else:
                self.effect_labels[index].set("—")
                self.effect_values[index].set("—")
                self.effect_level_vars[index].set("")
                self.effect_detail_vars[index].set("")
                self.effect_percent[index].set(0)
                self._effect_meter_state[index] = {"percent": 0, "unknown": True}
            self._draw_effect_meter(index)
        self._schedule_native_repaint(90)

    # -- 绘制 ------------------------------------------------------------

    def _draw_waveform(self) -> None:
        canvas = getattr(self, "wave_canvas", None)
        if canvas is None:
            return
        canvas.delete("all")
        width = max(1, canvas.winfo_width())
        height = max(1, canvas.winfo_height())
        canvas.create_rectangle(0, 0, width, height, fill=INSET, outline="")
        mid = height / 2
        canvas.create_line(0, mid, width, mid, fill="#1b2a3b")
        if self.wave_samples is None or self.wave_sr <= 0:
            canvas.create_text(width / 2, mid, text="选择音频后显示波形", fill="#5b6c84", font=(FONT, 9))
            return
        try:
            import numpy as np

            samples = np.asarray(self.wave_samples, dtype="float64")
            if samples.size == 0:
                return
            buckets = max(1, width)
            step = max(1, samples.size // buckets)
            usable = buckets * step
            trimmed = np.abs(samples[:usable]).reshape(buckets, step).max(axis=1)
            scale = float(np.max(trimmed)) or 1.0
            for index, value in enumerate(trimmed):
                amplitude = (value / scale) * (height / 2 - self._s(6))
                canvas.create_line(index, mid - amplitude, index, mid + amplitude, fill=self._mode_accent())
        except Exception:
            canvas.create_text(width / 2, mid, text="波形不可用", fill="#4b5f7a", font=(FONT, 9))
            return
        label_y = height - self._s(9)
        left_x = self._s(6)
        canvas.create_rectangle(
            left_x - self._s(4), label_y - self._s(8), left_x + self._s(58), label_y + self._s(8), fill=INSET, outline=""
        )
        canvas.create_text(left_x, label_y, text="0.0 s", fill="#5b6c84", anchor="w", font=(FONT, 8))
        total = format_duration(self.wave_duration)
        right_x = width - self._s(6)
        canvas.create_rectangle(
            right_x - self._s(64), label_y - self._s(8), right_x + self._s(4), label_y + self._s(8), fill=INSET, outline=""
        )
        canvas.create_text(right_x, label_y, text=f"{total}", fill="#5b6c84", anchor="e", font=(FONT, 8))
        duration = self.wave_duration or 0.0
        if duration > 0:
            # 在波形顶部绘制技巧色标细条
            for ev in technique_events(self.result):
                techs = ev.get("techniques") or []
                if not techs or not isinstance(techs[0], dict):
                    continue
                t_type = str(techs[0].get("type") or "")
                color = _TECH_COLORS.get(t_type)
                if not color:
                    continue
                ev_start = max(0.0, float(ev.get("start") or 0.0))
                ev_dur = max(0.03, float(ev.get("duration") or 0.03))
                x1 = int(round(max(0.0, min(1.0, ev_start / duration)) * (width - 1)))
                x2 = max(x1 + self._s(3), int(round(max(0.0, min(1.0, (ev_start + ev_dur) / duration)) * (width - 1))))
                canvas.create_rectangle(x1, 0, min(width, x2), self._s(4), fill=color, outline="")
            ratio = max(0.0, min(1.0, self._current_playhead() / duration))
            x = int(round(ratio * (width - 1)))
            canvas.create_line(x, 0, x, height, fill="#f2f7fe", width=2)

    def _draw_fretboard(self) -> None:
        canvas = getattr(self, "fret_canvas", None)
        if canvas is None:
            return
        canvas.delete("all")
        width = max(1, canvas.winfo_width())
        height = max(1, canvas.winfo_height())
        if width < 40 or height < 40:
            return
        tab = (self.result or {}).get("tab") or {}
        tech = self._current_techniques()
        events = technique_events(self.result) if self._tab_view_mode == "refined" else []
        if events:
            points = []
            seen_pts: set[tuple[int, int]] = set()
            for ev in events:
                try:
                    s_num = int(ev.get("string"))
                    f_num = int(ev.get("fret"))
                except (TypeError, ValueError):
                    continue
                if 1 <= s_num <= 6 and 0 <= f_num <= MAX_FRET and (s_num, f_num) not in seen_pts:
                    seen_pts.add((s_num, f_num))
                    points.append((s_num, f_num))
        else:
            points = fretboard_points(tab)
        tuning_key = ((self.result or {}).get("meta") or {}).get("tuning") or "standard"
        names = TUNINGS.get(tuning_key, {}).get("names", ("e", "B", "G", "D", "A", "E"))
        left, right = self._s(34), width - self._s(16)
        top, bottom = self._s(30), height - self._s(26)
        string_gap = (bottom - top) / 5
        fret_count = MAX_FRET
        step = (right - left) / (fret_count + 1)
        for index in range(6):
            y = top + index * string_gap
            canvas.create_line(left, y, right, y, fill="#22344a", width=2 if index == 0 else 1)
            canvas.create_text(self._s(12), y, text=names[index], fill=MUTED, anchor="w", font=(MONO_FONT, 9))
        for fret in range(fret_count + 1):
            x = left + fret * step
            color = "#9fb3cc" if fret == 0 else "#1e2a3a"
            canvas.create_line(x, top - self._s(6), x, bottom + self._s(6), fill=color, width=2 if fret == 0 else 1)
            if fret > 0:
                canvas.create_text(x - step / 2, top - self._s(14), text=str(fret), fill="#6b7f96", font=(FONT, 7))
        active = None
        active_event = None
        if events:
            for idx, ev in enumerate(events):
                if int(ev.get("index", idx)) == self._active_index:
                    active_event = ev
                    active = ev
                    break
        if active is None:
            positions = tab.get("positions") or []
            if 0 <= self._active_index < len(positions):
                active = positions[self._active_index]

        # 左手 4 品把位框
        if active_event is not None:
            hand_span = active_event.get("hand_span") or []
            if isinstance(hand_span, (list, tuple)) and len(hand_span) == 2:
                try:
                    span_lo = max(1, int(hand_span[0]))
                    span_hi = min(MAX_FRET, int(hand_span[1]))
                    bx1 = left + (span_lo - 1) * step
                    bx2 = left + span_hi * step
                    canvas.create_rectangle(
                        bx1,
                        top - self._s(8),
                        bx2,
                        bottom + self._s(8),
                        outline=self._mode_accent(),
                        dash=(3, 2),
                        width=1,
                    )
                except (TypeError, ValueError):
                    pass

        # 激活音符的滑音 / 击勾弦同弦路径连线
        if active_event is not None:
            for tr in tech.get("transitions") or []:
                if not isinstance(tr, dict):
                    continue
                if tr.get("from_index") != self._active_index and tr.get("to_index") != self._active_index:
                    continue
                try:
                    t_str = int(tr.get("string"))
                    f1 = int(tr.get("from_fret"))
                    f2 = int(tr.get("to_fret"))
                except (TypeError, ValueError):
                    continue
                if not 1 <= t_str <= 6:
                    continue
                ty = top + (t_str - 1) * string_gap
                tx1 = left - self._s(12) if f1 == 0 else left + f1 * step - step * 0.15
                tx2 = left - self._s(12) if f2 == 0 else left + f2 * step - step * 0.15
                t_type = str(tr.get("type") or "")
                line_color = _TECH_COLORS.get(t_type, self._mode_accent())
                canvas.create_line(tx1, ty, tx2, ty, fill=line_color, width=3)

        for string, fret in points:
            y = top + (string - 1) * string_gap
            if fret == 0:
                x = left - self._s(12)
            else:
                x = left + fret * step - step * 0.15
            radius = self._s(6)
            is_active = (
                active is not None
                and int(active.get("string") or 0) == string
                and int(active.get("fret") or -1) == fret
            )
            fill = "#f2f7fe" if is_active else self._mode_accent()
            canvas.create_oval(
                x - radius,
                y - radius,
                x + radius,
                y + radius,
                fill=fill,
                outline="#ffffff" if is_active else "",
                width=2 if is_active else 1,
            )
            canvas.create_text(x, y, text=str(fret), fill="#04121f", font=(FONT, 8, "bold"))
            if is_active and active_event is not None:
                finger = active_event.get("finger")
                if isinstance(finger, int) and finger in _FINGER_SHORT:
                    canvas.create_text(
                        x,
                        y - radius - self._s(7),
                        text=_FINGER_SHORT[finger],
                        fill="#f2f7fe",
                        font=(FONT, 7, "bold"),
                    )
        if not points:
            canvas.create_text(width / 2, top + (bottom - top) / 2, text="分析后显示指板位置", fill="#4b5f7a", font=(FONT, 9))

    # -- 试听 ------------------------------------------------------------

    def _update_play_state(self) -> None:
        can_play = self.audio_path is not None and self.result is not None
        self.play_btn.configure(state="normal" if can_play else "disabled")

    def _current_playhead(self) -> float:
        if getattr(self, "_playing", False):
            elapsed = max(0.0, time.perf_counter() - float(self._play_started or 0.0))
            return min(float(self.wave_duration or 0.0), float(self._play_offset or 0.0) + elapsed)
        return float(self._play_offset or 0.0)

    def _ensure_wave_samples(self) -> bool:
        if self.wave_samples is not None and self.wave_sr > 0:
            return True
        if self.audio_path is None:
            return False
        try:
            samples, sr = load_audio(str(self.audio_path))
        except Exception:
            return False
        self._set_waveform(samples, sr)
        return self.wave_samples is not None and self.wave_sr > 0

    def toggle_playback(self) -> None:
        if self.audio_path is None or self.result is None:
            return
        if getattr(self, "_playing", False):
            self._pause_playback()
            self._set_status("已暂停试听。点击波形、音符或 TAB 可定位。")
            return
        try:
            self._start_playback_from(self._play_offset)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("试听失败", str(exc), parent=self.root)
            return
        self._set_status(f"正在试听：{self.audio_path.name}")

    def seek_playback(self, seconds: float, resume: bool | None = None) -> None:
        duration = float(self.wave_duration or 0.0)
        target = max(0.0, min(duration, float(seconds or 0.0)))
        was_playing = bool(getattr(self, "_playing", False))
        if was_playing:
            self._halt_audio()
        self._play_offset = target
        self._sync_playhead_views()
        should_resume = was_playing if resume is None else bool(resume)
        if should_resume and self.result is not None:
            try:
                self._start_playback_from(target)
            except Exception as exc:  # noqa: BLE001
                messagebox.showerror("试听失败", str(exc), parent=self.root)

    def _on_waveform_click(self, event) -> None:
        if self.wave_duration <= 0:
            return
        width = max(1, self.wave_canvas.winfo_width())
        ratio = max(0.0, min(1.0, float(event.x) / float(width)))
        self.seek_playback(ratio * self.wave_duration)

    def _on_note_click(self, event) -> None:
        item = self.notes_tree.identify_row(event.y)
        if not item:
            return
        try:
            index = int(item)
        except ValueError:
            return
        positions = ((self.result or {}).get("tab") or {}).get("positions") or []
        notes = (self.result or {}).get("notes") or []
        start = None
        if 0 <= index < len(positions):
            start = positions[index].get("start")
        elif 0 <= index < len(notes):
            start = notes[index].get("start")
        if start is None:
            return
        self.seek_playback(float(start), resume=True if getattr(self, "_playing", False) else False)
        self._active_index = index
        self._sync_playhead_views()

    def _start_playback_from(self, start_s: float) -> None:
        if not self._ensure_wave_samples():
            raise RuntimeError("无法读取音频波形，暂时不能试听。")
        self._halt_audio()
        temp_dir = tempfile.mkdtemp(prefix="guitartab-desktop-")
        wav_path = Path(temp_dir) / "play.wav"
        write_playback_wav(wav_path, self.wave_samples, self.wave_sr, start_s)
        self._play_wav_path = str(wav_path)
        self._temp_playback = str(wav_path)
        self._start_playback(wav_path)
        self._playing = True
        self._play_offset = max(0.0, float(start_s or 0.0))
        self._play_started = time.perf_counter()
        self.play_btn.configure(text="❚❚ 暂停")
        remain = max(0.05, float(self.wave_duration or 0.0) - self._play_offset)
        if self._play_after:
            try:
                self.root.after_cancel(self._play_after)
            except tk.TclError:
                pass
        self._play_after = self.root.after(int((remain + 0.15) * 1000), self._playback_finished)
        self._schedule_play_tick()

    def _schedule_play_tick(self) -> None:
        if self._play_tick:
            try:
                self.root.after_cancel(self._play_tick)
            except tk.TclError:
                pass
        self._play_tick = self.root.after(40, self._on_play_tick)

    def _on_play_tick(self) -> None:
        self._play_tick = None
        if not getattr(self, "_playing", False):
            return
        self._sync_playhead_views()
        if self._current_playhead() >= float(self.wave_duration or 0.0) - 1e-3:
            self._playback_finished()
            return
        self._schedule_play_tick()

    def _sync_playhead_views(self) -> None:
        positions = ((self.result or {}).get("tab") or {}).get("positions") or []
        index = find_active_position(positions, self._current_playhead())
        changed = index != self._active_index
        self._active_index = index
        self._draw_waveform()
        self._draw_fretboard()
        position = positions[index] if 0 <= index < len(positions) else None
        if self._tab_view_mode == "refined":
            for idx, ev in enumerate(technique_events(self.result)):
                if int(ev.get("index", idx)) == index:
                    position = ev
                    break
        if changed:
            self._render_notes()
        if hasattr(self, "technique_summary_var"):
            self.technique_summary_var.set(technique_summary_line(self._current_techniques(), self._active_index))
        self._highlight_tab_position(position)

    def _highlight_tab_position(self, position: dict | None) -> None:
        tab_widget = getattr(self, "tab_text", None)
        if tab_widget is None:
            return
        tab_widget.configure(state="normal")
        tab_widget.tag_remove("playhead", "1.0", "end")
        tab = (self.result or {}).get("tab") or {}
        display_lines = self._displayed_tab_lines(tab)
        tab_for_span = dict(tab, ascii=display_lines) if len(display_lines) == 6 else tab
        span = tab_highlight_span(tab_for_span, position)
        if span is not None:
            line, start, end = span
            tab_widget.tag_add("playhead", f"{line + 1}.{start}", f"{line + 1}.{end}")
            tab_widget.see(f"{line + 1}.{start}")
        tab_widget.configure(state="disabled")

    def _start_playback(self, path: Path) -> None:
        if sys.platform.startswith("win"):
            import winsound

            winsound.PlaySound(
                str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
            )
            return
        command = _posix_audio_command(str(path))
        if not command:
            raise RuntimeError("未找到可用的音频播放器（afplay / paplay / aplay / ffplay），请使用网页版播放。")
        self._play_proc = subprocess.Popen(
            command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )

    def _halt_audio(self) -> None:
        proc = getattr(self, "_play_proc", None)
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.terminate()
            except OSError:
                pass
            self._play_proc = None
        if sys.platform.startswith("win"):
            try:
                import winsound

                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:  # noqa: BLE001
                pass
        for attr in ("_play_after", "_play_tick"):
            handle = getattr(self, attr, None)
            if handle:
                try:
                    self.root.after_cancel(handle)
                except tk.TclError:
                    pass
                setattr(self, attr, None)

    def _pause_playback(self) -> None:
        self._play_offset = self._current_playhead()
        self._playing = False
        self._halt_audio()
        if hasattr(self, "play_btn"):
            self.play_btn.configure(text="▶ 试听")
        self._sync_playhead_views()

    def _stop_playback(self) -> None:
        self._playing = False
        self._halt_audio()
        self._play_offset = 0.0
        self._active_index = -1
        if hasattr(self, "play_btn"):
            self.play_btn.configure(text="▶ 试听")
        if hasattr(self, "wave_canvas"):
            self._draw_waveform()
            self._draw_fretboard()
            self._highlight_tab_position(None)
            if self._full_note_rows:
                self._render_notes()

    def _playback_finished(self) -> None:
        self._playing = False
        self._play_proc = None
        self._play_offset = 0.0
        self._active_index = -1
        if hasattr(self, "play_btn"):
            self.play_btn.configure(text="▶ 试听")
        self._sync_playhead_views()
        self._set_status("试听结束。")

    # -- 导出 / 复制 -----------------------------------------------------

    def _require_current_mode_result(self) -> bool:
        if not self.result:
            messagebox.showerror("还没有结果", "请先分析音频，再导出或复制。", parent=self.root)
            return False
        current = normalize_play_mode(self.mode_var.get()) or DEFAULT_INSTRUMENT
        if result_instrument(self.result) != current:
            messagebox.showerror(
                "模式不一致",
                f"当前结果不属于{MODE_LABELS[current]}，请先按当前模式重新分析。",
                parent=self.root,
            )
            self._clear_results()
            return False
        return True

    def copy_tab(self) -> None:
        if not self._require_current_mode_result():
            return
        text = "\n".join(((self.result.get("tab") or {}).get("ascii") or []))
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self._set_status("TAB 已复制到剪贴板。")

    def export_txt(self) -> None:
        if not self._require_current_mode_result():
            return
        meta = self.result.get("meta") or {}
        stem = (self.audio_path.stem if self.audio_path else "guitartab") + "_tab"
        path = filedialog.asksaveasfilename(
            title="导出 TAB 文本",
            defaultextension=".txt",
            initialfile=stem + ".txt",
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
        )
        if not path:
            return
        lines = [
            f"GuitarTab Studio 桌面版 {APP_VERSION}",
            f"文件：{meta.get('filename', '—')}",
            f"时长：{format_duration(meta.get('duration'))}    采样率：{meta.get('sr', '—')} Hz",
            f"演奏模式：{MODE_LABELS.get(result_instrument(self.result) or '', '—')}    乐器：{meta.get('instrument_label', '—')}    速度：{meta.get('tempo_bpm', '—')} BPM    调弦：{meta.get('tuning', '—')}    变调夹：{meta.get('capo', 0)} 品",
            f"音符：{meta.get('note_count', '—')}",
            "",
        ]
        lines.extend((self.result.get("tab") or {}).get("ascii") or [])
        try:
            Path(path).write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.root)
            return
        self._set_status(f"已导出：{path}")

    def export_json(self) -> None:
        if not self._require_current_mode_result():
            return
        stem = (self.audio_path.stem if self.audio_path else "guitartab") + "_tab"
        path = filedialog.asksaveasfilename(
            title="导出 JSON",
            defaultextension=".json",
            initialfile=stem + ".json",
            filetypes=[("JSON 文件", "*.json"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            Path(path).write_text(
                json.dumps(export_result_payload(self.result), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.root)
            return
        self._set_status(f"已导出：{path}")

    def export_tab_pdf(self) -> None:
        self._export_pdf("tab", "导出六线 TAB 谱 PDF")

    def export_effects_pdf(self) -> None:
        self._export_pdf("effects", "导出效果器分析 PDF")

    def _export_pdf(self, kind: str, title: str) -> None:
        if not self._require_current_mode_result():
            return
        if kind == "effects":
            effects = ((self.result or {}).get("analysis") or {}).get("effects") or {}
            if not effects.get("available"):
                messagebox.showerror(
                    "导出失败",
                    str(effects.get("summary") or "当前没有可用的效果器分析结果，无法导出 PDF。"),
                    parent=self.root,
                )
                return
        try:
            from backend.pdf_export import build_pdf, default_pdf_filename

            default_name = default_pdf_filename(kind, self.result)
            path = filedialog.asksaveasfilename(
                title=title,
                defaultextension=".pdf",
                initialfile=default_name,
                filetypes=[("PDF 文件", "*.pdf"), ("所有文件", "*.*")],
            )
            if not path:
                return
            pdf = build_pdf(kind, self.result)
            Path(path).write_bytes(pdf)
        except Exception as exc:  # noqa: BLE001 - GUI 边界统一提示
            detail = str(exc).strip() or "未知错误"
            if not any("\u4e00" <= ch <= "\u9fff" for ch in detail):
                detail = "导出失败：" + detail
            messagebox.showerror("导出失败", "导出 PDF 失败：" + detail, parent=self.root)
            return
        self._set_status(f"已导出：{path}（{len(pdf)} 字节）")

    # -- 状态 ------------------------------------------------------------

    def _set_status(self, text: str) -> None:
        self.status_var.set(text)

    def _set_hint(self, text: str) -> None:
        python_hint = f"Python {sys.version_info.major}.{sys.version_info.minor}"
        self.hint_var.set(f"{platform.system()} · {python_hint} · {text}")

    def _update_action_state(self) -> None:
        has_audio = self.audio_path is not None
        recording = bool(getattr(self, "_recording", False))
        current = normalize_play_mode(self.mode_var.get()) or DEFAULT_INSTRUMENT
        result_ok = self.result is not None and result_instrument(self.result) == current and not self.busy and not recording
        effects = ((self.result or {}).get("analysis") or {}).get("effects") or {}
        self.analyze_btn.configure(state="normal" if has_audio and not self.busy and not recording else "disabled")
        self.open_btn.configure(state="disabled" if (self.busy or recording) else "normal")
        self.demo_btn.configure(state="disabled" if (self.busy or recording) else "normal")
        if hasattr(self, "record_btn"):
            self.record_btn.configure(state="disabled" if (self.busy and not recording) else "normal")
        if hasattr(self, "history_load_btn"):
            has_history = bool(getattr(self, "history_entries", []))
            self.history_load_btn.configure(state="disabled" if (self.busy or recording or not has_history) else "normal")
        self.play_btn.configure(state="normal" if result_ok else "disabled")
        if hasattr(self, "copy_btn"):
            self.copy_btn.configure(state="normal" if result_ok else "disabled")
        if hasattr(self, "export_btn"):
            self.export_btn.configure(state="normal" if result_ok else "disabled")
        if hasattr(self, "export_json_btn"):
            self.export_json_btn.configure(state="normal" if result_ok else "disabled")
        if hasattr(self, "export_pdf_btn"):
            self.export_pdf_btn.configure(state="normal" if result_ok else "disabled")
        if hasattr(self, "tab_view_btn"):
            self.tab_view_btn.configure(state="normal" if result_ok else "disabled")
        if hasattr(self, "export_effects_pdf_btn"):
            self.export_effects_pdf_btn.configure(
                state="normal" if result_ok and effects.get("available") else "disabled"
            )

    def _clear_results(self) -> None:
        self.result = None
        self._full_note_rows = []
        self.notes_expanded = False
        for key in self.stat_vars:
            self.stat_vars[key].set("—")
        self.tab_text.configure(state="normal")
        self.tab_text.delete("1.0", "end")
        self.tab_text.configure(state="disabled")
        for item in self.notes_tree.get_children():
            self.notes_tree.delete(item)
        self.notes_title_var.set("音符")
        self.notes_toggle_var.set("展开全部")
        self.notes_toggle_btn.configure(state="disabled")
        self._render_chord_view({})
        self._render_effects({})
        self.copy_btn.configure(state="disabled")
        self.export_btn.configure(state="disabled")
        if hasattr(self, "export_json_btn"):
            self.export_json_btn.configure(state="disabled")
        self.export_pdf_btn.configure(state="disabled")
        if hasattr(self, "tab_view_btn"):
            self.tab_view_btn.configure(state="disabled")
        if hasattr(self, "technique_summary_var"):
            self.technique_summary_var.set("")
        self.export_effects_pdf_btn.configure(state="disabled")
        if hasattr(self, "analysis_warnings_var"):
            self.analysis_warnings_var.set("")
        self._stop_playback()
        self._draw_fretboard()
        self._update_action_state()
        if hasattr(self, "play_btn"):
            self.play_btn.configure(text="▶ 试听")
        self._schedule_native_repaint(90)

    def on_close(self) -> None:
        self._closed = True
        for attr in ("_ui_poll_after", "_repaint_after", "_repaint_watchdog_after", "_record_tick_after"):
            after_id = getattr(self, attr, None)
            if after_id is not None:
                try:
                    self.root.after_cancel(after_id)
                except (tk.TclError, ValueError):
                    pass
                setattr(self, attr, None)
        if self._recorder is not None:
            try:
                self._recorder.cancel()
            except Exception:
                pass
            self._recorder = None
        self._recording = False
        self._stop_playback()
        if self._record_temp_dir:
            shutil.rmtree(self._record_temp_dir, ignore_errors=True)
            self._record_temp_dir = None
        if self._temp_playback:
            try:
                os.unlink(self._temp_playback)
                os.rmdir(Path(self._temp_playback).parent)
            except OSError:
                pass
        if self._play_wav_path:
            try:
                wav_path = Path(self._play_wav_path)
                wav_path.unlink(missing_ok=True)
                wav_path.parent.rmdir()
            except OSError:
                pass
        self.root.destroy()


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

SINGLE_INSTANCE_NAME = r"Local\GuitarTabStudioDesktop"
_SINGLE_INSTANCE_HANDLE = None
_SINGLE_INSTANCE_FILE = None


def _acquire_single_instance(name: str = SINGLE_INSTANCE_NAME) -> bool:
    """获取桌面版单实例锁；已有实例时返回 False。

    Windows 使用命名互斥体（按登录会话隔离），其它平台使用临时目录文件锁。
    锁机制在当前平台不可用时返回 True，保证应用仍可启动。
    """

    global _SINGLE_INSTANCE_HANDLE, _SINGLE_INSTANCE_FILE
    if sys.platform.startswith("win"):
        try:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
            kernel32.CreateMutexW.restype = wintypes.HANDLE
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle.restype = wintypes.BOOL
            mutex = kernel32.CreateMutexW(None, False, name)
            if not mutex:
                return True
            if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
                kernel32.CloseHandle(mutex)
                return False
            _SINGLE_INSTANCE_HANDLE = (kernel32, mutex)
            return True
        except Exception:  # noqa: BLE001 - 锁不可用时不能阻止启动
            return True
    try:
        import fcntl

        safe = "".join(ch if ch.isalnum() else "-" for ch in name)
        lock_path = Path(tempfile.gettempdir()) / f"guitartab-studio-{safe}.lock"
        handle = open(lock_path, "a+", encoding="utf-8")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        _SINGLE_INSTANCE_FILE = handle
        return True
    except Exception:  # noqa: BLE001 - 锁不可用时不能阻止启动
        return True


def _release_single_instance() -> None:
    """释放单实例锁（主窗口退出时调用；进程崩溃时由系统自动回收）。"""

    global _SINGLE_INSTANCE_HANDLE, _SINGLE_INSTANCE_FILE
    handle = _SINGLE_INSTANCE_HANDLE
    _SINGLE_INSTANCE_HANDLE = None
    if handle is not None:
        try:
            kernel32, mutex = handle
            kernel32.CloseHandle(mutex)
        except Exception:  # noqa: BLE001
            pass
    file_handle = _SINGLE_INSTANCE_FILE
    _SINGLE_INSTANCE_FILE = None
    if file_handle is not None:
        try:
            import fcntl

            fcntl.flock(file_handle.fileno(), fcntl.LOCK_UN)
        except Exception:  # noqa: BLE001
            pass
        try:
            file_handle.close()
        except Exception:  # noqa: BLE001
            pass


def _focus_existing_window(title_prefix: str = APP_TITLE) -> bool:
    """把已运行实例的主窗口恢复并切到前台；非 Windows 或未找到返回 False。"""

    if not sys.platform.startswith("win"):
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.IsIconic.restype = wintypes.BOOL
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL
        user32.BringWindowToTop.argtypes = [wintypes.HWND]
        user32.BringWindowToTop.restype = wintypes.BOOL
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.SwitchToThisWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
        user32.SwitchToThisWindow.restype = None

        found: list[int] = []

        def _visit(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            if buffer.value.startswith(title_prefix):
                found.append(int(hwnd))
                return False
            return True

        callback = WNDENUMPROC(_visit)
        user32.EnumWindows(callback, 0)
        if not found:
            return False
        hwnd = found[0]
        user32.ShowWindow(hwnd, 9 if user32.IsIconic(hwnd) else 5)  # SW_RESTORE / SW_SHOW
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        if int(user32.GetForegroundWindow() or 0) != hwnd:
            user32.SwitchToThisWindow(hwnd, True)
        return True
    except Exception:  # noqa: BLE001
        return False


def _notify_already_running() -> None:
    message = (
        "GuitarTab Studio 已在运行，已尝试切换到已打开的窗口。\n"
        "如仍未看到窗口，请从任务栏点击 GuitarTab Studio 图标。"
    )
    if sys.platform.startswith("win"):
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.MessageBoxW.argtypes = [
                wintypes.HWND,
                wintypes.LPCWSTR,
                wintypes.LPCWSTR,
                wintypes.UINT,
            ]
            user32.MessageBoxW.restype = ctypes.c_int
            user32.MessageBoxW(None, message, APP_TITLE, 0x40)
            return
        except Exception:  # noqa: BLE001
            pass
    print(message, file=sys.stderr)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="GuitarTab Studio 桌面版（Tkinter，不依赖浏览器）")
    parser.add_argument("audio", nargs="?", help="可选：启动时直接载入的音频文件")
    parser.add_argument("--screenshot", metavar="PATH", help="截图后退出（开发/验收用）")
    parser.add_argument("--expand-notes", action="store_true", help="截图前展开音符列表")
    parser.add_argument("--tab", choices=("chords", "effects", "fretboard"), default="chords", help="截图前选择分析标签页")
    parser.add_argument("--instrument", choices=("electric", "acoustic"), default=None, help="指定乐器（默认电吉他）")
    parser.add_argument(
        "--allow-multiple",
        action="store_true",
        help="允许同时启动多个桌面实例（仅调试/对比用）",
    )
    return parser


def _detect_ui_scale(root: tk.Tk) -> float:
    """按系统 DPI 计算 UI 缩放因子（96 DPI = 1.0）。"""
    override = os.environ.get("GUITARTAB_UI_SCALE", "").strip()
    if override:
        try:
            value = float(override)
            if 1.0 <= value <= 3.0:
                return value
        except ValueError:
            pass
    dpi = 96.0
    if sys.platform == "win32":
        try:
            import ctypes

            dpi = float(ctypes.windll.user32.GetDpiForSystem())
        except Exception:
            dpi = 96.0
    try:
        dpi = max(dpi, float(root.winfo_fpixels("1i")))
    except Exception:
        pass
    scale = dpi / 96.0
    if not 1.0 <= scale <= 3.0:
        return 1.0
    return scale


def _enable_dpi_awareness() -> None:
    """启用 DPI 感知（所有模式），避免 Windows 对整窗位图缩放导致文字模糊。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except Exception:
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _print_window(root: tk.Tk):
    """用 PrintWindow 直接抓取窗口客户区，避免被桌面上的置顶歌词等浮层遮挡。"""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        from PIL import Image
    except ImportError:
        return None

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    user32.GetDC.restype = ctypes.c_void_p
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetClientRect.restype = wintypes.BOOL
    user32.PrintWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.UINT]
    user32.PrintWindow.restype = wintypes.BOOL
    gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
    gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
    gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    gdi32.SelectObject.restype = ctypes.c_void_p
    gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
    gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
    gdi32.GetDIBits.restype = ctypes.c_int

    hwnd = root.winfo_id()
    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    width, height = int(rect.right), int(rect.bottom)
    if width <= 0 or height <= 0:
        return None
    hdc = user32.GetDC(hwnd)
    if not hdc:
        return None
    mem_dc = gdi32.CreateCompatibleDC(hdc)
    bitmap = gdi32.CreateCompatibleBitmap(hdc, width, height)
    if not mem_dc or not bitmap:
        user32.ReleaseDC(hwnd, hdc)
        return None
    old = gdi32.SelectObject(mem_dc, bitmap)
    try:
        ok = user32.PrintWindow(hwnd, mem_dc, 2) or user32.PrintWindow(hwnd, mem_dc, 0)
        if not ok:
            return None

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        class BITMAPINFO(ctypes.Structure):
            _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = width
        info.bmiHeader.biHeight = -height
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0
        buffer = ctypes.create_string_buffer(width * height * 4)
        lines = gdi32.GetDIBits(mem_dc, bitmap, 0, height, buffer, ctypes.byref(info), 0)
        if lines != height:
            return None
        image = Image.frombuffer("RGB", (width, height), buffer, "raw", "BGRX", 0, 1)
        if image.convert("L").getextrema()[1] <= 8:
            return None
        return image.copy()
    finally:
        gdi32.SelectObject(mem_dc, old)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(hwnd, hdc)


def _capture_window(root: tk.Tk, path: str) -> bool:
    try:
        from PIL import Image  # noqa: F401
    except ImportError:
        return False
    try:
        root.update_idletasks()
        image = _print_window(root)
        if image is None:
            from PIL import ImageGrab

            scale = 1.0
            try:
                screen_width = ImageGrab.grab().width
                scale = screen_width / max(1, root.winfo_screenwidth())
            except Exception:
                scale = 1.0
            x = round(root.winfo_rootx() * scale)
            y = round(root.winfo_rooty() * scale)
            width = round(root.winfo_width() * scale)
            height = round(root.winfo_height() * scale)
            image = ImageGrab.grab(bbox=(x, y, x + width, y + height))
        image.save(path)
        return True
    except Exception:
        return False


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    guarded = not args.screenshot and not args.allow_multiple
    if guarded and not _acquire_single_instance():
        if not _focus_existing_window():
            _notify_already_running()
        return 0
    try:
        return _run_desktop(args)
    finally:
        if guarded:
            _release_single_instance()


def _run_desktop(args: argparse.Namespace) -> int:
    _enable_dpi_awareness()
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"无法创建桌面窗口：{exc}", file=sys.stderr)
        return 2
    ui_scale = _detect_ui_scale(root)
    try:
        # 让 Tk 的字体按 DPI 放大（point → 物理像素），与控件像素缩放保持一致。
        root.tk.call("tk", "scaling", 96.0 * ui_scale / 72.0)
    except tk.TclError:
        pass
    app = DesktopApp(root)

    if args.instrument:
        app.set_mode(args.instrument, reanalyze=False)

    if args.audio:
        app.load_path(Path(args.audio), auto_analyze=True)

    if args.screenshot:
        deadline = time.time() + 25.0

        def maybe_capture() -> None:
            if app.busy:
                if time.time() < deadline:
                    root.after(200, maybe_capture)
                return
            if args.expand_notes:
                app.toggle_notes()
            if args.tab == "effects":
                app.notebook.select(1)
            elif args.tab == "fretboard":
                app.notebook.select(2)
            else:
                app.notebook.select(0)
            root.update_idletasks()

            def finish() -> None:
                root.lift()
                try:
                    root.attributes("-topmost", True)
                    root.focus_force()
                except tk.TclError:
                    pass
                root.update()
                time.sleep(0.25)
                _capture_window(root, args.screenshot)
                app.on_close()

            root.after(500, finish)

        root.after(300, maybe_capture)

    try:
        root.mainloop()
    except KeyboardInterrupt:
        app.on_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
