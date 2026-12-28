"""前端静态资源契约测试（t7）。

不启动服务器、不依赖浏览器：用标准库解析 HTML/CSS/JS 与 WAV，
校验 SPEC §4.9 要求的 DOM 结构、离线约束、示例 TAB 与 demo.wav 参数。
"""

from __future__ import annotations

import json
import re
import unittest
import wave
from html.parser import HTMLParser
from pathlib import Path

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
INDEX_PATH = FRONTEND_DIR / "index.html"
CSS_PATH = FRONTEND_DIR / "styles.css"
JS_PATH = FRONTEND_DIR / "app.js"
DEMO_PATH = FRONTEND_DIR / "demo.wav"
MANIFEST_PATH = FRONTEND_DIR / "manifest.webmanifest"
ICON_PATHS = (
    FRONTEND_DIR / "icon-192.png",
    FRONTEND_DIR / "icon-512.png",
    FRONTEND_DIR / "icon-512-maskable.png",
    FRONTEND_DIR / "apple-touch-icon.png",
)

REQUIRED_IDS = (
    "app",
    "file-input",
    "drop-zone",
    "btn-sample",
    "btn-record",
    "btn-record-cancel",
    "record-panel",
    "record-meter",
    "record-meter-bar",
    "record-level",
    "record-status",
    "env-line",
    "btn-transcribe",
    "status",
    "progress",
    "waveform",
    "note-list",
    "tab-ascii",
    "fretboard",
    "instrument",
    "tuning",
    "capo",
    "quantize",
    "bpm",
    "btn-play",
    "btn-export-txt",
    "btn-export-json",
    "btn-export-pdf",
    "btn-export-effects-pdf",
    "btn-tab-view",
    "btn-loop-phrase",
    "technique-bar",
    "fingering-inspector",
    "btn-mode-electric",
    "btn-mode-acoustic",
    "mode-hint",
    "mode-current",
    "mode-capabilities",
    "stat-instrument",
    "chords-title",
    "effects-title",
    "param-hint",
    "btn-jump-results",
    "btn-collapse-cards",
    "sample-history-badge",
    "sample-history-list",
    "sample-history-empty",
    "card-notes",
    "card-chords",
    "card-effects",
    "chord-badge",
    "chord-key-line",
    "chord-timeline",
    "chord-grid",
    "chord-empty",
    "effects-badge",
    "effects-summary",
    "effects-chain",
    "effects-list",
    "effects-warnings",
    "effects-empty",
)

GOLDEN_SAMPLE_TAB = (
    "e|0-----------------------------------------------|------------3-----------0-----------------------|",
    "B|------------0-----------------------1-----------|3-----------------------------------------------|",
    "G|------------------------0-----------------------|------------------------------------2-----------|",
    "D|------------------------------------------------|------------------------------------------------|",
    "A|------------------------------------------------|------------------------------------------------|",
    "E|------------------------------------------------|------------------------------------------------|",
)

EXTERNAL_HINTS = (
    "fonts.googleapis.com",
    "fonts.gstatic.com",
    "cdn.jsdelivr.net",
    "unpkg.com",
    "cdnjs.cloudflare.com",
    "//cdn.",
    "http://",
    "https://",
)


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: list[str] = []
        self.buttons: list[dict[str, str]] = []
        self.scripts: list[str] = []
        self.stylesheets: list[str] = []
        self.manifests: list[str] = []
        self.icons: list[str] = []
        self.inputs: list[dict[str, str]] = []
        self._sample_depth = 0
        self.sample_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        data = {key: (value or "") for key, value in attrs}
        if "id" in data:
            self.ids.append(data["id"])
        if tag == "button":
            self.buttons.append(data)
        if tag == "input":
            self.inputs.append(data)
        if tag == "script" and data.get("src"):
            self.scripts.append(data["src"])
        if tag == "link" and data.get("href"):
            rel = data.get("rel", "").lower()
            if "stylesheet" in rel:
                self.stylesheets.append(data["href"])
            elif "manifest" in rel:
                self.manifests.append(data["href"])
            elif "icon" in rel:
                self.icons.append(data["href"])
        if data.get("id") == "sample-tab":
            self._sample_depth = 1
        elif self._sample_depth:
            self._sample_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if self._sample_depth:
            self._sample_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._sample_depth:
            self.sample_text.append(data)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class FrontendStaticTest(unittest.TestCase):
    """前端文件、DOM、离线约束与示例资源的静态检查。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.index_text = _read(INDEX_PATH)
        cls.css_text = _read(CSS_PATH)
        cls.js_text = _read(JS_PATH)
        parser = _PageParser()
        parser.feed(cls.index_text)
        parser.close()
        cls.page = parser

    def test_required_files_exist(self) -> None:
        for path in (INDEX_PATH, CSS_PATH, JS_PATH, DEMO_PATH, MANIFEST_PATH) + ICON_PATHS:
            self.assertTrue(path.is_file(), f"缺少前端文件：{path}")
            self.assertGreater(path.stat().st_size, 0, f"前端文件为空：{path}")

    def test_no_build_toolchain_files(self) -> None:
        for forbidden in ("package.json", "package-lock.json", "node_modules", "vite.config.js"):
            self.assertFalse((FRONTEND_DIR / forbidden).exists(), f"前端不应包含构建产物：{forbidden}")

    def test_required_dom_ids_present_exactly_once(self) -> None:
        counts = {element_id: self.page.ids.count(element_id) for element_id in REQUIRED_IDS}
        missing = [element_id for element_id, count in counts.items() if count == 0]
        duplicated = [element_id for element_id, count in counts.items() if count > 1]
        self.assertEqual(missing, [], f"缺少 SPEC §4.9 要求的 DOM id：{missing}")
        self.assertEqual(duplicated, [], f"DOM id 重复：{duplicated}")

    def test_document_language_and_title(self) -> None:
        self.assertIn('lang="zh-CN"', self.index_text)
        self.assertIn("<title>GuitarTab Studio", self.index_text)
        self.assertIn('charset="utf-8"', self.index_text)
        self.assertIn('name="viewport"', self.index_text)

    def test_mobile_manifest_and_meta(self) -> None:
        manifest = json.loads(_read(MANIFEST_PATH))
        self.assertIn("GuitarTab", manifest.get("name", ""))
        self.assertEqual(manifest.get("short_name"), "GuitarTab")
        self.assertEqual(manifest.get("start_url"), "/")
        self.assertEqual(manifest.get("scope"), "/")
        self.assertEqual(manifest.get("display"), "standalone")
        self.assertEqual(manifest.get("theme_color"), "#0b0f14")
        icons = manifest.get("icons") or []
        self.assertGreaterEqual(len(icons), 3, "manifest 至少需要 3 个图标")
        purposes = {str(icon.get("purpose") or "") for icon in icons}
        self.assertIn("maskable", purposes, "manifest 缺少 maskable 图标")
        for icon in icons:
            reference = str(icon.get("src") or "")
            self.assertTrue(reference.startswith("/static/"), f"图标必须来自本地 /static/：{reference}")
            path = FRONTEND_DIR / reference.split("/")[-1]
            self.assertTrue(path.is_file(), f"manifest 图标不存在：{reference}")
            self.assertGreater(path.stat().st_size, 1000, f"manifest 图标过小：{reference}")
        for meta in (
            'name="theme-color"',
            'name="apple-mobile-web-app-capable"',
            "viewport-fit=cover",
        ):
            self.assertIn(meta, self.index_text, f"index.html 缺少移动端 meta：{meta}")
        self.assertIn('id="btn-record"', self.index_text)
        self.assertIn("audio/webm", self.index_text)
        self.assertIn("'webm'", self.js_text)
        self.assertIn("MediaRecorder", self.js_text)
        self.assertIn("isSecureContext", self.js_text)

    def test_local_assets_referenced_and_present(self) -> None:
        self.assertEqual(self.page.scripts, ["/static/app.js"])
        self.assertEqual(self.page.stylesheets, ["/static/styles.css"])
        self.assertEqual(self.page.manifests, ["/static/manifest.webmanifest"])
        self.assertEqual(self.page.icons, ["/static/apple-touch-icon.png", "/static/icon-192.png"])
        for reference in self.page.scripts + self.page.stylesheets + self.page.manifests + self.page.icons:
            name = reference.split("/")[-1]
            self.assertTrue((FRONTEND_DIR / name).is_file(), f"引用的本地资源不存在：{reference}")

    def test_no_external_resources(self) -> None:
        # 只允许 /static/ 下的本地资源；文本里不应出现外部 CDN 引用。
        for reference in self.page.scripts + self.page.stylesheets + self.page.manifests + self.page.icons:
            self.assertTrue(reference.startswith("/static/"), f"非本地资源引用：{reference}")

    def test_mode_and_pdf_controls_contract(self) -> None:
        """模式切换与 PDF 导出：按钮、提示、脚本函数与样式齐备。"""

        self.assertIn("电吉他模式", self.index_text)
        self.assertIn("木吉他模式", self.index_text)
        self.assertIn("导出六线 TAB 谱 PDF 文件", self.index_text)
        self.assertIn("导出 PDF", self.index_text)
        self.assertIn("导出效果器分析 PDF", self.index_text)
        self.assertIn("效果器分析", self.index_text)
        self.assertIn("效果器分析 · 本模式重点", self.index_text)
        self.assertNotIn("效果器估计", self.index_text)
        self.assertNotIn("效果器参数表", self.index_text)
        self.assertEqual(self.page.ids.count("mode-bar"), 1)
        for token in (
            "MODE_STORAGE_KEY",
            "MODE_SESSION_KEY",
            "sessionStorage",
            "setMode(",
            "normalizeMode(",
            "parseMode(",
            "requireCurrentModeResult(",
            "discardMismatchedResults(",
            "exportTabPdf(",
            "exportEffectsPdf(",
            "API_EXPORT_PDF",
            "/api/export/pdf",
            "is-mode-focus",
            "data-mode",
        ):
            self.assertIn(token, self.js_text, f"app.js 缺少模式/PDF 契约：{token}")
        self.assertIn("当前：电吉他模式", self.index_text)
        self.assertIn("本模式重点", self.index_text)
        self.assertIn("mode-capabilities", self.index_text)
        for token in (
            ".mode-switch",
            ".mode-btn",
            ".mode-bar",
            ".mode-current",
            ".mode-capabilities",
            ".is-mode-focus",
            ".is-mode-secondary",
            'html[data-mode="acoustic"]',
            'data-mode="acoustic"',
        ):
            self.assertIn(token, self.css_text, f"styles.css 缺少模式样式：{token}")
        for hint in EXTERNAL_HINTS:
            self.assertNotIn(hint, self.index_text, f"index.html 引用了外部资源：{hint}")
            self.assertNotIn(hint, self.css_text, f"styles.css 引用了外部资源：{hint}")
        self.assertNotRegex(self.css_text, r"@import\s", "styles.css 不应使用 @import")
        self.assertNotRegex(
            self.js_text,
            r"""(fetch|import)\s*\(\s*['"`]https?://""",
            "app.js 不应请求外部 URL",
        )

    def test_required_controls_and_quantize_options(self) -> None:
        tuning_values = re.findall(
            r'<option value="(standard|drop_d|eb_standard|d_standard|dadgad|open_d|open_g)"',
            self.index_text,
        )
        self.assertEqual(
            tuning_values,
            ["standard", "drop_d", "eb_standard", "d_standard", "dadgad", "open_d", "open_g"],
        )
        instrument_values = re.findall(r'<option value="(electric|acoustic)"', self.index_text)
        self.assertEqual(instrument_values, ["electric", "acoustic"])
        quantize_values = re.findall(r'<option value="(0|4|8|16|32)"(?: selected)?>', self.index_text)
        self.assertEqual(quantize_values, ["0", "4", "8", "16", "32"])
        self.assertIn('value="16" selected', self.index_text)
        self.assertRegex(self.index_text, r'<input id="bpm"[^>]*type="number"')
        self.assertIn('min="30"', self.index_text)
        self.assertIn('max="300"', self.index_text)

    def test_buttons_have_accessible_names(self) -> None:
        self.assertGreaterEqual(len(self.page.buttons), 7, "按钮数量异常")
        for button in self.page.buttons:
            self.assertTrue(
                button.get("aria-label") or button.get("title"),
                f"按钮缺少可访问名称：{button}",
            )

    def test_no_inline_event_handlers(self) -> None:
        self.assertNotRegex(self.index_text, r"\son[a-z]+\s*=", "index.html 不应有内联事件处理器")

    def test_sample_tab_matches_spec(self) -> None:
        text = "".join(self.page.sample_text).replace("\r\n", "\n")
        lines = text.split("\n")
        self.assertEqual(len(lines), 6, f"示例 TAB 应为 6 行，实际 {len(lines)} 行：{lines}")
        for line, expected in zip(lines, GOLDEN_SAMPLE_TAB):
            self.assertEqual(line, expected)
            self.assertEqual(len(line), 100, f"示例 TAB 行宽应为 100：{len(line)}")
        self.assertEqual(tuple(lines), GOLDEN_SAMPLE_TAB)

    def test_chinese_ui_copy(self) -> None:
        for phrase in ("音频转电吉他 / 木吉他 TAB", "电吉他 / 木吉他", "调弦", "变调夹", "量化", "六线 TAB", "指板位置", "导出 TXT", "导出 JSON"):
            self.assertIn(phrase, self.index_text, f"缺少中文界面文案：{phrase}")
        self.assertIn("lang=\"zh-CN\"", self.index_text)

    def test_demo_wav_parameters(self) -> None:
        size = DEMO_PATH.stat().st_size
        self.assertGreater(size, 100 * 1024, "示例音频过小")
        with DEMO_PATH.open("rb") as handle:
            header = handle.read(12)
        self.assertEqual(header[:4], b"RIFF")
        self.assertEqual(header[8:12], b"WAVE")
        with wave.open(str(DEMO_PATH), "rb") as reader:
            self.assertEqual(reader.getnchannels(), 1)
            self.assertEqual(reader.getsampwidth(), 2)
            self.assertEqual(reader.getframerate(), 22050)
            duration = reader.getnframes() / float(reader.getframerate())
        self.assertAlmostEqual(duration, 8.0, places=2)

    def test_collapsible_cards_and_analysis_panels(self) -> None:
        self.assertIn('id="btn-collapse-cards"', self.index_text)
        self.assertIn('data-collapsible="true"', self.index_text)
        self.assertIn('id="card-notes"', self.index_text)
        self.assertIn('id="card-chords"', self.index_text)
        self.assertIn('id="card-effects"', self.index_text)
        self.assertIn('id="chord-timeline"', self.index_text)
        self.assertIn('id="effects-list"', self.index_text)
        self.assertIn(".card.is-collapsed", self.css_text)
        self.assertIn(".chord-grid", self.css_text)
        self.assertIn(".effects-list", self.css_text)
        for token in (
            "renderChords",
            "renderEffects",
            "initCollapsibleCards",
            "gts-collapsed-cards",
            "buildChordDiagram",
            "payload.analysis",
        ):
            self.assertIn(token, self.js_text, f"app.js 缺少新增实现：{token}")

    def test_app_js_contract(self) -> None:
        for token in (
            "/api/transcribe",
            "/api/health",
            "/static/demo.wav",
            "URLSearchParams",
            "new Blob",
            "requestAnimationFrame",
            "window.GTS",
            "navigator.clipboard",
            "midiToName",
            "application/json",
            "cache: 'no-store'",
            "MediaRecorder",
            "getUserMedia",
            "audio/webm",
            "isSecureContext",
            "indexedDB.open",
            "saveSampleHistory",
            "deleteSampleHistory",
            "loadHistorySample",
            "removeHistorySample",
            "SAMPLE_HISTORY_LIMIT = 5",
            "detectEnvironment",
            "renderEnvironment",
            "applyStorageAvailability",
            "requestMicrophone",
            "createMediaRecorder",
            "renderEffectChain",
            "renderEffectWarnings",
            "visibilitychange",
        ):
            self.assertIn(token, self.js_text, f"app.js 缺少关键实现：{token}")
        self.assertIn("64 * 1024 * 1024", self.js_text)
        self.assertIn("guitar-tab\\\\start.cmd", self.js_text)
        self.assertIn("start.sh", self.js_text, "后端未连接提示应给出 macOS/Linux 启动方式")

    def test_environment_and_effect_detail_contract(self) -> None:
        for token in (
            "detectEnvironment",
            "environmentLabel",
            "updateUploadHint",
            "OFFLINE_MODE",
            "isSecureContext",
            "navigator.onLine",
            "recordSupportError",
            "indexedDB",
        ):
            self.assertIn(token, self.js_text, f"app.js 缺少环境适配实现：{token}")
        for token in (
            "renderEffectDetails",
            "renderEffectChain",
            "renderEffectWarnings",
            "effect-detail",
            "effect-chain-item",
            "effects-warning",
            "param.details",
            "data.chain",
            "data.warnings",
            "data.confidence",
            "effectLevelText",
            "clean: '偏干净'",
        ):
            self.assertIn(token, self.js_text, f"app.js 缺少效果器细化实现：{token}")
        for token in (
            ".env-line",
            ".effects-chain",
            ".effect-chain-item",
            ".effect-details",
            ".effect-detail",
            ".effects-warnings",
            ".effects-warning",
        ):
            self.assertIn(token, self.css_text, f"styles.css 缺少新增样式：{token}")
        self.assertIn("环境", self.js_text)
        self.assertIn("建议效果链（按信号流顺序", self.js_text)
        self.assertIn("灰显 = 当前信号中未启用", self.js_text)
        self.assertIn("离线引擎已就绪", self.js_text)

    def test_styles_css_responsive_and_tab_monospace(self) -> None:
        self.assertIn("@media (min-width: 1024px)", self.css_text)
        self.assertIn("@media (max-width: 768px)", self.css_text)
        self.assertIn(".tab-ascii", self.css_text)
        self.assertIn("white-space: pre", self.css_text)
        self.assertIn("font-family: var(--mono)", self.css_text)
        self.assertIn(".fretboard", self.css_text)
        self.assertIn("overflow-x: auto", self.css_text)
        self.assertIn(".btn-jump-results", self.css_text)
        self.assertIn("env(safe-area-inset-bottom)", self.css_text)
        self.assertIn(".sample-history-list", self.css_text)
        self.assertIn(".sample-history-delete", self.css_text)
        self.assertNotIn("url(", self.css_text, "styles.css 不应引用外部图片/字体")

    def test_reanalyze_and_export_consistency_contract(self) -> None:
        for token in (
            "setResultActionsEnabled",
            "restoreOrClearResultsAfterFailure",
            "resultMatchesDisplayedParams",
            "chineseMessage",
            "markResultsStale",
        ):
            self.assertIn(token, self.js_text, f"app.js 缺少结果一致性实现：{token}")
        self.assertIn("当前没有可用的效果器分析结果，无法导出 PDF。", self.js_text)
        self.assertIn("html[data-mode=\"acoustic\"] .effect-row", self.css_text)
        self.assertIn("SPEC v1.3.6", self.index_text)
        self.assertIn("底噪抑制", self.index_text)
        self.assertIn("底噪抑制", self.js_text)

    def test_recording_upgrade_contract(self) -> None:
        for token in (
            'id="record-panel"',
            'id="record-meter"',
            'id="btn-record-cancel"',
            'aria-label="取消本次录音"',
        ):
            self.assertIn(token, self.index_text, f"index.html 缺少录音控件：{token}")
        for token in (
            ".record-panel",
            ".record-meter-wrap",
            ".record-meter-bar",
            "#btn-record.is-recording",
            "#btn-record.is-pending",
        ):
            self.assertIn(token, self.css_text, f"styles.css 缺少录音样式：{token}")
        for token in (
            "encodePcmWav",
            "cancelRecording",
            "recordPending",
            "hasNativeAndroidRecorder",
            "startWebAudioSession",
            "startNativeAndroidRecording",
            "computeChunkLevel",
            "updateRecordMeter",
        ):
            self.assertIn(token, self.js_text, f"app.js 缺少录音升级实现：{token}")

    def test_techniques_fingering_and_history_cache_contract(self) -> None:
        for token in (
            'id="btn-tab-view"',
            'id="btn-loop-phrase"',
            'id="technique-bar"',
            'id="fingering-inspector"',
        ):
            self.assertIn(token, self.index_text, f"index.html 缺少技巧/指法控件：{token}")
        for token in (
            "SAMPLE_DB_VERSION = 2",
            "normalizeTechniques",
            "deriveFallbackTechniques",
            "renderTechniqueBar",
            "updateFingeringInspector",
            "selectNote",
            "setHoverIndex",
            "setTechniqueFilter",
            "setTabViewMode",
            "toggleLoopPhrase",
            "stepNote",
            "syncHighlight",
            "updateSampleHistoryAnalysis",
            "annotated_ascii",
        ):
            self.assertIn(token, self.js_text, f"app.js 缺少技巧/指法/缓存实现：{token}")
        for token in (
            ".technique-bar",
            ".tech-filter-btn",
            ".fingering-inspector",
            ".tech-tag",
            ".fb-finger",
            ".is-hand-box",
            ".is-slide-path",
            ".is-legato-path",
            ".sample-history-cache-badge",
        ):
            self.assertIn(token, self.css_text, f"styles.css 缺少技巧/指法样式：{token}")

    def test_frontend_has_no_absolute_filesystem_paths(self) -> None:
        for text, name in ((self.index_text, "index.html"), (self.css_text, "styles.css"), (self.js_text, "app.js")):
            self.assertNotRegex(text, r"[A-Za-z]:\\\\", f"{name} 不应包含绝对磁盘路径")


if __name__ == "__main__":
    unittest.main(verbosity=2)
