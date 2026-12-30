"""从链接/聊天文本导入音频（仅标准库；可选 yt-dlp 处理平台分享页）。

支持两条路径：

* 直链下载：音频/视频直链、聊天软件里的语音消息直链（不超过 64 MB）；
* yt-dlp：当链接是音乐平台/视频平台的分享页，或直链没有受支持的扩展名时，
  检测本机 ``yt-dlp``（也可通过 ``GUITARTAB_YTDLP`` 指定）。检测到 ffmpeg 时
  会优先抽取为 WAV，否则保留原始最佳音频流。

导入结果始终写入调用方提供的临时目录，文件名只保留安全 basename。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from backend.audio_io import SUPPORTED_EXTS, ffmpeg_path

MAX_IMPORT_BYTES: int = 64 * 1024 * 1024
_URL_RE = re.compile(r"https?://[A-Za-z0-9\-._~:/?#\[\]@!$&()*+,;=%]+", re.I)
_TRAILING_PUNCT = ".,;:!?)]}>,，。；：！？）】》」』、"
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_INVALID_NAME_RE = re.compile(r'[\\/:*?"<>|]+')
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) GuitarTabStudio/1.1 Safari/537.36"
)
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


def find_ytdlp() -> str | None:
    """查找 yt-dlp：环境变量 GUITARTAB_YTDLP / YT_DLP、项目 tools/、PATH。"""
    names = ("yt-dlp.exe", "yt-dlp") if os.name == "nt" else ("yt-dlp", "yt-dlp.exe")
    candidates: list[str] = []
    for variable in ("GUITARTAB_YTDLP", "YT_DLP"):
        value = (os.environ.get(variable) or "").strip().strip('"')
        if not value:
            continue
        path = Path(value).expanduser()
        candidates.append(str(path))
        if path.is_dir():
            candidates.extend(str(path / name) for name in names)
            candidates.extend(str(path / "bin" / name) for name in names)
        which = shutil.which(value)
        if which:
            candidates.append(which)
    project_root = Path(__file__).resolve().parents[1]
    for name in names:
        candidates.extend(
            [
                str(project_root / "tools" / name),
                str(project_root / "tools" / "yt-dlp" / name),
                str(project_root / "tools" / "yt-dlp" / "bin" / name),
            ]
        )
    for name in names:
        found = shutil.which(name)
        if found:
            candidates.append(found)
    for candidate in candidates:
        try:
            if candidate and Path(candidate).expanduser().is_file():
                return str(Path(candidate).expanduser().resolve())
        except OSError:
            continue
    return None


def _download_direct(
    url: str,
    dest_dir: Path,
    filename: str | None,
    max_bytes: int,
    timeout: float,
) -> dict:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": _USER_AGENT, "Accept": "audio/*,video/*,*/*;q=0.8"},
    )
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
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
                "该链接返回的是网页/文本而不是音频文件。音乐平台或聊天分享页请安装 yt-dlp，或复制音频直链。"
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
                    f"无法识别下载的音频格式（{mime or '未知类型'}），请使用直链或安装 yt-dlp。"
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
        "used_ytdlp": False,
    }


def _import_with_ytdlp(
    url: str,
    dest_dir: Path,
    ytdlp: str,
    filename: str | None,
    max_bytes: int,
    timeout: float = 180.0,
) -> dict:
    prefix = f"gts-ytdlp-{uuid.uuid4().hex[:8]}"
    template = str(dest_dir / f"{prefix}.%(ext)s")
    command = [
        ytdlp,
        "--no-playlist",
        "--no-warnings",
        "--no-progress",
        "--max-filesize",
        str(max_bytes),
        "-o",
        template,
    ]
    ffmpeg = ffmpeg_path()
    if ffmpeg:
        command.extend(
            [
                "-x",
                "--audio-format",
                "wav",
                "--audio-quality",
                "0",
                "--ffmpeg-location",
                str(Path(ffmpeg).parent),
            ]
        )
    else:
        command.extend(["-f", "bestaudio[ext=m4a]/bestaudio/best"])
    command.extend(["--print", "after_move:%(title)s\t%(filepath)s", url])
    try:
        completed = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise MediaImportError("yt-dlp 下载超时，请检查网络或稍后重试。") from None
    except OSError as exc:
        raise MediaImportError(f"无法启动 yt-dlp：{exc}") from None
    stdout = (completed.stdout or b"").decode("utf-8", errors="replace")
    stderr = (completed.stderr or b"").decode("utf-8", errors="replace")
    found_path: Path | None = None
    title = ""
    for line in reversed([item.strip() for item in stdout.splitlines() if item.strip()]):
        candidate_text = line
        if "\t" in line:
            maybe_title, maybe_path = line.rsplit("\t", 1)
            title = maybe_title.strip()
            candidate_text = maybe_path.strip()
        candidate = Path(candidate_text)
        try:
            if candidate.is_file():
                found_path = candidate
                break
        except OSError:
            continue
    if completed.returncode != 0 and found_path is None:
        tail = _CONTROL_RE.sub(" ", stderr.strip())
        tail = tail[-300:] if tail else "未知错误"
        raise MediaImportError(f"yt-dlp 解析失败：{tail}")
    if found_path is None:
        matches = [p for p in dest_dir.glob(f"{prefix}.*") if p.is_file()]
        if matches:
            found_path = max(matches, key=lambda p: p.stat().st_size)
    if found_path is None:
        tail = _CONTROL_RE.sub(" ", stderr.strip())[-300:]
        raise MediaImportError(f"yt-dlp 没有生成音频文件：{tail or '未知原因'}")
    try:
        size = found_path.stat().st_size
    except OSError:
        size = 0
    if size <= 0 or size > max_bytes:
        try:
            found_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise MediaImportError("下载结果为空或超过 64 MB 上限。")
    suffix = found_path.suffix.lower()
    if suffix not in SUPPORTED_EXTS:
        try:
            found_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise MediaImportError("yt-dlp 下载的格式暂不支持，请安装 ffmpeg 后再试。")
    base_name = ""
    if filename and str(filename).strip():
        base_name = _clean_download_name(filename)
    elif title and title.lower() != "na":
        base_name = _clean_download_name(title + suffix)
    else:
        base_name = _clean_download_name(f"imported-audio{suffix}")
    if Path(base_name).suffix.lower() != suffix:
        base_name = _clean_download_name(Path(base_name).stem + suffix)
    final_path = _unique_path(dest_dir, base_name)
    try:
        found_path.replace(final_path)
    except OSError:
        final_path = found_path
    for leftover in dest_dir.glob(f"{prefix}.*"):
        if leftover != final_path:
            try:
                leftover.unlink(missing_ok=True)
            except OSError:
                pass
    return {
        "path": str(final_path),
        "filename": final_path.name,
        "size_bytes": size,
        "content_type": "",
        "source_url": url,
        "used_ytdlp": True,
    }


def import_media_url(
    url: str,
    dest_dir: str,
    filename: str | None = None,
    max_bytes: int = MAX_IMPORT_BYTES,
    timeout: float = 30.0,
    allow_ytdlp: bool = True,
) -> dict:
    """下载链接中的音频到 ``dest_dir`` 并返回导入信息。

    返回字典包含 ``path``、``filename``、``size_bytes``、``content_type``、
    ``source_url``、``used_ytdlp``。失败抛 :class:`MediaImportError`。
    """
    clean_url = (url or "").strip().strip('<>"\'')
    if not clean_url:
        raise MediaImportError("请先粘贴音频链接。")
    parsed = urllib.parse.urlsplit(clean_url)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise MediaImportError("仅支持 http/https 开头的音频链接。")
    if not str(dest_dir or "").strip():
        raise MediaImportError("缺少临时下载目录。")
    dest = Path(dest_dir).expanduser()
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise MediaImportError(f"无法创建下载目录：{exc}") from None
    url_suffix = Path(urllib.parse.urlsplit(clean_url).path).suffix.lower()
    ytdlp = find_ytdlp() if allow_ytdlp else None

    ytdlp_error: MediaImportError | None = None
    if ytdlp and url_suffix not in SUPPORTED_EXTS:
        try:
            return _import_with_ytdlp(clean_url, dest, ytdlp, filename, max_bytes)
        except MediaImportError as exc:
            # 无扩展名的 CDN 直链仍可能直接返回音频，先记住 yt-dlp 的提示再试直链。
            ytdlp_error = exc
    try:
        return _download_direct(clean_url, dest, filename, max_bytes, timeout)
    except MediaImportError as direct_error:
        if ytdlp and allow_ytdlp:
            try:
                return _import_with_ytdlp(clean_url, dest, ytdlp, filename, max_bytes)
            except MediaImportError as ytdlp_exc:
                raise ytdlp_error or ytdlp_exc
        raise ytdlp_error or direct_error
