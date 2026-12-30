"""音频 I/O：ffmpeg 解码、单声道/重采样、时长探测。

契约见 SPEC.md §4.1：
- 统一分析采样率 ``SR = 22050``；
- ``load_audio`` 返回 ``(np.float64 一维波形, 采样率)``，幅值已归一化到 [-1, 1]；
- ``decode_to_wav`` 一律使用**参数列表**调用 ffmpeg（绝不拼接 shell 字符串）；
- 所有解码失败都抛 :class:`AudioDecodeError`，消息为可读中文（含 ffmpeg stderr 尾部）。

本模块只依赖标准库与 numpy，导入时无副作用（不写文件、不启动进程）。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import wave
from pathlib import Path

import numpy as np

from backend.constants import SR

#: 常见本地音频，以及手机录音、语音消息、聊天软件/音乐平台常见容器。
#: 具体能否解码取决于系统或项目自带的 ffmpeg；WAV 始终由标准库直接读取。
SUPPORTED_EXTS: tuple[str, ...] = (
    ".wav",
    ".mp3",
    ".flac",
    ".m4a",
    ".ogg",
    ".webm",
    ".m4b",
    ".oga",
    ".opus",
    ".aac",
    ".wma",
    ".aiff",
    ".aif",
    ".amr",
    ".3gp",
    ".mp4",
    ".mkv",
    ".mov",
    ".mp2",
    ".mpga",
    ".caf",
)

#: 扩展名 → MIME。用于静态资源、下载响应和浏览器端提示。
AUDIO_MIME_BY_EXT: dict[str, str] = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".m4b": "audio/mp4",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".webm": "audio/webm",
    ".aac": "audio/aac",
    ".wma": "audio/x-ms-wma",
    ".aiff": "audio/aiff",
    ".aif": "audio/aiff",
    ".amr": "audio/amr",
    ".3gp": "audio/3gpp",
    ".mp4": "audio/mp4",
    ".mkv": "audio/x-matroska",
    ".mov": "video/quicktime",
    ".mp2": "audio/mpeg",
    ".mpga": "audio/mpeg",
    ".caf": "audio/x-caf",
}
MAX_DURATION_S: float = 600.0

#: 解码出的最短有效音频（秒）：低于该值视为空/损坏音频。
_MIN_DURATION_S: float = 0.05
#: ffmpeg 单次解码超时（秒）。600 s 音频的离线解码远小于该值。
_FFMPEG_TIMEOUT_S: float = 300.0
#: 错误消息中保留的 ffmpeg stderr 尾部字符数（SPEC §4.1 要求 ≤ 400）。
_STDERR_TAIL: int = 400


class AudioDecodeError(Exception):
    """音频读取/解码失败（文件缺失、格式损坏、ffmpeg 不可用等）。"""


# ---------------------------------------------------------------------------
# ffmpeg 定位与调用
# ---------------------------------------------------------------------------

def _env_ffmpeg_candidates() -> list[str]:
    """读取 GUITARTAB_FFMPEG / FFMPEG（可指向可执行文件、目录或命令名）。"""
    candidates: list[str] = []
    names = _tool_names("ffmpeg")
    for variable in ("GUITARTAB_FFMPEG", "FFMPEG"):
        value = (os.environ.get(variable) or "").strip().strip('"')
        if not value:
            continue
        path = Path(value).expanduser()
        candidates.append(str(path))
        if path.is_dir():
            for exe in names:
                candidates.append(str(path / exe))
                candidates.append(str(path / "bin" / exe))
        which = shutil.which(value)
        if which:
            candidates.append(which)
    return candidates


def _candidate_ffmpeg_paths() -> list[str]:
    """按可移植顺序给出 ffmpeg 候选路径（不写死任何用户目录）。"""
    candidates: list[str] = _env_ffmpeg_candidates()

    # 1) 随项目携带的便携版（解压后即可用）。
    project_root = Path(__file__).resolve().parents[1]
    for name in _tool_names("ffmpeg"):
        for relative in (
            f"tools/ffmpeg/bin/{name}",
            f"tools/ffmpeg/{name}",
            f"tools/{name}",
        ):
            candidates.append(str(project_root / relative))

    # 2) PATH。
    found = shutil.which("ffmpeg")
    if found:
        candidates.append(found)

    # 3) 常见 Windows 安装位置（winget / scoop / choco / 官方 zip）。
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        base = Path(local_appdata)
        candidates.extend(
            [
                str(base / "Python" / "bin" / "ffmpeg.exe"),
                str(base / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe"),
                str(base / "Programs" / "ffmpeg" / "bin" / "ffmpeg.exe"),
            ]
        )
        try:
            for match in (base / "Microsoft" / "WinGet" / "Packages").glob(
                "Gyan.FFmpeg*/**/bin/ffmpeg.exe"
            ):
                candidates.append(str(match))
        except OSError:
            pass

    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(variable)
        if base:
            candidates.append(str(Path(base) / "ffmpeg" / "bin" / "ffmpeg.exe"))

    program_data = os.environ.get("ProgramData")
    if program_data:
        candidates.append(str(Path(program_data) / "chocolatey" / "bin" / "ffmpeg.exe"))
    user_profile = os.environ.get("USERPROFILE")
    if user_profile:
        candidates.append(str(Path(user_profile) / "scoop" / "shims" / "ffmpeg.exe"))

    if os.name == "nt":
        candidates.append(r"C:\ffmpeg\bin\ffmpeg.exe")
    else:
        home = Path.home()
        candidates.extend(
            [
                str(home / ".local" / "bin" / "ffmpeg"),
                str(home / "bin" / "ffmpeg"),
                "/opt/homebrew/bin/ffmpeg",
                "/usr/local/bin/ffmpeg",
                "/opt/local/bin/ffmpeg",
                "/usr/bin/ffmpeg",
                "/snap/bin/ffmpeg",
            ]
        )
    return candidates


def ffmpeg_path() -> str | None:
    """返回 ffmpeg 可执行文件绝对路径；找不到返回 ``None``。"""
    seen: set[str] = set()
    for candidate in _candidate_ffmpeg_paths():
        if not candidate:
            continue
        path = Path(candidate).expanduser()
        try:
            resolved = str(path.resolve())
        except OSError:
            resolved = str(path)
        if resolved in seen:
            continue
        seen.add(resolved)
        if path.is_file():
            return resolved
    return None


def _tool_names(name: str) -> tuple[str, str]:
    """返回当前平台优先的可执行文件名与备用 Windows 文件名。"""
    return (f"{name}.exe", name) if os.name == "nt" else (name, f"{name}.exe")


def _env_tool_candidates(variables: tuple[str, ...], name: str) -> list[str]:
    candidates: list[str] = []
    names = _tool_names(name)
    for variable in variables:
        value = (os.environ.get(variable) or "").strip().strip('"')
        if not value:
            continue
        path = Path(value).expanduser()
        candidates.append(str(path))
        if path.is_dir():
            for exe in names:
                candidates.append(str(path / exe))
                candidates.append(str(path / "bin" / exe))
        which = shutil.which(value)
        if which:
            candidates.append(which)
    return candidates


def _candidate_ffprobe_paths() -> list[str]:
    """ffprobe 候选路径：优先与已定位的 ffmpeg 同目录，再查环境变量与常见安装位置。"""
    candidates: list[str] = []
    ffmpeg = ffmpeg_path()
    if ffmpeg:
        base = Path(ffmpeg).parent
        for name in _tool_names("ffprobe"):
            candidates.append(str(base / name))
    candidates.extend(_env_tool_candidates(("GUITARTAB_FFPROBE", "FFPROBE"), "ffprobe"))
    project_root = Path(__file__).resolve().parents[1]
    for name in _tool_names("ffprobe"):
        candidates.extend(
            [
                str(project_root / "tools" / "ffmpeg" / "bin" / name),
                str(project_root / "tools" / "ffmpeg" / name),
                str(project_root / "tools" / name),
            ]
        )
    found = shutil.which("ffprobe")
    if found:
        candidates.append(found)
    if os.name == "nt":
        local_appdata = os.environ.get("LOCALAPPDATA")
        if local_appdata:
            base = Path(local_appdata)
            candidates.extend(
                [
                    str(base / "Microsoft" / "WinGet" / "Links" / "ffprobe.exe"),
                    str(base / "Programs" / "ffmpeg" / "bin" / "ffprobe.exe"),
                ]
            )
            try:
                for match in (base / "Microsoft" / "WinGet" / "Packages").glob(
                    "Gyan.FFmpeg*/**/bin/ffprobe.exe"
                ):
                    candidates.append(str(match))
            except OSError:
                pass
        for variable in ("ProgramFiles", "ProgramFiles(x86)"):
            base = os.environ.get(variable)
            if base:
                candidates.append(str(Path(base) / "ffmpeg" / "bin" / "ffprobe.exe"))
        program_data = os.environ.get("ProgramData")
        if program_data:
            candidates.append(str(Path(program_data) / "chocolatey" / "bin" / "ffprobe.exe"))
        user_profile = os.environ.get("USERPROFILE")
        if user_profile:
            candidates.append(str(Path(user_profile) / "scoop" / "shims" / "ffprobe.exe"))
        candidates.append(r"C:\ffmpeg\bin\ffprobe.exe")
    else:
        home = Path.home()
        candidates.extend(
            [
                str(home / ".local" / "bin" / "ffprobe"),
                str(home / "bin" / "ffprobe"),
                "/opt/homebrew/bin/ffprobe",
                "/usr/local/bin/ffprobe",
                "/opt/local/bin/ffprobe",
                "/usr/bin/ffprobe",
                "/snap/bin/ffprobe",
            ]
        )
    return candidates


def ffprobe_path() -> str | None:
    """返回 ffprobe 可执行文件绝对路径；找不到返回 ``None``。"""
    seen: set[str] = set()
    for candidate in _candidate_ffprobe_paths():
        if not candidate:
            continue
        path = Path(candidate).expanduser()
        try:
            resolved = str(path.resolve())
        except OSError:
            resolved = str(path)
        if resolved in seen:
            continue
        seen.add(resolved)
        if path.is_file():
            return resolved
    return None


def supported_extensions_label() -> str:
    """供界面与错误消息显示的扩展名列表（省略前导点）。"""
    return " / ".join(ext.lstrip(".") for ext in SUPPORTED_EXTS)


def mime_type_for_ext(ext_or_name: str) -> str:
    """按扩展名或文件名返回音频 MIME；未知类型回退为 ``application/octet-stream``。"""
    suffix = Path(str(ext_or_name or "")).suffix.lower()
    if not suffix and str(ext_or_name).startswith("."):
        suffix = str(ext_or_name).lower()
    return AUDIO_MIME_BY_EXT.get(suffix, "application/octet-stream")


def _tail(text: str, limit: int = _STDERR_TAIL) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return "…" + text[-limit:]


def _decode_stderr(raw: bytes | str | None) -> str:
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return raw


def _run_ffmpeg(args: list[str]) -> subprocess.CompletedProcess:
    """用参数列表运行 ffmpeg（``shell=False`` 为硬性要求）。"""
    return subprocess.run(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=_FFMPEG_TIMEOUT_S,
        check=False,
    )


def _validate_sample_rate(sample_rate: int) -> int:
    if isinstance(sample_rate, bool) or not isinstance(sample_rate, (int, np.integer)):
        raise ValueError("sample_rate 必须是整数")
    sample_rate = int(sample_rate)
    if not 1000 <= sample_rate <= 384000:
        raise ValueError("sample_rate 必须在 1000–384000 Hz 之间")
    return sample_rate


def decode_to_wav(src_path: str, dst_dir: str, sample_rate: int = SR) -> str:
    """用 ffmpeg 把任意常见音频解码成 16-bit PCM / 单声道 / ``sample_rate`` 的 WAV。

    返回解码后 WAV 的**绝对路径**。失败抛 :class:`AudioDecodeError`，
    消息包含 ffmpeg stderr 尾部（≤ 400 字符）。调用方负责删除输出文件。
    """
    sample_rate = _validate_sample_rate(sample_rate)

    src = Path(src_path).expanduser()
    if not str(dst_dir or "").strip():
        raise ValueError("dst_dir 不能为空")
    dst_root = Path(dst_dir).expanduser()
    try:
        dst_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(f"无法创建输出目录：{dst_root}（{exc}）") from exc
    if not src.is_file():
        raise AudioDecodeError(f"音频文件不存在或不是普通文件：{src}")

    ffmpeg = ffmpeg_path()
    if ffmpeg is None:
        raise AudioDecodeError(
            "未找到 ffmpeg：请安装 ffmpeg 并加入 PATH，或设置环境变量 GUITARTAB_FFMPEG / FFMPEG 指向 ffmpeg.exe。"
            "（仅 .wav 可用标准库读取，其他格式必须依赖 ffmpeg）"
        )

    dst = (dst_root / f"guitartab_decode_{uuid.uuid4().hex[:12]}.wav").resolve()
    args = [
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(src.resolve()),
        "-vn",
        "-ar",
        str(sample_rate),
        "-ac",
        "1",
        "-sample_fmt",
        "s16",
        str(dst),
    ]

    try:
        completed = _run_ffmpeg(args)
    except subprocess.TimeoutExpired as exc:
        _safe_unlink(dst)
        raise AudioDecodeError(
            f"ffmpeg 解码超时（>{int(_FFMPEG_TIMEOUT_S)} 秒）：{src.name}"
        ) from exc
    except OSError as exc:  # ffmpeg 文件消失 / 无执行权限
        _safe_unlink(dst)
        raise AudioDecodeError(f"无法启动 ffmpeg（{ffmpeg}）：{exc}") from exc

    if completed.returncode != 0:
        stderr = _decode_stderr(completed.stderr)
        _safe_unlink(dst)
        raise AudioDecodeError(
            f"ffmpeg 解码失败（退出码 {completed.returncode}）：{src.name}；"
            f"细节：{_tail(stderr) or '（无 stderr 输出）'}"
        )

    if not dst.is_file() or dst.stat().st_size <= 44:  # 44 = 空 WAV 头长度
        stderr = _decode_stderr(completed.stderr)
        _safe_unlink(dst)
        raise AudioDecodeError(
            f"ffmpeg 未生成有效 WAV：{src.name}；"
            f"细节：{_tail(stderr) or '（输出文件为空）'}"
        )
    return str(dst)


def _safe_unlink(path: str | Path) -> None:
    try:
        Path(path).unlink()
    except OSError:
        pass


# ---------------------------------------------------------------------------
# WAV 读取（标准库 wave，零第三方依赖）
# ---------------------------------------------------------------------------

def _pcm_bytes_to_float(raw: bytes, sample_width: int) -> np.ndarray:
    """把交错 PCM 字节转换为 float64（尚未混单/重采样）。"""
    if sample_width == 1:  # 8-bit WAV 是无符号偏移量
        data = np.frombuffer(raw, dtype=np.uint8).astype(np.float64)
        return (data - 128.0) / 128.0
    if sample_width == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float64)
        return data / 32768.0
    if sample_width == 3:
        b = np.frombuffer(raw, dtype=np.uint8)
        b = b[: (b.size // 3) * 3].reshape(-1, 3).astype(np.int32)
        value = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        value = np.where(value >= (1 << 23), value - (1 << 24), value)
        return value.astype(np.float64) / 8388608.0
    if sample_width == 4:
        data = np.frombuffer(raw, dtype="<i4").astype(np.float64)
        return data / 2147483648.0
    raise AudioDecodeError(f"不支持的 WAV 采样位宽：{sample_width * 8} bit")


def _resample_linear(x: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """线性插值重采样；降采样时先做等宽滑动平均抑制混叠（numpy 主路径）。"""
    if src_sr == dst_sr or x.size == 0:
        return x.astype(np.float64, copy=False)
    ratio = float(src_sr) / float(dst_sr)
    if ratio > 1.05:
        # 简单抗混叠：宽度 = 降采样倍数的矩形窗（对 44.1k→22.05k 即两采样平均）
        width = max(1, int(round(ratio)))
        if width > 1 and x.size >= width:
            kernel = np.ones(width, dtype=np.float64) / width
            x = np.convolve(x, kernel, mode="same")
    n_out = max(1, int(round(x.size / ratio)))
    positions = np.arange(n_out, dtype=np.float64) * ratio
    i0 = np.clip(np.floor(positions).astype(np.int64), 0, x.size - 1)
    i1 = np.minimum(i0 + 1, x.size - 1)
    frac = positions - np.floor(positions)
    return np.asarray(x[i0] * (1.0 - frac) + x[i1] * frac, dtype=np.float64)


def _try_read_wav(path: str | Path, target_sr: int) -> np.ndarray | None:
    """尝试用标准库读取 WAV；不支持的编码返回 ``None``（调用方回退 ffmpeg）。"""
    try:
        with wave.open(str(path), "rb") as wf:
            if wf.getcomptype() != "NONE":
                return None
            nchannels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
            if nchannels < 1 or sampwidth not in (1, 2, 3, 4) or framerate <= 0:
                return None
            raw = wf.readframes(nframes)
    except (wave.Error, EOFError, OSError, ValueError):
        return None

    if not raw:
        return np.zeros(0, dtype=np.float64)
    samples = _pcm_bytes_to_float(raw, sampwidth)
    if nchannels > 1:
        usable = (samples.size // nchannels) * nchannels
        samples = samples[:usable].reshape(-1, nchannels).mean(axis=1)
    samples = _resample_linear(samples, int(framerate), target_sr)
    return np.asarray(samples, dtype=np.float64)


def _decode_and_read(src: str, sample_rate: int) -> np.ndarray:
    """解码到临时目录再读取；临时目录在成功/失败路径都由 ``TemporaryDirectory`` 清理。"""
    with tempfile.TemporaryDirectory(prefix="guitartab-audio-") as tmp_dir:
        wav_path = decode_to_wav(src, tmp_dir, sample_rate)
        samples = _try_read_wav(wav_path, sample_rate)
    if samples is None:
        raise AudioDecodeError(f"解码输出无法读取（WAV 格式异常）：{Path(src).name}")
    return samples


# ---------------------------------------------------------------------------
# 公共 API
# ---------------------------------------------------------------------------

def load_audio(path: str, sample_rate: int = SR) -> tuple[np.ndarray, int]:
    """读取音频为 ``(float64 一维波形, sample_rate)``。

    - ``.wav`` 优先标准库 ``wave``（支持 8/16/24/32-bit PCM）；读取失败回退 ffmpeg；
    - 其他格式经 ffmpeg 解码到临时目录的 16-bit PCM WAV 再读取；
    - 多声道取均值混为单声道；采样率不等于 ``sample_rate`` 时重采样；
    - 幅值归一化到 [-1, 1]（int16 ÷ 32768.0，与 SPEC §4.1 一致）；
    - 文件缺失 / 格式非法 / 空音频 / 短于 0.05 s / 超过 ``MAX_DURATION_S`` 抛 ``AudioDecodeError``。
    """
    sample_rate = _validate_sample_rate(sample_rate)
    src = Path(path).expanduser()
    if not src.exists():
        raise AudioDecodeError(f"音频文件不存在：{src}")
    if not src.is_file():
        raise AudioDecodeError(f"不是普通文件：{src}")
    if src.stat().st_size == 0:
        raise AudioDecodeError(f"音频文件为空：{src}")

    ext = src.suffix.lower()
    if ext not in SUPPORTED_EXTS:
        raise AudioDecodeError(
            f"不支持的音频格式：{ext or '（无扩展名）'}；"
            f"支持 {', '.join(SUPPORTED_EXTS)}"
        )

    samples: np.ndarray | None = None
    if ext == ".wav":
        samples = _try_read_wav(src, sample_rate)
    if samples is None:
        samples = _decode_and_read(str(src), sample_rate)

    samples = np.asarray(samples, dtype=np.float64).reshape(-1)
    if not np.all(np.isfinite(samples)):
        samples = np.nan_to_num(samples, nan=0.0, posinf=0.0, neginf=0.0)
    np.clip(samples, -1.0, 1.0, out=samples)

    duration = samples.size / float(sample_rate)
    if samples.size == 0 or duration < _MIN_DURATION_S:
        raise AudioDecodeError(
            f"音频为空或过短（{duration:.3f} s < {_MIN_DURATION_S:.2f} s），无法分析：{src.name}"
        )
    if duration > MAX_DURATION_S + 1e-6:
        raise AudioDecodeError(
            f"音频过长（{duration:.1f} s > {MAX_DURATION_S:.0f} s 上限），请先裁剪：{src.name}"
        )
    return samples, sample_rate


def _wav_duration_from_header(path: str | Path) -> float | None:
    try:
        with wave.open(str(path), "rb") as wf:
            framerate = wf.getframerate()
            nframes = wf.getnframes()
    except (wave.Error, EOFError, OSError, ValueError):
        return None
    if framerate <= 0:
        return None
    return float(nframes) / float(framerate)


def probe_duration(path: str) -> float:
    """返回音频时长（秒）；WAV 读文件头，其他格式经 ffmpeg 解码后按帧数计算。"""
    src = Path(path).expanduser()
    if not src.exists():
        raise AudioDecodeError(f"音频文件不存在：{src}")
    if not src.is_file():
        raise AudioDecodeError(f"不是普通文件：{src}")

    duration = _wav_duration_from_header(src)
    if duration is not None:
        return duration

    if ffmpeg_path() is None:
        raise AudioDecodeError(
            "未找到 ffmpeg，无法探测非 WAV 音频时长；请安装 ffmpeg 或设置环境变量 GUITARTAB_FFMPEG / FFMPEG。"
        )
    with tempfile.TemporaryDirectory(prefix="guitartab-probe-") as tmp_dir:
        wav_path = decode_to_wav(str(src), tmp_dir, SR)
        duration = _wav_duration_from_header(wav_path)
    if duration is None:
        raise AudioDecodeError(f"无法读取解码后的 WAV 头：{src.name}")
    return float(duration)


# ---------------------------------------------------------------------------
# 音频信息探测（不完整解码整段音频，尽量只读文件头/元数据）
# ---------------------------------------------------------------------------

_FORMAT_LABELS: dict[str, str] = {
    ".wav": "WAV",
    ".mp3": "MP3",
    ".flac": "FLAC",
    ".m4a": "M4A",
    ".m4b": "M4B",
    ".ogg": "OGG",
    ".oga": "OGG",
    ".opus": "Opus",
    ".webm": "WebM",
    ".aac": "AAC",
    ".wma": "WMA",
    ".aiff": "AIFF",
    ".aif": "AIFF",
    ".amr": "AMR",
    ".3gp": "3GP",
    ".mp4": "MP4",
    ".mkv": "MKV",
    ".mov": "MOV",
    ".mp2": "MP2",
    ".mpga": "MPEG Audio",
    ".caf": "CAF",
}
_PROBE_TAG_KEYS = {
    "title": "title",
    "artist": "artist",
    "album": "album",
    "album_artist": "album_artist",
    "date": "date",
    "year": "date",
    "genre": "genre",
    "comment": "comment",
    "track": "track",
    "encoder": "encoder",
}
_PROBE_TIMEOUT_S = 20.0


def _to_float(value: object) -> float | None:
    try:
        if value is None or isinstance(value, bool):
            return None
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) and number >= 0 else None


def _to_int(value: object) -> int | None:
    number = _to_float(value)
    return int(number) if number is not None else None


def _clean_probe_text(value: object, limit: int = 200) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit] if text else None


def _extract_probe_tags(payload: dict) -> dict[str, str]:
    result: dict[str, str] = {}
    container = (payload.get("format") or {}).get("tags") or {}
    if isinstance(container, dict):
        for raw_key, raw_value in container.items():
            key = _PROBE_TAG_KEYS.get(str(raw_key).strip().lower())
            if key and key not in result:
                cleaned = _clean_probe_text(raw_value)
                if cleaned:
                    result[key] = cleaned
    return result


def _run_metadata_command(args: list[str], timeout: float = _PROBE_TIMEOUT_S) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )


def _probe_with_ffprobe(src: Path, ffprobe: str) -> dict | None:
    try:
        completed = _run_metadata_command(
            [
                ffprobe,
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(src.resolve()),
            ]
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    try:
        payload = json.loads(_decode_stderr(completed.stdout))
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    streams = payload.get("streams")
    if not isinstance(streams, list):
        return None
    audio_stream = None
    for stream in streams:
        if isinstance(stream, dict) and stream.get("codec_type") == "audio":
            audio_stream = stream
            break
    if audio_stream is None:
        return None
    fmt = payload.get("format") if isinstance(payload.get("format"), dict) else {}
    duration = _to_float(audio_stream.get("duration"))
    if duration is None:
        duration = _to_float(fmt.get("duration"))
    result: dict = {
        "duration": duration,
        "sample_rate": _to_int(audio_stream.get("sample_rate")),
        "channels": _to_int(audio_stream.get("channels")),
        "channel_layout": _clean_probe_text(audio_stream.get("channel_layout"), 60),
        "bit_rate": _to_int(audio_stream.get("bit_rate")) or _to_int(fmt.get("bit_rate")),
        "codec": _clean_probe_text(audio_stream.get("codec_name"), 60),
        "codec_long": _clean_probe_text(audio_stream.get("codec_long_name"), 120),
        "container": _clean_probe_text(fmt.get("format_name"), 120),
        "container_long": _clean_probe_text(fmt.get("format_long_name"), 160),
        "tags": _extract_probe_tags(payload),
    }
    return result


def _probe_with_ffmpeg(src: Path, ffmpeg: str) -> dict | None:
    """没有 ffprobe 时，从 ``ffmpeg -i`` 的 stderr 提取基础信息。"""
    try:
        completed = _run_metadata_command(
            [ffmpeg, "-nostdin", "-hide_banner", "-i", str(src.resolve())]
        )
    except (OSError, subprocess.SubprocessError):
        return None
    stderr = _decode_stderr(completed.stderr)
    if not stderr:
        return None
    audio_match = re.search(r"Stream #\d+:\d+[^\n]*?:\s*Audio:\s*([^\r\n]+)", stderr)
    if not audio_match:
        return None
    audio_line = audio_match.group(1)
    codec = audio_line.split(",", 1)[0].strip().split(" ", 1)[0] or None
    duration = None
    duration_match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
    if duration_match:
        duration = (
            int(duration_match.group(1)) * 3600
            + int(duration_match.group(2)) * 60
            + float(duration_match.group(3))
        )
    sample_rate_match = re.search(r"(\d+)\s*Hz", audio_line)
    bit_rate_match = re.search(r"(\d+)\s*kb/s", audio_line)
    channels = None
    layout = None
    channel_match = re.search(r"\b(mono|stereo)\b", audio_line, re.I)
    if channel_match:
        layout = channel_match.group(1).lower()
        channels = 1 if layout == "mono" else 2
    else:
        channels_match = re.search(r"(\d+)\s*channels", audio_line)
        if channels_match:
            channels = int(channels_match.group(1))
    container = None
    container_match = re.search(r"Input #0,\s*([^,\r\n]+)", stderr)
    if container_match:
        container = container_match.group(1).strip()
    return {
        "duration": duration,
        "sample_rate": int(sample_rate_match.group(1)) if sample_rate_match else None,
        "channels": channels,
        "channel_layout": layout,
        "bit_rate": int(bit_rate_match.group(1)) * 1000 if bit_rate_match else None,
        "codec": codec,
        "codec_long": None,
        "container": container,
        "container_long": None,
        "tags": {},
    }


def _wav_header_info(src: Path) -> dict | None:
    try:
        with wave.open(str(src), "rb") as wf:
            if wf.getcomptype() != "NONE":
                return None
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            sample_rate = wf.getframerate()
            nframes = wf.getnframes()
    except (wave.Error, EOFError, OSError, ValueError):
        return None
    if channels < 1 or sampwidth < 1 or sample_rate <= 0:
        return None
    layouts = {1: "mono", 2: "stereo"}
    return {
        "duration": (float(nframes) / float(sample_rate)) if sample_rate else None,
        "sample_rate": int(sample_rate),
        "channels": int(channels),
        "channel_layout": layouts.get(channels, f"{channels} channels"),
        "bit_rate": int(sample_rate * channels * sampwidth * 8),
        "codec": f"PCM ({sampwidth * 8}-bit)",
        "codec_long": "PCM",
        "container": "wav",
        "container_long": "WAV (RIFF)",
        "tags": {},
    }


def probe_audio(path: str, filename: str | None = None) -> dict:
    """读取音频的格式/时长/声道/码率/标签信息，不修改源文件。

    读取顺序：WAV 先走标准库 ``wave``；其他格式（或 WAV 头异常时）优先调用
    ``ffprobe``，没有 ffprobe 时退回解析 ``ffmpeg -i`` 的输出；两者都不可用时
    仍返回文件大小、扩展名与可读的提示。``filename`` 用于覆盖展示名（例如上传时
    的原始文件名），不会把服务器临时路径返回给界面。
    """
    src = Path(path).expanduser()
    if not src.exists():
        raise AudioDecodeError(f"音频文件不存在：{src}")
    if not src.is_file():
        raise AudioDecodeError(f"不是普通文件：{src}")
    try:
        size_bytes = int(src.stat().st_size)
    except OSError:
        size_bytes = 0
    ext = src.suffix.lower()
    display_name = _clean_probe_text(filename, 255) or src.name
    fmt_label = _FORMAT_LABELS.get(ext, ext.lstrip(".").upper() if ext else "未知格式")
    info: dict = {
        "filename": display_name,
        "extension": ext.lstrip("."),
        "format": fmt_label,
        "size_bytes": size_bytes,
        "supported": ext in SUPPORTED_EXTS,
        "decodable": False,
        "decoder": None,
        "ffprobe": False,
        "duration": None,
        "sample_rate": None,
        "channels": None,
        "channel_layout": None,
        "bit_rate": None,
        "codec": None,
        "codec_long": None,
        "container": None,
        "container_long": None,
        "tags": {},
        "warning": None,
    }
    details: dict | None = None
    decoder = None
    if ext == ".wav":
        details = _wav_header_info(src)
        if details is not None:
            decoder = "wave"
    if details is None:
        ffprobe = ffprobe_path()
        if ffprobe:
            details = _probe_with_ffprobe(src, ffprobe)
            if details is not None:
                decoder = "ffprobe"
                info["ffprobe"] = True
    if details is None:
        ffmpeg = ffmpeg_path()
        if ffmpeg:
            details = _probe_with_ffmpeg(src, ffmpeg)
            if details is not None:
                decoder = "ffmpeg"
    if details is not None:
        for key in (
            "duration",
            "sample_rate",
            "channels",
            "channel_layout",
            "bit_rate",
            "codec",
            "codec_long",
            "container",
            "container_long",
        ):
            info[key] = details.get(key)
        tags = details.get("tags")
        info["tags"] = dict(tags) if isinstance(tags, dict) else {}
        info["decoder"] = decoder
        info["decodable"] = bool(ext in SUPPORTED_EXTS or decoder in {"ffprobe", "ffmpeg"})
    else:
        if ext != ".wav" or ffmpeg_path() is None and ffprobe_path() is None:
            info["warning"] = "未找到可用的音频解码器（ffmpeg/ffprobe），暂时只能读取文件大小。"
        else:
            info["warning"] = "无法解析该音频，文件可能损坏或不是有效的音频格式。"
    if not info["supported"]:
        info["warning"] = "该扩展名不在直接支持的格式列表中，可先转换为 wav/mp3/flac 后重试。"
    return info
