# -*- coding: utf-8 -*-
"""``backend.app`` HTTP 接口与 ``run.py`` 启动器测试（SPEC.md §6 / §4.8 / §9.1）。

测试通过真实 ``ThreadingHTTPServer``（端口 0 由系统分配）+ 线程启动，
覆盖：health、静态资源与 MIME、路径穿越、404/405、400/413/415/500、
临时目录清理、并发、上传文件名安全、run.py 的帮助与端口占用回退。
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import glob
import http.client
import io
import json
import os
import platform
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

import numpy as np

from backend import app as backend_app
from backend.audio_io import ffmpeg_path
from backend.tab import TUNINGS, string_midi
from run import fallback_ports, main as run_main

SR = 22050
BPM = 120.0
STEP = 60.0 / BPM
_MELODY = (64, 62, 60, 62, 64, 67, 64, 62)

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

_FRONTEND_FILES: dict[str, bytes] = {
    "index.html": (
        "<!doctype html>\n<html lang=\"zh-CN\">\n<head><meta charset=\"utf-8\">"
        "<title>GuitarTab Studio 测试页</title>"
        "<link rel=\"stylesheet\" href=\"/static/styles.css\"></head>\n"
        "<body><div id=\"app\">GuitarTab Studio</div>"
        "<script src=\"/static/app.js\"></script></body></html>\n"
    ).encode("utf-8"),
    "styles.css": b"body { background: #101418; color: #f2f2f2; }\n",
    "app.js": b"console.log('GuitarTab Studio');\n",
    "logo.png": b"\x89PNG\r\n\x1a\n" + b"\x00" * 32,
    "blob.dat": b"\x00\x01\x02binary-data\xff",
}


def _melody_notes(seconds: float) -> list[dict]:
    steps = int(round(seconds / STEP))
    return [
        {
            "start": index * STEP,
            "duration": STEP * 0.9,
            "midi": _MELODY[index % len(_MELODY)],
            "velocity": 0.8,
        }
        for index in range(steps)
    ]


def _write_wav(path: Path, seconds: float, seed: int = 7) -> Path:
    from backend import benchmark

    samples = benchmark.render_sequence(_melody_notes(seconds), sr=SR, duration=seconds, seed=seed)
    pcm = np.round(np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SR)
        handle.writeframes(pcm.tobytes())
    return path


def _temp_dirs() -> set[str]:
    return set(glob.glob(os.path.join(tempfile.gettempdir(), "guitartab-*")))


class ApiTest(unittest.TestCase):
    """真实 HTTP 服务端到端测试。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="guitartab-test-api-")
        root = Path(cls._tmp.name)

        frontend = root / "frontend"
        frontend.mkdir()
        for name, content in _FRONTEND_FILES.items():
            (frontend / name).write_bytes(content)
        cls._saved_frontend = backend_app._FRONTEND_DIR
        backend_app._FRONTEND_DIR = frontend

        cls.wav_4s = _write_wav(root / "demo_4s.wav", 4.0)
        cls.wav_30s = _write_wav(root / "demo_30s.wav", 30.0)
        cls.wav_4s_bytes = cls.wav_4s.read_bytes()
        cls.wav_30s_bytes = cls.wav_30s.read_bytes()
        cls.acoustic_demo = Path(__file__).resolve().parents[1] / "assets" / "demo_acoustic.wav"
        cls.corrupt_wav_bytes = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 24

        cls.mp3_bytes: bytes | None = None
        executable = ffmpeg_path()
        if executable is not None:
            mp3_path = root / "demo_4s.mp3"
            completed = subprocess.run(
                [
                    executable,
                    "-nostdin",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    str(cls.wav_4s),
                    "-codec:a",
                    "libmp3lame",
                    "-b:a",
                    "128k",
                    str(mp3_path),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            if completed.returncode == 0 and mp3_path.is_file():
                cls.mp3_bytes = mp3_path.read_bytes()

        cls.webm_bytes: bytes | None = None
        if executable is not None:
            webm_path = root / "demo_4s.webm"
            completed = subprocess.run(
                [
                    executable,
                    "-nostdin",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    str(cls.wav_4s),
                    "-c:a",
                    "libopus",
                    "-b:a",
                    "96k",
                    str(webm_path),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            if completed.returncode == 0 and webm_path.is_file():
                cls.webm_bytes = webm_path.read_bytes()

        cls._baseline_temp_dirs = _temp_dirs()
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
        else:  # pragma: no cover - 启动失败属于环境异常
            raise RuntimeError("测试用 HTTP 服务未能启动")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5.0)
        backend_app._FRONTEND_DIR = cls._saved_frontend
        cls._tmp.cleanup()

    # -- HTTP 辅助 -------------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            data = response.read()
            return response.status, {k.lower(): v for k, v in response.getheaders()}, data
        finally:
            connection.close()

    def _post_audio(
        self,
        query: dict[str, str | int] | None,
        body: bytes,
        content_type: str = "audio/wav",
    ) -> tuple[int, dict[str, str], bytes]:
        path = "/api/transcribe"
        if query is not None:
            path += "?" + urlencode(query)
        return self._request("POST", path, body=body, headers={"Content-Type": content_type})

    def _json(self, body: bytes) -> dict:
        return json.loads(body.decode("utf-8"))

    def _raw_exchange(self, request_bytes: bytes) -> bytes:
        """用原始 socket 发送请求并读到 EOF（用于伪造超大 Content-Length）。"""

        chunks: list[bytes] = []
        with socket.create_connection(("127.0.0.1", self.port), timeout=30) as sock:
            sock.sendall(request_bytes)
            try:
                sock.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            while True:
                try:
                    data = sock.recv(65536)
                except OSError:
                    break
                if not data:
                    break
                chunks.append(data)
        return b"".join(chunks)

    def _parse_raw_response(self, raw: bytes) -> tuple[int, dict, bytes]:
        head, _, body = raw.partition(b"\r\n\r\n")
        lines = head.split(b"\r\n")
        status = int(lines[0].split(b" ")[1]) if len(lines[0].split(b" ")) > 1 else 0
        return status, {}, body

    def _parse_response_parts(self, raw: bytes) -> tuple[int, dict[str, str], bytes]:
        head, _, body = raw.partition(b"\r\n\r\n")
        lines = head.split(b"\r\n")
        status = int(lines[0].split(b" ")[1]) if len(lines[0].split(b" ")) > 1 else 0
        headers: dict[str, str] = {}
        for line in lines[1:]:
            key, sep, value = line.partition(b":")
            if sep:
                headers[key.strip().decode("latin-1").lower()] = value.strip().decode("latin-1")
        return status, headers, body

    def _raw_keepalive_exchange(
        self, request: bytes, timeout: float = 2.0
    ) -> tuple[float, int, dict[str, str], bytes, bool]:
        """模拟浏览器：发送请求后保持写端打开，限时读取响应并观察连接是否关闭。

        返回 ``(耗时, 状态码, 响应头, 响应体, 服务端是否已关闭连接)``。
        若服务端写完响应后仍不关闭连接（t12 回归场景），读取会走到 timeout。
        """

        started = time.perf_counter()
        chunks: list[bytes] = []
        closed = False
        with socket.create_connection(("127.0.0.1", self.port), timeout=timeout) as sock:
            sock.sendall(request)
            sock.settimeout(timeout)
            while True:
                try:
                    data = sock.recv(65536)
                except socket.timeout:
                    break
                if not data:
                    closed = True
                    break
                chunks.append(data)
        elapsed = time.perf_counter() - started
        raw = b"".join(chunks)
        status, headers, body = self._parse_response_parts(raw)
        return elapsed, status, headers, body, closed

    def _keepalive_post(
        self,
        path: str,
        body: bytes,
        content_type: str = "audio/wav",
        send_body: bool = True,
        content_length: int | None = None,
    ) -> tuple[float, int, dict[str, str], bytes, bool]:
        declared = len(body) if content_length is None else int(content_length)
        request = (
            f"POST {path} HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{self.port}\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Content-Length: {declared}\r\n"
            "Connection: keep-alive\r\n\r\n"
        ).encode("ascii")
        if send_body:
            request += body
        return self._raw_keepalive_exchange(request)

    # -- health ----------------------------------------------------------

    def test_health_contract(self) -> None:
        status, headers, body = self._request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("application/json"))
        self.assertIn("charset=utf-8", headers["content-type"])
        self.assertEqual(headers["cache-control"], "no-store")
        payload = self._json(body)
        self.assertEqual(
            set(payload),
            {
                "ok",
                "status",
                "version",
                "python",
                "platform",
                "numpy",
                "ffmpeg",
                "ffmpeg_ok",
                "ffprobe",
                "import_policy",
                "supported_exts",
                "sample_rate",
                "tunings",
                "engine",
                "uptime_s",
            },
            "health 键必须与 SPEC §6.3 一致",
        )
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["version"], "1.2.0")
        self.assertEqual(payload["import_policy"], "direct-audio-only")
        self.assertTrue(payload["python"].startswith("3."))
        self.assertEqual(
            set(payload["platform"]), {"system", "release", "machine"}
        )
        self.assertEqual(payload["platform"]["system"], platform.system())
        self.assertEqual(payload["numpy"], np.__version__)
        self.assertEqual(payload["sample_rate"], 22050)
        self.assertIsInstance(payload["uptime_s"], float)
        self.assertGreaterEqual(payload["uptime_s"], 0.0)
        self.assertEqual(payload["engine"], {"name": "numpy", "available": ["numpy"]})
        self.assertEqual(
            payload["tunings"],
            [
                {"key": "standard", "label": "标准调弦"},
                {"key": "drop_d", "label": "Drop D"},
                {"key": "eb_standard", "label": "降半音（Eb）"},
                {"key": "d_standard", "label": "D 标准调弦"},
                {"key": "dadgad", "label": "DADGAD（木吉他）"},
                {"key": "open_d", "label": "Open D（木吉他）"},
                {"key": "open_g", "label": "Open G（木吉他）"},
            ],
        )
        self.assertIsInstance(payload["ffmpeg_ok"], bool)
        self.assertIsInstance(payload["ffprobe"], bool)
        self.assertIn("wav", payload["supported_exts"])
        self.assertIn("opus", payload["supported_exts"])
        if payload["ffmpeg"] is None:
            self.assertFalse(payload["ffmpeg_ok"])
        else:
            self.assertIsInstance(payload["ffmpeg"], str)
            self.assertTrue(payload["ffmpeg_ok"])

    def test_health_concurrent_five_requests(self) -> None:
        def call(_: int) -> tuple[int, bool]:
            status, _, body = self._request("GET", "/api/health")
            return status, bool(self._json(body)["ok"])

        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(call, range(5)))
        self.assertEqual(results, [(200, True)] * 5, "并发 5 个 health 请求全部 200")

    def test_head_health_has_no_body(self) -> None:
        status, headers, body = self._request("HEAD", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")
        self.assertGreater(int(headers["content-length"]), 0)

    # -- 静态资源 --------------------------------------------------------

    def test_get_index_serves_frontend(self) -> None:
        status, headers, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "text/html; charset=utf-8")
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertIn("GuitarTab Studio", body.decode("utf-8"))

    def test_get_index_missing_frontend_is_404_json(self) -> None:
        with mock.patch.object(backend_app, "_FRONTEND_DIR", Path("__不存在的目录__")):
            status, headers, body = self._request("GET", "/")
        self.assertEqual(status, 404)
        self.assertEqual(headers["content-type"], "application/json; charset=utf-8")
        self.assertEqual(self._json(body)["error"]["code"], "NOT_FOUND")

    def test_static_files_and_mime(self) -> None:
        expectations = {
            "/static/index.html": "text/html; charset=utf-8",
            "/static/styles.css": "text/css; charset=utf-8",
            "/static/app.js": "text/javascript; charset=utf-8",
            "/static/logo.png": "image/png",
            "/static/blob.dat": "application/octet-stream",
        }
        for path, expected_type in expectations.items():
            with self.subTest(path=path):
                status, headers, body = self._request("GET", path)
                self.assertEqual(status, 200)
                self.assertEqual(headers["content-type"], expected_type)
                self.assertEqual(headers["cache-control"], "max-age=3600")
                self.assertEqual(body, _FRONTEND_FILES[path.rsplit("/", 1)[-1]])

    def test_static_path_traversal_rejected(self) -> None:
        attempts = [
            "/static/../backend/app.py",
            "/static/..%2fbackend%2fapp.py",
            "/static/%2e%2e/backend/app.py",
            "/static/%2e%2e%2fbackend%2fapp.py",
            "/static/....//app.py",
            "/static//backend/app.py",
            "/static/.hidden",
            "/static/sub/dir.js",
            "/static/",
        ]
        for path in attempts:
            with self.subTest(path=path):
                status, headers, body = self._request("GET", path)
                self.assertEqual(status, 404, f"{path} 必须被拒绝")
                self.assertEqual(headers["content-type"], "application/json; charset=utf-8")
                payload = self._json(body)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["error"]["code"], "NOT_FOUND")
                self.assertNotIn(b"create_server", body, "响应不得泄露后端源码")
                self.assertNotIn(b"def ", body)

    def test_static_missing_file_404(self) -> None:
        status, _, body = self._request("GET", "/static/missing.js")
        self.assertEqual(status, 404)
        self.assertEqual(self._json(body)["error"]["code"], "NOT_FOUND")

    # -- 404 / 405 -------------------------------------------------------

    def test_unknown_api_routes_404(self) -> None:
        for method in ("GET", "POST"):
            with self.subTest(method=method):
                status, _, body = self._request(method, "/api/nope")
                self.assertEqual(status, 404)
                self.assertEqual(self._json(body)["error"]["code"], "NOT_FOUND")

    def test_method_not_allowed(self) -> None:
        cases = [
            ("POST", "/api/health"),
            ("GET", "/api/transcribe"),
            ("DELETE", "/api/health"),
            ("PUT", "/"),
        ]
        for method, path in cases:
            with self.subTest(method=method, path=path):
                status, _, body = self._request(method, path)
                self.assertEqual(status, 405)
                payload = self._json(body)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["error"]["code"], "METHOD_NOT_ALLOWED")

    # -- 参数校验 --------------------------------------------------------

    def test_missing_filename_400(self) -> None:
        for query in (None, {"filename": ""}, {"filename": "   "}, {"tuning": "standard"}):
            with self.subTest(query=query):
                status, _, body = self._post_audio(query, self.wav_4s_bytes)
                self.assertEqual(status, 400)
                payload = self._json(body)
                self.assertEqual(payload["error"]["code"], "MISSING_FILENAME")
                self.assertIn("filename", payload["error"]["message"])

    def test_invalid_parameters_400(self) -> None:
        cases = [
            ({"tuning": "open_c"}, "tuning"),
            ({"instrument": "ukulele"}, "instrument"),
            ({"instrument": ""}, "instrument"),
            ({"capo": 13}, "capo"),
            ({"capo": "abc"}, "capo"),
            ({"quantize": 3}, "quantize"),
            ({"quantize": "x"}, "quantize"),
            ({"bpm": 400}, "bpm"),
            ({"bpm": "abc"}, "bpm"),
            ({"engine": "magic"}, "engine"),
        ]
        for extra, field in cases:
            query = {"filename": "demo.wav", **extra}
            with self.subTest(extra=extra):
                status, headers, body = self._post_audio(query, self.wav_4s_bytes)
                self.assertEqual(status, 400)
                self.assertEqual(headers["content-type"], "application/json; charset=utf-8")
                payload = self._json(body)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["error"]["code"], "INVALID_PARAM")
                self.assertEqual(payload["error"]["field"], field)
                self.assertIsInstance(payload["error"]["message"], str)
                self.assertTrue(payload["error"]["message"].strip())
                self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in payload["error"]["message"]))

    def test_empty_body_400(self) -> None:
        for body in (b"", None):
            with self.subTest(body=body):
                status, _, raw = self._post_audio({"filename": "demo.wav"}, body or b"")
                self.assertEqual(status, 400)
                payload = self._json(raw)
                self.assertEqual(payload["error"]["code"], "EMPTY_BODY")
                self.assertEqual(payload["error"]["message"], "上传内容为空")

    def test_unsupported_extension_400(self) -> None:
        status, _, body = self._post_audio(
            {"filename": "note.txt"},
            b"this is not audio",
            content_type="application/octet-stream",
        )
        self.assertEqual(status, 400)
        payload = self._json(body)
        self.assertEqual(payload["error"]["code"], "INVALID_AUDIO")
        self.assertIn("无法解码音频文件", payload["error"]["message"])

    def test_corrupt_audio_400(self) -> None:
        for filename in ("corrupt.wav", "corrupt.mp3"):
            with self.subTest(filename=filename):
                status, _, body = self._post_audio(
                    {"filename": filename}, self.corrupt_wav_bytes
                )
                self.assertEqual(status, 400)
                payload = self._json(body)
                self.assertEqual(payload["error"]["code"], "INVALID_AUDIO")
                self.assertIn("wav/mp3/flac/m4a/ogg", payload["error"]["message"])

    def test_webm_upload_200(self) -> None:
        if self.webm_bytes is None:
            self.skipTest("ffmpeg 不可用或不支持 libopus/webm 编码")
        status, _, body = self._post_audio({"filename": "recording.webm"}, self.webm_bytes)
        self.assertEqual(status, 200, body[:300])
        payload = self._json(body)
        self.assertTrue(payload["ok"])
        self.assertGreater(len(payload["notes"]), 0)
        ascii_lines = payload["tab"]["ascii"]
        if isinstance(ascii_lines, str):
            ascii_lines = ascii_lines.split("\n")
        self.assertGreaterEqual(len(ascii_lines), 6)

    def test_unsupported_media_type_415(self) -> None:
        for content_type in (
            "text/plain",
            "text/csv; charset=utf-8",
            "application/json",
            "multipart/form-data; boundary=x",
        ):
            with self.subTest(content_type=content_type):
                status, headers, body = self._post_audio(
                    {"filename": "demo.wav"}, self.wav_4s_bytes, content_type=content_type
                )
                self.assertEqual(status, 415)
                self.assertEqual(headers["content-type"], "application/json; charset=utf-8")
                payload = self._json(body)
                self.assertEqual(payload["error"]["code"], "UNSUPPORTED_MEDIA_TYPE")
                self.assertIn("原始二进制", payload["error"]["message"])
                # UTF-8 无 BOM，message 为中文
                self.assertFalse(body.startswith(b"\xef\xbb\xbf"))
                self.assertIn("请以原始二进制方式上传音频文件".encode("utf-8"), body)

    # -- PDF 导出（v1.3.0）--------------------------------------------------

    def _pdf_result(self) -> dict:
        return {
            "meta": {
                "filename": "riff 中文.wav",
                "duration": 1.5,
                "tempo_bpm": 120.0,
                "sr": 22050,
                "note_count": 2,
                "instrument": "acoustic",
                "instrument_label": "木吉他（原声）",
                "tuning": "standard",
                "capo": 0,
                "quantize": 16,
            },
            "notes": [],
            "tab": {},
            "analysis": {},
        }

    def _post_pdf(self, payload: object, content_type: str = "application/json"):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        return self._request(
            "POST", "/api/export/pdf", body=body, headers={"Content-Type": content_type}
        )

    def test_export_pdf_tab_200(self) -> None:
        status, headers, body = self._post_pdf({"kind": "tab", "result": self._pdf_result()})
        self.assertEqual(status, 200, body[:300])
        self.assertEqual(headers["content-type"], "application/pdf")
        self.assertTrue(body.startswith(b"%PDF-1.4"))
        self.assertTrue(body.rstrip().endswith(b"%%EOF"))
        disposition = headers["content-disposition"]
        self.assertIn("attachment; filename=", disposition)
        self.assertIn("filename*=UTF-8''riff%20%E4%B8%AD%E6%96%87_tab.pdf", disposition)
        self.assertEqual(headers.get("cache-control"), "no-store")

    def test_export_pdf_effects_200_and_custom_filename(self) -> None:
        status, headers, body = self._post_pdf(
            {"kind": "effects", "result": self._pdf_result(), "filename": "参数 表"}
        )
        self.assertEqual(status, 200, body[:300])
        self.assertTrue(body.startswith(b"%PDF-1.4"))
        disposition = headers["content-disposition"]
        self.assertIn("filename*=UTF-8''%E5%8F%82%E6%95%B0%20%E8%A1%A8.pdf", disposition)
        status, _, tab_body = self._post_pdf({"kind": "tab", "result": self._pdf_result()})
        self.assertEqual(status, 200)
        self.assertNotEqual(body, tab_body, "TAB 谱与效果器分析 PDF 应生成不同文档")

    def test_export_pdf_invalid_requests(self) -> None:
        for payload, field in (
            ({"kind": "midi", "result": {}}, "kind"),
            ({"kind": "tab"}, "result"),
            ({"kind": "tab", "result": "x"}, "result"),
            ({"result": {}}, "kind"),
        ):
            with self.subTest(payload=payload):
                status, headers, body = self._post_pdf(payload)
                self.assertEqual(status, 400)
                self.assertEqual(headers["content-type"], "application/json; charset=utf-8")
                error = self._json(body)["error"]
                self.assertEqual(error["code"], "INVALID_PARAM")
                self.assertEqual(error["field"], field)

    def test_export_pdf_requires_json_content_type(self) -> None:
        status, _, body = self._post_pdf(
            {"kind": "tab", "result": self._pdf_result()}, content_type="text/plain"
        )
        self.assertEqual(status, 415)
        self.assertEqual(self._json(body)["error"]["code"], "UNSUPPORTED_MEDIA_TYPE")

    def test_export_pdf_payload_too_large_413(self) -> None:
        elapsed, status, _, body, closed = self._keepalive_post(
            "/api/export/pdf",
            b"",
            content_type="application/json",
            content_length=backend_app.MAX_PDF_BODY_BYTES + 1,
            send_body=False,
        )
        self.assertLess(elapsed, 2.0)
        self.assertEqual(status, 413)
        error = json.loads(body.decode("utf-8"))["error"]
        self.assertEqual(error["code"], "PAYLOAD_TOO_LARGE")
        self.assertIn("16 MB", error["message"])
        self.assertTrue(closed)

    def test_payload_too_large_413(self) -> None:
        before = _temp_dirs()
        oversized = backend_app.MAX_BODY_BYTES + 1
        raw_request = (
            "POST /api/transcribe?filename=big.wav HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{self.port}\r\n"
            "Content-Type: audio/wav\r\n"
            f"Content-Length: {oversized}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii")
        raw = self._raw_exchange(raw_request)
        status, _, body = self._parse_raw_response(raw)
        self.assertEqual(status, 413)
        payload = json.loads(body.decode("utf-8"))
        self.assertEqual(payload["error"]["code"], "PAYLOAD_TOO_LARGE")
        self.assertEqual(payload["error"]["message"], "文件过大：上限 64 MB")
        self.assertEqual(_temp_dirs() - before, set(), "413 路径不得残留临时目录")

    # -- 错误路径有界返回（t12：body 读满后不得再次 drain 阻塞）---------------

    def test_corrupt_audio_keepalive_returns_400_within_2s(self) -> None:
        elapsed, status, headers, body, closed = self._keepalive_post(
            "/api/transcribe?filename=corrupt.wav", self.corrupt_wav_bytes
        )
        self.assertTrue(body, "应收到完整错误响应")
        self.assertLess(elapsed, 2.0, f"损坏音频响应耗时 {elapsed:.2f}s，超过 2s 门禁")
        self.assertEqual(status, 400)
        self.assertEqual(headers.get("content-type"), "application/json; charset=utf-8")
        self.assertEqual(headers.get("connection"), "close")
        payload = json.loads(body.decode("utf-8"))
        self.assertEqual(payload["error"]["code"], "INVALID_AUDIO")
        self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in payload["error"]["message"]))
        self.assertTrue(closed, "错误响应后服务端必须关闭连接，浏览器 fetch 才能结束")

    def test_unsupported_media_type_with_body_returns_bounded(self) -> None:
        elapsed, status, _, body, closed = self._keepalive_post(
            "/api/transcribe?filename=demo.wav", b"x" * 2048, content_type="text/plain"
        )
        self.assertLess(elapsed, 2.0, "415 错误响应必须在 2s 内返回")
        self.assertEqual(status, 415)
        payload = json.loads(body.decode("utf-8"))
        self.assertEqual(payload["error"]["code"], "UNSUPPORTED_MEDIA_TYPE")
        self.assertTrue(closed)

    def test_payload_too_large_early_reject_without_reading_body(self) -> None:
        elapsed, status, _, body, closed = self._keepalive_post(
            "/api/transcribe?filename=big.wav",
            b"",
            content_length=backend_app.MAX_BODY_BYTES + 1,
            send_body=False,
        )
        self.assertLess(elapsed, 2.0, "超限请求即使不发送 body 也应尽早收到 413")
        self.assertEqual(status, 413)
        payload = json.loads(body.decode("utf-8"))
        self.assertEqual(payload["error"]["code"], "PAYLOAD_TOO_LARGE")
        self.assertIn("64 MB", payload["error"]["message"])
        self.assertTrue(closed)

    def test_internal_error_after_body_returns_bounded(self) -> None:
        before = _temp_dirs()
        with mock.patch.object(
            backend_app, "transcribe_file", side_effect=RuntimeError("boom")
        ):
            elapsed, status, _, body, closed = self._keepalive_post(
                "/api/transcribe?filename=demo_4s.wav", self.wav_4s_bytes
            )
        self.assertLess(elapsed, 2.0, "500 错误响应必须在 2s 内返回")
        self.assertEqual(status, 500)
        payload = json.loads(body.decode("utf-8"))
        self.assertEqual(payload["error"]["code"], "INTERNAL")
        self.assertEqual(payload["error"]["message"], "服务器内部错误")
        self.assertTrue(closed)
        self.assertEqual(_temp_dirs() - before, set())
        # 单请求 500 后服务继续可用。
        status, _, body = self._request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(self._json(body)["ok"])

    def test_keepalive_second_request_gets_response(self) -> None:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            for index in range(2):
                connection.request("GET", "/api/health")
                response = connection.getresponse()
                self.assertEqual(response.status, 200, f"第 {index + 1} 个 keep-alive 请求")
                self.assertTrue(json.loads(response.read().decode("utf-8"))["ok"])
        finally:
            connection.close()

    # -- 成功路径 --------------------------------------------------------

    def _assert_success_schema(self, payload: dict) -> None:
        self.assertEqual(set(payload), {"ok", "meta", "notes", "tab", "analysis"})
        self.assertTrue(payload["ok"])
        meta = payload["meta"]
        self.assertEqual(set(meta), _META_KEYS)
        self.assertEqual(meta["sr"], SR)
        self.assertIsInstance(meta["elapsed_ms"], int)
        self.assertGreaterEqual(meta["elapsed_ms"], 0)
        self.assertEqual(meta["engine"]["name"], "numpy")
        self.assertIsInstance(meta["engine"]["version"], str)
        fallback_reason = meta["engine"]["fallback_reason"]
        self.assertTrue(
            fallback_reason is None or (isinstance(fallback_reason, str) and fallback_reason.strip()),
            "fallback_reason 必须为 null 或非空中文原因",
        )

        notes = payload["notes"]
        self.assertGreater(len(notes), 0)
        self.assertEqual(meta["note_count"], len(notes))
        previous_end = -1.0
        for note in notes:
            self.assertEqual(set(note), _NOTE_KEYS)
            self.assertGreaterEqual(note["midi"], 28)
            self.assertLessEqual(note["midi"], 84)
            self.assertGreaterEqual(note["duration"], 0.06 - 1e-9)
            self.assertGreaterEqual(note["start"], previous_end - 1e-6)
            previous_end = note["start"] + note["duration"]

        tab = payload["tab"]
        self.assertEqual(set(tab), _TAB_KEYS)
        self.assertEqual(len(tab["ascii"]), 6)
        self.assertTrue(all(isinstance(line, str) and line.endswith("|") for line in tab["ascii"]))
        self.assertTrue(any(ch.isdigit() for ch in "".join(tab["ascii"])))
        self.assertEqual(tab["tuning"], meta["tuning"])
        self.assertEqual(tab["capo"], meta["capo"])
        self.assertEqual(tab["quantize"], meta["quantize"])
        self.assertEqual(tab["bpm"], meta["tempo_bpm"])
        for position in tab["positions"]:
            self.assertEqual(set(position), _POSITION_KEYS)
            self.assertIn(position["string"], (1, 2, 3, 4, 5, 6))
            self.assertGreaterEqual(position["fret"], 0)
            self.assertLessEqual(position["fret"], 24)
            self.assertEqual(
                position["midi"],
                string_midi(meta["tuning"], position["string"], position["fret"], meta["capo"]),
            )

        analysis = payload["analysis"]
        self.assertEqual(set(analysis), {"chords", "effects", "techniques"})
        chords = analysis["chords"]
        self.assertEqual(chords["method"], "chroma-template-v1")
        self.assertIsInstance(chords["available"], bool)
        self.assertIsInstance(chords["segments"], list)
        self.assertIsInstance(chords["progression"], list)
        self.assertIsInstance(chords["palette"], list)
        self.assertIsInstance(chords["warnings"], list)
        for segment in chords["segments"]:
            self.assertEqual(
                set(segment), {"start", "end", "root", "quality", "confidence", "name"}
            )
            self.assertGreaterEqual(segment["start"], 0.0)
            self.assertGreater(segment["end"], segment["start"])
            self.assertGreaterEqual(segment["confidence"], 0.0)
            self.assertLessEqual(segment["confidence"], 1.0)
        for diagram in chords["palette"]:
            self.assertEqual(
                set(diagram),
                {"name", "root", "root_pc", "quality", "quality_label", "frets", "base_fret", "capo", "tuning"},
            )
            self.assertEqual(len(diagram["frets"]), 6)
            self.assertEqual(diagram["tuning"], "standard")

        effects = analysis["effects"]
        self.assertEqual(
            set(effects),
            {"available", "confidence", "summary", "parameters", "chain", "features", "warnings"},
        )
        self.assertIsInstance(effects["summary"], str)
        parameter_keys = {entry["key"] for entry in effects["parameters"]}
        self.assertTrue(
            {"drive", "tone", "reverb", "delay", "compression", "noise_gate"}.issubset(
                parameter_keys
            )
        )
        for entry in effects["parameters"]:
            self.assertEqual(
                set(entry),
                {"key", "label", "percent", "level", "value_text", "details"},
            )
            self.assertTrue(
                entry["percent"] is None or 0 <= entry["percent"] <= 100,
                "percent 必须为 null 或 0–100 整数",
            )
        self.assertEqual(
            [item["key"] for item in effects["chain"]],
            ["noise_gate", "compression", "drive", "tone", "delay", "reverb"],
        )

        tech = analysis["techniques"]
        self.assertEqual(
            set(tech),
            {
                "available",
                "method",
                "summary",
                "counts",
                "position_summary",
                "events",
                "transitions",
                "annotated_ascii",
                "warnings",
            },
        )
        self.assertIsInstance(tech["available"], bool)
        self.assertEqual(tech["method"], "contour-fingering-v1")
        self.assertEqual(len(tech["annotated_ascii"]), 6)

    def test_transcribe_30s_under_15s(self) -> None:
        before = _temp_dirs()
        started = time.perf_counter()
        status, headers, body = self._post_audio(
            {"filename": "demo_30s.wav", "quantize": 16, "bpm": 120},
            self.wav_30s_bytes,
        )
        elapsed = time.perf_counter() - started
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "application/json; charset=utf-8")
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertLess(elapsed, 15.0, "30 s 音频端到端必须 < 15 s（SPEC §8.5）")
        payload = self._json(body)
        self._assert_success_schema(payload)
        meta = payload["meta"]
        self.assertEqual(meta["filename"], "demo_30s.wav")
        self.assertAlmostEqual(meta["duration"], 30.0, delta=0.01)
        self.assertEqual(meta["samples"], 30 * SR)
        self.assertEqual(meta["tempo_source"], "user")
        self.assertEqual(meta["tempo_bpm"], 120.0)
        self.assertEqual(len(payload["notes"]), 60, "60 个音符应全部检出")
        self.assertGreaterEqual(len(payload["tab"]["measures"]), 15)
        self.assertLess(meta["elapsed_ms"], 15000)
        self.assertEqual(_temp_dirs() - before, set(), "成功路径不得残留临时目录")

    def test_transcribe_mp3(self) -> None:
        if self.mp3_bytes is None:
            self.skipTest("ffmpeg 不可用，跳过 mp3 上传测试")
        status, _, body = self._post_audio(
            {"filename": "demo.mp3"}, self.mp3_bytes, content_type="audio/mpeg"
        )
        self.assertEqual(status, 200, body[:400])
        payload = self._json(body)
        self._assert_success_schema(payload)
        self.assertEqual(payload["meta"]["filename"], "demo.mp3")
        self.assertEqual(payload["notes"][0]["midi"] in range(28, 85), True)

    def test_transcribe_query_parameters(self) -> None:
        query = {
            "filename": "demo_4s.wav",
            "tuning": "drop_d",
            "capo": 2,
            "quantize": 8,
            "bpm": 100,
        }
        status, _, body = self._post_audio(query, self.wav_4s_bytes)
        self.assertEqual(status, 200)
        payload = self._json(body)
        self._assert_success_schema(payload)
        meta, tab = payload["meta"], payload["tab"]
        self.assertEqual(meta["tuning"], "drop_d")
        self.assertEqual(meta["tuning_label"], "Drop D")
        self.assertEqual(meta["capo"], 2)
        self.assertEqual(meta["quantize"], 8)
        self.assertEqual(meta["tempo_source"], "user")
        self.assertEqual(meta["tempo_bpm"], 100.0)
        self.assertEqual(tab["tuning"], "drop_d")
        self.assertEqual(tab["capo"], 2)
        self.assertEqual(tab["quantize"], 8)
        self.assertEqual(tab["bpm"], 100.0)
        self.assertGreater(len(tab["positions"]), 0)

    def test_transcribe_acoustic_mode(self) -> None:
        self.assertTrue(self.acoustic_demo.is_file(), "缺少 assets/demo_acoustic.wav")
        status, _, body = self._post_audio(
            {"filename": "demo_acoustic.wav", "instrument": "acoustic"},
            self.acoustic_demo.read_bytes(),
        )
        self.assertEqual(status, 200, body[:400])
        payload = self._json(body)
        self._assert_success_schema(payload)
        meta = payload["meta"]
        self.assertEqual(meta["instrument"], "acoustic")
        self.assertEqual(meta["instrument_label"], "木吉他（原声）")
        effects = payload["analysis"]["effects"]
        self.assertTrue(effects["available"])
        self.assertIn("木吉他原声模式", effects["summary"])
        self.assertTrue(any("原声模式" in warning for warning in meta["warnings"]))
        self.assertTrue(payload["analysis"]["chords"]["available"])
        self.assertGreaterEqual(len(payload["tab"]["positions"]), 1)

    def test_transcribe_auto_engine_fallback_reason(self) -> None:
        status, _, body = self._post_audio(
            {"filename": "demo_4s.wav", "engine": "auto"}, self.wav_4s_bytes
        )
        self.assertEqual(status, 200)
        engine = self._json(body)["meta"]["engine"]
        self.assertEqual(engine["name"], "numpy")
        self.assertIsInstance(engine["fallback_reason"], str)
        self.assertIn("numpy", engine["fallback_reason"])

    def test_transcribe_basic_pitch_returns_400(self) -> None:
        status, _, body = self._post_audio(
            {"filename": "demo_4s.wav", "engine": "basic_pitch"}, self.wav_4s_bytes
        )
        self.assertEqual(status, 400)
        payload = self._json(body)
        self.assertEqual(payload["error"]["code"], "INVALID_PARAM")
        self.assertTrue(payload["error"]["message"].strip())

    def test_empty_audio_result_is_200_with_warning(self) -> None:
        quiet = np.zeros(int(SR * 1.5), dtype=np.float64)
        pcm = np.round(quiet * 32767.0).astype("<i2")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(SR)
            handle.writeframes(pcm.tobytes())
        status, _, body = self._post_audio({"filename": "quiet.wav"}, buffer.getvalue())
        self.assertEqual(status, 200)
        payload = self._json(body)
        self.assertEqual(payload["notes"], [])
        self.assertEqual(payload["meta"]["note_count"], 0)
        self.assertTrue(payload["meta"]["warnings"])
        self.assertEqual(len(payload["tab"]["ascii"]), 6)

    def test_wav_upload_succeeds_without_ffmpeg(self) -> None:
        with mock.patch("backend.audio_io.ffmpeg_path", return_value=None), mock.patch.object(
            backend_app, "ffmpeg_path", return_value=None
        ):
            status, _, body = self._post_audio({"filename": "mic_take.wav"}, self.wav_4s_bytes)
        self.assertEqual(status, 200, body[:300])
        payload = self._json(body)
        self.assertTrue(payload["ok"])
        self.assertGreater(len(payload["notes"]), 0)

    def test_too_short_wav_returns_400_with_specific_message(self) -> None:
        before = _temp_dirs()
        tiny = np.zeros(200, dtype=np.float64)
        pcm = np.round(tiny * 32767.0).astype("<i2")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(SR)
            handle.writeframes(pcm.tobytes())
        status, _, body = self._post_audio({"filename": "tiny.wav"}, buffer.getvalue())
        self.assertEqual(status, 400)
        payload = self._json(body)
        self.assertEqual(payload["error"]["code"], "INVALID_AUDIO")
        self.assertIn("过短", payload["error"]["message"])
        self.assertNotIn(b"guitartab-", body)
        self.assertEqual(_temp_dirs() - before, set())

    # -- 安全与清理 ------------------------------------------------------

    def test_upload_filename_is_basename_only(self) -> None:
        cases = [
            ("C:\\Users\\evil\\clip.wav", "clip.wav"),
            ("../../etc/passwd.wav", "passwd.wav"),
            ("a; rm -rf ~ & echo pwned.wav", "a; rm -rf ~ & echo pwned.wav"),
        ]
        for raw_name, expected in cases:
            with self.subTest(filename=raw_name):
                status, _, body = self._post_audio({"filename": raw_name}, self.wav_4s_bytes)
                self.assertEqual(status, 200)
                payload = self._json(body)
                self.assertEqual(payload["meta"]["filename"], expected)
                self.assertNotIn("\\", payload["meta"]["filename"])
        # 服务在恶意文件名之后仍然健康（文件名从未进入 shell）。
        status, _, body = self._request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(self._json(body)["ok"])

    def test_temp_dirs_cleaned_on_failure(self) -> None:
        before = _temp_dirs()
        status, _, _ = self._post_audio({"filename": "corrupt.wav"}, self.corrupt_wav_bytes)
        self.assertEqual(status, 400)
        self.assertEqual(_temp_dirs() - before, set(), "失败路径不得残留临时目录")
        status, _, _ = self._post_audio({"filename": "demo_4s.wav"}, self.wav_4s_bytes)
        self.assertEqual(status, 200)
        self.assertEqual(_temp_dirs() - before, set(), "成功路径不得残留临时目录")

    def test_internal_error_500_and_server_survives(self) -> None:
        before = _temp_dirs()
        with mock.patch.object(
            backend_app, "transcribe_file", side_effect=RuntimeError("boom /secret/path")
        ):
            status, _, body = self._post_audio({"filename": "demo_4s.wav"}, self.wav_4s_bytes)
        self.assertEqual(status, 500)
        payload = self._json(body)
        self.assertEqual(payload["error"]["code"], "INTERNAL")
        self.assertEqual(payload["error"]["message"], "服务器内部错误")
        self.assertNotIn(b"secret", body, "500 响应不得泄露内部路径/异常细节")
        self.assertEqual(_temp_dirs() - before, set())
        # 单请求 500 后服务继续可用。
        status, _, body = self._request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(self._json(body)["ok"])

    def test_create_server_random_port_and_occupied_port(self) -> None:
        server = backend_app.create_server("127.0.0.1", 0)
        try:
            port = int(server.server_address[1])
            self.assertGreater(port, 0)
            self.assertEqual(server.server_address[0], "127.0.0.1")
            self.assertTrue(server.daemon_threads)
        finally:
            server.server_close()

        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        occupied = blocker.getsockname()[1]
        try:
            with self.assertRaises(OSError):
                backend_app.create_server("127.0.0.1", occupied)
        finally:
            blocker.close()

    # -- run.py ----------------------------------------------------------

    def test_run_help(self) -> None:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), self.assertRaises(SystemExit) as caught:
            run_main(["--help"])
        self.assertEqual(caught.exception.code, 0)
        text = buffer.getvalue()
        self.assertIn("--host", text)
        self.assertIn("--port", text)
        self.assertIn("--no-browser", text)
        self.assertIn("--no-fallback", text)

    def test_run_port_occupied_returns_1(self) -> None:
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(5)
        occupied = blocker.getsockname()[1]
        stdout, stderr = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = run_main(
                    [
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(occupied),
                        "--no-browser",
                        "--no-fallback",
                    ]
                )
        finally:
            blocker.close()
        self.assertEqual(code, 1)
        combined = stdout.getvalue() + stderr.getvalue()
        self.assertIn("无法启动服务", combined)
        self.assertIn(str(occupied), combined)

    def test_run_fallback_port_order(self) -> None:
        # SPEC §4.8：先试指定端口，再 8770、8772，最后 port+1..port+10（去重）。
        self.assertEqual(
            fallback_ports(8765),
            [8765, 8770, 8772, 8766, 8767, 8768, 8769, 8771, 8773, 8774, 8775],
        )
        self.assertEqual(fallback_ports(8765, no_fallback=True), [8765])
        self.assertEqual(
            fallback_ports(8770),
            [8770, 8772, 8771, 8773, 8774, 8775, 8776, 8777, 8778, 8779, 8780],
        )
        self.assertEqual(len(set(fallback_ports(8765))), len(fallback_ports(8765)))

    def test_no_temp_dir_leak_from_suite(self) -> None:
        # 所有请求完成后，测试开始前的临时目录集合之外不应出现新的 guitartab-*。
        self.assertEqual(_temp_dirs() - self._baseline_temp_dirs, set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
