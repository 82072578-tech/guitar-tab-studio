"""音频 I/O：ffmpeg 解码、单声道/重采样、时长探测。

契约见 SPEC.md §4.1：
- 统一分析采样率 ``SR = 22050``；
- ``load_audio`` 返回 ``(np.float64 一维波形, 采样率)``，幅值已归一化到 [-1, 1]；
- ``decode_to_wav`` 一律使用**参数列表**调用 ffmpeg（绝不拼接 shell 字符串）；
- 所有解码失败都抛 :class:`AudioDecodeError`，消息为可读中文（含 ffmpeg stderr 尾部）。

本模块只依赖标准库与 numpy，导入时无副作用（不写文件、不启动进程）。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import uuid
import wave
from pathlib import Path

import numpy as np

from backend.constants import SR

SUPPORTED_EXTS: tuple[str, ...] = (".wav", ".mp3", ".flac", ".m4a", ".ogg", ".webm")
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
    for variable in ("GUITARTAB_FFMPEG", "FFMPEG"):
        value = (os.environ.get(variable) or "").strip().strip('"')
        if not value:
            continue
        path = Path(value).expanduser()
        candidates.append(str(path))
        if path.is_dir():
            candidates.append(str(path / "ffmpeg.exe"))
            candidates.append(str(path / "bin" / "ffmpeg.exe"))
        which = shutil.which(value)
        if which:
            candidates.append(which)
    return candidates


def _candidate_ffmpeg_paths() -> list[str]:
    """按可移植顺序给出 ffmpeg 候选路径（不写死任何用户目录）。"""
    candidates: list[str] = _env_ffmpeg_candidates()

    # 1) 随项目携带的便携版（解压后即可用）。
    project_root = Path(__file__).resolve().parents[1]
    for relative in (
        "tools/ffmpeg/bin/ffmpeg.exe",
        "tools/ffmpeg/ffmpeg.exe",
        "tools/ffmpeg.exe",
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
