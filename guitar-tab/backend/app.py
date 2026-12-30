# GuitarTab Studio 标准库 HTTP 服务
"""标准库 ``ThreadingHTTPServer`` 实现的本地 HTTP 服务（SPEC.md §4.6 / §6）。

职责：

* 静态服务：``GET /`` 返回 ``frontend/index.html``；``GET /static/<file>`` 与
  ``GET /assets/<file>`` 仅允许一层、白名单字符的文件名，解析后必须仍在对应目录内
  （防路径穿越；assets 用于 ``assets/demo_riff.wav`` 演示音频）；
* 接口：``GET /api/health`` 与 ``POST /api/transcribe``（原始二进制请求体）；
  另有 ``POST /api/export/pdf``（JSON 提交转写结果，返回 application/pdf）；
* 安全：64 MB 请求体上限、每请求独立临时目录且响应前删除、上传文件名只取
  ``basename`` 且只用于展示与扩展名校验（绝不进入 shell）、错误响应不泄露路径；
* 日志：访问日志（方法/路径/状态码/耗时）写 stdout；异常 traceback 写 stderr。

依赖：仅标准库 + numpy（numpy 由转写链路间接使用），不引入第三方框架。
"""

from __future__ import annotations

import errno
import http.server
import json
import math
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.parse
from pathlib import Path
from typing import Any

import numpy as np

from . import __version__
from .audio_io import (
    AUDIO_MIME_BY_EXT,
    SR,
    SUPPORTED_EXTS,
    AudioDecodeError,
    ffmpeg_path,
    ffprobe_path,
    mime_type_for_ext,
    probe_audio,
)
from .constants import DEFAULT_INSTRUMENT, INSTRUMENTS
from .media_import import (
    IMPORT_POLICY,
    MediaImportError,
    extract_first_url,
    import_media_url,
)
from .pdf_export import build_pdf, default_pdf_filename
from .tab import (
    BPM_MAX,
    BPM_MIN,
    CAPO_MAX,
    DEFAULT_QUANTIZE,
    QUANTIZE_CHOICES,
    TUNINGS,
)
from .transcribe import transcribe_file

__all__ = ["MAX_BODY_BYTES", "create_server"]

#: 请求体上限：64 MB（SPEC.md §4.6）。
MAX_BODY_BYTES: int = 64 * 1024 * 1024

#: PDF 导出请求体上限：16 MB（JSON 回传转写结果）。
MAX_PDF_BODY_BYTES: int = 16 * 1024 * 1024

#: URL 导入请求体上限（仅包含链接与小段文本）。
MAX_IMPORT_BODY_BYTES: int = 64 * 1024

#: 默认监听地址与端口（SPEC.md §4.8）。
DEFAULT_HOST: str = "127.0.0.1"
DEFAULT_PORT: int = 8765

#: 分块读取请求体的大小。
_READ_CHUNK: int = 64 * 1024

#: 提前返回错误时最多丢弃多少请求体（超大 body 直接关闭连接，见 _discard_request_body）。
_DRAIN_LIMIT: int = 8 * 1024 * 1024

#: 展示用文件名上限（SPEC.md §6.4）：截断只作用于 stem，扩展名始终保留（t14 F3）。
_MAX_FILENAME_LEN: int = 120

#: 405 响应的 Allow 头（t14 F8）。
_ALLOW_METHODS: str = "GET, HEAD, POST, PUT, DELETE, OPTIONS, PATCH, TRACE"

#: ``/static/<file>`` 只允许一层、白名单字符的文件名（SPEC.md §6.2）。
_STATIC_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

#: 静态资源扩展名 → MIME（不依赖 Windows 注册表，避免 .js 被映射成 text/plain）。
_STATIC_MIME: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".map": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".wasm": "application/wasm",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".aac": "audio/aac",
    ".wma": "audio/x-ms-wma",
    ".aiff": "audio/aiff",
    ".aif": "audio/aiff",
    ".amr": "audio/amr",
    ".3gp": "audio/3gpp",
    ".mp4": "audio/mp4",
    ".m4b": "audio/mp4",
    ".mkv": "audio/x-matroska",
    ".mov": "video/quicktime",
    ".oga": "audio/ogg",
    ".mp2": "audio/mpeg",
    ".mpga": "audio/mpeg",
    ".caf": "audio/x-caf",
    ".m4a": "audio/mp4",
    ".webm": "audio/webm",
}

_JSON_TYPE = "application/json; charset=utf-8"
_HTML_TYPE = "text/html; charset=utf-8"
_TEXT_TYPE = "text/plain; charset=utf-8"
_PDF_TYPE = "application/pdf"

#: Content-Type 命中这些值/前缀时返回 415（必须用原始二进制上传，SPEC.md §6.4）。
_REJECTED_CONTENT_TYPES = frozenset({"application/json", "multipart/form-data"})

#: 模块导入时间，用于 health 的 ``uptime_s``。
_STARTED_AT: float = time.time()

#: GUI 前端目录（测试可 monkeypatch 该模块变量）。
_FRONTEND_DIR: Path = Path(__file__).resolve().parent.parent / "frontend"

#: 静态资产目录（演示音频 assets/demo_riff.wav；测试可 monkeypatch）。
_ASSETS_DIR: Path = Path(__file__).resolve().parent.parent / "assets"

#: ffmpeg 版本探测缓存：``{"done": bool, "version": str | None}``。
_FFMPEG_PROBE: dict[str, Any] = {"done": False, "version": None}

_INT_RE = re.compile(r"^[+-]?\d+$")
_VERSION_RE = re.compile(r"\d+(?:\.\d+)+")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


# ---------------------------------------------------------------------------
# 错误与参数校验
# ---------------------------------------------------------------------------


class _RequestError(Exception):
    """可直接映射为 SPEC §6.5 错误 JSON 的请求错误。"""

    def __init__(self, status: int, code: str, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.status = int(status)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"ok": False, "error": error}


def _missing_filename() -> _RequestError:
    return _RequestError(400, "MISSING_FILENAME", "缺少文件名参数 filename", "filename")


def _invalid_param(message: str, field: str | None = None) -> _RequestError:
    return _RequestError(400, "INVALID_PARAM", message, field)


def _empty_body() -> _RequestError:
    return _RequestError(400, "EMPTY_BODY", "上传内容为空")


def _invalid_audio(message: str | None = None) -> _RequestError:
    if message is None:
        supported = "/".join(ext.lstrip(".") for ext in SUPPORTED_EXTS)
        message = f"无法解码音频文件，请确认格式为 {supported}"
    return _RequestError(400, "INVALID_AUDIO", message)


def _not_found(message: str = "接口不存在") -> _RequestError:
    return _RequestError(404, "NOT_FOUND", message)


def _method_not_allowed() -> _RequestError:
    return _RequestError(405, "METHOD_NOT_ALLOWED", "请求方法不允许")


def _payload_too_large() -> _RequestError:
    return _RequestError(413, "PAYLOAD_TOO_LARGE", "文件过大：上限 64 MB")


def _export_payload_too_large() -> _RequestError:
    return _RequestError(413, "PAYLOAD_TOO_LARGE", "导出数据过大：上限 16 MB")


def _unsupported_export_type() -> _RequestError:
    return _RequestError(415, "UNSUPPORTED_MEDIA_TYPE", "请以 application/json 提交导出请求")


def _invalid_export(message: str, field: str | None = None) -> _RequestError:
    return _RequestError(400, "INVALID_PARAM", message, field)


def _unsupported_media_type() -> _RequestError:
    return _RequestError(415, "UNSUPPORTED_MEDIA_TYPE", "请以原始二进制方式上传音频文件")


def _ffmpeg_missing() -> _RequestError:
    return _RequestError(500, "FFMPEG_MISSING", "未找到 ffmpeg，无法解码该音频格式")


def _internal_error() -> _RequestError:
    return _RequestError(500, "INTERNAL", "服务器内部错误")


def _basename(raw: str | None) -> str:
    """取 basename、去掉控制字符与路径分隔符，但**不截断长度**。

    扩展名校验必须基于未截断的 basename，否则超长文件名会在校验前丢失后缀
    （t14 F3）。返回值绝不拼接进命令行或作为服务器路径。
    """

    if raw is None:
        return ""
    name = str(raw).replace("\\", "/").rsplit("/", 1)[-1]
    name = _CONTROL_CHARS_RE.sub("", name).strip()
    if name in {".", ".."}:
        return ""
    return name


def _clean_filename(raw: str | None) -> str:
    """清洗为安全 basename，并按 ``_MAX_FILENAME_LEN`` 截断（保留扩展名）。

    先取后缀再截断 stem，使 ``len(filename) <= 120`` 且
    ``Path(filename).suffix`` 与上传文件一致（t14 F3）。
    """

    name = _basename(raw)
    if not name:
        return ""
    suffix = Path(name).suffix
    if not suffix or suffix == ".":
        return name[:_MAX_FILENAME_LEN]
    stem = name[: -len(suffix)]
    keep = max(0, _MAX_FILENAME_LEN - len(suffix))
    cleaned = stem[:keep] + suffix
    if len(cleaned) <= _MAX_FILENAME_LEN:
        return cleaned
    # 畸形超长“扩展名”（如 130 个字符）无法既保后缀又限长：退回硬截断。
    return cleaned[:_MAX_FILENAME_LEN]


def _query_value(params: dict[str, list[str]], name: str) -> str | None:
    values = params.get(name)
    if not values:
        return None
    return values[-1]


def _validate_tuning(raw: str | None) -> str:
    value = "standard" if raw is None or not raw.strip() else raw.strip()
    if value not in TUNINGS:
        raise _invalid_param("调弦取值必须为 " + "/".join(TUNINGS), "tuning")
    return value


def _validate_instrument(raw: str | None) -> str:
    value = DEFAULT_INSTRUMENT if raw is None else raw.strip()
    if value not in INSTRUMENTS:
        raise _invalid_param("乐器取值必须为 electric/acoustic", "instrument")
    return value


def _validate_capo(raw: str | None) -> int:
    if raw is None or not raw.strip():
        return 0
    text = raw.strip()
    if not _INT_RE.fullmatch(text):
        raise _invalid_param(f"变调夹必须为 0–{CAPO_MAX} 的整数", "capo")
    value = int(text, 10)
    if not 0 <= value <= CAPO_MAX:
        raise _invalid_param(f"变调夹必须在 0–{CAPO_MAX} 品之间", "capo")
    return value


def _validate_quantize(raw: str | None) -> int:
    if raw is None or not raw.strip():
        return DEFAULT_QUANTIZE
    text = raw.strip()
    if not _INT_RE.fullmatch(text):
        raise _invalid_param("量化取值必须为 0/4/8/16/32", "quantize")
    value = int(text, 10)
    if value not in QUANTIZE_CHOICES:
        raise _invalid_param("量化取值必须为 0/4/8/16/32", "quantize")
    return value


def _validate_bpm(raw: str | None) -> float | None:
    if raw is None or not raw.strip():
        return None
    text = raw.strip()
    try:
        value = float(text)
    except ValueError:
        raise _invalid_param(f"速度 bpm 必须为 {BPM_MIN:.0f}–{BPM_MAX:.0f} 之间的数字", "bpm") from None
    if not math.isfinite(value) or not BPM_MIN <= value <= BPM_MAX:
        raise _invalid_param(f"速度 bpm 必须为 {BPM_MIN:.0f}–{BPM_MAX:.0f} 之间的数字", "bpm")
    return value


def _validate_engine(raw: str | None) -> str:
    value = "auto" if raw is None or not raw.strip() else raw.strip()
    if value not in {"auto", "numpy", "basic_pitch"}:
        raise _invalid_param("引擎取值必须为 auto/numpy/basic_pitch", "engine")
    return value


def _content_type(headers) -> str:
    raw = headers.get("Content-Type")
    if not raw:
        return ""
    return str(raw).split(";", 1)[0].strip().lower()


def _content_length(headers) -> int:
    raw = headers.get("Content-Length")
    if raw is None:
        raise _empty_body()
    try:
        value = int(str(raw).strip(), 10)
    except (TypeError, ValueError):
        raise _empty_body() from None
    return value


def _ffmpeg_version() -> str | None:
    """返回 ffmpeg 版本号（如 ``9.0.2``）；不可用返回 ``None``。结果缓存。"""

    if _FFMPEG_PROBE["done"]:
        return _FFMPEG_PROBE["version"]
    executable = ffmpeg_path()
    version: str | None = None
    if executable is not None:
        try:
            completed = subprocess.run(
                [executable, "-version"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=5.0,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            completed = None
        if completed is not None and completed.returncode == 0:
            text = completed.stdout.decode("utf-8", "replace")
            first_line = text.splitlines()[0] if text.splitlines() else ""
            match = _VERSION_RE.search(first_line)
            if match:
                version = match.group(0)
            elif first_line.strip():
                version = first_line.strip()[:80]
    _FFMPEG_PROBE["version"] = version
    _FFMPEG_PROBE["done"] = True
    return version


def _health_payload() -> dict:
    ffmpeg_version = _ffmpeg_version()
    return {
        "ok": True,
        "status": "ok",
        "version": __version__,
        "python": platform.python_version(),
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
        },
        "numpy": np.__version__,
        "ffmpeg": ffmpeg_version,
        "ffmpeg_ok": ffmpeg_version is not None,
        "ffprobe": ffprobe_path() is not None,
        "import_policy": IMPORT_POLICY,
        "supported_exts": [ext.lstrip(".") for ext in SUPPORTED_EXTS],
        "sample_rate": SR,
        "tunings": [{"key": key, "label": TUNINGS[key]["label"]} for key in TUNINGS],
        "engine": {"name": "numpy", "available": ["numpy"]},
        "uptime_s": round(time.time() - _STARTED_AT, 3),
    }


def _log_error(message: str) -> None:
    try:
        sys.stderr.write(f"[GuitarTab] {message}\n")
        sys.stderr.flush()
    except Exception:  # pragma: no cover - 日志失败不得影响服务
        pass


# ---------------------------------------------------------------------------
# 请求处理
# ---------------------------------------------------------------------------


class _GuitarTabHandler(http.server.BaseHTTPRequestHandler):
    """单请求处理器：路由见 SPEC.md §6.2。"""

    server_version = f"GuitarTabStudio/{__version__}"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 120

    # -- 日志 ---------------------------------------------------------------

    def log_request(self, code="-", size="-"):
        started = getattr(self, "_request_started", None)
        elapsed = ""
        if started is not None:
            elapsed = f" {max(0.0, (time.perf_counter() - started) * 1000.0):.0f}ms"
        self.log_message('"%s" %s%s', self.requestline, code, elapsed)

    def log_message(self, fmt, *args):
        try:
            sys.stdout.write(f"[GuitarTab] {self.address_string()} {fmt % args}\n")
            sys.stdout.flush()
        except Exception:  # pragma: no cover - 日志失败不得影响服务
            pass

    def handle_one_request(self):
        self._request_started = time.perf_counter()
        # 单连接可承载多个 keep-alive 请求：每请求重置响应/请求体状态（t12）。
        self._body_consumed = False
        self._headers_sent = False
        super().handle_one_request()

    # -- 路由 ---------------------------------------------------------------

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler 约定
        self._dispatch("GET")

    def do_HEAD(self):  # noqa: N802
        self._dispatch("HEAD")

    def do_POST(self):  # noqa: N802
        self._dispatch("POST")

    def do_PUT(self):  # noqa: N802
        self._dispatch("PUT")

    def do_DELETE(self):  # noqa: N802
        self._dispatch("DELETE")

    def do_OPTIONS(self):  # noqa: N802
        self._dispatch("OPTIONS")

    def do_PATCH(self):  # noqa: N802 - /api/* 统一 JSON 405（t14 F8）
        self._dispatch("PATCH")

    def do_TRACE(self):  # noqa: N802
        self._dispatch("TRACE")

    def send_error(self, code, message=None, explain=None):
        """未知 HTTP 方法（BaseHTTPRequestHandler 默认 501 HTML）在 /api/* 下改回 JSON 405。

        Stdlib 在缺少 ``do_<METHOD>`` 时调用 ``send_error(501, ...)``；对 API 路径
        必须保持与已支持方法一致的 JSON 错误契约（t14 F8）。
        """

        try:
            path = urllib.parse.urlsplit(getattr(self, "path", "") or "").path
        except ValueError:
            path = ""
        if code == 501 and path.startswith("/api/"):
            self._headers_sent = False
            self._fail(_method_not_allowed(), close=True)
            return
        super().send_error(code, message, explain)

    def _dispatch(self, method: str) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path or "/"
        try:
            if path == "/":
                if method in {"GET", "HEAD"}:
                    self._serve_index()
                else:
                    self._fail(_method_not_allowed(), close=True)
            elif path.startswith("/static/"):
                if method in {"GET", "HEAD"}:
                    self._serve_static(path)
                else:
                    self._fail(_method_not_allowed(), close=True)
            elif path.startswith("/assets/"):
                if method in {"GET", "HEAD"}:
                    self._serve_assets(path)
                else:
                    self._fail(_method_not_allowed(), close=True)
            elif path == "/api/health":
                if method in {"GET", "HEAD"}:
                    self._send_json(200, _health_payload())
                else:
                    self._fail(_method_not_allowed(), close=True)
            elif path == "/api/transcribe":
                if method == "POST":
                    self._transcribe(parsed.query)
                else:
                    self._fail(_method_not_allowed(), close=True)
            elif path == "/api/audio/info":
                if method == "POST":
                    self._audio_info(parsed.query)
                else:
                    self._fail(_method_not_allowed(), close=True)
            elif path == "/api/import/url":
                if method == "POST":
                    self._import_url()
                else:
                    self._fail(_method_not_allowed(), close=True)
            elif path == "/api/export/pdf":
                if method == "POST":
                    self._export_pdf()
                else:
                    self._fail(_method_not_allowed(), close=True)
            elif path.startswith("/api/"):
                self._fail(_not_found())
            else:
                self._fail(_not_found())
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:  # pragma: no cover - 兜底：单请求异常不得让服务崩溃
            _log_error("处理请求时发生未捕获异常：")
            traceback.print_exc()
            self._fail(_internal_error(), close=True)

    # -- 静态资源 -----------------------------------------------------------

    def _serve_index(self) -> None:
        index_path = _FRONTEND_DIR / "index.html"
        try:
            resolved = index_path.resolve(strict=True)
            root = _FRONTEND_DIR.resolve()
        except OSError:
            self._fail(_not_found("前端页面尚未就绪（frontend/index.html 不存在）"))
            return
        if resolved.parent != root or not resolved.is_file():
            self._fail(_not_found("前端页面尚未就绪（frontend/index.html 不存在）"))
            return
        try:
            data = resolved.read_bytes()
        except OSError:
            self._fail(_not_found("前端页面尚未就绪（frontend/index.html 不存在）"))
            return
        self._send_bytes(200, data, _HTML_TYPE, cache_seconds=None)

    def _serve_local_file(self, root_dir: Path, name: str, cache_seconds: int = 3600) -> None:
        """安全地返回 ``root_dir`` 下的一层文件（``/static`` 与 ``/assets`` 共用）。"""
        if (
            not name
            or len(name) > 128
            or not _STATIC_NAME_RE.fullmatch(name)
            or name.startswith(".")
        ):
            self._fail(_not_found("资源不存在"))
            return
        try:
            root = root_dir.resolve()
            resolved = (root_dir / name).resolve(strict=True)
        except OSError:
            self._fail(_not_found("资源不存在"))
            return
        # 解析后仍须位于 root 内（同时拦截指向外部的符号链接）。
        if resolved.parent != root or not resolved.is_file():
            self._fail(_not_found("资源不存在"))
            return
        try:
            data = resolved.read_bytes()
        except OSError:
            self._fail(_not_found("资源不存在"))
            return
        suffix = resolved.suffix.lower()
        content_type = _STATIC_MIME.get(suffix) or AUDIO_MIME_BY_EXT.get(suffix, "application/octet-stream")
        self._send_bytes(200, data, content_type, cache_seconds=cache_seconds)

    def _serve_static(self, path: str) -> None:
        self._serve_local_file(_FRONTEND_DIR, path[len("/static/"):])

    def _serve_assets(self, path: str) -> None:
        """``GET /assets/<file>``：演示音频等静态资产（t10 F4/F10）。"""
        self._serve_local_file(_ASSETS_DIR, path[len("/assets/"):])

    # -- 健康检查 -----------------------------------------------------------

    # -- 转写 ---------------------------------------------------------------

    def _transcribe(self, raw_query: str) -> None:
        # 1) 参数校验（不读取请求体；出错时关闭连接，避免残留 body）。
        try:
            params = urllib.parse.parse_qs(raw_query, keep_blank_values=True)
            # 后缀校验必须用未截断的 basename；展示名在通过校验后再截断（t14 F3）。
            raw_filename = _basename(_query_value(params, "filename"))
            if not raw_filename:
                raise _missing_filename()
            tuning = _validate_tuning(_query_value(params, "tuning"))
            capo = _validate_capo(_query_value(params, "capo"))
            quantize = _validate_quantize(_query_value(params, "quantize"))
            bpm = _validate_bpm(_query_value(params, "bpm"))
            engine = _validate_engine(_query_value(params, "engine"))
            instrument = _validate_instrument(_query_value(params, "instrument"))
            content_type = _content_type(self.headers)
            if content_type.startswith("text/") or content_type in _REJECTED_CONTENT_TYPES:
                raise _unsupported_media_type()
            suffix = Path(raw_filename).suffix.lower()
            if suffix not in SUPPORTED_EXTS:
                raise _invalid_audio()
            filename = _clean_filename(raw_filename)
            length = _content_length(self.headers)
            if length > MAX_BODY_BYTES:
                raise _payload_too_large()
            if length <= 0:
                raise _empty_body()
        except _RequestError as exc:
            self._fail(exc, close=True)
            return

        # 2) 原始二进制写入独立临时目录；无论成败都在响应前删除（SPEC.md §4.6）。
        tmp_dir = tempfile.mkdtemp(prefix="guitartab-")
        result: dict | None = None
        try:
            try:
                upload_path = os.path.join(tmp_dir, "upload" + suffix)
                self._stream_body(upload_path, length)
                result = transcribe_file(
                    upload_path,
                    tuning=tuning,
                    capo=capo,
                    quantize=quantize,
                    bpm=bpm,
                    engine=engine,
                    instrument=instrument,
                )
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)
        except _RequestError as exc:
            self._fail(exc, close=True)
            return
        except AudioDecodeError as exc:
            _log_error(f"音频解码失败：{exc}")
            detail = str(exc)
            if suffix != ".wav" and ffmpeg_path() is None:
                self._fail(_ffmpeg_missing(), close=True)
            elif "过短" in detail:
                self._fail(_invalid_audio("音频过短（不足 0.05 秒），请延长录音后重试"), close=True)
            elif "过长" in detail:
                self._fail(_invalid_audio("音频过长（超过 600 秒上限），请裁剪后重试"), close=True)
            else:
                self._fail(_invalid_audio(), close=True)
            return
        except ValueError as exc:
            # transcribe_file 的参数/渲染校验错误 → 400（SPEC.md §4.5）。
            self._fail(_invalid_param(str(exc) or "参数非法"), close=True)
            return
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
            return
        except Exception:
            _log_error("转写时发生未捕获异常：")
            traceback.print_exc()
            self._fail(_internal_error(), close=True)
            return

        # 3) 结果里的文件名替换为用户上传的 basename（临时文件名不外泄）。
        result.setdefault("meta", {})["filename"] = filename
        self._send_json(200, {"ok": True, **result})

    # -- 音频信息 -----------------------------------------------------------

    def _audio_info(self, raw_query: str) -> None:
        """POST /api/audio/info?filename=...：读取上传音频的格式、时长、声道、标签。"""
        try:
            params = urllib.parse.parse_qs(raw_query, keep_blank_values=True)
            raw_filename = _basename(_query_value(params, "filename"))
            if not raw_filename:
                raise _missing_filename()
            content_type = _content_type(self.headers)
            if content_type.startswith("text/") or content_type in _REJECTED_CONTENT_TYPES:
                raise _unsupported_media_type()
            suffix = Path(raw_filename).suffix.lower()
            if suffix not in SUPPORTED_EXTS:
                raise _invalid_audio()
            filename = _clean_filename(raw_filename)
            length = _content_length(self.headers)
            if length > MAX_BODY_BYTES:
                raise _payload_too_large()
            if length <= 0:
                raise _empty_body()
        except _RequestError as exc:
            self._fail(exc, close=True)
            return

        tmp_dir = tempfile.mkdtemp(prefix="guitartab-info-")
        try:
            try:
                upload_path = os.path.join(tmp_dir, "upload" + suffix)
                self._stream_body(upload_path, length)
                info = probe_audio(upload_path, filename=filename)
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)
        except _RequestError as exc:
            self._fail(exc, close=True)
            return
        except AudioDecodeError as exc:
            _log_error(f"音频信息读取失败：{exc}")
            self._fail(_invalid_audio(), close=True)
            return
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
            return
        except Exception:
            _log_error("读取音频信息时发生未捕获异常：")
            traceback.print_exc()
            self._fail(_internal_error(), close=True)
            return
        self._send_json(200, {"ok": True, **info})

    # -- 链接导入 -----------------------------------------------------------

    def _import_url(self) -> None:
        """POST /api/import/url：JSON ``{url, filename?}`` → 下载后的音频二进制。"""
        try:
            content_type = _content_type(self.headers)
            if not content_type.startswith("application/json"):
                raise _RequestError(415, "UNSUPPORTED_MEDIA_TYPE", "请以 application/json 提交链接导入请求")
            length = _content_length(self.headers)
            if length > MAX_IMPORT_BODY_BYTES:
                raise _RequestError(413, "PAYLOAD_TOO_LARGE", "链接请求内容过大")
            if length <= 0:
                raise _empty_body()
        except _RequestError as exc:
            self._fail(exc, close=True)
            return
        tmp_dir: str | None = None
        try:
            raw = self.rfile.read(length)
            self._body_consumed = True
            if len(raw) < length:
                raise _RequestError(400, "INVALID_PARAM", "请求体不完整", "body")
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                raise _RequestError(400, "INVALID_PARAM", "请求体必须是 UTF-8 JSON", "body")
            if not isinstance(payload, dict):
                raise _RequestError(400, "INVALID_PARAM", "请求体必须是 JSON 对象", "body")
            raw_url = payload.get("url")
            if not isinstance(raw_url, str) or not raw_url.strip():
                raise _RequestError(400, "INVALID_PARAM", "请提供音频链接", "url")
            url = extract_first_url(raw_url)
            if not url:
                raise _RequestError(400, "INVALID_PARAM", "请提供 http/https 开头的音频链接", "url")
            filename = payload.get("filename")
            if filename is not None and not isinstance(filename, str):
                raise _RequestError(400, "INVALID_PARAM", "文件名必须是字符串", "filename")
            filename = _basename(filename if isinstance(filename, str) else None) or None
            tmp_dir = tempfile.mkdtemp(prefix="guitartab-import-")
            try:
                imported = import_media_url(url, tmp_dir, filename=filename)
            except MediaImportError as exc:
                _log_error(f"链接导入失败：{exc}")
                raise _RequestError(400, "IMPORT_FAILED", str(exc)) from None
            final_path = Path(imported["path"])
            try:
                data = final_path.read_bytes()
            except OSError:
                raise _RequestError(400, "IMPORT_FAILED", "导入的音频文件无法读取") from None
            display_name = _basename(imported.get("filename") or final_path.name) or final_path.name
            display_name = display_name[:_MAX_FILENAME_LEN]
            mime = mime_type_for_ext(display_name)
            if mime == "application/octet-stream" and imported.get("content_type"):
                mime = str(imported["content_type"])
            ascii_name = re.sub(r"[^A-Za-z0-9._-]", "_", display_name) or "imported-audio"
            disposition = "attachment; filename=\"%s\"; filename*=UTF-8''%s" % (
                ascii_name,
                urllib.parse.quote(display_name, safe=""),
            )
            self._send_bytes(
                200,
                data,
                mime,
                cache_seconds=None,
                extra_headers={
                    "Content-Disposition": disposition,
                    "X-GuitarTab-Filename": urllib.parse.quote(display_name, safe=""),
                    "X-GuitarTab-Import-Policy": str(imported.get("import_policy") or IMPORT_POLICY),
                },
            )
        except _RequestError as exc:
            self._fail(exc, close=True)
            return
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
            return
        except Exception:
            _log_error("链接导入时发生未捕获异常：")
            traceback.print_exc()
            self._fail(_internal_error(), close=True)
            return
        finally:
            if tmp_dir:
                shutil.rmtree(tmp_dir, ignore_errors=True)

    # -- PDF 导出 -----------------------------------------------------------

    def _export_pdf(self) -> None:
        """POST /api/export/pdf：JSON ``{kind, result[, filename]}`` → application/pdf。"""

        try:
            content_type = _content_type(self.headers)
            if not content_type.startswith("application/json"):
                raise _unsupported_export_type()
            length = _content_length(self.headers)
            if length > MAX_PDF_BODY_BYTES:
                raise _export_payload_too_large()
            if length <= 0:
                raise _empty_body()
        except _RequestError as exc:
            self._fail(exc, close=True)
            return

        try:
            raw = self.rfile.read(length)
            self._body_consumed = True
            if len(raw) < length:
                raise _invalid_export("导出请求体不完整", "body")
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                raise _invalid_export("请求体必须是 UTF-8 JSON", "body")
            if not isinstance(payload, dict):
                raise _invalid_export("请求体必须是 JSON 对象", "body")
            kind = payload.get("kind")
            if kind not in ("tab", "effects"):
                raise _invalid_export("PDF 类型必须为 tab/effects", "kind")
            result = payload.get("result")
            if not isinstance(result, dict):
                raise _invalid_export("缺少 result 转写结果", "result")
            raw_name = payload.get("filename")
            if isinstance(raw_name, str) and raw_name.strip():
                name = _basename(raw_name)[:_MAX_FILENAME_LEN]
                if not name:
                    raise _invalid_export("导出文件名非法", "filename")
                name = _CONTROL_CHARS_RE.sub("", name).strip()
                if not name:
                    raise _invalid_export("导出文件名非法", "filename")
                if not name.lower().endswith(".pdf"):
                    name += ".pdf"
            else:
                name = default_pdf_filename(kind, result)
            pdf = build_pdf(kind, result)
        except _RequestError as exc:
            self._fail(exc, close=True)
            return
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
            return
        except Exception:
            _log_error("导出 PDF 时发生未捕获异常：")
            traceback.print_exc()
            self._fail(_internal_error(), close=True)
            return

        ascii_name = re.sub(r"[^A-Za-z0-9._-]", "_", name) or "guitartab.pdf"
        if not ascii_name.lower().endswith(".pdf"):
            ascii_name += ".pdf"
        disposition = "attachment; filename=\"%s\"; filename*=UTF-8''%s" % (
            ascii_name,
            urllib.parse.quote(name, safe=""),
        )
        self._send_bytes(
            200,
            pdf,
            _PDF_TYPE,
            cache_seconds=None,
            extra_headers={"Content-Disposition": disposition},
        )

    def _stream_body(self, path: str, length: int) -> None:
        remaining = int(length)
        received = 0
        opened = False
        try:
            with open(path, "wb") as handle:
                opened = True
                while remaining > 0:
                    chunk = self.rfile.read(min(_READ_CHUNK, remaining))
                    if not chunk:
                        break
                    handle.write(chunk)
                    received += len(chunk)
                    remaining -= len(chunk)
        except OSError as exc:  # 磁盘写入失败等
            raise _internal_error() from exc
        finally:
            if opened:
                # 一旦开始读取请求体，本请求不再做二次 drain：读满 Content-Length 后
                # rfile 已无剩余字节，再按 Content-Length 重读会阻塞在 socket 上，
                # 导致错误响应虽已写出但连接不关闭（t12）。
                self._body_consumed = True
        if remaining > 0:
            raise _invalid_audio("上传数据不完整，请重试")
        if received <= 0:
            raise _empty_body()

    # -- 响应 ---------------------------------------------------------------

    def _send_json(
        self,
        status: int,
        payload: dict,
        close: bool = False,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        try:
            body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (TypeError, ValueError):  # pragma: no cover - 正常结果不会触发
            body = json.dumps(
                {"ok": False, "error": {"code": "INTERNAL", "message": "服务器内部错误"}},
                ensure_ascii=False,
            ).encode("utf-8")
            status = 500
        self._send_bytes(
            status,
            body,
            _JSON_TYPE,
            cache_seconds=None,
            close=close,
            extra_headers=extra_headers,
        )

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        cache_seconds: int | None,
        close: bool = False,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        if getattr(self, "_headers_sent", False):
            self.close_connection = True
            return
        self._headers_sent = True
        if close:
            self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if cache_seconds is None:
            self.send_header("Cache-Control", "no-store")
        else:
            self.send_header("Cache-Control", f"max-age={int(cache_seconds)}")
        if close:
            self.send_header("Connection", "close")
        for header_name, header_value in (extra_headers or {}).items():
            self.send_header(header_name, header_value)
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    def _fail(self, error: _RequestError, close: bool = False) -> None:
        extra_headers = {"Allow": _ALLOW_METHODS} if error.status == 405 else None
        self._send_json(error.status, error.payload(), close=close, extra_headers=extra_headers)
        if close:
            # 先写出错误响应，再有界地丢弃剩余请求体：Windows 上带着未读数据
            # close() 会触发 RST，客户端可能因此读不到错误响应（WinError 10053）。
            self._discard_request_body()

    def _discard_request_body(self) -> None:
        if getattr(self, "_body_consumed", False):
            # 请求体已在 _stream_body 中读完（或读取已终止），再次读取只会阻塞。
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0 or length > _DRAIN_LIMIT:
            return
        remaining = length
        while remaining > 0:
            try:
                chunk = self.rfile.read(min(_READ_CHUNK, remaining))
            except OSError:
                return
            if not chunk:
                return
            remaining -= len(chunk)


# ---------------------------------------------------------------------------
# 服务器
# ---------------------------------------------------------------------------


class _ThreadingHTTPServer(http.server.ThreadingHTTPServer):
    """带 daemon 线程的本地 HTTP 服务（SPEC.md §4.6）。"""

    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 32


def _probe_host(host: str) -> str:
    cleaned = (host or "").strip()
    if cleaned in {"", "0.0.0.0", "::", "[::]", "*"}:
        return "127.0.0.1"
    return cleaned


def _port_in_use(host: str, port: int) -> bool:
    """通过 TCP 连接探测端口是否已有服务监听。

    Windows 上 ``SO_REUSEADDR`` 允许重复 bind 已监听端口（实测），因此不能用
    bind 失败来判断占用；这里用 connect 探测，同时避免 TIME_WAIT 造成误判。
    """

    if port <= 0:
        return False
    try:
        with socket.create_connection((_probe_host(host), int(port)), timeout=0.35):
            return True
    except OSError:
        return False


def create_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> http.server.ThreadingHTTPServer:
    """创建并 bind 一个 ``ThreadingHTTPServer``；调用方负责 ``serve_forever()``。

    端口已被占用时抛 ``OSError(errno.EADDRINUSE)``（run.py 据此回退到备用端口）。
    """

    if port and _port_in_use(host, port):
        raise OSError(errno.EADDRINUSE, f"端口 {port} 已被占用")
    server = _ThreadingHTTPServer((host, int(port)), _GuitarTabHandler)
    return server
