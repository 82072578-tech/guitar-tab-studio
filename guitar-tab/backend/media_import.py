"""从聊天文本/剪贴板导入用户有权使用的音频直链（仅标准库）。

合规与安全边界：

* 只接受 http/https 音频直链，下载后交给本地分析引擎；
* **不解析音乐/视频平台分享页**，不调用 yt-dlp、不携带 Cookie/登录态，
  也不绕过登录、反爬/风控、DRM 或版权限制；
* 默认拒绝解析到本机、局域网、链路本地、保留地址等非全局 IP 的链接，
  并在每一次重定向前重新校验，降低 SSRF 风险；
* 单文件上限 64 MB，拒绝 HTML/JSON/XML/文本等非音频响应与伪装网页，
  文件名只保留安全 basename。

导入结果始终写入调用方提供的临时目录。
"""

from __future__ import annotations

import ipaddress
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from backend.audio_io import SUPPORTED_EXTS

MAX_IMPORT_BYTES: int = 64 * 1024 * 1024
IMPORT_POLICY = "direct-audio-only"
PLATFORM_BLOCK_MESSAGE = (
    "出于版权与平台规则，本软件不解析音乐/视频平台分享页。"
    "请使用平台官方导出/下载功能（仅限你有权使用的内容），"
    "或导入本地音频文件 / 你有权使用的音频直链。"
)
_URL_RE = re.compile(r"https?://[A-Za-z0-9\-._~:/?#\[\]@!$&()*+,;=%]+", re.I)
_TRAILING_PUNCT = ".,;:!?)]}>,，。；：！？）】》」』、"
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_INVALID_NAME_RE = re.compile(r'[\\/:*?"<>|]+')
_USER_AGENT = "GuitarTabStudio/1.2 (audio direct-link import; no platform scraping)"
_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_MIME_EXT_BY_TYPE: dict[str, str] = {
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/flac": ".flac",
    "audio/x-flac": ".flac",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/ogg": ".ogg",
    "audio/opus": ".opus",
    "audio/webm": ".webm",
    "audio/aac": ".aac",
    "audio/x-ms-wma": ".wma",
    "audio/aiff": ".aiff",
    "audio/x-aiff": ".aiff",
    "audio/amr": ".amr",
    "audio/3gpp": ".3gp",
    "audio/x-caf": ".caf",
    "video/webm": ".webm",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/x-matroska": ".mkv",
}

# 仅阻止“平台分享页/短链”，不误伤用户自己托管或公有领域/CDN 音频直链。
# 平台 CDN 的公开音频直链若无需登录即可访问，仍按“用户须确认有权使用”处理。
_BLOCKED_PLATFORM_HOSTS: tuple[str, ...] = (
    "youtube.com",
    "youtu.be",
    "bilibili.com",
    "b23.tv",
    "bili2233.cn",
    "music.163.com",
    "163cn.tv",
    "music.qq.com",
    "y.qq.com",
    "i.y.qq.com",
    "c.y.qq.com",
    "c6.y.qq.com",
    "kg.qq.com",
    "kugou.com",
    "kuwo.cn",
    "music.migu.cn",
    "m.migu.cn",
    "douyin.com",
    "iesdouyin.com",
    "tiktok.com",
    "kuaishou.com",
    "v.kuaishou.com",
    "spotify.com",
    "soundcloud.com",
    "music.apple.com",
    "podcasts.apple.com",
    "ximalaya.com",
    "lizhi.fm",
    "qingting.fm",
    "changba.com",
)


class MediaImportError(Exception):
    """链接解析/下载失败，消息为可读中文。"""


def extract_first_url(text: str) -> str:
    """从聊天文本或剪贴板内容中提取第一个 http(s) 链接。"""
    if not isinstance(text, str):
        return ""
    match = _URL_RE.search(text)
    if not match:
        return ""
    return match.group(0).rstrip(_TRAILING_PUNCT)


def _clean_download_name(raw: str, fallback: str = "audio") -> str:
    name = _CONTROL_RE.sub("", str(raw or "")).replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = _INVALID_NAME_RE.sub("_", name).strip(" .")
    if not name:
        name = fallback
    suffix = Path(name).suffix
    stem = name[: -len(suffix)] if suffix else name
    if not stem:
        stem = fallback
    return (stem[:80] + suffix[:20])


def _ext_from_mime(content_type: str | None) -> str:
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    return _MIME_EXT_BY_TYPE.get(mime, "")


def _looks_like_markup(head: bytes) -> bool:
    sample = head[:512].lstrip().lower()
    return sample.startswith((b"<!doctype html", b"<html", b"<script", b"<?xml")) or b"<html" in sample[:200]


def _content_disposition_filename(value: str | None) -> str:
    if not value:
        return ""
    # RFC 5987: filename*=UTF-8''...
    match = re.search(r"filename\*\s*=\s*([^;]+)", value, re.I)
    if match:
        raw = match.group(1).strip().strip('"')
        if "''" in raw:
            charset, encoded = raw.split("''", 1)
            try:
                decoded = urllib.parse.unquote(encoded, encoding=charset or "utf-8", errors="replace")
            except LookupError:
                decoded = urllib.parse.unquote(encoded)
            if decoded:
                return decoded
    match = re.search(r'filename\s*=\s*"([^"]+)"', value, re.I)
    if match:
        return match.group(1)
    match = re.search(r"filename\s*=\s*([^;]+)", value, re.I)
    return match.group(1).strip() if match else ""


def _unique_path(dest_dir: Path, name: str) -> Path:
    candidate = dest_dir / name
    if not candidate.exists():
        return candidate
    suffix = candidate.suffix
    stem = candidate.stem
    for index in range(2, 1000):
        alternative = dest_dir / f"{stem}-{index}{suffix}"
        if not alternative.exists():
            return alternative
    return dest_dir / f"{stem}-{uuid.uuid4().hex[:8]}{suffix}"


def _normalized_host(host: str) -> str:
    value = (host or "").strip().rstrip(".").lower()
    if not value:
        return ""
    try:
        return value.encode("idna").decode("ascii")
    except UnicodeError:
        return value


def _is_blocked_platform_host(host: str) -> bool:
    clean = _normalized_host(host)
    if not clean:
        return False
    return any(clean == blocked or clean.endswith("." + blocked) for blocked in _BLOCKED_PLATFORM_HOSTS)


def is_public_ip(address: str) -> bool:
    """只允许全球可路由单播地址；拒绝回环、私网、链路本地、CGNAT、保留、组播。"""
    try:
        ip = ipaddress.ip_address(str(address).split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT_NETWORK:
        return False
    if (
        ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_private
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return False
    return bool(ip.is_global)


def _validate_url(raw_url: str, allow_private: bool = False) -> str:
    clean = (raw_url or "").strip().strip('<>"\'')
    if not clean:
        raise MediaImportError("请先粘贴音频链接。")
    if any(ch.isspace() for ch in clean):
        raise MediaImportError("链接格式无效：链接不能包含空白字符。")
    if _CONTROL_RE.search(clean):
        raise MediaImportError("链接格式无效：链接不能包含控制字符。")
    if "\\" in clean:
        raise MediaImportError("链接格式无效：链接不能包含反斜杠。")
    try:
        parsed = urllib.parse.urlsplit(clean)
        host = parsed.hostname or ""
        port = parsed.port
    except ValueError:
        raise MediaImportError("链接格式无效。") from None
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.netloc or not host:
        raise MediaImportError("仅支持 http/https 开头的音频链接。")
    if parsed.username is not None or parsed.password is not None:
        raise MediaImportError("链接不能包含用户名或密码等登录凭据。")
    if _is_blocked_platform_host(host):
        raise MediaImportError(PLATFORM_BLOCK_MESSAGE)
    if not allow_private:
        effective_port = port if port is not None else (443 if scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, effective_port, type=socket.SOCK_STREAM)
        except socket.gaierror:
            raise MediaImportError(f"下载失败：无法解析服务器域名（{host}）") from None
        addresses = sorted({str(info[4][0]) for info in infos})
        if not addresses:
            raise MediaImportError(f"下载失败：无法解析服务器域名（{host}）")
        for address in addresses:
            if not is_public_ip(address):
                raise MediaImportError("仅支持公网音频直链：不允许访问本机、局域网或保留地址。")
    return clean


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """每次重定向前重新校验目标地址（平台页/登录凭据/内网主机）。"""

    max_redirections = 5

    def __init__(self, allow_private: bool = False) -> None:
        self.allow_private = allow_private

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        checked = _validate_url(resolved, allow_private=self.allow_private)
        return super().redirect_request(req, fp, code, msg, headers, checked)


def _download_direct(
    url: str,
    dest_dir: Path,
    filename: str | None,
    max_bytes: int,
    timeout: float,
    allow_private: bool = False,
) -> dict:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "audio/*,application/ogg;q=0.9,video/*;q=0.5,application/octet-stream;q=0.4,*/*;q=0.1",
        },
    )
    opener = urllib.request.build_opener(_SafeRedirectHandler(allow_private=allow_private))
    try:
        response = opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise MediaImportError(f"下载失败：服务器返回 HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        raise MediaImportError(f"下载失败：无法连接服务器（{exc.reason}）") from None
    except (OSError, ValueError) as exc:
        raise MediaImportError(f"下载失败：链接无效或网络不可用（{exc}）") from None
    with response:
        content_type = response.headers.get("Content-Type")
        mime = (content_type or "").split(";", 1)[0].strip().lower()
        if mime.startswith("text/") or any(
            token in mime for token in ("html", "json", "xml", "javascript")
        ):
            raise MediaImportError(
                "该链接返回的是网页/文本而不是音频文件。仅支持可直接下载的音频直链；"
                "出于版权与平台规则，本软件不解析音乐平台分享页。请导入本地音频或使用官方导出功能。"
            )
        try:
            content_length = int(response.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            content_length = 0
        if content_length > max_bytes:
            raise MediaImportError("音频文件超过 64 MB 上限，请先裁剪或压缩后重试。")
        raw_name = (
            (filename or "").strip()
            or _content_disposition_filename(response.headers.get("Content-Disposition"))
            or Path(urllib.parse.urlsplit(response.geturl() or url).path).name
            or "audio"
        )
        cleaned = _clean_download_name(raw_name)
        suffix = Path(cleaned).suffix.lower()
        if suffix not in SUPPORTED_EXTS:
            mime_ext = _ext_from_mime(content_type)
            if not mime_ext:
                raise MediaImportError(
                    f"无法识别下载的音频格式（{mime or '未知类型'}）。仅支持可直接下载的音频直链，"
                    "请确认链接指向公开音频文件且你有权使用。"
                )
            cleaned = _clean_download_name(Path(cleaned).stem + mime_ext)
        final_path = _unique_path(dest_dir, cleaned)
        temp_path = dest_dir / f".gts-download-{uuid.uuid4().hex[:10]}.part"
        received = 0
        first_chunk = b""
        try:
            with temp_path.open("wb") as handle:
                while True:
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    if not first_chunk:
                        first_chunk = chunk[:512]
                        if _looks_like_markup(first_chunk):
                            raise MediaImportError(
                                "该链接返回的是网页而不是音频文件，无法作为音频导入。"
                                "仅支持可直接下载的音频直链，不解析平台分享页。"
                            )
                    received += len(chunk)
                    if received > max_bytes:
                        raise MediaImportError("音频文件超过 64 MB 上限，请先裁剪或压缩后重试。")
                    handle.write(chunk)
            if received <= 0:
                raise MediaImportError("下载内容为空。")
            temp_path.replace(final_path)
        except MediaImportError:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        except OSError as exc:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise MediaImportError(f"保存下载文件失败：{exc}") from None
    return {
        "path": str(final_path),
        "filename": final_path.name,
        "size_bytes": received,
        "content_type": mime or "application/octet-stream",
        "source_url": url,
        "import_policy": IMPORT_POLICY,
    }


def import_media_url(
    url: str,
    dest_dir: str,
    filename: str | None = None,
    max_bytes: int = MAX_IMPORT_BYTES,
    timeout: float = 30.0,
    allow_private: bool = False,
) -> dict:
    """下载公开音频直链到 ``dest_dir`` 并返回导入信息。

    只支持 http/https 音频直链，不解析平台分享页。返回字典包含 ``path``、
    ``filename``、``size_bytes``、``content_type``、``source_url``、
    ``import_policy``。失败抛 :class:`MediaImportError`。
    ``allow_private`` 仅供受控测试使用，生产调用必须保持默认 ``False``。
    """
    clean_url = _validate_url(url, allow_private=allow_private)
    if not str(dest_dir or "").strip():
        raise MediaImportError("缺少临时下载目录。")
    dest = Path(dest_dir).expanduser()
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise MediaImportError(f"无法创建下载目录：{exc}") from None
    return _download_direct(clean_url, dest, filename, max_bytes, timeout, allow_private=allow_private)
