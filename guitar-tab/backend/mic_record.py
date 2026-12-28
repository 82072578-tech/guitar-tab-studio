# -*- coding: utf-8 -*-
"""纯标准库跨平台麦克风录音模块（Windows waveIn / macOS ffmpeg / Linux arecord·ffmpeg）。

设计约束：
- 仅使用 Python 标准库（zero third-party 依赖），不写死任何用户目录；
- 输出标准 16-bit PCM 单声道 WAV（默认 22050 Hz），可直接交给 ``backend.audio_io.load_audio``
  读取，**无需依赖 ffmpeg**；
- Windows 端使用 ``winmm.dll`` + ``CALLBACK_EVENT``（绝不使用 ``CALLBACK_FUNCTION`` 防止死锁），
  所有 Win32 结构体使用 ``_pack_ = 1``，所有 ctypes 函数显式声明 ``argtypes`` / ``restype``。
"""

from __future__ import annotations

import array
import ctypes
import math
import os
import shutil
import struct
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path
from typing import Callable

DEFAULT_SAMPLE_RATE = 22050
MAX_RECORD_SECONDS = 300.0
MAX_RECORD_BYTES = 60 * 1024 * 1024
MIN_RECORD_SECONDS = 0.1

_CANDIDATE_SAMPLE_RATES = (22050, 44100, 48000)
_WAVE_MAPPER = 0xFFFFFFFF
_WAVE_FORMAT_PCM = 1
_CALLBACK_EVENT = 0x00050000
_WHDR_DONE = 0x00000001
_WHDR_PREPARED = 0x00000002
_WAVERR_BADFORMAT = 32
_WAIT_OBJECT_0 = 0x00000000
_WAIT_TIMEOUT = 0x00000102
_NUM_BUFFERS = 6
_BUFFER_MS = 100
_MIN_READ_CHUNK = 4096

__all__ = [
    "DEFAULT_SAMPLE_RATE",
    "MAX_RECORD_BYTES",
    "MAX_RECORD_SECONDS",
    "MIN_RECORD_SECONDS",
    "RecorderError",
    "SubprocessMicRecorder",
    "WindowsWaveInRecorder",
    "create_recorder",
    "list_input_devices",
    "pcm16_peak_and_rms",
    "recording_support",
    "write_pcm16_wav",
]


class RecorderError(RuntimeError):
    """麦克风录音失败（中文可读错误）。"""


def _find_ffmpeg() -> str | None:
    """尽量复用 backend.audio_io.ffmpeg_path，不可用时回退 PATH/环境变量。"""
    try:
        from backend.audio_io import ffmpeg_path

        found = ffmpeg_path()
        if found:
            return found
    except Exception:
        pass
    for var in ("GUITARTAB_FFMPEG", "FFMPEG"):
        raw = (os.environ.get(var) or "").strip().strip('"')
        if not raw:
            continue
        candidate = Path(raw).expanduser()
        if candidate.is_file():
            return str(candidate.resolve())
        if candidate.is_dir():
            for name in ("ffmpeg.exe", "ffmpeg"):
                nested = candidate / name
                if nested.is_file():
                    return str(nested.resolve())
        which = shutil.which(raw)
        if which:
            return which
    return shutil.which("ffmpeg")


def pcm16_peak_and_rms(raw_bytes: bytes) -> tuple[float, float]:
    """计算 16-bit 小端 PCM 字节流的峰值与 RMS（范围 0.0–1.0）。"""
    if not raw_bytes:
        return 0.0, 0.0
    usable = (len(raw_bytes) // 2) * 2
    if usable <= 0:
        return 0.0, 0.0
    samples = array.array("h")
    samples.frombytes(raw_bytes[:usable])
    if sys.byteorder != "little":
        samples.byteswap()
    count = len(samples)
    if count == 0:
        return 0.0, 0.0
    peak_int = 0
    sum_sq = 0.0
    for value in samples:
        abs_val = -value if value < 0 else value
        if abs_val > peak_int:
            peak_int = abs_val
        norm = value / 32768.0
        sum_sq += norm * norm
    peak = min(1.0, peak_int / 32768.0)
    rms = min(1.0, math.sqrt(sum_sq / float(count)))
    return float(peak), float(rms)


def write_pcm16_wav(
    path: str | Path,
    pcm_bytes: bytes,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    channels: int = 1,
) -> Path:
    """将 16-bit 小端 PCM 写入标准 WAV 文件。"""
    sr = int(sample_rate)
    ch = int(channels)
    if sr <= 0:
        raise RecorderError("采样率必须为正整数。")
    if ch <= 0:
        raise RecorderError("声道数必须为正整数。")
    frame_bytes = 2 * ch
    usable = (len(pcm_bytes) // frame_bytes) * frame_bytes
    if usable <= 0:
        raise RecorderError("录音为空：没有采集到音频数据。")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(target), "wb") as handle:
        handle.setnchannels(ch)
        handle.setsampwidth(2)
        handle.setframerate(sr)
        handle.writeframes(pcm_bytes[:usable])
    return target


def _candidate_rates(sample_rate: int) -> list[int]:
    rates: list[int] = []
    preferred = int(sample_rate) if int(sample_rate) > 0 else DEFAULT_SAMPLE_RATE
    for rate in (preferred, *_CANDIDATE_SAMPLE_RATES):
        if rate not in rates:
            rates.append(rate)
    return rates


# ---------------------------------------------------------------------------
# Windows WinMM 结构体与绑定
# ---------------------------------------------------------------------------

if sys.platform.startswith("win"):
    from ctypes import wintypes

    class WAVEFORMATEX(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("wFormatTag", wintypes.WORD),
            ("nChannels", wintypes.WORD),
            ("nSamplesPerSec", wintypes.DWORD),
            ("nAvgBytesPerSec", wintypes.DWORD),
            ("nBlockAlign", wintypes.WORD),
            ("wBitsPerSample", wintypes.WORD),
            ("cbSize", wintypes.WORD),
        ]

    class WAVEHDR(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("lpData", ctypes.c_void_p),
            ("dwBufferLength", wintypes.DWORD),
            ("dwBytesRecorded", wintypes.DWORD),
            ("dwUser", ctypes.c_size_t),
            ("dwFlags", wintypes.DWORD),
            ("dwLoops", wintypes.DWORD),
            ("lpNext", ctypes.c_void_p),
            ("reserved", ctypes.c_size_t),
        ]

    class WAVEINCAPSW(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("wMid", wintypes.WORD),
            ("wPid", wintypes.WORD),
            ("vDriverVersion", wintypes.UINT),
            ("szPname", wintypes.WCHAR * 32),
            ("dwFormats", wintypes.DWORD),
            ("wChannels", wintypes.WORD),
            ("wReserved1", wintypes.WORD),
        ]

else:  # 非 Windows 占位，便于静态导入
    class WAVEFORMATEX(ctypes.Structure):  # type: ignore[no-redef]
        _pack_ = 1
        _fields_ = [
            ("wFormatTag", ctypes.c_uint16),
            ("nChannels", ctypes.c_uint16),
            ("nSamplesPerSec", ctypes.c_uint32),
            ("nAvgBytesPerSec", ctypes.c_uint32),
            ("nBlockAlign", ctypes.c_uint16),
            ("wBitsPerSample", ctypes.c_uint16),
            ("cbSize", ctypes.c_uint16),
        ]

    class WAVEHDR(ctypes.Structure):  # type: ignore[no-redef]
        _pack_ = 1
        _fields_ = [
            ("lpData", ctypes.c_void_p),
            ("dwBufferLength", ctypes.c_uint32),
            ("dwBytesRecorded", ctypes.c_uint32),
            ("dwUser", ctypes.c_size_t),
            ("dwFlags", ctypes.c_uint32),
            ("dwLoops", ctypes.c_uint32),
            ("lpNext", ctypes.c_void_p),
            ("reserved", ctypes.c_size_t),
        ]

    class WAVEINCAPSW(ctypes.Structure):  # type: ignore[no-redef]
        _pack_ = 1
        _fields_ = [
            ("wMid", ctypes.c_uint16),
            ("wPid", ctypes.c_uint16),
            ("vDriverVersion", ctypes.c_uint32),
            ("szPname", ctypes.c_wchar * 32),
            ("dwFormats", ctypes.c_uint32),
            ("wChannels", ctypes.c_uint16),
            ("wReserved1", ctypes.c_uint16),
        ]


def _load_winmm():
    """加载并显式声明 winmm.dll 签名（兼容 64 位 Windows）。"""
    from ctypes import wintypes

    winmm = ctypes.WinDLL("winmm", use_last_error=True)
    winmm.waveInGetNumDevs.argtypes = []
    winmm.waveInGetNumDevs.restype = wintypes.UINT

    winmm.waveInGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(WAVEINCAPSW), wintypes.UINT]
    winmm.waveInGetDevCapsW.restype = wintypes.UINT

    winmm.waveInOpen.argtypes = [
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.UINT,
        ctypes.POINTER(WAVEFORMATEX),
        ctypes.c_size_t,
        ctypes.c_size_t,
        wintypes.DWORD,
    ]
    winmm.waveInOpen.restype = wintypes.UINT

    winmm.waveInPrepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR), wintypes.UINT]
    winmm.waveInPrepareHeader.restype = wintypes.UINT

    winmm.waveInUnprepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR), wintypes.UINT]
    winmm.waveInUnprepareHeader.restype = wintypes.UINT

    winmm.waveInAddBuffer.argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR), wintypes.UINT]
    winmm.waveInAddBuffer.restype = wintypes.UINT

    winmm.waveInStart.argtypes = [ctypes.c_void_p]
    winmm.waveInStart.restype = wintypes.UINT

    winmm.waveInStop.argtypes = [ctypes.c_void_p]
    winmm.waveInStop.restype = wintypes.UINT

    winmm.waveInReset.argtypes = [ctypes.c_void_p]
    winmm.waveInReset.restype = wintypes.UINT

    winmm.waveInClose.argtypes = [ctypes.c_void_p]
    winmm.waveInClose.restype = wintypes.UINT
    return winmm


def _load_kernel32():
    """加载并显式声明事件同步相关 kernel32.dll 签名。"""
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateEventW.restype = wintypes.HANDLE

    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD

    kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    kernel32.SetEvent.restype = wintypes.BOOL

    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def _winmm_error_message(code: int, action: str) -> str:
    known = {
        2: "未找到可用麦克风设备，请确认已连接并启用录音设备。",
        4: "麦克风正被其他程序占用，请关闭占用后重试。",
        6: "麦克风驱动异常，请重试或重启音频服务。",
        7: "内存不足，无法启动录音。",
        32: "麦克风不支持当前采样格式，请尝试切换采样率或检查系统音频设置。",
    }
    detail = known.get(int(code))
    if detail:
        return f"{action}失败：{detail}（WinMM {code}）"
    return f"{action}失败（WinMM 错误码 {code}）。"


# ---------------------------------------------------------------------------
# 设备枚举与能力探测
# ---------------------------------------------------------------------------


def list_input_devices() -> list[dict]:
    """枚举可用音频输入设备（Windows 下通过 WinMM，其余平台返回空列表）。"""
    if not sys.platform.startswith("win"):
        return []
    try:
        winmm = _load_winmm()
        count = int(winmm.waveInGetNumDevs())
    except Exception:
        return []
    devices: list[dict] = []
    for index in range(max(0, count)):
        caps = WAVEINCAPSW()
        try:
            rc = int(winmm.waveInGetDevCapsW(index, ctypes.byref(caps), ctypes.sizeof(caps)))
        except Exception:
            continue
        if rc != 0:
            continue
        name = str(caps.szPname or "").strip() or f"输入设备 {index + 1}"
        devices.append(
            {
                "id": index,
                "name": name,
                "channels": int(caps.wChannels or 1),
            }
        )
    return devices


def recording_support() -> tuple[bool, str]:
    """检测当前平台是否具备麦克风录音能力，返回 ``(supported, 中文原因)``。"""
    if sys.platform.startswith("win"):
        try:
            winmm = _load_winmm()
            count = int(winmm.waveInGetNumDevs())
        except Exception as exc:
            return False, f"无法访问 Windows 音频输入接口（{exc}）。"
        if count <= 0:
            return False, "未检测到可用麦克风：请连接麦克风或检查系统“声音设置 → 输入”。"
        return True, ""
    if sys.platform == "darwin":
        if _find_ffmpeg():
            return True, ""
        return False, "macOS 桌面录音需要 ffmpeg（avfoundation）；请安装 ffmpeg 或改用“打开音频”。"
    if shutil.which("arecord") or _find_ffmpeg():
        return True, ""
    return False, "Linux 桌面录音需要 arecord 或 ffmpeg；请先安装后再试，或改用“打开音频”。"


# ---------------------------------------------------------------------------
# 录音器实现
# ---------------------------------------------------------------------------


class _BaseMicRecorder:
    """共享状态字段与线程安全读取接口。"""

    def __init__(
        self,
        device_id: int | None = None,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        on_auto_stop: Callable[[], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.device_id = device_id
        self.sample_rate = int(sample_rate) if int(sample_rate) > 0 else DEFAULT_SAMPLE_RATE
        self.on_auto_stop = on_auto_stop
        self.on_error = on_error
        self._lock = threading.Lock()
        self._chunks: list[bytes] = []
        self._recorded_bytes = 0
        self._current_level = 0.0
        self._max_peak = 0.0
        self._started_at = 0.0
        self._active = False
        self._auto_stopped = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active

    @property
    def current_level(self) -> float:
        with self._lock:
            return self._current_level

    @property
    def max_peak(self) -> float:
        with self._lock:
            return self._max_peak

    @property
    def recorded_bytes(self) -> int:
        with self._lock:
            return self._recorded_bytes

    @property
    def elapsed_s(self) -> float:
        with self._lock:
            if self._started_at <= 0.0:
                return 0.0
            return max(0.0, time.perf_counter() - self._started_at)

    def _record_chunk(self, chunk: bytes) -> bool:
        """记录 PCM 块并更新电平；达到上限返回 True 表示需要自动停止。"""
        if not chunk:
            return False
        peak, rms = pcm16_peak_and_rms(chunk)
        level = max(peak * 0.85, min(1.0, rms * 2.2))
        should_stop = False
        with self._lock:
            remaining = MAX_RECORD_BYTES - self._recorded_bytes
            if remaining <= 0:
                should_stop = True
            else:
                kept = chunk[: (remaining // 2) * 2] if len(chunk) > remaining else chunk
                if kept:
                    self._chunks.append(kept)
                    self._recorded_bytes += len(kept)
                self._current_level = level
                if peak > self._max_peak:
                    self._max_peak = peak
                elapsed = max(0.0, time.perf_counter() - self._started_at) if self._started_at > 0 else 0.0
                if self._recorded_bytes >= MAX_RECORD_BYTES or elapsed >= MAX_RECORD_SECONDS:
                    should_stop = True
        if should_stop:
            self._trigger_auto_stop()
        return should_stop

    def _trigger_auto_stop(self) -> None:
        callback = None
        with self._lock:
            if not self._auto_stopped:
                self._auto_stopped = True
                callback = self.on_auto_stop
        self._stop_event.set()
        if callback is not None:
            try:
                callback()
            except Exception:
                pass

    def _emit_error(self, message: str) -> None:
        if self.on_error is not None:
            try:
                self.on_error(message)
            except Exception:
                pass

    def _finalize_wav(self, out_path: str | Path, sample_rate: int) -> dict:
        with self._lock:
            pcm = b"".join(self._chunks)
            max_peak = self._max_peak
        usable = (len(pcm) // 2) * 2
        if usable <= 0:
            raise RecorderError("录音为空：没有采集到音频数据，请检查麦克风后重试。")
        duration = usable / float(2 * int(sample_rate))
        if duration < MIN_RECORD_SECONDS:
            raise RecorderError(f"录音过短（{duration:.2f} 秒），请至少录制 {MIN_RECORD_SECONDS:.1f} 秒后再试。")
        target = write_pcm16_wav(out_path, pcm[:usable], sample_rate=int(sample_rate), channels=1)
        return {
            "path": target,
            "duration": float(duration),
            "sample_rate": int(sample_rate),
            "bytes": int(target.stat().st_size),
            "max_peak": float(max_peak),
        }


class WindowsWaveInRecorder(_BaseMicRecorder):
    """基于 WinMM waveIn + CALLBACK_EVENT 的低依赖 Windows 录音器。"""

    def __init__(
        self,
        device_id: int | None = None,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        on_auto_stop: Callable[[], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(
            device_id=device_id,
            sample_rate=sample_rate,
            on_auto_stop=on_auto_stop,
            on_error=on_error,
        )
        self._winmm = None
        self._kernel32 = None
        self._handle = None
        self._event = None
        self._buffers: list[ctypes.Array] = []
        self._headers: list[WAVEHDR] = []
        self._closed = False

    def start(self) -> None:
        if not sys.platform.startswith("win"):
            raise RecorderError("WindowsWaveInRecorder 仅支持 Windows 平台。")
        with self._lock:
            if self._active:
                return
            self._chunks = []
            self._recorded_bytes = 0
            self._current_level = 0.0
            self._max_peak = 0.0
            self._auto_stopped = False
        self._stop_event.clear()
        self._closed = False

        winmm = _load_winmm()
        kernel32 = _load_kernel32()
        if int(winmm.waveInGetNumDevs()) <= 0:
            raise RecorderError("未检测到可用麦克风：请连接麦克风或检查系统“声音设置 → 输入”。")

        event_handle = kernel32.CreateEventW(None, False, False, None)
        if not event_handle:
            raise RecorderError("无法创建录音同步事件句柄。")

        dev_id = _WAVE_MAPPER if self.device_id is None else int(self.device_id)
        opened_handle = ctypes.c_void_p()
        chosen_rate = self.sample_rate
        last_rc = 0
        opened = False
        for rate in _candidate_rates(self.sample_rate):
            wfx = WAVEFORMATEX(
                wFormatTag=_WAVE_FORMAT_PCM,
                nChannels=1,
                nSamplesPerSec=rate,
                nAvgBytesPerSec=rate * 2,
                nBlockAlign=2,
                wBitsPerSample=16,
                cbSize=0,
            )
            rc = int(
                winmm.waveInOpen(
                    ctypes.byref(opened_handle),
                    dev_id,
                    ctypes.byref(wfx),
                    int(event_handle),
                    0,
                    _CALLBACK_EVENT,
                )
            )
            if rc == 0:
                chosen_rate = rate
                opened = True
                break
            last_rc = rc
            if rc != _WAVERR_BADFORMAT:
                break

        if not opened:
            kernel32.CloseHandle(event_handle)
            raise RecorderError(_winmm_error_message(last_rc, "打开麦克风"))

        self._winmm = winmm
        self._kernel32 = kernel32
        self._handle = opened_handle
        self._event = event_handle
        self.sample_rate = chosen_rate

        chunk_samples = max(512, int(round(chosen_rate * _BUFFER_MS / 1000.0)))
        buf_bytes = chunk_samples * 2
        self._buffers = []
        self._headers = []

        try:
            for _ in range(_NUM_BUFFERS):
                buf = ctypes.create_string_buffer(buf_bytes)
                hdr = WAVEHDR()
                hdr.lpData = ctypes.addressof(buf)
                hdr.dwBufferLength = buf_bytes
                hdr.dwBytesRecorded = 0
                hdr.dwFlags = 0
                rc = int(winmm.waveInPrepareHeader(opened_handle, ctypes.byref(hdr), ctypes.sizeof(hdr)))
                if rc != 0:
                    raise RecorderError(_winmm_error_message(rc, "准备录音缓冲"))
                self._buffers.append(buf)
                self._headers.append(hdr)
                rc = int(winmm.waveInAddBuffer(opened_handle, ctypes.byref(hdr), ctypes.sizeof(hdr)))
                if rc != 0:
                    raise RecorderError(_winmm_error_message(rc, "提交录音缓冲"))

            rc = int(winmm.waveInStart(opened_handle))
            if rc != 0:
                raise RecorderError(_winmm_error_message(rc, "开始录音"))
        except Exception:
            self._release_handles()
            raise

        with self._lock:
            self._started_at = time.perf_counter()
            self._active = True
        self._thread = threading.Thread(target=self._run_loop, name="gts-mic-winmm", daemon=True)
        self._thread.start()

    def _drain_buffers(self, requeue: bool) -> bool:
        hit_limit = False
        if self._winmm is None or self._handle is None:
            return False
        for index, hdr in enumerate(self._headers):
            if not (hdr.dwFlags & _WHDR_DONE):
                continue
            recorded = int(hdr.dwBytesRecorded)
            if recorded > 0:
                raw = ctypes.string_at(self._buffers[index], min(recorded, int(hdr.dwBufferLength)))
                if self._record_chunk(raw):
                    hit_limit = True
            hdr.dwBytesRecorded = 0
            if requeue and not self._stop_event.is_set() and not hit_limit:
                rc = int(self._winmm.waveInAddBuffer(self._handle, ctypes.byref(hdr), ctypes.sizeof(hdr)))
                if rc != 0:
                    self._emit_error(_winmm_error_message(rc, "续传录音缓冲"))
                    self._stop_event.set()
                    return True
        return hit_limit

    def _run_loop(self) -> None:
        kernel32 = self._kernel32
        event_handle = self._event
        if kernel32 is None or event_handle is None:
            return
        while not self._stop_event.is_set():
            try:
                status = int(kernel32.WaitForSingleObject(event_handle, 100))
            except Exception as exc:
                self._emit_error(f"录音采集线程异常：{exc}")
                self._stop_event.set()
                break
            if status in (_WAIT_OBJECT_0, _WAIT_TIMEOUT):
                if self._drain_buffers(requeue=True):
                    break
            else:
                self._emit_error("录音设备等待失败，可能已被拔出或占用。")
                self._stop_event.set()
                break

    def _stop_and_release(self) -> None:
        self._stop_event.set()
        if self._kernel32 is not None and self._event is not None:
            try:
                self._kernel32.SetEvent(self._event)
            except Exception:
                pass
        if self._winmm is not None and self._handle is not None:
            try:
                self._winmm.waveInStop(self._handle)
            except Exception:
                pass
            try:
                self._winmm.waveInReset(self._handle)
            except Exception:
                pass
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        try:
            self._drain_buffers(requeue=False)
        finally:
            self._release_handles()
            with self._lock:
                self._active = False
                self._current_level = 0.0

    def _release_handles(self) -> None:
        if self._closed:
            return
        self._closed = True
        winmm = self._winmm
        handle = self._handle
        if winmm is not None and handle is not None:
            for hdr in self._headers:
                if hdr.dwFlags & _WHDR_PREPARED:
                    try:
                        winmm.waveInUnprepareHeader(handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
                    except Exception:
                        pass
            try:
                winmm.waveInClose(handle)
            except Exception:
                pass
        if self._kernel32 is not None and self._event is not None:
            try:
                self._kernel32.CloseHandle(self._event)
            except Exception:
                pass
        self._headers = []
        self._buffers = []
        self._handle = None
        self._event = None

    def stop(self, out_path: str | Path) -> dict:
        self._stop_and_release()
        return self._finalize_wav(out_path, self.sample_rate)

    def cancel(self) -> None:
        self._stop_and_release()
        with self._lock:
            self._chunks = []
            self._recorded_bytes = 0
            self._max_peak = 0.0


class SubprocessMicRecorder(_BaseMicRecorder):
    """macOS（ffmpeg avfoundation）与 Linux（arecord / ffmpeg pulse）录音器。"""

    def __init__(
        self,
        device_id: int | None = None,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        on_auto_stop: Callable[[], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(
            device_id=device_id,
            sample_rate=sample_rate,
            on_auto_stop=on_auto_stop,
            on_error=on_error,
        )
        self._proc: subprocess.Popen | None = None

    def _build_command(self) -> list[str]:
        sr = str(self.sample_rate)
        if sys.platform == "darwin":
            ffmpeg = _find_ffmpeg()
            if not ffmpeg:
                raise RecorderError("macOS 桌面录音需要 ffmpeg（avfoundation），请先安装。")
            input_spec = f":{self.device_id}" if self.device_id is not None else ":0"
            return [
                ffmpeg,
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "avfoundation",
                "-i",
                input_spec,
                "-ac",
                "1",
                "-ar",
                sr,
                "-f",
                "s16le",
                "pipe:1",
            ]
        arecord = shutil.which("arecord")
        if arecord:
            cmd = [arecord, "-q", "-f", "S16_LE", "-r", sr, "-c", "1", "-t", "raw"]
            if self.device_id is not None:
                cmd.extend(["-D", str(self.device_id)])
            return cmd
        ffmpeg = _find_ffmpeg()
        if ffmpeg:
            return [
                ffmpeg,
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "pulse",
                "-i",
                "default",
                "-ac",
                "1",
                "-ar",
                sr,
                "-f",
                "s16le",
                "pipe:1",
            ]
        raise RecorderError("未找到 arecord 或 ffmpeg，无法在当前系统录音。")

    def start(self) -> None:
        with self._lock:
            if self._active:
                return
            self._chunks = []
            self._recorded_bytes = 0
            self._current_level = 0.0
            self._max_peak = 0.0
            self._auto_stopped = False
        self._stop_event.clear()
        cmd = self._build_command()
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except OSError as exc:
            raise RecorderError(f"无法启动录音进程：{exc}") from exc
        self._proc = proc
        with self._lock:
            self._started_at = time.perf_counter()
            self._active = True
        self._thread = threading.Thread(target=self._read_loop, name="gts-mic-proc", daemon=True)
        self._thread.start()

    def _read_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        try:
            while not self._stop_event.is_set():
                chunk = proc.stdout.read(_MIN_READ_CHUNK)
                if not chunk:
                    if not self._stop_event.is_set() and proc.poll() not in (None, 0):
                        stderr = ""
                        try:
                            raw_err = proc.stderr.read() if proc.stderr is not None else b""
                            stderr = raw_err.decode("utf-8", errors="replace").strip()[-240:]
                        except Exception:
                            stderr = ""
                        self._emit_error("录音进程意外退出：" + (stderr or "请检查麦克风权限与设备。"))
                        self._trigger_auto_stop()
                    break
                if self._record_chunk(chunk):
                    break
        except Exception as exc:
            if not self._stop_event.is_set():
                self._emit_error(f"读取录音数据失败：{exc}")
                self._trigger_auto_stop()

    def _terminate_proc(self) -> None:
        self._stop_event.set()
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=1.0)
            except OSError:
                pass
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        with self._lock:
            self._active = False
            self._current_level = 0.0

    def stop(self, out_path: str | Path) -> dict:
        self._terminate_proc()
        return self._finalize_wav(out_path, self.sample_rate)

    def cancel(self) -> None:
        self._terminate_proc()
        with self._lock:
            self._chunks = []
            self._recorded_bytes = 0
            self._max_peak = 0.0


def create_recorder(
    device_id: int | None = None,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    on_auto_stop: Callable[[], None] | None = None,
    on_error: Callable[[str], None] | None = None,
) -> WindowsWaveInRecorder | SubprocessMicRecorder:
    """按当前操作系统创建对应的麦克风录音器实例。"""
    if sys.platform.startswith("win"):
        return WindowsWaveInRecorder(
            device_id=device_id,
            sample_rate=sample_rate,
            on_auto_stop=on_auto_stop,
            on_error=on_error,
        )
    return SubprocessMicRecorder(
        device_id=device_id,
        sample_rate=sample_rate,
        on_auto_stop=on_auto_stop,
        on_error=on_error,
    )
