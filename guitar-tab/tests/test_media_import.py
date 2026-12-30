# -*- coding: utf-8 -*-
"""多来源音频导入、元数据探测与对应 HTTP 接口测试（SPEC.md §29）。"""

from __future__ import annotations

import http.client
import http.server
import json
import math
import shutil
import socket
import struct
import tempfile
import threading
import time
import unittest
import urllib.parse
import wave
from pathlib import Path
from unittest import mock

from backend import app as backend_app
from backend import media_import
from backend.audio_io import probe_audio
from backend.media_import import (
    MediaImportError,
    extract_first_url,
    import_media_url,
)

SR = 22050


def _write_tone(path: Path, seconds: float = 0.5, frequency: float = 440.0) -> bytes:
    frames = int(SR * seconds)
    samples = (
        int(5000 * math.sin(2 * math.pi * frequency * i / SR)) for i in range(frames)
    )
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SR)
        handle.writeframes(b"".join(struct.pack("<h", value) for value in samples))
    return path.read_bytes()


class _MediaHandler(http.server.BaseHTTPRequestHandler):
    """可控响应：/sample.wav、/stream（无扩展名）、/page.html、/fake.wav、/missing。"""

    wav_bytes: bytes = b""

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path
        if path == "/sample.wav":
            self._respond(200, "audio/wav", self.wav_bytes, filename="sample.wav")
        elif path == "/stream":
            self._respond(200, "audio/wav", self.wav_bytes)
        elif path == "/page.html":
            self._respond(200, "text/html; charset=utf-8", b"<html><body>not audio</body></html>")
        elif path == "/fake.wav":
            self._respond(200, "audio/wav", b"<!doctype html><html><body>oops</body></html>")
        elif path == "/empty.wav":
            self._respond(200, "audio/wav", b"")
        else:
            self._respond(404, "text/plain", b"missing")

    def _respond(
        self,
        status: int,
        content_type: str,
        body: bytes,
        filename: str | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        if body:
            self.wfile.write(body)


class MediaImportUnitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="guitartab-test-import-")
        cls.root = Path(cls._tmp.name)
        cls.wav_bytes = _write_tone(cls.root / "sample.wav")
        _MediaHandler.wav_bytes = cls.wav_bytes
        cls.media_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MediaHandler)
        cls.media_port = int(cls.media_server.server_address[1])
        cls.media_thread = threading.Thread(
            target=cls.media_server.serve_forever,
            kwargs={"poll_interval": 0.02},
            daemon=True,
        )
        cls.media_thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.media_server.shutdown()
        cls.media_server.server_close()
        cls.media_thread.join(timeout=5.0)
        cls._tmp.cleanup()

    def _url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.media_port}{path}"

    def _dest(self) -> Path:
        path = Path(tempfile.mkdtemp(prefix="dest-", dir=self.root))
        self.addCleanup(lambda: shutil.rmtree(path, ignore_errors=True))
        return path

    def test_extract_first_url_from_chat_text(self) -> None:
        text = "看这个：https://example.com/a.mp3，或者 http://x.test/b.wav。"
        self.assertEqual(extract_first_url(text), "https://example.com/a.mp3")
        self.assertEqual(extract_first_url("（https://example.com/a.wav）"), "https://example.com/a.wav")
        self.assertEqual(extract_first_url("https://example.com/c.ogg请听"), "https://example.com/c.ogg")
        self.assertEqual(extract_first_url("没有链接"), "")
        self.assertEqual(extract_first_url(None), "")

    def test_rejects_non_http_schemes_and_empty_input(self) -> None:
        dest = self._dest()
        for value in ("", "file:///etc/passwd", "ftp://example.com/a.mp3", "javascript:alert(1)"):
            with self.assertRaises(MediaImportError):
                import_media_url(value, str(dest), allow_private=True)

    def test_download_direct_audio_with_sanitized_filename(self) -> None:
        dest = self._dest()
        result = import_media_url(
            self._url("/sample.wav"),
            str(dest),
            filename="../../聊天 语音*.wav",
            allow_private=True,
        )
        path = Path(result["path"])
        self.assertTrue(path.is_file())
        self.assertEqual(path.parent, dest)
        self.assertNotIn("..", result["filename"])
        self.assertNotIn("/", result["filename"])
        self.assertTrue(result["filename"].endswith(".wav"))
        self.assertEqual(path.read_bytes(), self.wav_bytes)
        self.assertEqual(result["import_policy"], "direct-audio-only")
        self.assertEqual(result["size_bytes"], len(self.wav_bytes))
        self.assertEqual(result["source_url"], self._url("/sample.wav"))
        self.assertTrue(result["content_type"].startswith("audio/"))

    def test_missing_extension_falls_back_to_content_type(self) -> None:
        dest = self._dest()
        result = import_media_url(self._url("/stream"), str(dest), allow_private=True)
        self.assertEqual(Path(result["path"]).suffix, ".wav")
        self.assertTrue(Path(result["path"]).is_file())

    def test_duplicate_names_do_not_overwrite(self) -> None:
        dest = self._dest()
        first = import_media_url(
            self._url("/sample.wav"), str(dest), filename="same.wav", allow_private=True
        )
        second = import_media_url(
            self._url("/sample.wav"), str(dest), filename="same.wav", allow_private=True
        )
        self.assertNotEqual(first["path"], second["path"])
        self.assertEqual(Path(first["path"]).name, "same.wav")
        self.assertEqual(Path(second["path"]).name, "same-2.wav")

    def test_rejects_html_content_type(self) -> None:
        dest = self._dest()
        with self.assertRaises(MediaImportError) as ctx:
            import_media_url(self._url("/page.html"), str(dest), allow_private=True)
        self.assertIn("网页", str(ctx.exception))

    def test_rejects_markup_disguised_as_audio(self) -> None:
        dest = self._dest()
        with self.assertRaises(MediaImportError) as ctx:
            import_media_url(self._url("/fake.wav"), str(dest), allow_private=True)
        self.assertIn("网页", str(ctx.exception))

    def test_rejects_empty_body_and_http_error(self) -> None:
        dest = self._dest()
        with self.assertRaises(MediaImportError) as empty_ctx:
            import_media_url(self._url("/empty.wav"), str(dest), allow_private=True)
        self.assertIn("为空", str(empty_ctx.exception))
        with self.assertRaises(MediaImportError) as missing_ctx:
            import_media_url(self._url("/missing.wav"), str(dest), allow_private=True)
        self.assertIn("HTTP 404", str(missing_ctx.exception))

    def test_rejects_oversized_download_without_partial_file(self) -> None:
        dest = self._dest()
        with self.assertRaises(MediaImportError) as ctx:
            import_media_url(
                self._url("/sample.wav"), str(dest), max_bytes=64, allow_private=True
            )
        self.assertIn("上限", str(ctx.exception))
        self.assertEqual(list(dest.iterdir()), [])

    def test_blocks_platform_share_hosts_without_network(self) -> None:
        dest = self._dest()
        for url in (
            "https://music.163.com/song?id=1",
            "https://y.qq.com/n/ryqq/songDetail/abc",
            "https://www.bilibili.com/video/BV1xx",
            "https://b23.tv/abc",
            "https://music.apple.com/us/song/1",
            "https://youtu.be/abc",
        ):
            with mock.patch("backend.media_import.socket.getaddrinfo") as resolver:
                with self.assertRaises(MediaImportError) as ctx:
                    import_media_url(url, str(dest))
            self.assertIn("不解析", str(ctx.exception))
            resolver.assert_not_called()

    def test_blocks_localhost_private_and_metadata_addresses(self) -> None:
        dest = self._dest()
        cases = [
            "http://127.0.0.1/a.wav",
            "http://localhost/a.wav",
            "http://10.0.0.5/a.wav",
            "http://192.168.1.10/a.wav",
            "http://169.254.169.254/latest/meta-data/",
            "http://100.64.0.1/a.wav",
            "http://[::1]/a.wav",
            "http://[fe80::1]/a.wav",
            "http://0.0.0.0/a.wav",
            "http://[::ffff:127.0.0.1]/a.wav",
        ]
        for url in cases:
            with self.assertRaises(MediaImportError) as ctx:
                import_media_url(url, str(dest))
            self.assertIn("公网", str(ctx.exception), url)
        self.assertEqual(list(dest.iterdir()), [])

    def test_allows_only_public_routable_ip_when_private_import_disabled(self) -> None:
        self.assertTrue(media_import.is_public_ip("93.184.216.34"))
        self.assertTrue(media_import.is_public_ip("2606:2800:220:1:248:1893:25c8:1946"))
        for value in ("127.0.0.1", "10.1.2.3", "172.16.1.1", "192.168.1.1", "169.254.1.1", "100.64.1.1", "224.0.0.1", "::1", "fd00::1", "fe80::1", "not-an-ip"):
            self.assertFalse(media_import.is_public_ip(value), value)

    def test_rejects_credentials_in_url(self) -> None:
        dest = self._dest()
        with self.assertRaises(MediaImportError) as ctx:
            import_media_url("https://user:secret@example.com/a.wav", str(dest))
        self.assertIn("凭据", str(ctx.exception))
        self.assertNotIn("secret", str(ctx.exception))

    def test_rejects_dns_resolving_to_private_address(self) -> None:
        dest = self._dest()
        fake = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.8", 443))]
        with mock.patch("backend.media_import.socket.getaddrinfo", return_value=fake):
            with self.assertRaises(MediaImportError) as ctx:
                import_media_url("https://audio.example.com/a.wav", str(dest))
        self.assertIn("公网", str(ctx.exception))

    def test_rejects_backslash_obfuscated_url(self) -> None:
        dest = self._dest()
        with self.assertRaises(MediaImportError) as ctx:
            import_media_url("https://example.com\\@127.0.0.1/a.wav", str(dest))
        self.assertIn("反斜杠", str(ctx.exception))

    def test_probe_audio_wav_metadata(self) -> None:
        info = probe_audio(str(self.root / "sample.wav"), filename="我的 录音.wav")
        self.assertEqual(info["filename"], "我的 录音.wav")
        self.assertEqual(info["extension"], "wav")
        self.assertEqual(info["format"], "WAV")
        self.assertTrue(info["supported"])
        self.assertTrue(info["decodable"])
        self.assertEqual(info["decoder"], "wave")
        self.assertAlmostEqual(info["duration"], 0.5, places=2)
        self.assertEqual(info["sample_rate"], SR)
        self.assertEqual(info["channels"], 1)
        self.assertEqual(info["size_bytes"], len(self.wav_bytes))
        self.assertEqual(info["codec"], "PCM (16-bit)")
        self.assertNotIn(str(self.root), json.dumps(info, ensure_ascii=False))


class MediaImportApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="guitartab-test-import-api-")
        cls.root = Path(cls._tmp.name)
        frontend = cls.root / "frontend"
        frontend.mkdir()
        (frontend / "index.html").write_text("<!doctype html><title>test</title>", encoding="utf-8")
        cls._saved_frontend = backend_app._FRONTEND_DIR
        backend_app._FRONTEND_DIR = frontend
        cls.wav_bytes = _write_tone(cls.root / "sample.wav")
        _MediaHandler.wav_bytes = cls.wav_bytes
        cls.media_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MediaHandler)
        cls.media_port = int(cls.media_server.server_address[1])
        cls.media_thread = threading.Thread(
            target=cls.media_server.serve_forever,
            kwargs={"poll_interval": 0.02},
            daemon=True,
        )
        cls.media_thread.start()
        cls._import_patch = mock.patch(
            "backend.app.import_media_url", side_effect=cls._fake_import
        )
        cls._import_patch.start()
        cls.server = backend_app.create_server("127.0.0.1", 0)
        cls.port = int(cls.server.server_address[1])
        cls.thread = threading.Thread(
            target=cls.server.serve_forever,
            kwargs={"poll_interval": 0.02},
            daemon=True,
        )
        cls.thread.start()
        deadline = time.time() + 5.0
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", cls.port), timeout=0.5):
                    break
            except OSError:
                time.sleep(0.01)
        else:  # pragma: no cover
            raise RuntimeError("测试用 HTTP 服务未能启动")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5.0)
        cls.media_server.shutdown()
        cls.media_server.server_close()
        cls.media_thread.join(timeout=5.0)
        cls._import_patch.stop()
        backend_app._FRONTEND_DIR = cls._saved_frontend
        cls._tmp.cleanup()

    @classmethod
    def _fake_import(
        cls, url: str, dest_dir: str, filename: str | None = None, **_: object
    ) -> dict:
        if "/page.html" in url:
            raise MediaImportError(
                "该链接返回的是网页/文本而不是音频文件。仅支持可直接下载的音频直链；"
                "出于版权与平台规则，本软件不解析音乐平台分享页。请导入本地音频或使用官方导出功能。"
            )
        if "/missing" in url:
            raise MediaImportError("下载失败：服务器返回 HTTP 404")
        name = filename or ("stream.wav" if "/stream" in url else "sample.wav")
        path = Path(dest_dir) / name
        path.write_bytes(cls.wav_bytes)
        return {
            "path": str(path),
            "filename": name,
            "size_bytes": len(cls.wav_bytes),
            "content_type": "audio/wav",
            "source_url": url,
            "import_policy": "direct-audio-only",
        }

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
            return (
                response.status,
                {key.lower(): value for key, value in response.getheaders()},
                response.read(),
            )
        finally:
            connection.close()

    def _url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.media_port}{path}"

    def _import(self, payload: object, content_type: str = "application/json"):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        return self._request(
            "POST", "/api/import/url", body=body, headers={"Content-Type": content_type}
        )

    def test_health_reports_import_capabilities(self) -> None:
        status, _, body = self._request("GET", "/api/health")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertIsInstance(payload["ffprobe"], bool)
        self.assertEqual(payload["import_policy"], "direct-audio-only")
        self.assertIn("wav", payload["supported_exts"])
        self.assertIn("m4b", payload["supported_exts"])
        self.assertFalse(any(ext.startswith(".") for ext in payload["supported_exts"]))

    def test_audio_info_endpoint(self) -> None:
        status, headers, body = self._request(
            "POST",
            "/api/audio/info?filename=" + urllib.parse.quote("我的 录音.wav"),
            body=self.wav_bytes,
            headers={"Content-Type": "audio/wav"},
        )
        self.assertEqual(status, 200, body[:300])
        self.assertIn("application/json", headers["content-type"])
        payload = json.loads(body)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["filename"], "我的 录音.wav")
        self.assertEqual(payload["format"], "WAV")
        self.assertAlmostEqual(payload["duration"], 0.5, places=2)
        self.assertEqual(payload["sample_rate"], SR)
        self.assertEqual(payload["channels"], 1)
        self.assertNotIn(str(self.root), json.dumps(payload, ensure_ascii=False))

    def test_audio_info_validation_errors(self) -> None:
        status, _, body = self._request(
            "POST", "/api/audio/info", body=self.wav_bytes, headers={"Content-Type": "audio/wav"}
        )
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body)["error"]["code"], "MISSING_FILENAME")
        status, _, body = self._request(
            "POST",
            "/api/audio/info?filename=x.txt",
            body=b"hello",
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(status, 415)
        self.assertFalse(json.loads(body)["ok"])

    def test_import_url_returns_audio_with_headers(self) -> None:
        status, headers, body = self._import(
            {"url": f"帮我导入 {self._url('/sample.wav')}，谢谢"}
        )
        self.assertEqual(status, 200, body[:300])
        self.assertEqual(body, self.wav_bytes)
        self.assertTrue(headers["content-type"].startswith("audio/"))
        self.assertEqual(headers["x-guitartab-import-policy"], "direct-audio-only")
        self.assertEqual(
            urllib.parse.unquote(headers["x-guitartab-filename"]), "sample.wav"
        )
        self.assertIn("attachment;", headers["content-disposition"])
        self.assertEqual(headers.get("cache-control"), "no-store")

    def test_import_url_custom_filename(self) -> None:
        status, headers, body = self._import(
            {"url": self._url("/sample.wav"), "filename": "来自微信.wav"}
        )
        self.assertEqual(status, 200, body[:300])
        self.assertEqual(
            urllib.parse.unquote(headers["x-guitartab-filename"]), "来自微信.wav"
        )

    def test_import_url_html_page_friendly_error(self) -> None:
        status, headers, body = self._import({"url": self._url("/page.html")})
        self.assertEqual(status, 400)
        self.assertIn("application/json", headers["content-type"])
        payload = json.loads(body)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "IMPORT_FAILED")
        self.assertIn("网页", payload["error"]["message"])
        self.assertNotIn("Traceback", body.decode("utf-8", errors="replace"))

    def test_import_url_validation_errors(self) -> None:
        cases = [
            ({"url": "ftp://example.com/a.mp3"}, "INVALID_PARAM"),
            ({"url": "没有链接"}, "INVALID_PARAM"),
            ({}, "INVALID_PARAM"),
            ({"url": 123}, "INVALID_PARAM"),
            ({"url": "https://example.com/a.wav", "filename": 5}, "INVALID_PARAM"),
        ]
        for payload, code in cases:
            status, _, body = self._import(payload)
            self.assertEqual(status, 400, payload)
            self.assertEqual(json.loads(body)["error"]["code"], code, payload)

    def test_import_url_requires_json(self) -> None:
        status, _, body = self._import({"url": "https://example.com/a.wav"}, "text/plain")
        self.assertEqual(status, 415)
        self.assertEqual(json.loads(body)["error"]["code"], "UNSUPPORTED_MEDIA_TYPE")

    def test_import_url_rejects_malformed_json(self) -> None:
        status, _, body = self._request(
            "POST",
            "/api/import/url",
            body=b"{not-json",
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body)["error"]["code"], "INVALID_PARAM")

    def test_import_url_cleans_temp_directories(self) -> None:
        before = set(Path(tempfile.gettempdir()).glob("guitartab-import-*"))
        status, _, _ = self._import({"url": self._url("/sample.wav")})
        self.assertEqual(status, 200)
        after = set(Path(tempfile.gettempdir()).glob("guitartab-import-*"))
        self.assertEqual(after - before, set())

    def test_import_url_rejects_loopback_and_platform_links(self) -> None:
        self._import_patch.stop()
        try:
            for url in (
                self._url("/sample.wav"),
                "https://music.163.com/song?id=1",
                "https://y.qq.com/n/ryqq/songDetail/abc",
            ):
                status, headers, body = self._import({"url": url})
                self.assertEqual(status, 400, (url, body[:300]))
                self.assertIn("application/json", headers["content-type"])
                payload = json.loads(body)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["error"]["code"], "IMPORT_FAILED")
                self.assertIn("不解析" if "music" in url or "y.qq" in url else "公网", payload["error"]["message"])
        finally:
            self._import_patch.start()


class ComplianceSourceTest(unittest.TestCase):
    """防止重新引入平台解析/yt-dlp/内网访问回退。"""

    def test_no_platform_parser_or_ytdlp_wiring(self) -> None:
        root = Path(__file__).resolve().parents[1]
        backend = (root / "backend" / "media_import.py").read_text(encoding="utf-8")
        app_py = (root / "backend" / "app.py").read_text(encoding="utf-8")
        app_js = (root / "frontend" / "app.js").read_text(encoding="utf-8")
        index = (root / "frontend" / "index.html").read_text(encoding="utf-8")
        asset = (
            root / "android" / "java" / "com" / "guitartab" / "studio" / "AssetServer.java"
        ).read_text(encoding="utf-8")
        for name, text in {
            "app.py": app_py,
            "app.js": app_js,
            "index.html": index,
            "AssetServer.java": asset,
        }.items():
            self.assertNotIn("yt_dlp", text, name)
            self.assertNotIn("find_ytdlp", text, name)
            self.assertNotIn("Used-Ytdlp", text, name)
        self.assertNotIn("import yt_dlp", backend)
        self.assertIn('IMPORT_POLICY = "direct-audio-only"', backend)
        self.assertIn("X-GuitarTab-Import-Policy", app_py)
        self.assertIn("X-GuitarTab-Import-Policy", asset)
        self.assertIn("validateImportUrl", asset)
        self.assertIn("isPublicAddress", asset)
        self.assertIn("不解析音乐", app_js)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
