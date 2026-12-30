# -*- coding: utf-8 -*-
"""前端契约 + 交付完整性回归（t10 F1/F2/F3/F4/F10/F12/F13/F14）。

本文件是 t14 因 repair 合同无法新增文件而移交 t10 的测试补建，覆盖：

* README / 演示资产 / ``tests/test_ui_static.py`` / 本文件的交付完整性（F4）；
* 空格键只在非交互元素上触发播放（F1，静态断言 + 关键选择器存在）；
* 失败上传清空旧结果（F2，``resetResults`` 覆盖全部结果区）；
* 文件名边界：``_basename`` 去路径、``_clean_filename`` 截断但保留后缀（F3）；
* ``GET /assets/<file>`` 正常 MIME/字节、拒绝路径穿越与未知文件（F10）；
* 110–300 字符 ``.wav`` 上传成功且 ``meta.filename`` ≤ 120、``.txt`` 超长 400（F3 HTTP 回归）；
* ``window.GTS`` 仅 ``?debug=1`` 挂载（F12）；
* SPEC §6.6/§10.2 的 ``fallback_reason`` 语义、§15 变更记录、``--json`` 布尔开关（F13/F14）。

依赖：标准库 + numpy；测试不访问外网，音频 fixture 现场合成。
"""

from __future__ import annotations

import http.client
import io
import json
import re
import socket
import threading
import time
import unittest
import wave
from pathlib import Path
from urllib.parse import quote, urlencode

import numpy as np

from backend import app as backend_app
from backend import benchmark
from backend.app import _basename, _clean_filename

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
TESTS = ROOT / "tests"
ASSETS = ROOT / "assets"
SPEC = ROOT / "SPEC.md"
README = ROOT / "README.md"
DEMO = ASSETS / "demo_riff.wav"
DEMO_FALLBACK = FRONTEND / "demo.wav"
APP_JS = FRONTEND / "app.js"

SR = 22050
BPM = 120.0
STEP = 60.0 / BPM
_MELODY = (64, 62, 60, 62, 64, 67, 64, 62)


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _wav_bytes(seconds: float = 1.0) -> bytes:
    """现场合成 1 s 单音旋律（22050Hz/mono/16-bit），供 HTTP 上传回归。"""
    steps = int(round(seconds / STEP))
    notes = [
        {
            "start": index * STEP,
            "duration": STEP * 0.9,
            "midi": _MELODY[index % len(_MELODY)],
            "velocity": 0.8,
        }
        for index in range(steps)
    ]
    samples = benchmark.render_sequence(notes, sr=SR, duration=seconds, seed=7)
    pcm = np.round(np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SR)
        handle.writeframes(pcm.tobytes())
    return buffer.getvalue()


class FrontendContractTest(unittest.TestCase):
    """静态契约 + 真实 HTTP 的交付完整性回归。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.wav_bytes = _wav_bytes(1.0)
        cls.server = backend_app.create_server("127.0.0.1", 0)
        cls.port = int(cls.server.server_address[1])
        cls.thread = threading.Thread(
            target=cls.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        cls.thread.start()
        deadline = time.time() + 5.0
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", cls.port), timeout=0.5):
                    break
            except OSError:
                time.sleep(0.01)
        else:  # pragma: no cover - 环境异常
            raise RuntimeError("测试用 HTTP 服务未能启动")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5.0)

    # -- HTTP 辅助 -------------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            data = response.read()
            return response.status, {k.lower(): v for k, v in response.getheaders()}, data
        finally:
            connection.close()

    # -- F4：交付完整性 --------------------------------------------------

    def test_required_deliverables_exist(self) -> None:
        for path in (SPEC, README, APP_JS, DEMO, DEMO_FALLBACK, TESTS / "test_ui_static.py"):
            self.assertTrue(path.is_file(), f"缺少交付物：{path}")
        self.assertGreater(README.stat().st_size, 8000, "README 内容过短，疑似未完成")
        self.assertGreater(DEMO.stat().st_size, 100_000, "演示 WAV 过小")

    def test_readme_covers_required_topics(self) -> None:
        text = _read_text(README)
        required = {
            "安装": "setup_deps.cmd",
            "启动": "start.cmd",
            "run 启动": "run.py",
            "界面使用": "载入示例",
            "调弦": "调弦",
            "变调夹": "变调夹",
            "量化": "量化",
            "BPM": "BPM",
            "v1 限制": "单声部",
            "目录架构": "目录结构",
            "测试命令": "unittest discover",
            "benchmark": "backend.benchmark",
            "离线": "离线",
            "常见问题": "常见问题",
            "演示资产": "assets/demo_riff.wav",
            "评审矩阵": "F15",
        }
        missing = [label for label, needle in required.items() if needle not in text]
        self.assertEqual(missing, [], f"README 缺少章节/关键词：{missing}")

    def test_readme_commands_match_cli(self) -> None:
        text = _read_text(README)
        self.assertIn('-p "test_*.py" -v', text)
        self.assertIn("--json >", text, "README 必须示范 --json 的 stdout 重定向")
        self.assertNotRegex(
            text, r"--json\s+\S+\.json", "README 不得把 --json 当路径参数（t8 验收命令曾误用）"
        )
        self.assertIn("--json <path>", text, "README 应明确记录 --json <path> 是错误用法")
        self.assertIn("setup_deps.cmd", text)
        self.assertIn("start.cmd", text)

    def test_readme_review_matrix_complete(self) -> None:
        text = _read_text(README)
        for index in range(1, 16):
            self.assertRegex(text, rf"\bF{index}\b", f"README 评审矩阵缺少 F{index}")
        self.assertIn("无 blocker/high 未修复项", text)
        self.assertIn("已修复", text)
        self.assertIn("已处理", text)

    def test_mode_pdf_and_offline_bridge_contract(self) -> None:
        app_js = _read_text(APP_JS)
        for token in (
            "API_EXPORT_PDF",
            "/api/export/pdf",
            "exportTabPdf",
            "exportEffectsPdf",
            "MODE_STORAGE_KEY",
            "MODE_SESSION_KEY",
            "setMode",
            "discardMismatchedResults",
            "requireCurrentModeResult",
            "MODE_CAPABILITIES",
            "is-mode-focus",
            "is-mode-secondary",
        ):
            self.assertIn(token, app_js, f"app.js 缺少模式/PDF 契约：{token}")
        offline = _read_text(FRONTEND / "offline.js")
        for token in ("exportPdf", "PDF_MODULES", "pdf_export.py", "pdf_font.py"):
            self.assertIn(token, offline, f"offline.js 缺少 PDF 契约：{token}")
        stage = _read_text(ROOT / "android" / "stage_www.ps1")
        for token in ("'denoise.py'",):
            self.assertIn(token, offline, f"offline.js 缺少底噪模块：{token}")
        for token in ('"denoise.py"',):
            self.assertIn(token, stage, f"stage_www.ps1 缺少底噪模块：{token}")
        bridge = _read_text(ROOT / "android" / "java" / "com" / "guitartab" / "studio" / "LocalBridge.java")
        for token in ("saveBase64", "application/pdf", "Base64.decode"):
            self.assertIn(token, bridge, f"LocalBridge 缺少 PDF 保存契约：{token}")
        manifest = _read_text(ROOT / "android" / "AndroidManifest.xml")
        self.assertIn('android:versionName="3.2"', manifest)
        self.assertIn('android:versionCode="14"', manifest)
        self.assertIn('android:launchMode="singleTask"', manifest)
        self.assertIn('android.permission.MODIFY_AUDIO_SETTINGS', manifest)
        self.assertIn('GuitarTabStudio/3.2 offline', bridge)
        self.assertIn('startNativeRecord', bridge)
        main_activity = _read_text(
            ROOT / "android" / "java" / "com" / "guitartab" / "studio" / "MainActivity.java"
        )
        self.assertIn("protected void onNewIntent(Intent intent)", main_activity)
        self.assertIn("public void onPermissionRequestCanceled(", main_activity)
        self.assertIn("NativeAudioRecorder", main_activity)
        self.assertTrue(
            (ROOT / "android" / "java" / "com" / "guitartab" / "studio" / "NativeAudioRecorder.java").is_file()
        )
        self.assertIn("0xfffe", offline)
        self.assertIn("resampleLinear", offline)

    def test_demo_assets_are_valid_wav_and_identical(self) -> None:
        for path in (DEMO, DEMO_FALLBACK):
            with wave.open(str(path), "rb") as handle:
                self.assertEqual(handle.getnchannels(), 1)
                self.assertEqual(handle.getsampwidth(), 2)
                self.assertEqual(handle.getframerate(), SR)
                self.assertEqual(handle.getnframes(), int(8.0 * SR))
        self.assertEqual(DEMO.read_bytes(), DEMO_FALLBACK.read_bytes())

    def test_frontend_prefers_assets_then_static(self) -> None:
        source = _read_text(APP_JS)
        self.assertIn("const DEMO_URLS", source)
        first = source.find("'/assets/demo_riff.wav'")
        second = source.find("'/static/demo.wav'")
        self.assertGreaterEqual(first, 0, "页面必须优先请求 /assets/demo_riff.wav")
        self.assertGreater(second, first, "回退路径应位于 canonical 路径之后")
        self.assertIn("--demo", source, "缺失时错误文案应给出 --demo 修复命令")

    # -- F1/F2/F12：前端行为契约 ----------------------------------------

    def test_space_key_guard(self) -> None:
        source = _read_text(APP_JS)
        for needle in (
            "SPACE_GUARD_SELECTOR",
            "isInteractiveTarget",
            "defaultPrevented",
            "stopPropagation",
            "#drop-zone",
            "[contenteditable=\"true\"]",
        ):
            self.assertIn(needle, source, f"缺少空格键防护片段：{needle}")
        self.assertNotIn(
            "e.key !== ' '",
            source,
            "空格分支必须使用 key === ' ' 判定（避免与 keyDown 变量混淆）",
        )

    def test_failed_upload_clears_results(self) -> None:
        source = _read_text(APP_JS)
        match = re.search(r"function resetResults\(\)\s*\{(?P<body>.*?)\n  \}", source, re.S)
        self.assertIsNotNone(match, "未找到 resetResults()")
        body = match.group("body")
        for element in (
            "els.statNotes",
            "els.statMeasures",
            "els.statDuration",
            "els.statBpm",
            "els.statTuning",
            "els.statCapo",
            "els.statInstrument",
        ):
            self.assertIn(element, body, f"resetResults 未清空 {element}")
        self.assertIn("resetResults();", source, "失败路径必须调用 resetResults()")
        self.assertGreaterEqual(source.count("resetResults()"), 2, "handleFile 失败分支应重置结果")
        self.assertIn("clearEffectsPanel", source)
        self.assertIn("effects-chain", _read_text(FRONTEND / "index.html"))
        reset_body = body
        self.assertIn("clearEffectsPanel", reset_body)

    def test_debug_api_gated_by_query(self) -> None:
        source = _read_text(APP_JS)
        self.assertIn("function isDebugMode()", source)
        self.assertIn("get('debug') === '1'", source)
        self.assertIn("if (isDebugMode()) exposeTestApi();", source)
        self.assertEqual(source.count("exposeTestApi"), 2, "GTS 只允许定义 + 门控调用各一次")

    def test_export_base_name_shared(self) -> None:
        source = _read_text(APP_JS)
        self.assertIn("function exportBaseName()", source)
        self.assertGreaterEqual(source.count("exportBaseName()"), 3)
        self.assertIn("exportBaseName() + '_' + stamp + '.txt'", source)
        self.assertIn("exportBaseName() + '_' + stamp + '.json'", source)

    # -- F3：文件名边界 --------------------------------------------------

    def test_filename_helpers_boundaries(self) -> None:
        self.assertEqual(_basename("..\\..\\evil.wav"), "evil.wav")
        self.assertEqual(_basename("/etc/passwd.wav"), "passwd.wav")
        self.assertEqual(_basename(".."), "")
        self.assertEqual(_clean_filename(""), "")
        for length in (120, 121, 300):
            cleaned = _clean_filename("a" * length + ".wav")
            self.assertLessEqual(len(cleaned), 120)
            self.assertTrue(cleaned.endswith(".wav"))
        text_name = _clean_filename("a" * 300 + ".txt")
        self.assertLessEqual(len(text_name), 120)
        self.assertTrue(text_name.endswith(".txt"))
        # `.tar.wav` 只去掉最后一段扩展名后的 stem 语义
        self.assertTrue(_clean_filename("a" * 300 + ".tar.wav").endswith(".wav"))

    def test_long_wav_filename_http_success(self) -> None:
        for length in (121, 300):
            query = urlencode({"filename": "a" * length + ".wav"})
            status, _, data = self._request(
                "POST",
                "/api/transcribe?" + query,
                body=self.wav_bytes,
                headers={"Content-Type": "application/octet-stream"},
            )
            self.assertEqual(status, 200, data[:200])
            payload = json.loads(data.decode("utf-8"))
            filename = payload["meta"]["filename"]
            self.assertLessEqual(len(filename), 120)
            self.assertTrue(filename.endswith(".wav"))

    def test_long_txt_filename_rejected(self) -> None:
        query = urlencode({"filename": "a" * 121 + ".txt"})
        status, _, data = self._request(
            "POST",
            "/api/transcribe?" + query,
            body=self.wav_bytes,
            headers={"Content-Type": "application/octet-stream"},
        )
        self.assertEqual(status, 400)
        payload = json.loads(data.decode("utf-8"))
        self.assertEqual(payload["error"]["code"], "INVALID_AUDIO")

    # -- F10：/assets 路由 ------------------------------------------------

    def test_assets_route_serves_demo_wav(self) -> None:
        status, headers, data = self._request("GET", "/assets/demo_riff.wav")
        self.assertEqual(status, 200)
        self.assertTrue(headers.get("content-type", "").startswith("audio/wav"))
        self.assertEqual(data, DEMO.read_bytes())

    def test_assets_route_blocks_traversal(self) -> None:
        for path in (
            "/assets/..%2Ffrontend%2Findex.html",
            "/assets/..%5Cfrontend%5Cindex.html",
            "/assets/%2e%2e/frontend/index.html",
            "/assets/.hidden",
            "/assets/nope.wav",
            "/assets/",
        ):
            status, _, _ = self._request("GET", path)
            self.assertEqual(status, 404, f"路径应被拒绝：{path}")

    def test_assets_route_method_not_allowed(self) -> None:
        status, headers, data = self._request("POST", "/assets/demo_riff.wav", body=b"")
        self.assertEqual(status, 405)
        self.assertIn("get", headers.get("allow", "").lower())
        self.assertEqual(json.loads(data.decode("utf-8"))["error"]["code"], "METHOD_NOT_ALLOWED")

    # -- F13/F14：SPEC/README 文档一致性 ---------------------------------

    def test_spec_fallback_and_export_docs(self) -> None:
        text = _read_text(SPEC)
        self.assertIn('"fallback_reason": "未安装 basic-pitch，已回退 numpy 主路径"', text)
        self.assertIn("`fallback_reason` 取值", text)
        self.assertIn("/assets/<file>", text)
        self.assertIn("布尔开关", text)
        self.assertIn("`<原文件名去扩展名>_<yyyymmdd-HHMMSS>.json`", text)
        self.assertIn("test_frontend_contract.py", text)
        self.assertIn("v1.2.3", text)
        self.assertIn("t12", text)
        self.assertIn("t14", text)

    def test_spec_6_6_fallback_matches_doc(self) -> None:
        text = _read_text(SPEC)
        # §6.6 的示例块必须是 auto+numpy 回退：字符串而非 null
        blocks = re.findall(r'"engine": \{"name": "numpy".*?\}', text)
        self.assertTrue(blocks, "SPEC 缺少 engine 示例")
        matched = [block for block in blocks if "fallback_reason" in block]
        self.assertTrue(matched, "SPEC 缺少带 fallback_reason 的 engine 示例")
        self.assertIn("未安装 basic-pitch", matched[0])


if __name__ == "__main__":  # pragma: no cover
    unittest.main(verbosity=2)
