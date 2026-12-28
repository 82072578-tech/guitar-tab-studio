# -*- coding: utf-8 -*-
"""backend.mic_record 纯函数、结构体布局与录音生命周期单元测试（不依赖真实麦克风）。"""

from __future__ import annotations

import ctypes
import inspect
import io
import math
import struct
import sys
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest import mock

from backend import audio_io, mic_record


def _sine_pcm16(freq_hz: float, duration_s: float, sample_rate: int = 22050, amp: float = 0.5) -> bytes:
    count = int(round(duration_s * sample_rate))
    buf = bytearray(count * 2)
    for i in range(count):
        value = amp * math.sin(2.0 * math.pi * freq_hz * i / sample_rate)
        sample = max(-32768, min(32767, int(round(value * 32767.0))))
        struct.pack_into("<h", buf, i * 2, sample)
    return bytes(buf)


class PcmHelpersTest(unittest.TestCase):
    def test_peak_and_rms_edge_cases(self) -> None:
        self.assertEqual(mic_record.pcm16_peak_and_rms(b""), (0.0, 0.0))
        self.assertEqual(mic_record.pcm16_peak_and_rms(b"\x01"), (0.0, 0.0))
        self.assertEqual(mic_record.pcm16_peak_and_rms(b"\x00" * 200), (0.0, 0.0))

    def test_peak_and_rms_full_scale_and_sine(self) -> None:
        full_pos = struct.pack("<hh", 32767, -32768)
        peak, rms = mic_record.pcm16_peak_and_rms(full_pos)
        self.assertAlmostEqual(peak, 1.0, places=3)
        self.assertGreater(rms, 0.99)

        sine = _sine_pcm16(440.0, 0.25, 22050, amp=0.5)
        peak, rms = mic_record.pcm16_peak_and_rms(sine)
        self.assertAlmostEqual(peak, 0.5, delta=0.01)
        self.assertAlmostEqual(rms, 0.5 / math.sqrt(2.0), delta=0.01)

    def test_write_pcm16_wav_roundtrip_and_load_without_ffmpeg(self) -> None:
        pcm = _sine_pcm16(330.0, 0.5, 22050, amp=0.6)
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "take.wav"
            out = mic_record.write_pcm16_wav(wav_path, pcm, sample_rate=22050, channels=1)
            self.assertEqual(out, wav_path)
            with wave.open(str(wav_path), "rb") as handle:
                self.assertEqual(handle.getnchannels(), 1)
                self.assertEqual(handle.getsampwidth(), 2)
                self.assertEqual(handle.getframerate(), 22050)
                self.assertEqual(handle.getnframes(), 22050 // 2)
            with mock.patch("backend.audio_io.ffmpeg_path", return_value=None):
                samples, sr = audio_io.load_audio(str(wav_path))
            self.assertEqual(sr, 22050)
            self.assertAlmostEqual(samples.size / float(sr), 0.5, delta=0.01)

    def test_write_pcm16_wav_rejects_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(mic_record.RecorderError):
                mic_record.write_pcm16_wav(Path(tmp) / "empty.wav", b"")


class RecordingSupportTest(unittest.TestCase):
    def test_windows_support(self) -> None:
        fake_winmm = mock.MagicMock()
        fake_winmm.waveInGetNumDevs.return_value = 2
        with mock.patch.object(sys, "platform", "win32"), mock.patch.object(
            mic_record, "_load_winmm", return_value=fake_winmm
        ):
            ok, reason = mic_record.recording_support()
        self.assertTrue(ok)
        self.assertEqual(reason, "")

        fake_winmm.waveInGetNumDevs.return_value = 0
        with mock.patch.object(sys, "platform", "win32"), mock.patch.object(
            mic_record, "_load_winmm", return_value=fake_winmm
        ):
            ok, reason = mic_record.recording_support()
        self.assertFalse(ok)
        self.assertIn("麦克风", reason)

    def test_macos_support(self) -> None:
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(
            mic_record, "_find_ffmpeg", return_value="/usr/local/bin/ffmpeg"
        ):
            self.assertEqual(mic_record.recording_support(), (True, ""))
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(
            mic_record, "_find_ffmpeg", return_value=None
        ):
            ok, reason = mic_record.recording_support()
            self.assertFalse(ok)
            self.assertIn("ffmpeg", reason)

    def test_linux_support(self) -> None:
        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(
            mic_record.shutil, "which", return_value="/usr/bin/arecord"
        ), mock.patch.object(mic_record, "_find_ffmpeg", return_value=None):
            self.assertEqual(mic_record.recording_support(), (True, ""))
        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(
            mic_record.shutil, "which", return_value=None
        ), mock.patch.object(mic_record, "_find_ffmpeg", return_value=None):
            ok, reason = mic_record.recording_support()
            self.assertFalse(ok)
            self.assertIn("arecord", reason)


class WinMMStructsAndLifecycleTest(unittest.TestCase):
    def test_winmm_structs_packed_and_signatures_declared(self) -> None:
        self.assertEqual(mic_record.WAVEFORMATEX._pack_, 1)
        self.assertEqual(mic_record.WAVEHDR._pack_, 1)
        self.assertEqual(mic_record.WAVEINCAPSW._pack_, 1)
        self.assertEqual(ctypes.sizeof(mic_record.WAVEFORMATEX), 18)
        self.assertEqual(ctypes.sizeof(mic_record.WAVEINCAPSW), 80)
        if ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertEqual(ctypes.sizeof(mic_record.WAVEHDR), 48)
        src = inspect.getsource(mic_record)
        for token in (
            "CALLBACK_EVENT",
            "waveInOpen.argtypes",
            "waveInPrepareHeader.argtypes",
            "waveInUnprepareHeader.argtypes",
            "waveInAddBuffer.argtypes",
            "waveInGetDevCapsW.argtypes",
            "CreateEventW.argtypes",
            "WaitForSingleObject.argtypes",
            "CloseHandle.argtypes",
        ):
            self.assertIn(token, src, token)
        self.assertNotIn("CALLBACK_FUNCTION", src.replace("绝不使用 ``CALLBACK_FUNCTION``", ""))

    def test_base_recorder_empty_and_too_short_raise(self) -> None:
        recorder = mic_record._BaseMicRecorder(sample_rate=22050)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(mic_record.RecorderError) as empty_ctx:
                recorder._finalize_wav(Path(tmp) / "empty.wav", 22050)
            self.assertIn("为空", str(empty_ctx.exception))

            tiny = _sine_pcm16(440.0, 0.03, 22050)
            recorder._record_chunk(tiny)
            with self.assertRaises(mic_record.RecorderError) as short_ctx:
                recorder._finalize_wav(Path(tmp) / "tiny.wav", 22050)
            self.assertIn("过短", str(short_ctx.exception))

    def test_base_recorder_auto_stop_on_max_bytes(self) -> None:
        triggered = threading.Event()
        recorder = mic_record._BaseMicRecorder(
            sample_rate=22050, on_auto_stop=triggered.set
        )
        with mock.patch.object(mic_record, "MAX_RECORD_BYTES", 1024):
            hit = recorder._record_chunk(b"\x00" * 1200)
        self.assertTrue(hit)
        self.assertTrue(triggered.is_set())
        self.assertEqual(recorder.recorded_bytes, 1024)

    def test_subprocess_recorder_start_stop_cancel(self) -> None:
        pcm = _sine_pcm16(440.0, 0.25, 22050, amp=0.4)

        class FakeProc:
            def __init__(self) -> None:
                self.stdout = io.BytesIO(pcm)
                self.stderr = io.BytesIO(b"")
                self._terminated = False

            def poll(self):
                return 0 if self._terminated else None

            def terminate(self) -> None:
                self._terminated = True

            def kill(self) -> None:
                self._terminated = True

            def wait(self, timeout=None) -> int:
                self._terminated = True
                return 0

        recorder = mic_record.SubprocessMicRecorder(sample_rate=22050)
        with mock.patch.object(recorder, "_build_command", return_value=["fake-rec"]), mock.patch.object(
            mic_record.subprocess, "Popen", return_value=FakeProc()
        ), tempfile.TemporaryDirectory() as tmp:
            recorder.start()
            if recorder._thread is not None:
                recorder._thread.join(timeout=2.0)
            info = recorder.stop(Path(tmp) / "out.wav")
            self.assertTrue(info["path"].is_file())
            self.assertAlmostEqual(info["duration"], 0.25, delta=0.02)
            self.assertGreater(info["max_peak"], 0.3)

            recorder.cancel()
            self.assertFalse(recorder.active)
            self.assertEqual(recorder.recorded_bytes, 0)


if __name__ == "__main__":
    unittest.main()
